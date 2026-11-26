"""Give every shop its own unit list and point existing products at it (pcs -> dona, l -> litr...)."""
from django.db import migrations

DEFAULT_UNITS = ["dona", "kg", "gramm", "litr", "metr", "qadoq", "quti"]
OLD_CODES = {"pcs": "dona", "kg": "kg", "l": "litr", "pack": "qadoq"}


def fill(apps, schema_editor):
    Organization = apps.get_model("core", "Organization")
    Unit = apps.get_model("inventory", "Unit")
    Product = apps.get_model("inventory", "Product")
    for org in Organization.objects.all():
        units = {name: Unit.objects.get_or_create(organization=org, name=name)[0] for name in DEFAULT_UNITS}
        for code, name in OLD_CODES.items():
            Product.objects.filter(organization=org, unit=code).update(measure=units[name])
        Product.objects.filter(organization=org, measure__isnull=True).update(measure=units["dona"])


class Migration(migrations.Migration):
    dependencies = [("inventory", "0003_unit_model"), ("core", "0002_org_active_note")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
