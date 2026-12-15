"""Create, edit and unpublish an announcement (slice 4.7b1 plan sections 5.1 to 5.3; AN-2 to AN-8, AN-13,
AN-18, AN-19; FR-CNT-6, FR-CNT-7, FR-CNT-10).

Keyword-only, no `**` unpacking, one `transaction.atomic()` per operation inside `retry_on_conflict` (TD-22).
Every input is checked before any query (a NUL or an oversized value is a 400, never a 500). The lock order is
the plan's 6.1: the Admin `FOR SHARE` (G1, re-read as stored now), then the announcement `FOR NO KEY UPDATE`,
then its dispatch `FOR NO KEY UPDATE`, then its pending email rows `FOR UPDATE SKIP LOCKED`.

Interpretations worth knowing:
- The state is derived (AN-3), never stored. An unpublished announcement is terminal: to publish it again,
  create a new one. There is no delete.
- A `published_at` at or before now is stored as now, so an announcement cannot be back-dated (AN-19).
- Audit metadata is ids, enums, counts and field names only: never the title, the body or an address (SD-88).
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.db import IntegrityError, connection, transaction
from django.db.models import Count
from django.utils import timezone

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.events import validation as v
from apps.events.locks import NO_KEY_UPDATE, lock_rows
from apps.events.models import RegisterableEvent
from apps.festival.registry import ValueProblems, clean_text
from apps.ledger.keys import ALPHABET, LENGTH, MAX_ATTEMPTS
from apps.notifications import service as email_service
from apps.notifications.models import EmailLog, EmailState

from . import audiences, integrity
from .models import (
    ANNOUNCEMENT_REF_PREFIX,
    MAX_ANNOUNCEMENT_BODY,
    MAX_ANNOUNCEMENT_TITLE,
    MAX_EXPIRY_DAYS,
    MAX_OPEN_ANNOUNCEMENTS,
    MAX_PINNED_ANNOUNCEMENTS,
    MAX_PUBLISH_AHEAD_DAYS,
    Announcement,
    AnnouncementDispatch,
    AnnouncementSeverity,
    DispatchState,
)

ANNOUNCEMENT_CAPS_LOCK = "techfiesta.content.announcement_caps"  # an advisory lock for the two caps (AN-19)
CREATE_FIELDS = frozenset(
    {
        "title",
        "body",
        "severity",
        "event_id",
        "published_at",
        "expires_at",
        "is_pinned",
        "email_dispatch",
        "acknowledge_email_irrevocable",
    }
)
EDIT_FIELDS = CREATE_FIELDS | {"version", "reason"}
EDITABLE = (
    "title",
    "body",
    "severity",
    "event_id",
    "published_at",
    "expires_at",
    "is_pinned",
    "email_dispatch",
)
MAX_VERSION = 2_147_483_647
CAN_NOT_RECALL = (
    "Email cannot be recalled once sent. "
    "Editing or unpublishing later will not change emails already delivered."
)
EMAIL_NOT_AVAILABLE = "Email for event announcements is not available."
TERMINAL_MESSAGE = "This announcement was unpublished."

# States (AN-3).
DRAFT, SCHEDULED, LIVE, EXPIRED, UNPUBLISHED = "DRAFT", "SCHEDULED", "LIVE", "EXPIRED", "UNPUBLISHED"
STATES = (DRAFT, SCHEDULED, LIVE, EXPIRED, UNPUBLISHED)


def derive_state(row: Announcement, now: datetime) -> str:
    if row.unpublished_at is not None:
        return UNPUBLISHED
    if row.published_at is None:
        return DRAFT
    if row.published_at > now:
        return SCHEDULED
    if row.expires_at is not None and row.expires_at <= now:
        return EXPIRED
    return LIVE


@dataclass(frozen=True)
class Unpublished:
    row: Announcement
    replayed: bool
    sent: int = 0
    cancelled: int = 0
    in_flight: int = 0
    had_dispatch: bool = False


# --- hooks (race tests replace them; no-ops) --------------------------------------------------------------


def after_announcement_locked() -> None:
    """Called once an edit or an unpublish holds the announcement lock."""


# --- parsing (pure) ---------------------------------------------------------------------------------------


def _title(path: str, raw: Any) -> str:
    value = clean_text(path, raw, max_length=MAX_ANNOUNCEMENT_TITLE)
    if len(value) < 2:
        raise ValueProblems({path: "Must be at least 2 characters."})
    if "=?" in value:  # a mail encoded word (4.7a B M-2)
        raise ValueProblems({path: "Must not contain =?."})
    return value


def _body(path: str, raw: Any) -> str:
    value = v.markdown(path, raw, max_length=MAX_ANNOUNCEMENT_BODY)
    if not value:
        raise ValueProblems({path: "Must not be blank."})
    return value


def parse(data: Any, *, creating: bool) -> dict[str, Any]:
    """The fields present, parsed strictly and every problem reported together. For a create `title`, `body`
    and `severity` are required and the rest take their defaults."""
    if not isinstance(data, dict):
        raise v.invalid({"body": "Send a JSON object."})
    v.reject_unknown(data, CREATE_FIELDS if creating else EDIT_FIELDS)
    problems = v.Problems()
    out: dict[str, Any] = {}
    present = set(data)

    def want(name: str) -> bool:
        return name in present

    if creating or want("title"):
        out["title"] = problems.run(_title, "title", data.get("title"))
    if creating or want("body"):
        out["body"] = problems.run(_body, "body", data.get("body"))
    if creating or want("severity"):
        out["severity"] = problems.run(
            v.choice, "severity", data.get("severity"), tuple(AnnouncementSeverity.values)
        )
    if want("event_id"):
        out["event_id"] = problems.run(
            v.integer, "event_id", data.get("event_id"), low=1, high=v.MAX_STORABLE, nullable=True
        )
    elif creating:
        out["event_id"] = None
    for name in ("published_at", "expires_at"):
        if want(name):
            out[name] = problems.run(v.instant, name, data.get(name))
        elif creating:
            out[name] = None
    for name in ("is_pinned", "email_dispatch"):
        if want(name):
            out[name] = problems.run(v.boolean, name, data.get(name))
        elif creating:
            out[name] = False
    if want("acknowledge_email_irrevocable"):
        out["acknowledge_email_irrevocable"] = problems.run(
            v.boolean, "acknowledge_email_irrevocable", data.get("acknowledge_email_irrevocable")
        )
    problems.check()
    return out


def _version(raw: Any) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= MAX_VERSION:
        raise v.field_error("version", "Must be a whole number of 1 or more.")
    return raw


def _stale(row: Announcement):
    return v.field_error("version", f"The current version is {row.version}.", status=409)


def _terminal():
    return v.field_error("announcement", TERMINAL_MESSAGE, status=409)


# --- shared reads and locks -------------------------------------------------------------------------------


def _new_ref() -> str:
    bits = secrets.randbits(5 * LENGTH)
    return ANNOUNCEMENT_REF_PREFIX + "".join(ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH))


def _take_caps_lock() -> None:
    """Serialises the two caps (AN-19): without it two Admins could each pass the count and both insert."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_advisory_key(ANNOUNCEMENT_CAPS_LOCK)])


def _advisory_key(name: str) -> int:
    from apps.events.locks import advisory_key

    return advisory_key(name)


def _event_for(event_id: int | None) -> RegisterableEvent | None:
    if event_id is None:
        return None
    event = RegisterableEvent.objects.filter(pk=event_id).first()
    if event is None:
        raise v.field_error("event_id", "There is no such event.")
    if event.archived_at is not None:
        raise v.field_error("event_id", "The event is archived.")
    return event


def _check_caps(*, now: datetime, pinned: bool, exclude_pk: int | None, adding: bool) -> None:
    """At most 200 non-terminal announcements, and at most 10 pinned at once (AN-19). `adding`: a new row
    is being inserted (it counts against the first cap)."""
    open_rows = Announcement.objects.filter(unpublished_at__isnull=True)
    if exclude_pk is not None:
        open_rows = open_rows.exclude(pk=exclude_pk)
    if adding and open_rows.count() >= MAX_OPEN_ANNOUNCEMENTS:
        raise v.field_error(
            "announcement",
            f"There are already {MAX_OPEN_ANNOUNCEMENTS} announcements that are not unpublished. "
            "Unpublish one first.",
            status=409,
        )
    if pinned:
        live_pinned = open_rows.filter(is_pinned=True).exclude(expires_at__lte=now).count()
        if live_pinned >= MAX_PINNED_ANNOUNCEMENTS:
            raise v.field_error(
                "is_pinned",
                f"At most {MAX_PINNED_ANNOUNCEMENTS} announcements can be pinned at once.",
                status=409,
            )


def _publication(published_at: datetime | None, *, now: datetime) -> datetime | None:
    """AN-19: a publication time at or before now is stored as now (no back-dating); at most 90 days ahead."""
    if published_at is None:
        return None
    if published_at > now + timedelta(days=MAX_PUBLISH_AHEAD_DAYS):
        raise v.field_error("published_at", f"Must be at most {MAX_PUBLISH_AHEAD_DAYS} days ahead.")
    return max(published_at, now)


def _expiry(expires_at: datetime | None, *, start: datetime | None, now: datetime) -> None:
    """AN-19: the expiry is after the publication time (and after now), and at most 180 days after it."""
    if expires_at is None:
        return
    base = start if start is not None else now
    if expires_at <= max(base, now):
        raise v.field_error("expires_at", "Must be in the future and after the publication time.")
    if expires_at > base + timedelta(days=MAX_EXPIRY_DAYS):
        raise v.field_error(
            "expires_at", f"Must be at most {MAX_EXPIRY_DAYS} days after the publication time."
        )


def _check_email(
    *, email_dispatch: bool, event_id: int | None, was_on: bool, acknowledged: bool | None, dispatched: bool
) -> None:
    """AN-7, V-3: email needs the acknowledgement (when turned on) and a registered audience provider when
    scoped to an event."""
    if email_dispatch and event_id is not None and audiences.get_event_audience() is None:
        raise v.field_error("email_dispatch", EMAIL_NOT_AVAILABLE)
    if email_dispatch and not was_on and acknowledged is not True:
        raise v.field_error(
            "acknowledge_email_irrevocable",
            "Confirm that email cannot be recalled once sent (send acknowledge_email_irrevocable: true).",
        )
    if dispatched and email_dispatch != was_on:
        raise v.field_error(
            "email_dispatch", "The email has already started, so this can no longer change.", status=409
        )


def _insert(values: dict[str, Any], *, admin: Account, now: datetime) -> Announcement:
    for attempt in range(MAX_ATTEMPTS):
        try:
            with (
                transaction.atomic()
            ):  # the savepoint: a collision or a refusal leaves the transaction usable
                return Announcement.objects.create(
                    ref=_new_ref(),
                    title=values["title"],
                    body=values["body"],
                    severity=values["severity"],
                    event_id=values["event_id"],
                    published_at=values["published_at"],
                    expires_at=values["expires_at"],
                    is_pinned=values["is_pinned"],
                    email_dispatch=values["email_dispatch"],
                    email_acknowledged_at=now if values["email_dispatch"] else None,
                    created_by=admin,
                    updated_by=admin,
                    version=1,
                )
        except IntegrityError as exc:
            if constraint_name(exc) == "content_ann_ref_key" and attempt + 1 < MAX_ATTEMPTS:
                continue
            refusal = integrity.refusal_for(exc)
            if refusal is not None:
                raise refusal from exc
            raise
    raise AssertionError("unreachable")  # pragma: no cover


def _record_published(
    row: Announcement,
    *,
    admin: Account,
    correlation_id: uuid.UUID,
    source_address,
    now: datetime,
    event_ref: str,
) -> None:
    audit.record(
        AuditAction.ANNOUNCEMENT_PUBLISHED,
        actor=admin,
        correlation_id=correlation_id,
        source_address=source_address,
        target=("announcement", row.ref),
        event_ref=event_ref,
        previous_status=DRAFT,
        new_status=derive_state(row, now),
        metadata={
            "published_at": row.published_at.isoformat() if row.published_at else None,
            "scheduled": bool(row.published_at and row.published_at > now),
        },
    )


# --- create (5.1) -----------------------------------------------------------------------------------------


def create(*, actor_id: int, data: object, correlation_id: uuid.UUID, source_address: str | None = None):
    values = parse(data, creating=True)
    acknowledged = values.pop("acknowledge_email_irrevocable", None)

    def run() -> Announcement:
        with transaction.atomic():
            admin = current_actor(actor_id, roles={Role.ADMIN}, lock="share")  # G1
            _take_caps_lock()
            now = timezone.now()
            event = _event_for(values["event_id"])
            published_at = _publication(values["published_at"], now=now)
            _expiry(values["expires_at"], start=published_at, now=now)
            _check_email(
                email_dispatch=values["email_dispatch"],
                event_id=values["event_id"],
                was_on=False,
                acknowledged=acknowledged,
                dispatched=False,
            )
            _check_caps(now=now, pinned=values["is_pinned"], exclude_pk=None, adding=True)
            row = _insert({**values, "published_at": published_at}, admin=admin, now=now)
            event_ref = event.ref if event else ""
            audit.record(
                AuditAction.ANNOUNCEMENT_CREATED,
                actor=admin,
                correlation_id=correlation_id,
                source_address=source_address,
                target=("announcement", row.ref),
                event_ref=event_ref,
                new_status=derive_state(row, now),
                metadata={
                    "severity": row.severity,
                    "state": derive_state(row, now),
                    "pinned": row.is_pinned,
                    "email_dispatch": row.email_dispatch,
                },
            )
            if row.published_at is not None:
                _record_published(
                    row,
                    admin=admin,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    now=now,
                    event_ref=event_ref,
                )
            return row

    return retry_on_conflict(run)


# --- edit (5.2) -------------------------------------------------------------------------------------------


def _lock_announcement(ref_pk: int) -> Announcement | None:
    if not lock_rows(Announcement, [ref_pk], NO_KEY_UPDATE):
        return None
    after_announcement_locked()
    return Announcement.objects.filter(pk=ref_pk).first()


def _pre_read(ref: str) -> Announcement:
    """A plain read of the row to lock: an unknown reference is a 404 before anything is locked."""
    row = Announcement.objects.filter(ref=ref).first()
    if row is None:
        raise v.not_found("There is no such announcement.")
    return row


def has_dispatch(announcement_id: int) -> bool:
    return AnnouncementDispatch.objects.filter(announcement_id=announcement_id).exists()


def update(
    *, actor_id: int, ref: str, data: object, correlation_id: uuid.UUID, source_address: str | None = None
):
    """Edit an announcement. Returns `(row, dispatched)`: whether a dispatch exists (the response then carries
    the AN-13 `email_notice`)."""
    body = dict(data) if isinstance(data, dict) else data
    values = parse(body, creating=False)
    version = _version(body.get("version"))
    reason = v.reason(body.get("reason"), required=False)
    acknowledged = values.pop("acknowledge_email_irrevocable", None)
    values.pop("version", None)
    values.pop("reason", None)
    pre = _pre_read(ref)

    def run() -> tuple[Announcement, bool]:
        with transaction.atomic():
            admin = current_actor(actor_id, roles={Role.ADMIN}, lock="share")  # G1
            row = _lock_announcement(pre.pk)
            if row is None:
                raise v.not_found("There is no such announcement.")
            if row.version != version:
                raise _stale(row)
            if row.unpublished_at is not None:
                raise _terminal()
            _take_caps_lock()
            now = timezone.now()
            dispatched = has_dispatch(row.pk)
            before_state = derive_state(row, now)
            changed: list[str] = []
            new = {name: getattr(row, name) for name in EDITABLE}
            for name in EDITABLE:
                if name in values and values[name] != new[name]:
                    new[name] = values[name]
                    changed.append(name)
            if "event_id" in changed and dispatched:
                raise v.field_error(
                    "event_id",
                    "The email has already started, so the event can no longer change.",
                    status=409,
                )
            if "published_at" in changed:
                if row.published_at is not None and row.published_at <= now:  # LIVE or EXPIRED: AN-3
                    raise v.field_error(
                        "published_at",
                        "A published announcement keeps its publication time and cannot return to a draft.",
                        status=409,
                    )
                new["published_at"] = _publication(new["published_at"], now=now)
            if "expires_at" in changed or "published_at" in changed:
                _expiry(new["expires_at"], start=new["published_at"], now=now)
            event = _event_for(new["event_id"]) if "event_id" in changed else _event_of(row)
            _check_email(
                email_dispatch=new["email_dispatch"],
                event_id=new["event_id"],
                was_on=row.email_dispatch,
                acknowledged=acknowledged,
                dispatched=dispatched,
            )
            if not changed:
                raise v.invalid({}, v.NO_CHANGE_MESSAGE)
            if "is_pinned" in changed and new["is_pinned"]:
                _check_caps(now=now, pinned=True, exclude_pk=row.pk, adding=False)
            for name in changed:
                setattr(row, name, new[name])
            if "email_dispatch" in changed and new["email_dispatch"]:
                row.email_acknowledged_at = now
            elif "email_dispatch" in changed:
                row.email_acknowledged_at = None
            row.version += 1
            row.updated_by = admin
            row.updated_at = now
            try:
                with transaction.atomic():
                    row.save()
            except IntegrityError as exc:
                refusal = integrity.refusal_for(exc)
                if refusal is not None:
                    raise refusal from exc
                raise
            event_ref = event.ref if event else ""
            audit.record(
                AuditAction.ANNOUNCEMENT_CHANGED,
                actor=admin,
                correlation_id=correlation_id,
                source_address=source_address,
                target=("announcement", row.ref),
                event_ref=event_ref,
                reason=reason,
                previous_status=before_state,
                new_status=derive_state(row, now),
                metadata={"fields": sorted(changed), "email_dispatched": dispatched},
            )
            if "published_at" in changed and row.published_at is not None:
                _record_published(
                    row,
                    admin=admin,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    now=now,
                    event_ref=event_ref,
                )
            return row, dispatched

    return retry_on_conflict(run)


def _event_of(row: Announcement) -> RegisterableEvent | None:
    return RegisterableEvent.objects.filter(pk=row.event_id).first() if row.event_id else None


# --- unpublish (5.3) --------------------------------------------------------------------------------------


def email_counts(correlation_id: uuid.UUID) -> dict[str, int]:
    """sent, pending, failed and cancelled for one dispatch, from the email log (AN-10)."""
    rows = (
        EmailLog.objects.filter(correlation_id=correlation_id, template="announcement")
        .values("state", "last_error")
        .annotate(n=Count("pk"))
    )
    counts = {"sent": 0, "pending": 0, "failed": 0, "cancelled": 0}
    for row in rows:
        if row["state"] == EmailState.SENT:
            counts["sent"] += row["n"]
        elif row["state"] == EmailState.PENDING:
            counts["pending"] += row["n"]
        elif row["last_error"] in (email_service.CANCELLED, email_service.NOT_CURRENT):
            counts["cancelled"] += row["n"]
        else:
            counts["failed"] += row["n"]
    return counts


def cancel_pending(correlation_id: uuid.UUID) -> int:
    """Mark the dispatch's `PENDING` email rows `FAILED` / `cancelled`, skipping a row another worker holds
    (it is the in-flight one, and the currency check stops it). Returns how many were cancelled."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE notifications_emaillog SET state = %s, last_error = %s WHERE id IN ("
            "SELECT id FROM notifications_emaillog WHERE correlation_id = %s AND template = 'announcement' "
            "AND state = %s ORDER BY id FOR UPDATE SKIP LOCKED)",
            [EmailState.FAILED, email_service.CANCELLED, str(correlation_id), EmailState.PENDING],
        )
        return cursor.rowcount


def unpublish(
    *,
    actor_id: int,
    ref: str,
    version: object,
    reason: object,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> Unpublished:
    text = v.reason(reason, required=True, message="A reason is required to unpublish.")
    expected = _version(version)
    pre = _pre_read(ref)

    def run() -> Unpublished:
        with transaction.atomic():
            admin = current_actor(actor_id, roles={Role.ADMIN}, lock="share")  # G1
            row = _lock_announcement(pre.pk)
            if row is None:
                raise v.not_found("There is no such announcement.")
            dispatch = AnnouncementDispatch.objects.filter(announcement_id=row.pk).order_by("pk").first()
            if row.unpublished_at is not None:  # a replay (idempotent by the terminal state)
                counts = email_counts(dispatch.correlation_id) if dispatch else {}
                return Unpublished(
                    row,
                    True,
                    sent=counts.get("sent", 0),
                    cancelled=counts.get("cancelled", 0),
                    in_flight=counts.get("pending", 0),
                    had_dispatch=dispatch is not None,
                )
            if row.version != expected:
                raise _stale(row)
            now = timezone.now()
            if row.published_at is None:
                raise v.field_error(
                    "announcement",
                    "A draft has not been published; there is nothing to unpublish.",
                    status=409,
                )
            before_state = derive_state(row, now)
            row.unpublished_at = now
            row.unpublished_by = admin
            row.unpublish_reason = text
            row.version += 1
            row.updated_by = admin
            row.updated_at = now
            sent = cancelled = in_flight = 0
            if dispatch is not None:
                locked = (
                    AnnouncementDispatch.objects.select_for_update(no_key=True).filter(pk=dispatch.pk).first()
                )
                assert locked is not None  # noqa: S101  (the row cannot be deleted)
                cancelled_now = locked.state != DispatchState.CANCELLED
                if cancelled_now:
                    locked.state = DispatchState.CANCELLED
                    locked.cancelled_at = now
                    locked.save(update_fields=["state", "cancelled_at"])
                cancelled = cancel_pending(locked.correlation_id)
                counts = email_counts(locked.correlation_id)
                sent = counts["sent"]
                in_flight = counts["pending"]
                cancelled = counts["cancelled"]
            row.save()
            event = _event_of(row)
            audit.record(
                AuditAction.ANNOUNCEMENT_UNPUBLISHED,
                actor=admin,
                correlation_id=correlation_id,
                source_address=source_address,
                target=("announcement", row.ref),
                event_ref=event.ref if event else "",
                reason=text,
                previous_status=before_state,
                new_status=UNPUBLISHED,
                metadata={"emails_sent": sent, "emails_cancelled": cancelled, "emails_in_flight": in_flight},
            )
            if dispatch is not None and cancelled_now:
                audit.record(
                    AuditAction.ANNOUNCEMENT_EMAIL_CANCELLED,
                    actor=admin,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    target=("announcement", row.ref),
                    event_ref=event.ref if event else "",
                    metadata={"cause": "UNPUBLISHED", "cancelled": cancelled},
                )
            return Unpublished(
                row,
                False,
                sent=sent,
                cancelled=cancelled,
                in_flight=in_flight,
                had_dispatch=dispatch is not None,
            )

    return retry_on_conflict(run)


# --- the notices the responses carry (AN-13, AT-CNT-03) ---------------------------------------------------


def _emails(n: int) -> str:
    return f"{n:,} email" + ("" if n == 1 else "s")


def unpublish_notice(result: Unpublished) -> str | None:
    """What the Admin is told about email after an unpublish (B-2; FR-CNT-10)."""
    if not result.row.email_dispatch:
        return None
    if not result.had_dispatch:
        return "The email for this announcement had not started, so none will be sent."
    verb = "was" if result.sent == 1 else "were"
    text = f"{_emails(result.sent)} {verb} already sent and cannot be recalled."
    n = result.cancelled
    text += f" {n:,} queued {'email was' if n == 1 else 'emails were'} cancelled."
    if result.in_flight:
        was = "was" if result.in_flight == 1 else "were"
        text += f" {_emails(result.in_flight)} {was} being sent at that moment and may still arrive."
    return text


EDIT_NOTICE = "Emails already sent or queued keep the earlier text."
