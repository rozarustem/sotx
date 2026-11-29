"""POS screen: catalog, cart and checkout, and returns made from the POS (JSON API for static/js/pos.js)."""
import json
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.errors import BusinessError
from core.i18n import translate
from core.models import ReturnReason
from core.permissions import module_required
from core.utils import pick
from inventory.models import Category, Product, Stock

from .. import services
from ..forms import CustomerForm
from ..models import Customer, SaleItem
from ..services import CartLine
from .common import ZERO, json_error, parse_amount, plain_number


@module_required("pos")
def pos(request: HttpRequest) -> HttpResponse:
    if request.branch is None:
        messages.error(request, translate("no_branch", request.lang))
        return redirect("settings")
    lang = request.lang
    config = {
        "user": request.user.pk,
        "usdRate": float(request.org.usd_rate),
        "productsUrl": reverse("api_products"),
        "checkoutUrl": reverse("api_checkout"),
        "customerUrl": reverse("api_customer_create"),
        "returnableUrl": reverse("api_returnable"),
        "returnUrl": reverse("api_return"),
        "canReturn": request.user.can("returns"),
        "csrf": get_token(request),
        "customers": [_customer_json(c) for c in Customer.objects.filter(organization=request.org)],
        "i18n": {key: translate(key_id, lang) for key, key_id in [
            ("stock", "stock"), ("processing", "processing"), ("stockWarning", "stock_warning"),
            ("clearConfirm", "clear_confirm"), ("balance", "balance"), ("noCustomers", "no_data"),
            ("saleNo", "sale_no"), ("canReturn", "can_return"), ("returnDone", "return_done"),
            ("refund", "refund"), ("paidWith", "paid_with"), ("debtFirst", "debt_first"),
            ("outOfStock", "out_of_stock_pos"), ("statusOut", "status_out"),
            ("debtNeedsCustomer", "debt_needs_customer")]},
    }
    return render(request, "sales/pos.html", {
        "pos_config": config,
        "categories": Category.objects.filter(organization=request.org),
        "return_reasons": ReturnReason.objects.filter(organization=request.org)})


@module_required("pos")
def api_products(request: HttpRequest) -> JsonResponse:
    """Products with stock in the branch's POS warehouse. An exact barcode hit is returned alone."""
    warehouse = request.branch.default_warehouse if request.branch else None
    stock_sq = Stock.objects.filter(product=OuterRef("pk"), warehouse=warehouse).values("quantity")[:1]
    products = (Product.objects.filter(organization=request.org, is_active=True).select_related("unit")
                .annotate(stock=Coalesce(Subquery(stock_sq), Value(ZERO), output_field=DecimalField())))
    query = request.GET.get("q", "").strip()
    if query:
        exact = products.filter(barcode=query)
        products = exact if exact.exists() else products.filter(
            Q(name__icontains=query) | Q(barcode__icontains=query) | Q(sku__icontains=query))
    if request.GET.get("category"):
        products = products.filter(category_id=request.GET["category"])
    data = [{"id": p.pk, "name": p.name, "barcode": p.barcode, "price": plain_number(p.price),
             "stock": plain_number(p.stock), "low": p.stock <= p.min_stock,
             "unit": p.unit.name,
             "image": p.image.url if p.image else ""} for p in products.order_by("name")[:120]]
    return JsonResponse({"products": data})


@module_required("pos")
@require_POST
def api_customer_create(request: HttpRequest) -> JsonResponse:
    """Quick-add a customer from the POS customer bar (👤+): name, phone, address, note."""
    try:
        payload = json.loads(request.body)
    except ValueError:
        return JsonResponse({"ok": False, "error": "bad request"}, status=400)
    form = CustomerForm(payload, request=request)
    if not form.is_valid():
        errors = "; ".join(f"{form.fields[f].label}: {' '.join(e)}" for f, e in form.errors.items())
        return JsonResponse({"ok": False, "error": errors}, status=400)
    customer = form.save(commit=False)
    customer.organization = request.org
    customer.save()
    return JsonResponse({"ok": True, "customer": _customer_json(customer)})


def _customer_json(customer: Customer) -> dict:
    return {"id": customer.pk, "name": customer.name, "phone": customer.phone, "address": customer.address,
            "debt": plain_number(customer.debt)}


@module_required("pos")
@require_POST
def api_checkout(request: HttpRequest) -> JsonResponse:
    try:
        payload = json.loads(request.body)
        lines = [CartLine(int(i["id"]), parse_amount(i["qty"])) for i in payload["items"]]
        customer_id = int(payload["customer"]) if payload.get("customer") else None
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "bad request"}, status=400)
    try:
        sale = services.create_sale(cashier=request.user, branch=request.branch, lines=lines,
                                    discount=parse_amount(payload.get("discount")),
                                    cash=parse_amount(payload.get("cash")),
                                    card=parse_amount(payload.get("card")),
                                    transfer=parse_amount(payload.get("transfer")),
                                    customer_id=customer_id)
    except BusinessError as exc:
        return json_error(request, exc)
    return JsonResponse({"ok": True, "sale_id": sale.pk, "number": sale.number, "total": plain_number(sale.total),
                         "change": plain_number(sale.change), "receipt_url": reverse("receipt", args=[sale.pk])})


RETURN_SEARCH_DAYS = 60


@module_required("returns")
def api_returnable(request: HttpRequest) -> JsonResponse:
    """Sold lines of this branch that can still be returned, newest first, searchable by product.

    Cashiers rarely remember the receipt number, so they find the sale by the product instead."""
    since = timezone.now() - timedelta(days=RETURN_SEARCH_DAYS)
    items = (SaleItem.objects.filter(sale__organization=request.org, sale__branch=request.branch,
                                     sale__created_at__gte=since, quantity__gt=F("returned_qty"))
             .select_related("sale__customer", "sale__cashier", "product__unit").order_by("-sale__created_at", "-pk"))
    query = request.GET.get("q", "").strip()
    if query:
        items = items.filter(Q(name__icontains=query) | Q(product__barcode=query) | Q(product__sku__iexact=query))
    data = []
    for item in items[:50]:
        sale = item.sale
        method = sale.payment_label if sale.payment_label in ("cash", "card", "transfer") else "cash"
        data.append({
            "id": item.pk, "name": item.name, "sale": sale.number,
            "date": timezone.localtime(sale.created_at).strftime("%d.%m.%Y %H:%M"),
            "price": plain_number((item.price * sale.paid_ratio).quantize(Decimal("0.01"))),
            "sold": plain_number(item.quantity), "returnable": plain_number(item.returnable_qty),
            "unit": item.product.unit.name if item.product else "",
            "customer": sale.customer.name if sale.customer else "",
            "cashier": sale.cashier.display_name if sale.cashier else "", "method": method,
            # how the customer actually paid, so the cashier can refund the same way (or choose another)
            "paid": {k: plain_number(v) for k, v in (("cash", sale.paid_cash), ("card", sale.paid_card),
                                                ("transfer", sale.paid_transfer), ("debt", sale.debt_amount)) if v},
        })
    return JsonResponse({"items": data})


@module_required("returns")
@require_POST
def api_return(request: HttpRequest) -> JsonResponse:
    try:
        payload = json.loads(request.body)
        item_id, quantity = int(payload["item"]), parse_amount(payload["qty"])
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "bad request"}, status=400)
    item = SaleItem.objects.filter(pk=item_id, sale__organization=request.org, sale__branch=request.branch).first()
    reason = pick(ReturnReason.objects.filter(organization=request.org), payload.get("reason"))
    if item is None:
        return json_error(request, BusinessError("nothing_to_return"))
    if reason is None:
        return json_error(request, BusinessError("reason_required"))
    try:
        ret = services.create_return(user=request.user, sale_id=item.sale_id, quantities={item.pk: quantity},
                                     reason=reason, refund_method=payload.get("method", "cash"),
                                     note=str(payload.get("note", ""))[:200])
    except BusinessError as exc:
        return json_error(request, exc)
    return JsonResponse({"ok": True, "refund": plain_number(ret.refund_amount),
                         "cash_back": plain_number(ret.cash_back), "debt_offset": plain_number(ret.debt_offset),
                         "sale": item.sale.number})
