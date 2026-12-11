"""`Session.bonus()` and `PREDICTION_BONUS` (4.10 plan PR-14, review M-4; FR-PRD-15, 16; AT-PRD-07).

The bonus is a MINTING path: it needs a released PREDICTION hold, links the hold's entry, is keyed per hold,
and is posted by SYSTEM only. `credit()` refuses the type (it could not satisfy
`ledger_entry_linked_shape`)."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.ledger import verify
from apps.ledger.errors import IdempotencyMismatch, LedgerMisuse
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
    sqlstate,
    state_of,
)

pytestmark = pytest.mark.django_db


def _release(a, hold_id):
    with posting([a]) as session:
        return session.release(hold_id=hold_id, correlation_id=cid())


def _bonus(a, hold_id, amount=5, actor=None):
    with posting([a], actor) as session:
        return session.bonus(hold_id=hold_id, amount=amount, correlation_id=cid())


@pytest.mark.srs("FR-PRD-15", "FR-PRD-16", "AT-PRD-07", scope="infrastructure")
def test_a_bonus_follows_the_release_of_a_prediction_hold_and_links_its_entry():
    """Mutation (expected, not yet run): dropping `link_required` for the bonus makes the CHECK refuse the
    link,
    so this fails at the insert."""
    a = make_participant()
    credit(a, 100)
    placed = hold(a, 40, HoldKind.PREDICTION)
    released = _release(a, placed.id)
    bonus = _bonus(a, placed.id, 9)
    assert (bonus.type, bonus.amount, bonus.balance_effect, bonus.held_effect) == (
        "PREDICTION_BONUS",
        9,
        9,
        0,
    )
    assert bonus.linked_entry_id == placed.hold_entry_id == released.linked_entry_id  # both link the hold
    assert bonus.idempotency_key == f"PREDICTION_BONUS:hold:{placed.id}:{a.pk}"
    assert state_of(a)[:2] == (109, 0)
    assert verify.problems() == []


@pytest.mark.srs("FR-PRD-18", scope="infrastructure")
def test_a_repeated_bonus_replays_and_a_different_amount_is_a_mismatch():
    a = make_participant()
    credit(a, 100)
    placed = hold(a, 40, HoldKind.PREDICTION)
    _release(a, placed.id)
    first = _bonus(a, placed.id, 9)
    again = _bonus(a, placed.id, 9)
    assert again.replayed and again.id == first.id
    assert state_of(a)[:2] == (109, 0)
    with pytest.raises(IdempotencyMismatch):
        _bonus(a, placed.id, 10)


@pytest.mark.srs("FR-PRD-16", scope="infrastructure")
@pytest.mark.parametrize("kind", ["active", "settled", "redemption"])
def test_a_bonus_needs_a_released_prediction_hold(kind):
    a = make_participant()
    credit(a, 100)
    placed = hold(a, 40, HoldKind.REDEMPTION if kind == "redemption" else HoldKind.PREDICTION)
    if kind == "settled":
        with posting([a]) as session:
            session.settle(hold_id=placed.id, correlation_id=cid())
    if kind == "redemption":
        _release(a, placed.id)
    before = LedgerEntry.objects.count()
    with pytest.raises(LedgerMisuse):
        _bonus(a, placed.id)
    assert LedgerEntry.objects.count() == before


@pytest.mark.srs("FR-PRD-16", scope="infrastructure")
def test_credit_refuses_the_bonus_type_and_only_the_system_actor_may_post_a_bonus():
    a = make_participant()
    credit(a, 100)
    with pytest.raises(LedgerMisuse):
        with posting([a]) as session:
            session.credit(
                participant=a.pk,
                type=EntryType.PREDICTION_BONUS,
                amount=5,
                source=_src(),
                correlation_id=cid(),
            )
    placed = hold(a, 40, HoldKind.PREDICTION)
    _release(a, placed.id)
    staff = Actor.staff(make_staff(Role.ADMIN).pk, roles={Role.ADMIN})
    with pytest.raises(LedgerMisuse):
        _bonus(a, placed.id, actor=staff)
    with pytest.raises(LedgerMisuse):
        _bonus(a, placed.id, actor=Actor.participant(a.pk))


def _src():
    from tests.ledger.helpers import src

    return src()


def _raw_bonus(a, linked_sql: str, tag: str, digit: int) -> str | None:
    """INSERT a PREDICTION_BONUS row next in `a`'s chain, bypassing the engine; returns the SQLSTATE or
    None."""
    return sqlstate(
        "INSERT INTO ledger_ledgerentry (ref, participant_id, seq, prev_seq, type, amount, shortfall, "  # noqa: S608
        "balance_effect, held_effect, abs_effect, balance_after, held_after, prev_balance_after, "
        "prev_held_after, idempotency_key, correlation_id, source_type, source_id, actor_type, reason, "
        "linked_entry_id, settings_version, created_at) "
        "SELECT 'TX-ZZZZZZZ' || %s, participant_id, seq + 1, seq, 'PREDICTION_BONUS', 3, 0, 3, 0, 3, "
        "balance_after + 3, held_after, balance_after, held_after, 'PREDICTION_BONUS:probe:' || %s || ':' || "
        "participant_id, correlation_id, 'probe', %s, 'SYSTEM', '', " + linked_sql + ", settings_version, "
        "created_at FROM ledger_ledgerentry WHERE participant_id = %s AND seq = "
        "(SELECT max(seq) FROM ledger_ledgerentry WHERE participant_id = %s)",
        [str(digit), tag, tag, a.pk, a.pk],
    )


@pytest.mark.srs("FR-PRD-16", scope="infrastructure")
def test_one_bonus_per_hold_is_enforced_by_the_database_with_the_pre_check_bypassed():
    """The unique index `ledger_entry_one_bonus` is the guarantee: a second bonus for the same hold under a
    DIFFERENT key (the engine's pre-check cannot see it) is refused by the database."""
    a = make_participant()
    credit(a, 100)
    placed = hold(a, 40, HoldKind.PREDICTION)
    _release(a, placed.id)
    _bonus(a, placed.id, 9)
    assert _raw_bonus(a, str(placed.hold_entry_id), "other", 1) == "23505"  # unique_violation


@pytest.mark.srs("FR-PRD-16", scope="infrastructure")
def test_an_unlinked_bonus_is_refused_by_the_check():
    a = make_participant()
    credit(a, 100)
    assert _raw_bonus(a, "NULL", "nolink", 2) == "23514"  # check_violation: ledger_entry_linked_shape


@pytest.mark.srs("FR-PRD-16", "FR-LDG-4", scope="infrastructure")
def test_verify_finds_a_bonus_on_a_settled_hold_or_on_an_entry_that_is_not_a_hold_entry():
    """A planted bonus (the owner role inserts; every CHECK passes) is found by `verify`, which trusts
    nothing."""
    a, b = make_participant(), make_participant()
    credit(a, 100)
    credit(b, 100)
    placed = hold(a, 40, HoldKind.PREDICTION)
    other = hold(a, 10, HoldKind.PREDICTION)  # posted first: the engine cannot post after a planted row
    with posting([a]) as session:
        session.settle(hold_id=placed.id, correlation_id=cid())  # SETTLED, not RELEASED
    assert _raw_bonus(a, str(placed.hold_entry_id), "onsettled", 3) is None
    found = verify.problems([a.pk])
    assert any("whose hold is SETTLED, not RELEASED" in line for line in found), found
    first_credit = LedgerEntry.objects.filter(participant_id=b.pk, type="TOPUP_CREDIT").first()
    assert _raw_bonus(b, str(first_credit.pk), "ontopup", 4) is None
    found = verify.problems([b.pk])
    assert any("does not link a PREDICTION_HOLD entry" in line for line in found), found
    # Another participant's hold entry: the composite key `ledger_entry_linked_fk` already refuses it, so
    # `verify`'s own check of the same fact is a second layer that no row can reach.
    assert _raw_bonus(b, str(other.hold_entry_id), "elsewhere", 5) == "23503"
