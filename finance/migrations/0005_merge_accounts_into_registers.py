"""Old model: three accounts per branch (cash / card / transfer). New model: one cash register with all
payment methods inside it. Every branch's accounts are merged into its first account; balances and
transactions keep their payment method."""
from collections import defaultdict

from django.db import migrations


def merge(apps, schema_editor):
    Account = apps.get_model("finance", "Account")
    Transaction = apps.get_model("finance", "Transaction")
    by_branch = defaultdict(list)
    for account in Account.objects.order_by("pk"):
        by_branch[account.branch_id].append(account)
    for accounts in by_branch.values():
        register = next((a for a in accounts if a.type == "cash"), accounts[0])
        for account in accounts:
            method = account.type if account.type in ("cash", "card", "transfer") else "cash"
            field = f"balance_{method}"
            setattr(register, field, getattr(register, field) + account.balance)
            Transaction.objects.filter(account=account).update(account=register, method=method)
        register.name = "Asosiy kassa" if register.name in ("Naqd kassa", "Terminal", "Pul o'tkazish") else register.name
        register.save()
        Account.objects.filter(pk__in=[a.pk for a in accounts if a.pk != register.pk]).delete()


class Migration(migrations.Migration):
    dependencies = [("finance", "0004_register_fields")]
    operations = [migrations.RunPython(merge, migrations.RunPython.noop)]
