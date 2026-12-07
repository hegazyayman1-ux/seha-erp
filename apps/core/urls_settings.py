from django.urls import path
from . import views_settings as v

app_name = 'settings'

urlpatterns = [
    # Users & Roles
    path('users/',                       v.users_list,          name='users'),
    path('users/add/',                   v.user_add,            name='user_add'),
    path('users/<int:pk>/edit/',         v.user_edit,           name='user_edit'),
    path('users/<int:pk>/toggle/',       v.user_toggle_active,  name='user_toggle_active'),
    path('users/<int:pk>/reset-pass/',   v.user_reset_password, name='user_reset_password'),
    path('users/export/',                v.users_export,        name='users_export'),
    path('users/import/',                v.users_import,        name='users_import'),
    path('roles/',                    v.roles_list,         name='roles'),
    path('roles/add/',                v.role_add,           name='role_add'),
    path('roles/<int:pk>/edit/',      v.role_edit,          name='role_edit'),
    # Companies
    path('companies/',                v.companies_list,     name='companies'),
    path('companies/add/',            v.company_add,        name='company_add'),
    path('companies/<int:pk>/edit/',  v.company_edit,       name='company_edit'),
    path('companies/export/',         v.companies_export,   name='companies_export'),
    path('companies/import/',         v.companies_import,   name='companies_import'),
    # Warehouses
    path('warehouses/',               v.warehouses_list,    name='warehouses'),
    path('warehouses/add/',           v.warehouse_add,      name='warehouse_add'),
    path('warehouses/<int:pk>/edit/', v.warehouse_edit,     name='warehouse_edit'),
    path('warehouses/export/',        v.warehouses_export,  name='warehouses_export'),
]
