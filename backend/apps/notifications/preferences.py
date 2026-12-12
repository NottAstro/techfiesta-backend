"""A participant's email preferences (slice 4.7b1 plan 5.6; AN-15; B-3; FR-CNT-16; TB-13, TB-40).

One row per account; no row means "receive" (B-3). The preference may suppress ANNOUNCEMENT email and nothing
else: the signup and reset codes, the password-changed notice and every later transactional email never
read it.
Only three modules may reference `NotificationPreference` (an AST guard checks it): this one, and the
announcement
email and fan-out modules in `content`.

Turning email off also cancels the caller's own `PENDING` announcement emails in the same transaction
(`FAILED` / `cancelled`; a row another worker holds is skipped, and the currency check stops it at send time).
An unchanged value is a 200 with no write and no audit row (idempotent by value)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.events.locks import NO_KEY_UPDATE, lock_rows

from . import service
from .models import EmailState, NotificationPreference

DEFAULT_ANNOUNCEMENT_EMAIL = True  # B-3: receive until the participant turns it off
ALWAYS_SENT = "Emails about your account, sign-in codes, registrations and payments are always sent."


@dataclass(frozen=True)
class Updated:
    announcement_email: bool
    cancelled_pending: int
    changed: bool


def announcement_email_for(account_id: int) -> bool:
    row = (
        NotificationPreference.objects.filter(account_id=account_id)
        .values_list("announcement_email", flat=True)
        .first()
    )
    return DEFAULT_ANNOUNCEMENT_EMAIL if row is None else row


def _cancel_own_pending(account_id: int) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE notifications_emaillog SET state = %s, last_error = %s WHERE id IN ("
            "SELECT id FROM notifications_emaillog WHERE account_id = %s AND template = 'announcement' "
            "AND state = %s ORDER BY id FOR UPDATE SKIP LOCKED)",
            [EmailState.FAILED, service.CANCELLED, account_id, EmailState.PENDING],
        )
        return cursor.rowcount


def set_announcement_email(
    *, actor_id: int, value: bool, correlation_id: uuid.UUID, source_address: str | None = None
) -> Updated:
    """Set the caller's own announcement-email preference (idempotent by value)."""

    def run() -> Updated:
        with transaction.atomic():
            # One person's two requests queue here, so the audit row is written once.
            lock_rows(Account, [actor_id], NO_KEY_UPDATE)
            actor = current_actor(actor_id, roles={Role.PARTICIPANT})
            row = NotificationPreference.objects.filter(account_id=actor.pk).first()
            before = DEFAULT_ANNOUNCEMENT_EMAIL if row is None else row.announcement_email
            if before == value:
                return Updated(value, 0, False)
            if row is None:
                NotificationPreference.objects.create(account=actor, announcement_email=value)
            else:
                row.announcement_email = value
                row.updated_at = timezone.now()
                row.save(update_fields=["announcement_email", "updated_at"])
            cancelled = 0 if value else _cancel_own_pending(actor.pk)
            audit.record(
                AuditAction.NOTIFICATION_PREFERENCE_CHANGED,
                actor=actor,
                participant=actor,
                correlation_id=correlation_id,
                source_address=source_address,
                target=("notification_preference", actor.unique_user_id or str(actor.pk)),
                metadata={"announcement_email_before": before, "announcement_email_after": value},
            )
            return Updated(value, cancelled, True)

    return retry_on_conflict(run)
