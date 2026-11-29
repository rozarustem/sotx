from decimal import Decimal

from django import forms

from core.forms import TenantFormMixin
from core.i18n import translate
from core.models import User
from debts.selectors import find as find_debt

from .models import DEBT_IN, DEBT_OUT, EXPENSE_REASONS, INCOME_REASONS, LOAN_OPENS, METHODS, OTHER_REASONS, Account


class AccountForm(TenantFormMixin, forms.ModelForm):
    """A cash register: every payment method goes through it; one employee answers for it."""

    LABELS = {"branch": "branch", "name": "name", "responsible": "responsible", "is_active": "active"}
    HINTS = {"responsible": "responsible_hint"}

    class Meta:
        model = Account
        fields = ["branch", "name", "responsible", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        staff = User.objects.filter(organization=self.org, is_active=True).order_by("first_name", "username")
        self.fields["responsible"].queryset = staff
        self.fields["responsible"].label_from_instance = lambda u: f"{u.display_name} ({u.username})"

    def clean(self):
        data = super().clean()
        user, branch = data.get("responsible"), data.get("branch")
        if user and branch and user.branch_id and user.branch_id != branch.pk:
            self.add_error("responsible", translate("responsible_other_branch", self.lang))
        return data



class MoveForm(TenantFormMixin, forms.Form):
    """Move money between two registers of the shop (on one payment method)."""

    LABELS = {"source": "move_from", "target": "move_to", "method": "pay_method", "amount": "amount", "note": "note"}

    source = forms.ModelChoiceField(queryset=Account.objects.filter(is_active=True).select_related("branch"))
    target = forms.ModelChoiceField(queryset=Account.objects.filter(is_active=True).select_related("branch"))
    method = forms.ChoiceField(choices=[(m, m) for m in METHODS])
    amount = forms.DecimalField(min_value=Decimal("1"), max_digits=14, decimal_places=2)
    note = forms.CharField(max_length=150, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["method"].choices = [(m, translate(m, self.lang)) for m in METHODS]

    def clean(self):
        data = super().clean()
        if data.get("source") and data.get("source") == data.get("target"):
            self.add_error("target", translate("move_same_register", self.lang))
        return data


class CashForm(TenantFormMixin, forms.Form):
    """Money in ("Kirim") or out ("Chiqim") of a register, always with a reason.

    DEBT_IN / DEBT_OUT settle one open debt picked from the list (`document` = "sale:12", "purchase:5", "loan:3";
    the page fills in what it still owes, static/js/cash.js). Taking or giving a loan needs the person's name.
    """

    LABELS = {"reason": "reason", "account": "account", "method": "pay_method", "person": "loan_person",
              "amount": "amount", "note": "note"}

    reason = forms.ChoiceField()
    account = forms.ModelChoiceField(queryset=Account.objects.filter(is_active=True).select_related("branch"))
    method = forms.ChoiceField(choices=[(m, m) for m in METHODS])
    person = forms.CharField(max_length=150, required=False)
    document = forms.CharField(max_length=30, required=False, widget=forms.HiddenInput)
    amount = forms.DecimalField(min_value=Decimal("1"), max_digits=14, decimal_places=2)
    note = forms.CharField(max_length=150, required=False)

    def __init__(self, *args, income: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        self.side = "in" if income else "out"
        reasons = INCOME_REASONS if income else EXPENSE_REASONS
        self.fields["reason"].choices = [(r, translate(f"reason_{r}", self.lang)) for r in reasons]
        self.fields["method"].choices = [(m, translate(m, self.lang)) for m in METHODS]

    @property
    def reason_config(self) -> dict:
        """What each reason needs on the page (static/js/cash.js): the list of open debts, or a person's name."""
        config = {(DEBT_IN if self.side == "in" else DEBT_OUT): {"debts": self.side}}
        config.update({reason: {"person": True} for reason in LOAN_OPENS})
        return config

    def clean(self):
        data = super().clean()
        reason = data.get("reason")
        if reason in (DEBT_IN, DEBT_OUT):
            data["debt"] = find_debt(self.org.pk, self.side, data.get("document", ""))
            if data["debt"] is None:
                self.add_error(None, translate("choose_debt", self.lang))
        elif reason in LOAN_OPENS and not data.get("person", "").strip():
            self.add_error("person", translate("required_field", self.lang))
        elif reason in OTHER_REASONS and not data.get("note"):
            self.add_error("note", translate("note_required", self.lang))
        return data
