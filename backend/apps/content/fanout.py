"""The announcement email fan-out (slice 4.7b1 plan 5.4; AN-8, AN-9, AN-10, AN-13; B-1, B-2; FR-CNT-8,
FR-CNT-11).

Run every 60 s by `content.announcements_fan_out`; it never waits (every lock is `SKIP LOCKED`).

1. **Start.** For each live, email-marked announcement with no dispatch (at most 20 per run), in its own
   transaction: lock the announcement `FOR SHARE SKIP LOCKED` (an edit in progress means skip), re-check that
   it is live, then insert the dispatch with a snapshot of the title, body and severity (AN-13), the
   festival's
   current `announcement_emails_per_minute` and a new correlation id. A second worker that loses the race
   violates `content_dispatch_announcement_key` in a savepoint and skips (one dispatch ever, AN-8).
2. **Batches.** For each FANNING_OUT dispatch (at most 10 batches per run), one transaction per batch: the
   announcement `FOR SHARE SKIP LOCKED`; if it is now unpublished or expired the dispatch becomes
   CANCELLED and
   nothing more is queued (B-2); otherwise the dispatch `FOR NO KEY UPDATE SKIP LOCKED`, the next 500 ACTIVE
   participants after the cursor (ascending id), the opted-out ones counted as suppressed (B-1, B-3), one
   multi-row INSERT of the others with `next_attempt_at = started_at + floor(seq / rate)` minutes, and the
   cursor and counters, all in one transaction, so a crash resumes with each recipient queued exactly once.

Lock order (plan 6.1): announcement, then dispatch, then email rows. This is one of the three modules allowed
to read `NotificationPreference` (AN-15) and the only caller of `queue_bulk`."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from django.db import IntegrityError, connection, transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, AccountState, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events.models import RegisterableEvent
from apps.events.public import publicly_visible
from apps.festival.models import PlatformSettings
from apps.notifications import service as email_service
from apps.notifications.models import NotificationPreference
from apps.notifications.templates import Template

from . import announcements, audiences
from .announcement_email import TRIGGER
from .models import Announcement, AnnouncementDispatch, DispatchAudience, DispatchState

logger = logging.getLogger("apps.content.fanout")

BATCH_SIZE = 500
MAX_BATCHES_PER_RUN = 10
MAX_STARTS_PER_RUN = 20


# --- hooks (race tests replace them; no-ops) --------------------------------------------------------------


def after_start_locked() -> None:
    """Called after the start holds the announcement `FOR SHARE`, before the snapshot is read."""


def after_batch_locked() -> None:
    """Called after a batch holds the announcement and dispatch locks, before any recipient is read."""


def after_emails_queued() -> None:
    """Called after a batch's email rows were inserted, before the cursor and counters are updated (R5)."""


# --- helpers ----------------------------------------------------------------------------------------------


def _share_lock(announcement_id: int) -> bool:
    """The announcement `FOR SHARE SKIP LOCKED`: False when an edit or unpublish holds it (the job never
    waits). Takes the lock; the caller reads the row afterwards, in a new statement."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM content_announcement WHERE id = %s FOR SHARE SKIP LOCKED", [announcement_id]
        )
        return cursor.fetchone() is not None


def _is_live(row: Announcement, now: datetime) -> bool:
    return (
        row.unpublished_at is None
        and row.published_at is not None
        and row.published_at <= now
        and (row.expires_at is None or row.expires_at > now)
    )


def due_announcement_ids(now: datetime, limit: int = MAX_STARTS_PER_RUN) -> list[int]:
    """Live, email-marked announcements with no dispatch yet, oldest first (`content_ann_due_email_idx`).
    An event-scoped announcement waits until its event is publicly visible (V-7)."""
    started = AnnouncementDispatch.objects.filter(announcement_id=OuterRef("pk"))
    visible_events = publicly_visible(RegisterableEvent.objects.all()).values("pk")
    rows = (
        Announcement.objects.filter(
            email_dispatch=True,
            unpublished_at__isnull=True,
            published_at__lte=now,
        )
        .filter(Q(event__isnull=True) | Q(event_id__in=visible_events))
        .exclude(expires_at__lte=now)
        .exclude(Exists(started))
        .order_by("published_at", "pk")
    )
    return list(rows.values_list("pk", flat=True)[:limit])


def start(announcement_id: int, *, now: datetime | None = None) -> bool:
    """Begin the dispatch of one announcement; True when this call started it."""
    now = now or timezone.now()
    with transaction.atomic():
        if not _share_lock(announcement_id):
            return False
        after_start_locked()
        row = Announcement.objects.filter(pk=announcement_id).first()
        if row is None or not row.email_dispatch or not _is_live(row, now):
            return False
        event_ref = ""
        audience = DispatchAudience.ALL_PARTICIPANTS
        if row.event_id is not None:
            if audiences.get_event_audience() is None:
                logger.error("Announcement %s skipped: no event audience provider is registered.", row.ref)
                return False
            event = publicly_visible(RegisterableEvent.objects.filter(pk=row.event_id)).first()
            if event is None:
                return False
            event_ref = event.ref
            audience = DispatchAudience.EVENT_CONFIRMED
        rate = PlatformSettings.objects.values_list("announcement_emails_per_minute", flat=True).get(pk=1)
        correlation = uuid.uuid4()
        try:
            with transaction.atomic():  # the savepoint: losing the race leaves the transaction usable
                AnnouncementDispatch.objects.create(
                    announcement=row,
                    correlation_id=correlation,
                    title=row.title,
                    body=row.body,
                    severity=row.severity,
                    audience=audience,
                    event_id=row.event_id,
                    rate_per_minute=max(1, min(100, rate)),
                    state=DispatchState.FANNING_OUT,
                    queued_count=0,
                    suppressed_count=0,
                    started_at=now,
                )
        except IntegrityError as exc:
            if constraint_name(exc) == "content_dispatch_announcement_key":
                return False  # another worker won
            raise
        audit.record(
            AuditAction.ANNOUNCEMENT_EMAIL_STARTED,
            actor=audit.SYSTEM,
            correlation_id=correlation,
            target=("announcement", row.ref),
            event_ref=event_ref,
            metadata={
                "dispatch_correlation_id": str(correlation),
                "audience": audience.value,
                "event_ref": event_ref,
                "rate_per_minute": max(1, min(100, rate)),
            },
        )
    return True


def _cancel_dispatch(dispatch: AnnouncementDispatch, row: Announcement, *, cause: str, now: datetime) -> int:
    """The announcement was unpublished or expired while the dispatch was running (B-2)."""
    dispatch.state = DispatchState.CANCELLED
    dispatch.cancelled_at = now
    dispatch.save(update_fields=["state", "cancelled_at"])
    cancelled = announcements.cancel_pending(dispatch.correlation_id)
    event = RegisterableEvent.objects.filter(pk=row.event_id).first() if row.event_id else None
    audit.record(
        AuditAction.ANNOUNCEMENT_EMAIL_CANCELLED,
        actor=audit.SYSTEM,
        correlation_id=dispatch.correlation_id,
        target=("announcement", row.ref),
        event_ref=event.ref if event else "",
        metadata={"cause": cause, "cancelled": cancelled},
    )
    return cancelled


def run_batch(dispatch_id: int, *, now: datetime | None = None) -> dict[str, Any]:
    """Queue the next batch of one FANNING_OUT dispatch. Returns `{"result": ...}` where result is `skipped`,
    `cancelled` or `batch` (with `queued`, `suppressed` and `done`)."""
    now = now or timezone.now()
    announcement_id = (
        AnnouncementDispatch.objects.filter(pk=dispatch_id).values_list("announcement_id", flat=True).first()
    )
    if announcement_id is None:
        return {"result": "skipped"}
    with transaction.atomic():
        if not _share_lock(announcement_id):
            return {"result": "skipped"}
        row = Announcement.objects.get(pk=announcement_id)
        dispatch = (
            AnnouncementDispatch.objects.select_for_update(no_key=True, skip_locked=True)
            .filter(pk=dispatch_id, state=DispatchState.FANNING_OUT)
            .first()
        )
        if dispatch is None:
            return {"result": "skipped"}
        after_batch_locked()
        cause = (
            "UNPUBLISHED"
            if row.unpublished_at is not None
            else "EXPIRED"
            if row.expires_at is not None and row.expires_at <= now
            else None
        )
        if cause is not None:
            cancelled = _cancel_dispatch(dispatch, row, cause=cause, now=now)
            return {"result": "cancelled", "cancelled": cancelled}
        opted_out = NotificationPreference.objects.filter(account_id=OuterRef("pk"), announcement_email=False)
        cursor_id = dispatch.cursor_account_id or 0
        if dispatch.audience == DispatchAudience.EVENT_CONFIRMED:
            provider = audiences.get_event_audience()
            if provider is None or dispatch.event_id is None:
                logger.error(
                    "Announcement %s batch skipped: no event audience provider is registered.", row.ref
                )
                return {"result": "skipped"}
            candidate_ids = provider.confirmed_account_ids(
                event_id=dispatch.event_id, after_account_id=cursor_id, limit=BATCH_SIZE
            )
            people = (
                list(
                    Account.objects.filter(
                        role=Role.PARTICIPANT, state=AccountState.ACTIVE, pk__in=candidate_ids
                    )
                    .annotate(opted_out=Exists(opted_out))
                    .order_by("pk")
                )
                if candidate_ids
                else []
            )
            last_id = candidate_ids[-1] if candidate_ids else None
            done = len(candidate_ids) < BATCH_SIZE
        else:
            people = list(
                Account.objects.filter(role=Role.PARTICIPANT, state=AccountState.ACTIVE, pk__gt=cursor_id)
                .annotate(opted_out=Exists(opted_out))
                .order_by("pk")[:BATCH_SIZE]
            )
            last_id = people[-1].pk if people else None
            done = len(people) < BATCH_SIZE
        rows: list[tuple[Account, datetime]] = []
        suppressed = 0
        sequence = dispatch.queued_count
        for person in people:
            if person.opted_out:  # type: ignore[attr-defined]
                suppressed += 1
                continue
            rows.append(
                (person, dispatch.started_at + timedelta(minutes=sequence // dispatch.rate_per_minute))
            )
            sequence += 1
        email_service.queue_bulk(
            Template.ANNOUNCEMENT, rows=rows, trigger=TRIGGER, correlation_id=dispatch.correlation_id
        )
        after_emails_queued()
        if last_id is not None:
            dispatch.cursor_account_id = last_id
        dispatch.queued_count += len(rows)
        dispatch.suppressed_count += suppressed
        fields = ["cursor_account_id", "queued_count", "suppressed_count"]
        if done:
            dispatch.state = DispatchState.QUEUED
            dispatch.fanned_out_at = now
            fields += ["state", "fanned_out_at"]
        dispatch.save(update_fields=fields)
        if done:
            event = RegisterableEvent.objects.filter(pk=row.event_id).first() if row.event_id else None
            audit.record(
                AuditAction.ANNOUNCEMENT_EMAIL_QUEUED,
                actor=audit.SYSTEM,
                correlation_id=dispatch.correlation_id,
                target=("announcement", row.ref),
                event_ref=event.ref if event else "",
                metadata={"queued": dispatch.queued_count, "suppressed": dispatch.suppressed_count},
            )
    return {"result": "batch", "queued": len(rows), "suppressed": suppressed, "done": done}


def run(*, now: datetime | None = None) -> dict[str, int]:
    """One run of the job (plan 5.4). Errors are isolated per announcement or dispatch and logged by
    reference."""
    now = now or timezone.now()
    summary = {
        "started": 0,
        "batches": 0,
        "queued": 0,
        "suppressed": 0,
        "cancelled": 0,
        "skipped": 0,
        "errors": 0,
    }
    for announcement_id in due_announcement_ids(now):
        try:
            if start(announcement_id, now=now):
                summary["started"] += 1
            else:
                summary["skipped"] += 1
        except Exception as exc:  # noqa: BLE001  (isolated: the next announcement still starts)
            summary["errors"] += 1
            ref = Announcement.objects.filter(pk=announcement_id).values_list("ref", flat=True).first()
            logger.warning("Announcement %s did not start (%s).", ref, type(exc).__name__)
    for dispatch_id, ref in list(
        AnnouncementDispatch.objects.filter(state=DispatchState.FANNING_OUT)
        .order_by("pk")
        .values_list("pk", "announcement__ref")
    ):
        for _ in range(MAX_BATCHES_PER_RUN):
            try:
                outcome = run_batch(dispatch_id, now=now)
            except Exception as exc:  # noqa: BLE001  (isolated per dispatch; retried on the next run)
                summary["errors"] += 1
                logger.warning("Announcement %s batch failed (%s).", ref, type(exc).__name__)
                break
            if outcome["result"] == "skipped":
                summary["skipped"] += 1
                break
            if outcome["result"] == "cancelled":
                summary["cancelled"] += outcome.get("cancelled", 0)
                break
            summary["batches"] += 1
            summary["queued"] += outcome["queued"]
            summary["suppressed"] += outcome["suppressed"]
            if outcome["done"]:
                break
    return summary
