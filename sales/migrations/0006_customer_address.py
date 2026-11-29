from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sales", "0005_debt_per_receipt")]

    operations = [
        migrations.AddField(model_name="customer", name="address",
                            field=models.CharField(blank=True, max_length=200)),
    ]
