import re
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from finance.models import Account
from inventory.models import Category, Unit, Warehouse
from sales.models import Customer

from .i18n import T
from .models import Branch, DefaultItem, Organization, PlatformSettings, ReturnReason, User
from .testing import make_org, make_product, make_user


class TranslationTests(TestCase):
    def test_every_template_key_is_translated(self):
        pattern = re.compile(r"{%\s*t\s+'([a-z0-9_]+)'\s*%}")
        missing = set()
        for path in Path(settings.BASE_DIR, "templates").rglob("*.html"):
            missing |= {k for k in pattern.findall(path.read_text(encoding="utf-8")) if k not in T}
        self.assertEqual(missing, set())

    def test_every_entry_has_three_languages(self):
        self.assertTrue(all(len(v) == 3 and all(v) for v in T.values()))


class PlatformTests(TestCase):
    """Only the platform owner creates shops; there is no public sign-up."""

    def setUp(self):
        self.admin = User.objects.create_superuser("platform", password="x-Pass12345")

    def create_shop(self, **extra):
        self.client.force_login(self.admin)
        data = {"org_name": "Yangi Do'kon", "phone": "+998901234567", "first_name": "Aziz", "username": "aziz",
                "password": "Strong-pass-123", "plan": "start", "paid_until": "2099-01-01", "note": "shartnoma 1"}
        data.update(extra)
        return self.client.post(reverse("platform_new"), data)

    def test_public_signup_does_not_exist(self):
        self.assertEqual(self.client.get("/signup/").status_code, 404)

    def test_platform_owner_creates_shop_with_login(self):
        response = self.create_shop()
        self.assertContains(response, "Strong-pass-123")  # shown once to hand over
        user = User.objects.get(username="aziz")
        org = user.organization
        self.assertEqual((user.role, org.plan, str(org.paid_until), org.note),
                         (User.Role.OWNER, "start", "2099-01-01", "shartnoma 1"))
        branch = Branch.objects.get(organization=org)
        self.assertEqual(Warehouse.objects.filter(branch=branch, is_default=True).count(), 1)
        self.assertEqual(Account.objects.filter(branch=branch).count(), 1)
        self.client.logout()
        self.assertTrue(self.client.login(username="aziz", password="Strong-pass-123"))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_duplicate_username_rejected(self):
        self.create_shop()
        self.create_shop(org_name="Boshqa")
        self.assertEqual(Organization.objects.count(), 1)

    def test_shop_owner_cannot_open_platform(self):
        owner, _ = make_org()
        self.client.force_login(owner)
        self.assertEqual(self.client.get(reverse("platform_list")).status_code, 403)
        self.assertEqual(self.client.post(reverse("platform_extend", args=[owner.organization_id, 365])).status_code,
                         403)

    def test_platform_owner_is_sent_to_panel(self):
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("platform_list"))
        self.assertEqual(self.client.get(reverse("platform_list")).status_code, 200)

    def test_blocked_shop_cannot_work(self):
        owner, _ = make_org()
        self.client.force_login(self.admin)
        self.client.post(reverse("platform_toggle", args=[owner.organization_id]))
        self.client.force_login(owner)
        self.assertEqual(self.client.get(reverse("pos")).status_code, 402)
        self.client.force_login(self.admin)
        self.client.post(reverse("platform_toggle", args=[owner.organization_id]))
        self.client.force_login(owner)
        self.assertEqual(self.client.get(reverse("pos")).status_code, 200)

    def test_expired_subscription_blocks_and_extend_reopens(self):
        owner, _ = make_org()
        org = owner.organization
        org.paid_until = timezone.localdate() - timedelta(days=1)
        org.save()
        self.client.force_login(owner)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 402)
        self.client.force_login(self.admin)
        self.client.post(reverse("platform_extend", args=[org.pk, 30]))
        org.refresh_from_db()
        self.assertEqual(org.paid_until, timezone.localdate() + timedelta(days=30))
        self.client.force_login(owner)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_admin_add_shop_goes_to_platform_form(self):
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.get("/admin/core/organization/add/"), reverse("platform_new"))
        self.assertEqual(self.client.get("/admin/auth/group/").status_code, 404)  # groups are hidden

    def test_login_page_offers_switch_when_signed_in(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("login"))
        self.assertContains(response, "platform")
        self.assertContains(response, reverse("logout"))  # "sign out and switch account" button
        self.client.post(reverse("logout"))
        self.assertContains(self.client.get(reverse("login")), 'name="password"')

    def test_generated_password_is_shown_once_and_works(self):
        owner, _ = make_org()
        self.client.force_login(self.admin)
        url = reverse("platform_edit", args=[owner.organization_id])
        self.client.post(reverse("platform_password", args=[owner.organization_id, owner.pk]))
        page = self.client.get(url)
        password = page.context["new_credentials"]["password"]
        self.assertEqual(len(password), 10)
        self.assertContains(page, password)
        self.assertNotContains(self.client.get(url), password)  # shown only once
        owner.refresh_from_db()
        self.assertTrue(owner.check_password(password))

    def test_shop_page_shows_staff_and_stats(self):
        owner, branch = make_org()
        make_user(owner.organization, "kassir1", "cashier", branch)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("platform_edit", args=[owner.organization_id]))
        self.assertContains(page, "kassir1")
        self.assertEqual(page.context["stats"]["branches"], 1)
        self.assertEqual(len(page.context["users"]), 2)

    def edit_data(self, org, **extra):
        data = {"name": "Yangi nom", "phone": "+998900000000", "owner_name": "Bobur", "owner_username": "bobur",
                "plan": "business", "paid_until": "2030-01-01", "is_active": "on", "note": "o'zgardi"}
        data.update(extra)
        return self.client.post(reverse("platform_edit", args=[org.pk]), data)

    def test_edit_everything_entered_at_sale(self):
        owner, _ = make_org()
        self.client.force_login(self.admin)
        response = self.edit_data(owner.organization)
        self.assertRedirects(response, reverse("platform_edit", args=[owner.organization_id]))
        owner.refresh_from_db()
        org = owner.organization
        self.assertEqual((org.name, org.phone, org.plan, str(org.paid_until), org.note),
                         ("Yangi nom", "+998900000000", "business", "2030-01-01", "o'zgardi"))
        self.assertEqual((owner.first_name, owner.username), ("Bobur", "bobur"))
        self.client.logout()
        self.assertTrue(self.client.login(username="bobur", password="x-Pass12345"))  # password unchanged

    def test_edit_rejects_taken_username(self):
        owner, _ = make_org("A", "owner_a")
        make_org("B", "owner_b")
        self.client.force_login(self.admin)
        response = self.edit_data(owner.organization, owner_username="owner_b")
        self.assertEqual(response.status_code, 200)
        owner.refresh_from_db()
        self.assertEqual(owner.username, "owner_a")

    def test_reset_owner_password(self):
        owner, _ = make_org()
        self.client.force_login(self.admin)
        self.client.post(reverse("platform_password", args=[owner.organization_id, owner.pk]),
                         {"password": "New-strong-pass-1"})
        owner.refresh_from_db()
        self.assertTrue(owner.check_password("New-strong-pass-1"))


class TenantIsolationTests(TestCase):
    """One shop must never see or touch another shop's data."""

    def setUp(self):
        self.owner_a, self.branch_a = make_org("A", "owner_a")
        self.owner_b, self.branch_b = make_org("B", "owner_b")
        self.product_b = make_product(self.owner_b.organization, "Secret", warehouse=self.branch_b.default_warehouse)
        self.customer_b = Customer.objects.create(organization=self.owner_b.organization, name="Client B")

    def test_lists_only_show_own_rows(self):
        self.client.force_login(self.owner_a)
        self.assertNotContains(self.client.get(reverse("product_list")), "Secret")
        self.assertNotContains(self.client.get(reverse("customer_list")), "Client B")
        self.assertEqual(self.client.get(reverse("api_products")).json()["products"], [])

    def test_cannot_open_foreign_objects(self):
        self.client.force_login(self.owner_a)
        self.assertEqual(self.client.get(reverse("product_edit", args=[self.product_b.pk])).status_code, 404)

    def test_cannot_sell_foreign_product(self):
        self.client.force_login(self.owner_a)
        response = self.client.post(reverse("api_checkout"), content_type="application/json",
                                    data={"items": [{"id": self.product_b.pk, "qty": 1}], "cash": 10000})
        self.assertEqual(response.status_code, 400)

    def test_foreign_branch_cannot_be_selected(self):
        self.client.force_login(self.owner_a)
        self.client.post(reverse("switch_branch"), {"branch": self.branch_b.pk})
        self.assertNotEqual(self.client.session.get("branch_id"), self.branch_b.pk)


class PermissionTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        org = self.owner.organization
        self.cashier = make_user(org, "kassir", "cashier", self.branch)
        self.storekeeper = make_user(org, "ombor", "storekeeper")

    def test_cashier_sees_only_allowed_modules(self):
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("pos")).status_code, 200)
        for name in ("finance", "staff_list", "settings", "purchase_list", "stock_list"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("pos"))

    def test_storekeeper_can_use_lookup_but_not_pos(self):
        self.client.force_login(self.storekeeper)
        self.assertEqual(self.client.get(reverse("api_lookup")).status_code, 200)
        self.assertEqual(self.client.get(reverse("pos")).status_code, 403)

    def test_owner_creates_employee_with_role_permissions(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("staff_new"), {
            "first_name": "Ali", "last_name": "", "username": "ali", "phone": "", "role": "storekeeper",
            "branch": "", "permissions": ["warehouse", "purchases"], "is_active": "on", "password": "Strong-pass-123"})
        self.assertRedirects(response, reverse("staff_list"))
        ali = User.objects.get(username="ali")
        self.assertEqual(ali.organization, self.owner.organization)
        self.assertTrue(ali.can("warehouse"))
        self.assertFalse(ali.can("finance"))

    def test_new_branch_gets_warehouse_and_accounts(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("branch_new"), {"name": "Filial 2", "address": "", "phone": "", "is_active": "on"})
        branch = Branch.objects.get(name="Filial 2")
        self.assertIsNotNone(branch.default_warehouse)
        self.assertEqual(Account.objects.filter(branch=branch).count(), 1)


class PageSmokeTests(TestCase):
    """Every page renders for the owner (catches template errors)."""

    def test_all_pages_render(self):
        owner, branch = make_org()
        make_product(owner.organization, warehouse=branch.default_warehouse)
        self.client.force_login(owner)
        names = ["dashboard", "pos", "sale_list", "purchase_list", "purchase_new", "supplier_list", "supplier_new",
                 "stock_list", "warehouse_list", "reason_list", "transfer_list", "transfer_new", "inventory_list",
                 "product_list", "product_new", "category_list", "finance", "customer_list", "staff_list",
                 "staff_new", "report", "settings", "branch_list", "account_list",
                 "return_reason_list"]
        for name in names:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertEqual(self.client.get(reverse("transfer_list") + "?kind=branch").status_code, 200)
        self.assertEqual(self.client.get(reverse("settings") + "?tab=subscription").status_code, 200)
        self.assertEqual(self.client.get("/health/").json(), {"status": "ok"})


class PlatformDefaultsTests(TestCase):
    """Starter lists and values for new shops live in the database and are edited by the platform owner."""

    def setUp(self):
        self.admin = User.objects.create_superuser("platform_admin", password="x-Pass12345")
        self.client.force_login(self.admin)

    def add(self, kind, name, **extra):
        return self.client.post(reverse("platform_default_save"), {"kind": kind, "name": name, **extra})

    def test_new_shop_gets_lists_and_values_from_database(self):
        settings_row = PlatformSettings.load()
        settings_row.trial_days, settings_row.branch_name, settings_row.register_name = 30, "Markaz", "1-kassa"
        settings_row.save()
        self.add("unit", "blok")
        self.add("category", "Ichimliklar")
        self.add("return_reason", "Siniq", returns_to_stock="")
        owner, branch = make_org("New shop", "new_owner")
        org = owner.organization
        self.assertEqual((branch.name, Account.objects.get(branch=branch).name), ("Markaz", "1-kassa"))
        self.assertEqual(org.days_left, 30)
        self.assertTrue(Unit.objects.filter(organization=org, name="blok").exists())
        self.assertTrue(Category.objects.filter(organization=org, name="Ichimliklar").exists())
        self.assertFalse(ReturnReason.objects.get(organization=org, name="Siniq").returns_to_stock)

    def test_deleting_a_default_affects_only_future_shops(self):
        old_owner, _ = make_org("Old", "old_owner")
        item = DefaultItem.objects.get(kind="unit", name="metr")
        self.client.post(reverse("platform_default_delete", args=[item.pk]))
        new_owner, _ = make_org("New", "new_owner")
        self.assertTrue(Unit.objects.filter(organization=old_owner.organization, name="metr").exists())
        self.assertFalse(Unit.objects.filter(organization=new_owner.organization, name="metr").exists())

    def test_apply_to_all_shops_adds_only_missing_items(self):
        owner, _ = make_org("Old", "old_owner")
        Unit.objects.filter(organization=owner.organization, name="kg").update(name="kilogramm")  # shop's own edit
        self.add("unit", "blok")
        self.client.post(reverse("platform_defaults_apply"))
        names = set(Unit.objects.filter(organization=owner.organization).values_list("name", flat=True))
        self.assertIn("blok", names)
        self.assertIn("kilogramm", names)  # the shop's own item is kept

    def test_duplicates_rejected_and_page_renders(self):
        self.add("unit", "Dona")  # "dona" exists already (case-insensitive)
        self.assertEqual(DefaultItem.objects.filter(kind="unit", name__iexact="dona").count(), 1)
        self.assertContains(self.client.get(reverse("platform_defaults")), 'value="dona"')

    def test_shop_owner_cannot_edit_defaults(self):
        owner, _ = make_org()
        self.client.force_login(owner)
        self.assertEqual(self.client.get(reverse("platform_defaults")).status_code, 403)
        self.assertEqual(self.add("unit", "x").status_code, 403)


class LivePageTests(TestCase):
    def test_live_blocks_and_script_present(self):
        owner, _ = make_org()
        self.client.force_login(owner)
        for name in ("dashboard", "finance", "stock_list", "sale_list"):
            page = self.client.get(reverse(name), HTTP_X_LIVE="1")
            self.assertContains(page, "data-live=", msg_prefix=name)
            self.assertContains(page, "js/live.js", msg_prefix=name)


class BrandTests(TestCase):
    def test_brand_name_comes_from_settings(self):
        page = self.client.get(reverse("login"))
        self.assertContains(page, f"<b>{settings.BRAND_NAME}</b>")
        self.assertContains(page, f'<span class="logo-mark">{settings.BRAND_NAME[0]}</span>')


class TopBarTests(TestCase):
    """Top bar: compact flag language menu (3 languages) and a profile menu with the company and Log out."""

    def test_language_and_profile_menus(self):
        owner, _ = make_org("Asia market", "asia_owner")
        self.client.force_login(owner)
        page = self.client.get(reverse("dashboard"))
        for code in ("uz", "ru", "en"):
            self.assertContains(page, f"img/flags/{code}.svg")
        self.assertContains(page, 'class="dropdown profile-menu"')
        self.assertContains(page, "Asia market")  # company block
        self.assertContains(page, reverse("logout"))
        self.assertNotContains(page, "liveBadge")

    def test_platform_owner_profile_has_no_company_block(self):
        admin_user = User.objects.create_superuser("root_admin", password="x-Pass12345")
        self.client.force_login(admin_user)
        page = self.client.get(reverse("platform_list"))
        self.assertContains(page, 'class="dropdown profile-menu"')
        self.assertNotContains(page, "<h4>Kompaniya</h4>")
