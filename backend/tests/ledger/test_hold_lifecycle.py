"""Settlement and release of holds (4.4a plan 3.2, 5.2; OD-05 (a), SD-114 (1)): a hold moves no coins, the
coins
leave at settlement, a release is the zero-effect `*_RETURN`. Review M-4 (settling an expired hold), Lows
(settling or releasing a non-ACTIVE hold, replays)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.ledger import clock, tasks, verify
from apps.ledger.errors import LedgerRefusal, Refusal
from apps.ledger.models import LedgerEntry
from apps.ledger.types import HoldKind
from tests.ledger.helpers import cid, credit, hold, hold_row, make_participant, posting, state_of

pytestmark = pytest.mark.django_db


def _resolve(a, hold_id, what):
    with posting([a]) as session:
        return getattr(session, what)(hold_id=hold_id, correlation_id=cid())


@pytest.mark.srs("FR-LDG-11", "FR-LDG-19", "FR-LDG-20", scope="infrastructure")
@pytest.mark.parametrize(
    ("kind", "settle_type", "release_type"),
    [
        (HoldKind.REDEMPTION, "REDEMPTION_DEBIT", "REDEMPTION_RETURN"),
        (HoldKind.PREDICTION, "PREDICTION_LOSS", "PREDICTION_RETURN"),
    ],
)
def test_a_hold_moves_no_coins_settles_by_debiting_and_releases_by_returning(kind, settle_type, release_type):
    a = make_participant()
    credit(a, 100)
    first, second = hold(a, 40, kind), hold(a, 10, kind)
    assert state_of(a)[:2] == (100, 50)  # holds moved no coins (OD-05 (a))
    settled = _resolve(a, first.id, "settle")
    assert (settled.type, settled.balance_effect, settled.held_effect) == (settle_type, -40, -40)
    released = _resolve(a, second.id, "release")
    assert (released.type, released.balance_effect, released.held_effect) == (release_type, 0, -10)
    assert state_of(a)[:2] == (60, 0)
    assert (hold_row(first.id).state, hold_row(second.id).state) == ("SETTLED", "RELEASED")
    assert (
        hold_row(first.id).resolution_entry_id == settled.id
        and settled.linked_entry_id == first.hold_entry_id
    )
    assert verify.problems() == []


@pytest.mark.srs("FR-LDG-5", "FR-LDG-19", scope="infrastructure")
def test_a_repeated_settlement_replays_and_a_resolved_hold_refuses_the_other_resolution():
    """Mutation (expected, not yet run): dropping the ACTIVE re-check makes the second resolution an
    IntegrityError on `ledger_entry_one_resolution` instead of a refusal."""
    a = make_participant()
    credit(a, 100)
    placed = hold(a, 40, HoldKind.REDEMPTION)
    first = _resolve(a, placed.id, "settle")
    again = _resolve(a, placed.id, "settle")
    assert again.replayed and again.id == first.id
    with pytest.raises(LedgerRefusal) as refused:
        _resolve(a, placed.id, "release")
    assert refused.value.reason == Refusal.HOLD_NOT_ACTIVE
    other = hold(a, 10, HoldKind.REDEMPTION)
    _resolve(a, other.id, "release")
    with pytest.raises(LedgerRefusal) as refused:
        _resolve(a, other.id, "settle")
    assert refused.value.reason == Refusal.HOLD_NOT_ACTIVE
    assert (
        LedgerEntry.objects.filter(participant=a, type__in=["REDEMPTION_DEBIT", "REDEMPTION_RETURN"]).count()
        == 2
    )


@pytest.mark.srs("FR-LDG-19", scope="infrastructure")
def test_an_expired_but_unswept_hold_cannot_be_settled_and_the_job_then_releases_it(monkeypatch):
    """Review M-4. Mutation (expected, not yet run): without the expires_at check the settlement goes
    through."""
    a = make_participant()
    credit(a, 100)
    past = timezone.now() - timedelta(minutes=60)
    with monkeypatch.context() as patched:
        patched.setattr(clock, "posting_instant", lambda: past)
        placed = hold(a, 40, HoldKind.REDEMPTION)
    with pytest.raises(LedgerRefusal) as refused:
        _resolve(a, placed.id, "settle")
    assert refused.value.reason == Refusal.HOLD_EXPIRED
    assert hold_row(placed.id).state == "ACTIVE" and state_of(a)[:2] == (100, 40)
    assert tasks.release_expired_holds() == 1
    assert hold_row(placed.id).state == "RELEASED" and state_of(a)[:2] == (100, 0)


@pytest.mark.srs("FR-LDG-19", scope="infrastructure")
def test_an_unknown_hold_is_refused():
    a = make_participant()
    credit(a, 10)
    with pytest.raises(LedgerRefusal) as refused:
        _resolve(a, 987654321, "release")
    assert refused.value.reason == Refusal.UNKNOWN_HOLD
