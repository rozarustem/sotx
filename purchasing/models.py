"""Suppliers and purchase documents (goods received into a warehouse)."""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import TenantModel
from inventory.models import Product, Warehouse

ZERO = Decimal("0")


class Supplier(TenantModel):
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=40, blank=True)
    inn = models.CharField("INN", max_length=20, blank=True)
    address = models.CharField(max_length=200, blank=True)
    debt = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO,
                               help_text="What we still owe this supplier")

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Purchase(TenantModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "draft"
        RECEIVED = "received", "received"

    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.PROTECT,
                                 help_text="Empty = bought by the shop itself")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT)
    date = models.DateField(default=timezone.localdate)
    invoice_no = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.DRAFT)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    paid = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date", "-pk"]

    @property
    def debt(self) -> Decimal:
        return self.total - self.paid


class PurchaseItem(models.Model):
    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    cost = models.DecimalField(max_digits=14, decimal_places=2)
    sell_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                     help_text="Optional: new selling price")
    expiry_date = models.DateField(null=True, blank=True)

    @property
    def line_total(self) -> Decimal:
        return self.cost * self.quantity
