"""The only place where register balances change."""
from decimal import Decimal

from django.db import transaction

from core.errors import BusinessError
from core.models import Branch

from .models import METHODS, Account, Transaction


def register_for(branch: Branch, user=None) -> Account:
    """The till a sale goes into: the one this employee is responsible for in this branch,
    otherwise the branch's first active till."""
    registers = Account.objects.filter(branch=branch, is_active=True).order_by("pk")
    register = (registers.filter(responsible=user).first() if user is not None else None) or registers.first()
    if register is None:
        raise BusinessError("no_account")
    return register


def record(*, account: Account, method: str, amount: Decimal, kind: str, user=None, reference: str = "",
           note: str = "", allow_negative: bool = False) -> Transaction | None:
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
                                      reference=reference, note=note, user=user)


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
                      note: str = "") -> Transaction:
    """Manual money in ("Kirim") or out ("Chiqim") of a register; an expense cannot exceed what the register holds."""
    if amount <= 0:
        raise BusinessError("amount_positive")
    with transaction.atomic():
        return record(account=account, method=method, amount=amount if income else -amount,
                      kind=Transaction.Kind.INCOME if income else Transaction.Kind.EXPENSE, user=user, note=note)
