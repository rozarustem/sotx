"""Read-only purchasing queries used by several screens."""
from decimal import Decimal

from django.db.models import F, Sum

from .models import Purchase, Supplier


def supplier_debt_total(organization_id: int) -> Decimal:
    """What the shop still owes its suppliers."""
    return Supplier.objects.filter(organization_id=organization_id).aggregate(v=Sum("debt"))["v"] or Decimal("0")


def open_invoices(organization_id: int):
    """Received supplier invoices not fully paid yet, oldest first, with their supplier and goods."""
    return (Purchase.objects.filter(organization_id=organization_id, supplier__isnull=False,
                                    status=Purchase.Status.RECEIVED, total__gt=F("paid"))
            .order_by("date", "pk").select_related("supplier").prefetch_related("items__product"))
