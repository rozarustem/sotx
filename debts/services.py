"""Write side: settle one open debt chosen in the Kirim / Chiqim dialog, through the module that owns it."""
from decimal import Decimal

from finance import services as finance
from finance.models import Account, Loan
from purchasing import services as purchasing
from purchasing.models import Purchase
from sales import services as sales
from sales.models import Sale


def settle(debt: Sale | Purchase | Loan, *, account: Account, method: str, amount: Decimal, user=None,
           note: str = "") -> None:
    """A customer pays a receipt, the shop pays a supplier's invoice, or a loan is paid back (in full or in part)."""
    common = {"account": account, "method": method, "amount": amount, "user": user, "note": note}
    if isinstance(debt, Sale):
        sales.pay_debt(customer_id=debt.customer_id, branch=account.branch, sale_id=debt.pk, **common)
    elif isinstance(debt, Purchase):
        purchasing.pay_supplier(debt.supplier, purchase=debt, **common)
    else:
        finance.settle_loan(loan=debt, **common)
