"""Forms for organization settings, branches, staff and sign-up."""
from datetime import timedelta

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils import timezone

from .forms import DateInput, TenantFormMixin
from .i18n import translate
from .models import ROLE_PRESETS, Branch, Module, Organization, PlatformSettings, ReturnReason, User


class OrganizationForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"name": "org_name", "phone": "phone", "address": "address", "inn": "inn",
              "usd_rate": "usd_rate", "receipt_footer": "receipt_footer"}

    class Meta:
        model = Organization
        fields = ["name", "phone", "address", "inn", "usd_rate", "receipt_footer"]


class BranchForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"name": "name", "address": "address", "phone": "phone", "is_active": "active"}

    class Meta:
        model = Branch
        fields = ["name", "address", "phone", "is_active"]


class ReturnReasonForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"name": "name", "returns_to_stock": "returns_to_stock"}

    class Meta:
        model = ReturnReason
        fields = ["name", "returns_to_stock"]


class StaffForm(TenantFormMixin, forms.ModelForm):
    LABELS = {"first_name": "first_name", "last_name": "last_name", "username": "username", "phone": "phone",
              "role": "role", "branch": "branch", "is_active": "active", "permissions": "permissions",
              "password": "password"}
    HINTS = {"branch": "branch_hint", "permissions": "permissions_hint"}

    permissions = forms.MultipleChoiceField(choices=Module.choices, required=False,
                                            widget=forms.CheckboxSelectMultiple)
    password = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False))

    class Meta:
        model = User
        fields = ["first_name", "last_name", "username", "phone", "role", "branch", "permissions", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        lang = self.lang
        self.fields["role"].choices = [(v, translate(f"role_{v}", lang)) for v, _ in User.Role.choices]
        self.fields["permissions"].choices = [(v, translate(v, lang)) for v, _ in Module.choices]
        self.fields["password"].help_text = translate("password_hint", lang) if self.instance.pk else ""
        self.fields["password"].required = not self.instance.pk
        self.fields["username"].help_text = ""
        if not self.instance.pk:
            self.initial.setdefault("permissions", ROLE_PRESETS["cashier"])

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(translate("username_taken", self.lang))
        return username

    def clean_password(self):
        password = self.cleaned_data.get("password")
        if password:
            validate_password(password)
        return password

    def save(self, commit=True):
        user = super().save(commit=False)
        user.organization = self.org
        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        if user.role == User.Role.OWNER:
            user.permissions = ROLE_PRESETS["owner"]
        if commit:
            user.save()
        return user


class ShopCreateForm(forms.Form):
    """Platform owner sells a licence: creates the shop and its owner's login in one step."""

    org_name = forms.CharField(max_length=150)
    phone = forms.CharField(max_length=40, required=False)
    first_name = forms.CharField(max_length=150)
    username = forms.CharField(max_length=150)
    password = forms.CharField(min_length=8, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    plan = forms.ChoiceField(choices=Organization.Plan.choices)
    paid_until = forms.DateField(widget=DateInput)
    note = forms.CharField(max_length=300, required=False)

    LABELS = {"org_name": "org_name", "phone": "phone", "first_name": "owner_name", "username": "username",
              "password": "password", "plan": "plan", "paid_until": "paid_until", "note": "note"}

    def __init__(self, *args, lang: str = "uz", **kwargs):
        super().__init__(*args, **kwargs)
        self.lang = lang
        for name, key in self.LABELS.items():
            self.fields[name].label = translate(key, lang)
            if not isinstance(self.fields[name].widget, forms.Select | DateInput):
                self.fields[name].widget.attrs["placeholder"] = translate(key, lang)
        self.fields["plan"].choices = [(v, translate(f"plan_{v}", lang)) for v, _ in Organization.Plan.choices]
        self.fields["paid_until"].initial = timezone.localdate() + timedelta(days=PlatformSettings.load().trial_days)

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError(translate("username_taken", self.lang))
        return username

    def clean_password(self):
        password = self.cleaned_data["password"]
        validate_password(password)
        return password


class ShopEditForm(forms.ModelForm):
    """Platform owner edits everything entered when the licence was sold: shop data and the owner's login.

    The password is not here on purpose: it is replaced with the "new password" button.
    """

    owner_name = forms.CharField(max_length=150)
    owner_username = forms.CharField(max_length=150)

    LABELS = {"name": "org_name", "phone": "phone", "owner_name": "owner_name", "owner_username": "username",
              "plan": "plan", "paid_until": "paid_until", "is_active": "active", "note": "note"}

    class Meta:
        model = Organization
        fields = ["name", "phone", "plan", "paid_until", "is_active", "note"]
        widgets = {"paid_until": DateInput}

    def __init__(self, *args, owner: User | None = None, lang: str = "uz", **kwargs):
        super().__init__(*args, **kwargs)
        self.owner, self.lang = owner, lang
        if owner is None:  # a shop without an owner account: nothing to edit there
            del self.fields["owner_name"]
            del self.fields["owner_username"]
        else:
            self.fields["owner_name"].initial = owner.first_name
            self.fields["owner_username"].initial = owner.username
        self.order_fields(["name", "phone", "owner_name", "owner_username", "plan", "paid_until", "is_active", "note"])
        for name, key in self.LABELS.items():
            if name in self.fields:
                self.fields[name].label = translate(key, lang)
                self.fields[name].help_text = ""
        self.fields["plan"].choices = [(v, translate(f"plan_{v}", lang)) for v, _ in Organization.Plan.choices]

    def clean_owner_username(self):
        username = self.cleaned_data["owner_username"].strip()
        if User.objects.filter(username__iexact=username).exclude(pk=self.owner.pk).exists():
            raise forms.ValidationError(translate("username_taken", self.lang))
        return username

    @transaction.atomic
    def save(self, commit=True):
        shop = super().save(commit=commit)
        if commit and self.owner is not None:
            self.owner.first_name = self.cleaned_data["owner_name"]
            self.owner.username = self.cleaned_data["owner_username"]
            self.owner.save(update_fields=["first_name", "username"])
        return shop


class PlatformSettingsForm(forms.ModelForm):
    LABELS = {"trial_days": "trial_days", "usd_rate": "usd_rate", "receipt_footer": "receipt_footer",
              "branch_name": "default_branch_name", "warehouse_name": "default_warehouse_name",
              "register_name": "default_register_name"}

    class Meta:
        model = PlatformSettings
        fields = ["trial_days", "usd_rate", "receipt_footer", "branch_name", "warehouse_name", "register_name"]

    def __init__(self, *args, lang: str = "uz", **kwargs):
        super().__init__(*args, **kwargs)
        for name, key in self.LABELS.items():
            self.fields[name].label = translate(key, lang)
            self.fields[name].help_text = ""
