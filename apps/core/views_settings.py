from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from django.db import transaction
from django.contrib import messages
from django.views.decorators.http import require_POST
import json
import io
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from .models import User, Role, RolePermission, Company, Warehouse, Platform, UserManager

MONTHS = [
    (1, 'يناير'), (2, 'فبراير'), (3, 'مارس'), (4, 'أبريل'),
    (5, 'مايو'), (6, 'يونيو'), (7, 'يوليو'), (8, 'أغسطس'),
    (9, 'سبتمبر'), (10, 'أكتوبر'), (11, 'نوفمبر'), (12, 'ديسمبر'),
]

PALETTE_COLORS = [
    '#1a3a6b', '#2563eb', '#0ea5e9', '#0d9488', '#2a7a4f', '#16a34a',
    '#84cc16', '#eab308', '#f97316', '#c0541e', '#ef4444', '#dc2626',
    '#9333ea', '#7c3aed', '#db2777', '#be185d', '#64748b', '#374151',
    '#111827', '#78716c',
]


# ─── USERS ────────────────────────────────────────────────────────────────────

PAGES = [
    ('sales',      'المبيعات'),
    ('purchasing', 'المشتريات'),
    ('inventory',  'المخزون'),
    ('pricing',    'التسعير'),
    ('accounting', 'المحاسبة'),
    ('reports',    'التقارير'),
    ('settings',   'الإعدادات'),
]
PAGE_ACTIONS = ['view', 'create', 'edit', 'post']
EXTRA_ACTIONS = ['reverse', 'export', 'approve']

# Module-level permissions (for user form UI)
MODULES = [
    {'key': 'dashboard', 'label': 'الداشبورد',  'count': 4},
    {'key': 'inventory', 'label': 'المخازن',     'count': 9},
    {'key': 'pricing',   'label': 'التسعير',     'count': 3},
    {'key': 'purchasing','label': 'المشتريات',   'count': 5},
    {'key': 'accounting','label': 'الحسابات',    'count': 9},
    {'key': 'reports',   'label': 'التقارير',    'count': 16},
    {'key': 'settings',  'label': 'الإعدادات',  'count': 4},
]

LEVEL_ACTIONS = {
    '0': [],
    '1': ['view'],
    '2': ['view', 'create', 'edit'],
    '3': ['view', 'create', 'edit', 'post'],
}


def compute_module_levels(perm_map):
    levels = {}
    for mod in MODULES:
        mk = mod['key']
        if f'{mk}__post' in perm_map:
            levels[mk] = '3'
        elif f'{mk}__create' in perm_map or f'{mk}__edit' in perm_map:
            levels[mk] = '2'
        elif f'{mk}__view' in perm_map:
            levels[mk] = '1'
        else:
            levels[mk] = '0'
    return levels


def build_perms_from_post(data):
    perms = set()
    for mod in MODULES:
        mk = mod['key']
        level = data.get(f'module_level_{mk}', '0')
        for action in LEVEL_ACTIONS.get(level, []):
            perms.add(f'{mk}__{action}')
    if data.get('extra_approve'):
        perms.add('global__approve')
    if data.get('extra_reverse'):
        perms.add('global__reverse')
    if data.get('extra_cost'):
        perms.add('global__export')
    return perms


def compute_module_summary(user):
    if not user.role_id:
        return ""
    perms = {rp.page_key for rp in user.role.permissions.all() if rp.action == 'view'}
    mod_labels = {m['key']: m['label'] for m in MODULES}
    accessible = [mod_labels[mk] for mk in mod_labels if mk in perms]
    if not accessible:
        return ""
    if len(accessible) >= len(MODULES):
        return f"{len(MODULES)} موديولات"
    return "، ".join(accessible[:2]) + ("..." if len(accessible) > 2 else "")


@login_required
def users_list(request):
    qs = User.objects.select_related('role', 'company_scope').prefetch_related('role__permissions').order_by('full_name')
    search = request.GET.get('search', '').strip()
    role_id = request.GET.get('role_id', '')
    company_id = request.GET.get('company_id', '')
    status = request.GET.get('status', '')
    if search:
        qs = qs.filter(full_name__icontains=search) | qs.filter(email__icontains=search)
        qs = qs.order_by('full_name')
    if role_id:
        qs = qs.filter(role_id=role_id)
    if company_id:
        qs = qs.filter(company_scope_id=company_id)
    if status == 'active':
        qs = qs.filter(is_active=True)
    elif status == 'inactive':
        qs = qs.filter(is_active=False)
    users = list(qs)
    for u in users:
        u.module_summary = compute_module_summary(u)
    roles = Role.objects.all()
    companies = Company.objects.filter(is_active=True)
    active_count = sum(1 for u in users if u.is_active)
    return render(request, 'core/settings/users.html', {
        'users': users,
        'roles': roles,
        'companies': companies,
        'users_active_count': active_count,
        'users_inactive_count': len(users) - active_count,
        'section': 'users',
    })


@login_required
def user_add(request):
    if request.method == 'POST':
        return _save_user(request, None)
    roles = Role.objects.all()
    companies = Company.objects.filter(is_active=True)
    return render(request, 'core/settings/user_form.html', {
        'obj': None, 'roles': roles, 'companies': companies,
        'modules': MODULES, 'module_levels': {m['key']: '0' for m in MODULES},
        'extra_approve': False, 'extra_reverse': False, 'extra_cost': False,
        'init_full_name': '', 'init_email': '', 'init_mobile': '',
        'init_job_title': '', 'init_role_id': '', 'init_company_scope_id': '',
        'section': 'users', 'editing': False, 'errors': {},
    })


@login_required
def user_edit(request, pk):
    user = get_object_or_404(User, pk=pk)
    if request.method == 'POST':
        return _save_user(request, user)
    roles = Role.objects.all()
    companies = Company.objects.filter(is_active=True)
    perm_map = {}
    if user.role_id:
        for rp in RolePermission.objects.filter(role=user.role):
            perm_map[f"{rp.page_key}__{rp.action}"] = True
    module_levels = compute_module_levels(perm_map)
    return render(request, 'core/settings/user_form.html', {
        'obj': user, 'roles': roles, 'companies': companies,
        'modules': MODULES, 'module_levels': module_levels,
        'extra_approve': 'global__approve' in perm_map,
        'extra_reverse': 'global__reverse' in perm_map,
        'extra_cost': 'global__export' in perm_map,
        'init_full_name': user.full_name, 'init_email': user.email,
        'init_mobile': user.mobile or '', 'init_job_title': user.job_title or '',
        'init_role_id': str(user.role_id) if user.role_id else '',
        'init_company_scope_id': str(user.company_scope_id) if user.company_scope_id else '',
        'section': 'users', 'editing': True, 'errors': {},
    })


def _save_user(request, user):
    data = request.POST
    full_name = data.get('full_name', '').strip()
    email = data.get('email', '').strip()
    mobile = data.get('mobile', '').strip()
    job_title = data.get('job_title', '').strip()
    role_id = data.get('role_id') or None
    company_scope_id = data.get('company_scope_id') or None

    errors = {}
    if not full_name:
        errors['full_name'] = 'الاسم مطلوب'
    if not email:
        errors['email'] = 'البريد الإلكتروني مطلوب'
    elif User.objects.filter(email=email).exclude(pk=user.pk if user else None).exists():
        errors['email'] = 'البريد الإلكتروني مستخدم من قبل'

    module_levels = {m['key']: data.get(f"module_level_{m['key']}", '0') for m in MODULES}

    if errors:
        roles = Role.objects.all()
        companies = Company.objects.filter(is_active=True)
        return render(request, 'core/settings/user_form.html', {
            'obj': user, 'roles': roles, 'companies': companies,
            'modules': MODULES, 'module_levels': module_levels,
            'extra_approve': bool(data.get('extra_approve')),
            'extra_reverse': bool(data.get('extra_reverse')),
            'extra_cost': bool(data.get('extra_cost')),
            'errors': errors,
            'init_full_name': full_name, 'init_email': email,
            'init_mobile': mobile, 'init_job_title': job_title,
            'init_role_id': str(role_id) if role_id else '',
            'init_company_scope_id': str(company_scope_id) if company_scope_id else '',
            'section': 'users', 'editing': user is not None,
        })

    submitted_perms = build_perms_from_post(data)

    with transaction.atomic():
        if user is None:
            temp_pass = UserManager.generate_temp_password()
            u = User(email=email, full_name=full_name)
            u.set_password(temp_pass)
            u.must_change_password = True
            user = u

        user.email = email
        user.full_name = full_name
        user.mobile = mobile
        user.job_title = job_title
        user.company_scope_id = company_scope_id
        user.updated_at = timezone.now()

        # Check if permissions differ from selected role
        role_perms = set()
        if role_id:
            for rp in RolePermission.objects.filter(role_id=role_id):
                role_perms.add(f"{rp.page_key}__{rp.action}")

        if submitted_perms and submitted_perms != role_perms:
            # Create user-specific role
            safe_email = email.replace('@', '_').replace('.', '_')
            custom_name = f"_custom_{safe_email}"
            custom_role, _ = Role.objects.get_or_create(
                name=custom_name,
                defaults={'description': f'صلاحيات مخصصة لـ {full_name}'}
            )
            custom_role.permissions.all().delete()
            for perm_key in submitted_perms:
                parts = perm_key.split('__', 1)
                if len(parts) == 2:
                    RolePermission.objects.create(role=custom_role, page_key=parts[0], action=parts[1])
            user.role = custom_role
        else:
            user.role_id = role_id

        user.save()

    action = data.get('action', 'save')
    messages.success(request, f'تم حفظ المستخدم {full_name} بنجاح')
    if action == 'add_another':
        return redirect('settings:user_add')
    return redirect('settings:users')


@login_required
def user_toggle_active(request, pk):
    if request.method != 'POST':
        return JsonResponse({'error': 'method not allowed'}, status=405)
    user = get_object_or_404(User, pk=pk)
    user.is_active = not user.is_active
    user.updated_at = timezone.now()
    user.save(update_fields=['is_active', 'updated_at'])
    return JsonResponse({'active': user.is_active})


@login_required
@require_POST
def user_reset_password(request, pk):
    user = get_object_or_404(User, pk=pk)
    new_pass = UserManager.generate_temp_password()
    user.set_password(new_pass)
    user.must_change_password = True
    user.failed_attempts = 0
    user.locked_until = None
    user.updated_at = timezone.now()
    user.save(update_fields=['password', 'must_change_password', 'failed_attempts', 'locked_until', 'updated_at'])
    return JsonResponse({'ok': True, 'password': new_pass, 'name': user.full_name})


@login_required
def users_export(request):
    # Build queryset with same filters as users_list
    qs = User.objects.select_related('role', 'company_scope').order_by('full_name')
    search = request.GET.get('search', '').strip()
    role_id = request.GET.get('role_id', '')
    company_id = request.GET.get('company_id', '')
    status = request.GET.get('status', '')
    if search:
        qs = (User.objects.filter(full_name__icontains=search) |
              User.objects.filter(email__icontains=search)).select_related('role', 'company_scope').order_by('full_name')
    if role_id:
        qs = qs.filter(role_id=role_id)
    if company_id:
        qs = qs.filter(company_scope_id=company_id)
    if status == 'active':
        qs = qs.filter(is_active=True)
    elif status == 'inactive':
        qs = qs.filter(is_active=False)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'المستخدمون'
    ws.sheet_view.rightToLeft = True

    # Header style
    hdr_fill = PatternFill('solid', fgColor='0f2318')
    hdr_font = Font(bold=True, color='FFFFFF', size=11)
    hdr_align = Alignment(horizontal='center', vertical='center', wrap_text=True)
    thin = Side(style='thin', color='CCCCCC')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    headers = ['الاسم الكامل', 'الإيميل', 'الموبايل', 'الوظيفة', 'الدور', 'الشركة', 'الحالة', 'آخر دخول']
    col_widths = [25, 30, 15, 20, 20, 20, 10, 20]

    for col, (hdr, w) in enumerate(zip(headers, col_widths), 1):
        cell = ws.cell(row=1, column=col, value=hdr)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = hdr_align
        cell.border = border
        ws.column_dimensions[get_column_letter(col)].width = w

    ws.row_dimensions[1].height = 28

    # Data rows
    row_fill_even = PatternFill('solid', fgColor='F7FAF8')
    data_align = Alignment(horizontal='right', vertical='center')

    for row_idx, u in enumerate(qs, 2):
        fill = row_fill_even if row_idx % 2 == 0 else None
        values = [
            u.full_name,
            u.email,
            u.mobile or '',
            u.job_title or '',
            u.role.name if u.role else '',
            u.company_scope.name_ar if u.company_scope else 'كل الشركات',
            'نشط' if u.is_active else 'موقوف',
            u.last_login_at.strftime('%Y/%m/%d %H:%M') if u.last_login_at else '',
        ]
        for col, val in enumerate(values, 1):
            cell = ws.cell(row=row_idx, column=col, value=val)
            cell.alignment = data_align
            cell.border = border
            if fill:
                cell.fill = fill
        ws.row_dimensions[row_idx].height = 22

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    fname = f'users_{timezone.now().strftime("%Y%m%d_%H%M")}.xlsx'
    response = HttpResponse(
        output.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{fname}"'
    return response


@login_required
def users_import(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST only'}, status=405)

    f = request.FILES.get('file')
    if not f:
        return JsonResponse({'ok': False, 'error': 'لم يتم رفع ملف'})

    ext = f.name.rsplit('.', 1)[-1].lower()
    if ext not in ('xlsx', 'xls', 'csv'):
        return JsonResponse({'ok': False, 'error': 'صيغة الملف غير مدعومة. استخدم xlsx أو csv'})

    rows = []
    if ext == 'csv':
        import csv, codecs
        reader = csv.DictReader(codecs.iterdecode(f, 'utf-8-sig'))
        rows = list(reader)
    else:
        wb = openpyxl.load_workbook(f, read_only=True, data_only=True)
        ws = wb.active
        headers = [str(c.value or '').strip() for c in next(ws.iter_rows(min_row=1, max_row=1))]
        for row in ws.iter_rows(min_row=2, values_only=True):
            rows.append(dict(zip(headers, row)))
        wb.close()

    created, skipped, errors_list = [], [], []

    # Column aliases (Arabic & English)
    def pick(row, *keys):
        for k in keys:
            v = row.get(k)
            if v is not None and str(v).strip():
                return str(v).strip()
        return ''

    all_roles = {r.name: r for r in Role.objects.all()}
    all_companies = {c.name_ar: c for c in Company.objects.filter(is_active=True)}
    all_companies.update({c.code: c for c in Company.objects.filter(is_active=True)})

    with transaction.atomic():
        for i, row in enumerate(rows, 2):
            email = pick(row, 'الإيميل', 'email', 'Email', 'البريد الإلكتروني')
            full_name = pick(row, 'الاسم الكامل', 'الاسم', 'name', 'full_name', 'Name')
            if not email or not full_name:
                errors_list.append(f'صف {i}: الاسم والإيميل مطلوبان')
                continue
            if User.objects.filter(email=email).exists():
                skipped.append(email)
                continue
            mobile = pick(row, 'الموبايل', 'mobile', 'Phone')
            job_title = pick(row, 'الوظيفة', 'job_title', 'Title')
            role_name = pick(row, 'الدور', 'role', 'Role')
            company_name = pick(row, 'الشركة', 'company', 'Company')

            temp_pass = UserManager.generate_temp_password()
            u = User(
                email=email,
                full_name=full_name,
                mobile=mobile,
                job_title=job_title,
                must_change_password=True,
                role=all_roles.get(role_name),
                company_scope=all_companies.get(company_name),
            )
            u.set_password(temp_pass)
            u.save()
            created.append({'name': full_name, 'email': email, 'password': temp_pass})

    return JsonResponse({
        'ok': True,
        'created': created,
        'skipped': skipped,
        'errors': errors_list,
    })


# ─── ROLES ────────────────────────────────────────────────────────────────────

@login_required
def roles_list(request):
    roles = Role.objects.prefetch_related('permissions').order_by('name')
    return render(request, 'core/settings/roles.html', {
        'roles': roles,
        'section': 'roles',
    })


@login_required
def role_add(request):
    if request.method == 'POST':
        return _save_role(request, None)
    return render(request, 'core/settings/role_form.html', {
        'obj': None,
        'perm_map': {},
        'pages': PAGES,
        'page_actions': PAGE_ACTIONS,
        'extra_actions': EXTRA_ACTIONS,
        'section': 'roles',
        'editing': False,
    })


@login_required
def role_edit(request, pk):
    role = get_object_or_404(Role, pk=pk)
    if request.method == 'POST':
        return _save_role(request, role)
    perm_map = {
        f"{rp.page_key}__{rp.action}": True
        for rp in role.permissions.all()
    }
    return render(request, 'core/settings/role_form.html', {
        'obj': role,
        'pages': PAGES,
        'page_actions': PAGE_ACTIONS,
        'extra_actions': EXTRA_ACTIONS,
        'perm_map': perm_map,
        'section': 'roles',
        'editing': True,
    })


def _save_role(request, role):
    name = request.POST.get('name', '').strip()
    description = request.POST.get('description', '').strip()
    errors = {}
    if not name:
        errors['name'] = 'اسم الدور مطلوب'
    elif Role.objects.filter(name=name).exclude(pk=role.pk if role else None).exists():
        errors['name'] = 'اسم الدور مستخدم من قبل'

    if errors:
        return render(request, 'core/settings/role_form.html', {
            'obj': role, 'errors': errors,
            'pages': PAGES, 'page_actions': PAGE_ACTIONS, 'extra_actions': EXTRA_ACTIONS,
            'section': 'roles', 'editing': role is not None,
        })

    with transaction.atomic():
        if role is None:
            role = Role(name=name, description=description)
        else:
            role.name = name
            role.description = description
            role.updated_at = timezone.now()
        role.save()

        # Rebuild permissions
        role.permissions.all().delete()
        all_actions = PAGE_ACTIONS + EXTRA_ACTIONS
        for page_key, _ in PAGES:
            for action in all_actions:
                if request.POST.get(f'perm_{page_key}_{action}'):
                    RolePermission.objects.create(role=role, page_key=page_key, action=action)

    messages.success(request, f'تم حفظ الدور {name} بنجاح')
    return redirect('settings:users')


# ─── COMPANIES ────────────────────────────────────────────────────────────────

def _annotate_companies(qs):
    from django.db.models import Count
    return qs.annotate(
        warehouse_count=Count('warehouses', distinct=True),
        user_count=Count('user', distinct=True),
    )


@login_required
def companies_list(request):
    if request.method == 'POST':
        return _save_company(request, None)
    filter_company = request.GET.get('company_id', '').strip()
    if not filter_company:
        active_co = request.session.get('active_company_id', 0)
        if active_co and active_co != 0:
            filter_company = str(active_co)
    qs = Company.objects.order_by('code')
    if filter_company:
        qs = qs.filter(id=filter_company)
    companies = _annotate_companies(qs)
    return render(request, 'core/settings/companies.html', {
        'companies': companies,
        'section': 'companies',
        'show_form': False,
        'months': MONTHS,
        'palette_colors': PALETTE_COLORS,
        'filter_company': filter_company,
    })


def _filtered_companies(request):
    active_co = request.session.get('active_company_id', 0)
    qs = Company.objects.order_by('code')
    if active_co and active_co != 0:
        qs = qs.filter(id=active_co)
    return _annotate_companies(qs)


@login_required
def company_add(request):
    if request.method == 'POST':
        return _save_company(request, None)
    return render(request, 'core/settings/companies.html', {
        'companies': _filtered_companies(request),
        'obj': None,
        'form_data': {},
        'init_code': '',
        'init_name_ar': '',
        'init_name_en': '',
        'init_legal_name': '',
        'init_tax_number': '',
        'init_commercial_register': '',
        'init_fiscal_year_start': 1,
        'init_has_inventory': True,
        'section': 'companies',
        'show_form': True,
        'editing': False,
        'months': MONTHS,
        'palette_colors': PALETTE_COLORS,
    })


@login_required
def company_edit(request, pk):
    company = get_object_or_404(Company, pk=pk)
    if request.method == 'POST':
        return _save_company(request, company)
    return render(request, 'core/settings/companies.html', {
        'companies': _filtered_companies(request),
        'obj': company,
        'form_data': {},
        'init_code': company.code,
        'init_name_ar': company.name_ar,
        'init_name_en': company.name_en,
        'init_legal_name': company.legal_name,
        'init_tax_number': company.tax_number,
        'init_commercial_register': company.commercial_register,
        'init_fiscal_year_start': company.fiscal_year_start,
        'init_has_inventory': company.has_inventory,
        'section': 'companies',
        'show_form': True,
        'editing': True,
        'months': MONTHS,
        'palette_colors': PALETTE_COLORS,
    })


def _save_company(request, company):
    data = request.POST
    code = data.get('code', '').strip().upper()
    name_ar = data.get('name_ar', '').strip()
    name_en = data.get('name_en', '').strip()
    legal_name = data.get('legal_name', '').strip()
    tax_number = data.get('tax_number', '').strip()
    commercial_register = data.get('commercial_register', '').strip()
    fiscal_year_start = int(data.get('fiscal_year_start', 1) or 1)
    company_type = data.get('company_type', 'inventory')
    has_inventory = (company_type == 'inventory')

    errors = {}
    if not code:
        errors['code'] = 'رمز الشركة مطلوب'
    elif len(code) > 6:
        errors['code'] = 'الرمز 6 حروف كحد أقصى'
    elif Company.objects.filter(code=code).exclude(pk=company.pk if company else None).exists():
        errors['code'] = 'رمز الشركة مستخدم من قبل'
    if not name_ar:
        errors['name_ar'] = 'الاسم بالعربي مطلوب'
    if not name_en:
        errors['name_en'] = 'الاسم بالإنجليزي مطلوب'

    if errors:
        return render(request, 'core/settings/companies.html', {
            'companies': _annotate_companies(Company.objects.order_by('code')),
            'obj': company, 'errors': errors, 'form_data': data,
            'section': 'companies', 'show_form': True, 'editing': company is not None,
            'months': MONTHS, 'palette_colors': PALETTE_COLORS,
            'init_code': code, 'init_name_ar': name_ar, 'init_name_en': name_en,
            'init_legal_name': legal_name, 'init_tax_number': tax_number,
            'init_commercial_register': commercial_register,
            'init_fiscal_year_start': fiscal_year_start, 'init_has_inventory': has_inventory,
        })

    with transaction.atomic():
        if company is None:
            company = Company()
        company.code = code
        company.name_ar = name_ar
        company.name_en = name_en
        company.legal_name = legal_name
        company.tax_number = tax_number
        company.commercial_register = commercial_register
        company.fiscal_year_start = fiscal_year_start
        company.has_inventory = has_inventory
        company.updated_at = timezone.now()
        if 'logo' in request.FILES:
            company.logo = request.FILES['logo']
        color = data.get('color', '').strip()
        if color and color.startswith('#') and len(color) == 7:
            company.color = color
        company.save()

    messages.success(request, f'تم حفظ الشركة {name_ar} بنجاح')
    return redirect('settings:companies')


@login_required
def companies_export(request):
    companies = Company.objects.order_by('code')

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'الشركات'
    ws.sheet_view.rightToLeft = True

    hdr_fill  = PatternFill('solid', fgColor='1a3a6b')
    hdr_font  = Font(bold=True, color='FFFFFF', size=11)
    hdr_align = Alignment(horizontal='center', vertical='center', wrap_text=True)
    thin   = Side(style='thin', color='CCCCCC')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    headers    = ['الكود', 'الاسم بالعربي', 'الاسم بالإنجليزي', 'الاسم القانوني',
                  'النوع', 'السجل التجاري', 'الرقم الضريبي', 'بداية السنة المالية', 'اللون', 'الحالة']
    col_widths = [10, 25, 25, 25, 18, 18, 18, 22, 10, 10]

    for col, (hdr, w) in enumerate(zip(headers, col_widths), 1):
        cell = ws.cell(row=1, column=col, value=hdr)
        cell.fill  = hdr_fill
        cell.font  = hdr_font
        cell.alignment = hdr_align
        cell.border    = border
        ws.column_dimensions[get_column_letter(col)].width = w

    ws.row_dimensions[1].height = 28
    row_fill_even = PatternFill('solid', fgColor='F7FAF8')
    data_align = Alignment(horizontal='right', vertical='center')

    for row_idx, c in enumerate(companies, 2):
        fill = row_fill_even if row_idx % 2 == 0 else None
        values = [
            c.code,
            c.name_ar,
            c.name_en,
            c.legal_name or '',
            'بحسابات ومخزن' if c.has_inventory else 'بحسابات بس',
            c.commercial_register or '',
            c.tax_number or '',
            c.fiscal_year_start,
            c.color or '',
            'نشطة' if c.is_active else 'موقوفة',
        ]
        for col, val in enumerate(values, 1):
            cell = ws.cell(row=row_idx, column=col, value=val)
            cell.alignment = data_align
            cell.border    = border
            if fill:
                cell.fill = fill
        ws.row_dimensions[row_idx].height = 22

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    fname = f'companies_{timezone.now().strftime("%Y%m%d_%H%M")}.xlsx'
    response = HttpResponse(
        output.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{fname}"'
    return response


@login_required
def companies_import(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST only'}, status=405)

    f = request.FILES.get('file')
    if not f:
        return JsonResponse({'ok': False, 'error': 'لم يتم رفع ملف'})

    ext = f.name.rsplit('.', 1)[-1].lower()
    if ext not in ('xlsx', 'xls', 'csv'):
        return JsonResponse({'ok': False, 'error': 'صيغة الملف غير مدعومة. استخدم xlsx أو csv'})

    rows = []
    if ext == 'csv':
        import csv, codecs
        reader = csv.DictReader(codecs.iterdecode(f, 'utf-8-sig'))
        rows = list(reader)
    else:
        wb = openpyxl.load_workbook(f, read_only=True, data_only=True)
        ws = wb.active
        headers = [str(c.value or '').strip() for c in next(ws.iter_rows(min_row=1, max_row=1))]
        for row in ws.iter_rows(min_row=2, values_only=True):
            rows.append(dict(zip(headers, row)))
        wb.close()

    def pick(row, *keys):
        for k in keys:
            v = row.get(k)
            if v is not None and str(v).strip():
                return str(v).strip()
        return ''

    created, skipped, errors_list = [], [], []

    with transaction.atomic():
        for i, row in enumerate(rows, 2):
            code    = pick(row, 'الكود', 'code', 'Code').upper()
            name_ar = pick(row, 'الاسم بالعربي', 'name_ar', 'الاسم العربي')
            name_en = pick(row, 'الاسم بالإنجليزي', 'name_en', 'الاسم الإنجليزي')
            if not code or not name_ar or not name_en:
                errors_list.append(f'صف {i}: الكود والاسمان مطلوبان')
                continue
            if Company.objects.filter(code=code).exists():
                skipped.append(code)
                continue
            company_type = pick(row, 'النوع', 'type', 'company_type')
            has_inventory = 'مخزن' in company_type or company_type.lower() in ('inventory', 'بحسابات ومخزن')
            color = pick(row, 'اللون', 'color', 'Color')
            if color and not (color.startswith('#') and len(color) == 7):
                color = ''
            fiscal = pick(row, 'بداية السنة المالية', 'fiscal_year_start')
            try:
                fiscal = int(fiscal) if fiscal else 1
            except ValueError:
                fiscal = 1

            company = Company(
                code=code,
                name_ar=name_ar,
                name_en=name_en,
                legal_name=pick(row, 'الاسم القانوني', 'legal_name') or '',
                tax_number=pick(row, 'الرقم الضريبي', 'tax_number') or '',
                commercial_register=pick(row, 'السجل التجاري', 'commercial_register') or '',
                fiscal_year_start=fiscal,
                has_inventory=has_inventory,
                color=color,
            )
            company.save()
            created.append(name_ar)

    return JsonResponse({'ok': True, 'created': created, 'skipped': skipped, 'errors': errors_list})


# ─── WAREHOUSES ───────────────────────────────────────────────────────────────

@login_required
def warehouses_export(request):
    warehouses = Warehouse.objects.select_related('company', 'platform', 'manager').order_by('code')

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'المخازن'
    ws.sheet_view.rightToLeft = True

    hdr_fill  = PatternFill('solid', fgColor='1a3a6b')
    hdr_font  = Font(bold=True, color='FFFFFF', size=11)
    hdr_align = Alignment(horizontal='center', vertical='center', wrap_text=True)
    thin   = Side(style='thin', color='CCCCCC')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    headers    = ['الكود', 'الاسم', 'الشركة', 'المنصة', 'المدير', 'العنوان', 'منطقة تحضير', 'الحد الأدنى', 'الحالة']
    col_widths = [10, 25, 20, 18, 22, 28, 14, 14, 10]

    for col, (hdr, w) in enumerate(zip(headers, col_widths), 1):
        cell = ws.cell(row=1, column=col, value=hdr)
        cell.fill  = hdr_fill
        cell.font  = hdr_font
        cell.alignment = hdr_align
        cell.border    = border
        ws.column_dimensions[get_column_letter(col)].width = w

    ws.row_dimensions[1].height = 28
    row_fill_even = PatternFill('solid', fgColor='F7FAF8')
    data_align = Alignment(horizontal='right', vertical='center')

    for row_idx, wh in enumerate(warehouses, 2):
        fill = row_fill_even if row_idx % 2 == 0 else None
        values = [
            wh.code or '',
            wh.name,
            wh.company.name_ar if wh.company else '',
            wh.platform.name if wh.platform else '',
            wh.manager.full_name if wh.manager else '',
            wh.address or '',
            'نعم' if wh.is_prep_area else 'لا',
            wh.min_stock_default or '',
            'نشط' if wh.is_active else 'موقوف',
        ]
        for col, val in enumerate(values, 1):
            cell = ws.cell(row=row_idx, column=col, value=val)
            cell.alignment = data_align
            cell.border    = border
            if fill:
                cell.fill = fill
        ws.row_dimensions[row_idx].height = 22

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    fname = f'warehouses_{timezone.now().strftime("%Y%m%d_%H%M")}.xlsx'
    response = HttpResponse(
        output.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{fname}"'
    return response


@login_required
def warehouses_list(request):
    companies = Company.objects.filter(is_active=True)
    platforms = Platform.objects.filter(is_active=True)
    managers = User.objects.filter(is_active=True).order_by('full_name')
    if request.method == 'POST':
        warehouses = Warehouse.objects.select_related('company', 'platform', 'manager').order_by('code')
        return _save_warehouse(request, None, warehouses, companies, platforms, managers)
    filter_company = request.GET.get('company_id', '').strip()
    if not filter_company:
        active_co = request.session.get('active_company_id', 0)
        if active_co and active_co != 0:
            filter_company = str(active_co)
    warehouses = Warehouse.objects.select_related('company', 'platform', 'manager').order_by('code')
    if filter_company:
        warehouses = warehouses.filter(company_id=filter_company)
    return render(request, 'core/settings/warehouses.html', {
        'warehouses': warehouses,
        'companies': companies,
        'platforms': platforms,
        'managers': managers,
        'filter_company': filter_company,
        'section': 'warehouses',
        'show_form': False,
    })


@login_required
def warehouse_add(request):
    warehouses = Warehouse.objects.select_related('company', 'platform', 'manager').order_by('code')
    companies = Company.objects.filter(is_active=True)
    platforms = Platform.objects.filter(is_active=True)
    managers = User.objects.filter(is_active=True).order_by('full_name')
    if request.method == 'POST':
        return _save_warehouse(request, None, warehouses, companies, platforms, managers)
    return render(request, 'core/settings/warehouses.html', {
        'warehouses': warehouses,
        'obj': None,
        'companies': companies,
        'platforms': platforms,
        'managers': managers,
        'init_name': '',
        'init_code': '',
        'init_company_id': '',
        'init_platform_id': '',
        'init_manager_id': '',
        'init_address': '',
        'init_is_prep_area': False,
        'init_min_stock': '',
        'section': 'warehouses',
        'show_form': True,
        'editing': False,
    })


@login_required
def warehouse_edit(request, pk):
    warehouse = get_object_or_404(Warehouse, pk=pk)
    warehouses = Warehouse.objects.select_related('company', 'platform', 'manager').order_by('code')
    companies = Company.objects.filter(is_active=True)
    platforms = Platform.objects.filter(is_active=True)
    managers = User.objects.filter(is_active=True).order_by('full_name')
    if request.method == 'POST':
        return _save_warehouse(request, warehouse, warehouses, companies, platforms, managers)
    return render(request, 'core/settings/warehouses.html', {
        'warehouses': warehouses,
        'obj': warehouse,
        'companies': companies,
        'platforms': platforms,
        'managers': managers,
        'init_name': warehouse.name,
        'init_code': warehouse.code or '',
        'init_company_id': str(warehouse.company_id),
        'init_platform_id': str(warehouse.platform_id) if warehouse.platform_id else '',
        'init_manager_id': str(warehouse.manager_id) if warehouse.manager_id else '',
        'init_address': warehouse.address,
        'init_is_prep_area': warehouse.is_prep_area,
        'init_min_stock': warehouse.min_stock_default or '',
        'section': 'warehouses',
        'show_form': True,
        'editing': True,
    })


def _save_warehouse(request, warehouse, warehouses, companies, platforms, managers):
    data = request.POST
    name = data.get('name', '').strip()
    code = data.get('code', '').strip().upper()
    company_id = data.get('company_id') or None
    platform_id = data.get('platform_id') or None
    manager_id = data.get('manager_id') or None
    address = data.get('address', '').strip()
    is_prep_area = data.get('is_prep_area') == 'on'
    min_stock = data.get('min_stock_default') or None

    errors = {}
    if not name:
        errors['name'] = 'اسم المخزن مطلوب'
    if not code:
        errors['code'] = 'رمز المخزن مطلوب'
    elif Warehouse.objects.filter(code=code).exclude(pk=warehouse.pk if warehouse else None).exists():
        errors['code'] = 'رمز المخزن مستخدم من قبل'
    if not company_id:
        errors['company_id'] = 'الشركة مطلوبة'

    if errors:
        return render(request, 'core/settings/warehouses.html', {
            'warehouses': warehouses,
            'obj': warehouse, 'errors': errors, 'form_data': data,
            'companies': companies, 'platforms': platforms, 'managers': managers,
            'section': 'warehouses', 'show_form': True, 'editing': warehouse is not None,
        })

    with transaction.atomic():
        if warehouse is None:
            warehouse = Warehouse()
        warehouse.name = name
        warehouse.code = code
        warehouse.company_id = company_id
        warehouse.platform_id = platform_id
        warehouse.manager_id = manager_id
        warehouse.address = address
        warehouse.is_prep_area = is_prep_area
        warehouse.min_stock_default = int(min_stock) if min_stock else None
        warehouse.updated_at = timezone.now()
        warehouse.save()

    messages.success(request, f'تم حفظ المخزن {name} بنجاح')
    return redirect('settings:warehouses')
