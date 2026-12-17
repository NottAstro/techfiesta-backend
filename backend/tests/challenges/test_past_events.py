# ruff: noqa: S101
"""4.9b re-review: a challenge whose required event has already happened is never drawn (FR-CHL-11e, B-38),
with or without a registration. A late approval (ED-C28) is how a Day-1 event is reached on a later day."""

from __future__ import annotations

from datetime import time

import pytest

from apps.challenges import assignment
from apps.challenges.models import ChallengeAssignment
from apps.events.models import RegisterableEvent, ScheduleSlot
from apps.festival.models import PlatformSettings
from apps.sidequest import clock
from tests.challenges.assignment_world import ChallengeWorld, definition, entries_of, trigger_of
from tests.sidequest.world import ist

pytestmark = pytest.mark.django_db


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


def slot(event, day: int, starts: int = 11, ends: int | None = 12) -> None:
    ScheduleSlot.objects.create(
        event=event, day_id=day, starts_at=time(starts), ends_at=None if ends is None else time(ends)
    )


def drawn(world, at, event, *, registration: bool = False, day: int = 2, hour: int = 10) -> bool:
    """A Day-1 submission approved on `day`, with one Day-1 challenge that needs `event`."""
    world.pool(
        definition(
            requires_registration=registration,
            required_event_id=event.pk,
            verification_method="AUTOMATIC" if registration else "STAFF_VERIFIED",
        )
    )
    who, attempt = world.submitted()
    at(day, hour, 0)
    world.review(attempt)
    assignment.process_due()
    made = ChallengeAssignment.objects.filter(participant=who).exists()
    if not made:
        assert trigger_of(who).skip_reason == "NO_ELIGIBLE_CHALLENGE"
    return made


@pytest.mark.srs("FR-CHL-11e", scope="infrastructure")
@pytest.mark.parametrize("registration", [False, True])
def test_an_event_past_its_schedule_is_not_drawn(world, at, registration):
    event = world.event_row()
    slot(event, 1)
    assert not drawn(world, at, event, registration=registration)


@pytest.mark.srs("FR-CHL-11e", scope="infrastructure")
def test_an_event_that_ended_earlier_the_same_day_is_not_drawn(world, at):
    event = world.event_row()
    slot(event, 1)
    assert not drawn(world, at, event, day=1, hour=13)


@pytest.mark.srs("FR-CHL-11e", scope="infrastructure")
@pytest.mark.parametrize("state", ["RESULTS_PENDING", "ADMIN_FINALIZED", "SETTLED"])
def test_a_finished_event_is_not_drawn(world, at, state):
    event = world.event_row()
    slot(event, 3)
    RegisterableEvent.objects.filter(pk=event.pk).update(state=state)
    assert not drawn(world, at, event)


@pytest.mark.srs("FR-CHL-11e", scope="infrastructure")
@pytest.mark.parametrize(
    "slots",
    [[(2, 11, 12)], [(1, 11, 12), (3, 11, 12)], [(2, 9, None)], []],
    ids=["later_today", "another_day_left", "onwards_today", "no_schedule"],
)
def test_an_event_still_ahead_is_drawn(world, at, slots):
    event = world.event_row()
    for day, starts, ends in slots:
        slot(event, day, starts, ends)
    assert drawn(world, at, event)


@pytest.mark.srs("FR-CHL-11e", scope="infrastructure")
@pytest.mark.parametrize("registration", [False, True])
def test_a_multi_day_live_event_is_drawn_unless_it_needs_a_registration(world, at, registration):
    event = world.event_row()
    slot(event, 1)
    slot(event, 3)
    RegisterableEvent.objects.filter(pk=event.pk).update(state="LIVE")
    assert drawn(world, at, event, registration=registration) is not registration


def minimum_window(minutes: int) -> None:
    PlatformSettings.objects.filter(pk=1).update(challenge_min_window_minutes=minutes)


@pytest.mark.srs("FR-CHL-11e", scope="infrastructure")
@pytest.mark.parametrize("minimum, expected", [(90, False), (60, True)], ids=["too_short", "just_enough"])
def test_a_live_event_about_to_end_is_not_drawn(world, at, minimum, expected):
    event = world.event_row()
    slot(event, 1, 10, 12)
    RegisterableEvent.objects.filter(pk=event.pk).update(state="LIVE")
    minimum_window(minimum)
    assert drawn(world, at, event, day=1, hour=11) is expected


@pytest.mark.srs("FR-CHL-11e", scope="infrastructure")
def test_a_live_event_about_to_end_is_not_accepted(world, at):
    event = world.event_row()
    slot(event, 1, 10, 11)
    world.pool(definition(required_event_id=event.pk, is_free=False, acceptance_fee=5))
    who, row = world.assigned()
    RegisterableEvent.objects.filter(pk=event.pk).update(state="LIVE")
    minimum_window(90)
    body = world.act(who, row, "accept", status=409)
    assert body["reason"] == "NO_LONGER_COMPLETABLE"
    assert entries_of(row) == []
