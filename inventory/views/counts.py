"""Stock counts (inventarizatsiya): count what is on the shelf, the difference becomes a movement."""
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from core.errors import BusinessError
from core.i18n import translate
from core.permissions import module_required
from core.utils import pick

from .. import services
from ..forms import (
    InventoryStartForm,
    parse_decimal,
)
from ..models import (
    InventoryCount,
    MovementReason,
    Warehouse,
)
from .common import show_error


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
                show_error(request, exc)
        else:
            messages.success(request, translate("saved", request.lang))
        return redirect("inventory_detail", pk=pk)
    if request.GET.get("diff"):
        items = [i for i in items if i.counted is not None and i.counted != i.expected]
    reasons = MovementReason.objects.filter(organization=request.org)
    return render(request, "inventory/inventory_detail.html", {"count": count, "items": items, "reasons": reasons})
