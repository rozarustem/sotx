"""Read-only views of the register ledger: the single source for every money figure on the screens.

Every money movement (sale, refund, debt payment, purchase, supplier payment, income, expense, move between
registers) is one Transaction row, and a register's balance is the sum of its rows. So the dashboard, the
reports and the finance page all read the same numbers: what is in the till.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import F, Q, Sum
from django.utils import timezone

from .models import METHODS, Account, Loan, Transaction

ZERO = Decimal("0")
# Order in which movements are listed: money in first, then money out.
KIND_ORDER = ["sale", "debt_payment", "income", "move", "refund", "purchase", "supplier_payment", "expense"]


def _start_of(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, time.min), timezone.get_current_timezone())


def registers(organization_id: int, branch_id: int | None = None):
    accounts = Account.objects.filter(organization_id=organization_id, is_active=True)
    return accounts.filter(branch_id=branch_id) if branch_id else accounts


def balances(organization_id: int, branch_id: int | None = None) -> dict:
    """What is in the till right now: {"cash": .., "card": .., "transfer": .., "total": ..}."""
    sums = registers(organization_id, branch_id).aggregate(**{m: Sum(f"balance_{m}") for m in METHODS})
    result = {m: sums[m] or ZERO for m in METHODS}
    result["total"] = sum(result.values(), ZERO)
    return result


def _transactions(organization_id: int, branch_id: int | None):
    return Transaction.objects.filter(account__in=registers(organization_id, branch_id))


def _by_method(rows) -> dict:
    sums = {row["method"]: row["v"] or ZERO for row in rows.values("method").annotate(v=Sum("amount"))}
    return {m: sums.get(m, ZERO) for m in METHODS}


@dataclass
class CashFlow:
    """Money in the registers over a period, per payment method (cash / card / transfer)."""

    opening: dict = field(default_factory=dict)
    closing: dict = field(default_factory=dict)
    money_in: dict = field(default_factory=dict)
    money_out: dict = field(default_factory=dict)
    rows: list = field(default_factory=list)  # [(kind, {method: amount}, total)]

    @staticmethod
    def total(values: dict) -> Decimal:
        return sum((values.get(m, ZERO) for m in METHODS), ZERO)

    @property
    def opening_total(self) -> Decimal:
        return self.total(self.opening)

    @property
    def closing_total(self) -> Decimal:
        return self.total(self.closing)

    @property
    def in_total(self) -> Decimal:
        return self.total(self.money_in)

    @property
    def out_total(self) -> Decimal:
        return self.total(self.money_out)


def cash_flow(*, organization_id: int, start: date, end: date, branch_id: int | None = None) -> CashFlow:
    """Opening balance, every movement by kind, and closing balance for [start, end] (whole days).

    closing = what the till holds now minus everything recorded after the period, so the closing balance of a
    period that ends today is exactly the balance shown on the finance page.
    """
    now = balances(organization_id, branch_id)
    txs = _transactions(organization_id, branch_id)
    lo, hi = _start_of(start), _start_of(end + timedelta(days=1))
    after = _by_method(txs.filter(created_at__gte=hi))
    period = txs.filter(created_at__gte=lo, created_at__lt=hi)
    flow = CashFlow()
    flow.closing = {m: now[m] - after[m] for m in METHODS}
    change = _by_method(period)
    flow.opening = {m: flow.closing[m] - change[m] for m in METHODS}
    flow.money_in = _by_method(period.filter(amount__gt=0))
    flow.money_out = _by_method(period.filter(amount__lt=0))
    per_kind: dict[str, dict] = {}
    for row in period.values("kind", "method").annotate(v=Sum("amount")):
        per_kind.setdefault(row["kind"], {m: ZERO for m in METHODS})[row["method"]] = row["v"] or ZERO
    order = {kind: i for i, kind in enumerate(KIND_ORDER)}
    flow.rows = [(kind, values, CashFlow.total(values))
                 for kind, values in sorted(per_kind.items(), key=lambda kv: order.get(kv[0], len(order)))]
    return flow


def daily_closing(*, organization_id: int, days: list[date], branch_id: int | None = None) -> list[Decimal]:
    """Till balance (all methods) at the end of each given day."""
    total_now = balances(organization_id, branch_id)["total"]
    txs = _transactions(organization_id, branch_id)
    result = []
    for day in days:
        later = txs.filter(created_at__gte=_start_of(day + timedelta(days=1))).aggregate(v=Sum("amount"))["v"]
        result.append(total_now - (later or ZERO))
    return result


# ---------- the transaction list on the Finance page ----------

FLOW_FILTERS = {"in": {"amount__gt": 0}, "out": {"amount__lt": 0}}
DATE_FILTERS = (("from", "created_at__date__gte"), ("to", "created_at__date__lte"))


def search_transactions(organization_id: int, params, branch_id: int | None = None):
    """Transactions matching the page filters (q, method, account, scope, kind, flow, from, to).

    Without an account or scope=all, a branch user sees only the tills of their branch."""
    txs = Transaction.objects.filter(organization_id=organization_id).select_related("account__branch", "user")
    if query := params.get("q", "").strip():
        txs = txs.filter(Q(note__icontains=query) | Q(reference__icontains=query) | Q(account__name__icontains=query)
                         | Q(user__first_name__icontains=query) | Q(user__username__icontains=query))
    if params.get("method") in METHODS:
        txs = txs.filter(method=params["method"])
    if params.get("account"):
        txs = txs.filter(account_id=params["account"])
    elif branch_id and params.get("scope") != "all":
        txs = txs.filter(account__branch_id=branch_id)
    if params.get("kind") in Transaction.Kind.values:
        txs = txs.filter(kind=params["kind"])
    txs = txs.filter(**FLOW_FILTERS.get(params.get("flow"), {}))
    return txs.filter(**_date_filters(params))


def _date_filters(params) -> dict:
    """{"from": "2026-01-05"} -> {"created_at__date__gte": date(...)}; wrong dates are ignored."""
    lookups = {}
    for key, lookup in DATE_FILTERS:
        try:
            if params.get(key):
                lookups[lookup] = date.fromisoformat(params[key])
        except ValueError:
            pass
    return lookups


def income_expense(txs) -> dict:
    return txs.aggregate(income=Sum("amount", filter=Q(amount__gt=0)), expense=Sum("amount", filter=Q(amount__lt=0)))


def open_loans(organization_id: int, direction: str):
    """Loans not fully paid back yet, oldest first."""
    return Loan.objects.filter(organization_id=organization_id, direction=direction, amount__gt=F("returned"))
