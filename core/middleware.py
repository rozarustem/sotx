from django.conf import settings
from django.shortcuts import redirect, render

from .i18n import DEFAULT_LANG
from .models import Branch

OPEN_PATHS = ("/admin/", "/login/", "/logout/", "/health/", "/static/", "/media/", "/lang/")
PLATFORM_PATHS = ("/platform/",)


class LanguageMiddleware:
    """request.lang: the session choice, else the user's saved language, else the default."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.supported = {code for code, _ in settings.SUPPORTED_LANGUAGES}

    def __call__(self, request):
        lang = request.session.get("lang")
        if not lang and getattr(request, "user", None) and request.user.is_authenticated:
            lang = request.user.language
        request.lang = lang if lang in self.supported else DEFAULT_LANG
        return self.get_response(request)


class TenantMiddleware:
    """Sets request.org (the user's organization) and request.branch (the active branch).

    Every view filters its querysets by request.org, so one shop can never see another's data.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.org = None
        request.branch = None
        request.branches = Branch.objects.none()
        user = request.user
        if user.is_authenticated:
            if user.organization_id is None:
                # Platform owner: has no shop of their own, works in the platform panel.
                if not request.path.startswith(OPEN_PATHS + PLATFORM_PATHS):
                    if user.is_superuser:
                        return redirect("platform_list")
                    return render(request, "blocked.html", {"org": None, "lang": request.lang}, status=403)
            else:
                request.org = user.organization
                if not request.org.can_work and not request.path.startswith(OPEN_PATHS):
                    # Blocked or unpaid shop: nobody in it can use the system.
                    return render(request, "blocked.html", {"org": request.org, "lang": request.lang}, status=402)
                allowed = Branch.objects.filter(organization=request.org, is_active=True)
                if user.branch_id:
                    allowed = allowed.filter(pk=user.branch_id)
                request.branches = allowed
                wanted = request.session.get("branch_id")
                request.branch = allowed.filter(pk=wanted).first() or allowed.first()
        return self.get_response(request)
