"""Queueing and delivering email (FR-CNT-12, FR-CNT-13, FR-CNT-14; TB-12, TB-47, TB-65 narrowed).

`queue_email` must be called inside the business transaction: it writes a `PENDING` `EmailLog` row there, so
the email exists exactly when the change that caused it commits, and asks the worker to send it once the
transaction has committed. `EmailLog` is the outbox: if the broker cannot be reached at that moment, the row
stays `PENDING` and the scheduled sweep sends it.

`deliver` claims one row with `SELECT … FOR UPDATE SKIP LOCKED`, so two workers never send the same email.
Rendering (and, for credential templates, minting the OTP or setup token, TB-47) and sending happen in a
savepoint: a credential minted for an email that could not be sent is rolled back with it. The row then
records the outcome: `SENT`, or a retry with backoff and finally `FAILED`. Only the exception's type is kept
as the error, never a message that could carry an address or a credential.

Stale credential emails (F1, owner decision 2026-12-08): for a credential template the worker first locks
the account row (`FOR NO KEY UPDATE SKIP LOCKED`: it never blocks foreign-key inserts or waits behind a
business operation) and only then claims the email row: the same relative order as business operations,
which lock the account before they queue. The renderer mints from the locked account, not the row's join
copy. A minting helper that finds the email no longer current (a newer request exists, or the account no
longer qualifies) raises `CredentialNotCurrent`: the row becomes `FAILED` with `last_error` `not-current`,
nothing is minted or sent, no attempt is used and no retry is scheduled. A business operation that
supersedes pending credential emails marks them `FAILED` / `cancelled` with
`cancel_pending_credential_emails`. An account whose row is locked by someone else leaves the email
`PENDING` for the sweep, without using an attempt. Both markers cannot collide with an exception class name,
which is what a delivery failure records.

Stale decision emails (AUD-20): an approval or rejection email is rendered from the live account, so it takes
the same account lock and is refused the same way (`FAILED` / `not-current`) unless no newer decision email
exists for the account and the account is still `ACTIVE` (approved) or `REJECTED` (rejected).

Template version (4.7a ET-14, review L-1): the text comes from one read of the latest template version, taken
inside the savepoint (`templates.select`) and never re-read. The row records that version in the same UPDATE
as the outcome, on `SENT` and on a counted failure only. A counted failure before any version was selected
writes NULL explicitly, never an earlier attempt's value; a not-current outcome leaves `template_version` and
`attempts` as the last counted attempt left them (NULL and 0 if there was none).

Single sender (FR-CNT-14, 4.7a M-3): this is the only module that may send mail; a structural test refuses any
other import of Django's mail API, `smtplib` or the `email` message classes under `apps/` and `config/`.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMessage
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts import purge_hooks as account_purge

from . import templates
from .models import EmailLog, EmailState
from .templates import CREDENTIAL_TEMPLATES, DECISION_TEMPLATES, Template

logger = logging.getLogger("apps.notifications")

MAX_ATTEMPTS = 5
RETRY_BACKOFF_MINUTES = (1, 2, 4, 8)  # after attempts 1..4; the fifth failure is final
NOT_CURRENT = "not-current"  # last_error: the worker refused a stale credential email (F1)
PURGED = "[purged]"  # the shape notification purge_hooks leaves on every row
CANCELLED = "cancelled"  # last_error: a business operation superseded a pending credential email (F1)


class NotInTransaction(RuntimeError):
    """`queue_email` was called outside a transaction, so the email could outlive or precede its cause."""


class CredentialNotCurrent(Exception):
    """A credential email is stale: a newer request exists or its account no longer qualifies (F1)."""


def queue_email(
    template: Template | str,
    *,
    account,
    trigger: str,
    correlation_id: uuid.UUID,
    purpose: str = "",
    recipient: str | None = None,
) -> EmailLog:
    """Record a `PENDING` email in the current transaction and dispatch it after commit."""
    if not connection.in_atomic_block:
        raise NotInTransaction("queue_email must run inside the business transaction.")
    template = Template(template)
    if template in CREDENTIAL_TEMPLATES and not (account is not None and account.pk):
        raise ValueError(f"{template} needs the account it mints a credential for.")
    if account is not None and account.pk and account_purge.is_purged(account.pk):  # 4.15b PG-25
        if template in CREDENTIAL_TEMPLATES:
            raise account_purge.AccountPurged
        # The business operation must not fail: record the notice in the purged shape and send nothing.
        return EmailLog.objects.create(
            recipient=PURGED,
            template=template,
            trigger=trigger,
            account=account,
            purpose=purpose,
            correlation_id=correlation_id,
            state=EmailState.FAILED,
            last_error=PURGED,
        )
    row = EmailLog.objects.create(
        recipient=recipient or account.email,
        template=template,
        trigger=trigger,
        account=account,
        purpose=purpose,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda: _dispatch(row.pk))
    return row


def queue_bulk(
    template: Template | str,
    *,
    rows: list[tuple[object, datetime]],
    trigger: str,
    correlation_id: uuid.UUID,
) -> int:
    """Record many `PENDING` emails of one template in the current transaction with one INSERT, each due
    at its
    own `next_attempt_at`, and return how many (4.7b1 AN-9; FR-CNT-11 "rate-controlled and queued").

    `rows` is `[(account, next_attempt_at), ...]`. Unlike `queue_email` nothing is dispatched on commit: the
    scheduled sweep sends each row once it falls due, so the rate is the spacing of `next_attempt_at`.
    Only the
    announcement fan-out calls this (an AST guard); credential templates are refused here, because their
    credentials are minted one at a time by `queue_email`."""
    if not connection.in_atomic_block:
        raise NotInTransaction("queue_bulk must run inside the business transaction.")
    template = Template(template)
    if template in CREDENTIAL_TEMPLATES or template in DECISION_TEMPLATES:
        raise ValueError(f"{template} cannot be queued in bulk.")
    purged = set(
        get_user_model()
        .objects.filter(pk__in=[a.pk for a, _ in rows], personal_data_purged_at__isnull=False)
        .values_list("pk", flat=True)
    )
    rows = [(account, due) for account, due in rows if account.pk not in purged]  # 4.15b PG-25
    EmailLog.objects.bulk_create(
        [
            EmailLog(
                recipient=account.email,
                template=template,
                trigger=trigger,
                account=account,
                purpose="",
                correlation_id=correlation_id,
                next_attempt_at=due,
            )
            for account, due in rows
        ]
    )
    return len(rows)


def _dispatch(email_id: int) -> None:
    from .tasks import dispatch_email

    try:
        dispatch_email.delay(email_id)
    except Exception as exc:  # noqa: BLE001  (broker unavailable: the row stays PENDING for the sweep, TB-65)
        logger.warning(
            "Email %s not dispatched (%s); the retry sweep will send it.", email_id, type(exc).__name__
        )


def cancel_pending_credential_emails(account, *, templates=CREDENTIAL_TEMPLATES) -> int:
    """Mark the account's `PENDING` emails of `templates` `FAILED` / `cancelled`; return how many (F1).

    The caller holds the account row lock inside its business transaction. Attempts are left as they are."""
    if not connection.in_atomic_block:
        raise NotInTransaction("cancel_pending_credential_emails must run inside the business transaction.")
    return EmailLog.objects.filter(
        account_id=account.pk, state=EmailState.PENDING, template__in=[str(t) for t in templates]
    ).update(state=EmailState.FAILED, last_error=CANCELLED)


def _decision_is_current(row) -> bool:
    """An approval or rejection email is sent only while it still describes the account (AUD-20).

    The body is rendered from the live account at send time, so it is current only if no newer decision email
    exists for the account (a reject, reapply, then decide again) and the account is still in the state the
    decision put it in: ACTIVE after an approval, REJECTED after a rejection (not suspended or reapplied)."""
    from apps.accounts.models import AccountState

    wanted = AccountState.ACTIVE if row.template == Template.EXTERNAL_APPROVED else AccountState.REJECTED
    if row.account is None or row.account.state != wanted:
        return False
    return not EmailLog.objects.filter(
        account_id=row.account_id, template__in=[str(t) for t in DECISION_TEMPLATES], pk__gt=row.pk
    ).exists()


def deliver(email_id: int, *, now=None) -> str | None:
    """Send one due `PENDING` email; return its new state, or None if not due, held by another worker, or
    (credential templates) its account is locked by another transaction. A stale credential email ends
    `FAILED` / `not-current` without a send or an attempt (F1)."""
    now = now or timezone.now()
    with transaction.atomic():
        head = EmailLog.objects.filter(pk=email_id).values_list("template", "account_id").first()
        if head is None:
            return None
        template, account_id = head
        account = None
        if template in CREDENTIAL_TEMPLATES or template in DECISION_TEMPLATES:
            account = (
                get_user_model()
                .objects.select_for_update(no_key=True, skip_locked=True)
                .filter(pk=account_id)
                .first()
            )
            if account is None:  # busy (or gone): leave the row PENDING for the sweep; no attempt is used
                return None
        row = (
            EmailLog.objects.select_for_update(skip_locked=True, of=("self",))
            .select_related("account")
            .filter(pk=email_id, state=EmailState.PENDING, next_attempt_at__lte=now)
            .first()
        )
        if row is None:
            return None
        if account is not None:
            row.account = account
        selected_version: int | None = None  # nothing selected yet: a counted failure then writes NULL (L-1)
        recorded = ["attempts", "state", "next_attempt_at", "last_error", "sent_at"]
        try:
            with transaction.atomic():  # savepoint: a minted credential survives only if the email left
                if template in DECISION_TEMPLATES and not _decision_is_current(row):
                    raise CredentialNotCurrent
                spec = templates.REGISTRY.get(template)
                if spec is not None and spec.current is not None and not spec.current(row):
                    raise CredentialNotCurrent  # 4.7b1 AN-14: withdrawn, or the person opted out
                selection = templates.select(template)
                selected_version = selection.version
                message = templates.render_selection(row, selection)
                email = EmailMessage(
                    message.subject, message.body, settings.DEFAULT_FROM_EMAIL, [row.recipient]
                )
                for attachment in message.attachments:
                    email.attach(attachment.filename, attachment.content, attachment.mimetype)
                email.send(fail_silently=False)
        except CredentialNotCurrent:
            row.state = EmailState.FAILED
            row.last_error = NOT_CURRENT
        except Exception as exc:  # noqa: BLE001  (any failure to render or send is recorded and retried)
            row.attempts += 1
            row.last_error = type(exc).__name__[:200]
            if row.attempts >= MAX_ATTEMPTS:
                row.state = EmailState.FAILED
            else:
                row.next_attempt_at = now + timedelta(minutes=RETRY_BACKOFF_MINUTES[row.attempts - 1])
            row.template_version = selected_version
            recorded.append("template_version")
            logger.warning("Email %s attempt %s failed: %s", row.pk, row.attempts, row.last_error)
        else:
            row.attempts += 1
            row.state = EmailState.SENT
            row.sent_at = now
            row.last_error = ""
            row.template_version = selected_version
            recorded.append("template_version")
        row.save(update_fields=recorded)
        return row.state


def due_email_ids(*, now=None, limit: int = 100) -> list[int]:
    now = now or timezone.now()
    rows = EmailLog.objects.filter(state=EmailState.PENDING, next_attempt_at__lte=now).order_by(
        "next_attempt_at"
    )
    return list(rows.values_list("pk", flat=True)[:limit])
