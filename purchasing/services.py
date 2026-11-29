from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from core.errors import BusinessError
from finance import services as finance
from finance.models import Account, Transaction
from inventory.models import Product, StockMovement
from inventory.services import change_stock

from .models import Purchase, PurchaseItem, Supplier


@transaction.atomic
def receive_purchase(purchase: Purchase, user, *, paid: Decimal = Decimal("0"),
                     account: Account | None = None, method: str = "cash") -> Purchase:
    """Put the goods into the warehouse, update product costs, register payment and supplier debt."""
    purchase = Purchase.objects.select_for_update().get(pk=purchase.pk)
    if purchase.status == Purchase.Status.RECEIVED:
        raise BusinessError("already_done")
    items = list(purchase.items.select_related("product").order_by("product_id"))
    if not items:
        raise BusinessError("empty_document")

    total = purchase.items.aggregate(v=Sum(F("cost") * F("quantity")))["v"] or Decimal("0")
    paid = min(max(paid, Decimal("0")), total)
    if paid and account is None:
        raise BusinessError("no_account")

    ref = f"purchase #{purchase.pk}"
    for item in items:
        change_stock(product=item.product, warehouse=purchase.warehouse, delta=item.quantity,
                     kind=StockMovement.Kind.PURCHASE, user=user, reference=ref, expiry=item.expiry_date)
        fields = {"cost": item.cost}
        if item.sell_price:
            fields["price"] = item.sell_price
        Product.objects.filter(pk=item.product_id).update(**fields)

    if paid:
        finance.record(account=account, method=method, amount=-paid, kind=Transaction.Kind.PURCHASE, user=user,
                       reference=ref)
    if purchase.supplier_id and total > paid:
        supplier = Supplier.objects.select_for_update().get(pk=purchase.supplier_id)
        supplier.debt += total - paid
        supplier.save(update_fields=["debt"])

    purchase.total, purchase.paid = total, paid
    purchase.status = Purchase.Status.RECEIVED
    purchase.received_at = timezone.now()
    purchase.save(update_fields=["total", "paid", "status", "received_at"])
    return purchase


@transaction.atomic
def pay_supplier(supplier: Supplier, *, amount: Decimal, account: Account, user, method: str = "cash",
                 purchase: Purchase | None = None, note: str = "") -> None:
    """Pay what the shop owes a supplier. With `purchase` the money goes to that invoice (at most its debt);
    without it the oldest open invoices are paid first."""
    supplier = Supplier.objects.select_for_update().get(pk=supplier.pk)
    if purchase is not None:
        purchase = Purchase.objects.select_for_update().get(pk=purchase.pk, supplier=supplier)
    if amount <= 0 or amount > supplier.debt or (purchase is not None and amount > purchase.debt):
        raise BusinessError("pay_mismatch")
    supplier.debt -= amount
    supplier.save(update_fields=["debt"])
    _settle_invoices(supplier, amount, first=purchase)
    finance.record(account=account, method=method, amount=-amount, kind=Transaction.Kind.SUPPLIER_PAYMENT, user=user,
                   reference=f"purchase #{purchase.pk}" if purchase else f"supplier #{supplier.pk}",
                   note=f"{supplier.name} {note}".strip()[:200])


def _settle_invoices(supplier: Supplier, amount: Decimal, first: Purchase | None = None) -> None:
    """Mark received invoices as paid: the chosen one first, then the oldest open ones."""
    invoices = list(Purchase.objects.select_for_update()
                    .filter(supplier=supplier, status=Purchase.Status.RECEIVED, total__gt=F("paid"))
                    .order_by("date", "pk"))
    invoices.sort(key=lambda purchase: first is None or purchase.pk != first.pk)
    for purchase in invoices:
        if amount <= 0:
            break
        part = min(amount, purchase.debt)
        purchase.paid += part
        purchase.save(update_fields=["paid"])
        amount -= part


@dataclass
class PurchaseLine:
    product: Product
    quantity: Decimal
    cost: Decimal
    sell_price: Decimal | None = None
    expiry_date: date | None = None


@transaction.atomic
def create_purchase(purchase: Purchase, lines: list[PurchaseLine]) -> Purchase:
    """Save a draft purchase document with its lines. Stock and money change only when it is received."""
    if not lines:
        raise BusinessError("empty_document")
    purchase.total = sum((line.quantity * line.cost for line in lines), Decimal("0"))
    purchase.save()
    for line in lines:
        PurchaseItem.objects.create(purchase=purchase, product=line.product, quantity=line.quantity, cost=line.cost,
                                    sell_price=line.sell_price, expiry_date=line.expiry_date)
    return purchase
