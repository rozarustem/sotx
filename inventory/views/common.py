"""Helpers shared by the warehouse views: error messages and stock queries with the page filters."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.db.models import DecimalField, F, Min, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from core.errors import BusinessError
from core.i18n import translate

from ..models import (
    Product,
    Stock,
    StockLot,
    Warehouse,
)

ZERO = Decimal("0")


def show_error(request, exc: BusinessError) -> None:
    text = translate(exc.code, request.lang)
    messages.error(request, f"{text}: {exc.detail}" if exc.detail else text)


def branch_warehouses(request):
    return Warehouse.objects.filter(organization=request.org, branch=request.branch)


def products_with_stock(request, warehouses=None):
    """Products of the organization annotated with stock and nearest expiry in the given warehouses."""
    warehouses = branch_warehouses(request) if warehouses is None else warehouses
    stock_sq = (Stock.objects.filter(product=OuterRef("pk"), warehouse__in=warehouses).values("product")
                .annotate(s=Sum("quantity")).values("s"))
    expiry_sq = (StockLot.objects.filter(product=OuterRef("pk"), warehouse__in=warehouses, quantity__gt=0,
                                         expiry_date__isnull=False).values("product")
                 .annotate(m=Min("expiry_date")).values("m"))
    return (Product.objects.filter(organization=request.org).select_related("category", "unit")
            .annotate(stock=Coalesce(Subquery(stock_sq), Value(ZERO), output_field=DecimalField()),
                      nearest_expiry=Subquery(expiry_sq)))


def apply_stock_filters(request, products):
    today = timezone.localdate()
    get = request.GET
    if query := get.get("q", "").strip():
        products = products.filter(Q(name__icontains=query) | Q(barcode__icontains=query) | Q(sku__icontains=query))
    if category := get.get("category"):
        products = products.filter(category_id=category)
    status = get.get("status")
    if status == "out":
        products = products.filter(stock__lte=0)
    elif status == "low":
        products = products.filter(stock__gt=0, stock__lte=F("min_stock"))
    elif status == "ok":
        products = products.filter(stock__gt=F("min_stock"))
    expiry = get.get("expiry")
    if expiry == "expired":
        products = products.filter(nearest_expiry__lt=today)
    elif expiry in ("7", "30"):
        products = products.filter(nearest_expiry__gte=today, nearest_expiry__lte=today + timedelta(days=int(expiry)))
    for key, lookup in (("added_from", "created_at__date__gte"), ("added_to", "created_at__date__lte")):
        try:
            if get.get(key):
                products = products.filter(**{lookup: date.fromisoformat(get[key])})
        except ValueError:
            pass
    return products
