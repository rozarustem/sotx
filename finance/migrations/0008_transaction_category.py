from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0007_transaction_kind_move")]

    operations = [
        migrations.AddField(
            model_name="transaction", name="category",
            field=models.CharField(blank=True, help_text="Why money came in / went out (REASONS)", max_length=20),
        ),
    ]
