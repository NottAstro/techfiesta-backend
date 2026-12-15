"""The Admin payloads of the announcement routes (slice 4.7b1 plan section 8; FR-CNT-6, FR-CNT-10, FR-CNT-11).

Every body is built from reads inside the caller's `read_snapshot()`. Timestamps are ISO 8601 in Asia/Kolkata
(FR-API-8). `last_error` of a delivery is an exception type, `not-current` or `cancelled`, never a message."""

from __future__ import annotations

from typing import Any

from django.db.models import Count
from django.utils import timezone

from apps.accounts.models import Account
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.service import CANCELLED, NOT_CURRENT

from . import announcements
from .announcement_public import event_map, local_iso, public_item
from .models import Announcement, AnnouncementDispatch, DispatchAudience


def email_blocks(rows: list[Announcement]) -> dict[int, dict[str, Any] | None]:
    """The `email` object of each announcement (None when it is not marked for email), from one dispatch read
    and one grouped count over the email log."""
    marked = [a for a in rows if a.email_dispatch]
    result: dict[int, dict[str, Any] | None] = {a.pk: None for a in rows}
    if not marked:
        return result
    dispatches = {
        d.announcement_id: d
        for d in AnnouncementDispatch.objects.filter(announcement_id__in=[a.pk for a in marked])
    }
    correlations = [d.correlation_id for d in dispatches.values()]
    counts: dict[Any, dict[str, int]] = {}
    if correlations:
        grouped = (
            EmailLog.objects.filter(correlation_id__in=correlations, template="announcement")
            .values("correlation_id", "state", "last_error")
            .annotate(n=Count("pk"))
        )
        for g in grouped:
            c = counts.setdefault(g["correlation_id"], {"sent": 0, "pending": 0, "failed": 0, "cancelled": 0})
            if g["state"] == EmailState.SENT:
                c["sent"] += g["n"]
            elif g["state"] == EmailState.PENDING:
                c["pending"] += g["n"]
            elif g["last_error"] in (CANCELLED, NOT_CURRENT):
                c["cancelled"] += g["n"]
            else:
                c["failed"] += g["n"]
    for a in marked:
        d = dispatches.get(a.pk)
        if d is None:
            result[a.pk] = {
                "state": "WAITING",
                "audience": (
                    DispatchAudience.EVENT_CONFIRMED.value
                    if a.event_id is not None
                    else DispatchAudience.ALL_PARTICIPANTS.value
                ),
                "recipients": 0,
                "suppressed": 0,
                "sent": 0,
                "pending": 0,
                "failed": 0,
                "cancelled": 0,
                "started_at": None,
                "fanned_out_at": None,
                "rate_per_minute": None,
            }
            continue
        c = counts.get(d.correlation_id, {"sent": 0, "pending": 0, "failed": 0, "cancelled": 0})
        result[a.pk] = {
            "state": d.state,
            "audience": d.audience,
            "recipients": d.queued_count,
            "suppressed": d.suppressed_count,
            **c,
            "started_at": local_iso(d.started_at),
            "fanned_out_at": local_iso(d.fanned_out_at),
            "rate_per_minute": d.rate_per_minute,
        }
    return result


def admin_rows(rows: list[Announcement]) -> list[dict[str, Any]]:
    now = timezone.now()
    events = event_map(rows)
    emails = email_blocks(rows)
    creators = dict(
        Account.objects.filter(pk__in={a.created_by_id for a in rows}).values_list("pk", "full_name")
    )
    out = []
    for a in rows:
        item = public_item(a, events)
        event = events.get(a.event_id) if a.event_id is not None else None
        out.append(
            {
                **item,
                "event": None
                if event is None
                else {"id": event["pk"], "slug": event["slug"], "title": event["title"]},
                "state": announcements.derive_state(a, now),
                "email_dispatch": a.email_dispatch,
                "email": emails[a.pk],
                "created_by": {"name": creators.get(a.created_by_id, "")},
                "created_at": local_iso(a.created_at),
                "updated_at": local_iso(a.updated_at),
                "unpublished_at": local_iso(a.unpublished_at),
                "unpublish_reason": a.unpublish_reason,
                "version": a.version,
            }
        )
    return out


def delivery_rows(rows: list[EmailLog]) -> list[dict[str, Any]]:
    people = {
        a.pk: a
        for a in Account.objects.filter(pk__in={r.account_id for r in rows if r.account_id}).only(
            "full_name", "unique_user_id", "email"
        )
    }
    out = []
    for r in rows:
        person = people.get(r.account_id)
        out.append(
            {
                "recipient": {
                    "full_name": person.full_name if person else "",
                    "unique_user_id": person.unique_user_id if person else None,
                    "email": r.recipient,
                },
                "state": r.state,
                "attempts": r.attempts,
                "last_error": r.last_error,
                "sent_at": local_iso(r.sent_at),
                "next_attempt_at": local_iso(r.next_attempt_at),
            }
        )
    return out
