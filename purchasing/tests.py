from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.errors import BusinessError
from core.testing import make_org, make_product
from finance.models import Account
from finance.services import record, register_for
from inventory.models import StockLot, Transfer
from inventory.services import create_transfer, stock_of

from . import services
from .models import Purchase, Supplier


class PurchaseTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.wh = self.branch.default_warehouse
        self.supplier = Supplier.objects.create(organization=self.org, name="Coca-Cola")
        self.product = make_product(self.org, "Cola", price="11000", cost="8000", stock="0")
        self.client.force_login(self.owner)

    def fund(self, account, amount, method="cash"):
        with transaction.atomic():
            record(account=account, method=method, amount=Decimal(amount), kind="income")

    def test_cannot_pay_more_than_the_till_holds(self):
        purchase = self._create()
        cash = register_for(self.branch)
        with self.assertRaises(BusinessError) as ctx:
            services.receive_purchase(purchase, self.owner, paid=Decimal("1000"), account=cash)
        self.assertEqual(ctx.exception.code, "not_enough_money")
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, Purchase.Status.DRAFT)  # nothing was posted
        self.assertEqual(stock_of(self.product, self.wh), 0)

    def _create(self):
        expiry = (timezone.localdate() + timedelta(days=60)).isoformat()
        self.client.post(reverse("purchase_new"), {
            "supplier": self.supplier.pk, "warehouse": self.wh.pk, "date": timezone.localdate().isoformat(),
            "invoice_no": "F-1", "note": "", "product": [self.product.pk, ""], "qty": ["24", ""],
            "cost": ["8500", ""], "sell_price": ["12000", ""], "expiry": [expiry, ""]})
        return Purchase.objects.get()

    def test_draft_does_not_touch_stock(self):
        purchase = self._create()
        self.assertEqual(purchase.total, Decimal("204000"))
        self.assertEqual(stock_of(self.product, self.wh), 0)

    def test_receive_with_partial_payment(self):
        purchase = self._create()
        cash = register_for(self.branch)
        self.fund(cash, "150000")
        self.client.post(reverse("purchase_receive", args=[purchase.pk]),
                         {"paid": "100000", "account": cash.pk, "method": "cash"})
        purchase.refresh_from_db()
        self.product.refresh_from_db()
        self.supplier.refresh_from_db()
        cash.refresh_from_db()
        self.assertEqual(purchase.status, Purchase.Status.RECEIVED)
        self.assertEqual(stock_of(self.product, self.wh), 24)
        self.assertEqual((self.product.cost, self.product.price), (Decimal("8500"), Decimal("12000")))
        self.assertEqual(self.supplier.debt, Decimal("104000"))
        self.assertEqual(cash.balance_cash, Decimal("50000"))
        self.assertTrue(StockLot.objects.filter(product=self.product, expiry_date__isnull=False).exists())

    def test_receive_twice_is_blocked(self):
        purchase = self._create()
        services.receive_purchase(purchase, self.owner)
        with self.assertRaises(BusinessError):
            services.receive_purchase(purchase, self.owner)
        self.assertEqual(stock_of(self.product, self.wh), 24)

    def test_pay_supplier(self):
        services.receive_purchase(self._create(), self.owner)
        card = register_for(self.branch)
        self.fund(card, "10000", method="card")
        self.client.post(reverse("supplier_pay", args=[self.supplier.pk]),
                         {"amount": "4000", "account": card.pk, "method": "card"})
        self.supplier.refresh_from_db()
        self.assertEqual(self.supplier.debt, Decimal("200000"))
        self.assertEqual(Account.objects.get(pk=card.pk).balance_card, Decimal("6000"))

    def test_empty_document_is_not_saved(self):
        self.client.post(reverse("purchase_new"), {"warehouse": self.wh.pk, "date": "2026-11-25",
                                                   "product": [""], "qty": [""], "cost": [""]})
        self.assertFalse(Purchase.objects.exists())


class DraftDocumentServiceTests(TestCase):
    """Draft documents are saved by services: header and lines together, never an empty document."""

    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.product = make_product(self.org, price="1000", cost="600")

    def test_create_purchase_saves_lines_and_total(self):
        purchase = Purchase(organization=self.org, user=self.owner, warehouse=self.branch.default_warehouse)
        services.create_purchase(purchase, [services.PurchaseLine(self.product, Decimal(3), Decimal("600"))])
        purchase.refresh_from_db()
        self.assertEqual((purchase.total, purchase.items.count()), (Decimal("1800"), 1))

    def test_empty_documents_are_not_saved(self):
        with self.assertRaises(BusinessError):
            services.create_purchase(Purchase(organization=self.org, user=self.owner,
                                              warehouse=self.branch.default_warehouse), [])
        with self.assertRaises(BusinessError):
            create_transfer(Transfer(organization=self.org, user=self.owner, source=self.branch.default_warehouse,
                                     target=self.branch.default_warehouse), [])
        self.assertEqual((Purchase.objects.count(), Transfer.objects.count()), (0, 0))
