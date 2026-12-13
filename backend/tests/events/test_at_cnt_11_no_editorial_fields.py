# ruff: noqa: S101  (test assertions)
"""AT-CNT-11 (FR-API-18): the public event routes carry no editorial field (slice 4.2b plan §4.1, §4.2).

Editorial content (name, hook, paradox, illustration) lives with Team A and is merged by `slug`. The key sets
below are exact: a field added to any object fails here, so adding one is a deliberate, reviewed change."""

from __future__ import annotations

import re

import pytest

from tests.events.public_helpers import (
    EVENTS,
    SCHEDULE,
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

EDITORIAL = re.compile(r"paradox|hook|illustration|art_key|short_title", re.IGNORECASE)
EVENT_KEYS = {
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
    "option_required",  # Deliberate change (4.6a1 plan §14.3, CK-20): additive
    "options",
    "slots",
    "eligibility",
    "registration_state",
    "cancelled",  # Deliberate change (4.6d1 plan RL-20, ED-10): additive; the reason is never public
    "registration_open",
    "registration_opens_at",
    "registration_closes_at",
    "roster_lock_at",
}
SLOT_KEYS = {"day", "date", "start", "end", "starts_at", "ends_at", "venue", "note"}
ELIGIBILITY_KEYS = {"participant_types", "years", "campuses", "programmes", "prior_events"}


def _keys(value) -> set[str]:
    """Every object key anywhere in a JSON value."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


@pytest.fixture
def world():
    festival(days=2)
    exhibit = make_exhibit("Gallery", "gallery", description="About the gallery")
    prior = make_event("Qualifier", "qualifier")
    event = make_event(
        "Final",
        "final",
        parent_exhibit=exhibit,
        category=make_category("Finals"),
        eligible_years=["2"],
        eligible_programmes=["MBA"],
    )
    eligible_campuses(event, make_campus("North Campus"))
    require(event, prior)
    add_slot(event, 1, "10:00", None, "Hall", "Note")
    return event


@pytest.mark.srs("AT-CNT-11", "FR-API-18")
def test_AT_CNT_11_every_public_object_has_exactly_its_documented_keys(world):
    """Mutation caught: any key added to the list envelope, an exhibit, an event, a slot, the eligibility
    summary, a prerequisite reference, a schedule day, a schedule slot or its event reference."""
    listed = get(EVENTS).json()
    assert set(listed) == {"ok", "count", "next", "previous", "results", "exhibits"}
    assert set(listed["exhibits"][0]) == {"slug", "title", "description"}
    final = next(r for r in listed["results"] if r["slug"] == "final")
    assert set(final) == EVENT_KEYS
    assert set(final["parent_exhibit"]) == {"slug", "title"}
    assert set(final["slots"][0]) == SLOT_KEYS
    assert set(final["eligibility"]) == ELIGIBILITY_KEYS
    assert set(final["eligibility"]["prior_events"][0]) == {"id", "slug", "title"}

    detail = get(f"{EVENTS}/final").json()
    assert set(detail) == {"ok", "event"} and set(detail["event"]) == EVENT_KEYS

    schedule = get(SCHEDULE).json()
    assert set(schedule) == {"ok", "provisional", "days"}
    day = schedule["days"][0]
    assert set(day) == {"day", "label", "date", "slots"}
    slot = day["slots"][0]
    assert set(slot) == {"start", "end", "starts_at", "ends_at", "venue", "note", "event"}
    assert set(slot["event"]) == {"id", "slug", "title", "category"}


@pytest.mark.srs("AT-CNT-11", "FR-API-18")
def test_AT_CNT_11_no_key_anywhere_names_an_editorial_field_or_an_internal_value(world):
    """Mutation caught: an editorial key (paradox, hook, illustration, art key, short title) in any public
    event body, or a database id, staff, counter or timestamp of the record (EF-3)."""
    forbidden = {
        "pk",
        "ref",
        "version",
        "config_version",
        "created_at",
        "updated_at",
        "created_by",
        "first_published_at",
        "archived_at",
        "places_taken",
        "places_reserved",
        "winner_coin_reward",
        "requires_sidequest_linkage",
        # `option_required` and `options` left this list: 4.6a1 CK-20 publishes them (additive, plan §14.3).
        "staff",
        "state",
        "campus_ids",
        "prior_event_ids",
        "category_id",
        "exhibit_id",
        "display_order",
    }
    for path in (EVENTS, f"{EVENTS}/final", SCHEDULE):
        found = _keys(get(path).json())
        assert not {k for k in found if EDITORIAL.search(k)}, path
        assert not found & forbidden, (path, found & forbidden)
