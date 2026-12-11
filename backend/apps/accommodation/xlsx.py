"""A minimal Office Open XML workbook writer, standard library only (4.13b WX-3, WX-14).

No spreadsheet dependency: the warden export needs inline strings, numbers, dates, one bold style, a frozen
header row and an autofilter, which is a handful of fixed XML parts. No Django import, so the writer is a
pure function (`write_workbook`) and its tests need no database.

Safety (WX-14):
* The writer has no formula path: no `<f>` element is ever produced.
* Every text cell is an inline string (`t="inlineStr"`), so a spreadsheet never evaluates it. A text that
  starts with `=`, `+`, `-` or `@` also gets the `quotePrefix` style, so it stays text if a person edits the
  cell.
* Characters that XML 1.0 forbids are removed; `& < > "` are escaped.
* The zip entries are in a fixed order with a fixed timestamp, so one input gives one SHA-256.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from xml.sax.saxutils import escape

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CONTENT_TYPES_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

# Style indexes in `STYLES` (cellXfs order).
S_DEFAULT, S_HEADER, S_DATE, S_MONEY, S_QUOTE = 0, 1, 2, 3, 4

STYLES = (
    XML_HEADER + f'<styleSheet xmlns="{MAIN_NS}">'
    '<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd"/></numFmts>'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="5">'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="2" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" quotePrefix="1"/>'
    "</cellXfs>"
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    "</styleSheet>"
)

# XML 1.0 `Char`: tab, line feed, carriage return, and the ranges below. Anything else is dropped.
_ILLEGAL = re.compile("[^\u0009\u000a\u000d -퟿-�\U00010000-\U0010ffff]")
_FORMULA_START = ("=", "+", "-", "@")
_EXCEL_EPOCH = date(1899, 12, 30)
_SHEET_NAME_BAD = re.compile(r"[\[\]:*?/\\]")
_MAX_NAME = 31
_MAX_TEXT = 32_000  # Excel's cell limit is 32,767 characters

Cell = str | int | Decimal | date | None


@dataclass(frozen=True)
class Sheet:
    """One worksheet: `rows[0]` is the header when `header` is true (bold, frozen, autofiltered)."""

    name: str
    rows: Sequence[Sequence[Cell]]
    widths: Sequence[int] = ()
    header: bool = True


def clean(text: str) -> str:
    """Remove the characters XML 1.0 cannot carry, and fold a carriage return into a line feed."""
    return _ILLEGAL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))


def _text(text: str) -> str:
    return escape(clean(text)[:_MAX_TEXT], {'"': "&quot;"})


def column_letter(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _cell(ref: str, value: Cell, *, header: bool) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        raise TypeError("a boolean is not a cell value; write 'Yes' or 'No'")
    if isinstance(value, str):
        text = clean(value)
        style = S_HEADER if header else (S_QUOTE if text.startswith(_FORMULA_START) else S_DEFAULT)
        style_attr = f' s="{style}"' if style else ""
        return (
            f'<c r="{ref}" t="inlineStr"{style_attr}><is><t xml:space="preserve">{_text(text)}</t></is></c>'
        )
    if isinstance(value, datetime):
        raise TypeError("write a date, not a date-time")
    if isinstance(value, date):
        return f'<c r="{ref}" s="{S_DATE}"><v>{(value - _EXCEL_EPOCH).days}</v></c>'
    if isinstance(value, Decimal):
        return f'<c r="{ref}" s="{S_MONEY}"><v>{value:.2f}</v></c>'
    if isinstance(value, int):
        return f'<c r="{ref}"><v>{value}</v></c>'
    raise TypeError(f"unsupported cell value {type(value).__name__}")


def _sheet_xml(sheet: Sheet) -> str:
    width = max((len(row) for row in sheet.rows), default=1)
    rows_xml = []
    for r, row in enumerate(sheet.rows, start=1):
        cells = "".join(
            _cell(f"{column_letter(c)}{r}", value, header=sheet.header and r == 1)
            for c, value in enumerate(row)
        )
        rows_xml.append(f'<row r="{r}">{cells}</row>')
    pane = (
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>' if sheet.header else ""
    )
    cols = "".join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(sheet.widths, start=1)
    )
    last_row = max(len(sheet.rows), 1)
    autofilter = f'<autoFilter ref="A1:{column_letter(width - 1)}{last_row}"/>' if sheet.header else ""
    return (
        XML_HEADER
        + f'<worksheet xmlns="{MAIN_NS}"><sheetViews><sheetView workbookViewId="0">{pane}</sheetView>'
        '</sheetViews><sheetFormatPr defaultRowHeight="15"/>'
        + (f"<cols>{cols}</cols>" if cols else "")
        + f"<sheetData>{''.join(rows_xml)}</sheetData>{autofilter}</worksheet>"
    )


def _valid_name(name: str) -> str:
    if not name or len(name) > _MAX_NAME or _SHEET_NAME_BAD.search(name) or name.startswith("'"):
        raise ValueError(f"not a valid sheet name: {name!r}")
    return name


def _workbook_xml(sheets: Sequence[Sheet]) -> str:
    entries = "".join(
        f'<sheet name="{_text(_valid_name(s.name))}" sheetId="{i}" r:id="rId{i}"/>'
        for i, s in enumerate(sheets, start=1)
    )
    names = ""
    for index, sheet in enumerate(sheets):
        if sheet.header:  # the hidden defined name Excel keeps for an autofilter
            width = max((len(row) for row in sheet.rows), default=1)
            ref = f"'{sheet.name}'!$A$1:${column_letter(width - 1)}${max(len(sheet.rows), 1)}"
            names += (
                f'<definedName name="_xlnm._FilterDatabase" localSheetId="{index}" hidden="1">'
                f"{_text(ref)}</definedName>"
            )
    defined = f"<definedNames>{names}</definedNames>" if names else ""
    return (
        XML_HEADER + f'<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">'
        f'<bookViews><workbookView activeTab="0"/></bookViews><sheets>{entries}</sheets>{defined}</workbook>'
    )


def _workbook_rels(count: int) -> str:
    rels = "".join(
        f'<Relationship Id="rId{i}" Type="{REL_NS}/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, count + 1)
    )
    rels += f'<Relationship Id="rId{count + 1}" Type="{REL_NS}/styles" Target="styles.xml"/>'
    return XML_HEADER + f'<Relationships xmlns="{PKG_REL_NS}">{rels}</Relationships>'


def _content_types(count: int) -> str:
    sheets = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, count + 1)
    )
    return (
        XML_HEADER + f'<Types xmlns="{CONTENT_TYPES_NS}">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        f"{sheets}</Types>"
    )


def _root_rels() -> str:
    return (
        XML_HEADER + f'<Relationships xmlns="{PKG_REL_NS}">'
        f'<Relationship Id="rId1" Type="{REL_NS}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
    )


def write_workbook(sheets: Sequence[Sheet], *, timestamp: datetime) -> bytes:
    """The bytes of an .xlsx workbook. `timestamp` stamps every zip entry (so one snapshot is one hash)."""
    if not sheets:
        raise ValueError("a workbook needs at least one sheet")
    stamp = (max(timestamp.year, 1980), timestamp.month, timestamp.day)
    stamp += (timestamp.hour, timestamp.minute, timestamp.second - timestamp.second % 2)
    parts: list[tuple[str, str]] = [
        ("[Content_Types].xml", _content_types(len(sheets))),
        ("_rels/.rels", _root_rels()),
        ("xl/workbook.xml", _workbook_xml(sheets)),
        ("xl/_rels/workbook.xml.rels", _workbook_rels(len(sheets))),
        ("xl/styles.xml", STYLES),
        *((f"xl/worksheets/sheet{i}.xml", _sheet_xml(s)) for i, s in enumerate(sheets, start=1)),
    ]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, xml in parts:
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, xml.encode("utf-8"))
    return buffer.getvalue()
