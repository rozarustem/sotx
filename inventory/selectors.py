"""Read-only warehouse queries used by several screens (they never change stock: that is services.py)."""
from datetime import timedelta

from django.db.models import F
from django.utils import timezone

from .models import Stock, StockLot


def low_stock_count(warehouses) -> int:
    """Products at or below their own "red" threshold (min_stock) in these warehouses."""
    return Stock.objects.filter(warehouse__in=warehouses, product__is_active=True,
                                quantity__lte=F("product__min_stock")).count()


def expiring_count(warehouses, within_days: int = 7) -> int:
    """Batches still on the shelf whose expiry date comes within the next days."""
    limit = timezone.localdate() + timedelta(days=within_days)
    return StockLot.objects.filter(warehouse__in=warehouses, quantity__gt=0, expiry_date__lte=limit).count()
