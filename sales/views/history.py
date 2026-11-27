"""Sales history and printable receipts."""
from django.db.models import Count
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render

from core.permissions import module_required

from ..models import Sale


def _sales_for(request):
    sales = Sale.objects.filter(organization=request.org)
    if not request.user.can("reports"):  # plain cashiers see only their own receipts
        sales = sales.filter(cashier=request.user)
    return sales


@module_required("pos")
def sale_list(request: HttpRequest) -> HttpResponse:
    sales = (_sales_for(request).select_related("cashier", "customer", "branch")
             .annotate(returns_count=Count("returns")).order_by("-created_at"))
    if request.branch:
        sales = sales.filter(branch=request.branch)
    day = request.GET.get("day")
    if day:
        sales = sales.filter(created_at__date=day)
    query = request.GET.get("q", "").strip()
    if query.lstrip("#№").isdigit():
        sales = sales.filter(number=int(query.lstrip("#№")))
    elif query:
        sales = sales.filter(customer__name__icontains=query)
    return render(request, "sales/sale_list.html", {"sales": sales[:300], "day": day or "", "q": query})


@module_required("pos")
def receipt(request: HttpRequest, pk: int) -> HttpResponse:
    sale = get_object_or_404(Sale.objects.select_related("branch", "cashier", "customer").prefetch_related("items"),
                             pk=pk, organization=request.org)
    return render(request, "sales/receipt.html", {"sale": sale, "width": request.GET.get("w", "80")})
