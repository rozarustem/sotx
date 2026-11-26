from django import forms

from core.forms import TenantFormMixin

from .models import Customer


class CustomerForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"name": "name", "phone": "phone", "note": "note"}

    class Meta:
        model = Customer
        fields = ["name", "phone", "note"]
