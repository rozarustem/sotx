"""Read-only report queries, kept separate from views so they are easy to test."""
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from core.excel import Sheet
from finance.models import METHODS
from finance.selectors import CashFlow

from .models import Sale, SaleItem, SaleReturn

ZERO = Decimal("0")
KIND_LABELS = {"sale": "Savdo", "debt_payment": "Qarz to'lovi", "income": "Kirim", "move": "Ko'chirish",
               "refund": "Qaytarish", "purchase": "Xarid", "supplier_payment": "Yetkazib beruvchiga",
               "expense": "Chiqim"}


@dataclass
class ReportFilter:
    organization_id: int
    start: date
    end: date
    branch_id: int | None = None
    cashier_id: int | None = None


@dataclass
class Report:
    revenue: Decimal = ZERO
    gross: Decimal = ZERO
    profit: Decimal = ZERO
    sales_count: int = 0
    avg_check: Decimal = ZERO
    refunds: Decimal = ZERO
    discount: Decimal = ZERO
    methods: dict = field(default_factory=dict)
    top_products: list = field(default_factory=list)
    by_cashier: list = field(default_factory=list)
    by_branch: list = field(default_factory=list)
    by_day: list = field(default_factory=list)


def period(preset: str | None, start: str | None, end: str | None) -> tuple[date, date]:
    today = timezone.localdate()
    presets = {
        "today": (today, today),
        "yesterday": (today - timedelta(days=1), today - timedelta(days=1)),
        "week": (today - timedelta(days=6), today),
        "month": (today.replace(day=1), today),
    }
    if preset in presets:
        return presets[preset]
    try:
        return (date.fromisoformat(start) if start else today - timedelta(days=6),
                date.fromisoformat(end) if end else today)
    except ValueError:
        return presets["week"]


def _bounds(start: date, end: date):
    tz = timezone.get_current_timezone()
    return (timezone.make_aware(datetime.combine(start, time.min), tz),
            timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min), tz))


def _sales(flt: ReportFilter):
    lo, hi = _bounds(flt.start, flt.end)
    sales = Sale.objects.filter(organization_id=flt.organization_id, created_at__gte=lo, created_at__lt=hi)
    if flt.branch_id:
        sales = sales.filter(branch_id=flt.branch_id)
    if flt.cashier_id:
        sales = sales.filter(cashier_id=flt.cashier_id)
    return sales


def build_report(flt: ReportFilter) -> Report:
    sales = _sales(flt)
    lo, hi = _bounds(flt.start, flt.end)
    returns = SaleReturn.objects.filter(sale__in=sales.values("pk"), created_at__gte=lo, created_at__lt=hi)
    items = SaleItem.objects.filter(sale__in=sales.values("pk"))

    agg = sales.aggregate(gross=Sum("total"), count=Count("id"), discount=Sum("discount"), cash=Sum("paid_cash"),
                          card=Sum("paid_card"), transfer=Sum("paid_transfer"), debt=Sum("debt_amount"))
    gross = agg["gross"] or ZERO
    refunds = returns.aggregate(v=Sum("refund_amount"))["v"] or ZERO
    margin = ExpressionWrapper((F("price") * F("sale__total") / F("sale__subtotal") - F("cost"))
                               * (F("quantity") - F("returned_qty")), output_field=DecimalField())
    profit = items.exclude(sale__subtotal=0).aggregate(v=Sum(margin))["v"] or ZERO
    count = agg["count"] or 0

    report = Report(
        revenue=gross - refunds, gross=gross, profit=profit, sales_count=count, refunds=refunds,
        avg_check=(gross / count) if count else ZERO, discount=agg["discount"] or ZERO,
        methods={k: agg[k] or ZERO for k in ("cash", "card", "transfer", "debt")},
    )
    report.top_products = list(items.values("name")
                               .annotate(qty=Sum("quantity"), amount=Sum(F("price") * F("quantity")))
                               .order_by("-amount")[:10])
    report.by_cashier = list(sales.values("cashier__username", "cashier__first_name", "cashier__last_name")
                             .annotate(count=Count("id"), amount=Sum("total")).order_by("-amount"))
    report.by_branch = list(sales.values("branch__name").annotate(count=Count("id"), amount=Sum("total"))
                            .order_by("-amount"))
    report.by_day = list(sales.annotate(day=TruncDate("created_at")).values("day")
                         .annotate(count=Count("id"), amount=Sum("total")).order_by("day"))
    return report


def report_sheets(flt: ReportFilter, report: Report, flow: CashFlow | None) -> list[Sheet]:
    """The Excel version of the report: summary, the till, every sale, products, days and employees."""
    rows = [["Davr", f"{flt.start:%d.%m.%Y} - {flt.end:%d.%m.%Y}"]]
    sheets = []
    if flow is not None:  # not for a cashier who may only see own sales
        rows += [["Kassa: davr boshida", flow.opening_total], ["Kassa: kirdi", flow.in_total],
                 ["Kassa: chiqdi", flow.out_total], ["Kassa: davr oxirida", flow.closing_total]]
        till_rows = [["Davr boshida", *[flow.opening[m] for m in METHODS], flow.opening_total]]
        till_rows += [[KIND_LABELS.get(kind, kind), *[values[m] for m in METHODS], total]
                      for kind, values, total in flow.rows]
        till_rows.append(["Davr oxirida", *[flow.closing[m] for m in METHODS], flow.closing_total])
        sheets.append(Sheet("Kassa", ["Harakat", "Naqd", "Terminal", "Pul o'tkazish", "Jami"], till_rows,
                            widths=(26, 14, 14, 14, 14)))
    rows += [["Foyda (savdodan)", report.profit], ["Sotuvlar soni", report.sales_count],
             ["O'rtacha chek", report.avg_check.quantize(Decimal("1"))]]
    summary = Sheet("Xulosa", ["Ko'rsatkich", "Qiymat"], rows, widths=(24, 26))
    sales = ([s.number, timezone.localtime(s.created_at).replace(tzinfo=None), s.branch.name,
              s.cashier.display_name if s.cashier else "", s.customer.name if s.customer else "", s.subtotal,
              s.discount, s.total, s.paid_cash, s.paid_card, s.paid_transfer, s.debt_amount]
             for s in _sales(flt).select_related("cashier", "customer", "branch").order_by("created_at"))
    sales_sheet = Sheet("Sotuvlar", ["Chek №", "Sana", "Filial", "Kassir", "Mijoz", "Jami", "Chegirma",
                                     "To'lov summasi", "Naqd", "Terminal", "Pul o'tkazish", "Qarz"], sales,
                        widths=(9, 18, 18, 18, 18, 12, 11, 15, 12, 12, 14, 12))
    products = Sheet("Mahsulotlar", ["Mahsulot", "Soni", "Summa"],
                     ([r["name"], r["qty"], r["amount"]] for r in report.top_products), widths=(34, 10, 14))
    days = Sheet("Kunlar", ["Sana", "Sotuvlar soni", "Summa"],
                 ([r["day"], r["count"], r["amount"]] for r in report.by_day), widths=(14, 14, 14))
    def employee(r) -> str:
        return f'{r["cashier__first_name"] or r["cashier__username"] or "-"} {r["cashier__last_name"] or ""}'.strip()

    staff = Sheet("Xodimlar", ["Xodim", "Sotuvlar soni", "Summa"],
                  ([employee(r), r["count"], r["amount"]] for r in report.by_cashier), widths=(24, 14, 14))
    return [summary, *sheets, sales_sheet, products, days, staff]


def recent_sales(organization_id: int, branch_id: int | None, limit: int = 8):
    """The latest receipts of a branch, newest first."""
    return (Sale.objects.filter(organization_id=organization_id, branch_id=branch_id)
            .select_related("cashier", "customer")[:limit])


def open_debt_receipts(organization_id: int):
    """Credit receipts not fully paid yet, oldest first, with their customer and goods."""
    return (Sale.objects.filter(organization_id=organization_id, customer__isnull=False,
                                debt_amount__gt=F("debt_settled"))
            .order_by("created_at", "pk").select_related("customer").prefetch_related("items"))
