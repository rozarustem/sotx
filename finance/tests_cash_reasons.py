"""Kirim / Chiqim with a reason: one list of open debts (receipts, invoices, loans), loans, plain categories."""
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from core.errors import BusinessError
from core.testing import make_org, make_product
from purchasing.models import Purchase, PurchaseItem, Supplier
from purchasing.services import pay_supplier, receive_purchase
from sales.models import Customer
from sales.services import CartLine, create_return, create_sale, pay_debt

from .models import Transaction
from .services import register_for


class CashTestCase(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.client.force_login(self.owner)
        self.register = register_for(self.branch)

    def post(self, direction, **data):
        return self.client.post(reverse("money_cash", args=[direction]),
                                {"account": self.register.pk, "method": "cash", **data})

    def debts(self, side):
        return self.client.get(reverse("open_debts_api"), {"side": side}).json()["documents"]


class CustomerReceiptDebtTests(CashTestCase):
    def setUp(self):
        super().setUp()
        self.milk = make_product(self.org, "Sut", price="10000", stock="50", warehouse=self.branch.default_warehouse)
        self.customer = Customer.objects.create(organization=self.org, name="Ali")
        self.first = self.on_credit(2)   # 20 000 owed
        self.second = self.on_credit(3)  # 30 000 owed

    def on_credit(self, qty):
        return create_sale(cashier=self.owner, branch=self.branch, lines=[CartLine(self.milk.pk, Decimal(qty))],
                           customer_id=self.customer.pk)

    def refresh(self):
        for obj in (self.customer, self.first, self.second, self.register):
            obj.refresh_from_db()

    def test_the_list_shows_who_which_receipt_and_goods(self):
        first, second = self.debts("in")
        self.assertEqual((first["id"], first["who"], first["open"]), (f"sale:{self.first.pk}", "Ali", "20000.00"))
        self.assertEqual(first["kind"], "Mijoz qarzi")
        self.assertEqual(first["document"], f"№{self.first.number}")
        self.assertEqual(second["items"], ["Sut · 3 × 10 000"])
        self.assertEqual(self.debts("out"), [])

    def test_paying_a_chosen_receipt(self):
        response = self.post("in", reason="debt_in", document=f"sale:{self.second.pk}", amount="30000")
        self.assertRedirects(response, reverse("finance"), fetch_redirect_response=False)
        self.refresh()
        self.assertEqual((self.second.open_debt, self.first.open_debt), (Decimal("0"), Decimal("20000")))
        self.assertEqual((self.customer.debt, self.register.balance_cash), (Decimal("20000"), Decimal("30000")))
        self.assertEqual(Transaction.objects.get(kind=Transaction.Kind.DEBT_PAYMENT).reference,
                         f"sale #{self.second.number}")
        self.assertEqual(len(self.debts("in")), 1)

    def test_a_debt_must_be_chosen_from_the_list(self):
        self.post("in", reason="debt_in", document="", amount="1000")
        self.post("in", reason="debt_in", document=f"purchase:{self.first.pk}", amount="1000")  # wrong kind
        self.assertFalse(Transaction.objects.filter(kind=Transaction.Kind.DEBT_PAYMENT).exists())

    def test_without_a_receipt_the_oldest_is_paid_first(self):
        pay_debt(user=self.owner, customer_id=self.customer.pk, branch=self.branch, amount=25000, method="cash")
        self.refresh()
        self.assertEqual((self.first.open_debt, self.second.open_debt), (Decimal("0"), Decimal("25000")))

    def test_cannot_pay_more_than_the_receipt_owes(self):
        with self.assertRaises(BusinessError):
            pay_debt(user=self.owner, customer_id=self.customer.pk, branch=self.branch, amount=20001,
                     method="cash", sale_id=self.first.pk)

    def test_a_return_cancels_the_receipts_debt(self):
        item = self.second.items.get()
        create_return(user=self.owner, sale_id=self.second.pk, quantities={item.pk: Decimal("1")})
        self.refresh()
        self.assertEqual((self.second.open_debt, self.customer.debt), (Decimal("20000"), Decimal("40000")))

    def test_other_shops_debts_are_not_listed(self):
        other, _ = make_org("Other", "other_owner")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("open_debts_api"), {"side": "in"}).json()["documents"], [])


class SupplierInvoiceDebtTests(CashTestCase):
    def setUp(self):
        super().setUp()
        product = make_product(self.org, "Un", price="100000", stock="5", warehouse=self.branch.default_warehouse)
        create_sale(cashier=self.owner, branch=self.branch, lines=[CartLine(product.pk, Decimal(5))], cash=500000)
        self.supplier = Supplier.objects.create(organization=self.org, name="Ulgurji")
        self.invoices = []
        for cost in ("40000", "60000"):
            purchase = Purchase.objects.create(organization=self.org, supplier=self.supplier,
                                               warehouse=self.branch.default_warehouse, invoice_no=f"F-{cost}")
            PurchaseItem.objects.create(purchase=purchase, product=product, quantity=Decimal(2), cost=Decimal(cost))
            self.invoices.append(receive_purchase(purchase, self.owner))

    def test_the_list_shows_invoice_and_goods(self):
        first = self.debts("out")[0]
        self.assertEqual((first["kind"], first["who"], first["document"]), ("Xarid qarzi", "Ulgurji", "F-40000"))
        self.assertEqual((first["open"], first["items"]), ("80000.00", ["Un · 2 × 40 000"]))

    def test_paying_a_chosen_invoice_from_chiqim(self):
        late = self.invoices[1]
        self.post("out", reason="debt_out", document=f"purchase:{late.pk}", amount="120000")
        late.refresh_from_db()
        self.supplier.refresh_from_db()
        self.assertEqual((late.debt, self.supplier.debt), (Decimal("0"), Decimal("80000")))

    def test_supplier_payment_without_invoice_pays_oldest_first(self):
        pay_supplier(self.supplier, amount=Decimal("100000"), account=self.register, user=self.owner)
        early, late = (Purchase.objects.get(pk=p.pk) for p in self.invoices)
        self.assertEqual((early.debt, late.debt), (Decimal("0"), Decimal("100000")))


class CategoryTests(CashTestCase):
    def test_reason_is_stored_and_shown(self):
        self.post("in", reason="owner_investment", amount="100000")
        self.post("out", reason="rent", amount="30000")
        self.assertEqual(sorted(Transaction.objects.values_list("category", flat=True)), ["owner_investment", "rent"])
        page = self.client.get(reverse("finance"))
        self.assertContains(page, "Ijara")
        self.assertContains(page, "Qarzimni to&#x27;lash")

    def test_other_needs_a_note_and_income_reasons_stay_on_income(self):
        self.post("in", reason="other_income", amount="1000")
        self.post("in", reason="rent", amount="1000")  # an expense reason is not valid for Kirim
        self.assertFalse(Transaction.objects.exists())
        self.post("in", reason="other_income", amount="1000", note="Qaytim")
        self.assertEqual(Transaction.objects.get().category, "other_income")
