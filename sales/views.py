import json
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.errors import BusinessError
from core.excel import Sheet, read_rows, to_text, xlsx_response
from core.i18n import translate
from core.models import ReturnReason, User
from core.permissions import module_required, reports_required
from core.templatetags.pos_tags import money
from core.utils import pick
from inventory.models import Category, Product, Stock

from . import reports, services
from .forms import CustomerForm
from .models import Customer, Sale, SaleItem
from .services import CartLine

ZERO = Decimal("0")


def _decimal(value, default="0") -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal(default)


def _plain(value: Decimal) -> str:
    """Decimal('48.000') -> '48', Decimal('1.500') -> '1.5'."""
    return f"{value.normalize():f}"


def _error_text(request, exc: BusinessError) -> str:
    text = translate(exc.code, request.lang)
    return f"{text}: {exc.detail}" if exc.detail else text


def _json_error(request, exc: BusinessError) -> JsonResponse:
    return JsonResponse({"ok": False, "error": _error_text(request, exc)}, status=400)


# ---------- POS screen ----------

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
        "customers": [{"id": c.pk, "name": c.name, "phone": c.phone, "debt": _plain(c.debt)}
                      for c in Customer.objects.filter(organization=request.org)],
        "i18n": {key: translate(key_id, lang) for key, key_id in [
            ("stock", "stock"), ("processing", "processing"), ("stockWarning", "stock_warning"),
            ("clearConfirm", "clear_confirm"), ("balance", "balance"), ("noCustomers", "no_data"),
            ("saleNo", "sale_no"), ("canReturn", "can_return"), ("returnDone", "return_done"),
            ("refund", "refund"), ("paidWith", "paid_with"), ("debtFirst", "debt_first"),
            ("outOfStock", "out_of_stock_pos"), ("statusOut", "status_out")]},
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
    data = [{"id": p.pk, "name": p.name, "barcode": p.barcode, "price": _plain(p.price),
             "stock": _plain(p.stock), "low": p.stock <= p.min_stock,
             "unit": p.unit.name,
             "image": p.image.url if p.image else ""} for p in products.order_by("name")[:120]]
    return JsonResponse({"products": data})


@module_required("pos")
@require_POST
def api_customer_create(request: HttpRequest) -> JsonResponse:
    """Quick-add a customer from the POS credit dialog."""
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
    return JsonResponse({"ok": True, "customer": {"id": customer.pk, "name": customer.name,
                                                  "phone": customer.phone, "debt": "0"}})


@module_required("pos")
@require_POST
def api_checkout(request: HttpRequest) -> JsonResponse:
    try:
        payload = json.loads(request.body)
        lines = [CartLine(int(i["id"]), _decimal(i["qty"])) for i in payload["items"]]
        customer_id = int(payload["customer"]) if payload.get("customer") else None
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "bad request"}, status=400)
    try:
        sale = services.create_sale(cashier=request.user, branch=request.branch, lines=lines,
                                    discount=_decimal(payload.get("discount")), cash=_decimal(payload.get("cash")),
                                    card=_decimal(payload.get("card")), transfer=_decimal(payload.get("transfer")),
                                    customer_id=customer_id)
    except BusinessError as exc:
        return _json_error(request, exc)
    return JsonResponse({"ok": True, "sale_id": sale.pk, "number": sale.number, "total": _plain(sale.total),
                         "change": _plain(sale.change), "receipt_url": reverse("receipt", args=[sale.pk])})


# ---------- returns from the POS screen (no receipt number needed) ----------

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
            "price": _plain((item.price * sale.paid_ratio).quantize(Decimal("0.01"))),
            "sold": _plain(item.quantity), "returnable": _plain(item.returnable_qty),
            "unit": item.product.unit.name if item.product else "",
            "customer": sale.customer.name if sale.customer else "",
            "cashier": sale.cashier.display_name if sale.cashier else "", "method": method,
            # how the customer actually paid, so the cashier can refund the same way (or choose another)
            "paid": {k: _plain(v) for k, v in (("cash", sale.paid_cash), ("card", sale.paid_card),
                                                ("transfer", sale.paid_transfer), ("debt", sale.debt_amount)) if v},
        })
    return JsonResponse({"items": data})


@module_required("returns")
@require_POST
def api_return(request: HttpRequest) -> JsonResponse:
    try:
        payload = json.loads(request.body)
        item_id, quantity = int(payload["item"]), _decimal(payload["qty"])
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "bad request"}, status=400)
    item = SaleItem.objects.filter(pk=item_id, sale__organization=request.org, sale__branch=request.branch).first()
    reason = pick(ReturnReason.objects.filter(organization=request.org), payload.get("reason"))
    if item is None:
        return _json_error(request, BusinessError("nothing_to_return"))
    if reason is None:
        return _json_error(request, BusinessError("reason_required"))
    try:
        ret = services.create_return(user=request.user, sale_id=item.sale_id, quantities={item.pk: quantity},
                                     reason=reason, refund_method=payload.get("method", "cash"),
                                     note=str(payload.get("note", ""))[:200])
    except BusinessError as exc:
        return _json_error(request, exc)
    return JsonResponse({"ok": True, "refund": _plain(ret.refund_amount), "cash_back": _plain(ret.cash_back),
                         "debt_offset": _plain(ret.debt_offset), "sale": item.sale.number})


# ---------- sales history & receipt ----------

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


# ---------- customers & debts ----------

@module_required("customers")
def customer_list(request: HttpRequest) -> HttpResponse:
    form = CustomerForm(request.POST or None, request=request)
    if request.method == "POST" and form.is_valid():
        customer = form.save(commit=False)
        customer.organization = request.org
        customer.save()
        messages.success(request, f"{translate('saved', request.lang)}: {customer.name}")
        return redirect("customer_list")
    customers = Customer.objects.filter(organization=request.org)
    query = request.GET.get("q", "").strip()
    if query:
        customers = customers.filter(Q(name__icontains=query) | Q(phone__icontains=query))
    if request.GET.get("debt"):
        customers = customers.filter(debt__gt=0)
    context = {"customers": customers, "form": form, "q": query,
               "total_debt": Customer.objects.filter(organization=request.org).aggregate(v=Sum("debt"))["v"] or 0}
    return render(request, "sales/customer_list.html", context)


@module_required("customers")
@require_POST
def customer_pay(request: HttpRequest, pk: int) -> HttpResponse:
    try:
        payment = services.pay_debt(user=request.user, customer_id=pk, branch=request.branch,
                                    amount=_decimal(request.POST.get("amount")),
                                    method=request.POST.get("method", "cash"))
    except (BusinessError, Customer.DoesNotExist) as exc:
        messages.error(request, _error_text(request, exc) if isinstance(exc, BusinessError) else "404")
    else:
        messages.success(request, f"{translate('paid', request.lang)}: {payment.customer.name} {money(payment.amount)}")
    return redirect("customer_list")


# ---------- reports ----------

def _report_filter(request) -> reports.ReportFilter:
    start, end = reports.period(request.GET.get("preset"), request.GET.get("start"), request.GET.get("end"))
    branch = request.GET.get("branch")
    if request.user.branch_id:  # branch-bound users only see their branch
        branch = str(request.user.branch_id)
    cashier = request.GET.get("cashier")
    if request.user.own_reports_only:  # a cashier: own sales in own branch, whatever the URL says
        cashier = str(request.user.pk)
        branch = str(request.user.branch_id or request.branch.pk)
    return reports.ReportFilter(organization_id=request.org.pk, start=start, end=end,
                                branch_id=int(branch) if branch and branch.isdigit() else None,
                                cashier_id=int(cashier) if cashier and cashier.isdigit() else None)


@reports_required
def report(request: HttpRequest) -> HttpResponse:
    flt = _report_filter(request)
    context = {"report": reports.build_report(flt), "flt": flt, "f": request.GET,
               "employees": User.objects.filter(organization=request.org).order_by("first_name", "username"),
               "branches": request.branches, "query": request.GET.urlencode()}
    return render(request, "sales/report.html", context)


@reports_required
def report_excel(request: HttpRequest) -> HttpResponse:
    flt = _report_filter(request)
    sheets = reports.report_sheets(flt, reports.build_report(flt))
    # xlsx_response also keeps a copy in object storage (Amazon S3 in the cloud).
    return xlsx_response(f"hisobot_{flt.start}_{flt.end}.xlsx", sheets, org_id=request.org.pk)


# ---------- customers: Excel ----------

CUSTOMER_COLUMNS = {"name": ("ism", "nomi", "mijoz", "имя", "клиент"), "phone": ("telefon", "телефон"),
                    "note": ("izoh", "примечание")}


@module_required("customers")
def customer_export(request: HttpRequest) -> HttpResponse:
    rows = ([c.name, c.phone, c.note, c.debt] for c in Customer.objects.filter(organization=request.org))
    sheet = Sheet("Mijozlar", ["Ism", "Telefon", "Izoh", "Qarz"], rows, widths=(28, 18, 30, 14))
    return xlsx_response(f"mijozlar_{timezone.localdate()}.xlsx", [sheet], org_id=request.org.pk)


@module_required("customers")
@require_POST
def customer_import(request: HttpRequest) -> HttpResponse:
    """Add or update customers (matched by phone, otherwise by name). Debts are never imported."""
    try:
        rows = read_rows(request.FILES.get("file"), CUSTOMER_COLUMNS)
    except BusinessError as exc:
        messages.error(request, _error_text(request, exc))
        return redirect("customer_list")
    existing = list(Customer.objects.filter(organization=request.org))
    by_phone = {c.phone: c for c in existing if c.phone}
    by_name = {c.name.lower(): c for c in existing}
    created = updated = 0
    bad = [r["_row"] for r in rows if not to_text(r.get("name"))]
    if bad:
        messages.error(request, f"{translate('excel_not_saved', request.lang)} {translate('excel_row', request.lang)}: "
                                f"{', '.join(map(str, bad[:20]))}")
        return redirect("customer_list")
    with transaction.atomic():
        for row in rows:
            name, phone, note = to_text(row.get("name")), to_text(row.get("phone")), to_text(row.get("note"))
            customer = by_phone.get(phone) if phone else None
            customer = customer or by_name.get(name.lower())
            if customer is None:
                customer = Customer.objects.create(organization=request.org, name=name, phone=phone, note=note)
                by_name[name.lower()] = customer
                created += 1
            else:
                customer.name, customer.phone = name, phone or customer.phone
                customer.note = note or customer.note
                customer.save(update_fields=["name", "phone", "note"])
                updated += 1
    messages.success(request, f"{translate('excel_imported', request.lang)}: +{created} / ✎{updated}")
    return redirect("customer_list")
