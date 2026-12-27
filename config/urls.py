"""Корневые маршруты проекта."""
from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path

urlpatterns = [path('', include('finance.urls'))] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
handler403 = 'finance.views.forbidden'
handler404 = 'finance.views.not_found'
