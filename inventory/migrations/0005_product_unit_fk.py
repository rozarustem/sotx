"""Replace the fixed unit code with the link to the shop's Unit (filled in 0004)."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("inventory", "0004_fill_units")]

    operations = [
        migrations.RemoveField(model_name="product", name="unit"),
        migrations.RenameField(model_name="product", old_name="measure", new_name="unit"),
        migrations.AlterField(
            model_name="product", name="unit",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="products",
                                    to="inventory.unit"),
        ),
    ]
