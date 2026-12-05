from django.urls import path
from . import views

app_name = 'catalog'

urlpatterns = [
    # products
    path('', views.product_list, name='product_list'),
    path('add/', views.product_add, name='product_add'),
    path('<int:pk>/', views.product_view, name='product_view'),
    path('<int:pk>/edit/', views.product_edit, name='product_edit'),
    path('<int:pk>/toggle/', views.product_toggle, name='product_toggle'),
    path('export/', views.product_export, name='product_export'),
    path('import/', views.product_import, name='product_import'),

    # bundles
    path('bundles/', views.bundle_list, name='bundle_list'),
    path('bundles/add/', views.bundle_add, name='bundle_add'),
    path('bundles/<int:pk>/', views.bundle_view, name='bundle_view'),
    path('bundles/<int:pk>/edit/', views.bundle_edit, name='bundle_edit'),
    path('bundles/<int:pk>/toggle/', views.bundle_toggle, name='bundle_toggle'),
    path('bundles/export/', views.bundle_export, name='bundle_export'),

    # AJAX helpers
    path('ajax/brand-add/', views.brand_add, name='brand_add'),
    path('ajax/category-add/', views.category_add, name='category_add'),
    path('ajax/suggest-sku/', views.suggest_sku, name='suggest_sku'),
]
