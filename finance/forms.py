from decimal import Decimal

from django import forms

from core.forms import TenantFormMixin
from core.i18n import translate
from core.models import User

from .models import METHODS, Account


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
    """Manual income ("Kirim") or expense ("Chiqim") on one payment method of a register."""

    LABELS = {"account": "account", "method": "pay_method", "amount": "amount", "note": "note"}

    account = forms.ModelChoiceField(queryset=Account.objects.filter(is_active=True).select_related("branch"))
    method = forms.ChoiceField(choices=[(m, m) for m in METHODS])
    amount = forms.DecimalField(min_value=Decimal("1"), max_digits=14, decimal_places=2)
    note = forms.CharField(max_length=200)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["method"].choices = [(m, translate(m, self.lang)) for m in METHODS]
