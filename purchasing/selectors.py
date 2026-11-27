"""Read-only purchasing queries used by several screens."""
from decimal import Decimal

from django.db.models import Sum

from .models import Supplier


def supplier_debt_total(organization_id: int) -> Decimal:
    """What the shop still owes its suppliers."""
    return Supplier.objects.filter(organization_id=organization_id).aggregate(v=Sum("debt"))["v"] or Decimal("0")
