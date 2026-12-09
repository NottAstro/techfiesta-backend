"""TEST-ONLY helpers for the 4.3 event-catalogue tests.

Requests go through the real middleware with CSRF enforced and a real session (`tests.security.probe_urls`
supplies the sign-in probe; use `pytest.mark.urls("tests.security.probe_urls")` in the module). Test modules
import these absolutely (`from tests.events.helpers import ...`): `tests/` has no `__init__.py` files that
would make a relative import work.
"""

from __future__ import annotations

import itertools
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.events.models import RegisterableEvent
from apps.festival.models import Campus, EventCategory
from tests.festival.fest_helpers import admin_client, client_for, configured, make_account, refused, send

__all__ = [
    "EVENTS",
    "EXHIBITS",
    "admin_client",
    "advance",
    "audit_rows",
    "client_for",
    "coordinator_on",
    "create_event",
    "event_url",
    "exhibit",
    "go",
    "make_account",
    "make_campus",
    "make_category",
    "moment",
    "ready_fields",
    "refused",
    "send",
    "set_festival",
]

EVENTS = "/api/admin/events"
EXHIBITS = "/api/admin/exhibits"
_ids = itertools.count(1)


def make_category(name: str | None = None, *, active: bool = True) -> EventCategory:
    return EventCategory.objects.create(name=name or f"Category {next(_ids)}", is_active=active)


def make_campus(name: str | None = None, *, active: bool = True) -> Campus:
    return Campus.objects.create(name=name or f"Campus {next(_ids)}", is_active=active)


def moment(days: float = 30, hours: float = 0) -> str:
    """An ISO 8601 timestamp with an offset, `days` from now."""
    return (timezone.now() + timedelta(days=days, hours=hours)).isoformat()


def set_festival(client, start: str = "2027-02-18", end: str = "2027-02-21") -> dict:
    return configured(client, {"festival_start_date": start, "festival_end_date": end})


def event_url(pk: int, suffix: str = "") -> str:
    return f"{EVENTS}/{pk}{suffix}"


def create_event(client, **fields) -> dict:
    """POST an event (defaults: a unique title and slug) and return its body."""
    n = next(_ids)
    body = {"title": f"Test Event {n}", "slug": f"test-event-{n}", **fields}
    response = send(client, "POST", EVENTS, body)
    assert response.status_code == 201, response.content
    return response.json()["event"]


def ready_fields(**extra) -> dict:
    """What an event needs to be published and opened: a category and a registration window in the future."""
    return {
        "category_id": make_category().pk,
        "registration_opens_at": moment(1),
        "registration_closes_at": moment(10),
        **extra,
    }


def go(client, event: dict, to: str, reason: str = "Moving on"):
    """POST a transition from the state the body shows; returns the response."""
    return send(
        client,
        "POST",
        event_url(event["id"], "/transition"),
        {"to": to, "expected_state": event["state"], "reason": reason},
    )


def advance(client, event: dict, *states: str) -> dict:
    """Move through `states` in order, each step 200; returns the last body."""
    for state in states:
        response = go(client, event, state)
        assert response.status_code == 200, response.content
        event = response.json()["event"]
    return event


def exhibit(client, **fields) -> dict:
    n = next(_ids)
    response = send(client, "POST", EXHIBITS, {"title": f"Exhibit {n}", "slug": f"exhibit-{n}", **fields})
    assert response.status_code == 201, response.content
    return response.json()["exhibit"]


def coordinator_on(admin, event: dict):
    """An Event Coordinator (account, signed-in client) assigned to `event` by `admin`."""
    account = make_account(Role.EVENT_COORDINATOR)
    response = send(admin, "POST", event_url(event["id"], "/staff"), {"account_id": account.pk})
    assert response.status_code == 201, response.content
    return account, client_for(account)


def audit_rows(action: str, event: dict | RegisterableEvent | None = None):
    rows = AuditLog.objects.filter(action=action).order_by("id")
    if event is not None:
        ref = event["ref"] if isinstance(event, dict) else event.ref
        rows = rows.filter(event_ref=ref)
    return rows
