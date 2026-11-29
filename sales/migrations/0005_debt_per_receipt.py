"""Debt is now tracked per receipt. Existing customer debts are spread over their newest credit receipts,
so the open receipts always add up to the customer's debt (older ones count as paid first)."""
from decimal import Decimal

import django.db.models.deletion
from django.db import migrations, models


def spread_debts(apps, schema_editor):
    Customer = apps.get_model("sales", "Customer")
    Sale = apps.get_model("sales", "Sale")
    for customer in Customer.objects.all().iterator():
        left = max(customer.debt, Decimal("0"))
        for sale in Sale.objects.filter(customer=customer, debt_amount__gt=0).order_by("-created_at", "-pk"):
            open_part = min(sale.debt_amount, left)
            left -= open_part
            sale.debt_settled = sale.debt_amount - open_part
            sale.save(update_fields=["debt_settled"])


class Migration(migrations.Migration):
    dependencies = [("sales", "0004_fill_sale_numbers")]

    operations = [
        migrations.AddField(
            model_name="sale", name="debt_settled",
            field=models.DecimalField(decimal_places=2, default=Decimal("0"), max_digits=14,
                                      help_text="Part of debt_amount already paid back or cancelled by returns"),
        ),
        migrations.AddField(
            model_name="debtpayment", name="sale",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name="debt_payments", to="sales.sale",
                                    help_text="The receipt chosen when paying; empty = oldest receipts first"),
        ),
        migrations.RunPython(spread_debts, migrations.RunPython.noop),
    ]
