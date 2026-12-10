# ruff: noqa: S101  (test assertions)
"""AT-CNT-10 (NFR-API-1): a venue change shows on the public routes at once (slice 4.2b plan §10, EF-13).

An Admin's venue change, then a scoped Coordinator's while registration is open (SD-106 (4)), reaches the
schedule, the list and the detail with no delay, and the old ETag no longer gets a 304. No payload cache
exists, so "invalidation" holds by construction; this test is what would catch a cache added later. The load
half of NFR-API-1 (AT-SYS-02) is Phase 6's."""

from __future__ import annotations

import pytest
from django.test import Client

from tests.events.helpers import (
    admin_client,
    advance,
    coordinator_on,
    create_event,
    event_url,
    ready_fields,
    send,
    set_festival,
)
from tests.events.public_helpers import EVENTS, SCHEDULE

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

SLUG = "venue-live"


def _slot(venue: str) -> dict:
    return {"day": 1, "start": "10:00", "end": "11:00", "venue": venue, "note": None}


def _venues() -> dict[str, str | None]:
    """The venue of the event's one slot as each public route shows it now."""
    anonymous = Client()
    detail = anonymous.get(f"{EVENTS}/{SLUG}").json()["event"]["slots"][0]["venue"]
    listed = next(r for r in anonymous.get(EVENTS).json()["results"] if r["slug"] == SLUG)["slots"][0][
        "venue"
    ]
    scheduled = anonymous.get(SCHEDULE).json()["days"][0]["slots"][0]["venue"]
    return {"detail": detail, "list": listed, "schedule": scheduled}


def _etags() -> dict[str, str]:
    anonymous = Client()
    return {path: anonymous.get(path)["ETag"] for path in (f"{EVENTS}/{SLUG}", EVENTS, SCHEDULE)}


def _revalidated(old: dict[str, str]) -> dict[str, int]:
    anonymous = Client()
    return {path: anonymous.get(path, HTTP_IF_NONE_MATCH=tag).status_code for path, tag in old.items()}


@pytest.mark.srs("AT-CNT-10", "NFR-API-1")
def test_AT_CNT_10_a_venue_change_by_an_admin_then_a_coordinator_is_live_at_once():
    """Mutation caught: any server-side payload cache or a stored body behind the three routes (the new
    venue would not appear, or the old ETag would still answer 304)."""
    admin = admin_client()
    set_festival(admin)
    event = create_event(admin, slug=SLUG, **ready_fields())
    response = send(
        admin,
        "PUT",
        event_url(event["id"], "/schedule"),
        {"version": event["version"], "slots": [_slot("Hall A")]},
    )
    assert response.status_code == 200, response.content
    event = advance(admin, response.json()["event"], "PUBLISHED", "REGISTRATION_OPEN")
    assert _venues() == {"detail": "Hall A", "list": "Hall A", "schedule": "Hall A"}
    before = _etags()

    changed = send(
        admin,
        "PUT",
        event_url(event["id"], "/schedule"),
        {"version": event["version"], "slots": [_slot("Hall B")]},
    )
    assert changed.status_code == 200, changed.content
    event = changed.json()["event"]
    assert _venues() == {"detail": "Hall B", "list": "Hall B", "schedule": "Hall B"}
    after_admin = _etags()
    assert all(after_admin[path] != before[path] for path in before)
    assert set(_revalidated(before).values()) == {200}  # the old tags no longer match: not a 304

    _, coordinator = coordinator_on(admin, event)
    event = send(admin, "GET", event_url(event["id"])).json()["event"]  # the assignment changed the version
    scoped = send(
        coordinator,
        "PUT",
        event_url(event["id"], "/schedule"),
        {"version": event["version"], "slots": [_slot("Hall C")]},
    )
    assert scoped.status_code == 200, scoped.content  # SD-106 (4): before LIVE a scoped Coordinator may
    assert _venues() == {"detail": "Hall C", "list": "Hall C", "schedule": "Hall C"}
    after_scoped = _etags()
    assert all(after_scoped[path] != after_admin[path] for path in after_admin)
    assert set(_revalidated(after_admin).values()) == {200}
    assert set(_revalidated(after_scoped).values()) == {304}  # and the new tags do match
