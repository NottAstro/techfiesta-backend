"""The announcement email: its template, its currency check and the caller's own status (slice 4.7b1 plan
AN-11, AN-14, AN-15, AN-16; B-1 to B-3; FR-CNT-8, FR-CNT-13, FR-CNT-15, FR-CNT-16).

The template `announcement` (kind NOTICE) is registered from `ContentConfig.ready()`. Its text always
comes from
the dispatch SNAPSHOT (AN-13), found by the email row's `correlation_id`, never from the live announcement, so
every recipient gets the same committed text whatever is edited later. `current(row)` is the F1 path for this
template: the row is sent only while the dispatch is not cancelled, the announcement is not unpublished or
expired, the account is ACTIVE and has not opted out (B-2, AN-14). It uses plain reads inside `deliver()`'s
savepoint.

This is one of the three modules allowed to read `NotificationPreference` (AN-15; an AST guard checks it)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.utils import timezone

from apps.accounts.models import AccountState, Role
from apps.notifications import templates
from apps.notifications.models import EmailLog, EmailState, NotificationPreference
from apps.notifications.templates import (
    GREETING,
    NAME,
    Kind,
    Placeholder,
    RenderContext,
    Template,
    TemplateSpec,
)

from . import audiences
from .models import Announcement, AnnouncementDispatch, DispatchAudience, DispatchState

SEVERITY_LABELS = {"INFO": "Notice", "IMPORTANT": "Important", "URGENT": "Urgent"}
HINT = (
    "You can turn off announcement emails in your account preferences. Emails about your account, sign-in "
    "codes, registrations and payments are always sent."
)
TRIGGER = "Announcements marked for email"
BODY = (
    "{{ greeting }}\n\n"
    "{{ title }}\n\n"
    "{{ announcement_body }}\n\n"
    "This is an announcement from {{ festival_name }}. {{ preferences_hint }}\n"
)
SUBJECT = "{{ severity_label }}: {{ title }}"


def _dispatch(ctx: RenderContext) -> AnnouncementDispatch:
    def find() -> AnnouncementDispatch:
        return AnnouncementDispatch.objects.get(correlation_id=ctx.row.correlation_id)

    return ctx.once("dispatch", find)  # type: ignore[return-value]


def _festival_name(ctx: RenderContext) -> str:
    from apps.festival.models import PlatformSettings

    name = PlatformSettings.objects.values_list("festival_name", flat=True).get(pk=1)
    return name or "the festival"  # configured by the Admin; never a literal (plan AN-11)


def is_current(row: Any) -> bool:
    """AN-14: whether this email may still be sent. Plain reads; any missing record means not current."""
    dispatch = AnnouncementDispatch.objects.filter(correlation_id=row.correlation_id).first()
    if dispatch is None or dispatch.state == DispatchState.CANCELLED:
        return False
    now = timezone.now()
    announcement = (
        Announcement.objects.filter(pk=dispatch.announcement_id)
        .values_list("unpublished_at", "expires_at")
        .first()
    )
    if announcement is None:
        return False
    unpublished_at, expires_at = announcement
    if unpublished_at is not None or (expires_at is not None and expires_at <= now):
        return False
    account = row.account
    if account is None or account.state != AccountState.ACTIVE or account.role != Role.PARTICIPANT:
        return False
    if dispatch.audience == DispatchAudience.EVENT_CONFIRMED:
        provider = audiences.get_event_audience()
        if provider is None or dispatch.event_id is None or row.account_id is None:
            return False
        if not provider.is_confirmed(event_id=dispatch.event_id, account_id=row.account_id):
            return False
    return not NotificationPreference.objects.filter(
        account_id=row.account_id, announcement_email=False
    ).exists()


def register() -> None:
    """Register the template (idempotent: a second call is a no-op)."""
    if str(Template.ANNOUNCEMENT) in templates.REGISTRY:
        return
    templates.register(
        TemplateSpec(
            key=str(Template.ANNOUNCEMENT),
            label="Announcement",
            trigger=TRIGGER + " (FR-CNT-8)",
            kind=Kind.NOTICE,
            placeholders=(
                GREETING,
                NAME,
                Placeholder(
                    "title",
                    "The announcement's title, as it was when the email started.",
                    "Venue change for a sample event",
                    required=True,
                    in_subject=True,
                ),
                Placeholder(
                    "severity_label",
                    "Urgent, Important or Notice.",
                    "Important",
                    in_subject=True,
                ),
                Placeholder(
                    "announcement_body",
                    "The announcement text, with its line breaks, as it was when the email started.",
                    "Sample announcement text.\n\nA second paragraph.",
                    required=True,
                    multiline=True,
                ),
                Placeholder(
                    "festival_name", "The festival's name from the festival configuration.", "the festival"
                ),
                Placeholder("preferences_hint", "How to turn announcement emails off.", HINT),
            ),
            subject=SUBJECT,
            body=BODY,
            providers={
                "greeting": templates.COMMON["greeting"],
                "name": templates.COMMON["name"],
                "title": lambda ctx: _dispatch(ctx).title,
                "severity_label": lambda ctx: SEVERITY_LABELS[_dispatch(ctx).severity],
                "announcement_body": lambda ctx: _dispatch(ctx).body,
                "festival_name": _festival_name,
                "preferences_hint": lambda ctx: HINT,
            },
            current=is_current,
        )
    )


# --- the caller's own status on the dashboard (AN-16) -----------------------------------------------------


def email_status(
    account_id: int,
    announcements: Iterable[Announcement],
    *,
    confirmed_event_ids: set[int] | None = None,
) -> dict[int, str | None]:
    """`SENT`, `PENDING`, `NOT_SENT`, `SUPPRESSED`, or None (not emailed) for each announcement, for one
    participant. Reads only the caller's own rows."""
    rows = list(announcements)
    wanted = [a for a in rows if a.email_dispatch]
    result: dict[int, str | None] = {a.pk: None for a in rows}
    if not wanted:
        return result
    if confirmed_event_ids is None:
        event_ids = {a.event_id for a in wanted if a.event_id is not None}
        provider = audiences.get_event_audience() if event_ids else None
        confirmed_event_ids = (
            provider.confirmed_event_ids(account_id=account_id, event_ids=event_ids)
            if provider is not None
            else set()
        )
    dispatches = {
        d.announcement_id: d
        for d in AnnouncementDispatch.objects.filter(announcement_id__in=[a.pk for a in wanted])
    }
    mine = {
        row["correlation_id"]: row["state"]
        for row in EmailLog.objects.filter(
            account_id=account_id,
            template="announcement",
            correlation_id__in=[d.correlation_id for d in dispatches.values()],
        ).values("correlation_id", "state")
    }
    opted_out = NotificationPreference.objects.filter(
        account_id=account_id, announcement_email=False
    ).exists()
    for announcement in wanted:
        announcement_id = announcement.pk
        dispatch = dispatches.get(announcement_id)
        if dispatch is None:
            if announcement.event_id is not None and announcement.event_id not in confirmed_event_ids:
                result[announcement_id] = "NOT_SENT"
            else:
                result[announcement_id] = "PENDING"  # live, marked, the fan-out has not started yet
            continue
        state = mine.get(dispatch.correlation_id)
        if state == EmailState.SENT:
            result[announcement_id] = "SENT"
        elif state == EmailState.PENDING:
            result[announcement_id] = "PENDING"
        elif state is not None:
            result[announcement_id] = "NOT_SENT"
        elif (
            dispatch.audience == DispatchAudience.EVENT_CONFIRMED
            and dispatch.event_id not in confirmed_event_ids
        ):
            result[announcement_id] = "NOT_SENT"
        elif opted_out:
            result[announcement_id] = "SUPPRESSED"
        elif dispatch.state == DispatchState.FANNING_OUT and (dispatch.cursor_account_id or 0) < account_id:
            result[announcement_id] = "PENDING"
        else:
            result[announcement_id] = "NOT_SENT"
    return result
