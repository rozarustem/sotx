from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import DecimalField, F, Min, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.crud import Column, Crud
from core.errors import BusinessError
from core.excel import Sheet, read_rows, xlsx_response
from core.i18n import translate
from core.permissions import module_required
from core.utils import pick

from . import excel_io, services
from .forms import (
    CategoryForm,
    InventoryStartForm,
    MovementReasonForm,
    ProductForm,
    TransferForm,
    UnitForm,
    WarehouseForm,
    parse_decimal,
)
from .models import (
    Category,
    InventoryCount,
    MovementReason,
    Product,
    Stock,
    StockLot,
    StockMovement,
    Transfer,
    TransferItem,
    Unit,
    Warehouse,
)

ZERO = Decimal("0")


def _error(request, exc: BusinessError) -> None:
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


# ---------- product lookup for document editors ----------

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


# ---------- products ----------

@module_required("products")
def product_list(request: HttpRequest) -> HttpResponse:
    products = apply_stock_filters(request, products_with_stock(request))
    if request.GET.get("inactive") != "1":
        products = products.filter(is_active=True)
    context = {"products": products.order_by("name")[:500], "f": request.GET, "today": timezone.localdate(),
               "categories": Category.objects.filter(organization=request.org)}
    return render(request, "inventory/product_list.html", context)


@module_required("products")
def product_edit(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    product = get_object_or_404(Product, pk=pk, organization=request.org) if pk else None
    form = ProductForm(request.POST or None, request.FILES or None, instance=product, request=request)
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


# ---------- warehouse: stock levels ----------

@module_required("warehouse")
def stock_list(request: HttpRequest) -> HttpResponse:
    warehouses = Warehouse.objects.filter(organization=request.org, is_active=True).select_related("branch")
    if request.user.branch_id is not None:
        warehouses = warehouses.filter(branch=request.user.branch)
    selected = pick(warehouses, request.GET.get("warehouse"))
    scope = [selected] if selected else warehouses.filter(branch=request.branch)
    products = apply_stock_filters(request, products_with_stock(request, scope)).filter(is_active=True)
    context = {"products": products.order_by("name")[:500], "warehouses": warehouses, "selected": selected,
               "categories": Category.objects.filter(organization=request.org), "f": request.GET,
               "totals": products.aggregate(value=Sum(F("stock") * F("cost"), output_field=DecimalField()))}
    return render(request, "inventory/stock_list.html", context)


warehouse_crud = Crud(
    model=Warehouse, form=WarehouseForm, module="warehouse", url_name="warehouse", title="warehouses",
    new_label="new_warehouse", tabs="inventory/_wh_tabs.html",
    queryset=lambda r: Warehouse.objects.filter(organization=r.org).select_related("branch"),
    columns=[Column("name", "name"), Column("branch", lambda w, r: w.branch.name),
             Column("default_wh", lambda w, r: "✓" if w.is_default else ""),
             Column("status", lambda w, r: translate("active" if w.is_active else "inactive", r.lang))])

reason_crud = Crud(
    model=MovementReason, form=MovementReasonForm, module="warehouse", url_name="reason", title="reasons",
    new_label="new_reason", tabs="inventory/_wh_tabs.html", columns=[Column("name", "name")])


# ---------- transfers ----------

def _transfer_kind(request) -> bool:
    return request.GET.get("kind", request.POST.get("kind", "internal")) != "branch"


@module_required("warehouse")
def transfer_list(request: HttpRequest) -> HttpResponse:
    internal = _transfer_kind(request)
    transfers = (Transfer.objects.filter(organization=request.org)
                 .select_related("source__branch", "target__branch", "reason", "user"))
    same = Q(source__branch=F("target__branch"))
    transfers = transfers.filter(same) if internal else transfers.exclude(same)
    return render(request, "inventory/transfer_list.html", {"transfers": transfers[:300], "internal": internal})


def _save_items(request, document, item_model, fk_name: str) -> int:
    """Read product[]/qty[] rows posted by the document editor."""
    products = {p.pk: p for p in Product.objects.filter(organization=request.org,
                                                        pk__in=[v for v in request.POST.getlist("product") if v])}
    created = 0
    for pid, raw_qty in zip(request.POST.getlist("product"), request.POST.getlist("qty"), strict=False):
        quantity = parse_decimal(raw_qty)
        if not pid or int(pid) not in products or not quantity or quantity <= 0:
            continue
        item_model.objects.create(**{fk_name: document, "product": products[int(pid)], "quantity": quantity})
        created += 1
    return created


@module_required("warehouse")
def transfer_new(request: HttpRequest) -> HttpResponse:
    internal = _transfer_kind(request)
    form = TransferForm(request.POST or None, request=request, internal=internal)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                transfer = form.save(commit=False)
                transfer.organization, transfer.user = request.org, request.user
                transfer.save()
                if not _save_items(request, transfer, TransferItem, "transfer"):
                    raise BusinessError("empty_document")  # rolls the header back too
        except BusinessError as exc:
            _error(request, exc)
            return render(request, "inventory/transfer_form.html", {"form": form, "internal": internal})
        if request.POST.get("complete"):
            try:
                services.complete_transfer(transfer, request.user)
            except BusinessError as exc:
                _error(request, exc)
                return redirect("transfer_detail", pk=transfer.pk)
        messages.success(request, translate("saved", request.lang))
        return redirect("transfer_detail", pk=transfer.pk)
    return render(request, "inventory/transfer_form.html", {"form": form, "internal": internal})


@module_required("warehouse")
def transfer_detail(request: HttpRequest, pk: int) -> HttpResponse:
    transfer = get_object_or_404(Transfer.objects.select_related("source__branch", "target__branch"),
                                 pk=pk, organization=request.org)
    items = transfer.items.select_related("product")
    stock = {s.product_id: s.quantity for s in Stock.objects.filter(warehouse=transfer.source)}
    return render(request, "inventory/transfer_detail.html", {"transfer": transfer, "items": items, "stock": stock})


@module_required("warehouse")
@require_POST
def transfer_complete(request: HttpRequest, pk: int) -> HttpResponse:
    transfer = get_object_or_404(Transfer, pk=pk, organization=request.org)
    try:
        services.complete_transfer(transfer, request.user)
        messages.success(request, translate("done", request.lang))
    except BusinessError as exc:
        _error(request, exc)
    return redirect("transfer_detail", pk=pk)


# ---------- inventory (stock count) ----------

@module_required("warehouse")
def inventory_list(request: HttpRequest) -> HttpResponse:
    form = InventoryStartForm(request.POST or None, request=request)
    form.fields["warehouse"].queryset = Warehouse.objects.filter(organization=request.org, is_active=True)
    if request.method == "POST" and form.is_valid():
        count = services.start_inventory(warehouse=form.cleaned_data["warehouse"], user=request.user,
                                         note=form.cleaned_data["note"])
        return redirect("inventory_detail", pk=count.pk)
    counts = InventoryCount.objects.filter(organization=request.org).select_related("warehouse__branch", "user")
    return render(request, "inventory/inventory_list.html", {"counts": counts[:200], "form": form})


@module_required("warehouse")
def inventory_detail(request: HttpRequest, pk: int) -> HttpResponse:
    count = get_object_or_404(InventoryCount.objects.select_related("warehouse__branch"), pk=pk,
                              organization=request.org)
    items = count.items.select_related("product").order_by("product__name")
    if request.method == "POST" and count.status == InventoryCount.Status.DRAFT:
        for item in items:
            key = f"counted_{item.pk}"
            if key not in request.POST:  # row was filtered out of the form: keep its value
                continue
            value = parse_decimal(request.POST[key])
            if value != item.counted and (value is None or value >= 0):
                item.counted = value
                item.save(update_fields=["counted"])
        if request.POST.get("apply"):
            reason = pick(MovementReason.objects.filter(organization=request.org), request.POST.get("reason"))
            try:
                changed = services.apply_inventory(count, request.user, reason=reason)
                messages.success(request, f"{translate('done', request.lang)}: {changed}")
            except BusinessError as exc:
                _error(request, exc)
        else:
            messages.success(request, translate("saved", request.lang))
        return redirect("inventory_detail", pk=pk)
    if request.GET.get("diff"):
        items = [i for i in items if i.counted is not None and i.counted != i.expected]
    reasons = MovementReason.objects.filter(organization=request.org)
    return render(request, "inventory/inventory_detail.html", {"count": count, "items": items, "reasons": reasons})


# ---------- Excel ----------

@module_required("products")
def product_export(request: HttpRequest) -> HttpResponse:
    products = list(apply_stock_filters(request, products_with_stock(request)).order_by("name"))
    sheet = excel_io.product_sheet(products, {p.pk: p.stock for p in products})
    return xlsx_response(f"mahsulotlar_{timezone.localdate()}.xlsx", [sheet], org_id=request.org.pk)


@module_required("products")
def product_template(request: HttpRequest) -> HttpResponse:
    return xlsx_response("mahsulotlar_shablon.xlsx", [excel_io.template_sheet()])


@module_required("products")
def product_import(request: HttpRequest) -> HttpResponse:
    result = None
    if request.method == "POST":
        try:
            rows = read_rows(request.FILES.get("file"), excel_io.PRODUCT_COLUMNS)
            result = excel_io.import_products(org=request.org, rows=rows)
        except BusinessError as exc:
            _error(request, exc)
        else:
            if not result.errors:
                messages.success(request, f"{translate('excel_imported', request.lang)}: "
                                          f"+{result.created} / ✎{result.updated}")
    return render(request, "inventory/product_import.html", {"result": result})


@module_required("warehouse")
def stock_export(request: HttpRequest) -> HttpResponse:
    warehouses = Warehouse.objects.filter(organization=request.org, is_active=True)
    selected = pick(warehouses, request.GET.get("warehouse"))
    scope = [selected] if selected else warehouses.filter(branch=request.branch)
    products = apply_stock_filters(request, products_with_stock(request, scope)).filter(is_active=True)
    rows = ([p.name, p.barcode, p.category.name if p.category else "", p.unit.name, p.stock, p.min_stock,
             p.nearest_expiry, p.cost, p.stock * p.cost] for p in products.order_by("name"))
    title = selected.name if selected else request.branch.name
    sheet = Sheet(f"Qoldiqlar - {title}"[:31], ["Nomi", "Shtrix-kod", "Kategoriya", "O'lchov birligi", "Qoldiq",
                                                "Qizil chegarasi", "Eng yaqin muddat", "Tannarx", "Summa"], rows,
                  widths=(34, 18, 18, 14, 10, 15, 16, 12, 14))
    return xlsx_response(f"qoldiqlar_{timezone.localdate()}.xlsx", [sheet], org_id=request.org.pk)


@module_required("warehouse")
def inventory_export(request: HttpRequest, pk: int) -> HttpResponse:
    count = get_object_or_404(InventoryCount, pk=pk, organization=request.org)
    return xlsx_response(f"inventarizatsiya_{count.pk}.xlsx", [excel_io.count_sheet(count)], org_id=request.org.pk)


@module_required("warehouse")
@require_POST
def inventory_import(request: HttpRequest, pk: int) -> HttpResponse:
    count = get_object_or_404(InventoryCount, pk=pk, organization=request.org)
    try:
        result = excel_io.import_counts(count, read_rows(request.FILES.get("file"), excel_io.COUNT_COLUMNS))
    except BusinessError as exc:
        _error(request, exc)
    else:
        if result.errors:
            for row, problem in result.errors[:10]:
                messages.error(request, f"{translate('excel_row', request.lang)} {row}: {problem}")
        else:
            messages.success(request, f"{translate('excel_imported', request.lang)}: {result.updated}")
    return redirect("inventory_detail", pk=pk)
