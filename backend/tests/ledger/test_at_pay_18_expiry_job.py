"""AT-PAY-18 / FR-LDG-19, FR-RDM-14 (the ledger half): the hold-expiry job releases an expired REDEMPTION hold
(4.4a plan 5.7, LG-18). It never waits (SKIP LOCKED), isolates errors per hold, never touches a PREDICTION
hold
(AT-PRD-16 is 4.10's), and fails closed for a source type with no releaser."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.ledger import clock, releasers, sources, tasks
from apps.ledger.errors import LedgerMisuse
from apps.ledger.models import LedgerEntry
from apps.ledger.types import HoldKind
from tests.ledger.helpers import credit, hold, hold_row, make_participant, src, state_of

pytestmark = pytest.mark.django_db


def _hold_in_the_past(
    monkeypatch, participant, amount, *, minutes_ago=60, kind=HoldKind.REDEMPTION, source=None
):
    """A hold placed `minutes_ago` minutes ago (the posting instant is the one test hook, LG-10)."""
    past = timezone.now() - timedelta(minutes=minutes_ago)
    with monkeypatch.context() as patched:
        patched.setattr(clock, "posting_instant", lambda: past)
        return hold(participant, amount, kind, source)


@pytest.mark.srs("FR-LDG-3", "FR-LDG-19")
@pytest.mark.srs("AT-PAY-18", "FR-LDG-19")
def test_AT_PAY_18_an_expired_redemption_hold_is_released_and_the_others_are_untouched(monkeypatch):
    """Mutation (expected, not yet run): selecting PREDICTION holds too releases the old prediction hold."""
    a = make_participant()
    credit(a, 100)
    expired = _hold_in_the_past(monkeypatch, a, 30)
    fresh = hold(a, 20, HoldKind.REDEMPTION)
    prediction = _hold_in_the_past(monkeypatch, a, 10, kind=HoldKind.PREDICTION, minutes_ago=600)
    assert state_of(a)[:2] == (100, 60)

    assert tasks.release_expired_holds() == 1

    released = hold_row(expired.id)
    assert released.state == "RELEASED" and released.resolved_at is not None
    resolution = LedgerEntry.objects.get(pk=released.resolution_entry_id)
    assert (resolution.type, resolution.actor_type, resolution.actor_id) == (
        "REDEMPTION_RETURN",
        "SYSTEM",
        None,
    )
    assert resolution.linked_entry_id == released.hold_entry_id
    assert (resolution.balance_effect, resolution.held_effect, resolution.amount) == (0, -30, 30)
    assert state_of(a)[:2] == (100, 30)  # available restored by the released hold only
    assert hold_row(fresh.id).state == "ACTIVE" and hold_row(prediction.id).state == "ACTIVE"
    record = AuditLog.objects.get(action="coins.entry_written", target_id=resolution.ref)
    assert record.actor_role == "SYSTEM" and record.actor_id is None
    assert tasks.release_expired_holds() == 0  # nothing is due any more


@pytest.mark.srs("AT-PAY-18", "FR-LDG-19")
def test_AT_PAY_18_an_error_on_one_hold_does_not_stop_the_run(monkeypatch):
    """Mutation (expected, not yet run): letting the exception escape the loop leaves the second hold
    ACTIVE."""
    sources.register("explode", "A test-only source whose releaser fails")

    def explode(hold_id, correlation_id):
        raise RuntimeError("injected")

    releasers.register("explode", explode)
    try:
        a = make_participant()
        credit(a, 100)
        bad = _hold_in_the_past(monkeypatch, a, 10, minutes_ago=120, source=sources.Source("explode", "x1"))
        good = _hold_in_the_past(monkeypatch, a, 10, minutes_ago=60)
        assert tasks.release_expired_holds() == 1
        assert hold_row(bad.id).state == "ACTIVE" and hold_row(good.id).state == "RELEASED"
    finally:
        releasers.unregister("explode")


@pytest.mark.srs("AT-PAY-18", "FR-LDG-19")
def test_AT_PAY_18_a_source_type_with_no_releaser_fails_closed(monkeypatch):
    """The hold stays ACTIVE (no coins are released while the stock behind it is not), and the run goes on."""
    sources.register("orphan", "A test-only source with no releaser")
    with pytest.raises(LedgerMisuse):
        releasers.get("orphan")
    a = make_participant()
    credit(a, 100)
    orphan = _hold_in_the_past(monkeypatch, a, 10, minutes_ago=120, source=sources.Source("orphan", "x1"))
    fine = _hold_in_the_past(monkeypatch, a, 10, minutes_ago=60)
    assert tasks.release_expired_holds() == 1
    assert hold_row(orphan.id).state == "ACTIVE" and hold_row(fine.id).state == "RELEASED"


@pytest.mark.srs("FR-LDG-19", scope="infrastructure")
def test_the_job_is_scheduled_every_60_seconds():
    from django.conf import settings

    entries = [
        e for e in settings.CELERY_BEAT_SCHEDULE.values() if e["task"] == "ledger.release_expired_holds"
    ]
    assert [e["schedule"] for e in entries] == [60.0]
    assert src().type == "probe"


@pytest.mark.srs("FR-LDG-19", scope="infrastructure")
def test_more_than_a_batch_of_stuck_holds_cannot_starve_the_holds_behind_them(monkeypatch):
    """Review L-7. Mutation (expected, not yet run): selecting every due hold fills the batch of 2 with
    the three
    orphan holds, which fail closed, and the releasable one behind them is never reached."""
    sources.register("orphan", "A test-only source with no releaser")
    a = make_participant()
    credit(a, 100)
    stuck = [
        _hold_in_the_past(monkeypatch, a, 5, minutes_ago=300 - n, source=sources.Source("orphan", f"x{n}"))
        for n in range(3)
    ]
    fine = _hold_in_the_past(monkeypatch, a, 5, minutes_ago=60)
    assert tasks.release_expired_holds(limit=2) == 1
    assert hold_row(fine.id).state == "RELEASED"
    assert [hold_row(h.id).state for h in stuck] == ["ACTIVE"] * 3
