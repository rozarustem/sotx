from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def reports_required(view):
    """Full reports for managers; own-sales reports for cashiers (see User.own_reports_only)."""

    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if request.org is None or not request.user.can_open_reports:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper


def module_required(module: str):
    """Allow the view only to users whose role/permissions include `module`."""

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            if request.org is None or not request.user.can(module):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        wrapper.module = module
        return wrapper

    return decorator
