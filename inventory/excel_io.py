"""Excel import / export for products, stock levels and stock counts (inventarizatsiya)."""
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction

from core.errors import BusinessError
from core.excel import Sheet, to_decimal, to_text

from .models import Category, InventoryCount, Product, Unit

ZERO = Decimal("0")

# Accepted column titles (Uzbek / Russian / English) -> field
PRODUCT_COLUMNS = {
    "name": ("nomi", "mahsulot", "название", "наименование", "товар"),
    "barcode": ("shtrix-kod", "shtrix kod", "shtrixkod", "штрих-код", "штрихкод"),
    "sku": ("artikul", "артикул"),
    "category": ("kategoriya", "категория"),
    "unit": ("olchov birligi", "o'lchov birligi", "birlik", "ед. изм.", "единица", "ед.изм"),
    "price": ("sotuv narxi", "narx", "narxi", "цена", "цена продажи"),
    "cost": ("tannarx", "себестоимость", "закупочная цена"),
    "min_stock": ("qizil chegarasi", "minimal qoldiq", "min", "мин. остаток", "минимум"),
}
# Quantities are never imported: a product starts at 0 and gets stock only from a purchase or a stock count.
PRODUCT_HEADERS = ["Nomi", "Shtrix-kod", "Artikul", "Kategoriya", "O'lchov birligi", "Sotuv narxi", "Tannarx",
                   "Qizil chegarasi"]
EXPORT_HEADERS = [*PRODUCT_HEADERS, "Qoldiq (ma'lumot uchun)"]

# Common abbreviations (Russian / English / short forms) -> the shop's standard unit name.
UNIT_ALIASES = {
    "шт": "dona", "шт.": "dona", "штук": "dona", "штука": "dona", "pcs": "dona", "pc": "dona", "ta": "dona",
    "кг": "kg", "килограмм": "kg", "kilogramm": "kg",
    "г": "gramm", "гр": "gramm", "грамм": "gramm", "g": "gramm", "gr": "gramm",
    "л": "litr", "литр": "litr", "l": "litr", "liter": "litr", "litre": "litr",
    "м": "metr", "метр": "metr", "m": "metr",
    "уп": "qadoq", "уп.": "qadoq", "упак": "qadoq", "упаковка": "qadoq", "pack": "qadoq",
    "кор": "quti", "коробка": "quti", "box": "quti",
}

COUNT_COLUMNS = {
    "name": PRODUCT_COLUMNS["name"],
    "barcode": PRODUCT_COLUMNS["barcode"],
    "counted": ("sanalgan", "фактически", "факт", "counted"),
}


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    errors: list[tuple[int, str]] = field(default_factory=list)


def product_sheet(products, stocks: dict[int, Decimal]) -> Sheet:
    rows = ([p.name, p.barcode, p.sku, p.category.name if p.category else "", p.unit.name, p.price, p.cost,
             p.min_stock, stocks.get(p.pk, ZERO)] for p in products)
    return Sheet("Mahsulotlar", EXPORT_HEADERS, rows, widths=(34, 18, 12, 18, 14, 13, 13, 15, 22))


def template_sheet() -> Sheet:
    example = [["Coca-Cola 1.5L", "4870001000011", "", "Ichimliklar", "dona", 12000, 8500, 10],
               ["Guruch Lazer", "", "GR-01", "Oziq-ovqat", "kg", 20000, 15000, 20],
               ["Sut 1L", "4870001000035", "", "Sut mahsulotlari", "dona", 13000, 9800, 10]]
    return Sheet("Mahsulotlar", PRODUCT_HEADERS, example, widths=(34, 18, 12, 18, 14, 13, 13, 15))


@transaction.atomic
def import_products(*, org, rows: list[dict]) -> ImportResult:
    """Create or update products (always with 0 in stock). All-or-nothing: if any row is wrong, nothing is saved."""
    result = ImportResult()
    categories = {c.name.lower(): c for c in Category.objects.filter(organization=org)}
    units = {u.name.lower(): u for u in Unit.objects.filter(organization=org)}
    by_barcode = {p.barcode: p for p in Product.objects.filter(organization=org).exclude(barcode="")}
    by_name = {p.name.lower(): p for p in Product.objects.filter(organization=org)}
    default_unit = units.get("dona") or next(iter(units.values()), None)
    seen_barcodes: set[str] = set()

    for row in rows:
        number = row["_row"]
        name, barcode = to_text(row.get("name")), to_text(row.get("barcode"))
        price, cost = to_decimal(row.get("price")), to_decimal(row.get("cost"))
        min_stock = to_decimal(row.get("min_stock"))
        problems = []
        if not name:
            problems.append("nomi bo'sh")
        if price is None or price < 0:
            problems.append("sotuv narxi noto'g'ri")
        if any(v is not None and v < 0 for v in (cost, min_stock)):
            problems.append("manfiy son")
        if barcode and barcode in seen_barcodes:
            problems.append(f"shtrix-kod takrorlangan: {barcode}")
        if problems:
            result.errors.append((number, ", ".join(problems)))
            continue
        if barcode:
            seen_barcodes.add(barcode)

        category = None
        if category_name := to_text(row.get("category")):
            category = categories.get(category_name.lower())
            if category is None:
                category = categories[category_name.lower()] = Category.objects.create(organization=org,
                                                                                       name=category_name)
        unit = default_unit
        if unit_name := to_text(row.get("unit")):
            unit = units.get(unit_name.lower()) or units.get(UNIT_ALIASES.get(unit_name.lower(), ""))
            if unit is None:
                unit = units[unit_name.lower()] = Unit.objects.create(organization=org, name=unit_name)
        if unit is None:
            unit = units["dona"] = Unit.objects.create(organization=org, name="dona")

        product = by_barcode.get(barcode) if barcode else by_name.get(name.lower())
        if product is None:
            product = Product.objects.create(organization=org, name=name, barcode=barcode,
                                             sku=to_text(row.get("sku")), category=category, unit=unit,
                                             price=price, cost=cost or ZERO, min_stock=min_stock or ZERO)
            by_name[name.lower()] = product
            if barcode:
                by_barcode[barcode] = product
            result.created += 1
        else:
            product.name, product.price, product.unit = name, price, unit
            if category is not None:
                product.category = category
            if cost is not None:
                product.cost = cost
            if min_stock is not None:
                product.min_stock = min_stock
            if sku := to_text(row.get("sku")):
                product.sku = sku
            if barcode:
                product.barcode = barcode
            product.save()
            result.updated += 1

    if result.errors:
        transaction.set_rollback(True)  # all-or-nothing
        result.created = result.updated = 0
    return result


def count_sheet(count: InventoryCount) -> Sheet:
    items = count.items.select_related("product__unit").order_by("product__name")
    rows = ([i.product.name, i.product.barcode, i.product.unit.name, i.expected,
             i.counted if i.counted is not None else None] for i in items)
    return Sheet("Inventarizatsiya", ["Nomi", "Shtrix-kod", "O'lchov birligi", "Hisobda", "Sanalgan"], rows,
                 widths=(34, 18, 14, 12, 12))


@transaction.atomic
def import_counts(count: InventoryCount, rows: list[dict]) -> ImportResult:
    """Fill the "counted" column of a draft stock count. Rows with an empty "Sanalgan" cell are skipped."""
    if count.status != InventoryCount.Status.DRAFT:
        raise BusinessError("already_done")
    items = list(count.items.select_related("product"))
    by_barcode = {i.product.barcode: i for i in items if i.product.barcode}
    by_name = {i.product.name.lower(): i for i in items}
    result = ImportResult()
    for row in rows:
        counted = to_decimal(row.get("counted"))
        if row.get("counted") in (None, ""):
            continue
        barcode, name = to_text(row.get("barcode")), to_text(row.get("name")).lower()
        item = by_barcode.get(barcode) or by_name.get(name)
        if item is None:
            result.errors.append((row["_row"], f"mahsulot topilmadi: {to_text(row.get('name')) or barcode}"))
        elif counted is None or counted < 0:
            result.errors.append((row["_row"], "sanalgan son noto'g'ri"))
        else:
            item.counted = counted
            item.save(update_fields=["counted"])
            result.updated += 1
    if result.errors:
        transaction.set_rollback(True)
        result.updated = 0
    return result
