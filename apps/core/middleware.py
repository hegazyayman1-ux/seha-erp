from django.shortcuts import redirect
from django.utils import timezone
from django.conf import settings


class AuthMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.public_paths = {settings.LOGIN_URL, '/login/', '/logout/'}
        self.change_pw_path = '/change-password/'

    def __call__(self, request):
        path = request.path
        if path not in self.public_paths and not request.user.is_authenticated:
            return redirect(f"{settings.LOGIN_URL}?next={path}")
        # Force password change before accessing any other page
        if (request.user.is_authenticated
                and getattr(request.user, 'must_change_password', False)
                and path != self.change_pw_path
                and path not in self.public_paths):
            return redirect(self.change_pw_path)
        return self.get_response(request)


class AuditMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        return response
