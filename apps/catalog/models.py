from django.db import models
from django.utils import timezone
from django.core.exceptions import ValidationError


DEPARTMENT_CHOICES = [
    ('personal_care', 'عناية شخصية'),
    ('baby_care', 'عناية بالطفل'),
]

UNIT_CHOICES = [
    ('piece', 'قطعة'),
    ('box', 'علبة'),
    ('carton', 'كرتونة'),
]

PRODUCT_TYPE_CHOICES = [
    ('individual', 'فردي'),
    ('promo_pack', 'برومو باك'),
    ('individual_promo', 'فردي برومو'),
]

BUNDLE_TYPE_CHOICES = [
    ('standard', 'باندل عادي'),
    ('linked_promo', 'مرتبط ببرومو باك'),
]

STATUS_CHOICES = [
    ('active', 'نشط'),
    ('suspended', 'موقوف'),
]

ACTION_CHOICES = [
    ('create', 'إنشاء'),
    ('update', 'تعديل'),
    ('suspend', 'إيقاف'),
    ('activate', 'تفعيل'),
]


class Brand(models.Model):
    name    = models.CharField(max_length=100, verbose_name='البراند')
    company = models.ForeignKey(
        'core.Company', on_delete=models.PROTECT,
        related_name='brands', verbose_name='الشركة'
    )

    class Meta:
        db_table = 'catalog_brand'
        unique_together = ('name', 'company')
        verbose_name = 'براند'

    def __str__(self):
        return self.name


class Category(models.Model):
    name    = models.CharField(max_length=100, verbose_name='التصنيف')
    company = models.ForeignKey(
        'core.Company', on_delete=models.PROTECT,
        related_name='categories', verbose_name='الشركة'
    )

    class Meta:
        db_table = 'catalog_category'
        unique_together = ('name', 'company')
        verbose_name = 'تصنيف'

    def __str__(self):
        return self.name


class Product(models.Model):
    product_type   = models.CharField(max_length=20, choices=PRODUCT_TYPE_CHOICES, verbose_name='النوع')
    sku            = models.CharField(max_length=50, unique=True, verbose_name='الكود (SKU)')
    barcode        = models.CharField(max_length=100, unique=True, null=True, blank=True, verbose_name='الباركود')
    name           = models.CharField(max_length=500, verbose_name='الاسم')
    name_brand     = models.CharField(max_length=100, blank=True, verbose_name='البراند (جزء الاسم)')
    name_category  = models.CharField(max_length=100, blank=True, verbose_name='التصنيف (جزء الاسم)')
    name_color     = models.CharField(max_length=100, blank=True, verbose_name='اللون أو المكوّن')
    name_details   = models.CharField(max_length=100, blank=True, verbose_name='تفاصيل أخرى')
    name_size      = models.CharField(max_length=100, blank=True, verbose_name='الحجم')
    brand          = models.ForeignKey(Brand, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name='products', verbose_name='البراند')
    categories     = models.ManyToManyField(Category, blank=True,
                                            related_name='products', verbose_name='التصنيفات')
    company        = models.ForeignKey(
        'core.Company', on_delete=models.PROTECT,
        related_name='products', verbose_name='الشركة'
    )
    manufacturer   = models.CharField(max_length=200, blank=True, verbose_name='الشركة المصنّعة')
    department     = models.CharField(max_length=20, choices=DEPARTMENT_CHOICES,
                                      blank=True, verbose_name='القسم')
    unit           = models.CharField(max_length=20, choices=UNIT_CHOICES,
                                      default='piece', verbose_name='الوحدة')
    shelf_location = models.TextField(blank=True, verbose_name='موقع الرف')
    min_stock_level = models.PositiveIntegerField(default=0, verbose_name='الحد الأدنى للمخزون')
    opening_stock  = models.PositiveIntegerField(default=0, verbose_name='ستوك افتتاحي')
    description    = models.TextField(blank=True, verbose_name='وصف المنتج')
    zoho_id        = models.CharField(max_length=100, blank=True, verbose_name='رقم Zoho')
    retail_price   = models.DecimalField(max_digits=12, decimal_places=2,
                                          default=0, verbose_name='سعر الجمهور')
    image          = models.ImageField(upload_to='products/', null=True, blank=True,
                                       verbose_name='صورة المنتج')
    status         = models.CharField(max_length=20, choices=STATUS_CHOICES,
                                      default='active', verbose_name='الحالة')
    # للفردي برومو: مين البرومو باك اللي منه
    promo_pack_parent = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='individual_promos', verbose_name='البرومو باك الأصلي'
    )
    created_at  = models.DateTimeField(default=timezone.now)
    updated_at  = models.DateTimeField(null=True, blank=True)
    created_by  = models.ForeignKey(
        'core.User', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', db_column='created_by'
    )

    class Meta:
        db_table = 'catalog_product'
        verbose_name = 'صنف'

    def __str__(self):
        return f'{self.sku} — {self.name}'

    def build_name(self):
        parts = [self.name_brand, self.name_category, self.name_color,
                 self.name_details, self.name_size]
        return ' · '.join(p for p in parts if p)

    def save(self, *args, **kwargs):
        if not self.name:
            self.name = self.build_name()
        super().save(*args, **kwargs)


class PromoPackComponent(models.Model):
    promo_pack = models.ForeignKey(
        Product, on_delete=models.CASCADE,
        related_name='components', verbose_name='البرومو باك'
    )
    component  = models.ForeignKey(
        Product, on_delete=models.PROTECT,
        related_name='used_in_promos', verbose_name='الصنف الفردي'
    )
    quantity   = models.PositiveIntegerField(verbose_name='الكمية')
    cost_ratio = models.DecimalField(max_digits=5, decimal_places=2,
                                     default=0, verbose_name='نسبة التكلفة %')

    class Meta:
        db_table = 'catalog_promopackcomponent'
        verbose_name = 'مكوّن برومو باك'

    def clean(self):
        if self.quantity <= 0:
            raise ValidationError({'quantity': 'الكمية لازم تكون أكبر من صفر'})
        if self.promo_pack_id and self.promo_pack.product_type != 'promo_pack':
            raise ValidationError('الصنف الأساسي لازم يكون برومو باك')
        if self.component_id and self.component.product_type not in ('individual', 'individual_promo'):
            raise ValidationError({'component': 'المكوّنات لازم تكون أصناف فردية بس'})


class Bundle(models.Model):
    sku         = models.CharField(max_length=50, unique=True, verbose_name='الكود (SKU)')
    name        = models.CharField(max_length=500, verbose_name='الاسم')
    bundle_type = models.CharField(max_length=20, choices=BUNDLE_TYPE_CHOICES,
                                   default='standard', verbose_name='النوع')
    promo_pack  = models.ForeignKey(
        Product, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='linked_bundles', verbose_name='البرومو باك المرتبط'
    )
    company     = models.ForeignKey(
        'core.Company', on_delete=models.PROTECT,
        related_name='bundles', verbose_name='الشركة'
    )
    department  = models.CharField(max_length=20, choices=DEPARTMENT_CHOICES,
                                   blank=True, verbose_name='القسم')
    description = models.TextField(blank=True, verbose_name='وصف الباندل')
    zoho_id     = models.CharField(max_length=100, blank=True, verbose_name='رقم Zoho')
    discount_pct = models.DecimalField(max_digits=5, decimal_places=2,
                                       default=0, verbose_name='نسبة الخصم %')
    retail_price = models.DecimalField(max_digits=12, decimal_places=2,
                                       default=0, verbose_name='سعر الجمهور')
    image       = models.ImageField(upload_to='bundles/', null=True, blank=True,
                                    verbose_name='صورة الباندل')
    status      = models.CharField(max_length=20, choices=STATUS_CHOICES,
                                   default='active', verbose_name='الحالة')
    created_at  = models.DateTimeField(default=timezone.now)
    updated_at  = models.DateTimeField(null=True, blank=True)
    created_by  = models.ForeignKey(
        'core.User', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', db_column='created_by_bundle'
    )

    class Meta:
        db_table = 'catalog_bundle'
        verbose_name = 'باندل'

    def __str__(self):
        return f'{self.sku} — {self.name}'

    def components_total_price(self):
        return sum(c.product.retail_price * c.quantity for c in self.bundle_components.all())

    def computed_price(self):
        total = self.components_total_price()
        return total * (1 - self.discount_pct / 100)


class BundleComponent(models.Model):
    bundle   = models.ForeignKey(Bundle, on_delete=models.CASCADE,
                                  related_name='bundle_components', verbose_name='الباندل')
    product  = models.ForeignKey(Product, on_delete=models.PROTECT,
                                  related_name='in_bundles', verbose_name='الصنف الفردي')
    quantity = models.PositiveIntegerField(verbose_name='الكمية')

    class Meta:
        db_table = 'catalog_bundlecomponent'
        verbose_name = 'مكوّن الباندل'

    def clean(self):
        if self.quantity <= 0:
            raise ValidationError({'quantity': 'الكمية لازم تكون أكبر من صفر'})
        if self.product_id and self.product.product_type not in ('individual', 'individual_promo'):
            raise ValidationError({'product': 'المكوّنات لازم تكون أصناف فردية بس'})


class ProductAuditLog(models.Model):
    product    = models.ForeignKey(Product, on_delete=models.CASCADE,
                                   related_name='audit_logs', verbose_name='الصنف')
    user       = models.ForeignKey('core.User', null=True, on_delete=models.SET_NULL,
                                   related_name='+', verbose_name='المستخدم')
    action     = models.CharField(max_length=20, choices=ACTION_CHOICES, verbose_name='الإجراء')
    field_name = models.CharField(max_length=100, blank=True, verbose_name='الحقل')
    old_value  = models.TextField(blank=True, verbose_name='القيمة القديمة')
    new_value  = models.TextField(blank=True, verbose_name='القيمة الجديدة')
    timestamp  = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'catalog_productauditlog'
        ordering = ['-timestamp']
        verbose_name = 'سجل تعديل صنف'


class BundleAuditLog(models.Model):
    bundle     = models.ForeignKey(Bundle, on_delete=models.CASCADE,
                                   related_name='audit_logs', verbose_name='الباندل')
    user       = models.ForeignKey('core.User', null=True, on_delete=models.SET_NULL,
                                   related_name='+', verbose_name='المستخدم')
    action     = models.CharField(max_length=20, choices=ACTION_CHOICES, verbose_name='الإجراء')
    field_name = models.CharField(max_length=100, blank=True, verbose_name='الحقل')
    old_value  = models.TextField(blank=True, verbose_name='القيمة القديمة')
    new_value  = models.TextField(blank=True, verbose_name='القيمة الجديدة')
    timestamp  = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'catalog_bundleauditlog'
        ordering = ['-timestamp']
        verbose_name = 'سجل تعديل باندل'
