from django.urls import path, include

urlpatterns = [
    path('', include('apps.core.urls')),
    path('settings/', include('apps.core.urls_settings')),
    path('inventory/products/', include('apps.catalog.urls')),
]
