"""AT-PAY-07 / FR-LDG-2: the balance is recomputable from the entries, and the check finds a mismatch.

Every primitive of the engine runs as the RUNTIME role (review M-8), so an `UPDATE` or `SELECT ... FOR UPDATE`
on an entry anywhere in the engine fails with 42501 here, not only in production. The planted mismatch is made
afterwards as the owner role, inside the test transaction (rolled back with it)."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.accounts.models import Role
from apps.ledger import verify
from apps.ledger.models import Balance, LedgerEntry
from apps.ledger.types import Direction, EntryType, HoldKind
from tests.ledger.helpers import (
    Actor,
    all_immediate,
    cid,
    make_participant,
    make_staff,
    posting,
    src,
    state_of,
)

pytestmark = pytest.mark.django_db


def _script(a, b, staff):
    """Every primitive once, across two participants. Returns the entries by name."""
    out = {}
    with posting([a, b]) as s:
        out["topup"] = s.credit(
            participant=a.pk, type=EntryType.TOPUP_CREDIT, amount=100, source=src(), correlation_id=cid()
        )
        out["quest"] = s.credit(
            participant=a.pk, type=EntryType.QUEST_REWARD, amount=20, source=src(), correlation_id=cid()
        )
        out["other"] = s.credit(
            participant=b.pk,
            type=EntryType.REGISTRATION_REWARD,
            amount=15,
            source=src(),
            correlation_id=cid(),
        )
    with posting([a]) as s:
        out["redemption"] = s.hold(
            participant=a.pk, kind=HoldKind.REDEMPTION, amount=30, source=src(), correlation_id=cid()
        )
        out["prediction"] = s.hold(
            participant=a.pk, kind=HoldKind.PREDICTION, amount=10, source=src(), correlation_id=cid()
        )
    with posting([a]) as s:
        out["settle"] = s.settle(hold_id=out["redemption"].id, correlation_id=cid())
    with posting([a]) as s:
        out["release"] = s.release(hold_id=out["prediction"].id, correlation_id=cid())
    with posting([a]) as s:
        out["fee"] = s.debit(
            participant=a.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=5,
            source=src(),
            correlation_id=cid(),
        )
    manager = Actor.staff(staff.pk, roles={Role.COIN_MANAGER})
    with posting([a], manager) as s:
        out["manual"] = s.credit(
            participant=a.pk,
            type=EntryType.MANUAL_CREDIT,
            amount=7,
            source=src(),
            correlation_id=cid(),
            reason="Goodwill",
        )
    with posting([a], manager) as s:
        out["reversal"] = s.reverse(entry_id=out["manual"].id, correlation_id=cid(), reason="Entered twice")
    with posting([a], manager) as s:
        out["topup_reversal"] = s.reverse(
            entry_id=out["topup"].id, correlation_id=cid(), reason="Refunded", type=EntryType.TOPUP_REVERSAL
        )
    with posting([a], manager) as s:
        out["adjust"] = s.adjust(
            participant=a.pk,
            direction=Direction.CREDIT,
            amount=4,
            linked_entry_id=out["quest"].id,
            source=src(),
            correlation_id=cid(),
            reason="Correction",
        )
    with posting([a]) as s:
        out["note"] = s.note(
            participant=a.pk, type=EntryType.TOPUP_PENDING, amount=50, source=src(), correlation_id=cid()
        )
    return out


@pytest.mark.srs("AT-PAY-07", "FR-LDG-2", "FR-LDG-4", "FR-LDG-11")
def test_AT_PAY_07_every_primitive_then_the_recompute_is_clean_as_the_runtime_role(as_runtime_role):
    """Mutation (expected, not yet run): a primitive that forgets to move `held` makes the balance row differ
    from the sums, so `problems()` is not empty."""
    a, b, staff = make_participant(), make_participant(), make_staff()
    with as_runtime_role():
        _script(a, b, staff)
        assert verify.problems() == []
    balance, held, last_seq = state_of(a)
    entries = list(LedgerEntry.objects.filter(participant=a).order_by("seq"))
    assert last_seq == len(entries) == [e.seq for e in entries][-1]
    assert balance == sum(e.balance_effect for e in entries) and held == sum(e.held_effect for e in entries)
    assert held == 0 and balance == entries[-1].balance_after
    # 100 + 20, 30 settled, 5 fee, +7 -7, the top-up reversal recovers the 85 that was available
    # (shortfall 15),
    # then +4 adjusted: 4 coins remain.
    assert balance == 4
    (topup_reversal,) = [e for e in entries if e.type == "TOPUP_REVERSAL"]
    assert (topup_reversal.amount, topup_reversal.balance_effect, topup_reversal.shortfall) == (100, -85, 15)


@pytest.mark.srs("AT-PAY-07", "FR-LDG-2")
def test_AT_PAY_07_a_planted_mismatch_is_found():
    """Mutation (expected, not yet run): `problems()` that compares nothing returns [] and fails this test."""
    a, b, staff = make_participant(), make_participant(), make_staff()
    _script(a, b, staff)
    assert verify.problems() == []
    all_immediate()  # DDL refuses while a deferred foreign-key check is pending
    with connection.cursor() as cursor:  # as the owner role, in this transaction only
        cursor.execute("ALTER TABLE ledger_balance DROP CONSTRAINT ledger_balance_head_fk")
        cursor.execute(
            "UPDATE ledger_balance SET balance = balance + 5, last_seq = last_seq + 1 WHERE participant_id"
            " = %s",
            [b.pk],
        )
    found = verify.problems()
    assert found and all(f"participant {b.pk}" in line for line in found)
    assert verify.problems([a.pk]) == []  # the other participant is still consistent
    assert Balance.objects.get(pk=b.pk).balance == 20
