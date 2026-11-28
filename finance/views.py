
from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from core.crud import Column, Crud
from core.errors import BusinessError
from core.i18n import translate
from core.permissions import module_required
from core.templatetags.pos_tags import money

from . import selectors, services
from .forms import AccountForm, CashForm, MoveForm
from .models import METHODS, Account, Transaction

CASH_DIALOGS = [("in", "incomeDialog", "kind_income"), ("out", "expenseDialog", "kind_expense")]


@module_required("finance")
def finance(request: HttpRequest) -> HttpResponse:
    accounts = Account.objects.filter(organization=request.org, is_active=True).select_related("branch")
    branch_accounts = accounts.filter(branch=request.branch) if request.branch else accounts
    get = request.GET
    txs = selectors.search_transactions(request.org.pk, get, branch_id=request.branch.pk if request.branch else None)
    sums = selectors.income_expense(txs)
    till = selectors.balances(request.org.pk, request.branch.pk if request.branch else None)
    method_totals = [(method, till[method]) for method in METHODS]
    return render(request, "finance/index.html", {
        "accounts": branch_accounts, "all_accounts": accounts, "transactions": txs[:300], "sums": sums,
        "method_totals": method_totals, "kinds": Transaction.Kind.values, "methods": METHODS, "f": get,
        "move_form": MoveForm(request=request),
        "cash_dialogs": [(direction, dialog_id, title, CashForm(request=request, auto_id=f"{direction}_%s"))
                         for direction, dialog_id, title in CASH_DIALOGS]})


@module_required("finance")
@require_POST
def cash(request: HttpRequest, direction: str) -> HttpResponse:
    """The "Kirim" / "Chiqim" dialogs on a register card."""
    if direction not in ("in", "out"):
        raise Http404
    income = direction == "in"
    form = CashForm(request.POST, request=request)
    if not form.is_valid():
        messages.error(request, "; ".join(" ".join(errors) for errors in form.errors.values()))
        return redirect("finance")
    data = form.cleaned_data
    try:
        services.income_or_expense(account=data["account"], method=data["method"], amount=data["amount"],
                                   income=income, user=request.user, note=data["note"])
    except BusinessError as exc:
        messages.error(request, f"{translate(exc.code, request.lang)} {exc.detail or ''}".strip())
    else:
        label = translate("kind_income" if income else "kind_expense", request.lang)
        messages.success(request, f"{label}: {money(data['amount'])} ({data['account'].name})")
    return redirect("finance")


@module_required("finance")
@require_POST
def move(request: HttpRequest) -> HttpResponse:
    """Move money between two registers of the shop (the "Ko'chirish" dialog on the finance page)."""
    form = MoveForm(request.POST, request=request)
    if not form.is_valid():
        messages.error(request, "; ".join(" ".join(errors) for errors in form.errors.values()))
        return redirect("finance")
    data = form.cleaned_data
    try:
        services.move_money(source=data["source"], target=data["target"], method=data["method"],
                            amount=data["amount"], user=request.user, note=data["note"])
    except BusinessError as exc:
        messages.error(request, f"{translate(exc.code, request.lang)} {exc.detail or ''}".strip())
    else:
        messages.success(request, f"{translate('move_done', request.lang)}: {money(data['amount'])} "
                                  f"({data['source'].name} → {data['target'].name})")
    return redirect("finance")


account_crud = Crud(
    model=Account, form=AccountForm, module="settings", url_name="account", title="accounts",
    new_label="new_account", tabs="settings/_tabs.html",
    queryset=lambda r: Account.objects.filter(organization=r.org).select_related("branch", "responsible"),
    columns=[Column("name", "name"), Column("branch", lambda a, r: a.branch.name),
             Column("responsible", lambda a, r: a.responsible.display_name if a.responsible
                    else translate("no_responsible", r.lang)),
             Column("cash", lambda a, r: money(a.balance_cash), "num"),
             Column("card", lambda a, r: money(a.balance_card), "num"),
             Column("transfer", lambda a, r: money(a.balance_transfer), "num"),
             Column("status", lambda a, r: translate("active" if a.is_active else "inactive", r.lang))])
