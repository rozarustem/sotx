"""Price labels: the fields a label can show, ready-made designs, validation of a design, and label values.

A design (LabelTemplate.elements) is a list of elements positioned in millimetres:
    {"field": "name", "x": 2, "y": 1, "w": 54, "h": 6, "size": 9, "bold": true, "align": "center",
     "text": "", "digits": true}
"text" is used only by the "text" field (fixed text); "digits" only by "barcode" (print the code under the bars).
The same structure is drawn by the designer (static/js/labels.js) and by the print sheet (templates).
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from core.barcodes import barcode_svg
from core.templatetags.pos_tags import money

# field key -> i18n key of its name in the designer
FIELDS = {
    "name": "name", "price": "price", "barcode": "barcode", "sku": "sku", "category": "category",
    "unit": "unit", "shop": "organization", "branch": "branch", "date": "date", "text": "label_text",
    "image": "image",
}
ALIGNS = ("left", "center", "right")
MAX_SIZE_MM = Decimal("200")


def _element(field: str, x, y, w, h, size=8, *, bold=False, align="center", text="", digits=True) -> dict:
    return {"field": field, "x": x, "y": y, "w": w, "h": h, "size": size, "bold": bold, "align": align,
            "text": text, "digits": digits}


# Ready-made designs ("Shablon tanlang").
PRESETS = {
    "58x30": {"name": "58×30 standart", "width": 58, "height": 30, "elements": [
        _element("name", 2, 1, 54, 6, 9, bold=True),
        _element("price", 2, 7, 54, 7, 14, bold=True),
        _element("barcode", 6, 15, 46, 14),
    ]},
    "40x30": {"name": "40×30", "width": 40, "height": 30, "elements": [
        _element("name", 1, 1, 38, 6, 8, bold=True),
        _element("barcode", 3, 8, 34, 13),
        _element("price", 1, 22, 38, 7, 12, bold=True),
    ]},
    "30x20": {"name": "30×20 kichik", "width": 30, "height": 20, "elements": [
        _element("barcode", 1, 1, 28, 11),
        _element("price", 1, 13, 28, 6, 10, bold=True),
    ]},
    "58x40": {"name": "58×40 to'liq", "width": 58, "height": 40, "elements": [
        _element("shop", 2, 1, 54, 4, 7),
        _element("name", 2, 5, 54, 7, 10, bold=True),
        _element("price", 2, 12, 34, 8, 16, bold=True, align="left"),
        _element("date", 38, 14, 18, 4, 6, align="right"),
        _element("barcode", 6, 21, 46, 17),
    ]},
}


def _number(value, low: Decimal, high: Decimal, default: Decimal) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return default
    if not number.is_finite():
        return default
    return min(max(number, low), high).quantize(Decimal("0.1"))


def clean_size(width, height) -> tuple[Decimal, Decimal]:
    return (_number(width, Decimal("10"), MAX_SIZE_MM, Decimal("58")),
            _number(height, Decimal("10"), MAX_SIZE_MM, Decimal("30")))


def clean_elements(raw, width: Decimal, height: Decimal) -> list[dict]:
    """Keep only known fields; clamp every position and size inside the label."""
    cleaned = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or item.get("field") not in FIELDS:
            continue
        x = _number(item.get("x"), Decimal("0"), width - 1, Decimal("0"))
        y = _number(item.get("y"), Decimal("0"), height - 1, Decimal("0"))
        w = _number(item.get("w"), Decimal("1"), width - x, Decimal("10"))
        h = _number(item.get("h"), Decimal("1"), height - y, Decimal("5"))
        cleaned.append({
            "field": item["field"], "x": float(x), "y": float(y), "w": float(w), "h": float(h),
            "size": float(_number(item.get("size"), Decimal("4"), Decimal("72"), Decimal("8"))),
            "bold": bool(item.get("bold")), "align": item.get("align") if item.get("align") in ALIGNS else "center",
            "text": str(item.get("text") or "")[:120], "digits": bool(item.get("digits", True)),
        })
        if len(cleaned) >= 30:
            break
    return cleaned


def label_values(*, product, organization, branch, today: date, currency: str) -> dict:
    """What each field prints for one product."""
    return {
        "name": product.name,
        "price": f"{money(product.price)} {currency}",
        "barcode": product.barcode,
        "barcode_svg": barcode_svg(product.barcode) if product.barcode else "",
        "sku": product.sku,
        "category": product.category.name if product.category else "",
        "unit": product.unit.name if product.unit_id else "",
        "shop": organization.name,
        "branch": branch.name if branch else "",
        "date": today.strftime("%d.%m.%Y"),
        "image": product.image.url if product.image else "",
    }
