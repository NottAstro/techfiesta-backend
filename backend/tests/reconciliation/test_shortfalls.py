# ruff: noqa: E501  (long SQL text and test data)
"""The shortfall report (FR-ANL-19, FR-LDG-18; T-5): a clamped REVERSAL and TOPUP_REVERSAL are listed with the
reversed entry's reference, through the index that keeps the report off a full ledger scan."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.accounts.models import Role
from apps.ledger.types import EntryType
from apps.reconciliation import shortfalls
from tests.ledger.helpers import Actor, cid, credit, make_participant, make_staff, posting, src

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture
def manager():
    return Actor.staff(make_staff().pk, roles={Role.COIN_MANAGER})


def clamp(manager, kind: EntryType, *, amount: int = 100, spent: int = 70):
    """A reversal of `amount` coins when only `amount - spent` is left: clamped, the rest a shortfall."""
    who = make_participant()
    original = credit(who, amount)
    with posting([who]) as session:
        session.debit(
            participant=who.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=spent,
            source=src(),
            correlation_id=cid(),
        )
    with posting([who], manager) as session:
        entry = session.reverse(entry_id=original.id, correlation_id=cid(), reason="Refunded", type=kind)
    return who, original, entry


@pytest.mark.srs("FR-ANL-19", "FR-LDG-18", scope="infrastructure")
def test_a_clamped_reversal_and_a_clamped_top_up_reversal_are_listed_with_the_reversed_ref(manager):
    who, original, reversal = clamp(manager, EntryType.REVERSAL)
    other, topup, top_reversal = clamp(manager, EntryType.TOPUP_REVERSAL, amount=50, spent=20)
    assert reversal.shortfall == 70 and top_reversal.shortfall == 20
    rows, cursor = shortfalls.page()
    assert cursor is None
    by_entry = {row["entry"]: row for row in rows}
    assert set(by_entry) == {reversal.ref, top_reversal.ref}
    assert by_entry[reversal.ref] == {
        "entry": reversal.ref,
        "type": "REVERSAL",
        "participant": who.unique_user_id,
        "amount": 100,
        "shortfall": 70,
        "reversed_entry": original.ref,
        "created_at": by_entry[reversal.ref]["created_at"],
        "subject_key": f"SHORTFALL:{reversal.ref}",
    }
    assert (
        by_entry[top_reversal.ref]["type"] == "TOPUP_REVERSAL"
        and by_entry[top_reversal.ref]["reversed_entry"] == topup.ref
    )
    assert shortfalls.total() == (2, 90)
    assert set(shortfalls.all_refs()) == {reversal.ref, top_reversal.ref}
    _ = other


def test_a_reversal_with_nothing_unrecovered_is_not_listed(manager):
    who = make_participant()
    original = credit(who, 100)
    with posting([who], manager) as session:
        session.reverse(
            entry_id=original.id, correlation_id=cid(), reason="Entered in error", type=EntryType.REVERSAL
        )
    assert shortfalls.page() == ([], None) and shortfalls.total() == (0, 0)


def test_the_page_is_a_stable_keyset_in_creation_order(manager):
    made = [clamp(manager, EntryType.REVERSAL, amount=10 + n, spent=5)[2].ref for n in range(5)]
    first, cursor = shortfalls.page(limit=2)
    assert [r["entry"] for r in first] == made[:2] and cursor == made[1]
    second, cursor = shortfalls.page(after=cursor, limit=2)
    assert [r["entry"] for r in second] == made[2:4] and cursor == made[3]
    third, cursor = shortfalls.page(after=cursor, limit=2)
    assert [r["entry"] for r in third] == made[4:] and cursor is None
    assert shortfalls.page(after="TX-ZZZZZZZZ") == ([], None)


@pytest.mark.srs("FR-ANL-19", scope="infrastructure")
def test_the_report_reads_through_the_partial_index_not_a_scan_of_the_ledger(manager):
    clamp(manager, EntryType.REVERSAL)
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL enable_seqscan = off")
        cursor.execute(
            "EXPLAIN SELECT e.id FROM ledger_ledgerentry e WHERE e.shortfall > 0 ORDER BY e.created_at, e.id LIMIT 101"
        )
        plan = "\n".join(row[0] for row in cursor.fetchall())
    assert "ledger_entry_shortfall_idx" in plan
