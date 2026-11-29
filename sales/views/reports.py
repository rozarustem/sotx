"""Reports page: the till (money in / out, opening and closing balance) and the sales analysis."""
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from core.excel import xlsx_response
from core.models import User
from core.permissions import reports_required
from finance.selectors import cash_flow

from .. import selectors


def _report_filter(request) -> selectors.ReportFilter:
    start, end = selectors.period(request.GET.get("preset"), request.GET.get("start"), request.GET.get("end"))
    branch = request.GET.get("branch")
    if branch is None and request.branch:  # same branch as the Finance page unless "all branches" is chosen
        branch = str(request.branch.pk)
    if request.user.branch_id:  # branch-bound users only see their branch
        branch = str(request.user.branch_id)
    cashier = request.GET.get("cashier")
    if request.user.own_reports_only:  # a cashier: own sales in own branch, whatever the URL says
        cashier = str(request.user.pk)
        branch = str(request.user.branch_id or request.branch.pk)
    return selectors.ReportFilter(organization_id=request.org.pk, start=start, end=end,
                                branch_id=int(branch) if branch and branch.isdigit() else None,
                                cashier_id=int(cashier) if cashier and cashier.isdigit() else None)


def _flow(request, flt: selectors.ReportFilter):
    """The till part of the report. A cashier who may only see own sales does not see the till totals."""
    if request.user.own_reports_only:
        return None
    return cash_flow(organization_id=flt.organization_id, start=flt.start, end=flt.end, branch_id=flt.branch_id)


@reports_required
def report(request: HttpRequest) -> HttpResponse:
    flt = _report_filter(request)
    context = {"report": selectors.build_report(flt), "flt": flt, "f": request.GET, "flow": _flow(request, flt),
               "employees": User.objects.filter(organization=request.org).order_by("first_name", "username"),
               "branches": request.branches, "query": request.GET.urlencode()}
    return render(request, "sales/report.html", context)


@reports_required
def report_excel(request: HttpRequest) -> HttpResponse:
    flt = _report_filter(request)
    sheets = selectors.report_sheets(flt, selectors.build_report(flt), _flow(request, flt))
    # xlsx_response also keeps a copy in object storage (Amazon S3 in the cloud).
    return xlsx_response(f"hisobot_{flt.start}_{flt.end}.xlsx", sheets, org_id=request.org.pk)

