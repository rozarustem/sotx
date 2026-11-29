"""The only place where register balances change."""
from decimal import Decimal

from django.db import transaction

from core.errors import BusinessError
from core.models import Branch

from .models import LOAN_OPENS, METHODS, Account, Loan, Transaction


def register_for(branch: Branch, user=None) -> Account:
    """The till a sale goes into: the one this employee is responsible for in this branch,
    otherwise the branch's first active till."""
    registers = Account.objects.filter(branch=branch, is_active=True).order_by("pk")
    register = (registers.filter(responsible=user).first() if user is not None else None) or registers.first()
    if register is None:
        raise BusinessError("no_account")
    return register


def record(*, account: Account, method: str, amount: Decimal, kind: str, user=None, reference: str = "",
           note: str = "", allow_negative: bool = False, category: str = "") -> Transaction | None:
    """Add a signed amount to one payment method of a register (must run inside transaction.atomic()).

    Money can never leave a register that does not hold it: no balance goes below zero.
    """
    if method not in METHODS:
        raise BusinessError("pay_mismatch", method)
    if amount == 0:
        return None
    account = Account.objects.select_for_update().get(pk=account.pk)
    field = f"balance_{method}"
    balance = getattr(account, field)
    if amount < 0 and balance + amount < 0 and not allow_negative:
        raise BusinessError("not_enough_money", f"{account.name} · {method}")
    setattr(account, field, balance + amount)
    account.save(update_fields=[field])
    return Transaction.objects.create(organization_id=account.organization_id, account=account, method=method,
                                      kind=kind, amount=amount, balance_after=balance + amount,
                                      reference=reference, note=note, user=user, category=category)


def create_default_register(branch: Branch, name: str = "Asosiy kassa") -> Account:
    register, _ = Account.objects.get_or_create(organization_id=branch.organization_id, branch=branch,
                                                defaults={"name": name})
    return register


def move_money(*, source: Account, target: Account, method: str, amount: Decimal, user=None, note: str = "") -> None:
    """Move money from one register to another of the same shop: one ledger line out, one in, together or not at all.

    The source cannot go below zero (record() refuses), so a register can only hand over money it holds.
    """
    if source.pk == target.pk or source.organization_id != target.organization_id:
        raise BusinessError("move_same_register")
    if amount <= 0:
        raise BusinessError("amount_positive")
    with transaction.atomic():
        # Lock both registers in a fixed order: two opposite moves at the same moment cannot deadlock.
        list(Account.objects.select_for_update().filter(pk__in=[source.pk, target.pk]).order_by("pk"))
        text = f" · {note}" if note else ""
        record(account=source, method=method, amount=-amount, kind=Transaction.Kind.MOVE, user=user,
               note=f"→ {target.name}{text}")
        record(account=target, method=method, amount=amount, kind=Transaction.Kind.MOVE, user=user,
               note=f"← {source.name}{text}")


def income_or_expense(*, account: Account, method: str, amount: Decimal, income: bool, user=None,
                      note: str = "", category: str = "") -> Transaction:
    """Manual money in ("Kirim") or out ("Chiqim") of a register; an expense cannot exceed what the register holds."""
    if amount <= 0:
        raise BusinessError("amount_positive")
    with transaction.atomic():
        return record(account=account, method=method, amount=amount if income else -amount,
                      kind=Transaction.Kind.INCOME if income else Transaction.Kind.EXPENSE, user=user, note=note,
                      category=category)


def open_loan(*, reason: str, person: str, account: Account, method: str, amount: Decimal, user=None,
              note: str = "") -> Loan:
    """"Qarz olindi" (money in, we owe) or "Qarz berildi" (money out, they owe): the loan is remembered."""
    direction = LOAN_OPENS[reason]
    if amount <= 0 or not person.strip():
        raise BusinessError("pay_mismatch")
    with transaction.atomic():
        loan = Loan.objects.create(organization_id=account.organization_id, direction=direction,
                                   person=person.strip()[:150], amount=amount, note=note, user=user)
        taken = direction == Loan.Direction.TAKEN
        record(account=account, method=method, amount=amount if taken else -amount,
               kind=Transaction.Kind.INCOME if taken else Transaction.Kind.EXPENSE, user=user,
               reference=f"loan #{loan.pk}", note=f"{loan.person} {note}".strip()[:200], category=reason)
        return loan


def settle_loan(*, loan: Loan, account: Account, method: str, amount: Decimal, user=None, note: str = "") -> Loan:
    """Pay back a loan we took, or get back a loan we gave - in full or in part, never more than is open."""
    with transaction.atomic():
        loan = Loan.objects.select_for_update().get(pk=loan.pk, organization_id=account.organization_id)
        if amount <= 0 or amount > loan.open_amount:
            raise BusinessError("pay_mismatch")
        loan.returned += amount
        loan.save(update_fields=["returned"])
        paying_back = loan.direction == Loan.Direction.TAKEN
        record(account=account, method=method, amount=-amount if paying_back else amount,
               kind=Transaction.Kind.EXPENSE if paying_back else Transaction.Kind.INCOME, user=user,
               reference=f"loan #{loan.pk}", note=f"{loan.person} {note}".strip()[:200],
               category="loan_repaid" if paying_back else "loan_given_back")
        return loan
