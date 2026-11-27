"""Transfers: inside a branch or between branches. Stock moves only when the transfer is completed."""
from django.contrib import messages
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.errors import BusinessError
from core.i18n import translate
from core.permissions import module_required

from .. import services
from ..forms import (
    TransferForm,
    parse_decimal,
)
from ..models import (
    Product,
    Stock,
    Transfer,
    TransferItem,
)
from .common import show_error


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
            show_error(request, exc)
            return render(request, "inventory/transfer_form.html", {"form": form, "internal": internal})
        if request.POST.get("complete"):
            try:
                services.complete_transfer(transfer, request.user)
            except BusinessError as exc:
                show_error(request, exc)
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
        show_error(request, exc)
    return redirect("transfer_detail", pk=pk)
