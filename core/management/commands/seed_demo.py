"""Create a demo organization with two branches, users, suppliers, products and stock.

Passwords are random and written to demo_credentials.txt (git-ignored)."""
import secrets
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from core.models import ROLE_PRESETS, Branch, Organization, User
from core.services import create_branch, register_organization
from inventory.models import Category, Product, StockMovement, Unit
from inventory.services import change_stock
from purchasing.models import Supplier
from sales.models import Customer

UNIT_NAMES = {"pcs": "dona", "kg": "kg"}

PRODUCTS = [
    # name, barcode, category, price, cost, min_stock, unit, stock, expiry_days
    ("Sut 1L", "4780000000011", "Sut mahsulotlari", 12000, 9000, 10, "pcs", 40, 6),
    ("Qatiq 0.5L", "4780000000080", "Sut mahsulotlari", 8000, 6000, 8, "pcs", 5, 3),
    ("Non", "4780000000028", "Non", 4000, 2800, 15, "pcs", 60, 2),
    ("Shakar", "4780000000035", "Oziq-ovqat", 14000, 11000, 10, "kg", 80, None),
    ("Guruch", "4780000000066", "Oziq-ovqat", 18000, 14000, 20, "kg", 100, None),
    ("Tuxum (10 dona)", "4780000000059", "Oziq-ovqat", 16000, 12500, 10, "pcs", 30, 20),
    ("Coca-Cola 1.5L", "4780000000042", "Ichimliklar", 11000, 8500, 12, "pcs", 48, 180),
    ("Choy Ahmad 100g", "4780000000073", "Ichimliklar", 25000, 19000, 5, "pcs", 3, 365),
    ("Pepsi 1L", "4780000000097", "Ichimliklar", 9000, 7000, 10, "pcs", 0, None),
    ("Shokolad Snickers", "4780000000103", "Shirinliklar", 7000, 5200, 10, "pcs", 36, 90),
]


class Command(BaseCommand):
    help = "Create demo data for local development."

    @transaction.atomic
    def handle(self, *args, **options):
        if Organization.objects.filter(name="Demo Market").exists():
            self.stdout.write("Demo Market already exists.")
            return
        passwords = {name: secrets.token_urlsafe(9) for name in ("owner", "kassir", "omborchi")}
        owner = register_organization(org_name="Demo Market", username="owner", password=passwords["owner"],
                                      first_name="Jasur", phone="+998901234567")
        org = owner.organization
        org.address = "Toshkent, Chilonzor 5"
        org.save()
        b1 = Branch.objects.get(organization=org)
        b1.name, b1.address = "Chilonzor filiali", "Chilonzor 5"
        b1.save()
        b2 = create_branch(org, "Yunusobod filiali", address="Yunusobod 12")

        User.objects.create_user(username="kassir", password=passwords["kassir"], first_name="Dilnoza",
                                 organization=org, role=User.Role.CASHIER, branch=b1,
                                 permissions=ROLE_PRESETS["cashier"])
        User.objects.create_user(username="omborchi", password=passwords["omborchi"], first_name="Bekzod",
                                 organization=org, role=User.Role.STOREKEEPER, permissions=ROLE_PRESETS["storekeeper"])

        Supplier.objects.create(organization=org, name="Coca-Cola Bottlers Uzbekistan", phone="+998712000000")
        Supplier.objects.create(organization=org, name="Nestle Distribution", phone="+998712111111")
        Customer.objects.create(organization=org, name="Ali Valiyev", phone="+998901112233")
        Customer.objects.create(organization=org, name="Malika Karimova", phone="+998935556677")

        today = timezone.localdate()
        wh1, wh2 = b1.default_warehouse, b2.default_warehouse
        for name, barcode, cat, price, cost, min_stock, unit, stock, expiry_days in PRODUCTS:
            category, _ = Category.objects.get_or_create(organization=org, name=cat)
            product = Product.objects.create(organization=org, name=name, barcode=barcode, category=category,
                                             price=Decimal(price), cost=Decimal(cost),
                                             unit=Unit.objects.get(organization=org, name=UNIT_NAMES[unit]),
                                             min_stock=Decimal(min_stock), track_expiry=expiry_days is not None)
            expiry = today + timedelta(days=expiry_days) if expiry_days else None
            for warehouse, qty in ((wh1, stock), (wh2, stock // 2)):
                if qty:
                    change_stock(product=product, warehouse=warehouse, delta=Decimal(qty),
                                 kind=StockMovement.Kind.ADJUST, user=owner, reference="opening", expiry=expiry)

        lines = [f"{u}: {p}" for u, p in passwords.items()]
        Path(settings.BASE_DIR / "demo_credentials.txt").write_text("\n".join(lines) + "\n")
        self.stdout.write("Demo data ready. Passwords saved to demo_credentials.txt.")
