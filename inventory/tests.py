from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.errors import BusinessError
from core.services import create_branch
from core.testing import make_org, make_product

from . import services
from .models import InventoryCount, Product, Stock, StockLot, StockMovement, Transfer, TransferItem, Unit, Warehouse


def qty(product, warehouse) -> Decimal:
    return services.stock_of(product, warehouse)


class StockServiceTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.wh = self.branch.default_warehouse

    def test_cannot_go_negative(self):
        product = make_product(self.org, stock="2", warehouse=self.wh)
        with self.assertRaises(BusinessError):
            services.change_stock(product=product, warehouse=self.wh, delta=Decimal("-3"), kind="sale")
        self.assertEqual(qty(product, self.wh), 2)

    def test_lots_are_consumed_first_expiry_first_out(self):
        today = timezone.localdate()
        product = make_product(self.org, stock="5", warehouse=self.wh, expiry=today + timedelta(days=30))
        services.change_stock(product=product, warehouse=self.wh, delta=Decimal("5"), kind="purchase",
                              expiry=today + timedelta(days=3))
        services.change_stock(product=product, warehouse=self.wh, delta=Decimal("-6"), kind="sale")
        lots = list(StockLot.objects.filter(product=product))
        self.assertEqual(len(lots), 1)
        self.assertEqual(lots[0].expiry_date, today + timedelta(days=30))
        self.assertEqual(lots[0].quantity, 4)

    def test_every_change_is_journaled(self):
        product = make_product(self.org, stock="5", warehouse=self.wh)
        services.change_stock(product=product, warehouse=self.wh, delta=Decimal("-2"), kind="sale")
        last = StockMovement.objects.filter(product=product).first()
        self.assertEqual((last.quantity, last.balance_after), (Decimal("-2"), Decimal("3")))


class TransferTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.wh = self.branch.default_warehouse
        self.wh2 = Warehouse.objects.create(organization=self.org, branch=self.branch, name="Vitrina")
        self.branch2 = create_branch(self.org, "Filial 2")
        self.expiry = timezone.localdate() + timedelta(days=10)
        self.product = make_product(self.org, stock="10", warehouse=self.wh, expiry=self.expiry)

    def _transfer(self, target, quantity="4"):
        transfer = Transfer.objects.create(organization=self.org, source=self.wh, target=target)
        TransferItem.objects.create(transfer=transfer, product=self.product, quantity=Decimal(quantity))
        return transfer

    def test_internal_transfer_moves_stock_and_expiry(self):
        transfer = self._transfer(self.wh2)
        services.complete_transfer(transfer, self.owner)
        self.assertEqual(qty(self.product, self.wh), 6)
        self.assertEqual(qty(self.product, self.wh2), 4)
        self.assertEqual(StockLot.objects.get(warehouse=self.wh2).expiry_date, self.expiry)
        transfer.refresh_from_db()
        self.assertTrue(transfer.is_internal)

    def test_transfer_cannot_run_twice(self):
        transfer = self._transfer(self.branch2.default_warehouse)
        services.complete_transfer(transfer, self.owner)
        with self.assertRaises(BusinessError):
            services.complete_transfer(transfer, self.owner)
        self.assertEqual(qty(self.product, self.branch2.default_warehouse), 4)

    def test_transfer_fails_without_stock(self):
        transfer = self._transfer(self.wh2, quantity="50")
        with self.assertRaises(BusinessError):
            services.complete_transfer(transfer, self.owner)
        self.assertEqual(qty(self.product, self.wh), 10)

    def test_transfer_form_rejects_wrong_kind(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("transfer_new"), {
            "kind": "internal", "source": self.wh.pk, "target": self.branch2.default_warehouse.pk,
            "product": [self.product.pk], "qty": ["1"]})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Transfer.objects.exists())

    def test_transfer_form_creates_and_completes(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("transfer_new"), {
            "kind": "branch", "source": self.wh.pk, "target": self.branch2.default_warehouse.pk,
            "product": [self.product.pk, ""], "qty": ["3", ""], "complete": "1"})
        self.assertEqual(qty(self.product, self.branch2.default_warehouse), 3)


class InventoryCountTests(TestCase):
    def test_count_applies_differences(self):
        owner, branch = make_org()
        wh = branch.default_warehouse
        product = make_product(owner.organization, stock="10", warehouse=wh)
        other = make_product(owner.organization, name="Non", stock="5", warehouse=wh)
        count = services.start_inventory(warehouse=wh, user=owner)
        count.items.filter(product=product).update(counted=Decimal("8"))
        changed = services.apply_inventory(count, owner)
        self.assertEqual(changed, 1)
        self.assertEqual(qty(product, wh), 8)
        self.assertEqual(qty(other, wh), 5)  # not counted -> unchanged
        self.assertEqual(InventoryCount.objects.get().status, InventoryCount.Status.DONE)

    def test_saving_filtered_view_keeps_hidden_counts(self):
        owner, branch = make_org()
        wh = branch.default_warehouse
        product = make_product(owner.organization, stock="10", warehouse=wh)
        count = services.start_inventory(warehouse=wh, user=owner)
        item = count.items.get(product=product)
        item.counted = Decimal("7")
        item.save()
        self.client.force_login(owner)
        self.client.post(reverse("inventory_detail", args=[count.pk]), {"save": "1"})  # row not in the form
        item.refresh_from_db()
        self.assertEqual(item.counted, 7)


class ProductViewTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.dona = Unit.objects.get(organization=self.owner.organization, name="dona")
        self.client.force_login(self.owner)

    def test_shop_adds_its_own_unit_and_uses_it(self):
        self.client.post(reverse("unit_new"), {"name": "blok"})
        blok = Unit.objects.get(organization=self.owner.organization, name="blok")
        self.client.post(reverse("product_new"), {
            "name": "Sigaret", "barcode": "", "sku": "", "unit": blok.pk, "price": "30000", "cost": "25000",
            "min_stock": "2", "is_active": "on"})
        self.assertEqual(Product.objects.get(name="Sigaret").unit, blok)
        self.client.post(reverse("unit_new"), {"name": "Blok"})  # duplicate (case-insensitive) is rejected
        self.assertEqual(Unit.objects.filter(organization=self.owner.organization, name__iexact="blok").count(), 1)

    def test_units_are_per_shop(self):
        other, _ = make_org("Other", "other_owner")
        Unit.objects.create(organization=other.organization, name="tonna")
        page = self.client.get(reverse("product_new"))
        self.assertNotContains(page, "tonna")
        self.assertContains(page, "gramm")  # default list of a new shop

    def test_new_product_starts_at_zero_and_can_be_edited(self):
        self.client.post(reverse("product_new"), {
            "name": "Choy", "barcode": "123", "sku": "", "unit": self.dona.pk, "price": "25000", "cost": "19000",
            "min_stock": "3", "initial_stock": "12", "is_active": "on"})
        product = Product.objects.get(organization=self.owner.organization, name="Choy")
        self.assertEqual(qty(product, self.branch.default_warehouse), 0)  # "initial_stock" is ignored
        self.client.post(reverse("product_edit", args=[product.pk]), {
            "name": "Choy Ahmad", "barcode": "123", "sku": "", "unit": self.dona.pk, "price": "26000", "cost": "19000",
            "min_stock": "3", "is_active": "on"})
        product.refresh_from_db()
        self.assertEqual((product.name, product.price), ("Choy Ahmad", Decimal("26000")))

    def test_duplicate_barcode_rejected_within_org(self):
        make_product(self.owner.organization, barcode="555")
        response = self.client.post(reverse("product_new"), {
            "name": "X", "barcode": "555", "unit": self.dona.pk, "price": "1", "cost": "0", "min_stock": "0"})
        self.assertEqual(response.status_code, 200)

    def test_status_filters(self):
        wh = self.branch.default_warehouse
        make_product(self.owner.organization, "Ko'p", stock="50", warehouse=wh, min_stock="5")
        make_product(self.owner.organization, "Kam", stock="2", warehouse=wh, min_stock="5")
        make_product(self.owner.organization, "Yo'q", stock="0", warehouse=wh)
        names = lambda s: [p.name for p in self.client.get(reverse("product_list"), {"status": s}).context["products"]]  # noqa: E731
        self.assertEqual(names("low"), ["Kam"])
        self.assertEqual(names("ok"), ["Ko'p"])
        self.assertEqual(names("out"), ["Yo'q"])

    def test_expiry_filter(self):
        wh = self.branch.default_warehouse
        today = timezone.localdate()
        make_product(self.owner.organization, "Tez", stock="3", warehouse=wh, expiry=today + timedelta(days=3))
        make_product(self.owner.organization, "Uzoq", stock="3", warehouse=wh, expiry=today + timedelta(days=90))
        found = [p.name for p in self.client.get(reverse("product_list"), {"expiry": "7"}).context["products"]]
        self.assertEqual(found, ["Tez"])


class StockQueryTests(TestCase):
    def test_stock_rows_unique_per_warehouse(self):
        owner, branch = make_org()
        product = make_product(owner.organization, stock="1", warehouse=branch.default_warehouse)
        services.change_stock(product=product, warehouse=branch.default_warehouse, delta=Decimal("1"), kind="adjust")
        self.assertEqual(Stock.objects.filter(product=product).count(), 1)


class EmptySelectTests(TestCase):
    """Empty <select> values ('') must never crash a page (regression)."""

    def setUp(self):
        self.owner, self.branch = make_org()
        self.client.force_login(self.owner)

    def test_stock_list_with_all_warehouses(self):
        self.assertEqual(self.client.get(reverse("stock_list"), {"warehouse": ""}).status_code, 200)

    def test_inventory_apply_without_reason(self):
        wh = self.branch.default_warehouse
        product = make_product(self.owner.organization, stock="10", warehouse=wh)
        count = services.start_inventory(warehouse=wh, user=self.owner)
        item = count.items.get(product=product)
        response = self.client.post(reverse("inventory_detail", args=[count.pk]),
                                    {f"counted_{item.pk}": "8", "reason": "", "apply": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(qty(product, wh), 8)
