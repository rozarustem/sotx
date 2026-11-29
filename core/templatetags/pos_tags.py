import json
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django import template
from django.utils import timezone

from core.i18n import translate

register = template.Library()


@register.simple_tag(takes_context=True)
def t(context, key: str) -> str:
    return translate(key, context.get("lang", "uz"))


@register.simple_tag(takes_context=True)
def unit(context, value) -> str:
    """Unit names are the shop's own words (dona, kg, quti...): shown as entered."""
    return getattr(value, "name", None) or translate(f"unit_{value}", context.get("lang", "uz"))


@register.simple_tag(takes_context=True)
def role_label(context, code: str) -> str:
    return translate(f"role_{code}", context.get("lang", "uz"))


@register.simple_tag(takes_context=True)
def kind_label(context, code: str) -> str:
    return translate(f"kind_{code}", context.get("lang", "uz"))


@register.filter
def json_attr(value) -> str:
    """A value as JSON for an HTML attribute (the template's autoescape turns quotes into &quot;)."""
    return json.dumps(value)


@register.filter
def debt_line(line) -> str:
    """Goods: "Sut · 2 × 10 000"; a loan: "500 000 · note"."""
    if line.quantity is None:
        return " · ".join(part for part in (money(line.price), line.name) if part)
    return f"{line.name} · {qty(line.quantity)} × {money(line.price)}"


@register.simple_tag(takes_context=True)
def debt_kind_label(context, code: str) -> str:
    return translate(f"debt_kind_{code}", context.get("lang", "uz"))


@register.simple_tag(takes_context=True)
def reason_label(context, code: str) -> str:
    return translate(f"reason_{code}", context.get("lang", "uz"))


@register.simple_tag(takes_context=True)
def method_label(context, code: str) -> str:
    return translate(code, context.get("lang", "uz"))


@register.filter
def qty(value) -> str:
    """Decimal('48.000') -> '48', Decimal('1.250') -> '1.25'."""
    try:
        return f"{Decimal(value).normalize():f}"
    except (InvalidOperation, TypeError):
        return "0"


@register.filter
def money(value) -> str:
    """12345.00 -> '12 345' (UZS has no fractional part in practice)."""
    try:
        number = Decimal(value)
    except (InvalidOperation, TypeError):
        return "0"
    return f"{number:,.0f}".replace(",", " ")


@register.filter
def usd(value, rate) -> str:
    try:
        return f"{Decimal(value) / Decimal(rate):,.2f}"
    except (InvalidOperation, TypeError, ZeroDivisionError):
        return "0.00"


@register.filter
def expiry_class(value: date | None) -> str:
    """CSS class for an expiry date: expired / soon (7 days) / ok."""
    if not value:
        return ""
    today = timezone.localdate()
    if value < today:
        return "bad"
    if value <= today + timedelta(days=7):
        return "warn"
    return "ok"


@register.filter
def get_item(mapping, key):
    return mapping.get(key) if mapping else None


REFERENCE_KEYS = {"sale": "kind_sale", "purchase": "kind_purchase", "return": "kind_refund", "customer": "customer",
                  "supplier": "supplier", "transfer": "transfer_doc", "inventory": "inventory",
                  "opening": "initial_stock", "loan": "loan"}


@register.simple_tag(takes_context=True)
def ref_label(context, reference: str) -> str:
    """'sale #12' -> 'Sotuv #12' (references are stored as language-neutral codes)."""
    head, _, tail = (reference or "").partition(" ")
    key = REFERENCE_KEYS.get(head)
    if key is None:
        return reference
    label = translate(key, context.get("lang", "uz"))
    return f"{label} {tail}".strip()
