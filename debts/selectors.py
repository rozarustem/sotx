"""Read side: open debts as one list (Kirim / Chiqim dialogs) or grouped by person (Reports -> Debts)."""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.utils import timezone

from finance.models import Loan
from finance.selectors import open_loans
from purchasing.selectors import open_invoices
from sales.selectors import open_debt_receipts

SIDES = ("in", "out")


@dataclass(frozen=True)
class DebtLine:
    """One line under a debt: goods (name, quantity, price) or, for a loan, its amount and note."""
    name: str
    price: Decimal
    quantity: Decimal | None = None


@dataclass
class OpenDebt:
    ref: str  # "sale:12", "purchase:5", "loan:3" - what the dialog posts back
    kind: str  # i18n key: debt_kind_<kind>
    who: str
    document: str  # receipt / invoice number, empty for a loan
    day: date
    open: Decimal
    lines: list[DebtLine] = field(default_factory=list)
    party: str = ""  # whose debt: "customer:5", "supplier:3", "person:taken:akam" (several debts -> one row)
    phone: str = ""


@dataclass
class DebtParty:
    """One customer / supplier / person with all their open debts."""
    who: str
    kind: str
    phone: str
    debts: list[OpenDebt]

    @property
    def total(self) -> Decimal:
        return sum((d.open for d in self.debts), Decimal("0"))

    @property
    def oldest(self) -> date:
        return min(d.day for d in self.debts)

    def matches(self, query: str) -> bool:
        """Search by name, phone, document number or goods."""
        words = [self.who, self.phone, *(d.document for d in self.debts),
                 *(line.name for d in self.debts for line in d.lines)]
        return query in " ".join(words).lower()


def _receipts(organization_id: int) -> list[OpenDebt]:
    return [OpenDebt(f"sale:{s.pk}", "sale", s.customer.name, f"№{s.number}", timezone.localtime(s.created_at).date(),
                     s.open_debt, [DebtLine(i.name, i.price, i.quantity) for i in s.items.all()],
                     party=f"customer:{s.customer_id}", phone=s.customer.phone)
            for s in open_debt_receipts(organization_id)]


def _invoices(organization_id: int) -> list[OpenDebt]:
    return [OpenDebt(f"purchase:{p.pk}", "purchase", p.supplier.name, p.invoice_no or f"#{p.pk}", p.date, p.debt,
                     [DebtLine(i.product.name, i.cost, i.quantity) for i in p.items.all()],
                     party=f"supplier:{p.supplier_id}", phone=p.supplier.phone)
            for p in open_invoices(organization_id)]


def _loans(organization_id: int, direction: str) -> list[OpenDebt]:
    return [OpenDebt(f"loan:{loan.pk}", f"loan_{loan.direction}", loan.person, "",
                     timezone.localtime(loan.created_at).date(), loan.open_amount, [DebtLine(loan.note, loan.amount)],
                     party=f"person:{loan.direction}:{loan.person.lower()}")
            for loan in open_loans(organization_id, direction)]


def open_debts(organization_id: int, side: str) -> list[OpenDebt]:
    """Every open debt of one side, oldest first."""
    if side == "in":
        debts = _receipts(organization_id) + _loans(organization_id, Loan.Direction.GIVEN)
    else:
        debts = _invoices(organization_id) + _loans(organization_id, Loan.Direction.TAKEN)
    return sorted(debts, key=lambda d: d.day)


def debts_by_party(organization_id: int, side: str, query: str = "") -> list[DebtParty]:
    """Open debts of one side grouped by customer / supplier / person, the biggest first."""
    parties: dict[str, DebtParty] = {}
    for debt in open_debts(organization_id, side):
        parties.setdefault(debt.party, DebtParty(debt.who, debt.kind, debt.phone, [])).debts.append(debt)
    rows = sorted(parties.values(), key=lambda p: p.total, reverse=True)
    query = query.strip().lower()
    return [p for p in rows if p.matches(query)] if query else rows


def find(organization_id: int, side: str, ref: str):
    """The Sale / Purchase / Loan behind a reference, only if it belongs to the shop, this side and is still open."""
    kind, _, pk = (ref or "").partition(":")
    if not pk.isdigit():
        return None
    if side == "in" and kind == "sale":
        return open_debt_receipts(organization_id).filter(pk=pk).first()
    if side == "out" and kind == "purchase":
        return open_invoices(organization_id).filter(pk=pk).first()
    if kind == "loan":
        direction = Loan.Direction.GIVEN if side == "in" else Loan.Direction.TAKEN
        return open_loans(organization_id, direction).filter(pk=pk).first()
    return None
