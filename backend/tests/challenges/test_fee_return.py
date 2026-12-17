"""ED-C34 (owner, 17 December): when the organisers cancel the event a challenge requires, an accepted
challenge ends without reward and its fee comes back once, as a linked REVERSAL entry."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.challenges import cancellation, conditions, sweep, verification, worker
from apps.challenges.models import AssignmentState as S
from apps.core.errors import ApiError
from apps.events.models import EventState, RegisterableEvent
from apps.ledger import verify as ledger_verify
from apps.ledger.models import LedgerEntry
from apps.sidequest import clock
from tests.challenges.assignment_world import ChallengeWorld, cid, definition, entries_of, reload
from tests.registrations.cancel_world import cancel_event
from tests.sidequest.world import ist

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-CHL-23", scope="infrastructure")]


@pytest.fixture(autouse=True)
def at(monkeypatch):
    state = {"moment": ist(1, 10, 0)}
    monkeypatch.setattr(clock, "instant", lambda: state["moment"])

    def move(day: int = 1, hour: int = 10, minute: int = 0):
        state["moment"] = ist(day, hour, minute)

    return move


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


@pytest.fixture
def world(db):
    return ChallengeWorld()


def accepted(world, **over):
    event = world.event_row()
    terms = {"is_free": False, "acceptance_fee": 5, "required_event_id": event.pk, **over}
    world.pool(definition(**terms))
    who, row = world.assigned()
    world.act(who, row, "accept")
    return event, who, reload(row)


def returns_of(row) -> list[tuple[str, int]]:
    found = LedgerEntry.objects.filter(linked_entry_id=row.acceptance_fee_entry_id or -1)
    return [(e.type, e.amount) for e in found]


def balance(who) -> int:
    return LedgerEntry.objects.filter(participant=who).order_by("-seq").first().balance_after


def assert_returned(row, *, reason: str = "EVENT_CANCELLED") -> None:
    row = reload(row)
    assert (row.state, row.failure_reason, row.reward_entry_id) == (S.FAILED, reason, None)
    assert returns_of(row) == [("REVERSAL", 5)]
    assert entries_of(row) == [("CHALLENGE_ACCEPT_FEE", 5)]  # the fee entry itself is untouched


def test_a_cancelled_event_returns_the_fee_once_and_ends_the_challenge(world):
    event, who, row = accepted(world)
    before = balance(who)
    cancel_event(event)
    assert worker.process_due()["cancelled"] == 1
    assert_returned(row)
    assert balance(who) == before + 5
    assert worker.process_due()["cancelled"] == 0
    assert cancellation.process(row.pk) == "NOTHING"
    assert_returned(row)
    assert ledger_verify.problems(strict_corrections=True) == []


def test_a_free_challenge_ends_with_no_entry(world):
    event, _, row = accepted(world, is_free=True, acceptance_fee=None)
    cancel_event(event)
    worker.process_due()
    assert (reload(row).state, entries_of(row)) == (S.FAILED, [])


def test_an_event_that_only_ended_keeps_todays_behaviour(world, at):
    event, _, row = accepted(world)
    RegisterableEvent.objects.filter(pk=event.pk).update(state=EventState.RESULTS_PENDING)
    assert worker.process_due()["cancelled"] == 0
    at(1, 13)
    assert sweep.fail_due() == 1
    assert (reload(row).failure_reason, returns_of(row)) == ("DEADLINE_PASSED", [])


def test_the_deadline_sweep_leaves_a_cancelled_events_challenge_to_the_fee_return(world, at):
    event, _, row = accepted(world)
    cancel_event(event)
    at(1, 13)
    assert sweep.fail_due() == 0 and reload(row).state == S.COMPLETION_PENDING
    worker.process_due()
    assert_returned(row)


def test_a_cancellation_after_the_deadline_returns_nothing(world, at):
    event, _, row = accepted(world)
    RegisterableEvent.objects.filter(pk=event.pk).update(  # the marker is written once, so set directly
        cancelled_at=row.completion_deadline + timedelta(hours=1),
        cancelled_by=world.admin,
        cancel_reason="Late",
    )
    at(1, 14)
    assert worker.process_due()["cancelled"] == 0
    assert sweep.fail_due() == 1
    worker.process_due()
    assert (reload(row).failure_reason, returns_of(row)) == ("DEADLINE_PASSED", [])


def test_a_challenge_already_failed_at_its_deadline_after_a_cancellation_is_repaid(world, at, monkeypatch):
    event, _, row = accepted(world)
    cancel_event(event)
    monkeypatch.setattr(conditions, "_DEFERRALS", [])  # as before this was built
    at(1, 13)
    assert sweep.fail_due() == 1
    assert worker.process_due()["cancelled"] == 1
    assert_returned(row, reason="DEADLINE_PASSED")
    assert worker.process_due()["cancelled"] == 0


def test_neither_a_reviewer_nor_the_participant_can_settle_it_first(world):
    event, who, row = accepted(world)
    cancel_event(event)
    assert world.act(who, row, "reject", status=409)["reason"] == "EVENT_CANCELLED"
    for decision in ("COMPLETE", "FAIL"):
        with pytest.raises(ApiError) as refused:
            verification.verify(
                actor=world.sqm, ref=row.ref, decision=decision, reason="Seen", correlation_id=cid()
            )
        assert refused.value.status == 409
    worker.process_due()
    assert_returned(row)


def test_an_automatic_challenge_met_before_the_cancellation_gives_no_reward(world):
    event, _, row = accepted(world, verification_method="AUTOMATIC", requires_registration=True)
    cancel_event(event)
    worker.evaluate(row.pk)
    worker.process_due()
    assert_returned(row)


def test_a_challenge_never_accepted_is_left_alone(world):
    event = world.event_row()
    world.pool(definition(is_free=False, acceptance_fee=5, required_event_id=event.pk))
    _, row = world.assigned()
    cancel_event(event)
    assert worker.process_due()["cancelled"] == 0
    assert reload(row).state == S.ASSIGNED
