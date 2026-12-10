"""AT-PAY-08 / FR-LDG-5, 6, 7, FR-DATA-5: the same idempotency key gives one entry, once (LG-7).

The database constraint `ledger_entry_idempotency_key`, not the engine's pre-check, is the guarantee: the
second test bypasses the pre-check and gets the same result through the constraint path."""

from __future__ import annotations

import pytest
from django.db import IntegrityError

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.ledger import engine
from apps.ledger.errors import IdempotencyMismatch
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType, HoldKind
from tests.ledger.helpers import (
    Actor,
    cid,
    credit,
    hold,
    make_participant,
    make_staff,
    posting,
    seconds_from_now,
    set_coin_expiry,
    src,
    state_of,
)

pytestmark = pytest.mark.django_db


def _audit_rows(participant):
    return AuditLog.objects.filter(action="coins.entry_written", participant=participant).count()


@pytest.mark.srs("AT-PAY-08", "FR-LDG-5", "FR-LDG-6", "FR-DATA-5")
def test_AT_PAY_08_the_same_key_twice_gives_one_row_one_balance_move_and_one_audit_row():
    """Mutation (expected, not yet run): no replay branch inserts twice; the key's unique constraint
    refuses it."""
    a, source = make_participant(), src()
    first = credit(a, 50, EntryType.QUEST_REWARD, source)
    second = credit(a, 50, EntryType.QUEST_REWARD, source)
    assert (first.replayed, second.replayed) == (False, True) and first.id == second.id
    assert state_of(a) == (50, 0, 1)
    assert LedgerEntry.objects.filter(participant=a).count() == 1
    assert _audit_rows(a) == 1  # a replay writes no audit row (LG-20)


@pytest.mark.srs("AT-PAY-08", "FR-LDG-5", "FR-DATA-5")
def test_AT_PAY_08_with_the_precheck_bypassed_the_constraint_gives_the_same_result(monkeypatch):
    """Mutation (expected, not yet run): removing the IntegrityError mapping (the second half of this test)
    turns the replay into a 500-class IntegrityError."""
    a, source = make_participant(), src()
    first = credit(a, 50, EntryType.QUEST_REWARD, source)
    monkeypatch.setattr(engine, "_find_by_key", lambda key: None)  # the pre-check finds nothing
    second = credit(a, 50, EntryType.QUEST_REWARD, source)
    assert second.replayed and second.id == first.id
    assert state_of(a) == (50, 0, 1) and _audit_rows(a) == 1
    monkeypatch.setattr(engine, "constraint_of", lambda exc: "")  # ... and the mapping is removed
    with pytest.raises(IntegrityError):
        credit(a, 50, EntryType.QUEST_REWARD, source)
    assert state_of(a) == (50, 0, 1)  # nothing was written either way


@pytest.mark.srs("AT-PAY-08", "FR-LDG-5")
def test_AT_PAY_08_a_replay_with_different_content_is_a_mismatch_and_writes_nothing():
    a, source = make_participant(), src()
    credit(a, 50, EntryType.QUEST_REWARD, source)
    with pytest.raises(IdempotencyMismatch):
        credit(a, 60, EntryType.QUEST_REWARD, source)
    assert state_of(a) == (50, 0, 1) and _audit_rows(a) == 1


@pytest.mark.srs("AT-PAY-08", "FR-LDG-6")
def test_AT_PAY_08_a_replay_after_the_cut_off_and_after_the_funds_are_gone_returns_the_original():
    """The replay comes before every business check (plan 5.2 step 3), so a retry of a step that succeeded
    still
    succeeds. Mutation (expected, not yet run): moving the replay after the cut-off turns it into a
    refusal."""
    a, source = make_participant(), src()
    credit(a, 100)
    original = hold(a, 80, HoldKind.REDEMPTION, source)
    set_coin_expiry(seconds_from_now(-5))  # spending is now closed
    manager = Actor.staff(make_staff().pk, roles={Role.COIN_MANAGER})
    with posting([a], manager) as session:  # a correction drains what was available
        session.debit(
            participant=a.pk,
            type=EntryType.MANUAL_DEBIT,
            amount=20,
            source=src(),
            correlation_id=cid(),
            reason="Correction",
        )
    again = hold(a, 80, HoldKind.REDEMPTION, source)
    assert again.replayed and again.id == original.id
    assert state_of(a) == (80, 80, 3)
