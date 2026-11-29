"""Reports -> Debts page and the open-debt list of the Kirim / Chiqim dialogs."""
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render

from core.excel import Sheet, xlsx_response
from core.i18n import translate
from core.permissions import module_required, reports_required
from core.templatetags.pos_tags import debt_line, money

from . import selectors


def _side(request) -> str:
    return "out" if request.GET.get("side") == "out" else "in"


@module_required("finance")
def open_debts(request: HttpRequest) -> JsonResponse:
    """The open debts of one side with who, document and goods (static/js/cash.js renders them)."""
    return JsonResponse({"documents": [
        {"id": d.ref, "kind": translate(f"debt_kind_{d.kind}", request.lang), "who": d.who, "document": d.document,
         "date": f"{d.day:%d.%m.%Y}", "open": str(d.open), "open_text": money(d.open),
         "items": [debt_line(line) for line in d.lines]}
        for d in selectors.open_debts(request.org.pk, _side(request))]})


@reports_required
def debt_report(request: HttpRequest) -> HttpResponse:
    """Who owes the shop (side=in) and whom the shop owes (side=out), one row per person.
    Not for a cashier who may only see own sales."""
    if request.user.own_reports_only:
        raise PermissionDenied
    side, query = _side(request), request.GET.get("q", "")
    parties = selectors.debts_by_party(request.org.pk, side, query)
    if request.GET.get("format") == "xlsx":
        return _excel(request, side, parties)
    return render(request, "sales/debt_report.html", {
        "parties": parties, "side": side, "q": query, "total": sum((p.total for p in parties), 0)})


def _excel(request, side: str, parties) -> HttpResponse:
    lang = request.lang
    headers = [translate(k, lang) for k in ("name", "kind", "phone", "document", "date", "debt_left")]
    rows = [[p.who, translate(f"debt_kind_{d.kind}", lang), p.phone, d.document, d.day, d.open]
            for p in parties for d in p.debts]
    return xlsx_response(f"qarzlar_{side}.xlsx", [Sheet("Qarzlar", headers, rows, widths=(28, 18, 16, 14, 12, 14))],
                         org_id=request.org.pk)
