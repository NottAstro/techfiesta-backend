"""The announcements a visitor or a participant sees (slice 4.7b1 plan AN-4, AN-5, AN-16; FR-CNT-8;
SRS 15.3 "Active announcements, pinned first").

Active means published (`published_at <= now`), not expired, not unpublished, and either no event scope
or an event
that is publicly visible. An announcement for an event that is not public yet is left out entirely: it would
reveal an unannounced event (the 4.2a speaker rule, CS-12). Order: pinned first, then newest, then id. `Now()`
is `statement_timestamp()`, so each read is exact to the request: no payload cache exists, and a scheduled
publication or an expiry needs no invalidation (NFR-API-1).

No payload carries an internal id, a version or a creator."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.db.models import Q, QuerySet
from django.db.models.functions import Now
from django.utils import timezone

from apps.core.public_content import PublicPagination
from apps.events import slugs
from apps.events.models import RegisterableEvent
from apps.events.public import publicly_visible, resolve_public_slug
from apps.festival.registry import ValueProblems

from . import audiences
from .models import Announcement, AnnouncementSeverity


class AnnouncementPagination(PublicPagination):
    """50 per page by default and at most 200 (plan section 8)."""

    page_size = 50
    max_page_size = 200


def active_queryset(*, event_slug: str | None = None, severity: str | None = None) -> QuerySet[Announcement]:
    """AN-4, AN-5. A hidden or unknown `event_slug` gives an empty list."""
    visible_events = publicly_visible(RegisterableEvent.objects.all()).values("pk")
    rows = Announcement.objects.filter(
        unpublished_at__isnull=True, published_at__isnull=False, published_at__lte=Now()
    ).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=Now()))
    rows = rows.filter(Q(event__isnull=True) | Q(event_id__in=visible_events))
    if event_slug is not None:
        event = resolve_public_slug(event_slug)
        rows = rows.none() if event is None else rows.filter(event_id=event.pk)
    if severity is not None:
        rows = rows.filter(severity=severity)
    return rows.order_by("-is_pinned", "-published_at", "-id")


def parse_event_filter(raw: str | None) -> str | None:
    """`?event=`: a slug in the 4.3 pattern, else `ValueProblems` (400 `errors.event`)."""
    return None if raw is None else slugs.parse("event", raw)


def parse_severity_filter(raw: str | None) -> str | None:
    if raw is None:
        return None
    if raw not in AnnouncementSeverity.values:
        raise ValueProblems({"severity": f"Must be one of: {', '.join(AnnouncementSeverity.values)}."})
    return raw


def parse_mine_filter(raw: str | None) -> bool:
    """`?mine=`: `true` or `false` (default False), else `ValueProblems` (400 `errors.mine`)."""
    if raw is None:
        return False
    if raw == "true":
        return True
    if raw == "false":
        return False
    raise ValueProblems({"mine": "Must be true or false."})


def confirmed_event_ids_for(account_id: int, event_ids: Iterable[int]) -> set[int]:
    """Which of `event_ids` the participant holds a confirmed registration for (fail-closed: empty without a
    registered audience provider)."""
    ids = {eid for eid in event_ids if eid is not None}
    if not ids:
        return set()
    provider = audiences.get_event_audience()
    if provider is None:
        return set()
    return provider.confirmed_event_ids(account_id=account_id, event_ids=ids)


def local_iso(moment) -> str | None:
    return None if moment is None else timezone.localtime(moment).isoformat()


def event_map(rows: list[Announcement]) -> dict[int, dict[str, Any]]:
    ids = {a.event_id for a in rows if a.event_id is not None}
    if not ids:
        return {}
    found = RegisterableEvent.objects.filter(pk__in=ids).values("pk", "slug", "title")
    return {e["pk"]: e for e in found}


def public_item(row: Announcement, events: dict[int, dict[str, Any]]) -> dict[str, Any]:
    event = events.get(row.event_id) if row.event_id is not None else None
    return {
        "id": row.ref,
        "title": row.title,
        "body": row.body,  # Markdown source: render with raw HTML disabled (CONVENTIONS 9d)
        "severity": row.severity,
        "event": None if event is None else {"slug": event["slug"], "title": event["title"]},
        "published_at": local_iso(row.published_at),
        "expires_at": local_iso(row.expires_at),
        "is_pinned": row.is_pinned,
    }


def public_rows(rows: list[Announcement]) -> list[dict[str, Any]]:
    events = event_map(rows)
    return [public_item(row, events) for row in rows]
