"""Health check (used by the AWS load balancer), language switch and branch switch."""
from django.conf import settings
from django.db import connection
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.views.decorators.http import require_GET, require_POST

from ..utils import pick


@require_GET
def health(request: HttpRequest) -> JsonResponse:
    """Load-balancer target-group health check. Verifies the database answers."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:  # noqa: BLE001 - any DB failure must mark the instance unhealthy
        return JsonResponse({"status": "unhealthy"}, status=503)
    return JsonResponse({"status": "ok"})


def set_language(request: HttpRequest, code: str) -> HttpResponse:
    if code in {c for c, _ in settings.SUPPORTED_LANGUAGES}:
        request.session["lang"] = code
        if request.user.is_authenticated and request.user.language != code:
            request.user.language = code
            request.user.save(update_fields=["language"])
    return redirect(request.META.get("HTTP_REFERER") or "dashboard")


@require_POST
def switch_branch(request: HttpRequest) -> HttpResponse:
    branch = pick(request.branches, request.POST.get("branch"))
    if branch:
        request.session["branch_id"] = branch.pk
    return redirect(request.META.get("HTTP_REFERER") or "dashboard")
