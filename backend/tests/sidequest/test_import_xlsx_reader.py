# ruff: noqa: E501
# ruff: noqa: S101
"""The standard-library `.xlsx` reader (slice 4.8b; plan B.5, B.6; AT-SEC-06, AT-SEC-07, FR-SQ-28b): clean
files, tolerance of a hand-made file, and every hostile fixture refused with its own reason code."""

from __future__ import annotations

import io
import os
import zipfile
from decimal import Decimal

import pytest

from apps.sidequest.xlsx_reader import NO_VALUE, XlsxError, XlsxRefused, read_first_sheet
from tests.sidequest import xlsx_build as xb

BUDGET = 10 * 1024 * 1024


def read(data: bytes, *, max_rows: int = 500, budget: int = BUDGET):
    return read_first_sheet(io.BytesIO(data), max_rows=max_rows, max_uncompressed=budget)


def refused(data: bytes, code: str, **kw) -> None:
    with pytest.raises(XlsxRefused) as caught:
        read(data, **kw)
    assert caught.value.code == code


def test_a_clean_workbook_yields_its_rows_and_cells():
    sheet = read(xb.build([["a", 1, None, 2.5], [None, None], ["b", "x"]]))
    assert sheet.rows == [(1, {1: "a", 2: Decimal(1), 4: Decimal("2.5")}), (3, {1: "b", 2: "x"})]


def test_shared_strings_inline_strings_and_phonetic_runs():
    sst = (
        f'<?xml version="1.0"?><sst xmlns="{xb.NS}"><si><t>plain</t></si>'
        "<si><r><t>rich </t></r><r><t>text</t></r><rPh><t>IGNORED</t></rPh></si></sst>"
    )
    sheet_xml = (
        f'<?xml version="1.0"?><worksheet xmlns="{xb.NS}"><sheetData><row r="1">'
        '<c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
        '<c r="C1" t="inlineStr"><is><t>inline</t></is></c></row></sheetData></worksheet>'
    )
    sheet = read(xb.build([], replace={"xl/sharedStrings.xml": sst, "xl/worksheets/sheet1.xml": sheet_xml}))
    assert sheet.rows == [(1, {1: "plain", 2: "rich text", 3: "inline"})]


def test_a_formula_cell_yields_its_cached_value_or_the_missing_marker_and_is_never_evaluated():
    rows = [[("f", 42, "A2*2"), ("f", None, "SUM(A1:A9)"), ("f", "text", 'CONCAT("a","b")')]]
    sheet = read(xb.build(rows))
    assert sheet.rows == [(1, {1: Decimal(42), 2: NO_VALUE, 3: "text"})]


def test_booleans_and_error_cells_are_typed_not_coerced():
    xml = (
        f'<?xml version="1.0"?><worksheet xmlns="{xb.NS}"><sheetData><row r="1">'
        '<c r="A1" t="b"><v>1</v></c><c r="B1" t="e"><v>#N/A</v></c></row></sheetData></worksheet>'
    )
    sheet = read(xb.build([], replace={"xl/worksheets/sheet1.xml": xml}))
    assert sheet.rows == [(1, {1: True, 2: XlsxError("#N/A")})]


def test_date1904_is_reported_and_columns_come_from_the_cell_reference():
    sheet = read(xb.build([[None, None, "c"]], date1904=True))
    assert sheet.date1904 is True
    assert sheet.rows == [(1, {3: "c"})]


def test_the_workbook_relationship_may_use_an_absolute_target():
    data = xb.build(
        [["x"]], replace={"xl/_rels/workbook.xml.rels": xb.workbook_rels("/xl/worksheets/sheet1.xml")}
    )
    assert read(data).rows == [(1, {1: "x"})]


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"MZ\x90\x00" + b"\x00" * 200, "NOT_XLSX"),  # an executable (the polyglot has MZ first)
        (b"%PDF-1.7 not a workbook", "NOT_XLSX"),
        (b"a,b,c\n1,2,3\n", "NOT_XLSX"),  # CSV
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64, "NOT_XLSX"),  # an old .xls
        (b"PK\x03\x04 not really a zip", "NOT_XLSX"),
        (b"", "NOT_XLSX"),
    ],
)
def test_files_that_are_not_an_xlsx_are_refused_by_signature(data, code):
    refused(data, code)


def test_a_polyglot_with_the_executable_header_first_fails_the_signature_check():
    refused(b"MZ" + xb.build([["x"]]), "NOT_XLSX")


@pytest.mark.parametrize(
    ("part", "code"),
    [
        ("xl/vbaProject.bin", "MACRO"),
        ("xl/embeddings/oleObject1.bin", "EMBEDDED_OBJECT"),
        ("xl/activeX/activeX1.xml", "ACTIVEX"),
        ("xl/ACTIVEX/other.bin", "ACTIVEX"),
        ("xl/connections.xml", "CONNECTION"),
        ("xl/externalLinks/externalLink1.xml", "EXTERNAL_LINK"),
        ("xl/macrosheets/sheet1.xml", "MACRO"),
        ("xl/oleObject2.bin", "OLE_OBJECT"),
        ("xl/media/inner.zip", "NESTED_ARCHIVE"),
        ("xl/media/inner.xlsx", "NESTED_ARCHIVE"),
    ],
)
def test_refused_parts(part, code):
    refused(xb.build([["x"]], extra={part: b"<x/>"}), code)


def test_an_xlsm_content_type_is_refused():
    types = xb.CONTENT_TYPES.replace("spreadsheetml.sheet.main+xml", "ms-excel.sheet.macroEnabled.main+xml")
    refused(xb.build([["x"]], replace={"[Content_Types].xml": types}), "MACRO")


@pytest.mark.parametrize(
    "rels",
    [
        f'<Relationships xmlns="{xb.PKG_REL}"><Relationship Id="r9" Type="{xb.REL_NS}/hyperlink" '
        'Target="http://example.invalid/x" TargetMode="External"/></Relationships>',
        f'<Relationships xmlns="{xb.PKG_REL}"><Relationship Id="r9" Type="{xb.REL_NS}/oleObject" '
        'Target="a.bin"/></Relationships>',
        f'<Relationships xmlns="{xb.PKG_REL}"><Relationship Id="r9" Type="{xb.REL_NS}/package" '
        'Target="a.bin"/></Relationships>',
    ],
)
def test_external_and_object_relationships_are_refused(rels):
    refused(xb.build([["x"]], extra={"xl/worksheets/_rels/sheet1.xml.rels": rels}), "EXTERNAL_RELATIONSHIP")


@pytest.mark.parametrize(
    "part",
    ["xl/sharedStrings.xml", "xl/worksheets/sheet1.xml", "[Content_Types].xml", "xl/_rels/workbook.xml.rels"],
)
@pytest.mark.parametrize(
    "marker", ["<!DOCTYPE foo [<!ENTITY a 'b'>]>", "<!doctype x>", "<!ENTITY lol 'lol'>"]
)
def test_a_dtd_or_an_entity_in_any_xml_part_is_refused_before_parsing(part, marker):
    original = {
        "xl/sharedStrings.xml": xb.shared_strings_xml(["a"]),
        "xl/worksheets/sheet1.xml": xb.sheet_xml([["a"]]),
        "[Content_Types].xml": xb.CONTENT_TYPES,
        "xl/_rels/workbook.xml.rels": xb.workbook_rels(),
    }[part]
    hostile = original.replace("?>", f"?>{marker}", 1)
    refused(
        xb.build(
            [["a"]],
            replace={part: hostile},
            extra={"xl/sharedStrings.xml": xb.shared_strings_xml(["a"])}
            if part != "xl/sharedStrings.xml"
            else {part: hostile},
        ),
        "DTD_OR_ENTITY",
    )


def test_a_billion_laughs_sheet_is_refused_without_being_expanded():
    laughs = (
        '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>'
        f'<worksheet xmlns="{xb.NS}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>&lol2;</t></is></c>'
        "</row></sheetData></worksheet>"
    )
    refused(xb.build([], replace={"xl/worksheets/sheet1.xml": laughs}), "DTD_OR_ENTITY")


@pytest.mark.parametrize(
    "encoded",
    [
        "<?xml version='1.0'?><a/>".encode("utf-16"),
        "<?xml version='1.0'?><a/>".encode("utf-32"),
        b"<?xml version='1.0'?><a/>\x00",
    ],
)
def test_a_reencoded_or_nul_containing_part_is_refused(encoded):
    refused(xb.build([["a"]], replace={"xl/worksheets/sheet1.xml": encoded}), "BAD_ENCODING")


@pytest.mark.parametrize(
    "formula",
    ["cmd|' /C calc'!A0", 'DDE("cmd";"/C calc";"x")', "=msexcel|'x'!A1", "ddeauto|x!y", 'HYPERLINK("a")|b!c'],
)
def test_a_dde_formula_refuses_the_file(formula):
    refused(xb.build([[("f", "x", formula)]]), "DDE_FORMULA")


def test_an_ordinary_formula_is_kept_as_its_cached_value():
    assert read(xb.build([[("f", 7, "SUM(A1:A3)")]])).rows == [(1, {1: Decimal(7)})]


@pytest.mark.parametrize(
    "target", ["../../etc/passwd", "worksheets/../../evil.xml", "/docProps/app.xml", "sheet1.xml"]
)
def test_a_sheet_relationship_pointing_outside_the_worksheets_is_refused(target):
    refused(
        xb.build([["x"]], replace={"xl/_rels/workbook.xml.rels": xb.workbook_rels(target)}),
        "BAD_SHEET_TARGET",
    )


@pytest.mark.parametrize("name", ["../evil.xml", "/abs.xml", "xl/../../x.xml"])
def test_a_traversal_or_absolute_entry_name_is_refused(name):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("[Content_Types].xml", xb.CONTENT_TYPES)
        zf.writestr("xl/workbook.xml", xb.workbook_xml())
        zf.writestr(name, "<x/>")
    refused(out.getvalue(), "BAD_ENTRY_NAME")


@pytest.mark.skipif(os.sep != "/", reason="zipfile itself rewrites a backslash to a slash on Windows")
def test_a_backslash_in_an_entry_name_is_refused():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("[Content_Types].xml", xb.CONTENT_TYPES)
        zf.writestr("xl/workbook.xml", xb.workbook_xml())
        zf.writestr("a_b.xml", "<x/>")
    refused(out.getvalue().replace(b"a_b.xml", b"a" + bytes([92]) + b"b.xml"), "BAD_ENTRY_NAME")


def test_a_duplicate_entry_name_is_refused():
    refused(xb.duplicate_entry(), "DUPLICATE_ENTRY")


def test_an_encrypted_entry_is_refused():
    data = xb.encrypted_entry(xb.build([["x"]]), "xl/worksheets/sheet1.xml")
    refused(data, "ENCRYPTED_ENTRY")


def test_too_many_entries_are_refused():
    extra = {f"docProps/p{i}.xml": "<x/>" for i in range(101)}
    refused(xb.build([["x"]], extra=extra), "TOO_MANY_ENTRIES")


def test_a_missing_required_part_is_refused():
    refused(xb.build([["x"]], drop=["xl/workbook.xml"]), "MISSING_PART")


def test_a_case_mismatched_required_part_is_refused_cleanly():
    data = xb.build([["x"]], drop=["xl/workbook.xml"], extra={"XL/WORKBOOK.XML": xb.workbook_xml()})
    refused(data, "MISSING_PART")
    ct_upper = xb.build(
        [["x"]], drop=["[Content_Types].xml"], extra={"[content_types].xml": xb.CONTENT_TYPES}
    )
    refused(ct_upper, "MISSING_PART")


def test_a_crc_mismatch_is_a_refusal_and_never_a_500():
    refused(xb.corrupt_crc(xb.build([["x"]]), "xl/worksheets/sheet1.xml"), "BAD_ARCHIVE")


def test_a_truncated_stream_is_a_refusal():
    refused(xb.truncated(xb.build([["x"]] * 50)), "NOT_XLSX")


def test_a_decompression_bomb_stops_at_the_part_budget_by_counting_real_bytes():
    data = xb.bomb(size=50 * 1024 * 1024)
    assert len(data) < 200_000  # a few KB become 50 MB
    refused(data, "DECOMPRESSION_LIMIT")


def test_the_forged_header_fixture_cannot_hide_a_bomb_behind_a_small_declared_size():
    """The headers declare 1024 bytes for a part that inflates to 50 MB: the declared size is only a hint."""
    data = xb.forge_declared_size(xb.bomb(size=50 * 1024 * 1024), "xl/worksheets/sheet1.xml", 1024)
    with pytest.raises(XlsxRefused) as caught:
        read(data)
    assert caught.value.code in {
        "DECOMPRESSION_LIMIT",
        "BAD_ARCHIVE",
    }  # refused either way, never read in full


def test_a_huge_declared_size_for_a_tiny_part_is_accepted_when_the_real_bytes_fit():
    data = xb.forge_declared_size(xb.build([["x"]]), "xl/worksheets/sheet1.xml", 900 * 1024 * 1024)
    assert read(data).rows == [(1, {1: "x"})]


def test_a_total_over_the_budget_is_refused_even_when_every_part_is_small():
    parts = {f"xl/media/m{i}.bin": b"a" * (30 * 1024) for i in range(8)}
    refused(xb.build([["x"]], extra=parts), "DECOMPRESSION_LIMIT", budget=200 * 1024)


def test_a_ratio_above_the_limit_is_refused():
    parts = {"xl/media/zeros.bin": b"\x00" * (4 * 1024 * 1024)}
    refused(xb.build([["x"]], extra=parts), "COMPRESSION_RATIO")


def test_a_forged_compress_size_above_upload_size_still_hits_compression_ratio():
    from apps.sidequest.xlsx_reader import _read_part

    data = xb.build([["x"]], extra={"xl/media/zeros.bin": b"\x00" * (256 * 1024)})
    assert len(data) < 2500
    forged = xb.forge_compress_size(data, "xl/media/zeros.bin", 256 * 1024)
    with pytest.raises(XlsxRefused) as caught:
        read(forged)
    assert caught.value.code in {"BAD_ARCHIVE", "COMPRESSION_RATIO"}

    class FakeZip:
        def open(self, _info):
            return io.BytesIO(b"\x00" * (256 * 1024))

    info = zipfile.ZipInfo("xl/media/zeros.bin")
    info.compress_size = 256 * 1024
    state = {"total": 0, "total_limit": 10 * 1024 * 1024, "part_limit": 6 * 1024 * 1024, "upload_size": 1024}
    with pytest.raises(XlsxRefused) as part_caught:
        _read_part(FakeZip(), info, state, keep=False)
    assert part_caught.value.code == "COMPRESSION_RATIO"


def test_an_extreme_decimal_exponent_becomes_an_xlsx_error():
    xml = (
        f'<?xml version="1.0"?><worksheet xmlns="{xb.NS}"><sheetData><row r="1">'
        '<c r="A1"><v>1e100000000</v></c></row></sheetData></worksheet>'
    )
    sheet = read(xb.build([], replace={"xl/worksheets/sheet1.xml": xml}))
    assert sheet.rows == [(1, {1: XlsxError("#NUM!")})]


def test_more_rows_than_the_cap_refuses_the_file_and_never_truncates_it():
    data = xb.build([["h"]] + [[str(i)] for i in range(6)])
    refused(data, "FILE_TOO_LARGE", max_rows=5)
    assert len(read(data, max_rows=6).rows) == 7


def test_more_than_forty_columns_refuses_the_file():
    refused(xb.build([["x"] * 41]), "FILE_TOO_LARGE")


def test_an_invalid_xml_sheet_is_a_refusal():
    refused(
        xb.build([], replace={"xl/worksheets/sheet1.xml": "<worksheet><sheetData><row></worksheet>"}),
        "XML_INVALID",
    )


def test_a_bad_cell_reference_is_a_refusal():
    xml = (
        f'<?xml version="1.0"?><worksheet xmlns="{xb.NS}"><sheetData><row r="1">'
        '<c r="1A" t="inlineStr"><is><t>x</t></is></c></row></sheetData></worksheet>'
    )
    refused(xb.build([], replace={"xl/worksheets/sheet1.xml": xml}), "BAD_CELL_REF")


def test_an_oversized_shared_string_refuses_the_file():
    refused(
        xb.build([["a"]], extra={"xl/sharedStrings.xml": xb.shared_strings_xml(["x" * 5000])}),
        "FILE_TOO_LARGE",
    )
