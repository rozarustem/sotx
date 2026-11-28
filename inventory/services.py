"""The only place where stock quantities change.

Every function must run inside transaction.atomic(); the Stock row is locked with
SELECT ... FOR UPDATE so concurrent cashiers / app instances can never oversell.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from core.barcodes import internal_ean13
from core.errors import BusinessError

from . import labels
from .models import (
    InventoryCount,
    InventoryCountItem,
    LabelTemplate,
    Product,
    Stock,
    StockLot,
    StockMovement,
    Transfer,
    TransferItem,
    Warehouse,
)

ZERO = Decimal("0")


@dataclass(frozen=True)
class LotPart:
    expiry_date: date | None
    quantity: Decimal


def _locked_stock(product: Product, warehouse: Warehouse) -> Stock:
    Stock.objects.get_or_create(product=product, warehouse=warehouse)
    return Stock.objects.select_for_update().get(product=product, warehouse=warehouse)


def _take_lots(product: Product, warehouse: Warehouse, quantity: Decimal) -> list[LotPart]:
    """Consume lots first-expiry-first-out (lots without a date go last)."""
    taken: list[LotPart] = []
    remaining = quantity
    lots = StockLot.objects.select_for_update().filter(product=product, warehouse=warehouse, quantity__gt=0)
    lots = sorted(lots, key=lambda lot: (lot.expiry_date is None, lot.expiry_date or date.max, lot.received_at))
    for lot in lots:
        if remaining <= 0:
            break
        part = min(lot.quantity, remaining)
        lot.quantity -= part
        remaining -= part
        if lot.quantity:
            lot.save(update_fields=["quantity"])
        else:
            lot.delete()
        taken.append(LotPart(lot.expiry_date, part))
    if remaining > 0:
        taken.append(LotPart(None, remaining))  # stock that existed before lots were tracked
    return taken


def _put_lot(product: Product, warehouse: Warehouse, quantity: Decimal, expiry: date | None) -> None:
    lot = StockLot.objects.filter(product=product, warehouse=warehouse, expiry_date=expiry).first()
    if lot:
        lot.quantity += quantity
        lot.save(update_fields=["quantity"])
    else:
        StockLot.objects.create(product=product, warehouse=warehouse, expiry_date=expiry, quantity=quantity)


def change_stock(*, product: Product, warehouse: Warehouse, delta: Decimal, kind: str, user=None,
                 reference: str = "", reason=None, expiry: date | None = None,
                 allow_negative: bool = False) -> list[LotPart]:
    """Add (delta > 0) or remove (delta < 0) stock and journal it. Returns the lots that moved."""
    if delta == 0:
        return []
    stock = _locked_stock(product, warehouse)
    if delta < 0 and stock.quantity + delta < 0 and not allow_negative:
        raise BusinessError("not_enough_stock", f"{product.name} ({stock.quantity.normalize():f})")
    stock.quantity += delta
    stock.save(update_fields=["quantity"])

    if delta > 0:
        _put_lot(product, warehouse, delta, expiry)
        parts = [LotPart(expiry, delta)]
    else:
        parts = _take_lots(product, warehouse, -delta)

    StockMovement.objects.create(organization_id=product.organization_id, product=product, warehouse=warehouse,
                                 kind=kind, quantity=delta, balance_after=stock.quantity, reason=reason,
                                 reference=reference, user=user)
    return parts


def ensure_available(product: Product, warehouse: Warehouse, quantity: Decimal) -> None:
    """Lock the stock row and fail early (before any document is numbered) if it is too small."""
    stock = _locked_stock(product, warehouse)
    if stock.quantity < quantity:
        raise BusinessError("not_enough_stock", f"{product.name} ({stock.quantity.normalize():f})")


def stock_of(product: Product, warehouse: Warehouse) -> Decimal:
    row = Stock.objects.filter(product=product, warehouse=warehouse).first()
    return row.quantity if row else ZERO


@transaction.atomic
@transaction.atomic
def create_transfer(transfer: Transfer, lines: list[tuple[Product, Decimal]]) -> Transfer:
    """Save a draft transfer with its (product, quantity) lines. Stock moves only in complete_transfer()."""
    if not lines:
        raise BusinessError("empty_document")
    transfer.save()
    for product, quantity in lines:
        TransferItem.objects.create(transfer=transfer, product=product, quantity=quantity)
    return transfer


def complete_transfer(transfer: Transfer, user) -> None:
    """Move every item from source to target; expiry lots travel with the goods."""
    transfer = Transfer.objects.select_for_update().get(pk=transfer.pk)
    if transfer.status == Transfer.Status.DONE:
        raise BusinessError("already_done")
    if transfer.source_id == transfer.target_id:
        raise BusinessError("same_warehouse")
    items = list(transfer.items.select_related("product"))
    if not items:
        raise BusinessError("empty_document")
    ref = f"transfer #{transfer.pk}"
    for item in sorted(items, key=lambda i: i.product_id):
        parts = change_stock(product=item.product, warehouse=transfer.source, delta=-item.quantity,
                             kind=StockMovement.Kind.TRANSFER_OUT, user=user, reference=ref, reason=transfer.reason)
        for part in parts:
            change_stock(product=item.product, warehouse=transfer.target, delta=part.quantity,
                         kind=StockMovement.Kind.TRANSFER_IN, user=user, reference=ref,
                         reason=transfer.reason, expiry=part.expiry_date)
    transfer.status = Transfer.Status.DONE
    transfer.save(update_fields=["status"])


@transaction.atomic
def start_inventory(*, warehouse: Warehouse, user, note: str = "") -> InventoryCount:
    """Snapshot the current quantity of every active product as the expected value."""
    count = InventoryCount.objects.create(organization_id=warehouse.organization_id, warehouse=warehouse,
                                          note=note, user=user)
    stocks = {s.product_id: s.quantity for s in Stock.objects.filter(warehouse=warehouse)}
    products = Product.objects.filter(organization_id=warehouse.organization_id, is_active=True)
    InventoryCountItem.objects.bulk_create(
        InventoryCountItem(count=count, product=p, expected=stocks.get(p.pk, ZERO)) for p in products)
    return count


@transaction.atomic
def save_counted(count: InventoryCount, counted: dict[int, Decimal | None]) -> int:
    """Store counted quantities {item id: value or None}. Negative values are ignored. Returns changed rows."""
    if count.status != InventoryCount.Status.DRAFT:
        raise BusinessError("already_done")
    changed = 0
    for item in count.items.filter(pk__in=counted):
        value = counted[item.pk]
        if value != item.counted and (value is None or value >= 0):
            item.counted = value
            item.save(update_fields=["counted"])
            changed += 1
    return changed


@transaction.atomic
def apply_inventory(count: InventoryCount, user, reason=None) -> int:
    """Post the differences between counted and current stock. Returns the number of changed lines."""
    count = InventoryCount.objects.select_for_update().get(pk=count.pk)
    if count.status == InventoryCount.Status.DONE:
        raise BusinessError("already_done")
    changed = 0
    for item in count.items.select_related("product").filter(counted__isnull=False).order_by("product_id"):
        current = _locked_stock(item.product, count.warehouse).quantity
        delta = item.counted - current  # compare with live stock: sales during the count are respected
        if delta:
            change_stock(product=item.product, warehouse=count.warehouse, delta=delta,
                         kind=StockMovement.Kind.INVENTORY, user=user, reference=f"inventory #{count.pk}",
                         reason=reason, allow_negative=True)
            changed += 1
    count.status = InventoryCount.Status.DONE
    count.applied_at = timezone.now()
    count.save(update_fields=["status", "applied_at"])
    return changed


@transaction.atomic
def assign_internal_barcodes(products) -> int:
    """Give every product without a barcode an in-store EAN-13 (200 + id + check digit). Returns how many."""
    assigned = 0
    for product in products.select_for_update().filter(barcode=""):
        product.barcode = internal_ean13(product.pk)
        product.save(update_fields=["barcode"])
        assigned += 1
    return assigned


def create_label_template(organization, *, preset_key: str = "", default_name: str = "") -> LabelTemplate:
    """A new label design: a copy of a ready-made one (labels.PRESETS) or an empty 58x30 label."""
    preset = labels.PRESETS.get(preset_key)
    width, height = labels.clean_size(preset["width"] if preset else 58, preset["height"] if preset else 30)
    return LabelTemplate.objects.create(
        organization=organization, name=preset["name"] if preset else default_name, width_mm=width, height_mm=height,
        elements=labels.clean_elements(preset["elements"], width, height) if preset else [])


def save_label_design(template: LabelTemplate, data: dict) -> LabelTemplate:
    """Store what the designer sent; every value is validated and kept inside the label."""
    width, height = labels.clean_size(data.get("width"), data.get("height"))
    template.name = (str(data.get("name") or "").strip() or template.name)[:80]
    template.width_mm, template.height_mm = width, height
    template.elements = labels.clean_elements(data.get("elements"), width, height)
    template.save()
    return template
