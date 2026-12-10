"""Reversals, clamping and adjustments (4.4a plan 3.2, LG-14, review M-5, M-6; SD-114 (5)).

A reversal's amount equals the absolute balance effect of the entry it reverses, enforced by the composite key
`ledger_entry_reverses_fk`. A debit-direction reversal recovers at most the available balance, records the
rest
as a shortfall, and never touches coins under hold."""

from __future__ import annotations

import pytest
from django.db import IntegrityError, connection, transaction

from apps.accounts.models import Role
from apps.ledger import verify
from apps.ledger.errors import LedgerMisuse, LedgerRefusal, Refusal
from apps.ledger.types import Direction, EntryType, HoldKind
from tests.ledger.helpers import (
    Actor,
    cid,
    credit,
    hold,
    make_participant,
    make_staff,
    posting,
    src,
    state_of,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def manager():
    return Actor.staff(make_staff().pk, roles={Role.COIN_MANAGER})


def _reverse(a, manager, entry_id, *, type=EntryType.REVERSAL, reason="Entered in error"):  # noqa: A002
    with posting([a], manager) as session:
        return session.reverse(entry_id=entry_id, correlation_id=cid(), reason=reason, type=type)


def _fee(a, amount):
    with posting([a]) as session:
        return session.debit(
            participant=a.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=amount,
            source=src(),
            correlation_id=cid(),
        )


@pytest.mark.srs("FR-LDG-13", "FR-LDG-18", "FR-TOP-16", scope="infrastructure")
def test_a_clamped_top_up_reversal_and_a_later_reversal_of_it_give_back_exactly_what_was_recovered(manager):
    """Review M-5, the 30-of-100 case. Mutation (expected, not yet run): a reversal amount of the original 100
    would credit 70 coins that were never recovered; the composite key refuses it (test below)."""
    a = make_participant()
    topup = credit(a, 100)
    _fee(a, 70)  # 30 left
    clamped = _reverse(a, manager, topup.id, type=EntryType.TOPUP_REVERSAL, reason="Refunded")
    assert (clamped.amount, clamped.shortfall, clamped.balance_effect) == (100, 70, -30)
    assert state_of(a)[:2] == (0, 0)
    back = _reverse(a, manager, clamped.id, reason="The refund was cancelled")
    assert (back.type, back.direction, back.amount, back.balance_effect) == ("REVERSAL", "CREDIT", 30, 30)
    assert state_of(a)[0] == 30 and verify.problems() == []


@pytest.mark.srs("FR-LDG-13", scope="infrastructure")
def test_the_database_refuses_a_reversal_amount_that_differs_from_the_reversed_entry():
    """`ledger_entry_reverses_fk` (M-5), proved by planting the wrong amount as the owner role: a well-formed
    DEBIT REVERSAL of 99 coins against a 100-coin entry satisfies every CHECK, so only the key can refuse
    it."""
    a = make_participant()
    target = credit(a, 100)
    key = f"REVERSAL:entry:{target.id}:{a.pk}"
    with pytest.raises(IntegrityError) as refused, transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO ledger_ledgerentry (ref, participant_id, seq, prev_seq, type, direction, amount,"
            " shortfall,"
            " balance_effect, held_effect, abs_effect, balance_after, held_after, prev_balance_after,"
            " prev_held_after, idempotency_key, correlation_id, source_type, source_id, actor_type, actor_id,"
            " reason, linked_entry_id, reverses_id, settings_version, created_at)"
            " VALUES ('TX-AAAAAAAA', %s, 2, 1, 'REVERSAL', 'DEBIT', 99, 0, -99, 0, 99, 1, 0, 100, 0,"
            " %s, %s, 'entry', %s, 'SYSTEM', NULL, 'x', %s, %s, 1, now())",
            [a.pk, key, str(cid()), str(target.id), target.id, target.id],
        )
    assert "ledger_entry_reverses_fk" in str(refused.value)


@pytest.mark.srs("FR-LDG-13", "FR-LDG-18", "FR-TOP-16", scope="infrastructure")
def test_a_debit_reversal_never_touches_coins_under_hold(manager):
    """LG-14. Mutation (expected, not yet run): clamping to the balance instead of the available balance would
    leave held above balance, which the CHECKs refuse."""
    a = make_participant()
    topup = credit(a, 100)
    hold(a, 80, HoldKind.REDEMPTION)
    clamped = _reverse(a, manager, topup.id, type=EntryType.TOPUP_REVERSAL, reason="Refunded")
    assert (clamped.balance_effect, clamped.shortfall) == (-20, 80)
    assert state_of(a)[:2] == (80, 80)  # the active hold is untouched


@pytest.mark.srs("FR-LDG-13", scope="infrastructure")
def test_what_may_not_be_reversed_and_double_reversal(manager):
    a = make_participant()
    topup = credit(a, 100)
    credit(a, 50, EntryType.QUEST_REWARD)  # so that the 100 can be recovered in full
    placed = hold(a, 10, HoldKind.REDEMPTION)
    done = _reverse(a, manager, topup.id)
    assert done.direction == "DEBIT" and done.balance_effect == -100
    replay = _reverse(a, manager, topup.id)
    assert replay.replayed and replay.id == done.id
    for entry_id in (done.id, placed.hold_entry_id):  # a reversal; a hold entry (no balance effect)
        with pytest.raises(LedgerRefusal) as refused:
            _reverse(a, manager, entry_id)
        assert refused.value.reason == Refusal.NOT_REVERSIBLE
    with pytest.raises(LedgerRefusal) as refused:  # the same entry by another reversal type
        _reverse(a, manager, topup.id, type=EntryType.TOPUP_REVERSAL)
    assert refused.value.reason == Refusal.ALREADY_REVERSED
    with pytest.raises(LedgerRefusal) as refused:  # a TOPUP_REVERSAL needs a TOPUP_CREDIT
        _reverse(a, manager, credit(a, 5, EntryType.QUEST_REWARD).id, type=EntryType.TOPUP_REVERSAL)
    assert refused.value.reason == Refusal.NOT_REVERSIBLE


@pytest.mark.srs("FR-LDG-13", scope="infrastructure")
def test_a_reversal_needs_a_reason(manager):
    a = make_participant()
    topup = credit(a, 100)
    with pytest.raises(LedgerRefusal) as refused:
        _reverse(a, manager, topup.id, reason="   ")
    assert (refused.value.reason, refused.value.field) == (Refusal.INVALID_REASON, "reason")


@pytest.mark.srs("FR-LDG-13", scope="infrastructure")
def test_two_equal_adjustments_with_different_sources_both_post_and_the_same_source_replays(manager):
    """Review M-6. Mutation (expected, not yet run): a key without the source swallows the second
    adjustment."""
    a = make_participant()
    anchor = credit(a, 100)
    one, two = src(), src()

    def adjust(source, direction=Direction.CREDIT, amount=5):
        with posting([a], manager) as session:
            return session.adjust(
                participant=a.pk,
                direction=direction,
                amount=amount,
                linked_entry_id=anchor.id,
                source=source,
                correlation_id=cid(),
                reason="Correction",
            )

    first, second = adjust(one), adjust(two)
    assert first.id != second.id and not first.replayed and not second.replayed
    again = adjust(one)
    assert again.replayed and again.id == first.id
    assert state_of(a)[0] == 110
    debit = adjust(src(), Direction.DEBIT, 10)
    assert (debit.direction, debit.balance_effect) == ("DEBIT", -10)
    with pytest.raises(LedgerRefusal) as refused:  # a debit adjustment refuses in full
        adjust(src(), Direction.DEBIT, 500)
    assert refused.value.reason == Refusal.INSUFFICIENT_COINS
    other = make_participant()
    with (
        pytest.raises(LedgerMisuse),
        posting([other], manager) as session,
    ):  # the link must be this participant's
        session.adjust(
            participant=other.pk,
            direction=Direction.CREDIT,
            amount=1,
            linked_entry_id=anchor.id,
            source=src(),
            correlation_id=cid(),
            reason="Wrong link",
        )
