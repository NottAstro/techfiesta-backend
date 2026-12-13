"""A standard-library `.xlsx` reader for the result import (slice 4.8b; plan B.5; FR-SEC-1, AT-SEC-06, 07;
decision SB-4: no new dependency).

It does one thing: the cached cell values of the FIRST worksheet of a workbook, after refusing every file that
could carry code, links, objects, entity attacks or a decompression bomb. Nothing is ever evaluated: a formula
cell yields its cached value, or the `NO_VALUE` marker when it has none.

What stands in for `defusedxml`: every XML part is scanned, as bytes, BEFORE it is parsed, and the file is
refused when a part contains `<!DOCTYPE` or `<!ENTITY`, begins with a UTF-16 or UTF-32 byte-order mark, or
contains a NUL byte (a re-encoded part would hide the markers from a byte scan). With no DTD there is nothing
for the parser to expand, so no entity attack (billion laughs, external entities) can run.

What stands in for trusting the zip header: `ZipInfo.file_size` is attacker controlled, so it is only a
hint. Every part is read through `ZipFile.open` in 64 KB chunks with a running count of the bytes actually
produced; the total and per-part budgets stop the read.

A refusal is an `XlsxRefused` with one reason code. The caller (the import) keeps NOTHING of a refused file.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import IO
from xml.etree import ElementTree as ET

CHUNK = 64 * 1024
MAX_ENTRIES = 100
MAX_COLUMNS = 40
MAX_SHARED_STRINGS = 50_000
MAX_STRING_CHARS = 4096
MAX_ROW_NUMBER = 1_048_576
MAX_DECIMAL_EXPONENT = 30
RATIO_LIMIT = 100
RATIO_FLOOR = 32 * 1024  # a part smaller than this cannot harm: the ratio is not judged
ZIP_SIGNATURE = b"PK\x03\x04"
MAIN_NS = (
    "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "http://purl.oclc.org/ooxml/spreadsheetml/main",
)

NESTED_ARCHIVE_SUFFIXES = (
    ".zip", ".jar", ".rar", ".7z", ".gz", ".tgz", ".tar", ".bz2", ".xz", ".cab", ".xlsx", ".xlsm", ".xlsb",
    ".docx", ".docm", ".pptx", ".pptm",
)  # fmt: skip
BAD_RELATIONSHIP_SUFFIXES = ("/oleobject", "/package", "/externallink", "/connections", "/vbaproject")
SHEET_TARGET = re.compile(r"^xl/worksheets/[^/]+\.xml\Z")
DTD_MARKER = re.compile(rb"<!\s*(doctype|entity)", re.IGNORECASE)
UTF16_32_BOMS = (b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")
DDE_START = re.compile(r"^[\s=+\-@]*(dde|ddeauto|cmd|msexcel)", re.IGNORECASE)
DDE_PIPE_BANG = re.compile(r"\|.*!", re.DOTALL)
CELL_REF = re.compile(r"^([A-Z]{1,3})([0-9]{1,7})\Z")


class XlsxRefused(Exception):
    """The file is refused. `code` is the reason (a constant string, never file content)."""

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


class _NoValue:
    """A formula cell with no cached value: 'missing', which is a row problem (plan B.5 3)."""

    def __repr__(self) -> str:
        return "NO_VALUE"


NO_VALUE = _NoValue()


@dataclass(frozen=True)
class XlsxError:
    """A cell that holds a spreadsheet error such as `#N/A`."""

    text: str


@dataclass
class Sheet:
    rows: list[tuple[int, dict[int, object]]]  # (sheet row number, {1-based column: value}), non-empty rows
    date1904: bool


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _main(tag: str) -> bool:
    return not tag.startswith("{") or tag[1:].split("}", 1)[0] in MAIN_NS


def column_index(letters: str) -> int:
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch) - 64)
    return index


# --- the container ------------------------------------------------------------------------------------------


def _check_names(infos: list[zipfile.ZipInfo]) -> None:
    if len(infos) > MAX_ENTRIES:
        raise XlsxRefused("TOO_MANY_ENTRIES")
    exact: set[str] = set()
    lowered_seen: set[str] = set()
    for info in infos:
        name = info.filename
        lowered = name.lower()
        if name in exact or lowered in lowered_seen:
            raise XlsxRefused("DUPLICATE_ENTRY")
        exact.add(name)
        lowered_seen.add(lowered)
        if "\x00" in name or "\\" in name or name.startswith("/") or ".." in name.split("/"):
            raise XlsxRefused("BAD_ENTRY_NAME")
        if info.flag_bits & 0x1:
            raise XlsxRefused("ENCRYPTED_ENTRY")
        if lowered.endswith(NESTED_ARCHIVE_SUFFIXES):
            raise XlsxRefused("NESTED_ARCHIVE")
        if lowered == "xl/vbaproject.bin" or "vbaproject" in lowered:
            raise XlsxRefused("MACRO")
        if lowered.startswith("xl/embeddings/"):
            raise XlsxRefused("EMBEDDED_OBJECT")
        if "activex" in lowered:
            raise XlsxRefused("ACTIVEX")
        if lowered == "xl/connections.xml":
            raise XlsxRefused("CONNECTION")
        if lowered.startswith("xl/externallinks/"):
            raise XlsxRefused("EXTERNAL_LINK")
        if "oleobject" in lowered:
            raise XlsxRefused("OLE_OBJECT")
        if lowered.startswith(("xl/macrosheets/", "xl/dialogsheets/")):
            raise XlsxRefused("MACRO")
    if "[Content_Types].xml" not in exact or "xl/workbook.xml" not in exact:
        raise XlsxRefused("MISSING_PART")


def _read_part(zf: zipfile.ZipFile, info: zipfile.ZipInfo, state: dict, *, keep: bool) -> bytes:
    """Read one part in chunks, counting the bytes ACTUALLY produced against the two budgets."""
    produced = 0
    chunks: list[bytes] = []
    try:
        with zf.open(info) as handle:
            while True:
                chunk = handle.read(CHUNK)
                if not chunk:
                    break
                produced += len(chunk)
                state["total"] += len(chunk)
                if produced > state["part_limit"] or state["total"] > state["total_limit"]:
                    raise XlsxRefused("DECOMPRESSION_LIMIT")
                if keep:
                    chunks.append(chunk)
    except XlsxRefused:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, OSError, ValueError):
        raise XlsxRefused("BAD_ARCHIVE") from None
    compressed = min(info.compress_size, state["upload_size"])
    if produced >= RATIO_FLOOR and produced / max(compressed, 1) > RATIO_LIMIT:
        raise XlsxRefused("COMPRESSION_RATIO")
    return b"".join(chunks)


def _scan_xml(name: str, data: bytes) -> None:
    if b"\x00" in data or data.startswith(UTF16_32_BOMS):
        raise XlsxRefused("BAD_ENCODING")
    if DTD_MARKER.search(data):
        raise XlsxRefused("DTD_OR_ENTITY")


def _check_relationships(data: bytes) -> None:
    try:
        root = ET.fromstring(data)  # noqa: S314  (no DTD: scanned above)
    except ET.ParseError:
        raise XlsxRefused("XML_INVALID") from None
    for element in root.iter():
        if _local(element.tag) != "Relationship":
            continue
        if element.get("TargetMode", "").lower() == "external":
            raise XlsxRefused("EXTERNAL_RELATIONSHIP")
        if element.get("Type", "").lower().endswith(BAD_RELATIONSHIP_SUFFIXES):
            raise XlsxRefused("EXTERNAL_RELATIONSHIP")


def _first_sheet_part(workbook: bytes, rels: bytes | None) -> tuple[str, bool]:
    try:
        root = ET.fromstring(workbook)  # noqa: S314
        rel_root = ET.fromstring(rels) if rels else None  # noqa: S314
    except ET.ParseError:
        raise XlsxRefused("XML_INVALID") from None
    date1904 = False
    rid = None
    for element in root.iter():
        local = _local(element.tag)
        if local == "workbookPr" and (element.get("date1904") or "").lower() in ("1", "true"):
            date1904 = True
        if local == "sheet" and rid is None:
            rid = next((v for k, v in element.attrib.items() if _local(k) == "id"), None)
    if rid is None or rel_root is None:
        raise XlsxRefused("BAD_SHEET_TARGET")
    target = None
    for element in rel_root.iter():
        if _local(element.tag) == "Relationship" and element.get("Id") == rid:
            target = element.get("Target")
    if not target:
        raise XlsxRefused("BAD_SHEET_TARGET")
    path = target[1:] if target.startswith("/") else posixpath.join("xl", target)
    path = posixpath.normpath(path)
    if not SHEET_TARGET.fullmatch(path):
        raise XlsxRefused("BAD_SHEET_TARGET")
    return path, date1904


# --- the cells ----------------------------------------------------------------------------------------------


def _shared_strings(data: bytes) -> list[str]:
    strings: list[str] = []
    in_phonetic = 0
    runs: list[str] = []
    try:
        for event, element in ET.iterparse(_bytes_io(data), events=("start", "end")):  # noqa: S314
            local = _local(element.tag)
            if event == "start":
                if local == "rPh":
                    in_phonetic += 1
                continue
            if local == "rPh":
                in_phonetic -= 1
                element.clear()
            elif local == "t" and not in_phonetic:
                runs.append(element.text or "")
            elif local == "si":
                text = "".join(runs)
                if len(text) > MAX_STRING_CHARS or len(strings) >= MAX_SHARED_STRINGS:
                    raise XlsxRefused("FILE_TOO_LARGE")
                strings.append(text)
                runs = []
                element.clear()
    except ET.ParseError:
        raise XlsxRefused("XML_INVALID") from None
    return strings


def _bytes_io(data: bytes) -> io.BytesIO:
    return io.BytesIO(data)


def _number(text: str | None) -> object:
    if text is None or text.strip() == "":
        return NO_VALUE
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        return XlsxError(text.strip()[:32])
    if not value.is_finite() or abs(value.adjusted()) > MAX_DECIMAL_EXPONENT:
        return XlsxError("#NUM!")
    return value


def _formula_refused(formula: str) -> bool:
    return bool(DDE_START.match(formula) or DDE_PIPE_BANG.search(formula))


def _read_cell(cell: ET.Element, strings: list[str]) -> object:
    kind = cell.get("t", "n")
    value_el = None
    inline_runs: list[str] = []
    formula = None
    for child in cell:
        local = _local(child.tag)
        if local == "v":
            value_el = child
        elif local == "f":
            formula = child.text or ""
        elif local == "is":
            # Read only the direct <t> and the <r><t> runs; phonetic runs sit under <rPh> and are ignored.
            for node in child:
                node_local = _local(node.tag)
                if node_local == "t":
                    inline_runs.append(node.text or "")
                elif node_local == "r":
                    inline_runs.extend((t.text or "") for t in node if _local(t.tag) == "t")
    if formula is not None and _formula_refused(formula):
        raise XlsxRefused("DDE_FORMULA")
    text = value_el.text if value_el is not None else None
    if kind == "inlineStr":
        return "".join(inline_runs)
    if value_el is None:
        return NO_VALUE if formula is not None else None
    if kind == "s":
        try:
            index = int((text or "").strip())
            return strings[index]
        except (ValueError, IndexError):
            return XlsxError("#REF!")
    if kind in ("str", "d"):
        return text or ""
    if kind == "b":
        return (text or "").strip() == "1"
    if kind == "e":
        return XlsxError((text or "#ERROR").strip()[:32])
    return _number(text)


def _sheet_rows(data: bytes, strings: list[str], max_rows: int) -> list[tuple[int, dict[int, object]]]:
    rows: list[tuple[int, dict[int, object]]] = []
    auto_row = 0
    try:
        for _event, element in ET.iterparse(_bytes_io(data), events=("end",)):  # noqa: S314
            if _local(element.tag) != "row":
                continue
            auto_row += 1
            raw_number = element.get("r")
            row_number = auto_row
            if raw_number is not None:
                if not raw_number.isdigit() or not 1 <= int(raw_number) <= MAX_ROW_NUMBER:
                    raise XlsxRefused("BAD_CELL_REF")
                row_number = int(raw_number)
                auto_row = row_number
            cells: dict[int, object] = {}
            next_column = 0
            for cell in element:
                if _local(cell.tag) != "c":
                    continue
                next_column += 1
                reference = cell.get("r")
                column = next_column
                if reference is not None:
                    match = CELL_REF.match(reference)
                    if match is None:
                        raise XlsxRefused("BAD_CELL_REF")
                    column = column_index(match.group(1))
                    next_column = column
                if column > MAX_COLUMNS or column < 1:
                    if _read_cell(cell, strings) in (None, "", NO_VALUE):
                        continue  # an empty styled cell far to the right is not data
                    raise XlsxRefused("FILE_TOO_LARGE")
                value = _read_cell(cell, strings)
                if value is None or (isinstance(value, str) and value.strip() == ""):
                    continue
                cells[column] = value
            element.clear()
            if cells:
                rows.append((row_number, cells))
                if len(rows) > max_rows + 1:  # the header row plus `max_rows` data rows
                    raise XlsxRefused("FILE_TOO_LARGE")
    except ET.ParseError:
        raise XlsxRefused("XML_INVALID") from None
    return rows


def read_first_sheet(
    stream: IO[bytes], *, max_rows: int, max_uncompressed: int, max_part: int | None = None
) -> Sheet:
    """Check the container and read the first worksheet. `stream` is seekable. Raises `XlsxRefused`."""
    stream.seek(0, io.SEEK_END)
    upload_size = stream.tell()
    stream.seek(0)
    if stream.read(4) != ZIP_SIGNATURE:
        raise XlsxRefused("NOT_XLSX")
    stream.seek(0)
    try:
        zf = zipfile.ZipFile(stream)  # noqa: SIM115
    except (zipfile.BadZipFile, OSError, ValueError, EOFError):
        raise XlsxRefused("NOT_XLSX") from None
    with zf:
        infos = zf.infolist()
        _check_names(infos)
        state = {
            "total": 0,
            "total_limit": max_uncompressed,
            "part_limit": max_part or (max_uncompressed * 6) // 10,
            "upload_size": upload_size,
        }
        parts: dict[str, bytes] = {}
        for info in infos:
            name = info.filename
            if name.endswith("/"):
                continue
            is_xml = name.lower().endswith((".xml", ".rels"))
            data = _read_part(zf, info, state, keep=is_xml)
            if is_xml:
                _scan_xml(name, data)
                if name.lower().endswith(".rels"):
                    _check_relationships(data)
                parts[name] = data
        content_types_bytes = parts.get("[Content_Types].xml")
        workbook_bytes = parts.get("xl/workbook.xml")
        if content_types_bytes is None or workbook_bytes is None:
            raise XlsxRefused("MISSING_PART")
        content_types = content_types_bytes.lower()
        if b"macroenabled" in content_types or b"vbaproject" in content_types:
            raise XlsxRefused("MACRO")
        sheet_name, date1904 = _first_sheet_part(workbook_bytes, parts.get("xl/_rels/workbook.xml.rels"))
        sheet = parts.get(sheet_name)
        if sheet is None:
            raise XlsxRefused("BAD_SHEET_TARGET")
        shared_bytes = parts.get("xl/sharedStrings.xml")
        strings = _shared_strings(shared_bytes) if shared_bytes is not None else []
        return Sheet(_sheet_rows(sheet, strings, max_rows), date1904)
