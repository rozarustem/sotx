"""Tenant (organization), branches, users with module permissions, subscription."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

TRIAL_DAYS = 14


class Organization(models.Model):
    """One customer of the platform (a shop / a chain). Every business row belongs to one."""

    class Plan(models.TextChoices):
        TRIAL = "trial", "Trial"
        START = "start", "Start"
        BUSINESS = "business", "Business"

    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=40, blank=True)
    address = models.CharField(max_length=200, blank=True)
    inn = models.CharField("INN", max_length=20, blank=True)
    usd_rate = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("12600"))
    receipt_footer = models.CharField(max_length=200, default="Xaridingiz uchun rahmat!")
    plan = models.CharField(max_length=10, choices=Plan.choices, default=Plan.TRIAL)
    paid_until = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True, help_text="Off = blocked by the platform owner")
    note = models.CharField(max_length=300, blank=True, help_text="Platform owner's private note (contract, contact)")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if self.paid_until is None:
            self.paid_until = timezone.localdate() + timedelta(days=PlatformSettings.load().trial_days)
        super().save(*args, **kwargs)

    @property
    def days_left(self) -> int:
        return (self.paid_until - timezone.localdate()).days if self.paid_until else 0

    @property
    def is_active_subscription(self) -> bool:
        return self.days_left >= 0

    @property
    def can_work(self) -> bool:
        """Staff may use the system only while the shop is enabled and paid for."""
        return self.is_active and self.is_active_subscription


class TenantModel(models.Model):
    """Base for every business table: rows are always filtered by the user's organization."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")

    class Meta:
        abstract = True


class Branch(TenantModel):
    name = models.CharField(max_length=120)
    address = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def default_warehouse(self):
        return self.warehouses.filter(is_active=True).order_by("-is_default", "pk").first()


class Module(models.TextChoices):
    """Permission units: one per sidebar section."""

    DASHBOARD = "dashboard", "dashboard"
    POS = "pos", "pos"
    PURCHASES = "purchases", "purchases"
    WAREHOUSE = "warehouse", "warehouse"
    PRODUCTS = "products", "products"
    FINANCE = "finance", "finance"
    CUSTOMERS = "customers", "customers"
    STAFF = "staff", "staff"
    REPORTS = "reports", "reports"
    RETURNS = "returns", "returns"
    SETTINGS = "settings", "settings"


ROLE_PRESETS: dict[str, list[str]] = {
    "owner": [m.value for m in Module],
    "manager": [m.value for m in Module if m not in (Module.STAFF, Module.SETTINGS)],
    "cashier": [Module.POS, Module.CUSTOMERS, Module.RETURNS],
    "storekeeper": [Module.PURCHASES, Module.WAREHOUSE, Module.PRODUCTS],
    "accountant": [Module.DASHBOARD, Module.FINANCE, Module.REPORTS, Module.CUSTOMERS],
}


class User(AbstractUser):
    class Role(models.TextChoices):
        OWNER = "owner", "owner"
        MANAGER = "manager", "manager"
        CASHIER = "cashier", "cashier"
        STOREKEEPER = "storekeeper", "storekeeper"
        ACCOUNTANT = "accountant", "accountant"

    organization = models.ForeignKey(Organization, null=True, blank=True, on_delete=models.CASCADE,
                                     related_name="users")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.CASHIER)
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL,
                               help_text="Empty = all branches")
    permissions = models.JSONField(default=list, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    language = models.CharField(max_length=2, default="uz")

    @property
    def is_owner(self) -> bool:
        return self.role == self.Role.OWNER

    def can(self, module: str) -> bool:
        return self.is_owner or module in self.permissions

    @property
    def own_reports_only(self) -> bool:
        """Cashiers without the reports permission still see reports - of their own sales only."""
        return not self.can("reports") and self.can("pos")

    @property
    def can_open_reports(self) -> bool:
        return self.can("reports") or self.own_reports_only

    @property
    def display_name(self) -> str:
        return self.get_full_name() or self.username


class ReturnReason(TenantModel):
    name = models.CharField(max_length=120)
    returns_to_stock = models.BooleanField(default=True, help_text="Off for damaged goods")

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class PlatformSettings(models.Model):
    """Platform-wide values the platform owner edits in the panel (one row). New shops start from these."""

    trial_days = models.PositiveIntegerField(default=TRIAL_DAYS)
    usd_rate = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("12600"))
    receipt_footer = models.CharField(max_length=200, default="Xaridingiz uchun rahmat!")
    branch_name = models.CharField(max_length=120, default="Asosiy filial")
    warehouse_name = models.CharField(max_length=120, default="Asosiy ombor")
    register_name = models.CharField(max_length=120, default="Asosiy kassa")

    class Meta:
        verbose_name_plural = "platform settings"

    def __str__(self) -> str:
        return "Platform settings"

    @classmethod
    def load(cls) -> "PlatformSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class DefaultItem(models.Model):
    """Starter lists every new shop receives (units, return / movement reasons, categories).

    Edited by the platform owner; a shop changes its own copy afterwards without affecting others."""

    class Kind(models.TextChoices):
        UNIT = "unit", "unit"
        RETURN_REASON = "return_reason", "return_reason"
        MOVEMENT_REASON = "movement_reason", "movement_reason"
        CATEGORY = "category", "category"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    name = models.CharField(max_length=120)
    returns_to_stock = models.BooleanField(default=True, help_text="Return reasons only")
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["kind", "position", "pk"]
        constraints = [models.UniqueConstraint(fields=["kind", "name"], name="uniq_default_item")]

    def __str__(self) -> str:
        return self.name
