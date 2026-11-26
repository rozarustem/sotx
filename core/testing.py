"""Test helpers: build a ready-to-sell organization in one call."""
from decimal import Decimal

from inventory.models import Product, StockMovement, Unit
from inventory.services import change_stock

from .models import ROLE_PRESETS, Branch, User
from .services import register_organization


def make_org(name: str = "Shop", username: str = "owner"):
    owner = register_organization(org_name=name, username=username, password="x-Pass12345")
    branch = Branch.objects.get(organization=owner.organization)
    return owner, branch


def make_user(org, username: str, role: str = "cashier", branch=None) -> User:
    return User.objects.create_user(username=username, password="x-Pass12345", organization=org, role=role,
                                    branch=branch, permissions=ROLE_PRESETS.get(role, []))


def make_product(org, name="Sut", price="10000", cost="7000", stock="10", warehouse=None, barcode="",
                 min_stock="2", expiry=None) -> Product:
    unit, _ = Unit.objects.get_or_create(organization=org, name="dona")
    product = Product.objects.create(organization=org, name=name, barcode=barcode, price=Decimal(price),
                                     cost=Decimal(cost), min_stock=Decimal(min_stock), unit=unit)
    if warehouse is not None and Decimal(stock):
        change_stock(product=product, warehouse=warehouse, delta=Decimal(stock), kind=StockMovement.Kind.ADJUST,
                     expiry=expiry)
    return product
