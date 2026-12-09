# ruff: noqa: S101  (test assertions)
"""AT-CFG-04: an Admin creates a Parent Exhibit with 5 sub-events, each with its own cap -> all 5
independently registerable with independent capacity (SRS FR-CFG-2, FR-CFG-4; plan §12 AT-CFG-04).

The structural half is proved here: five independent rows, each with its own capacity, mode and size. The
"independently registerable" half (a registration against one leaves the others untouched) re-runs in 4.6a,
which builds registration; the requirements stay Partial until then."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, connection, transaction

from apps.events.models import RegisterableEvent
from tests.events.helpers import admin_client, create_event, event_url, exhibit, send

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

SPECS = [
    {
        "title": "Game A",
        "participation_mode": "TEAM",
        "min_team_size": 5,
        "max_team_size": 5,
        "capacity_limit": 15,
    },
    {
        "title": "Game B",
        "participation_mode": "TEAM",
        "min_team_size": 4,
        "max_team_size": 4,
        "capacity_limit": 20,
    },
    {"title": "Game C", "participation_mode": "SOLO"},
    {"title": "Game D", "participation_mode": "SOLO", "capacity_limit": 32},
    {
        "title": "Game E",
        "participation_mode": "TEAM",
        "min_team_size": 2,
        "max_team_size": 2,
        "capacity_limit": 20,
    },
]
COLUMNS = (
    "state",
    "participation_mode",
    "min_team_size",
    "max_team_size",
    "capacity_limit",
    "places_taken",
    "places_reserved",
    "version",
)


def _rows(ids):
    return {pk: RegisterableEvent.objects.filter(pk=pk).values(*COLUMNS).get() for pk in ids}


@pytest.mark.srs("AT-CFG-04", "FR-CFG-2", "FR-CFG-4", scope="infrastructure")
def test_an_exhibit_holds_five_events_with_their_own_capacity_mode_and_size():
    """Mutation caught: a shared capacity or counter (changing one row would change the others)."""
    client = admin_client()
    parent = exhibit(client)
    events = [create_event(client, exhibit_id=parent["id"], **spec) for spec in SPECS]
    assert client.get(f"/api/admin/exhibits/{parent['id']}").json()["exhibit"]["event_count"] == 5
    for event, spec in zip(events, SPECS, strict=True):
        for name, value in spec.items():
            assert event[name] == value, (spec["title"], name)
        assert event["exhibit"]["id"] == parent["id"] and event["state"] == "DRAFT"
    ids = [e["id"] for e in events]
    before = _rows(ids)
    # change one event's cap, state and counters: the other four rows do not move
    RegisterableEvent.objects.filter(pk=ids[2]).update(
        capacity_limit=9, places_taken=4, places_reserved=2, state="DRAFT"
    )
    send(client, "PATCH", event_url(ids[2]), {"version": 1, "capacity_limit": 12})
    after = _rows(ids)
    assert {pk: row for pk, row in after.items() if pk != ids[2]} == {
        pk: row for pk, row in before.items() if pk != ids[2]
    }
    assert after[ids[2]]["capacity_limit"] == 12 and after[ids[2]]["places_taken"] == 4


@pytest.mark.srs("AT-CFG-04", "FR-CFG-2", scope="infrastructure")
def test_each_capacity_check_is_per_row():
    client = admin_client()
    parent = exhibit(client)
    first = create_event(client, exhibit_id=parent["id"], capacity_limit=3)
    second = create_event(client, exhibit_id=parent["id"], capacity_limit=50)
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE events_registerableevent SET places_taken = 4 WHERE id = %s", [first["id"]])
    with connection.cursor() as cursor:  # the same count is fine on the roomier sibling
        cursor.execute("UPDATE events_registerableevent SET places_taken = 4 WHERE id = %s", [second["id"]])
    assert RegisterableEvent.objects.get(pk=second["id"]).places_taken == 4


@pytest.mark.srs("FR-CFG-4", scope="infrastructure")
def test_a_combined_activity_is_one_event_with_a_required_choice_among_options():
    """E-3: separate or combined sub-activities are expressed by structure, with no cross-table rule."""
    client = admin_client()
    parent = exhibit(client)
    combined = create_event(
        client,
        exhibit_id=parent["id"],
        option_required=True,
        options=[{"title": "Game A"}, {"title": "Game B"}, {"title": "Game C"}],
    )
    assert client.get(f"/api/admin/exhibits/{parent['id']}").json()["exhibit"]["event_count"] == 1
    assert combined["option_required"] is True and len(combined["options"]) == 3
