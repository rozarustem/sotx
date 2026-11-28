from decimal import Decimal

from django import forms

from core.forms import TenantFormMixin
from core.i18n import translate

from .models import Category, InventoryCount, MovementReason, Product, Transfer, Unit, Warehouse


class CategoryForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"name": "name"}

    class Meta:
        model = Category
        fields = ["name"]


class ProductForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"name": "name", "barcode": "barcode", "sku": "sku", "category": "category", "image": "image",
              "price": "sell_price", "cost": "cost", "min_stock": "min_stock", "unit": "unit",
              "track_expiry": "track_expiry", "is_active": "active"}
    HINTS = {"min_stock": "min_stock_hint"}

    class Meta:
        model = Product
        fields = ["name", "barcode", "sku", "category", "unit", "price", "cost", "min_stock", "track_expiry",
                  "image", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["unit"].empty_label = None
        if not self.instance.pk:  # new products default to the shop's "dona"
            self.fields["unit"].initial = self.fields["unit"].queryset.filter(name="dona").first()
        self.fields["name"].widget.attrs["autofocus"] = True
        # A barcode scanner ends with Enter: keep it from submitting the form (static/js/ui.js).
        self.fields["barcode"].widget.attrs.update({"data-scan-field": "1", "autocomplete": "off"})
        for name in ("price", "cost"):
            self.fields[name].widget.attrs.update({"step": "any", "inputmode": "numeric"})

    def clean_barcode(self):
        barcode = (self.cleaned_data.get("barcode") or "").strip()
        if barcode and Product.objects.filter(organization=self.org, barcode=barcode).exclude(
                pk=self.instance.pk).exists():
            raise forms.ValidationError(translate("barcode", self.lang) + ": " + barcode + " ✕")
        return barcode


class UnitForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"name": "name"}

    class Meta:
        model = Unit
        fields = ["name"]

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if Unit.objects.filter(organization=self.org, name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(f"{name} ✕")
        return name


class WarehouseForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"branch": "branch", "name": "name", "is_default": "default_wh", "is_active": "active"}

    class Meta:
        model = Warehouse
        fields = ["branch", "name", "is_default", "is_active"]


class MovementReasonForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"name": "name"}

    class Meta:
        model = MovementReason
        fields = ["name"]


class TransferForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"source": "source", "target": "target", "reason": "reason", "note": "note"}

    class Meta:
        model = Transfer
        fields = ["source", "target", "reason", "note"]

    def __init__(self, *args, internal: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        self.internal = internal
        active = Warehouse.objects.filter(organization=self.org, is_active=True).select_related("branch")
        self.fields["source"].queryset = active
        self.fields["target"].queryset = active

    def clean(self):
        data = super().clean()
        source, target = data.get("source"), data.get("target")
        if source and target:
            if source == target:
                raise forms.ValidationError(translate("same_warehouse", self.lang))
            same_branch = source.branch_id == target.branch_id
            if self.internal and not same_branch:
                raise forms.ValidationError(translate("internal_transfers", self.lang) + ": " +
                                            translate("branch", self.lang) + " ✕")
            if not self.internal and same_branch:
                raise forms.ValidationError(translate("branch_transfers", self.lang) + ": " +
                                            translate("branch", self.lang) + " ✕")
        return data


class InventoryStartForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"warehouse": "warehouse", "note": "note"}

    class Meta:
        model = InventoryCount
        fields = ["warehouse", "note"]


def parse_decimal(value: str | None) -> Decimal | None:
    try:
        return Decimal(str(value).replace(",", ".").replace(" ", "")) if value not in (None, "") else None
    except ArithmeticError:
        return None
