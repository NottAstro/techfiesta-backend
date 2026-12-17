# ruff: noqa: S101, F811  (the fixtures of the 4.9b races are imported by name)
"""ED-C34 on real committed connections: the fee return against the reward, against the deadline sweep and
against itself. One outcome each: rewarded with the fee kept, or ended with the fee returned once."""

from __future__ import annotations

import threading
import uuid

import pytest

from apps.challenges import cancellation, lifecycle, participation, rewards, sweep, verification
from apps.challenges.models import ChallengeAssignment
from apps.ledger.models import LedgerEntry
from apps.sidequest import clock
from tests.registrations.cancel_world import cancel_event
from tests.sidequest.world import ist
from tests_committed.race import committed, pause_race
from tests_committed.test_sidequest_challenge_assignment_races import (  # noqa: F401  (fixtures)
    FEE,
    _media,
    _no_dispatch,
    assigned,
    world,
)

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-CHL-23", "FR-CHL-26", scope="infrastructure")]


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    """Day 1, 10:00; a thread named in `late` reads 13:00, past the completion deadline and its margin."""
    late: set[str] = set()
    monkeypatch.setattr(
        clock, "instant", lambda: ist(1, 13 if threading.current_thread().name in late else 10, 0)
    )
    return late


def accepted(world):
    """An accepted fee challenge that needs an event, and the event."""

    def make():
        from django.db import transaction

        with transaction.atomic():  # the event's current-config key is deferred to the commit
            return world.event_row()

    event = committed(make)
    who, row = assigned(world, is_free=False, acceptance_fee=FEE, required_event_id=event.pk)
    committed(lambda: participation.accept(account=who, ref=row.ref, correlation_id=uuid.uuid4()))
    return event, committed(lambda: ChallengeAssignment.objects.get(pk=row.pk))


def stored(row) -> tuple[str, int, int]:
    """(state, rewards, fee returns)"""

    def read():
        now = ChallengeAssignment.objects.get(pk=row.pk)
        given = LedgerEntry.objects.filter(
            source_type="challenge_assignment", source_id=str(row.pk), type="CHALLENGE_REWARD"
        )
        back = LedgerEntry.objects.filter(linked_entry_id=now.acceptance_fee_entry_id, type="REVERSAL")
        return now.state, given.count(), back.count()

    return committed(read)


def completing(actor, row):
    return lambda: (
        verification.verify(
            actor=actor, ref=row.ref, decision="COMPLETE", reason="race", correlation_id=uuid.uuid4()
        ).state
    )


def returning(row):
    return lambda: cancellation.process(row.pk)


def test_a_reward_in_flight_keeps_the_fee_when_the_cancellation_arrives(world, monkeypatch, observer):
    event, row = accepted(world)

    def cancelled_then_returned():
        cancel_event(event, world.admin)
        return cancellation.process(row.pk)

    results = pause_race(
        monkeypatch,
        observer,
        completing(world.sqm, row),
        cancelled_then_returned,
        owner=rewards,
        name="reward_locked",
    )
    assert results["first"] == ("ok", "REWARDED") and results["second"] == ("ok", "NOTHING")
    assert stored(row) == ("REWARDED", 1, 0)


def test_a_fee_return_in_flight_refuses_the_reward(world, monkeypatch, observer):
    event, row = accepted(world)
    committed(lambda: cancel_event(event, world.admin))
    results = pause_race(
        monkeypatch,
        observer,
        returning(row),
        completing(world.sqm, row),
        owner=lifecycle,
        name="lock_for_update",
    )
    assert results["first"] == ("ok", "ENDED") and results["second"][:2] == ("refused", 409)
    assert stored(row) == ("FAILED", 0, 1)


@pytest.mark.parametrize("sweep_first", [False, True])
def test_the_fee_return_and_the_deadline_sweep_never_keep_the_fee(
    world, monkeypatch, observer, _clock, sweep_first
):
    event, row = accepted(world)
    committed(lambda: cancel_event(event, world.admin))
    _clock.add("first" if sweep_first else "second")
    first, second = (sweep.fail_due, returning(row)) if sweep_first else (returning(row), sweep.fail_due)
    results = pause_race(
        monkeypatch,
        observer,
        first,
        second,
        owner=lifecycle,
        name="lock_for_update",
        second_blocks=sweep_first,  # the sweep skips a locked row; the fee return waits for one
    )
    assert results["second" if sweep_first else "first"] == ("ok", "ENDED")
    assert stored(row) == ("FAILED", 0, 1)


def test_two_fee_returns_of_one_cancellation_return_once(world, monkeypatch, observer):
    event, row = accepted(world)
    committed(lambda: cancel_event(event, world.admin))
    results = pause_race(
        monkeypatch,
        observer,
        returning(row),
        returning(row),
        owner=lifecycle,
        name="lock_for_update",
    )
    assert results["first"] == ("ok", "ENDED") and results["second"] == ("ok", "NOTHING")
    assert committed(returning(row)) == "NOTHING"
    assert stored(row) == ("FAILED", 0, 1)
