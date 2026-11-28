"""Unit tests for inventory services and selectors that pages only reach indirectly."""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.test import TestCase
from django.utils import timezone

from core.errors import BusinessError
from core.testing import make_org, make_product

from . import labels, selectors, services
from .models import InventoryCount


class StockCountEntryTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.warehouse = self.branch.default_warehouse
        self.milk = make_product(self.org, "Sut", stock="10", warehouse=self.warehouse)
        self.bread = make_product(self.org, "Non", stock="5", warehouse=self.warehouse)
        self.count = services.start_inventory(warehouse=self.warehouse, user=self.owner)
        self.items = {i.product_id: i for i in self.count.items.all()}

    def test_save_counted_keeps_unposted_rows_and_ignores_negatives(self):
        milk, bread = self.items[self.milk.pk], self.items[self.bread.pk]
        self.assertEqual(services.save_counted(self.count, {milk.pk: Decimal("8")}), 1)
        self.assertEqual(services.save_counted(self.count, {bread.pk: Decimal("-1")}), 0)
        milk.refresh_from_db()
        bread.refresh_from_db()
        self.assertEqual((milk.counted, bread.counted), (Decimal("8"), None))

    def test_applied_count_cannot_be_edited(self):
        milk = self.items[self.milk.pk]
        services.save_counted(self.count, {milk.pk: Decimal("7")})
        self.assertEqual(services.apply_inventory(self.count, self.owner), 1)
        self.assertEqual(services.stock_of(self.milk, self.warehouse), Decimal("7"))
        self.count.refresh_from_db()
        self.assertEqual(self.count.status, InventoryCount.Status.DONE)
        with self.assertRaises(BusinessError):
            services.save_counted(self.count, {milk.pk: Decimal("1")})


class AvailabilityTests(TestCase):
    def test_ensure_available_refuses_more_than_in_stock(self):
        owner, branch = make_org()
        product = make_product(owner.organization, stock="3", warehouse=branch.default_warehouse)
        with transaction.atomic():
            services.ensure_available(product, branch.default_warehouse, Decimal("3"))
            with self.assertRaises(BusinessError):
                services.ensure_available(product, branch.default_warehouse, Decimal("3.5"))


class LabelServiceTests(TestCase):
    def setUp(self):
        self.owner, _ = make_org()
        self.org = self.owner.organization

    def test_empty_design_when_preset_is_unknown(self):
        template = services.create_label_template(self.org, preset_key="nope", default_name="Yangi")
        self.assertEqual((template.name, template.width_mm, template.elements), ("Yangi", Decimal("58"), []))

    def test_save_design_keeps_name_when_empty_and_cleans_size(self):
        template = services.create_label_template(self.org, preset_key="40x30")
        services.save_label_design(template, {"name": " ", "width": 9999, "height": "abc", "elements": "bad"})
        template.refresh_from_db()
        self.assertEqual(template.name, labels.PRESETS["40x30"]["name"])
        self.assertEqual((template.width_mm, template.height_mm), (labels.MAX_SIZE_MM, Decimal("30")))
        self.assertEqual(template.elements, [])

    def test_sample_product_and_missing_barcode_count(self):
        self.assertIsNone(selectors.label_sample_product(self.org))
        make_product(self.org, "Non")
        coded = make_product(self.org, "Sut", barcode="4006381333931")
        self.assertEqual(selectors.label_sample_product(self.org), coded)
        self.assertEqual(selectors.products_without_barcode(self.org), 1)


class DashboardCountTests(TestCase):
    def test_low_stock_and_expiring_counts(self):
        owner, branch = make_org()
        org, warehouse = owner.organization, branch.default_warehouse
        make_product(org, "Kam", stock="1", min_stock="2", warehouse=warehouse)
        make_product(org, "Yetarli", stock="50", min_stock="2", warehouse=warehouse)
        make_product(org, "Eskiradi", stock="5", min_stock="1", warehouse=warehouse,
                     expiry=timezone.localdate() + timedelta(days=3))
        self.assertEqual(selectors.low_stock_count([warehouse]), 1)
        self.assertEqual(selectors.expiring_count([warehouse]), 1)
        self.assertEqual(selectors.expiring_count([warehouse], within_days=1), 0)
