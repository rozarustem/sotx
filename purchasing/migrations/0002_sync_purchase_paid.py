"""Supplier payments now also mark invoices as paid. Bring existing invoices in line with the supplier's debt:
the open invoices add up to what the shop still owes (older ones count as paid first)."""
from decimal import Decimal

from django.db import migrations


def sync_paid(apps, schema_editor):
    Supplier = apps.get_model("purchasing", "Supplier")
    Purchase = apps.get_model("purchasing", "Purchase")
    for supplier in Supplier.objects.all().iterator():
        left = max(supplier.debt, Decimal("0"))
        for purchase in Purchase.objects.filter(supplier=supplier, status="received").order_by("-date", "-pk"):
            open_part = min(max(purchase.total - purchase.paid, Decimal("0")), left)
            left -= open_part
            paid = purchase.total - open_part
            if paid != purchase.paid:
                purchase.paid = paid
                purchase.save(update_fields=["paid"])


class Migration(migrations.Migration):
    dependencies = [("purchasing", "0001_initial")]

    operations = [migrations.RunPython(sync_paid, migrations.RunPython.noop)]
