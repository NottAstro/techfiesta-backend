# ruff: noqa: S101  (test assertions)
"""The public schedule and the times of the feed (SRS FR-API-14, FR-CFG-7, FR-API-8, AT-CFG-08; slice 4.2b
plan §4.1, §4.3, EF-7, EF-10, §10).

FR-API-14 leaves the held list in `scripts/srs_trace.py` because the public schedule re-proves AT-CFG-08
here."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from apps.festival.models import PlatformSettings
from tests.events.public_helpers import SCHEDULE, add_slot, festival, get, make_category, make_event

pytestmark = pytest.mark.django_db

DAY_KEYS = ["day", "label", "date", "slots"]
SLOT_KEYS = ["start", "end", "starts_at", "ends_at", "venue", "note", "event"]
EVENT_KEYS = ["id", "slug", "title", "category"]


def _slots_of(day: dict) -> list[dict]:
    return day["slots"]


@pytest.mark.srs("AT-CFG-08", "FR-CFG-7", "FR-API-14")
def test_AT_CFG_08_open_ended_slot_on_the_public_routes():
    """An open-ended slot has `end` and `ends_at` null in the list, the detail and the schedule; a closed slot
    has both. The overnight pair (day 2 21:00 to onwards, day 3 00:00 to 06:00) appears on two days.

    Mutation caught: an end fabricated for an open slot (the start, midnight or a duration) on any of the
    three public routes."""
    festival(days=3)
    event = make_event("Night Run", "night-run", category=make_category("Sport"))
    add_slot(event, 2, "21:00", None, "Main Arena", None)
    add_slot(event, 3, "00:00", "06:00", "Main Arena", "Continues")

    detail = get("/api/events/night-run").json()["event"]
    listed = next(r for r in get("/api/events").json()["results"] if r["slug"] == "night-run")
    for shown in (detail, listed):
        first, second = shown["slots"]
        assert (first["day"], first["start"], first["end"], first["ends_at"]) == (2, "21:00", None, None)
        assert first["starts_at"] == "2027-02-19T21:00:00+05:30"
        assert (second["day"], second["start"], second["end"]) == (3, "00:00", "06:00")
        assert second["starts_at"] == "2027-02-20T00:00:00+05:30"
        assert second["ends_at"] == "2027-02-20T06:00:00+05:30"
        assert "end" in first and "ends_at" in first  # present and null, not omitted

    days = get(SCHEDULE).json()["days"]
    by_day = {d["day"]: d for d in days}
    open_slot = _slots_of(by_day[2])[0]
    closed_slot = _slots_of(by_day[3])[0]
    assert open_slot["end"] is None and open_slot["ends_at"] is None and open_slot["start"] == "21:00"
    assert closed_slot["end"] == "06:00" and closed_slot["ends_at"] == "2027-02-20T06:00:00+05:30"
    assert _slots_of(by_day[1]) == []  # a day with no slot is still listed


@pytest.mark.srs("FR-API-8")
@pytest.mark.srs("FR-API-14", scope="infrastructure")
def test_the_schedule_has_the_documented_shape_and_the_days_of_the_fest_route_with_empty_days():
    """EF-10, FR-API-16: no fixed three days. The days equal `/api/fest`'s (number, label, date), empty days
    included, and `provisional` mirrors the setting.

    Mutation caught: a fixed day count, a day with no slot dropped, labels or dates taken from another
    source than `/api/fest`, `provisional` hard-coded."""
    festival(days=4, labels=("Opening", None, "Finale"))
    event = make_event("Mid Show", "mid-show", category=make_category("Show"))
    add_slot(event, 2, "14:00", "15:00", "Hall 2", "Doors at 13:30")
    PlatformSettings.objects.filter(pk=1).update(provisional_timings=False)

    body = get(SCHEDULE).json()
    assert body["ok"] is True and list(body)[:3] == ["ok", "provisional", "days"]
    assert body["provisional"] is False
    fest_days = get("/api/fest").json()["fest"]["days"]
    assert [(d["day"], d["label"], d["date"]) for d in body["days"]] == [
        (d["day"], d["label"], d["date"]) for d in fest_days
    ]
    assert [d["day"] for d in body["days"]] == [1, 2, 3, 4]
    assert [d["label"] for d in body["days"]] == ["Opening", None, "Finale", None]
    assert all(list(d) == DAY_KEYS for d in body["days"])
    assert [len(d["slots"]) for d in body["days"]] == [0, 1, 0, 0]
    slot = body["days"][1]["slots"][0]
    assert list(slot) == SLOT_KEYS and list(slot["event"]) == EVENT_KEYS
    assert slot == {
        "start": "14:00",
        "end": "15:00",
        "starts_at": "2027-02-19T14:00:00+05:30",
        "ends_at": "2027-02-19T15:00:00+05:30",
        "venue": "Hall 2",
        "note": "Doors at 13:30",
        "event": {"id": event.ref, "slug": "mid-show", "title": "Mid Show", "category": "Show"},
    }
    PlatformSettings.objects.filter(pk=1).update(provisional_timings=True)
    assert get(SCHEDULE).json()["provisional"] is True


@pytest.mark.srs("FR-API-14", "FR-CFG-12", scope="infrastructure")
def test_with_the_festival_dates_unset_the_schedule_has_no_days():
    """Mutation caught: days invented while no date is set."""
    body = get(SCHEDULE).json()
    assert body["days"] == [] and isinstance(body["provisional"], bool)


@pytest.mark.srs("FR-API-8")
@pytest.mark.srs("FR-DATA-20", scope="infrastructure")
def test_registration_instants_stored_in_utc_come_back_in_festival_time():
    """EF-7: the stored UTC instant is shown with the +05:30 offset (FR-API-8: timestamps carry an offset).

    Mutation caught: UTC shown as stored (a `Z` or `+00:00`), or the offset dropped."""
    make_event(
        "Zoned",
        "zoned",
        registration_opens_at=datetime(2027, 1, 10, 4, 30, tzinfo=UTC),
        registration_closes_at=datetime(2027, 1, 12, 18, 29, tzinfo=UTC),
        roster_lock_at=datetime(2027, 1, 14, 0, 0, tzinfo=UTC),
    )
    shown = get("/api/events/zoned").json()["event"]
    assert shown["registration_opens_at"] == "2027-01-10T10:00:00+05:30"
    assert shown["registration_closes_at"] == "2027-01-12T23:59:00+05:30"
    assert shown["roster_lock_at"] == "2027-01-14T05:30:00+05:30"


@pytest.mark.srs("FR-API-14", scope="infrastructure")
def test_a_days_slots_are_ordered_by_start_then_end_with_open_last_then_title_slug_venue_note():
    """§4.3. Titles and slugs sort in opposite directions, each step has a tie whose next key would decide
    the other way, and the rows are inserted in reverse of the expected order.

    Mutation caught (each changes the sequence below): the start dropped (the 09:00-13:00 slot would follow
    the 12:00 group); the end dropped or open ends sorted first ("Alpha", open-ended, would lead the 10:00
    group;
    "Zeta" 10:00-11:00 would follow "Beta" 10:00-12:00); the event title dropped (slug mm-beta would follow
    aa-mid); the event slug dropped (the two "Mid" slots would swap by their venues, A hall first); the venue
    dropped (note a, venue B2, would lead B1); the note dropped (the two B1 slots would keep insertion
    order, y before x)."""
    festival(days=1)
    category = make_category("Order")

    def event(title, slug):
        return make_event(title, slug, category=category)

    alpha, beta = event("Alpha", "aa-alpha"), event("Beta", "mm-beta")
    zeta, delta = event("Zeta", "zz-zeta"), event("Delta", "zz-delta")
    mid_a, mid_z = event("Mid", "aa-mid"), event("Mid", "zz-mid")
    add_slot(alpha, 1, "10:00", None, None, None)  # open-ended: last of the 10:00 starts
    add_slot(
        mid_z, 1, "10:00", "12:00", "A hall", None
    )  # same title as mid_a: the slug decides, not "A hall"
    add_slot(mid_a, 1, "10:00", "12:00", "Z hall", None)
    add_slot(beta, 1, "10:00", "12:00", "B2", "a")
    add_slot(beta, 1, "10:00", "12:00", "B1", "y")
    add_slot(beta, 1, "10:00", "12:00", "B1", "x")
    add_slot(zeta, 1, "10:00", "11:00", None, None)  # ends earlier than the 12:00 group
    add_slot(delta, 1, "09:00", "13:00", None, None)  # an earlier start comes first
    shown = [(s["event"]["slug"], s["venue"], s["note"]) for s in get(SCHEDULE).json()["days"][0]["slots"]]
    assert shown == [
        ("zz-delta", None, None),
        ("zz-zeta", None, None),
        ("mm-beta", "B1", "x"),
        ("mm-beta", "B1", "y"),
        ("mm-beta", "B2", "a"),
        ("aa-mid", "Z hall", None),
        ("zz-mid", "A hall", None),
        ("aa-alpha", None, None),
    ]
