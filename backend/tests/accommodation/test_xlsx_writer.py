# ruff: noqa: S314  (the test reads workbooks this code just wrote)
"""The standard-library workbook writer (4.13b WX-3, WX-14). Pure: no database."""

from __future__ import annotations

import hashlib
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime
from decimal import Decimal

import pytest

from apps.accommodation import xlsx
from apps.accommodation.xlsx import Sheet, write_workbook

STAMP = datetime(2027, 2, 10, 9, 30, 0)


def _book(rows, **kw) -> bytes:
    return write_workbook([Sheet("Data", rows, **kw)], timestamp=STAMP)


def _parts(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        return {n: z.read(n) for n in z.namelist()}


@pytest.mark.srs("FR-ACM-20", scope="infrastructure")
def test_the_required_parts_exist_and_every_part_is_well_formed_xml():
    parts = _parts(_book([["A", "B"], ["x", 1]]))
    assert list(parts) == [
        "[Content_Types].xml",
        "_rels/.rels",
        "xl/workbook.xml",
        "xl/_rels/workbook.xml.rels",
        "xl/styles.xml",
        "xl/worksheets/sheet1.xml",
    ]
    for body in parts.values():
        ET.fromstring(body)
    assert b"worksheet+xml" in parts["[Content_Types].xml"]


@pytest.mark.srs("FR-ACM-22", scope="infrastructure")
def test_the_header_is_frozen_and_autofiltered_over_every_column():
    sheet = _parts(_book([["A", "B", "C"], [1, 2, 3], [4, 5, 6]]))["xl/worksheets/sheet1.xml"].decode()
    assert 'state="frozen"' in sheet and 'ySplit="1"' in sheet
    assert '<autoFilter ref="A1:C3"/>' in sheet


def test_there_is_no_formula_path_and_text_is_always_an_inline_string():
    rows = [["h"], ["=1+1"], ["+91 9876543210"], ["-x"], ["@x"], ["plain"]]
    parts = _parts(_book(rows))
    assert not any(re.search(rb"<f[ >/]", body) for body in parts.values())
    sheet = parts["xl/worksheets/sheet1.xml"].decode()
    assert sheet.count('t="inlineStr"') == 6
    for risky in ("=1+1", "+91 9876543210", "-x", "@x"):
        cell = sheet.split(risky)[0].rsplit("<c ", 1)[1]
        assert f's="{xlsx.S_QUOTE}"' in cell, risky
    plain = sheet.split("plain")[0].rsplit("<c ", 1)[1]
    assert "s=" not in plain


def test_illegal_xml_characters_are_removed_and_markup_round_trips():
    nasty = 'a\x00b\x0bc\ufffe & < > " d\r\ne'
    parts = _parts(_book([["h"], [nasty]]))
    root = ET.fromstring(parts["xl/worksheets/sheet1.xml"])
    texts = ["".join(t.itertext()) for t in root.iter(f"{{{xlsx.MAIN_NS}}}is")]
    assert texts[1] == 'abc & < > " d\ne'


def test_numbers_dates_and_money_are_numeric_cells_with_their_styles():
    sheet = _parts(_book([["h"], [date(2027, 2, 10)], [Decimal("1500")], [7], [None], [""]]))[
        "xl/worksheets/sheet1.xml"
    ].decode()
    expected = (date(2027, 2, 10) - date(1899, 12, 30)).days
    assert f'<c r="A2" s="{xlsx.S_DATE}"><v>{expected}</v></c>' in sheet
    assert f'<c r="A3" s="{xlsx.S_MONEY}"><v>1500.00</v></c>' in sheet
    assert '<c r="A4"><v>7</v></c>' in sheet
    assert 'r="A5"' not in sheet and 'r="A6"' not in sheet


def test_a_boolean_or_a_datetime_is_refused_not_guessed():
    with pytest.raises(TypeError):
        _book([["h"], [True]])
    with pytest.raises(TypeError):
        _book([["h"], [datetime(2027, 1, 1)]])


def test_one_input_gives_one_hash_and_a_bad_sheet_name_is_refused():
    rows = [["h"], ["x"]]
    assert hashlib.sha256(_book(rows)).hexdigest() == hashlib.sha256(_book(rows)).hexdigest()
    for bad in ("", "a" * 32, "a/b", "a[b"):
        with pytest.raises(ValueError):
            write_workbook([Sheet(bad, rows)], timestamp=STAMP)


def test_a_large_sheet_builds_within_a_time_bound():
    import time

    rows = [["a", "b", "c"]] + [[f"name {i}", i, Decimal(i)] for i in range(100_000)]
    started = time.monotonic()
    _book(rows)
    assert time.monotonic() - started < 30


def test_column_letters():
    assert [xlsx.column_letter(i) for i in (0, 25, 26, 27, 701, 702)] == ["A", "Z", "AA", "AB", "ZZ", "AAA"]
