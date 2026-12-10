"""FR-DATA-7 (4.4a plan section 4): the four ledger access paths exist and are used. Each query is planned
with
`enable_seqscan = off` over a table that holds a row, so a missing index shows as a sequential scan."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.ledger.types import EntryType
from tests.ledger.helpers import credit, make_participant

pytestmark = pytest.mark.django_db


def _plan(statement: str, params) -> str:
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL enable_seqscan = off")
        cursor.execute("EXPLAIN " + statement, params)
        return "\n".join(row[0] for row in cursor.fetchall())


def _definition(name: str) -> str:
    with connection.cursor() as cursor:
        cursor.execute("SELECT indexdef FROM pg_indexes WHERE indexname = %s", [name])
        row = cursor.fetchone()
    assert row is not None, name
    return row[0]


@pytest.mark.srs("FR-DATA-7")
def test_the_four_fr_data_7_paths_exist_and_are_used():
    """Mutation (expected, not yet run): dropping an index fails its definition or plan assertion."""
    a = make_participant()
    entry = credit(a, 10, EntryType.QUEST_REWARD)
    assert "(participant_id, seq)" in _definition("ledger_entry_seq_key")
    assert "(correlation_id)" in _definition("ledger_entry_correlation_idx")
    assert "(type, created_at)" in _definition("ledger_entry_type_created_idx")
    assert "(source_type, source_id)" in _definition("ledger_entry_source_idx")
    by_participant = _plan("SELECT id FROM ledger_ledgerentry WHERE participant_id = %s ORDER BY seq", [a.pk])
    assert "Seq Scan" not in by_participant
    row = ("SELECT correlation_id, created_at FROM ledger_ledgerentry WHERE id = %s",)
    with connection.cursor() as cursor:
        cursor.execute(row[0], [entry.id])
        correlation, created_at = cursor.fetchone()
    assert "ledger_entry_correlation_idx" in _plan(
        "SELECT id FROM ledger_ledgerentry WHERE correlation_id = %s", [correlation]
    )
    assert "ledger_entry_type_created_idx" in _plan(
        "SELECT id FROM ledger_ledgerentry WHERE type = %s AND created_at >= %s", ["QUEST_REWARD", created_at]
    )
    assert "ledger_entry_source_idx" in _plan(
        "SELECT id FROM ledger_ledgerentry WHERE source_type = %s AND source_id = %s",
        ["probe", entry.source_id],
    )
