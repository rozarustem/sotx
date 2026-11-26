from decimal import Decimal

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from core.errors import BusinessError
from finance import services as finance
from finance.models import Account, Transaction
from inventory.models import Product, StockMovement
from inventory.services import change_stock

from .models import Purchase, Supplier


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
def pay_supplier(supplier: Supplier, *, amount: Decimal, account: Account, user, method: str = "cash") -> None:
    supplier = Supplier.objects.select_for_update().get(pk=supplier.pk)
    if amount <= 0 or amount > supplier.debt:
        raise BusinessError("pay_mismatch")
    supplier.debt -= amount
    supplier.save(update_fields=["debt"])
    finance.record(account=account, method=method, amount=-amount, kind=Transaction.Kind.SUPPLIER_PAYMENT, user=user,
                   reference=f"supplier #{supplier.pk}", note=supplier.name)
