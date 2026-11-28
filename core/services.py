"""Onboarding: everything a brand-new organization or branch needs to start selling.

All starter values come from the database (PlatformSettings + DefaultItem), edited by the platform
owner in the panel - nothing about a new shop is hard-coded here.
"""
import secrets
from datetime import timedelta

from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils import timezone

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


# ---------- licence and logins (platform owner panel) ----------

def extend_licence(shop: Organization, days: int) -> Organization:
    """Add days from today or from the current end date, whichever is later."""
    today = timezone.localdate()
    shop.paid_until = max(shop.paid_until or today, today) + timedelta(days=days)
    shop.save(update_fields=["paid_until"])
    return shop


def toggle_shop(shop: Organization) -> Organization:
    """Block an active shop or unblock a blocked one."""
    shop.is_active = not shop.is_active
    shop.save(update_fields=["is_active"])
    return shop


def generate_password(length: int = 10) -> str:
    """Easy to dictate over the phone: no look-alike characters (0/O, 1/l/I)."""
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def reset_password(user: User, password: str = "") -> str:
    """Give a user a new password (typed, or generated when empty) and return it.

    Raises django ValidationError when the password is too weak. Old passwords are stored as hashes
    and can never be shown, so a forgotten password is always replaced.
    """
    password = password.strip() or generate_password()
    validate_password(password, user)
    user.set_password(password)
    user.save(update_fields=["password"])
    return password
