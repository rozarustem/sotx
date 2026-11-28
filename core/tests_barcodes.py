"""The barcode drawer follows the EAN-13 and Code 128 specifications (checked structurally)."""
from django.test import SimpleTestCase

from core import barcodes


class Ean13Tests(SimpleTestCase):
    def test_check_digit_and_validation(self):
        self.assertEqual(barcodes.ean13_check_digit("400638133393"), "1")
        self.assertTrue(barcodes.is_ean13("4006381333931"))
        self.assertFalse(barcodes.is_ean13("4006381333932"))
        self.assertFalse(barcodes.is_ean13("40063813339"))

    def test_internal_codes_are_unique_valid_in_store_codes(self):
        codes = {barcodes.internal_ean13(pk) for pk in (1, 12, 999, 123456789)}
        self.assertEqual(len(codes), 4)
        for code in codes:
            self.assertTrue(code.startswith("200") and barcodes.is_ean13(code))

    def test_tables_follow_the_specification(self):
        for digit in range(10):
            left, even, right = barcodes._EAN_L[digit], barcodes._EAN_G[digit], barcodes._EAN_R[digit]
            self.assertEqual(right, "".join("1" if b == "0" else "0" for b in left))  # R = complement of L
            self.assertEqual(even, right[::-1])  # G = R mirrored
            self.assertEqual(left.count("1") % 2, 1)  # L has odd parity
            self.assertEqual(even.count("1") % 2, 0)  # G has even parity

    def test_symbol_layout(self):
        modules = barcodes._ean13_modules("4006381333931")
        self.assertEqual(len(modules), 95)
        self.assertEqual((modules[:3], modules[45:50], modules[-3:]), ("101", "01010", "101"))


class Code128Tests(SimpleTestCase):
    def test_table_integrity(self):
        table = barcodes._C128
        self.assertEqual(len(table), 107)
        self.assertEqual(len(set(table)), 107)
        for widths in table[:-1]:
            self.assertEqual((len(widths), sum(map(int, widths))), (6, 11))
        self.assertEqual((len(table[-1]), sum(map(int, table[-1]))), (7, 13))  # stop symbol

    def test_known_symbols(self):
        self.assertEqual(barcodes._C128[0], "212222")    # space
        self.assertEqual(barcodes._C128[33], "111323")   # "A"
        self.assertEqual(barcodes._C128[104], "211214")  # start B

    def test_encoding_length_and_checksum(self):
        modules = barcodes._code128_modules("1234asf45")
        self.assertEqual(len(modules), 11 + 9 * 11 + 11 + 13)
        self.assertTrue(modules.startswith("11010010000"))  # start B
        self.assertTrue(modules.endswith("1100011101011"))  # stop

    def test_kind_and_svg(self):
        self.assertEqual(barcodes.barcode_modules("4006381333931")[0], "ean13")
        self.assertEqual(barcodes.barcode_modules("4006381333932")[0], "code128")  # bad check digit
        svg = barcodes.barcode_svg("1234asf45")
        self.assertIn("<svg", svg)
        self.assertGreater(svg.count("<rect"), 20)
        self.assertEqual(barcodes.barcode_svg(""), "")
