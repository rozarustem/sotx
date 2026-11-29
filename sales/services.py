"""Selling, returns and customer debts. Views stay thin and call these functions."""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import F, Max

from core.errors import BusinessError
from core.models import Branch, Organization, ReturnReason
from finance import services as finance
from finance.models import Account, Transaction
from inventory.models import Product, StockMovement
from inventory.services import change_stock, ensure_available

from .models import Customer, DebtPayment, Sale, SaleItem, SaleReturn, SaleReturnItem

CENT = Decimal("0.01")
ZERO = Decimal("0")
PAY_METHODS = ("cash", "card", "transfer")

SaleError = BusinessError  # backwards-compatible name used by views/tests


@dataclass(frozen=True)
class CartLine:
    product_id: int
    quantity: Decimal


def _money(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Payment:
    """How a total is paid: cash is capped at what is due (the rest is change), the unpaid rest is debt."""
    total: Decimal
    cash: Decimal
    card: Decimal
    transfer: Decimal
    cash_received: Decimal
    change: Decimal
    debt: Decimal


def split_payment(subtotal: Decimal, *, discount=0, cash=0, card=0, transfer=0) -> Payment:
    discount, cash, card, transfer = (_money(v) for v in (discount, cash, card, transfer))
    if min(discount, cash, card, transfer) < 0 or discount > subtotal:
        raise BusinessError("pay_mismatch")
    total = subtotal - discount
    if card + transfer > total:  # non-cash payments are charged exactly, they never give change
        raise BusinessError("pay_mismatch")
    paid_cash = min(cash, total - card - transfer)
    return Payment(total=total, cash=paid_cash, card=card, transfer=transfer, cash_received=cash,
                   change=cash - paid_cash, debt=total - paid_cash - card - transfer)


def _cart_products(lines: list[CartLine], organization_id: int) -> tuple[dict[int, Decimal], dict[int, Product]]:
    """Merge repeated lines into {product id: quantity} and load the products; every one must be sellable."""
    wanted: dict[int, Decimal] = {}
    for line in lines:
        if line.quantity <= 0:
            raise BusinessError("empty_cart")
        wanted[line.product_id] = wanted.get(line.product_id, ZERO) + line.quantity
    products = {p.pk: p for p in Product.objects.filter(pk__in=wanted, organization_id=organization_id,
                                                         is_active=True)}
    if not wanted or len(products) != len(wanted):
        raise BusinessError("empty_cart")
    return wanted, products


@transaction.atomic
def create_sale(*, cashier, branch: Branch, lines: list[CartLine], discount=0, cash=0, card=0,
                transfer=0, customer_id: int | None = None) -> Sale:
    """Sell from the branch's default warehouse. The unpaid rest becomes the customer's debt;
    cash above the amount due is returned as change."""
    if not lines:
        raise BusinessError("empty_cart")
    warehouse = branch.default_warehouse
    if warehouse is None:
        raise BusinessError("no_warehouse")
    wanted, products = _cart_products(lines, branch.organization_id)
    subtotal = _money(sum(products[pid].price * qty for pid, qty in wanted.items()))
    pay = split_payment(subtotal, discount=discount, cash=cash, card=card, transfer=transfer)

    customer = None
    if customer_id:
        customer = Customer.objects.select_for_update().get(pk=customer_id, organization_id=branch.organization_id)
    if pay.debt > 0 and customer is None:
        raise BusinessError("debt_needs_customer")

    for pid in sorted(wanted):  # fixed lock order prevents deadlocks between concurrent sales
        ensure_available(products[pid], warehouse, wanted[pid])

    sale = Sale.objects.create(organization_id=branch.organization_id, number=next_number(branch.organization_id),
                               branch=branch, warehouse=warehouse,
                               cashier=cashier, customer=customer, subtotal=subtotal, discount=subtotal - pay.total,
                               total=pay.total, paid_cash=pay.cash, paid_card=pay.card, paid_transfer=pay.transfer,
                               debt_amount=pay.debt, cash_received=pay.cash_received, change=pay.change)
    ref = f"sale #{sale.number}"
    for pid in sorted(wanted):
        product, qty = products[pid], wanted[pid]
        change_stock(product=product, warehouse=warehouse, delta=-qty, kind=StockMovement.Kind.SALE,
                     user=cashier, reference=ref)
        SaleItem.objects.create(sale=sale, product=product, name=product.name, quantity=qty,
                                price=product.price, cost=product.cost)

    register = finance.register_for(branch, cashier)  # the till this cashier works at
    for method, amount in (("cash", pay.cash), ("card", pay.card), ("transfer", pay.transfer)):
        finance.record(account=register, method=method, amount=amount, kind=Transaction.Kind.SALE,
                       user=cashier, reference=ref)
    if pay.debt:
        customer.debt += pay.debt
        customer.save(update_fields=["debt"])
    return sale


def next_number(organization_id: int) -> int:
    """Next receipt number of a shop. Locking the shop row serialises numbering, so two cashiers
    of the same shop can never get the same number (other shops are not blocked)."""
    Organization.objects.select_for_update().only("pk").get(pk=organization_id)
    last = Sale.objects.filter(organization_id=organization_id).aggregate(m=Max("number"))["m"]
    return (last or 0) + 1


@transaction.atomic
def create_return(*, user, sale_id: int, quantities: dict[int, Decimal], reason: ReturnReason | None = None,
                  refund_method: str = "cash", note: str = "") -> SaleReturn:
    """Return items of a sale. The refund first cancels the sale's unpaid debt, the rest is paid back."""
    quantities = {item_id: qty for item_id, qty in quantities.items() if qty > 0}
    if not quantities:
        raise BusinessError("nothing_to_return")
    if refund_method not in PAY_METHODS:
        refund_method = "cash"

    sale = Sale.objects.select_for_update().select_related("branch", "warehouse").get(pk=sale_id)
    items = {i.pk: i for i in SaleItem.objects.select_for_update().filter(sale=sale, pk__in=quantities)}
    sale_return = SaleReturn.objects.create(organization_id=sale.organization_id, sale=sale, reason=reason,
                                            user=user, refund_amount=ZERO, refund_method=refund_method, note=note)
    refund = ZERO
    back_to_stock = reason is None or reason.returns_to_stock
    for item_id in sorted(quantities):
        item, qty = items.get(item_id), quantities[item_id]
        if item is None or qty > item.returnable_qty:
            raise BusinessError("nothing_to_return")
        amount = _money(item.price * qty * sale.paid_ratio)
        refund += amount
        item.returned_qty += qty
        item.save(update_fields=["returned_qty"])
        SaleReturnItem.objects.create(sale_return=sale_return, sale_item=item, quantity=qty, amount=amount)
        if back_to_stock and item.product_id:
            change_stock(product=item.product, warehouse=sale.warehouse, delta=qty, kind=StockMovement.Kind.RETURN,
                         user=user, reference=f"return #{sale_return.pk}")

    debt_offset = ZERO
    if sale.customer_id and sale.debt_amount > 0:
        already = sum((r.debt_offset for r in sale.returns.exclude(pk=sale_return.pk)), ZERO)
        customer = Customer.objects.select_for_update().get(pk=sale.customer_id)
        debt_offset = max(ZERO, min(refund, sale.debt_amount - already, customer.debt))
        customer.debt -= debt_offset
        customer.save(update_fields=["debt"])
        sale.debt_settled += debt_offset
        sale.save(update_fields=["debt_settled"])

    sale_return.refund_amount, sale_return.debt_offset = refund, debt_offset
    sale_return.save(update_fields=["refund_amount", "debt_offset"])
    cash_back = refund - debt_offset
    if cash_back:
        finance.record(account=finance.register_for(sale.branch, user), method=refund_method, amount=-cash_back,
                       kind=Transaction.Kind.REFUND, user=user, reference=f"return #{sale_return.pk}")
    return sale_return


@transaction.atomic
def pay_debt(*, user, customer_id: int, branch: Branch, amount, method: str, sale_id: int | None = None,
             account: Account | None = None, note: str = "") -> DebtPayment:
    """The customer pays back credit. With `sale_id` the money goes to that receipt (at most what it still owes);
    without it the oldest open receipts are paid first. The money goes to `account` or the user's till."""
    amount = _money(amount)
    if method not in PAY_METHODS:
        method = "cash"
    customer = Customer.objects.select_for_update().get(pk=customer_id, organization_id=branch.organization_id)
    sale = Sale.objects.select_for_update().get(pk=sale_id, customer=customer) if sale_id else None
    if amount <= 0 or amount > customer.debt or (sale is not None and amount > sale.open_debt):
        raise BusinessError("pay_mismatch")
    customer.debt -= amount
    customer.save(update_fields=["debt"])
    _settle_receipts(customer, amount, first=sale)
    payment = DebtPayment.objects.create(organization_id=customer.organization_id, customer=customer, sale=sale,
                                         branch=branch, amount=amount, method=method, user=user)
    finance.record(account=account or finance.register_for(branch, user), method=method, amount=amount,
                   kind=Transaction.Kind.DEBT_PAYMENT, user=user,
                   reference=f"sale #{sale.number}" if sale else f"customer #{customer.pk}",
                   note=f"{customer.name} {note}".strip()[:200])
    return payment


def _settle_receipts(customer: Customer, amount: Decimal, first: Sale | None = None) -> None:
    """Mark credit receipts as paid: the chosen one first, then the oldest open ones."""
    receipts = list(Sale.objects.select_for_update().filter(customer=customer, debt_amount__gt=F("debt_settled"))
                    .order_by("created_at", "pk"))
    receipts.sort(key=lambda sale: first is None or sale.pk != first.pk)  # stable: keeps oldest-first order
    for sale in receipts:
        if amount <= 0:
            break
        part = min(amount, sale.open_debt)
        sale.debt_settled += part
        sale.save(update_fields=["debt_settled"])
        amount -= part


@transaction.atomic
def import_customers(organization: Organization, rows: list[dict]) -> tuple[int, int]:
    """Add or update customers from Excel rows ({"name", "phone", "note"}); match by phone, then by name.

    Debts are never imported. Returns (created, updated).
    """
    existing = list(Customer.objects.filter(organization=organization))
    by_phone = {c.phone: c for c in existing if c.phone}
    by_name = {c.name.lower(): c for c in existing}
    created = updated = 0
    for row in rows:
        name, phone, note = row["name"], row["phone"], row["note"]
        customer = (by_phone.get(phone) if phone else None) or by_name.get(name.lower())
        if customer is None:
            customer = Customer.objects.create(organization=organization, name=name, phone=phone, note=note)
            by_name[name.lower()] = customer
            created += 1
        else:
            customer.name, customer.phone = name, phone or customer.phone
            customer.note = note or customer.note
            customer.save(update_fields=["name", "phone", "note"])
            updated += 1
    return created, updated
