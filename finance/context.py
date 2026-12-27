"""Контекст, доступный всем шаблонам: меню, роль, сведения об авторе."""
from django.conf import settings

from .access import role_of
from .models import ContentPage, UserProfile


def site(request):
    role = role_of(request.user)
    return {
        'menu_pages': ContentPage.objects.filter(in_menu=True),
        'role': role,
        'role_label': dict(UserProfile.ROLES).get(role, ''),
        'can_edit': role in ('admin', 'manager'),
        'is_admin': role == 'admin',
        'author': settings.AUTHOR_NAME,
        'thesis_title': settings.THESIS_TITLE,
        'site_name': settings.SITE_NAME,
    }
