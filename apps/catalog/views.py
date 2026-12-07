import json
import io
import openpyxl
from decimal import Decimal, InvalidOperation

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from django.db import transaction
from django.db.models import Q

from .models import (
    Product, PromoPackComponent, Bundle, BundleComponent,
    Brand, Category, ProductAuditLog, BundleAuditLog,
    DEPARTMENT_CHOICES,
)
from apps.core.models import Company


# ─── helpers ──────────────────────────────────────────────────────────────────

def _log_product(product, user, action, field='', old='', new=''):
    ProductAuditLog.objects.create(
        product=product, user=user, action=action,
        field_name=field, old_value=str(old), new_value=str(new),
    )


def _log_bundle(bundle, user, action, field='', old='', new=''):
    BundleAuditLog.objects.create(
        bundle=bundle, user=user, action=action,
        field_name=field, old_value=str(old), new_value=str(new),
    )


def _next_sku(prefix='SHA'):
    last = (Product.objects.filter(sku__startswith=prefix + '-')
            .order_by('-sku').values_list('sku', flat=True).first())
    if last:
        try:
            num = int(last.split('-')[-1]) + 1
        except ValueError:
            num = 1
    else:
        num = 1
    return f'{prefix}-{num:04d}'


def _next_bundle_sku(prefix='SHA-B'):
    last = (Bundle.objects.filter(sku__startswith=prefix)
            .order_by('-sku').values_list('sku', flat=True).first())
    if last:
        try:
            num = int(last.replace(prefix, '')) + 1
        except ValueError:
            num = 1
    else:
        num = 1
    return f'{prefix}{num:03d}'


def _validate_components(components_data):
    """
    components_data: list of {component_id, quantity, cost_ratio}
    Returns (errors, total_ratio)
    """
    errors = []
    total_ratio = Decimal('0')
    if not components_data:
        errors.append('لازم تضيف مكوّن واحد على الأقل')
        return errors, total_ratio
    for i, row in enumerate(components_data, 1):
        qty = row.get('quantity', 0)
        ratio = row.get('cost_ratio', 0)
        cid = row.get('component_id')
        if not cid:
            errors.append(f'الصف {i}: الصنف مطلوب')
            continue
        try:
            qty = int(qty)
            ratio = Decimal(str(ratio))
        except (ValueError, InvalidOperation):
            errors.append(f'الصف {i}: قيم غير صالحة')
            continue
        if qty <= 0:
            errors.append(f'الصف {i}: الكمية لازم تكون أكبر من صفر')
        if ratio < 0:
            errors.append(f'الصف {i}: النسبة لا تكون سالبة')
        try:
            comp = Product.objects.get(pk=cid)
            if comp.product_type not in ('individual', 'individual_promo'):
                errors.append(f'الصف {i}: المكوّنات لازم تكون أصناف فردية بس')
        except Product.DoesNotExist:
            errors.append(f'الصف {i}: الصنف غير موجود')
        total_ratio += ratio
    return errors, total_ratio


# ─── product list ─────────────────────────────────────────────────────────────

@login_required
def product_list(request):
    qs = Product.objects.select_related('company', 'brand').order_by('-created_at')

    q      = request.GET.get('q', '').strip()
    ptype  = request.GET.get('type', '')
    company = request.GET.get('company', '')
    brand  = request.GET.get('brand', '')
    status = request.GET.get('status', '')

    # Default to active company when no explicit filter
    if not company:
        active_co = request.session.get('active_company_id', 0)
        if active_co and active_co != 0:
            company = str(active_co)

    if q:
        qs = qs.filter(Q(sku__icontains=q) | Q(name__icontains=q) | Q(barcode__icontains=q))
    if ptype:
        qs = qs.filter(product_type=ptype)
    if company:
        qs = qs.filter(company_id=company)
    if brand:
        qs = qs.filter(brand_id=brand)
    if status:
        qs = qs.filter(status=status)

    companies = Company.objects.filter(is_active=True)
    brands    = Brand.objects.all().order_by('name')

    return render(request, 'catalog/product_list.html', {
        'products': qs,
        'companies': companies,
        'brands': brands,
        'filters': {'q': q, 'type': ptype, 'company': company, 'brand': brand, 'status': status},
    })


# ─── product add ─────────────────────────────────────────────────────────────

@login_required
def product_add(request):
    companies  = Company.objects.filter(is_active=True)
    brands     = Brand.objects.order_by('name')
    categories = Category.objects.order_by('name')
    suggested_sku = _next_sku()
    suggested_bundle_sku = _next_bundle_sku()
    products_individual = Product.objects.filter(
        product_type__in=['individual', 'individual_promo'], status='active'
    ).order_by('name')

    errors = {}

    if request.method == 'POST':
        ptype = request.POST.get('product_type', 'individual')
        sku   = request.POST.get('sku', '').strip()
        barcode = request.POST.get('barcode', '').strip() or None
        name_brand    = request.POST.get('name_brand', '').strip()
        name_category = request.POST.get('name_category', '').strip()
        name_color    = request.POST.get('name_color', '').strip()
        name_details  = request.POST.get('name_details', '').strip()
        name_size     = request.POST.get('name_size', '').strip()
        brand_id      = request.POST.get('brand') or None
        company_id    = request.POST.get('company') or None
        manufacturer  = request.POST.get('manufacturer', '').strip()
        department    = request.POST.get('department', '')
        unit          = request.POST.get('unit', 'piece')
        shelf_location = request.POST.get('shelf_location', '').strip()
        min_stock     = request.POST.get('min_stock_level', '0') or '0'
        opening_stock = request.POST.get('opening_stock', '0') or '0'
        description   = request.POST.get('description', '').strip()
        zoho_id       = request.POST.get('zoho_id', '').strip()
        retail_price  = request.POST.get('retail_price', '0') or '0'
        status        = request.POST.get('status', 'active')
        # برومو باك extras
        bundle_sku    = request.POST.get('bundle_sku', '').strip()
        components_json = request.POST.get('components_json', '[]')

        # validations
        if not sku:
            errors['sku'] = 'الكود مطلوب'
        elif Product.objects.filter(sku=sku).exists():
            errors['sku'] = 'الكود ده موجود قبل كده'

        if barcode and Product.objects.filter(barcode=barcode).exists():
            errors['barcode'] = f'الباركود ده مستخدم في صنف آخر'

        if not company_id:
            errors['company'] = 'الشركة مطلوبة'

        try:
            retail_price_val = Decimal(retail_price)
            if retail_price_val < 0:
                errors['retail_price'] = 'السعر لا يكون سالبًا'
        except InvalidOperation:
            errors['retail_price'] = 'سعر غير صالح'
            retail_price_val = Decimal('0')

        try:
            min_stock_val = int(min_stock)
            opening_stock_val = int(opening_stock)
            if min_stock_val < 0 or opening_stock_val < 0:
                errors['stock'] = 'القيم لا تكون سالبة'
        except ValueError:
            errors['stock'] = 'قيم غير صالحة'
            min_stock_val = opening_stock_val = 0

        comp_errors = []
        total_ratio = Decimal('0')
        components_data = []

        if ptype == 'promo_pack':
            if not bundle_sku:
                errors['bundle_sku'] = 'كود الباندل التلقائي مطلوب'
            elif Bundle.objects.filter(sku=bundle_sku).exists():
                errors['bundle_sku'] = 'كود الباندل ده موجود قبل كده'

            try:
                components_data = json.loads(components_json)
            except json.JSONDecodeError:
                comp_errors = ['بيانات المكوّنات غير صالحة']

            if not comp_errors:
                comp_errors, total_ratio = _validate_components(components_data)
                if not comp_errors and abs(total_ratio - 100) > Decimal('0.01'):
                    comp_errors.append(f'مجموع النسب دلوقتي {total_ratio}%، لازم يساوي 100%')

            if comp_errors:
                errors['components'] = comp_errors

        if not errors:
            with transaction.atomic():
                parts = [name_brand, name_category, name_color, name_details, name_size]
                name = ' '.join(p for p in parts if p)

                product = Product.objects.create(
                    product_type=ptype,
                    sku=sku,
                    barcode=barcode,
                    name=name,
                    name_brand=name_brand,
                    name_category=name_category,
                    name_color=name_color,
                    name_details=name_details,
                    name_size=name_size,
                    brand_id=brand_id,
                    company_id=company_id,
                    manufacturer=manufacturer,
                    department=department,
                    unit=unit,
                    shelf_location=shelf_location,
                    min_stock_level=min_stock_val,
                    opening_stock=opening_stock_val,
                    description=description,
                    zoho_id=zoho_id,
                    retail_price=retail_price_val,
                    status=status,
                    created_by=request.user,
                )

                # categories M2M
                cat_ids = request.POST.getlist('categories')
                if cat_ids:
                    product.categories.set(cat_ids)

                image = request.FILES.get('image')
                if image:
                    product.image = image
                    product.save(update_fields=['image'])

                _log_product(product, request.user, 'create')

                if ptype == 'promo_pack':
                    for row in components_data:
                        PromoPackComponent.objects.create(
                            promo_pack=product,
                            component_id=row['component_id'],
                            quantity=int(row['quantity']),
                            cost_ratio=Decimal(str(row['cost_ratio'])),
                        )
                    # الباندل التلقائي
                    bundle = Bundle.objects.create(
                        sku=bundle_sku,
                        name=name,
                        bundle_type='linked_promo',
                        promo_pack=product,
                        company_id=company_id,
                        department=department,
                        retail_price=retail_price_val,
                        created_by=request.user,
                    )
                    for row in components_data:
                        BundleComponent.objects.create(
                            bundle=bundle,
                            product_id=row['component_id'],
                            quantity=int(row['quantity']),
                        )
                    _log_bundle(bundle, request.user, 'create')

            return redirect('catalog:product_list')

        p = request.POST
        initial = {
            'sku': p.get('sku', suggested_sku),
            'barcode': p.get('barcode', ''),
            'name_brand': p.get('name_brand', ''),
            'name_category': p.get('name_category', ''),
            'name_color': p.get('name_color', ''),
            'name_details': p.get('name_details', ''),
            'name_size': p.get('name_size', ''),
            'manufacturer': p.get('manufacturer', ''),
            'department': p.get('department', ''),
            'unit': p.get('unit', 'piece'),
            'shelf_location': p.get('shelf_location', ''),
            'zoho_id': p.get('zoho_id', ''),
            'min_stock_level': p.get('min_stock_level', '0'),
            'opening_stock': p.get('opening_stock', '0'),
            'description': p.get('description', ''),
            'retail_price': p.get('retail_price', '0'),
            'status': p.get('status', 'active'),
            'product_type': p.get('product_type', 'individual'),
            'bundle_sku': p.get('bundle_sku', suggested_bundle_sku),
            'brand': p.get('brand', ''),
        }
        # re-render with errors
        return render(request, 'catalog/product_form.html', {
            'product': None, 'initial': initial, 'components': [],
            'companies': companies, 'brands': brands, 'categories': categories,
            'suggested_sku': suggested_sku, 'suggested_bundle_sku': suggested_bundle_sku,
            'products_individual': products_individual,
            'department_choices': DEPARTMENT_CHOICES,
            'selected_cat_ids': request.POST.getlist('categories'),
            'errors': errors,
        })

    initial = {
        'sku': suggested_sku, 'barcode': '', 'name_brand': '',
        'name_category': '', 'name_color': '', 'name_details': '', 'name_size': '',
        'manufacturer': '', 'department': '', 'unit': 'piece',
        'shelf_location': '', 'zoho_id': '', 'min_stock_level': '0',
        'opening_stock': '0', 'description': '', 'retail_price': '0',
        'status': 'active', 'product_type': 'individual',
        'bundle_sku': suggested_bundle_sku, 'brand': '',
    }
    return render(request, 'catalog/product_form.html', {
        'product': None, 'initial': initial, 'components': [],
        'companies': companies, 'brands': brands, 'categories': categories,
        'suggested_sku': suggested_sku, 'suggested_bundle_sku': suggested_bundle_sku,
        'products_individual': products_individual,
        'department_choices': DEPARTMENT_CHOICES,
        'selected_cat_ids': [],
        'errors': errors,
    })


# ─── product edit ─────────────────────────────────────────────────────────────

@login_required
def product_edit(request, pk):
    product    = get_object_or_404(Product, pk=pk)
    companies  = Company.objects.filter(is_active=True)
    brands     = Brand.objects.order_by('name')
    categories = Category.objects.order_by('name')
    components = list(product.components.select_related('component').all()) if product.product_type == 'promo_pack' else []
    products_individual = Product.objects.filter(
        product_type__in=['individual', 'individual_promo'], status='active'
    ).exclude(pk=pk).order_by('name')
    errors = {}

    if request.method == 'POST':
        barcode       = request.POST.get('barcode', '').strip() or None
        name_brand    = request.POST.get('name_brand', '').strip()
        name_category = request.POST.get('name_category', '').strip()
        name_color    = request.POST.get('name_color', '').strip()
        name_details  = request.POST.get('name_details', '').strip()
        name_size     = request.POST.get('name_size', '').strip()
        brand_id      = request.POST.get('brand') or None
        manufacturer  = request.POST.get('manufacturer', '').strip()
        department    = request.POST.get('department', '')
        unit          = request.POST.get('unit', 'piece')
        shelf_location = request.POST.get('shelf_location', '').strip()
        min_stock     = request.POST.get('min_stock_level', '0') or '0'
        description   = request.POST.get('description', '').strip()
        zoho_id       = request.POST.get('zoho_id', '').strip()
        retail_price  = request.POST.get('retail_price', '0') or '0'
        status        = request.POST.get('status', product.status)
        components_json = request.POST.get('components_json', '[]')

        if barcode and Product.objects.filter(barcode=barcode).exclude(pk=pk).exists():
            errors['barcode'] = 'الباركود ده مستخدم في صنف آخر'

        try:
            retail_price_val = Decimal(retail_price)
        except InvalidOperation:
            retail_price_val = product.retail_price
            errors['retail_price'] = 'سعر غير صالح'

        try:
            min_stock_val = int(min_stock)
        except ValueError:
            min_stock_val = product.min_stock_level

        comp_errors = []
        components_data = []
        if product.product_type == 'promo_pack':
            try:
                components_data = json.loads(components_json)
            except json.JSONDecodeError:
                comp_errors = ['بيانات المكوّنات غير صالحة']
            if not comp_errors:
                comp_errors, total_ratio = _validate_components(components_data)
                if not comp_errors and abs(total_ratio - 100) > Decimal('0.01'):
                    comp_errors.append(f'مجموع النسب دلوقتي {total_ratio}%، لازم يساوي 100%')
            if comp_errors:
                errors['components'] = comp_errors

        if not errors:
            with transaction.atomic():
                # track changes
                tracked = [
                    ('name_brand', product.name_brand, name_brand),
                    ('name_category', product.name_category, name_category),
                    ('name_color', product.name_color, name_color),
                    ('name_details', product.name_details, name_details),
                    ('name_size', product.name_size, name_size),
                    ('barcode', product.barcode, barcode),
                    ('retail_price', product.retail_price, retail_price_val),
                    ('min_stock_level', product.min_stock_level, min_stock_val),
                    ('unit', product.unit, unit),
                    ('shelf_location', product.shelf_location, shelf_location),
                    ('department', product.department, department),
                    ('status', product.status, status),
                ]
                changes = [(f, o, n) for f, o, n in tracked if str(o) != str(n)]

                parts = [name_brand, name_category, name_color, name_details, name_size]
                new_name = ' '.join(p for p in parts if p)

                product.barcode        = barcode
                product.name           = new_name
                product.name_brand     = name_brand
                product.name_category  = name_category
                product.name_color     = name_color
                product.name_details   = name_details
                product.name_size      = name_size
                product.brand_id       = brand_id
                product.manufacturer   = manufacturer
                product.department     = department
                product.unit           = unit
                product.shelf_location = shelf_location
                product.min_stock_level = min_stock_val
                product.description    = description
                product.zoho_id        = zoho_id
                product.retail_price   = retail_price_val
                product.status         = status
                product.updated_at     = timezone.now()
                image = request.FILES.get('image')
                if image:
                    product.image = image
                product.save()

                cat_ids = request.POST.getlist('categories')
                product.categories.set(cat_ids)

                for field, old, new in changes:
                    _log_product(product, request.user, 'update', field, old, new)

                if product.product_type == 'promo_pack' and components_data:
                    product.components.all().delete()
                    for row in components_data:
                        PromoPackComponent.objects.create(
                            promo_pack=product,
                            component_id=row['component_id'],
                            quantity=int(row['quantity']),
                            cost_ratio=Decimal(str(row['cost_ratio'])),
                        )
                    if changes or components_data:
                        _log_product(product, request.user, 'update', 'components', '', 'تم تحديث المكوّنات')

            return redirect('catalog:product_view', pk=pk)

        components = list(product.components.select_related('component').all())
        p2 = request.POST
        initial2 = {
            'barcode': p2.get('barcode', product.barcode or ''),
            'name_brand': p2.get('name_brand', product.name_brand),
            'name_category': p2.get('name_category', product.name_category),
            'name_color': p2.get('name_color', product.name_color),
            'name_details': p2.get('name_details', product.name_details),
            'name_size': p2.get('name_size', product.name_size),
            'manufacturer': p2.get('manufacturer', product.manufacturer),
            'department': p2.get('department', product.department),
            'unit': p2.get('unit', product.unit),
            'shelf_location': p2.get('shelf_location', product.shelf_location),
            'zoho_id': p2.get('zoho_id', product.zoho_id or ''),
            'min_stock_level': p2.get('min_stock_level', str(product.min_stock_level)),
            'description': p2.get('description', product.description),
            'retail_price': p2.get('retail_price', str(product.retail_price)),
            'status': p2.get('status', product.status),
            'brand': p2.get('brand', str(product.brand_id or '')),
        }
        return render(request, 'catalog/product_form.html', {
            'product': product, 'initial': initial2,
            'companies': companies, 'brands': brands,
            'categories': categories, 'components': components,
            'products_individual': products_individual,
            'department_choices': DEPARTMENT_CHOICES,
            'selected_cat_ids': request.POST.getlist('categories'),
            'errors': errors,
        })

    initial_edit = {
        'barcode': product.barcode or '',
        'name_brand': product.name_brand, 'name_category': product.name_category,
        'name_color': product.name_color, 'name_details': product.name_details,
        'name_size': product.name_size, 'manufacturer': product.manufacturer,
        'department': product.department, 'unit': product.unit,
        'shelf_location': product.shelf_location, 'zoho_id': product.zoho_id or '',
        'min_stock_level': str(product.min_stock_level),
        'description': product.description,
        'retail_price': str(product.retail_price),
        'status': product.status,
        'brand': str(product.brand_id or ''),
    }
    return render(request, 'catalog/product_form.html', {
        'product': product, 'initial': initial_edit,
        'companies': companies, 'brands': brands,
        'categories': categories, 'components': components,
        'products_individual': products_individual,
        'department_choices': DEPARTMENT_CHOICES,
        'selected_cat_ids': [str(c.pk) for c in product.categories.all()],
        'errors': errors,
    })


# ─── product view ─────────────────────────────────────────────────────────────

@login_required
def product_view(request, pk):
    product    = get_object_or_404(Product.objects.select_related('company', 'brand'), pk=pk)
    components = list(product.components.select_related('component').all()) if product.product_type == 'promo_pack' else []
    audit_logs = product.audit_logs.select_related('user').all()
    total_ratio = sum(c.cost_ratio for c in components)
    return render(request, 'catalog/product_view.html', {
        'product': product, 'components': components, 'audit_logs': audit_logs,
        'total_ratio': total_ratio,
    })


# ─── product toggle status ────────────────────────────────────────────────────

@login_required
def product_toggle(request, pk):
    if request.method != 'POST':
        return JsonResponse({'error': 'method not allowed'}, status=405)
    product = get_object_or_404(Product, pk=pk)
    old_status = product.status
    new_status = 'suspended' if product.status == 'active' else 'active'
    reason = request.POST.get('reason', '')
    product.status = new_status
    product.updated_at = timezone.now()
    product.save(update_fields=['status', 'updated_at'])
    action = 'suspend' if new_status == 'suspended' else 'activate'
    _log_product(product, request.user, action, 'status', old_status, f'{new_status} — {reason}')
    return JsonResponse({'ok': True, 'new_status': new_status})


# ─── brand add (AJAX inline) ──────────────────────────────────────────────────

@login_required
def brand_add(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'method not allowed'}, status=405)
    name       = request.POST.get('name', '').strip()
    company_id = request.POST.get('company_id')
    if not name or not company_id:
        return JsonResponse({'error': 'الاسم والشركة مطلوبان'}, status=400)
    brand, created = Brand.objects.get_or_create(name=name, company_id=company_id)
    return JsonResponse({'id': brand.pk, 'name': brand.name, 'created': created})


# ─── category add (AJAX inline) ───────────────────────────────────────────────

@login_required
def category_add(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'method not allowed'}, status=405)
    name       = request.POST.get('name', '').strip()
    company_id = request.POST.get('company_id')
    if not name or not company_id:
        return JsonResponse({'error': 'الاسم والشركة مطلوبان'}, status=400)
    cat, created = Category.objects.get_or_create(name=name, company_id=company_id)
    return JsonResponse({'id': cat.pk, 'name': cat.name, 'created': created})


# ─── suggest SKU (AJAX) ───────────────────────────────────────────────────────

@login_required
def suggest_sku(request):
    prefix = request.GET.get('prefix', 'SHA')
    return JsonResponse({'sku': _next_sku(prefix)})


# ─── export products ──────────────────────────────────────────────────────────

@login_required
def product_export(request):
    qs = Product.objects.select_related('company', 'brand').order_by('sku')
    q       = request.GET.get('q', '').strip()
    ptype   = request.GET.get('type', '')
    company = request.GET.get('company', '')
    brand   = request.GET.get('brand', '')
    status  = request.GET.get('status', '')

    if q:
        qs = qs.filter(Q(sku__icontains=q) | Q(name__icontains=q) | Q(barcode__icontains=q))
    if ptype:
        qs = qs.filter(product_type=ptype)
    if company:
        qs = qs.filter(company_id=company)
    if brand:
        qs = qs.filter(brand_id=brand)
    if status:
        qs = qs.filter(status=status)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'الأصناف'
    ws.sheet_view.rightToLeft = True

    headers = ['الكود (SKU)', 'الباركود', 'الاسم', 'النوع', 'البراند',
               'الشركة', 'القسم', 'الوحدة', 'سعر الجمهور', 'الحالة', 'مكوّنات البرومو باك']
    ws.append(headers)

    from openpyxl.styles import PatternFill, Font, Alignment
    header_fill = PatternFill(fill_type='solid', fgColor='0f2318')
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = Font(color='FFFFFF', bold=True)
        cell.alignment = Alignment(horizontal='center')

    type_map = dict(Product._meta.get_field('product_type').choices)
    status_map = dict(Product._meta.get_field('status').choices)

    for p in qs:
        comps_str = ''
        if p.product_type == 'promo_pack':
            parts = []
            for c in p.components.select_related('component').all():
                parts.append(f'{c.component.sku}×{c.quantity}@{c.cost_ratio}%')
            comps_str = ' | '.join(parts)
        ws.append([
            p.sku, p.barcode or '', p.name,
            type_map.get(p.product_type, p.product_type),
            p.brand.name if p.brand else '',
            p.company.name_ar, p.department, p.unit,
            float(p.retail_price),
            status_map.get(p.status, p.status),
            comps_str,
        ])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    response = HttpResponse(buf, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="products.xlsx"'
    return response


# ─── import products ──────────────────────────────────────────────────────────

@login_required
def product_import(request):
    if request.method != 'POST' or 'file' not in request.FILES:
        return JsonResponse({'error': 'ملف مطلوب'}, status=400)

    f = request.FILES['file']
    if not f.name.endswith(('.xlsx', '.xls', '.csv')):
        return JsonResponse({'error': 'يُقبل xlsx و csv فقط'}, status=400)

    try:
        wb = openpyxl.load_workbook(f, read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
    except Exception as e:
        return JsonResponse({'error': f'خطأ في قراءة الملف: {e}'}, status=400)

    if len(rows) < 2:
        return JsonResponse({'error': 'الملف فاضي'}, status=400)

    header = [str(c).strip() if c else '' for c in rows[0]]
    COL = {h: i for i, h in enumerate(header)}

    def col(row, name, default=''):
        idx = COL.get(name)
        if idx is None:
            return default
        v = row[idx]
        return str(v).strip() if v is not None else default

    created_list = []
    skipped = []
    errors_list = []

    type_reverse = {'فردي': 'individual', 'برومو باك': 'promo_pack', 'فردي برومو': 'individual_promo'}
    unit_reverse = {'قطعة': 'piece', 'علبة': 'box', 'كرتونة': 'carton'}

    with transaction.atomic():
        for i, row in enumerate(rows[1:], 2):
            sku     = col(row, 'الكود (SKU)') or col(row, 'SKU')
            barcode = col(row, 'الباركود') or None
            name    = col(row, 'الاسم')
            ptype   = type_reverse.get(col(row, 'النوع'), 'individual')
            company_name = col(row, 'الشركة')
            price   = col(row, 'سعر الجمهور', '0')

            if not sku:
                errors_list.append({'row': i, 'msg': 'الكود فاضي'})
                continue
            if Product.objects.filter(sku=sku).exists():
                skipped.append({'row': i, 'sku': sku, 'reason': 'الكود موجود من قبل'})
                continue
            if barcode and Product.objects.filter(barcode=barcode).exists():
                errors_list.append({'row': i, 'msg': f'الباركود {barcode} مستخدم'})
                continue

            company = Company.objects.filter(name_ar=company_name).first()
            if not company:
                errors_list.append({'row': i, 'msg': f'الشركة "{company_name}" غير موجودة'})
                continue

            try:
                retail_price = Decimal(price) if price else Decimal('0')
            except InvalidOperation:
                retail_price = Decimal('0')

            Product.objects.create(
                sku=sku, barcode=barcode, name=name,
                product_type=ptype, company=company,
                retail_price=retail_price,
                created_by=request.user,
            )
            created_list.append({'row': i, 'sku': sku, 'name': name})

    return JsonResponse({
        'ok': True,
        'created': len(created_list),
        'skipped': len(skipped),
        'errors': len(errors_list),
        'created_list': created_list,
        'skipped_list': skipped,
        'errors_list': errors_list,
    })


# ─── bundle list ──────────────────────────────────────────────────────────────

@login_required
def bundle_list(request):
    qs = Bundle.objects.select_related('company', 'promo_pack').order_by('-created_at')

    q       = request.GET.get('q', '').strip()
    btype   = request.GET.get('type', '')
    company = request.GET.get('company', '')
    status  = request.GET.get('status', '')

    # Default to active company when no explicit filter
    if not company:
        active_co = request.session.get('active_company_id', 0)
        if active_co and active_co != 0:
            company = str(active_co)

    if q:
        qs = qs.filter(Q(sku__icontains=q) | Q(name__icontains=q))
    if btype:
        qs = qs.filter(bundle_type=btype)
    if company:
        qs = qs.filter(company_id=company)
    if status:
        qs = qs.filter(status=status)

    companies = Company.objects.filter(is_active=True)
    suggested_sku = _next_bundle_sku()
    products_individual = Product.objects.filter(
        product_type__in=['individual', 'individual_promo'], status='active'
    ).order_by('name')

    return render(request, 'catalog/bundle_list.html', {
        'bundles': qs,
        'companies': companies,
        'products_individual': products_individual,
        'suggested_sku': suggested_sku,
        'filters': {'q': q, 'type': btype, 'company': company, 'status': status},
    })


# ─── bundle add (AJAX POST from list drawer) ─────────────────────────────────

@login_required
def bundle_add(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'method not allowed'}, status=405)

    sku        = request.POST.get('sku', '').strip()
    name       = request.POST.get('name', '').strip()
    btype      = request.POST.get('bundle_type', 'standard')
    company_id = request.POST.get('company') or None
    department = request.POST.get('department', '')
    description = request.POST.get('description', '')
    discount   = request.POST.get('discount_pct', '0') or '0'
    retail     = request.POST.get('retail_price', '0') or '0'
    comps_json = request.POST.get('components_json', '[]')

    errors = {}

    if not sku:
        errors['sku'] = 'الكود مطلوب'
    elif Bundle.objects.filter(sku=sku).exists():
        errors['sku'] = 'الكود ده موجود قبل كده'

    if not name:
        errors['name'] = 'الاسم مطلوب'
    if not company_id:
        errors['company'] = 'الشركة مطلوبة'

    try:
        discount_val = Decimal(discount)
        if discount_val < 0:
            errors['discount'] = 'الخصم لا يكون سالبًا'
    except InvalidOperation:
        discount_val = Decimal('0')

    try:
        retail_val = Decimal(retail)
    except InvalidOperation:
        retail_val = Decimal('0')

    try:
        comps_data = json.loads(comps_json)
    except json.JSONDecodeError:
        comps_data = []
        errors['components'] = ['بيانات المكوّنات غير صالحة']

    if not comps_data and 'components' not in errors:
        errors['components'] = ['لازم تضيف مكوّن واحد على الأقل']

    for i, row in enumerate(comps_data, 1):
        qty = row.get('quantity', 0)
        pid = row.get('product_id')
        try:
            if int(qty) <= 0:
                errors[f'comp_{i}'] = f'الصف {i}: الكمية لازم تكون أكبر من صفر'
        except (ValueError, TypeError):
            errors[f'comp_{i}'] = f'الصف {i}: كمية غير صالحة'
        if pid:
            try:
                p = Product.objects.get(pk=pid)
                if p.product_type not in ('individual', 'individual_promo'):
                    errors[f'comp_type_{i}'] = f'الصف {i}: المكوّنات لازم تكون أصناف فردية'
            except Product.DoesNotExist:
                errors[f'comp_pid_{i}'] = f'الصف {i}: الصنف غير موجود'

    if errors:
        return JsonResponse({'ok': False, 'errors': errors})

    with transaction.atomic():
        bundle = Bundle.objects.create(
            sku=sku, name=name, bundle_type=btype,
            company_id=company_id, department=department,
            description=description, discount_pct=discount_val,
            retail_price=retail_val, created_by=request.user,
        )
        for row in comps_data:
            BundleComponent.objects.create(
                bundle=bundle,
                product_id=row['product_id'],
                quantity=int(row['quantity']),
            )
        _log_bundle(bundle, request.user, 'create')

    return JsonResponse({'ok': True, 'redirect': f'/inventory/products/bundles/{bundle.pk}/'})


# ─── bundle view ──────────────────────────────────────────────────────────────

@login_required
def bundle_view(request, pk):
    bundle     = get_object_or_404(Bundle.objects.select_related('company', 'promo_pack'), pk=pk)
    components = bundle.bundle_components.select_related('product').all()
    audit_logs = bundle.audit_logs.select_related('user').all()
    comp_rows  = [(c, c.product.retail_price * c.quantity) for c in components]
    total      = sum(line for _, line in comp_rows)
    final      = total * (1 - bundle.discount_pct / 100)
    return render(request, 'catalog/bundle_view.html', {
        'bundle': bundle, 'comp_rows': comp_rows,
        'audit_logs': audit_logs,
        'total_price': total, 'final_price': final,
    })


# ─── bundle edit ─────────────────────────────────────────────────────────────

@login_required
def bundle_edit(request, pk):
    bundle     = get_object_or_404(Bundle, pk=pk)
    components = bundle.bundle_components.select_related('product').all()
    products_individual = Product.objects.filter(
        product_type__in=['individual', 'individual_promo'], status='active'
    ).order_by('name')
    errors = {}

    if request.method == 'POST':
        name       = request.POST.get('name', '').strip()
        department = request.POST.get('department', '')
        description = request.POST.get('description', '')
        discount   = request.POST.get('discount_pct', '0') or '0'
        retail     = request.POST.get('retail_price', '0') or '0'
        status     = request.POST.get('status', bundle.status)
        comps_json = request.POST.get('components_json', '[]')

        if not name:
            errors['name'] = 'الاسم مطلوب'

        try:
            discount_val = Decimal(discount)
            if discount_val < 0:
                errors['discount'] = 'الخصم لا يكون سالبًا'
        except InvalidOperation:
            discount_val = bundle.discount_pct

        try:
            retail_val = Decimal(retail)
            if retail_val < 0:
                errors['retail_price'] = 'السعر لا يكون سالبًا'
        except InvalidOperation:
            retail_val = bundle.retail_price

        try:
            comps_data = json.loads(comps_json)
        except json.JSONDecodeError:
            comps_data = []
            errors['components'] = ['بيانات المكوّنات غير صالحة']

        if not comps_data and 'components' not in errors:
            errors['components'] = ['لازم تضيف مكوّن واحد على الأقل']

        if not errors:
            with transaction.atomic():
                tracked = [
                    ('name', bundle.name, name),
                    ('discount_pct', bundle.discount_pct, discount_val),
                    ('retail_price', bundle.retail_price, retail_val),
                    ('status', bundle.status, status),
                ]
                changes = [(f, o, n) for f, o, n in tracked if str(o) != str(n)]

                bundle.name        = name
                bundle.department  = department
                bundle.description = description
                bundle.discount_pct = discount_val
                bundle.retail_price = retail_val
                bundle.status      = status
                bundle.updated_at  = timezone.now()
                bundle.save()

                if bundle.bundle_type == 'standard':
                    bundle.bundle_components.all().delete()
                    for row in comps_data:
                        BundleComponent.objects.create(
                            bundle=bundle,
                            product_id=row['product_id'],
                            quantity=int(row['quantity']),
                        )

                for field, old, new in changes:
                    _log_bundle(bundle, request.user, 'update', field, old, new)

            return redirect('catalog:bundle_view', pk=pk)

        components = bundle.bundle_components.select_related('product').all()
        return render(request, 'catalog/bundle_edit.html', {
            'bundle': bundle, 'components': components,
            'products_individual': products_individual, 'errors': errors,
            'post': request.POST,
        })

    return render(request, 'catalog/bundle_edit.html', {
        'bundle': bundle, 'components': components,
        'products_individual': products_individual, 'errors': errors,
    })


# ─── bundle toggle ────────────────────────────────────────────────────────────

@login_required
def bundle_toggle(request, pk):
    if request.method != 'POST':
        return JsonResponse({'error': 'method not allowed'}, status=405)
    bundle = get_object_or_404(Bundle, pk=pk)
    old_status = bundle.status
    new_status = 'suspended' if bundle.status == 'active' else 'active'
    bundle.status = new_status
    bundle.updated_at = timezone.now()
    bundle.save(update_fields=['status', 'updated_at'])
    action = 'suspend' if new_status == 'suspended' else 'activate'
    _log_bundle(bundle, request.user, action, 'status', old_status, new_status)
    return JsonResponse({'ok': True, 'new_status': new_status})


# ─── bundle export ────────────────────────────────────────────────────────────

@login_required
def bundle_export(request):
    qs = Bundle.objects.select_related('company').order_by('sku')

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'الباندلز'
    ws.sheet_view.rightToLeft = True

    headers = ['كود الباندل', 'الاسم', 'النوع', 'عدد المكوّنات', 'السعر', 'الشركة', 'الحالة']
    ws.append(headers)

    from openpyxl.styles import PatternFill, Font, Alignment
    header_fill = PatternFill(fill_type='solid', fgColor='0f2318')
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = Font(color='FFFFFF', bold=True)
        cell.alignment = Alignment(horizontal='center')

    type_map = dict(Bundle._meta.get_field('bundle_type').choices)
    status_map = dict(Bundle._meta.get_field('status').choices)

    for b in qs:
        ws.append([
            b.sku, b.name,
            type_map.get(b.bundle_type, b.bundle_type),
            b.bundle_components.count(),
            float(b.retail_price),
            b.company.name_ar,
            status_map.get(b.status, b.status),
        ])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    response = HttpResponse(buf, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="bundles.xlsx"'
    return response
