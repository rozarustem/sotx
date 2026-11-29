"""Loans and the Reports -> Debts page."""
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.testing import make_product, make_user
from finance.models import Loan, Transaction
from finance.tests_cash_reasons import CashTestCase
from sales.models import Customer
from sales.services import CartLine, create_sale

from . import selectors


class LoanTests(CashTestCase):
    def test_loan_taken_is_listed_and_paid_back_in_parts(self):
        self.post("in", reason="loan_received", person="Akam", amount="500000", note="tovar uchun")
        loan = Loan.objects.get()
        self.assertEqual((loan.direction, loan.person), (Loan.Direction.TAKEN, "Akam"))
        listed = self.debts("out")
        self.assertEqual((listed[0]["kind"], listed[0]["who"], listed[0]["open"]),
                         ("Olingan qarz", "Akam", "500000.00"))
        self.assertIn("tovar uchun", listed[0]["items"][0])
        self.post("out", reason="debt_out", document=f"loan:{loan.pk}", amount="200000")
        loan.refresh_from_db()
        self.register.refresh_from_db()
        self.assertEqual((loan.open_amount, self.register.balance_cash), (Decimal("300000"), Decimal("300000")))
        self.assertEqual(Transaction.objects.filter(category="loan_repaid").count(), 1)

    def test_loan_given_comes_back_on_kirim(self):
        self.post("in", reason="owner_investment", amount="100000")
        self.post("out", reason="loan_given", person="Qo'shni", amount="40000")
        loan = Loan.objects.get(direction=Loan.Direction.GIVEN)
        self.assertEqual(self.debts("in")[0]["kind"], "Berilgan qarz")
        self.post("in", reason="debt_in", document=f"loan:{loan.pk}", amount="40000")
        loan.refresh_from_db()
        self.assertEqual(loan.open_amount, Decimal("0"))
        self.assertEqual(self.debts("in"), [])

    def test_loan_needs_a_person_and_cannot_be_overpaid(self):
        self.post("in", reason="loan_received", amount="1000")
        self.assertFalse(Loan.objects.exists())
        self.post("in", reason="loan_received", person="Bank", amount="1000")
        loan = Loan.objects.get()
        self.post("out", reason="debt_out", document=f"loan:{loan.pk}", amount="1001")
        loan.refresh_from_db()
        self.assertEqual(loan.returned, Decimal("0"))


class DebtReportTests(CashTestCase):
    """Reports -> Debts: who owes the shop and whom the shop owes, one row per person."""

    def setUp(self):
        super().setUp()
        milk = make_product(self.org, "Sut", price="10000", stock="50", warehouse=self.branch.default_warehouse)
        self.ali = Customer.objects.create(organization=self.org, name="Ali", phone="+998901112233")
        for qty in (1, 2):
            create_sale(cashier=self.owner, branch=self.branch, lines=[CartLine(milk.pk, Decimal(qty))],
                        customer_id=self.ali.pk)
        self.post("in", reason="loan_received", person="Akam", amount="50000")

    def test_owed_to_us_groups_receipts_by_customer(self):
        page = self.client.get(reverse("debt_report"))
        parties = page.context["parties"]
        self.assertEqual([(p.who, p.total, len(p.debts)) for p in parties], [("Ali", Decimal("30000"), 2)])
        self.assertContains(page, "+998901112233")
        self.assertContains(page, "Sut · 2 × 10 000")

    def test_we_owe_lists_loans_and_search_filters(self):
        page = self.client.get(reverse("debt_report"), {"side": "out"})
        self.assertEqual([p.who for p in page.context["parties"]], ["Akam"])
        empty = self.client.get(reverse("debt_report"), {"side": "out", "q": "yo'q odam"})
        self.assertEqual(empty.context["parties"], [])

    def test_excel_and_cashier_cannot_see(self):
        excel = self.client.get(reverse("debt_report"), {"side": "in", "format": "xlsx"})
        self.assertEqual(excel["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        cashier = make_user(self.org, "kassir_q", "cashier", self.branch)
        self.client.force_login(cashier)
        self.assertEqual(self.client.get(reverse("debt_report")).status_code, 403)


class QueryCountTests(CashTestCase):
    """The debt list reads every kind of document in a fixed number of queries, however many there are."""

    def test_open_debts_do_not_query_per_document(self):
        milk = make_product(self.org, "Sut", price="10000", stock="50", warehouse=self.branch.default_warehouse)
        customers = [Customer.objects.create(organization=self.org, name=f"Mijoz {i}") for i in range(5)]
        for customer in customers:
            create_sale(cashier=self.owner, branch=self.branch, lines=[CartLine(milk.pk, Decimal(1))],
                        customer_id=customer.pk)
        with CaptureQueriesContext(connection) as queries:
            debts = selectors.open_debts(self.org.pk, "in")
        self.assertEqual(len(debts), 5)
        self.assertLessEqual(len(queries), 4)  # receipts + their goods + loans
