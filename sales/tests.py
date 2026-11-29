from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from core.errors import BusinessError
from core.models import ReturnReason
from core.services import create_branch
from core.testing import make_org, make_product, make_user
from finance.models import Transaction
from finance.services import register_for
from inventory.models import Product, Unit
from inventory.services import apply_inventory, change_stock, start_inventory, stock_of
from purchasing.models import Purchase, PurchaseItem
from purchasing.services import receive_purchase

from .models import Customer, Sale
from .services import CartLine, create_return, create_sale, pay_debt


class SaleServiceTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.wh = self.branch.default_warehouse
        self.milk = make_product(self.org, "Sut", price="10000", cost="7000", stock="10", warehouse=self.wh)
        self.customer = Customer.objects.create(organization=self.org, name="Ali")

    def sell(self, qty=2, **kwargs):
        return create_sale(cashier=self.owner, branch=self.branch, lines=[CartLine(self.milk.pk, Decimal(qty))],
                           **kwargs)

    def balance(self, kind):
        return register_for(self.branch).balance_of(kind)

    def test_cash_sale_updates_stock_and_cash_account(self):
        self.sell(2, cash=20000)
        self.assertEqual(stock_of(self.milk, self.wh), 8)
        self.assertEqual(self.balance("cash"), Decimal("20000"))

    def test_card_and_transfer_go_to_their_accounts(self):
        self.sell(1, card=10000)
        self.sell(1, transfer=10000)
        self.assertEqual((self.balance("card"), self.balance("transfer")), (Decimal("10000"), Decimal("10000")))

    def test_cannot_oversell(self):
        with self.assertRaises(BusinessError):
            self.sell(11, cash=110000)
        self.assertEqual(stock_of(self.milk, self.wh), 10)

    def test_extra_cash_becomes_change(self):
        sale = self.sell(1, cash=50000)
        self.assertEqual((sale.paid_cash, sale.change), (Decimal("10000"), Decimal("40000")))
        self.assertEqual(self.balance("cash"), Decimal("10000"))  # only the price stays in the till

    def test_card_overpayment_rejected(self):
        with self.assertRaises(BusinessError):
            self.sell(1, card=20000)

    def test_credit_requires_customer(self):
        with self.assertRaises(BusinessError) as ctx:
            self.sell(1)
        self.assertEqual(ctx.exception.code, "debt_needs_customer")

    def test_credit_sale_and_payment(self):
        self.sell(2, cash=5000, customer_id=self.customer.pk)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.debt, Decimal("15000"))
        pay_debt(user=self.owner, customer_id=self.customer.pk, branch=self.branch, amount=5000, method="card")
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.debt, Decimal("10000"))
        self.assertEqual(self.balance("card"), Decimal("5000"))

    def test_return_with_reason_refunds_and_restocks(self):
        sale = self.sell(2, discount=2000, cash=18000)
        reason = ReturnReason.objects.filter(organization=self.org, returns_to_stock=True).first()
        ret = create_return(user=self.owner, sale_id=sale.pk, quantities={sale.items.get().pk: Decimal(1)},
                            reason=reason)
        self.assertEqual(ret.refund_amount, Decimal("9000.00"))
        self.assertEqual(stock_of(self.milk, self.wh), 9)
        self.assertEqual(self.balance("cash"), Decimal("9000"))
        self.assertTrue(Transaction.objects.filter(kind="refund").exists())

    def test_damaged_return_does_not_restock(self):
        sale = self.sell(2, cash=20000)
        damaged = ReturnReason.objects.filter(organization=self.org, returns_to_stock=False).first()
        create_return(user=self.owner, sale_id=sale.pk, quantities={sale.items.get().pk: Decimal(1)}, reason=damaged)
        self.assertEqual(stock_of(self.milk, self.wh), 8)

    def test_return_cancels_debt_first(self):
        sale = self.sell(2, customer_id=self.customer.pk)
        ret = create_return(user=self.owner, sale_id=sale.pk, quantities={sale.items.get().pk: Decimal(1)})
        self.customer.refresh_from_db()
        self.assertEqual((ret.debt_offset, self.customer.debt), (Decimal("10000.00"), Decimal("10000")))
        self.assertEqual(self.balance("cash"), 0)

    def test_cannot_return_more_than_sold(self):
        sale = self.sell(1, cash=10000)
        with self.assertRaises(BusinessError):
            create_return(user=self.owner, sale_id=sale.pk, quantities={sale.items.get().pk: Decimal(2)})


class PosApiTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.cashier = make_user(self.owner.organization, "kassir", "cashier", self.branch)
        self.product = make_product(self.owner.organization, "Non", price="4000", stock="5", barcode="222",
                                    warehouse=self.branch.default_warehouse)
        self.client.force_login(self.cashier)

    def checkout(self, **data):
        return self.client.post(reverse("api_checkout"), content_type="application/json",
                                data={"items": [{"id": self.product.pk, "qty": 1}], **data})

    def test_barcode_lookup_returns_branch_stock(self):
        found = self.client.get(reverse("api_products"), {"q": "222"}).json()["products"]
        self.assertEqual([(p["name"], p["stock"], p["unit"]) for p in found], [("Non", "5", "dona")])

    def test_each_payment_method(self):
        for method in ("cash", "card", "transfer"):
            self.assertTrue(self.checkout(**{method: 4000}).json()["ok"], method)

    def test_change_is_returned(self):
        self.assertEqual(self.checkout(cash=10000).json()["change"], "6000")

    def test_quick_add_customer_then_credit_sale(self):
        created = self.client.post(reverse("api_customer_create"), content_type="application/json",
                                   data={"name": "Vali", "phone": "+998901112233"}).json()
        self.assertTrue(self.checkout(customer=created["customer"]["id"]).json()["ok"])
        self.assertEqual(Customer.objects.get(name="Vali").debt, Decimal("4000"))

    def test_new_customer_from_pos_keeps_address_and_cash_sale_keeps_customer(self):
        created = self.client.post(reverse("api_customer_create"), content_type="application/json",
                                   data={"name": "Gulnora", "phone": "+998907778899", "address": "Chilonzor 5-uy",
                                         "note": "doimiy"}).json()
        self.assertEqual(created["customer"]["address"], "Chilonzor 5-uy")
        data = self.checkout(cash=4000, customer=created["customer"]["id"]).json()
        sale = Sale.objects.get(pk=data["sale_id"])
        self.assertEqual((sale.customer.name, sale.customer.debt), ("Gulnora", Decimal("0")))

    def test_pos_page_has_customer_bar(self):
        page = self.client.get(reverse("pos"))
        self.assertContains(page, 'id="custQuery"')
        self.assertContains(page, 'id="custNew"')

    def test_receipt_and_sale_list(self):
        data = self.checkout(cash=4000).json()
        self.assertContains(self.client.get(reverse("receipt", args=[data["sale_id"]])), "Non")
        self.assertContains(self.client.get(reverse("sale_list")), f"<b>{data['number']}</b>")


class ReceiptNumberTests(TestCase):
    """Every shop numbers its receipts 1, 2, 3... on its own, without gaps from rejected sales."""

    def sell(self, owner, branch, product, qty="1"):
        return create_sale(cashier=owner, branch=branch, lines=[CartLine(product.pk, Decimal(qty))], cash=100000)

    def test_numbers_are_per_shop_and_gapless(self):
        owner_a, branch_a = make_org("A", "a")
        owner_b, branch_b = make_org("B", "b")
        pa = make_product(owner_a.organization, stock="10", warehouse=branch_a.default_warehouse)
        pb = make_product(owner_b.organization, stock="10", warehouse=branch_b.default_warehouse)
        self.assertEqual(self.sell(owner_a, branch_a, pa).number, 1)
        self.assertEqual(self.sell(owner_b, branch_b, pb).number, 1)  # B starts at 1 too
        with self.assertRaises(BusinessError):
            self.sell(owner_a, branch_a, pa, qty="50")  # rejected: must not use up a number
        self.assertEqual(self.sell(owner_a, branch_a, pa).number, 2)
        self.assertEqual(self.sell(owner_b, branch_b, pb).number, 2)


class ReportTests(TestCase):
    def test_report_filters_by_branch_and_cashier(self):
        owner, branch = make_org()
        org = owner.organization
        branch2 = create_branch(org, "Filial 2")
        kassir = make_user(org, "kassir", "cashier", branch2)
        product = make_product(org, price="1000", cost="600", stock="10", warehouse=branch.default_warehouse)
        change_stock(product=product, warehouse=branch2.default_warehouse, delta=Decimal(10), kind="adjust")
        create_sale(cashier=owner, branch=branch, lines=[CartLine(product.pk, Decimal(2))], cash=2000)
        create_sale(cashier=kassir, branch=branch2, lines=[CartLine(product.pk, Decimal(3))], card=3000)
        self.client.force_login(owner)
        report = self.client.get(reverse("report"), {"preset": "today", "branch": "all"}).context["report"]
        self.assertEqual((report.revenue, report.sales_count, report.profit), (Decimal("5000"), 2, Decimal("2000")))
        by_branch = self.client.get(reverse("report"), {"preset": "today", "branch": branch2.pk}).context["report"]
        self.assertEqual(by_branch.revenue, Decimal("3000"))
        till2 = self.client.get(reverse("report"), {"preset": "today", "branch": branch2.pk}).context["flow"]
        self.assertEqual(till2.closing_total, Decimal("3000"))  # branch 2's till only
        by_cashier = self.client.get(reverse("report"), {"preset": "today", "branch": "all",
                                                         "cashier": kassir.pk}).context["report"]
        self.assertEqual(by_cashier.methods["card"], Decimal("3000"))
        self.assertEqual(self.client.get(reverse("report_excel"), {"preset": "today"}).status_code, 200)


class PosReturnTests(TestCase):
    """Returns from the POS screen: reason first, then find the sold line by product - no receipt number."""

    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.cashier = make_user(self.org, "kassir", "cashier", self.branch)
        self.milk = make_product(self.org, "Sut", price="10000", stock="10", barcode="111",
                                 warehouse=self.branch.default_warehouse)
        self.bread = make_product(self.org, "Non", price="4000", stock="10", warehouse=self.branch.default_warehouse)
        self.sale = create_sale(cashier=self.cashier, branch=self.branch, lines=[CartLine(self.milk.pk, Decimal(3)),
                                CartLine(self.bread.pk, Decimal(1))], card=34000)
        self.reason = ReturnReason.objects.filter(organization=self.org, returns_to_stock=True).first()
        self.client.force_login(self.cashier)

    def returnable(self, q=""):
        return self.client.get(reverse("api_returnable"), {"q": q}).json()["items"]

    def do_return(self, item, qty, reason=True, method="card"):
        return self.client.post(reverse("api_return"), content_type="application/json", data={
            "item": item["id"], "qty": qty, "reason": self.reason.pk if reason else "", "method": method}).json()

    def test_find_by_product_name_or_barcode(self):
        self.assertEqual({i["name"] for i in self.returnable()}, {"Sut", "Non"})
        by_barcode = self.returnable("111")
        self.assertEqual([(i["name"], i["sale"], i["returnable"], i["method"]) for i in by_barcode],
                         [("Sut", self.sale.number, "3", "card")])

    def test_reason_is_required(self):
        item = self.returnable("Sut")[0]
        self.assertFalse(self.do_return(item, 1, reason=False)["ok"])
        self.assertEqual(stock_of(self.milk, self.branch.default_warehouse), 7)

    def test_return_from_pos(self):
        item = self.returnable("Sut")[0]
        data = self.do_return(item, 2)
        self.assertTrue(data["ok"])
        self.assertEqual(data["cash_back"], "20000")
        self.assertEqual(stock_of(self.milk, self.branch.default_warehouse), 9)
        self.assertEqual(self.returnable("Sut")[0]["returnable"], "1")
        self.do_return(item, 1)
        self.assertEqual(self.returnable("Sut"), [])  # fully returned lines disappear
        self.assertFalse(self.do_return(item, 1)["ok"])  # cannot return more than sold

    def test_other_shop_lines_are_invisible(self):
        other, branch = make_org("Other", "other")
        product = make_product(other.organization, "Begona", stock="5", warehouse=branch.default_warehouse)
        foreign = create_sale(cashier=other, branch=branch, lines=[CartLine(product.pk, Decimal(1))], cash=10000)
        self.assertNotIn("Begona", [i["name"] for i in self.returnable()])
        response = self.client.post(reverse("api_return"), content_type="application/json", data={
            "item": foreign.items.get().pk, "qty": 1, "reason": self.reason.pk, "method": "cash"})
        self.assertFalse(response.json()["ok"])

    def test_refund_method_defaults_to_paid_but_can_be_changed(self):
        item = self.returnable("Sut")[0]
        self.assertEqual((item["method"], item["paid"]), ("card", {"card": "34000"}))
        # The sale was paid by card; the till holds no cash yet, so a cash refund is refused...
        self.assertFalse(self.do_return(item, 1, method="cash")["ok"])
        # ...after cash comes in, the cashier may refund in cash instead of to the card.
        create_sale(cashier=self.cashier, branch=self.branch, lines=[CartLine(self.bread.pk, Decimal(5))], cash=20000)
        self.assertTrue(self.do_return(item, 1, method="cash")["ok"])
        register = register_for(self.branch, self.cashier)
        self.assertEqual((register.balance_cash, register.balance_card), (Decimal("10000"), Decimal("34000")))


class SummaryAndOwnReportTests(TestCase):
    """Money everywhere is the till; cashiers get reports of their own sales only."""

    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.kassir = make_user(self.org, "kassir", "cashier", self.branch)
        self.product = make_product(self.org, price="1000", stock="50", warehouse=self.branch.default_warehouse)
        create_sale(cashier=self.kassir, branch=self.branch, lines=[CartLine(self.product.pk, Decimal(3))], cash=3000)
        create_sale(cashier=self.owner, branch=self.branch, lines=[CartLine(self.product.pk, Decimal(5))], card=5000)
        old = create_sale(cashier=self.kassir, branch=self.branch, lines=[CartLine(self.product.pk, Decimal(2))],
                          cash=2000)
        Sale.objects.filter(pk=old.pk).update(created_at=old.created_at - timedelta(days=40))

    def test_dashboard_money_is_the_till(self):
        """Dashboard, Finance and Reports show one number for money: what is in the till."""
        self.client.force_login(self.owner)
        till = self.client.get(reverse("dashboard")).context["till"]
        self.assertEqual((till["cash"], till["card"], till["total"]),
                         (Decimal("5000"), Decimal("5000"), Decimal("10000")))
        finance = dict(self.client.get(reverse("finance")).context["method_totals"])
        self.assertEqual(finance, {m: till[m] for m in ("cash", "card", "transfer")})
        flow = self.client.get(reverse("report"), {"preset": "week"}).context["flow"]
        self.assertEqual(flow.closing_total, till["total"])

    def test_cashier_report_is_limited_to_own_sales(self):
        self.client.force_login(self.kassir)
        page = self.client.get(reverse("report"), {"preset": "today", "cashier": self.owner.pk})  # tries others
        self.assertEqual(page.context["report"].revenue, Decimal("3000"))
        self.assertNotContains(page, 'name="cashier"')
        self.assertIsNone(page.context["flow"])  # a cashier does not see the till totals
        self.assertEqual(self.client.get(reverse("report_excel"), {"preset": "today"}).status_code, 200)
        menu = [m["label"] for m in page.context["menu"]]
        self.assertIn("Hisobotlar", menu)
        self.assertEqual(self.client.get(reverse("report_excel"), {"preset": "today"}).status_code, 200)


class ZeroStockLifecycleTests(TestCase):
    """A product added in Products starts at 0 and can be sold only after a purchase or a stock count."""

    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.client.force_login(self.owner)
        unit = Unit.objects.get(organization=self.org, name="dona")
        self.client.post(reverse("product_new"), {"name": "Yangi", "barcode": "999", "sku": "", "unit": unit.pk,
                                                 "price": "5000", "cost": "3000", "min_stock": "1", "is_active": "on"})
        self.product = Product.objects.get(organization=self.org, name="Yangi")

    def checkout(self):
        return self.client.post(reverse("api_checkout"), content_type="application/json",
                                data={"items": [{"id": self.product.pk, "qty": 1}], "cash": 5000}).json()

    def test_cannot_sell_until_counted(self):
        wh = self.branch.default_warehouse
        self.assertEqual(stock_of(self.product, wh), 0)
        self.assertFalse(self.checkout()["ok"])
        count = start_inventory(warehouse=wh, user=self.owner)
        count.items.filter(product=self.product).update(counted=Decimal("4"))
        apply_inventory(count, self.owner)
        self.assertTrue(self.checkout()["ok"])
        self.assertEqual(stock_of(self.product, wh), 3)

    def test_cannot_sell_until_purchased(self):
        self.assertFalse(self.checkout()["ok"])
        purchase = Purchase.objects.create(organization=self.org, warehouse=self.branch.default_warehouse)
        PurchaseItem.objects.create(purchase=purchase, product=self.product, quantity=Decimal("10"), cost=3000)
        receive_purchase(purchase, self.owner)
        self.assertTrue(self.checkout()["ok"])


class ReturnsLiveInPosTests(TestCase):
    """Returns are made only from the POS screen: there is no separate Returns section any more."""

    def test_no_returns_menu_or_page(self):
        owner, _ = make_org()
        self.client.force_login(owner)
        page = self.client.get(reverse("dashboard"))
        self.assertNotIn("returns", [item["url"].strip("/") for item in page.context["menu"]])
        self.assertEqual(self.client.get("/returns/").status_code, 404)
        self.assertContains(self.client.get(reverse("pos")), 'id="openReturn"')
        self.assertNotContains(self.client.get(reverse("pos")), 'data-live="kpis"')  # no totals tiles on POS
