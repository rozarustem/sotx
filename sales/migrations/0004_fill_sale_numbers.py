"""Give existing sales a per-shop receipt number and rewrite the 'sale #<pk>' references."""
from django.db import migrations


def fill_numbers(apps, schema_editor):
    Sale = apps.get_model("sales", "Sale")
    StockMovement = apps.get_model("inventory", "StockMovement")
    Transaction = apps.get_model("finance", "Transaction")
    counters: dict[int, int] = {}
    for sale in Sale.objects.order_by("created_at", "pk"):
        number = counters.get(sale.organization_id, 0) + 1
        counters[sale.organization_id] = number
        Sale.objects.filter(pk=sale.pk).update(number=number)
        old, new = f"sale #{sale.pk}", f"sale #{number}"
        if old != new:
            StockMovement.objects.filter(organization_id=sale.organization_id, reference=old).update(reference=new)
            Transaction.objects.filter(organization_id=sale.organization_id, reference=old).update(reference=new)


class Migration(migrations.Migration):
    dependencies = [
        ("sales", "0003_sale_number"),
        ("inventory", "0002_ordering_tiebreak"),
        ("finance", "0003_account_order"),
    ]

    operations = [migrations.RunPython(fill_numbers, migrations.RunPython.noop)]
