"""Cash registers (one physical till takes every payment method) and the money ledger."""
from decimal import Decimal

from django.conf import settings
from django.db import models

from core.models import Branch, TenantModel

ZERO = Decimal("0")
METHODS = ("cash", "card", "transfer")  # "debt" is not money: it lives on the customer


class Account(TenantModel):
    """A cash register ("kassa"). It holds three separate balances: cash, card terminal and transfers."""

    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name="accounts")
    name = models.CharField(max_length=120)
    responsible = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="registers", help_text="Employee accountable for this till")
    balance_cash = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    balance_card = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    balance_transfer = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["branch__name", "pk"]

    def __str__(self) -> str:
        return f"{self.name} ({self.branch.name})"

    def balance_of(self, method: str) -> Decimal:
        return getattr(self, f"balance_{method}")

    @property
    def total(self) -> Decimal:
        return self.balance_cash + self.balance_card + self.balance_transfer


# Reasons of the "Kirim" / "Chiqim" dialogs (also stored in Transaction.category).
# DEBT_IN / DEBT_OUT settle one open debt chosen from a list (debts/selectors.py): a customer's credit receipt or a
# loan we gave come in; a supplier's invoice or a loan we took go out.
DEBT_IN = "debt_in"
DEBT_OUT = "debt_out"
INCOME_REASONS = (DEBT_IN, "loan_received", "owner_investment", "other_income")
EXPENSE_REASONS = (DEBT_OUT, "loan_given", "rent", "salary", "utilities", "tax", "household", "other_expense")
OTHER_REASONS = ("other_income", "other_expense")  # these need a note: "other" says nothing by itself
LOAN_OPENS = {"loan_received": "taken", "loan_given": "given"}  # reason -> Loan.direction


class Transaction(TenantModel):
    class Kind(models.TextChoices):
        SALE = "sale", "sale"
        REFUND = "refund", "refund"
        DEBT_PAYMENT = "debt_payment", "debt_payment"
        PURCHASE = "purchase", "purchase"
        SUPPLIER_PAYMENT = "supplier_payment", "supplier_payment"
        INCOME = "income", "income"
        EXPENSE = "expense", "expense"
        MOVE = "move", "move"  # between two registers of the same shop

    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="transactions")
    method = models.CharField(max_length=8, default="cash")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2, help_text="Signed: + in, - out")
    balance_after = models.DecimalField(max_digits=16, decimal_places=2, help_text="Balance of this method after")
    reference = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=200, blank=True)
    category = models.CharField(max_length=20, blank=True, help_text="Why money came in / went out (REASONS)")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class Loan(TenantModel):
    """Money borrowed by the shop (taken) or lent by it (given) through a till; paid back in parts."""

    class Direction(models.TextChoices):
        TAKEN = "taken", "taken"  # we owe this person
        GIVEN = "given", "given"  # this person owes us

    direction = models.CharField(max_length=5, choices=Direction.choices)
    person = models.CharField(max_length=150)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    returned = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    note = models.CharField(max_length=150, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self) -> str:
        return self.person

    @property
    def open_amount(self) -> Decimal:
        return self.amount - self.returned
