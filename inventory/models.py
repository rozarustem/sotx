"""Catalogue and stock: products, warehouses, per-warehouse stock with expiry lots, movements,
transfers between warehouses/branches and stock counts (inventarizatsiya)."""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import Branch, TenantModel

ZERO = Decimal("0")


class Category(TenantModel):
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self) -> str:
        return self.name


class Unit(TenantModel):
    """Unit of measure ("o'lchov birligi"). Every shop keeps its own list: dona, kg, metr, quti..."""

    name = models.CharField(max_length=30)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["organization", "name"], name="uniq_unit_per_org")]

    def __str__(self) -> str:
        return self.name


class Product(TenantModel):
    name = models.CharField(max_length=200, db_index=True)
    barcode = models.CharField(max_length=64, blank=True, db_index=True)
    sku = models.CharField(max_length=64, blank=True)
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL)
    # Photos are stored in Amazon S3 when USE_S3=1 (see settings.STORAGES).
    image = models.ImageField(upload_to="products/", blank=True)
    price = models.DecimalField(max_digits=14, decimal_places=2)
    cost = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    min_stock = models.DecimalField(max_digits=14, decimal_places=3, default=ZERO,
                                    help_text="Red below or at this quantity")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="products")
    track_expiry = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["organization", "barcode"], name="uniq_barcode_per_org",
                                               condition=~models.Q(barcode=""))]

    def __str__(self) -> str:
        return self.name


class Warehouse(TenantModel):
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name="warehouses")
    name = models.CharField(max_length=120)
    is_default = models.BooleanField(default=False, help_text="POS sells from this warehouse")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["branch__name", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.branch.name})"


class Stock(models.Model):
    """Authoritative quantity of a product in a warehouse. The row is locked on every change."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="stocks")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name="stocks")
    quantity = models.DecimalField(max_digits=14, decimal_places=3, default=ZERO)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["product", "warehouse"], name="uniq_stock")]


class StockLot(models.Model):
    """Part of a stock with its own expiry date; consumed first-expiry-first-out."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="lots")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name="lots")
    expiry_date = models.DateField(null=True, blank=True)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["expiry_date", "received_at"]


class MovementReason(TenantModel):
    """'Ko'chirish sabablari' - why stock was moved or adjusted."""

    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class StockMovement(TenantModel):
    """Append-only journal of every stock change."""

    class Kind(models.TextChoices):
        PURCHASE = "purchase", "purchase"
        SALE = "sale", "sale"
        RETURN = "return", "return"
        TRANSFER_OUT = "transfer_out", "transfer_out"
        TRANSFER_IN = "transfer_in", "transfer_in"
        INVENTORY = "inventory", "inventory"
        ADJUST = "adjust", "adjust"

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="movements")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE)
    kind = models.CharField(max_length=14, choices=Kind.choices)
    quantity = models.DecimalField(max_digits=14, decimal_places=3, help_text="Signed: + in, - out")
    balance_after = models.DecimalField(max_digits=14, decimal_places=3)
    reason = models.ForeignKey(MovementReason, null=True, blank=True, on_delete=models.SET_NULL)
    reference = models.CharField(max_length=60, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class Transfer(TenantModel):
    """Moves goods between two warehouses: same branch = internal, different branches = mutual."""

    class Status(models.TextChoices):
        DRAFT = "draft", "draft"
        DONE = "done", "done"

    source = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="transfers_out")
    target = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="transfers_in")
    reason = models.ForeignKey(MovementReason, null=True, blank=True, on_delete=models.SET_NULL)
    note = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.DRAFT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    @property
    def is_internal(self) -> bool:
        return self.source.branch_id == self.target.branch_id


class TransferItem(models.Model):
    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)


class InventoryCount(TenantModel):
    """Stock-taking: the expected quantity is snapshotted, the counted one entered, then applied."""

    class Status(models.TextChoices):
        DRAFT = "draft", "draft"
        DONE = "done", "done"

    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT)
    note = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.DRAFT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class InventoryCountItem(models.Model):
    count = models.ForeignKey(InventoryCount, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    expected = models.DecimalField(max_digits=14, decimal_places=3)
    counted = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)

    @property
    def difference(self) -> Decimal:
        return (self.counted - self.expected) if self.counted is not None else ZERO


class LabelTemplate(TenantModel):
    """A price-label design: paper size in millimetres and the positioned elements (see inventory/labels.py)."""

    name = models.CharField(max_length=80)
    width_mm = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal("58"))
    height_mm = models.DecimalField(max_digits=5, decimal_places=1, default=Decimal("30"))
    elements = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self) -> str:
        return f"{self.name} ({self.width_mm.normalize():f}×{self.height_mm.normalize():f} mm)"
