from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.errors import BusinessError
from core.testing import make_org, make_product, make_user
from purchasing.models import Purchase, PurchaseItem, Supplier
from sales.services import CartLine, create_sale

from . import selectors
from .models import Account, Transaction
from .services import income_or_expense, move_money, record, register_for


class RegisterTests(TestCase):
    """One till takes every payment method; sales go to the till of the employee responsible for it."""

    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.product = make_product(self.org, price="10000", stock="20", warehouse=self.branch.default_warehouse)

    def sell(self, user, **pay):
        return create_sale(cashier=user, branch=self.branch, lines=[CartLine(self.product.pk, Decimal(1))], **pay)

    def test_one_register_holds_every_method(self):
        self.sell(self.owner, cash=10000)
        self.sell(self.owner, card=10000)
        self.sell(self.owner, transfer=10000)
        register = register_for(self.branch)
        self.assertEqual(Account.objects.filter(branch=self.branch).count(), 1)
        self.assertEqual((register.balance_cash, register.balance_card, register.balance_transfer, register.total),
                         (Decimal("10000"), Decimal("10000"), Decimal("10000"), Decimal("30000")))

    def test_sale_goes_to_responsible_cashiers_register(self):
        kassir = make_user(self.org, "kassir2", "cashier", self.branch)
        second = Account.objects.create(organization=self.org, branch=self.branch, name="2-kassa", responsible=kassir)
        self.sell(kassir, cash=10000)
        self.sell(self.owner, cash=10000)  # owner has no till: the branch's first one
        second.refresh_from_db()
        self.assertEqual(second.balance_cash, Decimal("10000"))
        self.assertEqual(register_for(self.branch).balance_cash, Decimal("10000"))

    def test_each_method_cannot_go_negative(self):
        register = register_for(self.branch)
        self.sell(self.owner, cash=10000)
        with self.assertRaises(BusinessError):
            record(account=register, method="card", amount=Decimal("-1"), kind="expense")

    def test_register_form_has_responsible_not_type(self):
        kassir = make_user(self.org, "kassir3", "cashier", self.branch)
        self.client.force_login(self.owner)
        page = self.client.get(reverse("account_new"))
        self.assertContains(page, 'name="responsible"')
        self.assertNotContains(page, 'name="type"')
        self.client.post(reverse("account_new"), {"branch": self.branch.pk, "name": "2-kassa",
                                                 "responsible": kassir.pk, "is_active": "on"})
        self.assertEqual(Account.objects.get(name="2-kassa").responsible, kassir)

    def test_responsible_from_other_branch_rejected(self):
        from core.services import create_branch
        other = create_branch(self.org, "Filial 2")
        kassir = make_user(self.org, "kassir4", "cashier", other)
        self.client.force_login(self.owner)
        self.client.post(reverse("account_new"), {"branch": self.branch.pk, "name": "X", "responsible": kassir.pk,
                                                 "is_active": "on"})
        self.assertFalse(Account.objects.filter(name="X").exists())


class FinancePageTests(TestCase):
    """Register cards with totals, search and the Kirim / Chiqim / Ko'chirish dialogs."""

    def test_register_cards_totals_and_search(self):
        owner, branch = make_org()
        register = Account.objects.get(branch=branch)
        with transaction.atomic():
            record(account=register, method="cash", amount=Decimal("5000"), kind="sale", reference="sale #1")
            record(account=register, method="card", amount=Decimal("700"), kind="sale", reference="sale #2")
        self.client.force_login(owner)
        page = self.client.get(reverse("finance"))
        self.assertContains(page, 'class="reg-card')
        self.assertContains(page, reverse("account_new"))
        self.assertEqual(dict(page.context["method_totals"]), {"cash": Decimal("5000"), "card": Decimal("700"),
                                                               "transfer": Decimal("0")})
        self.assertContains(page, 'id="incomeDialog"')
        self.assertContains(page, 'id="expenseDialog"')
        found = self.client.get(reverse("finance"), {"q": "sale #2"}).context["transactions"]
        self.assertEqual([tx.amount for tx in found], [Decimal("700")])
        self.assertEqual(self.client.post("/finance/cash/sideways/").status_code, 404)


class MoveMoneyTests(TestCase):
    """Moving money between registers: out of one, into the other, all or nothing; never below zero."""

    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.a = Account.objects.get(branch=self.branch)
        self.b = Account.objects.create(organization=self.org, branch=self.branch, name="Kassa 2")
        with transaction.atomic():
            record(account=self.a, method="cash", amount=Decimal("10000"), kind="sale")

    def balances(self):
        self.a.refresh_from_db()
        self.b.refresh_from_db()
        return self.a.balance_cash, self.b.balance_cash

    def test_move_writes_two_ledger_lines(self):
        move_money(source=self.a, target=self.b, method="cash", amount=Decimal("4000"), user=self.owner, note="tun")
        self.assertEqual(self.balances(), (Decimal("6000"), Decimal("4000")))
        lines = Transaction.objects.filter(kind="move").order_by("pk")
        self.assertEqual([(t.account_id, t.amount) for t in lines],
                         [(self.a.pk, Decimal("-4000")), (self.b.pk, Decimal("4000"))])
        self.assertEqual(lines[0].note, "→ Kassa 2 · tun")

    def test_not_enough_money_changes_nothing(self):
        with self.assertRaises(BusinessError):
            move_money(source=self.a, target=self.b, method="cash", amount=Decimal("10001"))
        with self.assertRaises(BusinessError):
            move_money(source=self.a, target=self.b, method="card", amount=Decimal("1"))  # card balance is 0
        self.assertEqual(self.balances(), (Decimal("10000"), Decimal("0")))
        self.assertFalse(Transaction.objects.filter(kind="move").exists())

    def test_same_register_or_other_shop_refused(self):
        with self.assertRaises(BusinessError):
            move_money(source=self.a, target=self.a, method="cash", amount=Decimal("1"))
        other_owner, other_branch = make_org("Other", "other_owner")
        with self.assertRaises(BusinessError):
            move_money(source=self.a, target=Account.objects.get(branch=other_branch), method="cash",
                       amount=Decimal("1"))

    def test_finance_page_move_dialog(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("finance"))
        self.assertContains(page, 'id="moveDialog"')
        self.assertContains(page, f'data-set-source="{self.a.pk}"')
        self.client.post(reverse("money_move"), {"source": self.a.pk, "target": self.b.pk, "method": "cash",
                                                 "amount": "2500", "note": ""})
        self.assertEqual(self.balances(), (Decimal("7500"), Decimal("2500")))
        other_owner, other_branch = make_org("Other", "other_owner")
        foreign = Account.objects.get(branch=other_branch)
        self.client.post(reverse("money_move"), {"source": self.a.pk, "target": foreign.pk, "method": "cash",
                                                 "amount": "100"})
        foreign.refresh_from_db()
        self.assertEqual(foreign.balance_cash, Decimal("0"))  # another shop's register is not even selectable


class IncomeExpenseTests(TestCase):
    """Manual Kirim / Chiqim on a register card: an expense can never take more than the register holds."""

    def setUp(self):
        self.owner, self.branch = make_org()
        self.register = Account.objects.get(branch=self.branch)
        self.client.force_login(self.owner)

    def post(self, direction, amount, method="cash"):
        return self.client.post(reverse("money_cash", args=[direction]),
                                {"reason": "other_income" if direction == "in" else "other_expense",
                                 "account": self.register.pk, "method": method, "amount": amount, "note": "test"})

    def test_income_then_expense(self):
        self.post("in", "5000")
        self.post("out", "1500")
        self.register.refresh_from_db()
        self.assertEqual(self.register.balance_cash, Decimal("3500"))
        kinds = list(Transaction.objects.order_by("pk").values_list("kind", "amount"))
        self.assertEqual(kinds, [("income", Decimal("5000")), ("expense", Decimal("-1500"))])

    def test_expense_above_balance_refused(self):
        self.post("in", "1000")
        self.post("out", "1001")
        self.register.refresh_from_db()
        self.assertEqual(self.register.balance_cash, Decimal("1000"))
        with self.assertRaises(BusinessError):
            income_or_expense(account=self.register, method="card", amount=Decimal("1"), income=False)


class LedgerTests(TestCase):
    """One source for money: the register selectors. Opening + movements = closing = what Finance shows."""

    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.register = Account.objects.get(branch=self.branch)

    def test_cash_flow_adds_up_to_the_till(self):
        income_or_expense(account=self.register, method="cash", amount=Decimal("5000"), income=True)
        product = make_product(self.org, price="1000", stock="5", warehouse=self.branch.default_warehouse)
        create_sale(cashier=self.owner, branch=self.branch, lines=[CartLine(product.pk, Decimal(2))], card=2000)
        income_or_expense(account=self.register, method="cash", amount=Decimal("1500"), income=False)
        today = timezone.localdate()
        flow = selectors.cash_flow(organization_id=self.org.pk, start=today, end=today, branch_id=self.branch.pk)
        self.assertEqual((flow.opening_total, flow.in_total, flow.out_total, flow.closing_total),
                         (Decimal("0"), Decimal("7000"), Decimal("-1500"), Decimal("5500")))
        self.assertEqual(flow.closing_total, selectors.balances(self.org.pk, self.branch.pk)["total"])
        kinds = {kind: total for kind, _, total in flow.rows}
        self.assertEqual(kinds, {"sale": Decimal("2000"), "income": Decimal("5000"), "expense": Decimal("-1500")})
        yesterday = today - timedelta(days=1)
        before = selectors.cash_flow(
            organization_id=self.org.pk, start=yesterday, end=yesterday, branch_id=self.branch.pk)
        self.assertEqual(before.closing_total, Decimal("0"))  # nothing was in the till yesterday

    def test_purchase_and_supplier_payment_leave_the_active_register(self):
        income_or_expense(account=self.register, method="cash", amount=Decimal("10000"), income=True)
        supplier = Supplier.objects.create(organization=self.org, name="Ulgurji")
        product = make_product(self.org, price="1000", cost="600")
        purchase = Purchase.objects.create(organization=self.org, supplier=supplier, user=self.owner,
                                           warehouse=self.branch.default_warehouse)
        PurchaseItem.objects.create(purchase=purchase, product=product, quantity=Decimal(10), cost=Decimal(600))
        self.client.force_login(self.owner)
        page = self.client.get(reverse("purchase_detail", args=[purchase.pk]))
        self.assertEqual(page.context["register"], self.register)
        self.assertNotContains(page, 'name="account"')  # no manual choice of register
        self.client.post(reverse("purchase_receive", args=[purchase.pk]), {"paid": "4000", "method": "cash"})
        self.client.post(reverse("supplier_pay", args=[supplier.pk]), {"amount": "2000", "method": "cash"})
        self.register.refresh_from_db()
        self.assertEqual(self.register.balance_cash, Decimal("4000"))  # 10000 - 4000 - 2000
