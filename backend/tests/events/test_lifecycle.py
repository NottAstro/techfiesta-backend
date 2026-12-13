# ruff: noqa: S101  (test assertions)
"""The lifecycle engine, readiness guards and the FR-CFG-17 blocker registry (SRS §4.6, FR-CFG-16, FR-CFG-17;
plan §5; E-13, E-14, E-18, E-21; SD-103 O-3; SD-106 (6))."""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.events import blockers, lifecycle
from apps.events.blockers import Blocker
from apps.events.models import EventEligibleCampus, EventState, ParentExhibit, RegisterableEvent
from tests.events.helpers import (
    admin_client,
    advance,
    audit_rows,
    client_for,
    create_event,
    event_url,
    exhibit,
    go,
    make_account,
    make_campus,
    make_category,
    moment,
    ready_fields,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

S = EventState
ALLOWED = {
    (S.DRAFT, S.PUBLISHED),
    (S.PUBLISHED, S.REGISTRATION_OPEN),
    (S.REGISTRATION_OPEN, S.REGISTRATION_CLOSED),
    (S.REGISTRATION_OPEN, S.PUBLISHED),  # FR-CFG-16 backward
    (S.REGISTRATION_CLOSED, S.REGISTRATION_OPEN),  # FR-CFG-16 backward ("reopen")
    (S.REGISTRATION_CLOSED, S.LIVE),
}
PAIRS = [(a, b) for a in EventState.values for b in EventState.values]


@pytest.fixture(autouse=True)
def clean_registry():
    """No provider registered by a test outlives it."""
    saved = {k: list(v) for k, v in blockers._PROVIDERS.items()}
    yield
    blockers._PROVIDERS.clear()
    blockers._PROVIDERS.update(saved)


def _event_in(client, state: str, **fields) -> dict:
    """An event whose stored state is `state` (a state past REGISTRATION_CLOSED is set directly: the
    transitions into it belong to 4.6f)."""
    event = create_event(client, **ready_fields(**fields))
    if state != S.DRAFT:
        RegisterableEvent.objects.filter(pk=event["id"]).update(
            state=state, first_published_at=timezone.now()
        )
        event = send(client, "GET", event_url(event["id"])).json()["event"]
    return event


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
@pytest.mark.parametrize(("source", "target"), PAIRS)
def test_every_pair_of_states_the_six_allowed_moves_succeed_and_every_other_is_refused(source, target):
    """Mutation caught: add an edge to `TRANSITIONS` (PUBLISHED -> DRAFT, LIVE -> CLOSED, ...)."""
    client = admin_client()
    event = _event_in(client, source)
    response = go(client, event, target, "A good reason")
    if (source, target) in ALLOWED:
        assert response.status_code == 200, response.content
        body = response.json()["event"]
        assert body["state"] == target and body["version"] == event["version"] + 1
        row = audit_rows(AuditAction.EVENT_STATE_CHANGED, event).get()
        assert (row.previous_status, row.new_status, row.reason) == (source, target, "A good reason")
        assert row.metadata == {"expected_state": source}
    else:
        assert "to" in refused(response)["errors"]
        assert RegisterableEvent.objects.get(pk=event["id"]).state == source
        assert not audit_rows(AuditAction.EVENT_STATE_CHANGED, event).exists()


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
def test_a_move_from_live_onward_names_its_own_endpoint():
    """Deliberate change (4.6f RF-3): the "arrives with a later release" refusals became refusals that name
    the endpoint of the edge (results, finalise, unfinalise, settle, unsettle); the generic move never
    makes one of these edges."""
    client = admin_client()
    live = _event_in(client, S.LIVE)
    assert refused(go(client, live, S.RESULTS_PENDING))["errors"] == {
        "to": "Submit the event's results to move it to RESULTS_PENDING."
    }
    pending = _event_in(client, S.RESULTS_PENDING)
    assert refused(go(client, pending, S.ADMIN_FINALIZED))["errors"] == {
        "to": "Finalise the event's results to move it to ADMIN_FINALIZED."
    }
    finalised = _event_in(client, S.ADMIN_FINALIZED)
    assert refused(go(client, finalised, S.RESULTS_PENDING))["errors"] == {
        "to": "Unfinalise the event's results to move it back to RESULTS_PENDING."
    }
    assert refused(go(client, finalised, S.SETTLED))["errors"] == {
        "to": "Settle the event to move it to SETTLED."
    }
    settled = _event_in(client, S.SETTLED)
    assert refused(go(client, settled, S.ADMIN_FINALIZED))["errors"] == {
        "to": "Unsettle the event to move it back to ADMIN_FINALIZED."
    }
    for event in (live, pending, finalised, settled):
        assert not audit_rows(AuditAction.EVENT_STATE_CHANGED, event).exists()


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
@pytest.mark.parametrize("reason", [None, "", "   "])
def test_every_move_needs_a_reason(reason):
    """SD-106 (6). Mutation caught: make the reason optional for a forward move."""
    client = admin_client()
    event = create_event(client, **ready_fields())
    body = {"to": "PUBLISHED", "expected_state": "DRAFT"}
    if reason is not None:
        body["reason"] = reason
    errors = refused(send(client, "POST", event_url(event["id"], "/transition"), body))["errors"]
    assert "reason" in errors
    assert RegisterableEvent.objects.get(pk=event["id"]).state == S.DRAFT


def test_a_stale_expected_state_is_409_and_names_the_current_state():
    client = admin_client()
    event = create_event(client, **ready_fields())
    body = {"to": "PUBLISHED", "expected_state": "REGISTRATION_OPEN", "reason": "x"}
    stale = refused(send(client, "POST", event_url(event["id"], "/transition"), body), status=409)
    assert stale["errors"] == {"expected_state": "The event is now DRAFT."}


def test_a_target_or_expected_state_that_is_not_a_state_is_refused_at_its_field():
    client = admin_client()
    event = create_event(client)
    body = {"to": "NOWHERE", "expected_state": "ELSEWHERE", "reason": "x"}
    errors = refused(send(client, "POST", event_url(event["id"], "/transition"), body))["errors"]
    assert set(errors) == {"to", "expected_state"}


def test_an_archived_event_cannot_move():
    client = admin_client()
    event = create_event(client, **ready_fields())
    send(client, "POST", event_url(event["id"], "/archive"), {"version": 1, "reason": "Old"})
    archived = send(client, "GET", event_url(event["id"])).json()["event"]
    assert refused(go(client, archived, S.PUBLISHED))["errors"] == {"event": lifecycle.ARCHIVED_MESSAGE}


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
def test_first_published_at_is_set_by_the_first_publication_and_never_changed():
    client = admin_client()
    event = create_event(client, **ready_fields())
    assert event["first_published_at"] is None
    opened = advance(client, event, S.PUBLISHED, S.REGISTRATION_OPEN)
    first = opened["first_published_at"]
    assert first is not None
    back = advance(client, opened, S.PUBLISHED)
    again = advance(
        client, back, S.REGISTRATION_OPEN, S.REGISTRATION_CLOSED, S.REGISTRATION_OPEN, S.PUBLISHED
    )
    assert back["first_published_at"] == again["first_published_at"] == first


# --- Readiness (§5.3) --------------------------------------------------------------------------------------


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
def test_publishing_needs_a_category_and_names_the_field():
    client = admin_client()
    event = create_event(client)
    errors = refused(go(client, event, S.PUBLISHED))["errors"]
    assert errors == {"category_id": "Choose a category before publishing."}


def test_publishing_needs_a_live_exhibit():
    admin = make_account(Role.ADMIN)
    client = client_for(admin)
    parent = exhibit(client)
    event = create_event(client, **ready_fields(exhibit_id=parent["id"]))
    ParentExhibit.objects.filter(pk=parent["id"]).update(archived_at=timezone.now(), archived_by=admin)
    errors = refused(go(client, event, S.PUBLISHED))["errors"]
    assert errors == {"exhibit_id": "The exhibit is archived. Restore it first, or move the event."}


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
def test_opening_needs_both_window_timestamps_and_a_future_close():
    client = admin_client()
    bare = advance(client, create_event(client, category_id=make_category().pk), S.PUBLISHED)
    errors = refused(go(client, bare, S.REGISTRATION_OPEN))["errors"]
    assert set(errors) == {"registration_opens_at", "registration_closes_at"}
    past = advance(
        client,
        create_event(
            client,
            category_id=make_category().pk,
            registration_opens_at=moment(-10),
            registration_closes_at=moment(-1),
        ),
        S.PUBLISHED,
    )
    assert refused(go(client, past, S.REGISTRATION_OPEN))["errors"] == {
        "registration_closes_at": "Registration must close in the future."
    }


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
def test_a_team_event_needs_a_roster_lock_to_open_but_a_solo_event_does_not():
    """FR-TEAM-40 "must set"; SD-106 (3): only its presence is checked, never its position."""
    client = admin_client()
    team = {"participation_mode": "TEAM", "min_team_size": 2, "max_team_size": 4}
    without = advance(client, create_event(client, **ready_fields(**team)), S.PUBLISHED)
    assert set(refused(go(client, without, S.REGISTRATION_OPEN))["errors"]) == {"roster_lock_at"}
    early = ready_fields(**team, roster_lock_at=moment(0.5))  # before the close: allowed (SD-106 (3))
    with_lock = advance(client, create_event(client, **early), S.PUBLISHED, S.REGISTRATION_OPEN)
    assert with_lock["state"] == S.REGISTRATION_OPEN
    solo = advance(client, create_event(client, **ready_fields()), S.PUBLISHED, S.REGISTRATION_OPEN)
    assert solo["roster_lock_at"] is None


def test_a_required_option_needs_an_active_option_to_open():
    client = admin_client()
    event = advance(client, create_event(client, **ready_fields(option_required=True)), S.PUBLISHED)
    assert set(refused(go(client, event, S.REGISTRATION_OPEN))["errors"]) == {"options"}
    event = send(
        client, "PATCH", event_url(event["id"]), {"version": event["version"], "options": [{"title": "Solo"}]}
    )
    assert advance(client, event.json()["event"], S.REGISTRATION_OPEN)["state"] == S.REGISTRATION_OPEN


def test_opening_is_refused_while_a_prerequisite_event_is_archived():
    client = admin_client()
    prerequisite = create_event(client)
    event = create_event(client, **ready_fields(eligibility={"prior_event_ids": [prerequisite["id"]]}))
    event = advance(client, event, S.PUBLISHED)
    send(client, "POST", event_url(prerequisite["id"], "/archive"), {"version": 1, "reason": "Dropped"})
    errors = refused(go(client, event, S.REGISTRATION_OPEN))["errors"]
    assert set(errors) == {"eligibility.prior_event_ids"}


def test_opening_is_refused_when_a_campus_restriction_admits_externals():
    client = admin_client()
    campus = make_campus()
    event = create_event(
        client, **ready_fields(eligibility={"participant_types": ["NMIMS"], "campus_ids": [campus.pk]})
    )
    event = advance(client, event, S.PUBLISHED)
    RegisterableEvent.objects.filter(pk=event["id"]).update(allow_external=True)  # a state the API refuses
    assert EventEligibleCampus.objects.filter(event_id=event["id"]).exists()
    assert set(refused(go(client, event, S.REGISTRATION_OPEN))["errors"]) == {"eligibility.campus_ids"}


# --- O-3: nothing moves on a timer -------------------------------------------------------------------------


@pytest.mark.srs("FR-CFG-16", scope="infrastructure")
def test_no_periodic_task_touches_an_events_state_and_a_passed_window_leaves_it_alone():
    """SD-103 O-3. Mutation caught: a beat task (or an events task module) that closes events by time."""
    # Deliberate change (4.6d1 RL-4): `registrations.cancel_event_registrations` ends the registrations of an
    # event an Admin cancelled; it never changes an event's state (the database trigger forbids it).
    tasks = [e["task"] for e in settings.CELERY_BEAT_SCHEDULE.values()]
    assert not re.search(
        "event", " ".join(t for t in tasks if t != "registrations.cancel_event_registrations")
    )
    assert not (Path(settings.BASE_DIR) / "apps" / "events" / "tasks.py").exists()
    client = admin_client()
    event = advance(client, create_event(client, **ready_fields()), S.PUBLISHED, S.REGISTRATION_OPEN)
    now = timezone.now()
    RegisterableEvent.objects.filter(pk=event["id"]).update(
        registration_opens_at=now - timedelta(days=20), registration_closes_at=now - timedelta(days=10)
    )
    stored = RegisterableEvent.objects.get(pk=event["id"])
    assert not lifecycle.registration_window_open(stored, now)
    assert send(client, "GET", event_url(event["id"])).json()["event"]["state"] == S.REGISTRATION_OPEN


def test_the_registration_window_is_open_from_the_opening_up_to_but_not_including_the_close():
    now = timezone.now()
    event = RegisterableEvent(registration_opens_at=now - timedelta(hours=1), registration_closes_at=now)
    assert not lifecycle.registration_window_open(event, now)
    assert lifecycle.registration_window_open(event, now - timedelta(seconds=1))
    assert lifecycle.registration_window_open(event, now - timedelta(hours=1))
    assert not lifecycle.registration_window_open(event, now - timedelta(hours=1, seconds=1))
    assert not lifecycle.registration_window_open(RegisterableEvent(), now)


# --- FR-CFG-17: the blocker registry -----------------------------------------------------------------------


def _provider(count: int = 2):
    def provider(event):
        return [Blocker("test.open_items", count, f"{count} items are open.", ("T-1", "T-2"), "/events/x")]

    return provider


@pytest.mark.srs("FR-CFG-17", scope="infrastructure")
def test_a_registered_provider_is_listed_and_refuses_the_transition_for_its_target():
    """Mutation caught: skip `blockers_for` in `transition`."""
    client = admin_client()
    event = create_event(client, **ready_fields())
    blockers.register(S.PUBLISHED, _provider())
    listed = client.get(event_url(event["id"], "/blockers"), {"target": "PUBLISHED"}).json()
    assert listed == {
        "ok": True,
        "target": "PUBLISHED",
        "blockers": [
            {
                "kind": "test.open_items",
                "count": 2,
                "message": "2 items are open.",
                "refs": ["T-1", "T-2"],
                "link": "/events/x",
            }
        ],
    }
    assert refused(go(client, event, S.PUBLISHED))["errors"] == {"blockers": "2 items are open."}
    assert RegisterableEvent.objects.get(pk=event["id"]).state == S.DRAFT
    assert not audit_rows(AuditAction.EVENT_STATE_CHANGED, event).exists()


def test_the_blockers_endpoint_defaults_to_admin_finalized_and_is_empty_in_4_3():
    client = admin_client()
    event = create_event(client)
    body = client.get(event_url(event["id"], "/blockers")).json()
    assert body == {"ok": True, "target": "ADMIN_FINALIZED", "blockers": []}
    refused(client.get(event_url(event["id"], "/blockers"), {"target": "NOWHERE"}))


@pytest.mark.srs("FR-CFG-17", scope="infrastructure")
def test_a_provider_that_raises_fails_closed_with_server_error_and_changes_nothing():
    def boom(event):
        raise RuntimeError("the provider failed")

    client = admin_client()
    event = create_event(client, **ready_fields())
    blockers.register(S.PUBLISHED, boom)
    refusal = refused(go(client, event, S.PUBLISHED), status=500, code="SERVER_ERROR")
    assert "provider" not in refusal["message"]
    assert RegisterableEvent.objects.get(pk=event["id"]).state == S.DRAFT
    refused(
        client.get(event_url(event["id"], "/blockers"), {"target": "PUBLISHED"}),
        status=500,
        code="SERVER_ERROR",
    )


def test_the_blocker_contract_bounds_refs_and_keeps_the_total_count():
    found = Blocker("k", 80, "m", tuple(str(n) for n in range(80)))
    assert len(found.as_json()["refs"]) == blockers.MAX_REFS == 50 and found.as_json()["count"] == 80


def test_a_transition_locks_the_gate_only_when_a_provider_is_registered_for_its_target():
    """E-31: the gate row is taken `FOR NO KEY UPDATE` after the event row, never otherwise."""
    client = admin_client()
    first = create_event(client, **ready_fields())
    # Each capture is read as soon as its block ends: Django clears its query log at the start of every
    # request, and CaptureQueriesContext stops that only inside its block, so a later request would make an
    # earlier capture's slice point at the wrong queries.
    with CaptureQueriesContext(connection) as plain:
        assert go(client, first, S.PUBLISHED).status_code == 200
    plain_sql = [q["sql"] for q in plain.captured_queries]
    blockers.register(S.PUBLISHED, lambda event: [])
    second = create_event(client, **ready_fields())
    with CaptureQueriesContext(connection) as gated:
        assert go(client, second, S.PUBLISHED).status_code == 200
    gated_sql = [q["sql"] for q in gated.captured_queries]
    touched = [q for q in plain_sql if "events_eventgate" in q]
    assert touched == [], touched
    locked = [q for q in gated_sql if "events_eventgate" in q]
    assert len(locked) == 1 and locked[0].endswith("FOR NO KEY UPDATE")
    event_lock = next(
        i for i, q in enumerate(gated_sql) if "events_registerableevent" in q and "FOR NO KEY UPDATE" in q
    )
    assert event_lock < next(i for i, q in enumerate(gated_sql) if "events_eventgate" in q)


def test_a_transition_takes_the_event_lock_after_the_actor_lock_and_the_exhibit_share_lock():
    """E-24, E-32, E-33: the order of the row locks is actor (G1), exhibit (G7), event (G8)."""
    client = admin_client()
    parent = exhibit(client)
    event = create_event(client, **ready_fields(exhibit_id=parent["id"]))
    with CaptureQueriesContext(connection) as queries:
        assert go(client, event, S.PUBLISHED).status_code == 200
    wanted = ("accounts_account", "events_parentexhibit", "events_registerableevent")
    first_mode: dict[str, str] = {}  # table -> the lock mode of its first locking statement, in run order
    for query in queries.captured_queries:
        found = re.search(r'FROM "(\w+)" WHERE .* (FOR [A-Z ]+)$', query["sql"])
        if found and found.group(1) in wanted:
            first_mode.setdefault(found.group(1), found.group(2))
    assert list(first_mode) == list(wanted)
    assert list(first_mode.values()) == ["FOR SHARE", "FOR SHARE", "FOR NO KEY UPDATE"]
