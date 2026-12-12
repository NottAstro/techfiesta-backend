# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The CSV writer of the exports (RC-6, FR-ANL-22): the standard library only.

The same rules as the audit export: `QUOTE_ALL`, a UTF-8 byte-order mark, CRLF line ends, and EVERY cell,
headers included, through `audit.csv_export.safe_cell` (imported, not copied: one formula-injection rule for
the system)."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Sequence
from datetime import date, datetime

from apps.audit.csv_export import safe_cell


def _text(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def render(columns: Sequence[str], rows: Iterable[Sequence[object]]) -> bytes:
    buffer = io.StringIO()
    buffer.write("\ufeff")  # the byte-order mark, encoded with the rest: one buffer
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow([safe_cell(name) for name in columns])
    for row in rows:
        writer.writerow([safe_cell(_text(cell)) for cell in row])
    return buffer.getvalue().encode("utf-8")
