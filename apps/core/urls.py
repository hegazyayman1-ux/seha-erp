from django.urls import path
from . import views

urlpatterns = [
    path('',          views.modules_home,  name='home'),
    path('login/',    views.login_view,    name='login'),
    path('logout/',   views.logout_view,   name='logout'),
    path('modules/',  views.modules_home,  name='modules'),
    path('switch-company/', views.switch_company, name='switch_company'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('change-password/', views.change_password, name='change_password'),
]
