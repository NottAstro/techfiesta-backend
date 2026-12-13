# ruff: noqa: E501
# ruff: noqa: S101
"""TEST-ONLY builders for `.xlsx` fixtures (slice 4.8b): a clean workbook, and every hostile variant of plan
B.6. Built with the standard library only, as the reader under test is."""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from collections.abc import Iterable
from xml.sax.saxutils import escape

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.'
    'spreadsheetml.sheet.main+xml"/></Types>'
)
ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    f'<Relationships xmlns="{PKG_REL}"><Relationship Id="rId1" Type="{REL_NS}/officeDocument" '
    'Target="xl/workbook.xml"/></Relationships>'
)


def col_letters(index: int) -> str:
    out = ""
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def workbook_xml(date1904: bool = False) -> str:
    pr = '<workbookPr date1904="1"/>' if date1904 else ""
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{NS}" xmlns:r="{REL_NS}">{pr}'
        '<sheets><sheet name="Results" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )


def workbook_rels(target: str = "worksheets/sheet1.xml") -> str:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PKG_REL}">'
        f'<Relationship Id="rId1" Type="{REL_NS}/worksheet" Target="{target}"/></Relationships>'
    )


def sheet_xml(
    rows: Iterable[Iterable[object]], *, shared: list[str] | None = None, inline: bool = True
) -> str:
    """`rows` of cell values: str (inline or shared), int/float/Decimal (number), None (empty), ('f', cached,
    formula) for a formula cell (cached None = no cached value), bool."""
    parts = [f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{NS}"><sheetData>']
    for number, row in enumerate(rows, start=1):
        parts.append(f'<row r="{number}">')
        for column, value in enumerate(row, start=1):
            ref = f"{col_letters(column)}{number}"
            if value is None:
                continue
            if isinstance(value, tuple) and value[0] == "f":
                _, cached, formula = value
                v = "" if cached is None else f"<v>{escape(str(cached))}</v>"
                kind = ' t="str"' if isinstance(cached, str) else ""
                parts.append(f'<c r="{ref}"{kind}><f>{escape(formula)}</f>{v}</c>')
            elif isinstance(value, bool):
                parts.append(f'<c r="{ref}" t="b"><v>{int(value)}</v></c>')
            elif isinstance(value, int | float):
                parts.append(f'<c r="{ref}"><v>{value}</v></c>')
            elif shared is not None and not inline:
                if value not in shared:
                    shared.append(value)
                parts.append(f'<c r="{ref}" t="s"><v>{shared.index(value)}</v></c>')
            else:
                parts.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>')
        parts.append("</row>")
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def shared_strings_xml(strings: list[str]) -> str:
    items = "".join(f"<si><t>{escape(s)}</t></si>" for s in strings)
    return f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{NS}" count="{len(strings)}">{items}</sst>'


def build(
    rows: Iterable[Iterable[object]] | None = None,
    *,
    extra: dict[str, bytes | str] | None = None,
    replace: dict[str, bytes | str] | None = None,
    drop: Iterable[str] = (),
    use_shared: bool = False,
    date1904: bool = False,
    compression: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    """A workbook. `extra` adds parts, `replace` overrides a standard part, `drop` removes one."""
    shared: list[str] = []
    sheet = sheet_xml(rows or [], shared=shared, inline=not use_shared)
    parts: dict[str, bytes | str] = {
        "[Content_Types].xml": CONTENT_TYPES,
        "_rels/.rels": ROOT_RELS,
        "xl/workbook.xml": workbook_xml(date1904),
        "xl/_rels/workbook.xml.rels": workbook_rels(),
        "xl/worksheets/sheet1.xml": sheet,
    }
    if use_shared:
        parts["xl/sharedStrings.xml"] = shared_strings_xml(shared)
    parts.update(replace or {})
    parts.update(extra or {})
    for name in drop:
        parts.pop(name, None)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression) as zf:
        for name, data in parts.items():
            zf.writestr(name, data if isinstance(data, bytes) else data.encode("utf-8"))
    return out.getvalue()


# --- forged and malformed archives ----------------------------------------------------------------------------


def _rewrite_header_uint32(
    archive: bytes, name: str, local_offset: int, central_offset: int, value: int
) -> bytes:
    data = bytearray(archive)
    encoded = name.encode()
    for sig, val_off, name_off, len_off in (
        (b"PK\x03\x04", local_offset, 30, 26),
        (b"PK\x01\x02", central_offset, 46, 28),
    ):
        pos = 0
        while True:
            pos = data.find(sig, pos)
            if pos < 0:
                break
            name_len = struct.unpack_from("<H", data, pos + len_off)[0]
            if bytes(data[pos + name_off : pos + name_off + name_len]) == encoded:
                struct.pack_into("<I", data, pos + val_off, value)
            pos += 4
    return bytes(data)


def forge_declared_size(archive: bytes, name: str, declared: int) -> bytes:
    """Rewrite the declared uncompressed size of one part in BOTH its local and central headers."""
    return _rewrite_header_uint32(archive, name, 22, 24, declared)


def forge_compress_size(archive: bytes, name: str, compressed: int) -> bytes:
    """Rewrite the declared compressed size of one part in BOTH its local and central headers."""
    return _rewrite_header_uint32(archive, name, 18, 20, compressed)


def bomb(name: str = "xl/worksheets/sheet1.xml", size: int = 50 * 1024 * 1024) -> bytes:
    """A workbook whose first sheet inflates to `size` bytes of valid-looking XML from a few KB."""
    head = f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{NS}"><sheetData>'.encode()
    filler = b'<row r="1"></row>' * 1024
    body = bytearray(head)
    while len(body) < size:
        body += filler
    return build([], replace={name: bytes(body[:size])})


def corrupt_crc(archive: bytes, name: str) -> bytes:
    data = bytearray(archive)
    encoded = name.encode()
    for sig, crc_off, name_off, len_off in ((b"PK\x03\x04", 14, 30, 26), (b"PK\x01\x02", 16, 46, 28)):
        pos = 0
        while True:
            pos = data.find(sig, pos)
            if pos < 0:
                break
            name_len = struct.unpack_from("<H", data, pos + len_off)[0]
            if bytes(data[pos + name_off : pos + name_off + name_len]) == encoded:
                crc = struct.unpack_from("<I", data, pos + crc_off)[0]
                struct.pack_into("<I", data, pos + crc_off, crc ^ 0xFFFFFFFF)
            pos += 4
    return bytes(data)


def truncated(archive: bytes) -> bytes:
    return archive[: len(archive) // 2]


def duplicate_entry(name: str = "xl/workbook.xml") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for part, data in (
            ("[Content_Types].xml", CONTENT_TYPES),
            ("xl/workbook.xml", workbook_xml()),
            ("xl/_rels/workbook.xml.rels", workbook_rels()),
            ("xl/worksheets/sheet1.xml", sheet_xml([])),
        ):
            zf.writestr(part, data)
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            zf.writestr(name, workbook_xml())
    return out.getvalue()


def encrypted_entry(archive: bytes, name: str) -> bytes:
    """Set the 'encrypted' flag bit on one part's headers (the reader refuses it before reading)."""
    data = bytearray(archive)
    encoded = name.encode()
    for sig, flag_off, name_off, len_off in ((b"PK\x03\x04", 6, 30, 26), (b"PK\x01\x02", 8, 46, 28)):
        pos = 0
        while True:
            pos = data.find(sig, pos)
            if pos < 0:
                break
            name_len = struct.unpack_from("<H", data, pos + len_off)[0]
            if bytes(data[pos + name_off : pos + name_off + name_len]) == encoded:
                flags = struct.unpack_from("<H", data, pos + flag_off)[0]
                struct.pack_into("<H", data, pos + flag_off, flags | 1)
            pos += 4
    return bytes(data)


def raw_deflate_zip(name: str, content: bytes) -> bytes:
    """Used to check the chunked reader against a stream the stdlib writer would also make."""
    co = zlib.compressobj(wbits=-15)
    return co.compress(content) + co.flush()


# --- the result file the importer reads -----------------------------------------------------------------------

HEADER = [
    "External Handle",
    "Unique User ID",
    "SAP ID",
    "Participant Name",
    "Event ID",
    "Festival Day",
    "Attempt Number",
    "Difficulty Level",
    "Accuracy",
    "Time Taken",
    "Terminal ID",
    "Score",
    "Typing Speed",
    "Error Count",
    "Result ID",
]


def result_row(
    handle: str,
    uid: str,
    *,
    sap: str | None = None,
    name: str = "A Name",
    event: str = "",
    day: int | str = 1,
    number: int | str | None = 1,
    tier: str = "EASY",
    accuracy: object = 97.5,
    time_taken: object = 61.25,
    terminal: str | None = None,
    score: object = None,
    speed: object = None,
    errors: object = None,
    result_id: str | None = None,
) -> list[object]:
    return [
        handle, uid, sap, name, event, day, number, tier, accuracy, time_taken, terminal, score, speed,
        errors, result_id,
    ]  # fmt: skip


def result_file(rows: list[list[object]], *, header: list[str] | None = None, **kw) -> bytes:
    return build([header or HEADER, *rows], **kw)
