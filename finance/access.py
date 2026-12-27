"""Разграничение доступа по ролям и запись действий в журнал."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .models import AuditLog, UserProfile


def role_of(user):
    """Роль пользователя; для анонимного пользователя — None."""
    if not user.is_authenticated:
        return None
    profile = getattr(user, 'profile', None)
    return profile.role if profile else UserProfile.ROLE_VIEWER


def role_required(*roles):
    """Допускает к представлению только пользователей с указанными ролями."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            if role_of(request.user) not in roles:
                raise PermissionDenied('Недостаточно прав для просмотра этого раздела.')
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


ANY_ROLE = (UserProfile.ROLE_ADMIN, UserProfile.ROLE_MANAGER, UserProfile.ROLE_VIEWER)
EDITORS = (UserProfile.ROLE_ADMIN, UserProfile.ROLE_MANAGER)
ADMINS = (UserProfile.ROLE_ADMIN,)


def audit(request, action, details=''):
    """Добавляет запись в журнал действий."""
    ip = request.META.get('REMOTE_ADDR') or None
    user = request.user if request.user.is_authenticated else None
    AuditLog.objects.create(user=user, action=action, details=details[:255], ip=ip)
