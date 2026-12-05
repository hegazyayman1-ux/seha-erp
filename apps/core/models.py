from django.db import models
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.contrib.auth.hashers import make_password
from django.utils import timezone
import secrets
import string


class TimeStamped(models.Model):
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        'core.User', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='+',
        db_column='created_by'
    )
    updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True


class Company(TimeStamped):
    code       = models.CharField(max_length=6, unique=True)
    name_ar    = models.CharField(max_length=200)
    name_en    = models.CharField(max_length=200)
    legal_name = models.CharField(max_length=300, blank=True)
    logo       = models.ImageField(upload_to='logos/', null=True, blank=True)
    color      = models.CharField(max_length=7, blank=True)
    base_currency = models.CharField(max_length=3, default='EGP')
    tax_number = models.CharField(max_length=50, blank=True)
    commercial_register = models.CharField(max_length=50, blank=True)
    has_inventory = models.BooleanField(default=True)
    fiscal_year_start = models.SmallIntegerField(default=1)
    is_active  = models.BooleanField(default=True)

    class Meta:
        db_table = 'companies'
        verbose_name = 'شركة'

    def __str__(self):
        return self.name_ar


class Role(TimeStamped):
    name        = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        db_table = 'roles'
        verbose_name = 'دور'

    def __str__(self):
        return self.name


class UserManager(BaseUserManager):
    def create_user(self, email, full_name, password=None, **extra):
        if not email:
            raise ValueError('Email required')
        email = self.normalize_email(email)
        user = self.model(email=email, full_name=full_name, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    @staticmethod
    def generate_temp_password(length=12):
        # Guarantee at least one of each category
        mandatory = [
            secrets.choice(string.ascii_uppercase),
            secrets.choice(string.ascii_lowercase),
            secrets.choice(string.digits),
            secrets.choice('!@#$'),
        ]
        rest_chars = string.ascii_letters + string.digits + '!@#$'
        rest = [secrets.choice(rest_chars) for _ in range(length - len(mandatory))]
        combined = mandatory + rest
        secrets.SystemRandom().shuffle(combined)
        return ''.join(combined)


class User(AbstractBaseUser, TimeStamped):
    full_name       = models.CharField(max_length=200)
    email           = models.EmailField(unique=True)
    mobile          = models.CharField(max_length=11, blank=True)
    job_title       = models.CharField(max_length=100, blank=True)
    role            = models.ForeignKey(Role, null=True, on_delete=models.SET_NULL)
    company_scope   = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.SET_NULL,
        help_text='null = كل الشركات'
    )
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    locked_until    = models.DateTimeField(null=True, blank=True)
    last_login_at   = models.DateTimeField(null=True, blank=True)
    is_active       = models.BooleanField(default=True)
    must_change_password = models.BooleanField(default=True)
    totp_secret     = models.CharField(max_length=200, blank=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['full_name']
    objects = UserManager()

    class Meta:
        db_table = 'users'
        verbose_name = 'مستخدم'

    def __str__(self):
        return f'{self.full_name} <{self.email}>'

    @property
    def is_locked(self):
        if self.locked_until and self.locked_until > timezone.now():
            return True
        return False

    def get_accessible_companies(self):
        if self.company_scope_id is None:
            return Company.objects.filter(is_active=True)
        return Company.objects.filter(id=self.company_scope_id, is_active=True)


class RolePermission(TimeStamped):
    ACTION_CHOICES = [
        ('view', 'مشاهدة'),
        ('create', 'إضافة'),
        ('edit', 'تعديل'),
        ('post', 'تأكيد'),
        ('reverse', 'عكس'),
        ('export', 'تصدير'),
        ('approve', 'اعتماد'),
    ]
    role       = models.ForeignKey(Role, on_delete=models.CASCADE, related_name='permissions')
    page_key   = models.CharField(max_length=100)
    action     = models.CharField(max_length=20, choices=ACTION_CHOICES)
    company    = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE)

    class Meta:
        db_table = 'role_permissions'
        unique_together = [('role', 'page_key', 'action', 'company')]

    def __str__(self):
        return f'{self.role.name} · {self.page_key} · {self.action}'


class Platform(TimeStamped):
    name             = models.CharField(max_length=100, unique=True)
    commission_pct   = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    shipping_fee     = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    zoho_channel_key = models.CharField(max_length=100, blank=True)
    is_active        = models.BooleanField(default=True)

    class Meta:
        db_table = 'platforms'
        verbose_name = 'منصة'

    def __str__(self):
        return self.name


class Warehouse(TimeStamped):
    company     = models.ForeignKey(Company, on_delete=models.PROTECT, related_name='warehouses')
    name        = models.CharField(max_length=200)
    code        = models.CharField(max_length=20, unique=True)
    platform    = models.ForeignKey(Platform, null=True, blank=True, on_delete=models.SET_NULL)
    address     = models.TextField(blank=True)
    manager     = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name='managed_warehouses'
    )
    is_prep_area = models.BooleanField(default=False)
    min_stock_default = models.PositiveIntegerField(null=True, blank=True)
    is_active   = models.BooleanField(default=True)

    class Meta:
        db_table = 'warehouses'
        verbose_name = 'مخزن'
        unique_together = [('company', 'name')]

    def __str__(self):
        return f'{self.name} ({self.company.code})'
