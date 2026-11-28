"""Unit tests for report and money read-models (sales.selectors, finance.selectors) and their services."""
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from core.errors import BusinessError
from core.testing import make_org, make_product
from finance import selectors as money
from finance.services import register_for
from purchasing.models import Supplier
from purchasing.selectors import supplier_debt_total
from purchasing.services import pay_supplier

from . import selectors
from .models import Customer
from .services import CartLine, create_sale, import_customers, next_number, split_payment


class PaymentSplitTests(TestCase):
    """The pure money rule of a sale: no database needed."""

    def test_cash_above_total_is_change(self):
        pay = split_payment(Decimal("10000"), discount=1000, cash=10000)
        self.assertEqual((pay.total, pay.cash, pay.change, pay.debt), (9000, 9000, 1000, 0))

    def test_unpaid_rest_is_debt(self):
        pay = split_payment(Decimal("10000"), cash=3000, card=2000)
        self.assertEqual((pay.cash, pay.card, pay.debt), (3000, 2000, 5000))

    def test_wrong_amounts_are_refused(self):
        for wrong in ({"discount": 10001}, {"card": 6000, "transfer": 5000}, {"cash": -1}):
            with self.subTest(wrong), self.assertRaises(BusinessError):
                split_payment(Decimal("10000"), **wrong)


class PeriodTests(TestCase):
    def test_presets_custom_dates_and_bad_input(self):
        today = timezone.localdate()
        self.assertEqual(selectors.period("today", None, None), (today, today))
        self.assertEqual(selectors.period("month", None, None), (today.replace(day=1), today))
        self.assertEqual(selectors.period(None, "2026-01-05", "2026-01-09"), (date(2026, 1, 5), date(2026, 1, 9)))
        self.assertEqual(selectors.period(None, "yomon", None), (today - timedelta(days=6), today))


class ReportTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.product = make_product(self.org, price="10000", cost="7000", stock="20",
                                    warehouse=self.branch.default_warehouse)

    def sell(self, qty="1", **pay):
        return create_sale(cashier=self.owner, branch=self.branch, lines=[CartLine(self.product.pk, Decimal(qty))],
                           **pay)

    def test_report_revenue_profit_methods_and_excel(self):
        self.sell("2", cash=20000)
        self.sell("1", card=10000)
        today = timezone.localdate()
        flt = selectors.ReportFilter(organization_id=self.org.pk, start=today, end=today)
        report = selectors.build_report(flt)
        self.assertEqual((report.sales_count, report.revenue, report.profit),
                         (2, Decimal("30000"), Decimal("9000")))  # 3 x (10 000 - 7 000)
        self.assertEqual(report.avg_check, Decimal("15000"))
        sheets = selectors.report_sheets(flt, report, money.cash_flow(organization_id=self.org.pk, start=today,
                                                                      end=today))
        self.assertTrue(sheets)
        self.assertEqual(list(selectors.recent_sales(self.org.pk, self.branch.pk))[0].total, Decimal("10000"))

    def test_numbers_are_sequential_per_shop(self):
        first = self.sell(cash=10000)
        self.assertEqual(next_number(self.org.pk), first.number + 1)
        other, _ = make_org("Other", "other_owner")
        self.assertEqual(next_number(other.organization.pk), 1)

    def test_daily_closing_is_the_till_at_the_end_of_each_day(self):
        self.sell(cash=10000)
        today = timezone.localdate()
        closing = money.daily_closing(organization_id=self.org.pk, days=[today - timedelta(days=1), today])
        self.assertEqual(closing, [Decimal("0"), Decimal("10000")])


class SupplierPaymentTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.register = register_for(self.branch)
        product = make_product(self.org, price="50000", stock="1", warehouse=self.branch.default_warehouse)
        create_sale(cashier=self.owner, branch=self.branch, lines=[CartLine(product.pk, Decimal(1))], cash=50000)
        self.supplier = Supplier.objects.create(organization=self.org, name="Ulgurji", debt=Decimal("30000"))

    def test_payment_lowers_debt_and_the_till(self):
        pay_supplier(self.supplier, amount=Decimal("20000"), account=self.register, user=self.owner)
        self.supplier.refresh_from_db()
        self.register.refresh_from_db()
        self.assertEqual(self.supplier.debt, Decimal("10000"))
        self.assertEqual(self.register.balance_cash, Decimal("30000"))
        self.assertEqual(supplier_debt_total(self.org.pk), Decimal("10000"))

    def test_cannot_pay_more_than_owed(self):
        with self.assertRaises(BusinessError):
            pay_supplier(self.supplier, amount=Decimal("30001"), account=self.register, user=self.owner)


class CustomerImportTests(TestCase):
    def test_import_matches_by_phone_then_name_and_never_touches_debt(self):
        owner, _ = make_org()
        org = owner.organization
        Customer.objects.create(organization=org, name="Ali", phone="+998901112233", debt=Decimal("5000"))
        created, updated = import_customers(org, [
            {"name": "Ali Valiyev", "phone": "+998901112233", "note": ""},  # same phone: renamed
            {"name": "vali", "phone": "", "note": "yangi"},
            {"name": "Vali", "phone": "", "note": ""},  # same name in the same file: updated
        ])
        self.assertEqual((created, updated), (1, 2))
        ali = Customer.objects.get(phone="+998901112233")
        self.assertEqual((ali.name, ali.debt), ("Ali Valiyev", Decimal("5000")))
        self.assertEqual(Customer.objects.get(name="Vali").note, "yangi")
