from django import forms

from core.forms import DateInput, TenantFormMixin
from core.i18n import translate
from inventory.models import Warehouse

from .models import Purchase, Supplier


class SupplierForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"name": "name", "phone": "phone", "inn": "inn", "address": "address"}

    class Meta:
        model = Supplier
        fields = ["name", "phone", "inn", "address"]


class PurchaseForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"supplier": "supplier", "warehouse": "warehouse", "date": "date", "invoice_no": "invoice_no",
              "note": "note"}

    class Meta:
        model = Purchase
        fields = ["supplier", "warehouse", "date", "invoice_no", "note"]
        widgets = {"date": DateInput}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["warehouse"].queryset = Warehouse.objects.filter(organization=self.org, is_active=True)
        self.fields["supplier"].empty_label = f"— {translate('self_purchase', self.lang)} —"
        branch = getattr(self.request, "branch", None)
        if branch and not self.instance.pk:
            self.fields["warehouse"].initial = branch.default_warehouse
