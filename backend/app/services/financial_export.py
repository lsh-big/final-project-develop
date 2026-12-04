"""실적과 업로드 검증 결과를 숫자와 문자 형식을 유지해 Excel로 작성한다."""

from collections.abc import Iterable
from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _value_cell(sheet, value, number_format: str | None):
    if isinstance(value, str):
        # 계정명·품목명 등은 Excel이 수식이나 오류 코드로 해석하지 않도록 문자로 저장한다.
        cell = WriteOnlyCell(sheet, value=ILLEGAL_CHARACTERS_RE.sub("", value))
        cell.data_type = "s"
        return cell
    if isinstance(value, datetime):
        number_format = "yyyy-mm-dd hh:mm"
    elif isinstance(value, (int, float)) and number_format is None:
        number_format = "#,##0" if value % 1 == 0 else "#,##0.00########"
    if number_format is None or value is None:
        return value
    cell = WriteOnlyCell(sheet, value=value)
    cell.number_format = number_format
    return cell


def financial_workbook(title: str, columns: list[tuple[str, str | None]], rows: Iterable[tuple], *,
                       column_widths: dict[str, int] | None = None) -> BytesIO:
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet(title)
    sheet.freeze_panes = "A2"
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(fill_type="solid", fgColor="3730A3")
    header = []
    for position, (label, _) in enumerate(columns, start=1):
        cell = WriteOnlyCell(sheet, value=label)
        cell.font = header_font
        cell.fill = header_fill
        header.append(cell)
        default_width = max(18, len(label) * 2 + 3)
        sheet.column_dimensions[get_column_letter(position)].width = (column_widths or {}).get(label, default_width)
    sheet.append(header)

    row_count = 1
    for values in rows:
        sheet.append([_value_cell(sheet, value, number_format) for value, (_, number_format) in zip(values, columns)])
        row_count += 1
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{row_count}"
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output
