# ruff: noqa: S101  (test assertions)
"""The event schedule: `PUT /api/admin/events/:id/schedule` and the day-reference hook with 4.1 (SRS FR-CFG-6,
FR-CFG-7; plan §3.5, §6.3, §9; E-7; 4.1 S-3, C 4.1-3)."""

from __future__ import annotations

import pytest

from apps.audit.actions import AuditAction
from apps.events import schedule
from apps.events.models import EventConfigVersion, EventState, RegisterableEvent, ScheduleSlot
from apps.festival import days
from tests.events.helpers import (
    admin_client,
    audit_rows,
    create_event,
    event_url,
    make_category,
    refused,
    send,
    set_festival,
)
from tests.festival.fest_helpers import configure

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def slot(day=1, start="10:00", end="12:00", venue="Hall B", note=None, **extra):
    return {"day": day, "start": start, "end": end, "venue": venue, "note": note, **extra}


def plain(row: dict, **changes) -> dict:
    """A slot as the server returned it, without the derived `date` (the request does not accept it)."""
    return {**{k: v for k, v in row.items() if k != "date"}, **changes}


def put(client, event: dict, slots, **extra):
    body = {"version": event["version"], "slots": slots, **extra}
    return send(client, "PUT", event_url(event["id"], "/schedule"), body)


def put_ok(client, event: dict, slots, **extra) -> dict:
    response = put(client, event, slots, **extra)
    assert response.status_code == 200, response.content
    return response.json()["event"]


@pytest.fixture
def festival():
    client = admin_client()
    set_festival(client)
    return client


@pytest.mark.srs("FR-CFG-6")
def test_slots_on_days_one_and_three_carry_their_derived_dates(festival):
    """Mutation caught: store the date (it would not follow the festival) or derive it from the wrong day."""
    event = put_ok(
        festival, create_event(festival), [slot(1), slot(3, "09:30", None, "Lab 2", "Bring a laptop")]
    )
    first, third = event["slots"]
    assert (first["day"], first["date"], first["start"], first["end"], first["venue"]) == (
        1,
        "2027-02-18",
        "10:00",
        "12:00",
        "Hall B",
    )
    assert (third["day"], third["date"], third["end"], third["note"]) == (
        3,
        "2027-02-20",
        None,
        "Bring a laptop",
    )
    assert event["version"] == 2 and {s["id"] for s in event["slots"]} == set(
        ScheduleSlot.objects.filter(event_id=event["id"]).values_list("id", flat=True)
    )


@pytest.mark.srs("FR-CFG-6")
def test_a_put_updates_listed_ids_inserts_new_entries_and_deletes_the_missing(festival):
    event = put_ok(festival, create_event(festival), [slot(1), slot(2, "14:00", "15:00", "Hall C")])
    keep, drop = event["slots"]
    changed = put_ok(festival, event, [plain(keep, venue="Hall D"), slot(4, "08:00", "09:00", "Gate")])
    assert [s["venue"] for s in changed["slots"]] == ["Hall D", "Gate"] and changed["slots"][0]["id"] == keep[
        "id"
    ]
    assert not ScheduleSlot.objects.filter(pk=drop["id"]).exists()
    row = audit_rows(AuditAction.EVENT_CHANGED, event).filter(metadata__operation="schedule").last()
    change = row.metadata["changes"][0]
    assert change["field"] == "slots" and len(change["before"]) == 2 and len(change["after"]) == 2
    assert row.reason == ""  # a reason is optional for a routine schedule edit (SD-106 (6))


@pytest.mark.srs("FR-CFG-14")
def test_a_schedule_edit_bumps_version_but_never_the_configuration_version(festival):
    """E-6. Mutation caught: write an `EventConfigVersion` row for a slot change."""
    event = create_event(festival)
    after = put_ok(festival, put_ok(festival, event, [slot()]), [slot(2)])
    assert (after["version"], after["config_version"]) == (3, 1)
    assert EventConfigVersion.objects.filter(event_id=event["id"]).count() == 1


def test_a_put_that_changes_nothing_a_stale_version_and_a_missing_version_are_refused(festival):
    event = put_ok(festival, create_event(festival), [slot()])
    same = [plain(event["slots"][0])]
    assert refused(put(festival, event, same))["errors"] == {"slots": "The request changes nothing."}
    stale = refused(put(festival, {**event, "version": 1}, [slot(2)]), status=409)
    assert stale["errors"] == {"version": f"The current version is {event['version']}."}
    missing = send(festival, "PUT", event_url(event["id"], "/schedule"), {"slots": []})
    assert refused(missing)["errors"] == {"version": "This field is required."}


@pytest.mark.srs("FR-CFG-6")
def test_a_day_that_does_not_exist_is_refused_at_its_slot_and_without_festival_dates_it_says_so(festival):
    event = create_event(festival)
    errors = refused(put(festival, event, [slot(1), slot(9)]))["errors"]
    assert errors == {"slots[1].day": "Day 9 no longer exists. Reload the festival days."}
    assert configure(festival, {"festival_start_date": None, "festival_end_date": None}).status_code == 200
    errors = refused(put(festival, send(festival, "GET", event_url(event["id"])).json()["event"], [slot(1)]))[
        "errors"
    ]
    assert errors == {"slots[0].day": "Set the festival dates first."}


SLOT_CASES = [
    ([slot(start="9:00")], "slots[0].start"),
    ([slot(start="25:00")], "slots[0].start"),
    ([slot(start=None)], "slots[0].start"),
    ([slot(start=900)], "slots[0].start"),
    ([slot(end="24:00")], "slots[0].end"),
    ([slot(start="10:00", end="10:00")], "slots[0].end"),
    ([slot(start="10:00", end="09:59")], "slots[0].end"),
    ([slot(venue="")], "slots[0].venue"),
    ([slot(venue="v" * 201)], "slots[0].venue"),
    ([slot(venue=5)], "slots[0].venue"),
    ([slot(note="n" * 301)], "slots[0].note"),
    ([slot(note="")], "slots[0].note"),
    ([slot(room="A")], "slots[0].room"),
    ([slot(day=0)], "slots[0].day"),
    ([slot(day="1")], "slots[0].day"),
    ([slot(day=True)], "slots[0].day"),
    ([slot(), slot()], "slots[1]"),
    ([slot(id=999_999)], "slots[0].id"),
    ([slot(id=0)], "slots[0].id"),
    ("not a list", "slots"),
    ([slot(day=1 + (n % 4), start=f"{n // 4:02d}:00") for n in range(51)], "slots"),
    (["x"], "slots[0]"),
]


@pytest.mark.parametrize(("slots", "path"), SLOT_CASES)
def test_section_9_slot_refusals_name_the_payload_path(festival, slots, path):
    event = create_event(festival)
    assert path in refused(put(festival, event, slots))["errors"]


def test_a_slot_id_must_belong_to_this_event(festival):
    mine = put_ok(festival, create_event(festival), [slot()])
    theirs = put_ok(festival, create_event(festival), [slot(2)])
    errors = refused(put(festival, mine, [plain(theirs["slots"][0])]))["errors"]
    assert errors == {"slots[0].id": "No such slot on this event."}


def test_a_session_may_be_open_ended_overlap_another_and_an_overnight_session_is_two_slots(festival):
    event = put_ok(
        festival,
        create_event(festival),
        [
            slot(2, "21:00", None, "Arena"),
            slot(3, "00:00", "06:00", "Arena"),
            slot(2, "21:30", "22:00", "Arena"),
        ],
    )
    assert len(event["slots"]) == 3  # overlapping slots are allowed (§3.5)


@pytest.mark.parametrize("state", [EventState.LIVE, EventState.RESULTS_PENDING])
def test_an_admin_still_edits_the_schedule_in_live_and_results_pending(festival, state):
    event = create_event(festival, category_id=make_category().pk)
    RegisterableEvent.objects.filter(pk=event["id"]).update(
        state=state, first_published_at="2027-01-01T00:00:00Z"
    )
    current = send(festival, "GET", event_url(event["id"])).json()["event"]
    assert put_ok(festival, current, [slot()])["slots"]


@pytest.mark.parametrize("state", [EventState.ADMIN_FINALIZED, EventState.SETTLED])
def test_a_finalised_event_refuses_every_schedule_edit(festival, state):
    event = create_event(festival, category_id=make_category().pk)
    RegisterableEvent.objects.filter(pk=event["id"]).update(
        state=state, first_published_at="2027-01-01T00:00:00Z"
    )
    current = send(festival, "GET", event_url(event["id"])).json()["event"]
    assert refused(put(festival, current, [slot()]))["errors"] == {
        "event": "This event is finalised and can no longer be changed."
    }


def test_an_archived_event_refuses_the_schedule(festival):
    event = create_event(festival)
    send(festival, "POST", event_url(event["id"], "/archive"), {"version": 1, "reason": "Old"})
    current = send(festival, "GET", event_url(event["id"])).json()["event"]
    assert refused(put(festival, current, [slot()]))["errors"] == {
        "event": "This event is archived. Restore it first."
    }


# --- The hook with 4.1 (S-3, TD-34 (c)) --------------------------------------------------------------------


@pytest.mark.srs("FR-CFG-6")
def test_the_slot_check_is_registered_with_the_festival_days_hook():
    """Mutation caught: forget `register_day_reference_check` in `EventsConfig.ready`."""
    assert schedule.day_reference_check in days._REFERENCE_CHECKS


@pytest.mark.srs("FR-CFG-6")
def test_a_festival_shrink_that_would_remove_a_day_with_a_slot_is_refused_and_names_the_event(festival):
    event = create_event(festival, title="Quiz Night")
    put_ok(festival, event, [slot(4, "10:00", "11:00")])
    refusal = refused(configure(festival, {"festival_end_date": "2027-02-19"}))
    assert "Day 4 has schedule slots for: Quiz Night." in refusal["errors"]["festival_end_date"]
    assert send(festival, "GET", "/api/admin/config").json()["config"]["festival_end_date"] == "2027-02-21"


def test_moving_the_festival_dates_with_the_same_day_count_is_allowed_and_slots_follow_their_day_numbers(
    festival,
):
    event = put_ok(festival, create_event(festival), [slot(2, "10:00", "11:00")])
    moved = configure(festival, {"festival_start_date": "2027-03-04", "festival_end_date": "2027-03-07"})
    assert moved.status_code == 200
    after = send(festival, "GET", event_url(event["id"])).json()["event"]
    assert (after["slots"][0]["day"], after["slots"][0]["date"]) == (2, "2027-03-05")
    assert after["version"] == event["version"]  # the festival moved; no slot or event row was rewritten


def test_clearing_the_dates_is_refused_while_a_slot_exists_and_allowed_after_it_is_removed(festival):
    event = put_ok(festival, create_event(festival, title="Quiz Night"), [slot(1)])
    refusal = refused(configure(festival, {"festival_start_date": None, "festival_end_date": None}))
    assert "Quiz Night" in refusal["errors"]["festival_end_date"]
    emptied = put_ok(festival, event, [])
    assert emptied["slots"] == []
    assert configure(festival, {"festival_start_date": None, "festival_end_date": None}).status_code == 200
