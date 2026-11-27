"""Shop settings: organization details, branches, registers and return reasons."""
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from ..crud import Column, Crud
from ..forms_admin import BranchForm, OrganizationForm, ReturnReasonForm
from ..i18n import translate
from ..models import Branch, ReturnReason
from ..permissions import module_required
from ..services import create_branch

SETTINGS_TABS = [("organization", "organization"), ("branches", "branches"), ("accounts", "accounts"),
                 ("return_reasons", "return_reasons"), ("subscription", "subscription")]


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
