"""CSV export of audit rows (FR-AUD-4; Task 13, C-14).

Every cell, headers included, is neutralised against spreadsheet formula injection: leading whitespace and
invisible format characters (Unicode category Cf, e.g. U+200B, U+FEFF) are skipped, the first significant
character is NFKC-normalised (so full-width and small-form variants count), and a cell whose first character
is then `= + - @`, TAB, CR or LF gets a leading `'`.
Every field is quoted; the file is UTF-8 with a byte-order mark so spreadsheet tools read it correctly.
"""

from __future__ import annotations

import csv
import io
import json
import unicodedata
from collections.abc import Iterable

from .models import AuditLog
from .serializers import stamp

BOM = b"\xef\xbb\xbf"
TRIGGERS = frozenset("=+-@\t\r\n")
COLUMNS = (
    "audit_id", "created_at", "actor_id", "actor_role", "actor_permission", "participant_id",
    "participant_unique_user_id", "event_ref", "target_type", "target_id", "terminal_ref", "action", "module",
    "reason", "previous_status", "new_status", "correlation_id", "source_address", "metadata",
)  # fmt: skip


def safe_cell(value: object) -> str:
    text = "" if value is None else str(value)
    for char in text:
        if char in TRIGGERS or unicodedata.normalize("NFKC", char)[:1] in TRIGGERS:
            return "'" + text
        if not (char.isspace() or unicodedata.category(char) == "Cf"):
            break
    return text


def _cells(row: AuditLog) -> list[object]:
    return [
        row.audit_id, stamp(row), row.actor_id, row.actor_role, row.actor_permission, row.participant_id,
        row.participant.unique_user_id if row.participant_id else "", row.event_ref, row.target_type,
        row.target_id, row.terminal_ref, row.action, row.module, row.reason, row.previous_status,
        row.new_status, row.correlation_id, row.source_address,
        json.dumps(row.metadata, sort_keys=True, ensure_ascii=False),
    ]  # fmt: skip


def render(rows: Iterable[AuditLog]) -> bytes:
    buffer = io.StringIO()
    buffer.write("\ufeff")  # the byte-order mark, encoded with the rest: one buffer, no concatenated copy
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow([safe_cell(name) for name in COLUMNS])
    for row in rows:
        writer.writerow([safe_cell(cell) for cell in _cells(row)])
    return buffer.getvalue().encode("utf-8")
