# ruff: noqa: S101  (test assertions)
"""The public event object (SRS FR-API-13, FR-API-15; slice 4.2b plan §4.2, EF-3 to EF-7, §10).

FR-API-13 has no acceptance test in the SRS: a full-scope engineering test checks every listed field. The
places-remaining arithmetic (FR-API-15) is proved with counters set directly; 4.6a's reservations complete it,
so it is cited with infrastructure scope (TD-23, TD-24)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from tests.events.public_helpers import (
    EVENTS,
    add_slot,
    eligible_campuses,
    festival,
    get,
    make_campus,
    make_category,
    make_event,
    make_exhibit,
    require,
)

pytestmark = pytest.mark.django_db

EVENT_KEYS = [
    "id",
    "slug",
    "parent_exhibit",
    "title",
    "organising_club",
    "category",
    "description",
    "participation_mode",
    "min_team_size",
    "max_team_size",
    "fee_type",
    "fee_amount",
    "capacity",
    "places_remaining",
    "base_coin_reward",
    "option_required",  # Deliberate change (4.6a1 plan §14.3, CK-20)
    "options",
    "slots",
    "eligibility",
    "registration_state",
    "cancelled",  # Deliberate change (4.6d1 plan RL-20, ED-10): additive; the reason is never public
    "registration_open",
    "registration_opens_at",
    "registration_closes_at",
    "roster_lock_at",
]


def _day(days: float):
    return (timezone.now() + timedelta(days=days)).replace(microsecond=0)


def _iso(moment) -> str:
    return timezone.localtime(moment).isoformat()


def _team_event():
    """A TEAM, PAID, capped event with a value in every field, all distinct."""
    festival(days=3)
    exhibit = make_exhibit(
        "Robotics Hall", "robotics-hall", description="**Robots** and [info](https://x.org)"
    )
    prior = make_event("Warm-up Round", "warm-up-round")
    opens, closes, roster = _day(-1), _day(1), _day(2)
    event = make_event(
        "Grand Hack",
        "grand-hack",
        state="REGISTRATION_OPEN",
        category=make_category("Technical"),
        parent_exhibit=exhibit,
        organising_club="Code Club",
        description="Build *something* in a night.",
        participation_mode="TEAM",
        min_team_size=2,
        max_team_size=4,
        fee_type="PAID",
        fee_amount=15000,
        capacity_limit=20,
        places_taken=5,
        places_reserved=3,
        base_coin_reward=40,
        winner_coin_reward=999,
        registration_opens_at=opens,
        registration_closes_at=closes,
        roster_lock_at=roster,
        allow_external=False,
        eligible_years=["3", "1"],
        eligible_programmes=["B.Tech CE", "MBA Tech"],
    )
    eligible_campuses(event, make_campus("Mumbai"), make_campus("Aachen"))
    require(event, prior)
    add_slot(event, 2, "21:00", None, "Main Arena", "Bring ID")
    add_slot(event, 1, "09:30", "11:00", "Lab 1", None)
    return event, prior, (opens, closes, roster)


@pytest.mark.srs("FR-API-13")
def test_a_team_paid_capped_event_carries_every_listed_field_with_its_value():
    """Every §4.2 key holds its value and type, in FR-API-13's order, and the list row equals the detail.

    Mutation caught: a field missing, renamed or read from the wrong column (every value here is distinct,
    so a swap shows), or the list and detail serialisers diverging."""
    event, prior, (opens, closes, roster) = _team_event()
    expected = {
        "id": event.ref,
        "slug": "grand-hack",
        "parent_exhibit": {"slug": "robotics-hall", "title": "Robotics Hall"},
        "title": "Grand Hack",
        "organising_club": "Code Club",
        "category": "Technical",
        "description": "Build *something* in a night.",
        "participation_mode": "TEAM",
        "min_team_size": 2,
        "max_team_size": 4,
        "fee_type": "PAID",
        "fee_amount": 15000,
        "capacity": 20,
        "places_remaining": 12,
        "base_coin_reward": 40,
        "option_required": False,
        "options": [],
        "slots": [
            {
                "day": 1,
                "date": "2027-02-18",
                "start": "09:30",
                "end": "11:00",
                "starts_at": "2027-02-18T09:30:00+05:30",
                "ends_at": "2027-02-18T11:00:00+05:30",
                "venue": "Lab 1",
                "note": None,
            },
            {
                "day": 2,
                "date": "2027-02-19",
                "start": "21:00",
                "end": None,
                "starts_at": "2027-02-19T21:00:00+05:30",
                "ends_at": None,
                "venue": "Main Arena",
                "note": "Bring ID",
            },
        ],
        "eligibility": {
            "participant_types": ["NMIMS"],
            "years": ["1", "3"],
            "campuses": ["Aachen", "Mumbai"],
            "programmes": ["B.Tech CE", "MBA Tech"],
            "prior_events": [{"id": prior.ref, "slug": "warm-up-round", "title": "Warm-up Round"}],
        },
        "registration_state": "REGISTRATION_OPEN",
        "cancelled": False,
        "registration_open": True,
        "registration_opens_at": _iso(opens),
        "registration_closes_at": _iso(closes),
        "roster_lock_at": _iso(roster),
    }
    detail = get("/api/events/grand-hack").json()["event"]
    assert detail == expected
    assert list(detail) == EVENT_KEYS
    assert detail["registration_opens_at"].endswith("+05:30")
    row = next(r for r in get(EVENTS).json()["results"] if r["slug"] == "grand-hack")
    assert row == detail
    assert "winner_coin_reward" not in detail and "places_taken" not in detail  # EF-3: not published


@pytest.mark.srs("FR-API-13")
def test_a_solo_free_uncapped_event_shows_nulls_empty_lists_and_no_exhibit():
    """Mutation caught: SOLO sizes or the capacity shown as zero instead of null, a fee on a FREE event, or a
    restriction invented for an event with none."""
    event = make_event("Open Quiz", "open-quiz", category=make_category("Quiz"))
    shown = get("/api/events/open-quiz").json()["event"]
    assert shown == {
        "id": event.ref,
        "slug": "open-quiz",
        "parent_exhibit": None,
        "title": "Open Quiz",
        "organising_club": "",
        "category": "Quiz",
        "description": "",
        "participation_mode": "SOLO",
        "min_team_size": None,
        "max_team_size": None,
        "fee_type": "FREE",
        "fee_amount": 0,
        "capacity": None,
        "places_remaining": None,
        "base_coin_reward": 0,
        "option_required": False,
        "options": [],
        "slots": [],
        "eligibility": {
            "participant_types": ["NMIMS", "EXTERNAL"],
            "years": None,
            "campuses": [],
            "programmes": None,
            "prior_events": [],
        },
        "registration_state": "PUBLISHED",
        "cancelled": False,
        "registration_open": False,
        "registration_opens_at": None,
        "registration_closes_at": None,
        "roster_lock_at": None,
    }


@pytest.mark.srs("FR-API-15", scope="infrastructure")
@pytest.mark.parametrize(
    ("limit", "taken", "reserved", "remaining"),
    [(10, 3, 2, 5), (10, 10, 0, 0), (10, 4, 6, 0), (10, 0, 0, 10), (None, 7, 1, None)],
)
def test_places_remaining_is_the_limit_less_taken_and_reserved_and_null_when_uncapped(
    limit, taken, reserved, remaining
):
    """FR-API-15, FR-REG-10b (counters set by the ORM; 4.6a's reservations complete the requirement).

    Mutation caught: `places_reserved` ignored (3 + 2 would give 7), a full event shown as null, or an
    uncapped event shown with a number."""
    make_event(
        "Counter",
        "counter",
        capacity_limit=limit,
        places_taken=taken,
        places_reserved=reserved,
    )
    shown = get("/api/events/counter").json()["event"]
    assert shown["capacity"] == limit and shown["places_remaining"] == remaining


WINDOWS = {
    "before": (1, 2),
    "inside": (-1, 1),
    "after": (-2, -1),
    "unset": (None, None),
}
STATES = ["PUBLISHED", "REGISTRATION_OPEN", "REGISTRATION_CLOSED", "LIVE"]


@pytest.mark.srs("FR-CFG-5", scope="infrastructure")
@pytest.mark.parametrize("window", WINDOWS)
@pytest.mark.parametrize("state", STATES)
def test_registration_open_is_true_only_for_the_open_state_inside_the_window(state, window):
    """EF-4 (no timer moves the state, SD-103 O-3): both conditions hold, never one alone. The windows are a
    day or more from now, never at a boundary.

    Mutation caught: the window dropped (an open event whose window ended shows true), or the state dropped
    (a published event inside its window shows true)."""
    opens, closes = WINDOWS[window]
    make_event(
        "Window",
        "window",
        state=state,
        registration_opens_at=None if opens is None else _day(opens),
        registration_closes_at=None if closes is None else _day(closes),
    )
    shown = get("/api/events/window").json()["event"]
    assert shown["registration_state"] == state
    assert shown["registration_open"] is (state == "REGISTRATION_OPEN" and window == "inside")
