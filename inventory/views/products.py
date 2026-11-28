"""Products: list with filters, create / edit, history of movements, categories, units and the lookup API."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from core.crud import Column, Crud
from core.i18n import translate
from core.permissions import module_required

from ..forms import (
    CategoryForm,
    ProductForm,
    UnitForm,
)
from ..models import (
    Category,
    Product,
    Stock,
    StockLot,
    StockMovement,
    Unit,
)
from .common import apply_stock_filters, products_with_stock


def api_lookup(request: HttpRequest) -> JsonResponse:
    """Product search for purchase / transfer editors (any stock-related permission)."""
    user = request.user
    if not user.is_authenticated or request.org is None or not any(
            user.can(m) for m in ("purchases", "warehouse", "products", "pos")):
        raise PermissionDenied
    products = products_with_stock(request).filter(is_active=True)
    if query := request.GET.get("q", "").strip():
        exact = products.filter(barcode=query)
        products = exact if exact.exists() else products.filter(
            Q(name__icontains=query) | Q(barcode__icontains=query) | Q(sku__icontains=query))
    data = [{"id": p.pk, "name": p.name, "barcode": p.barcode, "stock": f"{p.stock.normalize():f}",
             "unit": p.unit.name, "cost": f"{p.cost.normalize():f}"}
            for p in products.order_by("name")[:30]]
    return JsonResponse({"products": data})


@module_required("products")
def product_list(request: HttpRequest) -> HttpResponse:
    query = request.GET.get("q", "").strip()
    if query and (found := Product.objects.filter(organization=request.org, barcode=query).first()):
        return redirect("product_edit", pk=found.pk)  # a scanned barcode opens its product
    products = apply_stock_filters(request, products_with_stock(request))
    if request.GET.get("inactive") != "1":
        products = products.filter(is_active=True)
    looks_like_code = bool(query) and " " not in query and len(query) >= 4 and any(ch.isdigit() for ch in query)
    context = {"products": products.order_by("name")[:500], "f": request.GET, "today": timezone.localdate(),
               "categories": Category.objects.filter(organization=request.org),
               "unknown_code": query if looks_like_code else ""}
    return render(request, "inventory/product_list.html", context)


@module_required("products")
def product_edit(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    product = get_object_or_404(Product, pk=pk, organization=request.org) if pk else None
    initial = {"barcode": request.GET.get("barcode", "")[:64]} if product is None else None
    form = ProductForm(request.POST or None, request.FILES or None, instance=product, request=request,
                       initial=initial)
    if request.method == "POST" and form.is_valid():
        # A new product always starts with 0 in stock: quantities come only from a purchase or a stock count.
        saved = form.save(commit=False)
        saved.organization = request.org
        saved.save()
        messages.success(request, f"{translate('saved', request.lang)}: {saved.name}")
        return redirect("product_list")
    stocks = Stock.objects.filter(product=product).select_related("warehouse__branch") if product else []
    lots = (StockLot.objects.filter(product=product, quantity__gt=0).select_related("warehouse")
            if product else [])
    return render(request, "inventory/product_form.html",
                  {"form": form, "product": product, "stocks": stocks, "lots": lots})


@module_required("products")
def product_movements(request: HttpRequest, pk: int) -> HttpResponse:
    product = get_object_or_404(Product, pk=pk, organization=request.org)
    movements = (StockMovement.objects.filter(product=product).select_related("warehouse", "user", "reason")[:300])
    return render(request, "inventory/movements.html", {"product": product, "movements": movements})


unit_crud = Crud(
    model=Unit, form=UnitForm, module="products", url_name="unit", title="units", new_label="new_unit",
    tabs="inventory/_product_tabs.html",
    columns=[Column("name", "name"), Column("products", lambda u, r: u.products.count(), "num")])


category_crud = Crud(
    model=Category, form=CategoryForm, module="products", url_name="category", title="categories",
    new_label="new_category", tabs="inventory/_product_tabs.html",
    columns=[Column("name", "name"),
             Column("products", lambda c, r: Product.objects.filter(category=c).count(), "num")])
