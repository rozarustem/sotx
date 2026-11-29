"""Price labels (designs, printing), in-store barcodes and barcode scanning in the product screens."""
import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from core.barcodes import internal_ean13, is_ean13
from core.testing import make_org, make_product

from . import labels
from .models import LabelTemplate, Product


class LabelDesignTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.client.force_login(self.owner)

    def test_create_from_preset_and_save_design(self):
        self.client.post(reverse("label_new"), {"preset": "58x30"})
        template = LabelTemplate.objects.get(organization=self.org)
        self.assertEqual((template.width_mm, template.height_mm), (Decimal("58"), Decimal("30")))
        self.assertEqual([e["field"] for e in template.elements], ["name", "price", "barcode"])
        design = {"name": "Kichik", "width": 40, "height": 25, "elements": [
            {"field": "name", "x": 1, "y": 1, "w": 100, "h": 6, "size": 9, "bold": True},  # wider than the label
            {"field": "hack", "x": 0, "y": 0, "w": 5, "h": 5},  # unknown field is dropped
            {"field": "text", "x": 2, "y": 10, "w": 20, "h": 5, "text": "Aksiya!", "align": "left"},
        ]}
        response = self.client.post(reverse("label_design", args=[template.pk]), json.dumps(design),
                                    content_type="application/json")
        self.assertTrue(response.json()["ok"])
        template.refresh_from_db()
        self.assertEqual((template.name, template.width_mm), ("Kichik", Decimal("40")))
        self.assertEqual([e["field"] for e in template.elements], ["name", "text"])
        self.assertEqual(template.elements[0]["w"], 39.0)  # clamped inside the 40 mm label
        self.assertEqual(template.elements[1]["text"], "Aksiya!")

    def test_designs_are_private_to_the_shop(self):
        other_owner, _ = make_org("Other", "other_owner")
        foreign = LabelTemplate.objects.create(organization=other_owner.organization, name="X")
        self.assertEqual(self.client.get(reverse("label_design", args=[foreign.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("label_delete", args=[foreign.pk])).status_code, 404)

    def test_clean_elements_limits(self):
        cleaned = labels.clean_elements([{"field": "price", "x": -5, "y": 99, "size": 500}] * 50,
                                        Decimal("30"), Decimal("20"))
        self.assertEqual(len(cleaned), 30)
        self.assertEqual((cleaned[0]["x"], cleaned[0]["y"], cleaned[0]["size"]), (0.0, 19.0, 72.0))


class LabelPrintTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.client.force_login(self.owner)
        self.template = LabelTemplate.objects.create(
            organization=self.org, name="58x30", elements=labels.clean_elements(
                labels.PRESETS["58x30"]["elements"], Decimal("58"), Decimal("30")))

    def test_sheet_prints_each_label_at_exact_size(self):
        milk = make_product(self.org, "Sut 1L", price="13500", barcode="4006381333931")
        bread = make_product(self.org, "Non", price="4000")
        page = self.client.get(reverse("label_sheet"), {"template": self.template.pk, f"q_{milk.pk}": "3",
                                                         f"q_{bread.pk}": "1"})
        self.assertRegex(page.content.decode(), r"size: 58(\.0)?mm 30(\.0)?mm")
        self.assertContains(page, 'class="label"', count=4)
        self.assertContains(page, "Sut 1L", count=3)
        self.assertContains(page, "13 500")
        self.assertContains(page, "<svg", count=3)  # bread has no barcode: no bars

    def test_empty_sheet_explains_what_to_do(self):
        make_product(self.org, "Non")
        page = self.client.get(reverse("label_sheet"), {"template": self.template.pk, "q_1": "0"})
        self.assertContains(page, 'class="sheet-empty"')
        self.assertNotContains(page, "window.print()")

    def test_print_page_and_barcode_image(self):
        product = make_product(self.org, "Choy", barcode="1234asf45")
        page = self.client.get(reverse("label_print"), {"product": product.pk})
        self.assertContains(page, 'data-barcode="1234asf45"')
        svg = self.client.get(reverse("barcode_image"), {"code": "1234asf45"})
        self.assertEqual(svg["Content-Type"], "image/svg+xml")
        self.assertIn(b"<rect", svg.content)


class BarcodeScanTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.client.force_login(self.owner)

    def test_assign_internal_barcodes_only_where_missing(self):
        plain = make_product(self.org, "Non")
        coded = make_product(self.org, "Sut", barcode="4006381333931")
        self.client.post(reverse("assign_barcodes"))
        plain.refresh_from_db()
        coded.refresh_from_db()
        self.assertEqual(plain.barcode, internal_ean13(plain.pk))
        self.assertTrue(is_ean13(plain.barcode))
        self.assertEqual(coded.barcode, "4006381333931")

    def test_redirect_after_assign_stays_on_this_site(self):
        product = make_product(self.org, "Non")
        response = self.client.post(reverse("assign_barcodes"), {"product": product.pk, "next": "https://evil.example/"})
        self.assertRedirects(response, reverse("label_list"), fetch_redirect_response=False)

    def test_scanning_in_products_opens_or_offers_a_new_product(self):
        product = make_product(self.org, "Sut", barcode="4006381333931")
        response = self.client.get(reverse("product_list"), {"q": "4006381333931"})
        self.assertRedirects(response, reverse("product_edit", args=[product.pk]))
        unknown = self.client.get(reverse("product_list"), {"q": "4780000000017"})
        self.assertContains(unknown, reverse("product_new") + "?barcode=4780000000017")
        form = self.client.get(reverse("product_new"), {"barcode": "4780000000017"})
        self.assertContains(form, 'value="4780000000017"')
        self.assertContains(form, "data-scan-field")

    def test_pos_finds_product_by_barcode(self):
        make_product(self.org, "Sut", barcode="4006381333931", warehouse=self.branch.default_warehouse)
        make_product(self.org, "Sutli shokolad", warehouse=self.branch.default_warehouse)
        found = self.client.get(reverse("api_products"), {"q": "4006381333931"}).json()["products"]
        self.assertEqual([p["name"] for p in found], ["Sut"])
        self.assertEqual(Product.objects.filter(organization=self.org).count(), 2)
