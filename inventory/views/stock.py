"""Stock levels per warehouse, warehouses and movement reasons."""
from django.db.models import DecimalField, F, Sum
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from core.crud import Column, Crud
from core.i18n import translate
from core.permissions import module_required
from core.utils import pick

from ..forms import (
    MovementReasonForm,
    WarehouseForm,
)
from ..models import (
    Category,
    MovementReason,
    Warehouse,
)
from .common import apply_stock_filters, products_with_stock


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
