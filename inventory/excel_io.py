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


def _row_problems(name: str, barcode: str, price, cost, min_stock, seen_barcodes: set[str]) -> list[str]:
    problems = []
    if not name:
        problems.append("nomi bo'sh")
    if price is None or price < 0:
        problems.append("sotuv narxi noto'g'ri")
    if any(v is not None and v < 0 for v in (cost, min_stock)):
        problems.append("manfiy son")
    if barcode and barcode in seen_barcodes:
        problems.append(f"shtrix-kod takrorlangan: {barcode}")
    return problems


class _Lookups:
    """Categories and units of one shop, found by name (case-insensitive) or created on first use."""

    def __init__(self, org):
        self.org = org
        self.categories = {c.name.lower(): c for c in Category.objects.filter(organization=org)}
        self.units = {u.name.lower(): u for u in Unit.objects.filter(organization=org)}
        self.default_unit = self.units.get("dona") or next(iter(self.units.values()), None)

    def category(self, name: str):
        if not name:
            return None
        if name.lower() not in self.categories:
            self.categories[name.lower()] = Category.objects.create(organization=self.org, name=name)
        return self.categories[name.lower()]

    def unit(self, name: str):
        if name:
            found = self.units.get(name.lower()) or self.units.get(UNIT_ALIASES.get(name.lower(), ""))
            if found is None:
                found = self.units[name.lower()] = Unit.objects.create(organization=self.org, name=name)
            return found
        if self.default_unit is None:
            self.default_unit = self.units["dona"] = Unit.objects.create(organization=self.org, name="dona")
        return self.default_unit


def _update_product(product: Product, *, name, price, unit, category, cost, min_stock, sku, barcode) -> None:
    """Empty cells keep the current value; name, price and unit are always taken from the file."""
    product.name, product.price, product.unit = name, price, unit
    optional = {"category": category, "cost": cost, "min_stock": min_stock, "sku": sku or None,
                "barcode": barcode or None}
    for field_name, value in optional.items():
        if value is not None:
            setattr(product, field_name, value)
    product.save()


@transaction.atomic
def import_products(*, org, rows: list[dict]) -> ImportResult:
    """Create or update products (always with 0 in stock). All-or-nothing: if any row is wrong, nothing is saved."""
    result = ImportResult()
    lookups = _Lookups(org)
    by_barcode = {p.barcode: p for p in Product.objects.filter(organization=org).exclude(barcode="")}
    by_name = {p.name.lower(): p for p in Product.objects.filter(organization=org)}
    seen_barcodes: set[str] = set()

    for row in rows:
        number = row["_row"]
        name, barcode = to_text(row.get("name")), to_text(row.get("barcode"))
        price, cost = to_decimal(row.get("price")), to_decimal(row.get("cost"))
        min_stock = to_decimal(row.get("min_stock"))
        if problems := _row_problems(name, barcode, price, cost, min_stock, seen_barcodes):
            result.errors.append((number, ", ".join(problems)))
            continue
        if barcode:
            seen_barcodes.add(barcode)

        category = lookups.category(to_text(row.get("category")))
        unit = lookups.unit(to_text(row.get("unit")))
        sku = to_text(row.get("sku"))

        product = by_barcode.get(barcode) if barcode else by_name.get(name.lower())
        if product is None:
            product = Product.objects.create(organization=org, name=name, barcode=barcode,
                                             sku=sku, category=category, unit=unit,
                                             price=price, cost=cost or ZERO, min_stock=min_stock or ZERO)
            by_name[name.lower()] = product
            if barcode:
                by_barcode[barcode] = product
            result.created += 1
        else:
            _update_product(product, name=name, price=price, unit=unit, category=category, cost=cost,
                            min_stock=min_stock, sku=sku, barcode=barcode)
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
