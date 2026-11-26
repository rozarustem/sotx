"""Onboarding: everything a brand-new organization or branch needs to start selling.

All starter values come from the database (PlatformSettings + DefaultItem), edited by the platform
owner in the panel - nothing about a new shop is hard-coded here.
"""
from django.db import transaction

from finance.services import create_default_register
from inventory.models import Category, MovementReason, Unit, Warehouse

from .models import Branch, DefaultItem, Organization, PlatformSettings, ReturnReason, User


@transaction.atomic
def create_branch(organization: Organization, name: str, **fields) -> Branch:
    platform = PlatformSettings.load()
    branch = Branch.objects.create(organization=organization, name=name, **fields)
    Warehouse.objects.create(organization=organization, branch=branch, name=platform.warehouse_name,
                             is_default=True)
    create_default_register(branch, name=platform.register_name)
    return branch


def apply_defaults(org: Organization) -> int:
    """Give a shop every starter item it does not have yet (never removes or renames its own items).

    Returns how many items were added."""
    added = 0
    for item in DefaultItem.objects.all():
        if item.kind == DefaultItem.Kind.UNIT:
            _, created = Unit.objects.get_or_create(organization=org, name=item.name)
        elif item.kind == DefaultItem.Kind.RETURN_REASON:
            _, created = ReturnReason.objects.get_or_create(organization=org, name=item.name,
                                                            defaults={"returns_to_stock": item.returns_to_stock})
        elif item.kind == DefaultItem.Kind.MOVEMENT_REASON:
            _, created = MovementReason.objects.get_or_create(organization=org, name=item.name)
        else:
            _, created = Category.objects.get_or_create(organization=org, name=item.name)
        added += created
    return added


@transaction.atomic
def register_organization(*, org_name: str, username: str, password: str, first_name: str = "",
                          phone: str = "", language: str = "uz") -> User:
    platform = PlatformSettings.load()
    org = Organization.objects.create(name=org_name, phone=phone, usd_rate=platform.usd_rate,
                                      receipt_footer=platform.receipt_footer)
    create_branch(org, platform.branch_name)
    apply_defaults(org)
    return User.objects.create_user(username=username, password=password, first_name=first_name, phone=phone,
                                    organization=org, role=User.Role.OWNER, language=language)
