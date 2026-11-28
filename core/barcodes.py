"""Barcode drawing (SVG) and internal barcode numbers, without external libraries.

* EAN-13 for 13-digit codes with a valid check digit (the usual shop barcode).
* Code 128 (set B) for everything else, letters included (e.g. "1234asf45").
* internal_ean13(): codes for products that have no barcode. They start with "200": the GS1 range
  reserved for in-store use, so they never clash with manufacturers' barcodes.
"""
from html import escape

# ---------------- EAN-13 ----------------
_EAN_L = ("0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011")
_EAN_G = ("0100111", "0110011", "0011011", "0100001", "0011101", "0111001", "0000101", "0010001", "0001001", "0010111")
_EAN_R = ("1110010", "1100110", "1101100", "1000010", "1011100", "1001110", "1010000", "1000100", "1001000", "1110100")
# Which of the left six digits use the G set, chosen by the first digit.
_EAN_PARITY = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL")


def ean13_check_digit(first12: str) -> str:
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(first12))
    return str((10 - total % 10) % 10)


def is_ean13(code: str) -> bool:
    return len(code) == 13 and code.isdigit() and ean13_check_digit(code[:12]) == code[12]


def internal_ean13(product_pk: int) -> str:
    """A unique in-store EAN-13 for a product: 200 + product id (9 digits) + check digit."""
    first12 = f"200{product_pk:09d}"
    return first12 + ean13_check_digit(first12)


def _ean13_modules(code: str) -> str:
    parity = _EAN_PARITY[int(code[0])]
    left = "".join((_EAN_L if parity[i] == "L" else _EAN_G)[int(d)] for i, d in enumerate(code[1:7]))
    right = "".join(_EAN_R[int(d)] for d in code[7:])
    return "101" + left + "01010" + right + "101"


# ---------------- Code 128 (set B) ----------------
# Bar/space widths of symbols 0..105, then the stop symbol (106).
_C128 = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",
    "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",
    "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",
    "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",
    "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",
    "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",
    "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
    "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",
    "114131", "311141", "411131", "211412", "211214", "211232", "2331112",
)
_C128_START_B = 104
_C128_STOP = 106


def _widths_to_modules(widths: str) -> str:
    return "".join(("1" if i % 2 == 0 else "0") * int(w) for i, w in enumerate(widths))


def _code128_modules(code: str) -> str:
    values = [ord(ch) - 32 for ch in code]
    if any(not 0 <= v <= 94 for v in values):
        raise ValueError("Code 128 B supports printable ASCII only")
    checksum = (_C128_START_B + sum(v * i for i, v in enumerate(values, start=1))) % 103
    symbols = [_C128_START_B, *values, checksum, _C128_STOP]
    return "".join(_widths_to_modules(_C128[s]) for s in symbols)


# ---------------- SVG ----------------
def barcode_modules(code: str) -> tuple[str, str]:
    """(kind, module string of 1 = bar / 0 = space) for the given code."""
    code = code.strip()
    if is_ean13(code):
        return "ean13", _ean13_modules(code)
    return "code128", _code128_modules(code)


def barcode_svg(code: str) -> str:
    """Scalable SVG of the bars only (the digits are printed by the label in HTML, so they never stretch)."""
    code = code.strip()
    if not code:
        return ""
    _, modules = barcode_modules(code)
    quiet = 10  # light margin left and right, in modules, needed by scanners
    rects, i = [], 0
    while i < len(modules):
        if modules[i] == "1":
            start = i
            while i < len(modules) and modules[i] == "1":
                i += 1
            rects.append(f'<rect x="{quiet + start}" y="0" width="{i - start}" height="50"/>')
        else:
            i += 1
    width = len(modules) + 2 * quiet
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 50" preserveAspectRatio="none" '
            f'shape-rendering="crispEdges" class="barcode-svg" role="img" aria-label="{escape(code)}">'
            f'<g fill="#000">{"".join(rects)}</g></svg>')
