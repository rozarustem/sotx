from decimal import Decimal

from django.conf import settings
from django.db import models

from core.models import Branch, ReturnReason, TenantModel
from inventory.models import Product, Warehouse

ZERO = Decimal("0")


class Customer(TenantModel):
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=40, blank=True)
    address = models.CharField(max_length=200, blank=True)
    note = models.CharField(max_length=200, blank=True)
    debt = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Sale(TenantModel):
    # Receipt number: 1, 2, 3... separately for every shop (the pk is shared by all shops).
    number = models.PositiveIntegerField(null=True, db_index=True)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT)
    cashier = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2)
    discount = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    paid_cash = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    paid_card = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    paid_transfer = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    debt_amount = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    debt_settled = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO,
                                       help_text="Part of debt_amount already paid back or cancelled by returns")
    cash_received = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    change = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [models.UniqueConstraint(fields=["organization", "number"], name="uniq_sale_number_per_org")]

    def __str__(self) -> str:
        return f"#{self.number}"

    @property
    def open_debt(self) -> Decimal:
        """What the customer still owes for this receipt."""
        return self.debt_amount - self.debt_settled

    @property
    def paid_ratio(self) -> Decimal:
        """Share of the list price actually charged (accounts for the sale discount)."""
        return self.total / self.subtotal if self.subtotal else Decimal("1")

    @property
    def payment_label(self) -> str:
        parts = [name for name, value in (("cash", self.paid_cash), ("card", self.paid_card),
                                          ("transfer", self.paid_transfer), ("debt", self.debt_amount)) if value]
        return parts[0] if len(parts) == 1 else "mixed"


class SaleItem(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, null=True, on_delete=models.SET_NULL)
    name = models.CharField(max_length=200)  # snapshot: survives product rename/delete
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    price = models.DecimalField(max_digits=14, decimal_places=2)
    cost = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    returned_qty = models.DecimalField(max_digits=14, decimal_places=3, default=ZERO)

    @property
    def line_total(self) -> Decimal:
        return self.price * self.quantity

    @property
    def returnable_qty(self) -> Decimal:
        return self.quantity - self.returned_qty


class SaleReturn(TenantModel):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="returns")
    reason = models.ForeignKey(ReturnReason, null=True, blank=True, on_delete=models.SET_NULL)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    refund_amount = models.DecimalField(max_digits=14, decimal_places=2)
    debt_offset = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    refund_method = models.CharField(max_length=8, default="cash")
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    @property
    def cash_back(self) -> Decimal:
        return self.refund_amount - self.debt_offset


class DebtPayment(TenantModel):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="payments")
    sale = models.ForeignKey(Sale, null=True, blank=True, on_delete=models.SET_NULL, related_name="debt_payments",
                             help_text="The receipt chosen when paying; empty = oldest receipts first")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    method = models.CharField(max_length=8, default="cash")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class SaleReturnItem(models.Model):
    sale_return = models.ForeignKey(SaleReturn, on_delete=models.CASCADE, related_name="items")
    sale_item = models.ForeignKey(SaleItem, on_delete=models.CASCADE)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
