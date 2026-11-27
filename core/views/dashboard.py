"""Home page. Money = what is in the till of the branch (same numbers as the finance page)."""
from datetime import timedelta
from decimal import Decimal

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from finance.selectors import balances, cash_flow, daily_closing, registers
from inventory.selectors import expiring_count, low_stock_count
from purchasing.selectors import supplier_debt_total
from sales.selectors import recent_sales

from .common import home_for


def dashboard(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated:
        return redirect("login")
    if not request.user.can("dashboard"):
        return redirect(home_for(request.user))
    org, branch = request.org, request.branch
    branch_id = branch.pk if branch else None
    warehouses = branch.warehouses.all() if branch else []
    today = timezone.localdate()
    return render(request, "dashboard.html", {
        "till": balances(org.pk, branch_id),
        "today_flow": cash_flow(organization_id=org.pk, start=today, end=today, branch_id=branch_id),
        "chart": _till_chart(org.pk, branch_id, today),
        "accounts": registers(org.pk, branch_id),
        "low_count": low_stock_count(warehouses),
        "expiring_count": expiring_count(warehouses),
        "supplier_debt": supplier_debt_total(org.pk),
        "recent": recent_sales(org.pk, branch_id),
    })


def _till_chart(organization_id: int, branch_id: int | None, today) -> list[dict]:
    """Till balance at the end of each of the last 7 days, with bar heights in percent."""
    days = [today - timedelta(days=6 - i) for i in range(7)]
    closing = daily_closing(organization_id=organization_id, days=days, branch_id=branch_id)
    peak = max([abs(v) for v in closing] + [Decimal("1")])
    return [{"day": day, "total": value, "pct": max(int(abs(value) * 100 / peak), 1)}
            for day, value in zip(days, closing, strict=True)]
