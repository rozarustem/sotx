"""Excel (.xlsx) import / export helpers shared by every section.

Export: build a workbook from (title, headers, rows) sheets and return it as a download; a copy is kept
in object storage (Amazon S3 in the cloud). Import: read the first sheet into dicts keyed by header.
"""
import io
import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .errors import BusinessError

logger = logging.getLogger(__name__)

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
HEADER_FILL = PatternFill("solid", fgColor="14506A")


@dataclass
class Sheet:
    title: str
    headers: Sequence[str]
    rows: Iterable[Sequence] = field(default_factory=list)
    widths: Sequence[int] = ()


def _cell(value):
    if isinstance(value, Decimal):
        return float(value) if value != value.to_integral() else int(value)
    if isinstance(value, datetime):
        local = timezone.localtime(value) if timezone.is_aware(value) else value
        return local.replace(tzinfo=None, microsecond=0)
    return value


def workbook_bytes(sheets: Sequence[Sheet]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for sheet in sheets:
        ws = book.create_sheet(sheet.title[:31])
        ws.append(list(sheet.headers))
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = HEADER_FILL
            cell.alignment = Alignment(vertical="center")
        for row in sheet.rows:
            ws.append([_cell(v) for v in row])
            for cell in ws[ws.max_row]:  # readable dates instead of Excel serials / microseconds
                if isinstance(cell.value, datetime):
                    cell.number_format = "DD.MM.YYYY HH:MM"
                elif isinstance(cell.value, date):
                    cell.number_format = "DD.MM.YYYY"
        for index, header in enumerate(sheet.headers, start=1):
            width = sheet.widths[index - 1] if index - 1 < len(sheet.widths) else max(12, len(str(header)) + 4)
            ws.column_dimensions[get_column_letter(index)].width = width
        ws.freeze_panes = "A2"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def xlsx_response(filename: str, sheets: Sequence[Sheet], *, org_id: int | None = None) -> HttpResponse:
    content = workbook_bytes(sheets)
    if org_id is not None:  # keep a copy of every export in object storage (S3 in the cloud)
        try:
            default_storage.save(f"exports/org{org_id}/{timezone.now():%Y%m%d%H%M%S}_{filename}", ContentFile(content))
        except Exception:  # noqa: BLE001 - storage outage: the user still gets the file, the error goes to the log
            logger.exception("could not archive export %s for org %s", filename, org_id)
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def normalize(header) -> str:
    return str(header or "").strip().lower().replace("'", "").replace("ʻ", "").replace("’", "")


def read_rows(upload, aliases: dict[str, Sequence[str]]) -> list[dict]:
    """Read the first sheet. `aliases` maps a field name to accepted header spellings (any language).

    Returns one dict per non-empty row with `_row` = the Excel row number (for error messages).
    """
    if upload is None:
        raise BusinessError("excel_no_file")
    if upload.size > MAX_UPLOAD_BYTES:
        raise BusinessError("excel_too_big")
    try:
        book = load_workbook(upload, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - any parse failure means "not a valid xlsx"
        raise BusinessError("excel_bad_file") from exc
    ws = book.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = next(rows, None)
    if not header:
        raise BusinessError("excel_empty")
    lookup = {normalize(alias): name for name, names in aliases.items() for alias in (name, *names)}
    columns = {index: lookup[normalize(h)] for index, h in enumerate(header) if normalize(h) in lookup}
    if not columns:
        raise BusinessError("excel_no_columns")
    result = []
    for number, values in enumerate(rows, start=2):
        if number > MAX_ROWS + 1:
            raise BusinessError("excel_too_big")
        record = {name: values[index] for index, name in columns.items() if index < len(values)}
        if any(v not in (None, "") for v in record.values()):
            record["_row"] = number
            result.append(record)
    return result


def to_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)  # barcodes typed as numbers: 4870001000011.0 -> "4870001000011"
    return str(value).strip()


def to_decimal(value) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace(" ", "").replace(",", "."))
    except InvalidOperation:
        return None


def to_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = to_text(value)
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None
