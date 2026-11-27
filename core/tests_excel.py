"""Excel import / export across sections (real .xlsx files built in memory)."""
import io
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from core.testing import make_org, make_product
from inventory.models import Category, Product, Unit
from inventory.services import start_inventory, stock_of
from sales.models import Customer
from sales.services import CartLine, create_sale


def xlsx(rows: list[list], name: str = "data.xlsx") -> SimpleUploadedFile:
    book = Workbook()
    for row in rows:
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return SimpleUploadedFile(name, buffer.getvalue(),
                              content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def read_download(response) -> dict[str, list[tuple]]:
    book = load_workbook(io.BytesIO(response.content))
    return {ws.title: list(ws.iter_rows(values_only=True)) for ws in book.worksheets}


class ProductExcelTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.wh = self.branch.default_warehouse
        self.client.force_login(self.owner)

    def upload(self, rows):
        return self.client.post(reverse("product_import"), {"file": xlsx(rows)})

    def test_template_and_export(self):
        template = read_download(self.client.get(reverse("product_template")))
        self.assertEqual(template["Mahsulotlar"][0][0], "Nomi")
        make_product(self.org, "Choy", price="25000", stock="7", barcode="777", warehouse=self.wh)
        exported = read_download(self.client.get(reverse("product_export")))["Mahsulotlar"]
        self.assertEqual(exported[1][:2], ("Choy", "777"))
        self.assertEqual(exported[1][8], 7)  # stock in the current branch

    def test_import_creates_and_updates_with_zero_stock(self):
        existing = make_product(self.org, "Eski nom", price="1000", stock="0", barcode="111")
        response = self.upload([
            ["Nomi", "Shtrix-kod", "Kategoriya", "O'lchov birligi", "Sotuv narxi", "Tannarx", "Qizil chegarasi",
             "Qoldiq"],
            ["Yangi nom", 111, "Ichimliklar", "dona", 1500, 1100, 5, 99],   # matched by barcode -> updated
            ["Sigaret", "", "Tamaki", "blok", 30000, 25000, 2, 12],           # new; "Qoldiq" is ignored
        ])
        self.assertEqual(response.status_code, 200)
        existing.refresh_from_db()
        self.assertEqual((existing.name, existing.price, existing.category.name), ("Yangi nom", 1500, "Ichimliklar"))
        self.assertEqual(stock_of(existing, self.wh), 0)  # existing stock is never changed by Excel
        new = Product.objects.get(organization=self.org, name="Sigaret")
        self.assertEqual((new.unit.name, stock_of(new, self.wh)), ("blok", Decimal("0")))
        self.assertTrue(Unit.objects.filter(organization=self.org, name="blok").exists())

    def test_any_bad_row_saves_nothing(self):
        response = self.upload([["Nomi", "Sotuv narxi"], ["Yaxshi", 1000], ["", 500], ["Yomon narx", "abc"]])
        self.assertEqual([row for row, _ in response.context["result"].errors], [3, 4])
        self.assertFalse(Product.objects.filter(organization=self.org, name="Yaxshi").exists())

    def test_russian_headers(self):
        self.upload([["Название", "Цена", "Категория"], ["Хлеб", 4000, "Выпечка"]])
        self.assertTrue(Product.objects.filter(organization=self.org, name="Хлеб", price=4000).exists())
        self.assertTrue(Category.objects.filter(organization=self.org, name="Выпечка").exists())

    def test_not_an_excel_file(self):
        bad = SimpleUploadedFile("x.xlsx", b"not excel")
        response = self.client.post(reverse("product_import"), {"file": bad})
        self.assertIsNone(response.context["result"])
        self.assertFalse(Product.objects.filter(organization=self.org).exists())


class InventoryExcelTests(TestCase):
    def test_count_sheet_round_trip(self):
        owner, branch = make_org()
        wh = branch.default_warehouse
        milk = make_product(owner.organization, "Sut", stock="10", barcode="111", warehouse=wh)
        make_product(owner.organization, "Non", stock="5", warehouse=wh)
        count = start_inventory(warehouse=wh, user=owner)
        self.client.force_login(owner)
        sheet = read_download(self.client.get(reverse("inventory_export", args=[count.pk])))["Inventarizatsiya"]
        self.assertEqual(sheet[0], ("Nomi", "Shtrix-kod", "O'lchov birligi", "Hisobda", "Sanalgan"))
        # Counted on paper / in Excel: only milk filled in; Non left empty (unchanged).
        self.client.post(reverse("inventory_import", args=[count.pk]),
                         {"file": xlsx([list(sheet[0]), ["Sut", "111", "dona", 10, 8], ["Non", "", "dona", 5, None]])})
        self.assertEqual(count.items.get(product=milk).counted, 8)
        self.assertIsNone(count.items.get(product__name="Non").counted)


class CustomerAndReportExcelTests(TestCase):
    def setUp(self):
        self.owner, self.branch = make_org()
        self.org = self.owner.organization
        self.client.force_login(self.owner)

    def test_customer_import_and_export(self):
        Customer.objects.create(organization=self.org, name="Ali", phone="+998901112233")
        self.client.post(reverse("customer_import"), {"file": xlsx([
            ["Ism", "Telefon", "Izoh"], ["Ali Valiyev", "+998901112233", "doimiy"], ["Vali", "", ""]])})
        self.assertEqual(Customer.objects.filter(organization=self.org).count(), 2)  # Ali matched by phone
        self.assertEqual(Customer.objects.get(phone="+998901112233").name, "Ali Valiyev")
        rows = read_download(self.client.get(reverse("customer_export")))["Mijozlar"]
        self.assertEqual(rows[0], ("Ism", "Telefon", "Izoh", "Qarz"))
        self.assertEqual(len(rows), 3)

    def test_report_excel_has_all_sheets(self):
        product = make_product(self.org, price="1000", stock="5", warehouse=self.branch.default_warehouse)
        sale = create_sale(cashier=self.owner, branch=self.branch, lines=[CartLine(product.pk, Decimal(2))],
                           cash=2000)
        book = read_download(self.client.get(reverse("report_excel"), {"preset": "today"}))
        self.assertEqual(list(book), ["Xulosa", "Kassa", "Sotuvlar", "Mahsulotlar", "Kunlar", "Xodimlar"])
        self.assertEqual(book["Sotuvlar"][1][0], sale.number)
        self.assertEqual(book["Kassa"][-1][0], "Davr oxirida")
        self.assertEqual(book["Kassa"][-1][-1], 2000)  # the till after the sale


class UnitAliasAndDateTests(TestCase):
    def test_russian_unit_abbreviation_maps_to_existing_unit(self):
        owner, _ = make_org()
        self.client.force_login(owner)
        self.client.post(reverse("product_import"), {"file": xlsx([["Название", "Цена", "Ед. изм."],
                                                                   ["Хлеб", 4000, "шт"], ["Сахар", 14000, "кг"]])})
        units = dict(Product.objects.filter(organization=owner.organization).values_list("name", "unit__name"))
        self.assertEqual(units, {"Хлеб": "dona", "Сахар": "kg"})
        self.assertFalse(Unit.objects.filter(organization=owner.organization, name__in=["шт", "кг"]).exists())

    def test_report_dates_are_readable(self):
        owner, branch = make_org()
        product = make_product(owner.organization, price="1000", stock="5", warehouse=branch.default_warehouse)
        create_sale(cashier=owner, branch=branch, lines=[CartLine(product.pk, Decimal(1))], cash=1000)
        self.client.force_login(owner)
        response = self.client.get(reverse("report_excel"), {"preset": "today"})
        cell = load_workbook(io.BytesIO(response.content))["Sotuvlar"]["B2"]
        self.assertEqual((cell.number_format, cell.value.microsecond), ("DD.MM.YYYY HH:MM", 0))


class ExportArchiveTests(TestCase):
    def test_download_works_even_if_the_s3_copy_fails(self):
        owner, _ = make_org()
        self.client.force_login(owner)
        with (mock.patch("core.excel.default_storage.save", side_effect=OSError("S3 is down")),
              self.assertLogs("core.excel", level="ERROR")):
            response = self.client.get(reverse("product_export"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Disposition"].startswith("attachment"))
