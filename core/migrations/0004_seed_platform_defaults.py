"""Move the starter lists that used to be hard-coded into the database, where the platform owner edits them."""
from django.db import migrations

UNITS = ["dona", "kg", "gramm", "litr", "metr", "qadoq", "quti"]
RETURN_REASONS = [("Mijoz fikrini o'zgartirdi", True), ("Sifatsiz / buzilgan", False), ("Muddati o'tgan", False),
                  ("Noto'g'ri mahsulot berilgan", True)]
MOVEMENT_REASONS = ["Filialga yetkazish", "Do'kon vitrinasiga", "Buzilgan / yaroqsiz", "Muddati o'tgan",
                    "Inventarizatsiya farqi"]


def seed(apps, schema_editor):
    DefaultItem = apps.get_model("core", "DefaultItem")
    PlatformSettings = apps.get_model("core", "PlatformSettings")
    PlatformSettings.objects.get_or_create(pk=1)
    rows = [("unit", name, True) for name in UNITS]
    rows += [("return_reason", name, to_stock) for name, to_stock in RETURN_REASONS]
    rows += [("movement_reason", name, True) for name in MOVEMENT_REASONS]
    for position, (kind, name, to_stock) in enumerate(rows):
        DefaultItem.objects.get_or_create(kind=kind, name=name,
                                          defaults={"returns_to_stock": to_stock, "position": position})


class Migration(migrations.Migration):
    dependencies = [("core", "0003_platform_defaults")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
