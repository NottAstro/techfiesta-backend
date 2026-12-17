# ruff: noqa: F811  (fixtures imported by name)
"""4.9 follow-ups: a LIVE event is still attended (S-1), a pending team invitation is still a way in (S-2), no
review offered where none can be made (N-1), and no fee for a held registration that cannot be confirmed
(N-2)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.challenges import monitor
from apps.challenges.models import AssignmentState as S
from apps.challenges.models import ChallengeAssignment
from apps.events.models import RegisterableEvent
from apps.sidequest import clock
from tests.challenges.assignment_world import entries_of, reload, trigger_of
from tests.challenges.test_conditions import (  # noqa: F401
    accepted,
    at,
    needs,
    private_media,
    world,
)
from tests.registrations.conftest import _fake_gateway, settled, team_on  # noqa: F401
from tests.registrations.team_world import (
    client_for,
    make_team,
    mark_paid,
    person,
    send,
    slot_of,
    team_event,
)
from tests.registrations.test_confirmation import start
from tests.sidequest.world import signed_in

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-CHL-11e", "FR-CHL-19", scope="infrastructure"),
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]

FEE = {"is_free": False, "acceptance_fee": 5}


def change(event, **columns) -> None:
    RegisterableEvent.objects.filter(pk=event.pk).update(**columns)


def passed() -> dict:
    return {"roster_lock_at": timezone.now() - timedelta(days=2)}


def invited(world, **event_over):
    """A participant with a pending invitation to the only team of an event."""
    event = team_event(opens_in=timedelta(days=-3), **event_over)
    who = world.registered()
    leader = person()
    team, _ = make_team(leader, event, [who.sap_id or who.unique_user_id])
    return who, event, team


def draw(world, who, event, **over) -> bool:
    world.pool(needs(event, **over))
    who, _ = world.approved(who)
    from apps.challenges import assignment

    assignment.process(trigger_of(who).pk)
    return ChallengeAssignment.objects.filter(participant=who).exists()


def assert_refused(world, who, row) -> None:
    body = world.act(who, row, "accept", status=409)
    assert body["reason"] == "NO_LONGER_COMPLETABLE"
    assert reload(row).state == S.ASSIGNED and entries_of(row) == []


# --- S-2: a pending team invitation -------------------------------------------------------------------------

SHUT = {"closed": {"state": "REGISTRATION_CLOSED"}, "full": {}}


@pytest.mark.parametrize("why", list(SHUT))
def test_an_invitee_is_drawn_although_registration_is_shut(world, why):
    who, event, _ = invited(world, **({"capacity": 1} if why == "full" else {}))
    change(event, **SHUT[why]) if SHUT[why] else None
    assert draw(world, who, event)


@pytest.mark.parametrize("why", list(SHUT))
def test_an_invitee_may_accept_although_registration_is_shut(world, why):
    event = team_event(opens_in=timedelta(days=-3), capacity=1 if why == "full" else None)
    world.pool(needs(event, **FEE))
    who, row = world.assigned()
    make_team(person(), event, [who.sap_id or who.unique_user_id])
    if SHUT[why]:
        change(event, **SHUT[why])
    world.act(who, row, "accept")
    assert reload(row).state == S.COMPLETION_PENDING


@pytest.mark.parametrize("why", ["roster_locked", "declined"])
def test_an_invitation_that_cannot_be_accepted_does_not_count(world, why):
    event = team_event(opens_in=timedelta(days=-3))
    world.pool(needs(event, **FEE))
    who, row = world.assigned()
    team, _ = make_team(person(), event, [who.sap_id or who.unique_user_id])
    change(event, state="REGISTRATION_CLOSED")
    if why == "declined":
        ref = slot_of(team, who).ref
        done = send(client_for(who), "POST", f"/api/invitations/{ref}/decline", {})
        assert done.status_code == 200, done.content
    else:
        change(event, **passed())
    assert_refused(world, who, row)


def test_an_invitee_is_not_drawn_where_the_roster_locks_before_the_acceptance_deadline(world):
    who, event, _ = invited(world)
    change(event, state="REGISTRATION_CLOSED", roster_lock_at=clock.instant() + timedelta(minutes=10))
    assert not draw(world, who, event)


def test_an_invitation_does_not_help_a_challenge_the_participant_must_pay_for(world):
    who, event, _ = invited(world)  # the leader pays (CL-21)
    change(event, state="REGISTRATION_CLOSED")
    assert not draw(world, who, event, paid=True)


# --- N-1: the review queue ----------------------------------------------------------------------------------


def test_no_review_is_offered_while_the_payment_is_open(world):
    event = world.event_row(paid=True)
    _, row = accepted(world, event, paid=True, method="STAFF_VERIFIED")
    assert row.state == S.PAYMENT_PENDING
    assert monitor.detail(world.sqm, row, clock.instant())["can_review"] is False


def test_a_staff_review_is_offered_once_completion_is_pending(world):
    event = world.event_row()
    _, row = accepted(world, event, method="STAFF_VERIFIED")
    assert row.state == S.COMPLETION_PENDING
    assert monitor.detail(world.sqm, row, clock.instant())["can_review"] is True


# --- N-2: a held registration that can no longer be confirmed -----------------------------------------------


@pytest.mark.parametrize("why", ["finished", "schedule_over"])
def test_no_fee_for_an_unpaid_registration_of_a_finished_event(world, why):
    event = world.event_row(paid=True)
    world.pool(needs(event, **FEE))
    who, row = world.assigned()
    start(signed_in(who).client, [event], 10000)
    if why == "finished":
        change(event, state="RESULTS_PENDING")
    else:
        from datetime import time

        from apps.events.models import ScheduleSlot
        from apps.festival.models import PlatformSettings

        PlatformSettings.objects.filter(pk=1).update(
            festival_start_date=clock.ist_date(clock.instant()) - timedelta(days=2)
        )
        ScheduleSlot.objects.create(event=event, day_id=1, starts_at=time(9), ends_at=time(10))
    assert_refused(world, who, row)


@pytest.mark.parametrize("paid", [False, True], ids=["awaiting_payment", "pending_team_confirmation"])
def test_no_fee_for_a_held_team_registration_after_the_roster_lock(world, paid):
    event = team_event(opens_in=timedelta(days=-3))
    world.pool(needs(event, **FEE))
    who, row = world.assigned()
    team, _ = make_team(who, event, [person().sap_id])
    if paid:
        mark_paid(team)
    change(event, **passed())
    assert_refused(world, who, row)


def test_a_held_team_registration_before_the_lock_is_still_charged(world):
    event = team_event(opens_in=timedelta(days=-3))
    world.pool(needs(event, **FEE))
    who, row = world.assigned()
    make_team(who, event, [person().sap_id])
    world.act(who, row, "accept")
    assert reload(row).state == S.COMPLETION_PENDING


def test_an_invitation_to_a_live_event_is_no_way_in(world):
    event = team_event(opens_in=timedelta(days=-3))
    world.pool(needs(event, **FEE))
    who, row = world.assigned()
    make_team(person(), event, [who.sap_id or who.unique_user_id])
    change(event, state="LIVE")
    assert_refused(world, who, row)
