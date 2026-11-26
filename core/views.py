from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.db import connection
from django.db.models import F, Sum
from django.db.models.functions import TruncDate
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from finance.models import Account
from inventory.models import Stock, StockLot
from purchasing.models import Supplier
from sales import reports
from sales.models import Customer, Sale

from .crud import Column, Crud
from .forms_admin import BranchForm, OrganizationForm, ReturnReasonForm, StaffForm
from .i18n import translate
from .models import ROLE_PRESETS, Branch, ReturnReason, User
from .permissions import module_required
from .services import create_branch
from .utils import pick

ZERO = Decimal("0")
SETTINGS_TABS = [("organization", "organization"), ("branches", "branches"), ("accounts", "accounts"),
                 ("return_reasons", "return_reasons"), ("subscription", "subscription")]


@require_GET
def health(request: HttpRequest) -> JsonResponse:
    """Load-balancer target-group health check. Verifies the database answers."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:  # noqa: BLE001 - any DB failure must mark the instance unhealthy
        return JsonResponse({"status": "unhealthy"}, status=503)
    return JsonResponse({"status": "ok"})


def set_language(request: HttpRequest, code: str) -> HttpResponse:
    if code in {c for c, _ in settings.SUPPORTED_LANGUAGES}:
        request.session["lang"] = code
        if request.user.is_authenticated and request.user.language != code:
            request.user.language = code
            request.user.save(update_fields=["language"])
    return redirect(request.META.get("HTTP_REFERER") or "dashboard")


@require_POST
def switch_branch(request: HttpRequest) -> HttpResponse:
    branch = pick(request.branches, request.POST.get("branch"))
    if branch:
        request.session["branch_id"] = branch.pk
    return redirect(request.META.get("HTTP_REFERER") or "dashboard")


def home_for(user) -> str:
    """First page the user is allowed to open."""
    for module, url_name in (("dashboard", "dashboard"), ("pos", "pos"), ("purchases", "purchase_list"),
                             ("warehouse", "stock_list"), ("products", "product_list")):
        if user.can(module):
            return url_name
    return "customer_list"


def dashboard(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated:
        return redirect("login")
    if not request.user.can("dashboard"):
        return redirect(home_for(request.user))
    org, branch = request.org, request.branch
    today = timezone.localdate()
    span = reports.selected_period(request.GET.get("period"))
    totals = reports.period_totals(organization_id=org.pk, span=span, branch_id=branch.pk if branch else None)
    week_start = today - timedelta(days=6)
    by_day = {row["day"]: row["total"] for row in
              Sale.objects.filter(organization=org, branch=branch, created_at__date__gte=week_start)
              .annotate(day=TruncDate("created_at")).values("day").annotate(total=Sum("total"))}
    days = [(week_start + timedelta(days=i)) for i in range(7)]
    peak = max([by_day.get(d) or ZERO for d in days] + [Decimal("1")])
    chart = [{"day": d, "total": by_day.get(d) or ZERO, "pct": int((by_day.get(d) or ZERO) * 100 / peak)}
             for d in days]
    warehouses = branch.warehouses.all() if branch else []
    low = (Stock.objects.filter(warehouse__in=warehouses, product__is_active=True,
                                quantity__lte=F("product__min_stock")).count())
    soon = StockLot.objects.filter(warehouse__in=warehouses, quantity__gt=0,
                                   expiry_date__lte=today + timedelta(days=7)).count()
    context = {
        "totals": totals, "period": span, "period_choices": reports.PERIOD_CHOICES,
        "customer_debt": Customer.objects.filter(organization=org).aggregate(v=Sum("debt"))["v"] or ZERO,
        "supplier_debt": Supplier.objects.filter(organization=org).aggregate(v=Sum("debt"))["v"] or ZERO,
        "low_count": low, "expiring_count": soon, "chart": chart,
        "recent": Sale.objects.filter(organization=org, branch=branch).select_related("cashier", "customer")[:8],
        "accounts": Account.objects.filter(organization=org, branch=branch, is_active=True),
    }
    return render(request, "dashboard.html", context)


# ---------- staff ----------

@module_required("staff")
def staff_list(request: HttpRequest) -> HttpResponse:
    users = (User.objects.filter(organization=request.org).select_related("branch")
             .prefetch_related("registers").order_by("-is_active", "role"))
    return render(request, "staff/list.html", {"users": users})


@module_required("staff")
def staff_edit(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    employee = get_object_or_404(User, pk=pk, organization=request.org) if pk else None
    form = StaffForm(request.POST or None, instance=employee, request=request)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, f"{translate('saved', request.lang)}: {saved.display_name}")
        return redirect("staff_list")
    return render(request, "staff/form.html", {"form": form, "employee": employee, "presets": ROLE_PRESETS})


# ---------- settings ----------

@module_required("settings")
def settings_view(request: HttpRequest) -> HttpResponse:
    tab = request.GET.get("tab", "organization")
    if tab == "branches":
        return redirect("branch_list")
    if tab == "return_reasons":
        return redirect("return_reason_list")
    if tab == "accounts":
        return redirect("account_list")
    form = OrganizationForm(request.POST or None, instance=request.org, request=request)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, translate("saved", request.lang))
        return redirect(f"{request.path}?tab=organization")
    return render(request, "settings/index.html", {"form": form, "tab": tab, "tabs": SETTINGS_TABS})


class BranchCrud(Crud):
    """New branches get a warehouse and a cash register automatically."""

    def _edit(self, request, pk=None):
        if pk is not None or request.method != "POST":
            return super()._edit(request, pk)
        form = self.form(request.POST, request=request)
        if form.is_valid():
            branch = create_branch(request.org, **form.cleaned_data)
            messages.success(request, f"{translate('saved', request.lang)}: {branch}")
            return redirect("branch_list")
        return render(request, "crud/form.html", {"crud": self, "form": form, "obj": None})


branch_crud = BranchCrud(
    model=Branch, form=BranchForm, module="settings", url_name="branch", title="branches", new_label="new_branch",
    hint="branch_created_hint", tabs="settings/_tabs.html",
    columns=[Column("name", "name"), Column("address", "address"), Column("phone", "phone"),
             Column("warehouses", lambda b, r: ", ".join(w.name for w in b.warehouses.all())),
             Column("status", lambda b, r: translate("active" if b.is_active else "inactive", r.lang))])

return_reason_crud = Crud(
    model=ReturnReason, form=ReturnReasonForm, module="settings", url_name="return_reason",
    title="return_reasons", new_label="new_reason", tabs="settings/_tabs.html",
    columns=[Column("name", "name"),
             Column("returns_to_stock", lambda r, req: translate("yes" if r.returns_to_stock else "no", req.lang))])
