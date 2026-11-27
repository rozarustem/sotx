"""Small helpers shared by the sales views."""
from decimal import Decimal, InvalidOperation

from django.http import JsonResponse

from core.errors import BusinessError
from core.i18n import translate

ZERO = Decimal("0")


def parse_amount(value, default="0") -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal(default)


def plain_number(value: Decimal) -> str:
    """Decimal('48.000') -> '48', Decimal('1.500') -> '1.5'."""
    return f"{value.normalize():f}"


def error_text(request, exc: BusinessError) -> str:
    text = translate(exc.code, request.lang)
    return f"{text}: {exc.detail}" if exc.detail else text


def json_error(request, exc: BusinessError) -> JsonResponse:
    return JsonResponse({"ok": False, "error": error_text(request, exc)}, status=400)
