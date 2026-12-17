"""AT-PAY-09 / FR-LDG-8 (held, review M-7): a posting is atomic with its audit row, at the engine.

A failure forced after the entry insert, after the hold row, after the balance update, or in the insert leaves
the hold ACTIVE, with no entry, no audit row and the balance unchanged. 'One transaction' with the
business event
that caused the entry is each consumer slice's to re-prove (4.6b onward), so the AT stays held at Partial."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from apps.audit.models import AuditLog
from apps.ledger import engine, locks
from apps.ledger.errors import LedgerMisuse
from apps.ledger.models import Hold, LedgerEntry
from apps.ledger.types import EntryType, HoldKind
from tests.ledger.helpers import Actor, cid, credit, hold, make_participant, posting, src, state_of

pytestmark = pytest.mark.django_db


class Boom(Exception):
    pass


def _snapshot(participant, hold_id):
    return (
        state_of(participant),
        LedgerEntry.objects.filter(participant=participant).count(),
        AuditLog.objects.filter(action="coins.entry_written").count(),
        Hold.objects.get(pk=hold_id).state,
    )


@pytest.mark.srs("AT-PAY-09", "FR-LDG-8", scope="infrastructure")
@pytest.mark.parametrize("point", ["entry_inserted", "hold_written", "balance_updated"])
def test_engine_atomicity_a_failure_after_the_insert_leaves_the_hold_active_and_writes_nothing(
    monkeypatch, point
):
    """Mutation (expected, not yet run): committing the entry outside the caller's block leaves a RELEASED
    entry behind, so the snapshot differs."""
    a = make_participant()
    credit(a, 100)
    placed = hold(a, 40, HoldKind.REDEMPTION)
    before = _snapshot(a, placed.id)

    def fail(name):
        if name == point:
            raise Boom

    monkeypatch.setattr(engine, "fault_point", fail)
    with pytest.raises(Boom), posting([a]) as session:
        session.release(hold_id=placed.id, correlation_id=cid())
    assert _snapshot(a, placed.id) == before
    assert before[3] == "ACTIVE"


@pytest.mark.srs("AT-PAY-09", "FR-LDG-8", scope="infrastructure")
def test_engine_atomicity_a_failure_in_the_insert_leaves_the_same_state(monkeypatch):
    a = make_participant()
    credit(a, 100)
    placed = hold(a, 40, HoldKind.REDEMPTION)
    before = _snapshot(a, placed.id)

    def fail(prefix):
        raise Boom

    monkeypatch.setattr(engine.keys, "new_ref", fail)
    with pytest.raises(Boom), posting([a]) as session:
        session.release(hold_id=placed.id, correlation_id=cid())
    assert _snapshot(a, placed.id) == before


@pytest.mark.srs("AT-PAY-09", "FR-LDG-8", scope="infrastructure")
def test_engine_atomicity_outside_a_transaction_the_engine_raises_a_misuse(monkeypatch):
    monkeypatch.setattr(locks, "connection", SimpleNamespace(in_atomic_block=False))
    a = make_participant()
    with pytest.raises(LedgerMisuse):
        engine.lock(participants=[a.pk], actor=Actor.system())


@pytest.mark.srs("AT-PAY-09", "FR-LDG-8", scope="infrastructure")
def test_engine_atomicity_a_session_cannot_be_used_after_its_block_has_ended():
    a = make_participant()
    with posting([a]) as session:
        pass
    with pytest.raises(LedgerMisuse):
        session.credit(
            participant=a.pk,
            type=EntryType.QUEST_REWARD,
            amount=1,
            source=src(),
            correlation_id=cid(),
        )
