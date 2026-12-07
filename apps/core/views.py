from django.shortcuts import render, redirect
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.conf import settings


def login_view(request):
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    error = None
    if request.method == 'POST':
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '')
        user = authenticate(request, username=email, password=password)
        if user is not None:
            if not user.is_active:
                error = 'الحساب موقوف. تواصل مع المسؤول.'
            elif user.is_locked:
                error = 'الحساب مقفل مؤقتًا. حاول بعد قليل.'
            else:
                user.failed_attempts = 0
                user.last_login_at = timezone.now()
                user.save(update_fields=['failed_attempts', 'last_login_at'])
                login(request, user)
                if user.must_change_password:
                    return redirect('change_password')
                return redirect(request.GET.get('next', settings.LOGIN_REDIRECT_URL))
        else:
            from .models import User as SehaUser
            try:
                u = SehaUser.objects.get(email=email)
                u.failed_attempts += 1
                if u.failed_attempts >= settings.MAX_LOGIN_ATTEMPTS:
                    u.locked_until = timezone.now() + timezone.timedelta(minutes=15)
                    error = 'تم قفل الحساب بعد 5 محاولات خاطئة. حاول بعد 15 دقيقة.'
                else:
                    error = f'كلمة المرور غير صحيحة. ({settings.MAX_LOGIN_ATTEMPTS - u.failed_attempts} محاولات متبقية)'
                u.save(update_fields=['failed_attempts', 'locked_until'])
            except SehaUser.DoesNotExist:
                error = 'البريد الإلكتروني غير مسجل.'
    return render(request, 'core/login.html', {'error': error})


@login_required
def change_password(request):
    error = None
    if request.method == 'POST':
        current = request.POST.get('current_password', '')
        new1    = request.POST.get('new_password', '')
        new2    = request.POST.get('confirm_password', '')
        if not request.user.check_password(current):
            error = 'كلمة المرور الحالية غير صحيحة.'
        elif len(new1) < 8:
            error = 'كلمة المرور الجديدة يجب أن تكون 8 أحرف على الأقل.'
        elif new1 != new2:
            error = 'كلمتا المرور غير متطابقتين.'
        else:
            request.user.set_password(new1)
            request.user.must_change_password = False
            request.user.save(update_fields=['password', 'must_change_password'])
            from django.contrib.auth import update_session_auth_hash
            update_session_auth_hash(request, request.user)
            return redirect(settings.LOGIN_REDIRECT_URL)
    return render(request, 'core/change_password.html', {'error': error})


def logout_view(request):
    logout(request)
    return redirect('/login/')


def switch_company(request):
    if request.method == 'POST' and request.user.is_authenticated:
        company_id = request.POST.get('company_id', '').strip()
        if company_id == '0' or company_id == '':
            request.session['active_company_id'] = 0  # 0 = all companies
        else:
            accessible = request.user.get_accessible_companies()
            if accessible.filter(id=company_id).exists():
                request.session['active_company_id'] = int(company_id)
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER', '/modules/')
    return redirect(next_url)


@login_required
def modules_home(request):
    return render(request, 'core/modules.html')


@login_required
def dashboard(request):
    return render(request, 'core/dashboard.html', {
        'today_sales': '0',
        'today_orders': '0',
        'inventory_value': '0',
        'warehouse_count': '0',
        'pending_prep': '0',
        'near_empty': '0',
        'below_min': '0',
        'channels_data': [],
        'notifications': [],
        'recent_orders': [],
    })
