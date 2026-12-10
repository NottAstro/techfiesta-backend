"""TEST-ONLY helpers for the 4.2b public event feed tests (plan §10, review L-4).

Everything here writes through the ORM, never through an Admin client, so a test that counts sessions or audit
rows (the public-content gate test) is unaffected by the fixture events. A row made this way carries what the
database requires of a stored event: a `ref`, the gate row and the first configuration snapshot (the deferred
composite key `events_event_current_config_fk` is checked at the end of each test transaction). Test modules
import these absolutely (`from tests.events.public_helpers import ...`): `tests/` has no `__init__.py`.
"""

from __future__ import annotations

import itertools
import json
from datetime import date, time, timedelta

from django.test import Client
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.events import refs
from apps.events.models import (
    EventConfigVersion,
    EventEligibleCampus,
    EventGate,
    EventPrerequisite,
    EventSlugAlias,
    ParentExhibit,
    RegisterableEvent,
    ScheduleSlot,
)
from apps.festival.models import Campus, EventCategory, FestivalDay, PlatformSettings
from tests.festival.fest_helpers import make_account

__all__ = [
    "EVENTS",
    "SCHEDULE",
    "FEST_START",
    "add_slot",
    "alias",
    "archive",
    "creator",
    "eligible_campuses",
    "festival",
    "get",
    "make_campus",
    "make_category",
    "make_event",
    "make_exhibit",
    "paths_of",
    "raise_read_limit",
    "require",
]

EVENTS = "/api/events"
SCHEDULE = "/api/schedule"
FEST_START = date(2027, 2, 18)
_ids = itertools.count(1)


def creator() -> Account:
    """One Admin account to own the rows (made once per test, found afterwards)."""
    return Account.objects.filter(role=Role.ADMIN).order_by("pk").first() or make_account(Role.ADMIN)


def festival(days: int = 3, start: date = FEST_START, labels: tuple[str | None, ...] = ()) -> None:
    """The festival dates and one `FestivalDay` row per day (what the settings service would write)."""
    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=start, festival_end_date=start + timedelta(days=days - 1)
    )
    for number in range(1, days + 1):
        label = labels[number - 1] if number <= len(labels) else None
        FestivalDay.objects.update_or_create(day_number=number, defaults={"label": label})


def make_category(name: str | None = None) -> EventCategory:
    return EventCategory.objects.create(name=name or f"Public Category {next(_ids)}")


def make_campus(name: str | None = None) -> Campus:
    return Campus.objects.create(name=name or f"Public Campus {next(_ids)}")


def make_exhibit(
    title: str | None = None, slug: str | None = None, *, archived: bool = False, **columns
) -> ParentExhibit:
    n = next(_ids)
    owner = creator()
    stamp = {"archived_at": timezone.now(), "archived_by": owner} if archived else {}
    return ParentExhibit.objects.create(
        title=title or f"Exhibit {n}", slug=slug or f"pub-exhibit-{n}", created_by=owner, **stamp, **columns
    )


def make_event(
    title: str | None = None,
    slug: str | None = None,
    *,
    state: str = "PUBLISHED",
    category: EventCategory | None = None,
    **columns,
) -> RegisterableEvent:
    """A stored event (PUBLISHED unless `state` says otherwise), with its gate row and first snapshot."""
    n = next(_ids)
    owner = creator()
    published = state != "DRAFT"
    if category is None and published:
        category = make_category()
    event = RegisterableEvent.objects.create(
        ref=refs.new_ref(),
        title=title or f"Public Event {n}",
        slug=slug or f"pub-event-{n}",
        category=category,
        state=state,
        first_published_at=timezone.now() if published else None,
        created_by=owner,
        **columns,
    )
    EventGate.objects.create(event=event)
    EventConfigVersion.objects.create(event=event, version=1, snapshot={}, changed_by=owner)
    return event


def add_slot(
    event: RegisterableEvent,
    day: int = 1,
    start: str = "10:00",
    end: str | None = "11:00",
    venue: str | None = None,
    note: str | None = None,
) -> ScheduleSlot:
    def clock(text: str | None) -> time | None:
        return None if text is None else time(int(text[:2]), int(text[3:]))

    return ScheduleSlot.objects.create(
        event=event, day_id=day, starts_at=clock(start), ends_at=clock(end), venue=venue, note=note
    )


def alias(event: RegisterableEvent, slug: str) -> EventSlugAlias:
    return EventSlugAlias.objects.create(event=event, slug=slug, retired_by=creator())


def require(event: RegisterableEvent, *needed: RegisterableEvent) -> None:
    for other in needed:
        EventPrerequisite.objects.create(event=event, required_event=other)


def archive(event: RegisterableEvent | ParentExhibit) -> None:
    type(event).objects.filter(pk=event.pk).update(archived_at=timezone.now(), archived_by=creator())


def eligible_campuses(event: RegisterableEvent, *campuses: Campus) -> None:
    for campus in campuses:
        EventEligibleCampus.objects.create(event=event, campus=campus)


def raise_read_limit(per_minute: int = 1_000_000) -> None:
    """Every test client shares one address, so the public JSON-read limit counts across clients in a test."""
    PlatformSettings.objects.filter(pk=1).update(public_reads_per_ip=per_minute)


def get(path: str, params: dict | None = None, **headers):
    """An anonymous GET (`fest_helpers.send` ignores a body on GET, so parameters go through the client)."""
    return Client().get(path, params or {}, **headers)


def paths_of(body: dict) -> str:
    """A body as canonical JSON text, for a byte-level search."""
    return json.dumps(body, sort_keys=True, ensure_ascii=False)
