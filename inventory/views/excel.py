"""Excel import / export for products, stock levels and stock counts."""
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.errors import BusinessError
from core.excel import Sheet, read_rows, xlsx_response
from core.i18n import translate
from core.permissions import module_required
from core.utils import pick

from .. import excel_io
from ..models import (
    InventoryCount,
    Warehouse,
)
from .common import apply_stock_filters, products_with_stock, show_error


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
            show_error(request, exc)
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
        show_error(request, exc)
    else:
        if result.errors:
            for row, problem in result.errors[:10]:
                messages.error(request, f"{translate('excel_row', request.lang)} {row}: {problem}")
        else:
            messages.success(request, f"{translate('excel_imported', request.lang)}: {result.updated}")
    return redirect("inventory_detail", pk=pk)
