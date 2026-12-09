# ruff: noqa: S101  (test assertions)
"""AT-CFG-08: an event with an open-ended slot (`end: null`) is represented and returned as open-ended, never
given a fabricated end time (SRS FR-CFG-7, FR-API-14; plan §3.5, E-7)."""

from __future__ import annotations

import pytest

from apps.events.models import ScheduleSlot
from tests.events.helpers import admin_client, create_event, event_url, send, set_festival

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("AT-CFG-08", "FR-CFG-7")
@pytest.mark.srs("FR-API-14", scope="infrastructure")
def test_an_open_ended_slot_is_stored_with_a_null_end_and_returned_as_null():
    """Mutation caught: default a missing end to the start, to midnight or to a duration."""
    client = admin_client()
    set_festival(client)
    event = create_event(client)
    slot = {"day": 2, "start": "21:00", "end": None, "venue": "Main Arena", "note": None}
    response = send(client, "PUT", event_url(event["id"], "/schedule"), {"version": 1, "slots": [slot]})
    assert response.status_code == 200, response.content
    returned = response.json()["event"]["slots"][0]
    assert returned["end"] is None and returned["start"] == "21:00"
    stored = ScheduleSlot.objects.get(event_id=event["id"])
    assert stored.ends_at is None  # NULL in the database: no end was fabricated
    again = send(client, "GET", event_url(event["id"])).json()["event"]["slots"][0]
    assert again["end"] is None and "end" in again  # the key is present and null, not omitted


@pytest.mark.srs("AT-CFG-08", "FR-CFG-7")
def test_an_open_ended_slot_may_be_changed_to_a_closed_one_and_back():
    client = admin_client()
    set_festival(client)
    event = create_event(client)
    base = {"day": 1, "start": "10:00", "venue": None, "note": None}
    first = send(
        client, "PUT", event_url(event["id"], "/schedule"), {"version": 1, "slots": [{**base, "end": None}]}
    )
    slot_id = first.json()["event"]["slots"][0]["id"]
    closed = send(
        client,
        "PUT",
        event_url(event["id"], "/schedule"),
        {"version": 2, "slots": [{**base, "id": slot_id, "end": "11:00"}]},
    )
    assert closed.json()["event"]["slots"][0]["end"] == "11:00"
    reopened = send(
        client,
        "PUT",
        event_url(event["id"], "/schedule"),
        {"version": 3, "slots": [{**base, "id": slot_id, "end": None}]},
    )
    assert reopened.json()["event"]["slots"][0]["end"] is None
    assert ScheduleSlot.objects.get(pk=slot_id).ends_at is None
