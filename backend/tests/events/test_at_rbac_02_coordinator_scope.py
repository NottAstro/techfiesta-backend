# ruff: noqa: S101  (test assertions)
"""AT-RBAC-02: an Event Coordinator edits an event outside their assigned scope -> FORBIDDEN (SRS FR-RBAC-6;
plan §12 AT-RBAC-02; E-9 to E-12; SD-103 O-2; SD-106 (4))."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.accounts.services import staff_accounts
from apps.events.models import EventState, RegisterableEvent
from tests.events.helpers import (
    EVENTS,
    advance,
    client_for,
    coordinator_on,
    create_event,
    event_url,
    make_account,
    ready_fields,
    refused,
    send,
    set_festival,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

SLOT = {"day": 1, "start": "10:00", "end": "11:00", "venue": "Room 1", "note": None}


def _scenario():
    """An Admin, and a Coordinator assigned to A (REGISTRATION_OPEN) and not to B."""
    admin_account = make_account(Role.ADMIN)
    admin = client_for(admin_account)
    set_festival(admin)
    a = advance(admin, create_event(admin, **ready_fields()), "PUBLISHED", "REGISTRATION_OPEN")
    b = advance(admin, create_event(admin, **ready_fields()), "PUBLISHED", "REGISTRATION_OPEN")
    account, coordinator = coordinator_on(admin, a)
    a = send(admin, "GET", event_url(a["id"])).json()["event"]  # the assignment bumped the version
    return admin_account, admin, a, b, account, coordinator


def put(client, event, slots=(SLOT,)):
    return send(
        client,
        "PUT",
        event_url(event["id"], "/schedule"),
        {"version": event["version"], "slots": list(slots)},
    )


@pytest.mark.srs("AT-RBAC-02")
@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_a_coordinator_is_forbidden_on_an_unassigned_event_and_limited_to_the_schedule_on_their_own():
    """Mutation caught: judge scope on the role alone (the Coordinator would reach B), or open PATCH to a
    Coordinator (O-2)."""
    _, admin, a, b, _, coordinator = _scenario()
    for method, suffix, body in (
        ("GET", "", None),
        ("GET", "/blockers", None),
        ("GET", "/staff", None),
        ("PUT", "/schedule", {"version": b["version"], "slots": [SLOT]}),
    ):
        response = send(coordinator, method, event_url(b["id"], suffix), body)
        assert refused(response, status=403, code="FORBIDDEN"), (method, suffix)
    listed = coordinator.get(EVENTS).json()
    assert [e["id"] for e in listed["results"]] == [a["id"]] and listed["count"] == 1
    assert send(coordinator, "GET", event_url(a["id"])).status_code == 200
    assert (
        send(coordinator, "PATCH", event_url(a["id"]), {"version": a["version"], "title": "x"}).status_code
        == 403
    )
    for suffix, body in (
        ("/transition", {"to": "REGISTRATION_CLOSED", "expected_state": a["state"], "reason": "x"}),
        ("/archive", {"version": a["version"], "reason": "x"}),
    ):
        assert send(coordinator, "POST", event_url(a["id"], suffix), body).status_code == 403
    assert put(coordinator, a).status_code == 200
    refused(send(coordinator, "GET", event_url(999_999)), status=404, code="NOT_FOUND")
    assert RegisterableEvent.objects.get(pk=b["id"]).version == b["version"]  # B was never touched


@pytest.mark.srs("AT-RBAC-02")
@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_after_unassignment_the_next_request_on_the_event_is_forbidden():
    _, admin, a, _, account, coordinator = _scenario()
    assert send(coordinator, "GET", event_url(a["id"])).status_code == 200
    row = send(admin, "GET", event_url(a["id"], "/staff")).json()["staff"][0]
    assert (
        send(admin, "POST", event_url(a["id"], f"/staff/{row['assignment_id']}/remove"), {}).status_code
        == 200
    )
    assert refused(send(coordinator, "GET", event_url(a["id"])), status=403, code="FORBIDDEN")
    assert put(coordinator, a).status_code == 403
    assert coordinator.get(EVENTS).json()["count"] == 0


@pytest.mark.srs("AT-RBAC-02")
@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_after_demotion_the_session_has_ended_and_a_new_sign_in_is_forbidden_on_the_event():
    """H M-3: Phase 2 ends the demoted account's sessions (NFR-SEC-2), so the next request is 401."""
    admin_account, _, a, _, account, coordinator = _scenario()
    staff_accounts.change_role(
        account.pk,
        role=Role.VOLUNTEER,
        reason="Moved to floor duty",
        actor=admin_account,
        source_address=None,
    )
    assert refused(send(coordinator, "GET", event_url(a["id"])), status=401, code="AUTHENTICATION_REQUIRED")
    assert put(coordinator, a).status_code == 401
    again = client_for(account)  # signing in again as a Volunteer
    assert refused(send(again, "GET", event_url(a["id"])), status=403, code="FORBIDDEN")
    assert put(again, a).status_code == 403


@pytest.mark.srs("AT-RBAC-02")
@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_after_suspension_the_session_has_ended():
    admin_account, _, a, _, account, coordinator = _scenario()
    staff_accounts.suspend(account.pk, reason="Leave", actor=admin_account, source_address=None)
    assert refused(send(coordinator, "GET", event_url(a["id"])), status=401, code="AUTHENTICATION_REQUIRED")


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
@pytest.mark.parametrize(
    ("state", "allowed"),
    [
        (EventState.DRAFT, True),
        (EventState.PUBLISHED, True),
        (EventState.REGISTRATION_OPEN, True),
        (EventState.REGISTRATION_CLOSED, True),
        (EventState.LIVE, False),
        (EventState.RESULTS_PENDING, False),
    ],
)
def test_a_coordinators_schedule_edit_ends_when_the_event_goes_live(state, allowed):
    """SD-106 (4). Mutation caught: leave the Coordinator window open through LIVE."""
    admin = client_for(make_account(Role.ADMIN))
    set_festival(admin)
    event = create_event(admin, **ready_fields())
    if state != EventState.DRAFT:
        RegisterableEvent.objects.filter(pk=event["id"]).update(
            state=state, first_published_at="2027-01-01T00:00:00Z"
        )
    account, coordinator = coordinator_on(admin, event)
    current = send(coordinator, "GET", event_url(event["id"])).json()["event"]
    response = put(coordinator, current)
    if allowed:
        assert response.status_code == 200, response.content
    else:
        assert refused(response)["errors"] == {
            "slots": "Only an Admin can change the schedule once the event is live."
        }
    # an Admin still edits it after LIVE
    fresh = send(admin, "GET", event_url(event["id"])).json()["event"]
    assert put(admin, fresh, [{**SLOT, "venue": "Admin room"}]).status_code == 200


def test_a_coordinator_who_is_not_assigned_is_refused_on_a_live_event_before_anything_else():
    admin = client_for(make_account(Role.ADMIN))
    set_festival(admin)
    event = create_event(admin, **ready_fields())
    RegisterableEvent.objects.filter(pk=event["id"]).update(
        state=EventState.LIVE, first_published_at="2027-01-01T00:00:00Z"
    )
    stranger = client_for(make_account(Role.EVENT_COORDINATOR))
    assert refused(put(stranger, event), status=403, code="FORBIDDEN")
