"""The replaceable result source (slice 4.8b; plan B.3; FR-SQ-3c, FR-SQ-35, AT-SQ-48).

A `ResultSource` turns whatever it reads into `RawRow`s, with the canonical field names of `columns`; every
step after it (matching, validation, routing, review) is the same whatever the source. `ExcelSource` reads a
`.xlsx` through the standard-library reader; `StubApiSource` (tests, and a future API pull) returns rows
from a list. A source also supplies the bytes to keep (`raw`): the uploaded file, or the stub's canonical
JSON.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field
from typing import IO, Protocol

from . import columns as col
from .models import SourceKind
from .xlsx_reader import XlsxRefused, read_first_sheet


@dataclass
class RawRow:
    row_number: int
    values: dict[str, object]


@dataclass
class SourceRead:
    rows: list[RawRow]
    milliseconds: bool = False  # the time column is in milliseconds
    date1904: bool = False
    missing: list[str] = field(default_factory=list)  # missing REQUIRED fields (FR-SQ-30b)
    ambiguous: str | None = None  # a field two columns map to


class ResultSource(Protocol):
    kind: str
    detected_type: str

    def raw(self) -> IO[bytes]:
        """The bytes to keep, positioned at the start."""

    def read(self, *, max_rows: int, max_uncompressed: int) -> SourceRead:
        """Read the rows. Raises `XlsxRefused` for a file the type checks refuse."""


class ExcelSource:
    kind = SourceKind.EXCEL
    detected_type = "xlsx"

    def __init__(self, stream: IO[bytes]) -> None:
        self._stream = stream

    def raw(self) -> IO[bytes]:
        self._stream.seek(0)
        return self._stream

    def read(self, *, max_rows: int, max_uncompressed: int) -> SourceRead:
        sheet = read_first_sheet(self._stream, max_rows=max_rows, max_uncompressed=max_uncompressed)
        if not sheet.rows:
            raise XlsxRefused("EMPTY_SHEET")
        (_, header), *data = sheet.rows
        try:
            mapping, milliseconds, missing = col.map_header(header)
        except col.HeaderError as clash:
            return SourceRead([], ambiguous=clash.field)
        rows = [
            RawRow(number, {name: cells[index] for name, index in mapping.items() if index in cells})
            for number, cells in data
        ]
        return SourceRead(rows, milliseconds, sheet.date1904, missing)


class StubApiSource:
    """Rows from a list of dicts keyed by canonical field names (AT-SQ-48). Its `raw` is the rows as JSON."""

    kind = SourceKind.API_STUB
    detected_type = "json"

    def __init__(self, rows: list[dict[str, object]]) -> None:
        self._rows = rows

    def raw(self) -> IO[bytes]:
        encoded = json.dumps(self._rows, sort_keys=True, default=str).encode("utf-8")
        return io.BytesIO(encoded)

    def read(self, *, max_rows: int, max_uncompressed: int) -> SourceRead:
        if len(self._rows) > max_rows:
            raise XlsxRefused("FILE_TOO_LARGE")
        present = {name for row in self._rows for name in row}
        missing = [name for name in col.REQUIRED if name not in present]
        rows = [RawRow(index + 2, dict(row)) for index, row in enumerate(self._rows)]
        return SourceRead(rows, False, False, missing)
