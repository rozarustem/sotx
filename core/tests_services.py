"""Unit tests for the platform owner's services: licence renewal, blocking, new passwords, starter lists."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from inventory.models import Unit

from . import services
from .models import DefaultItem
from .testing import make_org


class LicenceTests(TestCase):
    def setUp(self):
        self.owner, _ = make_org()
        self.shop = self.owner.organization
        self.today = timezone.localdate()

    def test_renewal_counts_from_today_when_expired(self):
        self.shop.paid_until = self.today - timedelta(days=10)
        services.extend_licence(self.shop, 30)
        self.shop.refresh_from_db()
        self.assertEqual(self.shop.paid_until, self.today + timedelta(days=30))

    def test_renewal_counts_from_end_date_when_still_paid(self):
        self.shop.paid_until = self.today + timedelta(days=5)
        services.extend_licence(self.shop, 30)
        self.assertEqual(self.shop.paid_until, self.today + timedelta(days=35))

    def test_toggle_blocks_and_unblocks(self):
        self.assertFalse(services.toggle_shop(self.shop).is_active)
        self.shop.refresh_from_db()
        self.assertFalse(self.shop.is_active)
        self.assertTrue(services.toggle_shop(self.shop).is_active)


class PasswordTests(TestCase):
    def setUp(self):
        self.owner, _ = make_org()

    def test_generated_password_has_no_look_alike_characters(self):
        password = services.generate_password()
        self.assertEqual(len(password), 10)
        self.assertFalse(set(password) & set("0O1lI"))

    def test_reset_sets_a_working_password(self):
        password = services.reset_password(self.owner)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password(password))
        self.assertEqual(services.reset_password(self.owner, "  Yangi-Parol-2026 "), "Yangi-Parol-2026")

    def test_weak_password_is_refused_and_old_one_kept(self):
        with self.assertRaises(ValidationError):
            services.reset_password(self.owner, "123")
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password("x-Pass12345"))


class DefaultsTests(TestCase):
    def test_new_starter_items_reach_existing_shop_without_duplicates(self):
        owner, _ = make_org()
        shop = owner.organization
        DefaultItem.objects.create(kind=DefaultItem.Kind.UNIT, name="test-birlik-x")
        services.apply_defaults(shop)
        services.apply_defaults(shop)  # running twice adds nothing new
        self.assertEqual(Unit.objects.filter(organization=shop, name="test-birlik-x").count(), 1)
