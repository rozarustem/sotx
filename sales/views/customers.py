"""Customers, their credit (nasiya) debts and the customers Excel import / export."""
from django.contrib import messages
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.errors import BusinessError
from core.excel import Sheet, read_rows, to_text, xlsx_response
from core.i18n import translate
from core.permissions import module_required
from core.templatetags.pos_tags import money

from .. import services
from ..forms import CustomerForm
from ..models import Customer
from .common import error_text, parse_amount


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
                                    amount=parse_amount(request.POST.get("amount")),
                                    method=request.POST.get("method", "cash"))
    except (BusinessError, Customer.DoesNotExist) as exc:
        messages.error(request, error_text(request, exc) if isinstance(exc, BusinessError) else "404")
    else:
        messages.success(request, f"{translate('paid', request.lang)}: {payment.customer.name} {money(payment.amount)}")
    return redirect("customer_list")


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
        messages.error(request, error_text(request, exc))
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
