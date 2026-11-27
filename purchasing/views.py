from datetime import date

from django.contrib import messages
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.crud import Column, Crud
from core.errors import BusinessError
from core.i18n import translate
from core.permissions import module_required
from core.templatetags.pos_tags import money
from finance.models import METHODS, Account
from finance.services import register_for
from inventory.forms import parse_decimal
from inventory.models import Product

from . import services
from .forms import PurchaseForm, SupplierForm
from .models import Purchase, PurchaseItem, Supplier


def _error(request, exc: BusinessError) -> None:
    text = translate(exc.code, request.lang)
    messages.error(request, f"{text}: {exc.detail}" if exc.detail else text)


def _register(request) -> Account | None:
    """The active register of the current branch: every payment leaves from it (no manual choice)."""
    if request.branch is None:
        return None
    try:
        return register_for(request.branch, request.user)
    except BusinessError:
        return None


def _method(request) -> str:
    method = request.POST.get("method", "cash")
    return method if method in METHODS else "cash"


@module_required("purchases")
def purchase_list(request: HttpRequest) -> HttpResponse:
    purchases = Purchase.objects.filter(organization=request.org).select_related("supplier", "warehouse__branch")
    get = request.GET
    if get.get("supplier"):
        purchases = purchases.filter(supplier_id=get["supplier"])
    if get.get("status") in (Purchase.Status.DRAFT, Purchase.Status.RECEIVED):
        purchases = purchases.filter(status=get["status"])
    for key, lookup in (("from", "date__gte"), ("to", "date__lte")):
        try:
            if get.get(key):
                purchases = purchases.filter(**{lookup: date.fromisoformat(get[key])})
        except ValueError:
            pass
    return render(request, "purchasing/purchase_list.html", {
        "purchases": purchases[:300], "suppliers": Supplier.objects.filter(organization=request.org), "f": get})


@module_required("purchases")
def purchase_new(request: HttpRequest) -> HttpResponse:
    form = PurchaseForm(request.POST or None, request=request)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                purchase = form.save(commit=False)
                purchase.organization, purchase.user = request.org, request.user
                purchase.save()
                if not _save_items(request, purchase):
                    raise BusinessError("empty_document")  # rolls the header back too
        except BusinessError as exc:
            _error(request, exc)
        else:
            messages.success(request, translate("saved", request.lang))
            return redirect("purchase_detail", pk=purchase.pk)
    return render(request, "purchasing/purchase_form.html", {"form": form})


def _save_items(request, purchase: Purchase) -> int:
    rows = zip(request.POST.getlist("product"), request.POST.getlist("qty"), request.POST.getlist("cost"),
               request.POST.getlist("sell_price"), request.POST.getlist("expiry"), strict=False)
    products = {p.pk: p for p in Product.objects.filter(organization=request.org)}
    created = 0
    total = 0
    for pid, raw_qty, raw_cost, raw_price, raw_expiry in rows:
        quantity, cost = parse_decimal(raw_qty), parse_decimal(raw_cost)
        if not pid or not pid.isdigit() or int(pid) not in products or not quantity or quantity <= 0 or cost is None:
            continue
        try:
            expiry = date.fromisoformat(raw_expiry) if raw_expiry else None
        except ValueError:
            expiry = None
        PurchaseItem.objects.create(purchase=purchase, product=products[int(pid)], quantity=quantity, cost=cost,
                                    sell_price=parse_decimal(raw_price) or None, expiry_date=expiry)
        total += quantity * cost
        created += 1
    purchase.total = total
    purchase.save(update_fields=["total"])
    return created


@module_required("purchases")
def purchase_detail(request: HttpRequest, pk: int) -> HttpResponse:
    purchase = get_object_or_404(Purchase.objects.select_related("supplier", "warehouse__branch", "user"),
                                 pk=pk, organization=request.org)
    return render(request, "purchasing/purchase_detail.html", {
        "purchase": purchase, "items": purchase.items.select_related("product"), "register": _register(request)})


@module_required("purchases")
@require_POST
def purchase_receive(request: HttpRequest, pk: int) -> HttpResponse:
    purchase = get_object_or_404(Purchase, pk=pk, organization=request.org)
    paid = parse_decimal(request.POST.get("paid")) or 0
    account = _register(request)
    try:
        services.receive_purchase(purchase, request.user, paid=paid, account=account,
                                  method=_method(request))
        messages.success(request, translate("received", request.lang))
    except BusinessError as exc:
        _error(request, exc)
    return redirect("purchase_detail", pk=pk)


@module_required("purchases")
@require_POST
def purchase_delete(request: HttpRequest, pk: int) -> HttpResponse:
    purchase = get_object_or_404(Purchase, pk=pk, organization=request.org, status=Purchase.Status.DRAFT)
    purchase.delete()
    messages.success(request, translate("deleted", request.lang))
    return redirect("purchase_list")


@module_required("purchases")
@require_POST
def supplier_pay(request: HttpRequest, pk: int) -> HttpResponse:
    supplier = get_object_or_404(Supplier, pk=pk, organization=request.org)
    account = _register(request)
    amount = parse_decimal(request.POST.get("amount"))
    try:
        if account is None or amount is None:
            raise BusinessError("pay_mismatch")
        services.pay_supplier(supplier, amount=amount, account=account, user=request.user, method=_method(request))
        messages.success(request, f"{translate('paid', request.lang)}: {supplier.name} {money(amount)}")
    except BusinessError as exc:
        _error(request, exc)
    return redirect("supplier_list")


supplier_crud = Crud(
    model=Supplier, form=SupplierForm, module="purchases", url_name="supplier", title="suppliers",
    new_label="new_supplier", tabs="purchasing/_tabs.html", search_fields=("name", "phone", "inn"),
    row_extra="purchasing/_supplier_pay.html", extra_context=lambda r: {"register": _register(r)},
    columns=[Column("name", "name"), Column("phone", "phone"), Column("inn", "inn"),
             Column("supplier_debt", lambda s, r: money(s.debt), "num")])
