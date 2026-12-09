from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    # Includes /api/token/, /api/token/refresh/ and /api/register/
    path('api/', include('api.urls')),
]
