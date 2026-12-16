"""The deadline sweep and the reminder (slice 4.9b; FR-CHL-23; FR-CNT-13; plan §3.4, CL-12, CL-14).

One transaction per row, never waiting: G1 the participant `FOR KEY SHARE SKIP LOCKED`, then the assignment
`FOR UPDATE SKIP LOCKED`, then the state and the database clock again."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import F

from apps.accounts.models import Account
from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.festival.service import current_settings
from apps.ledger import locks as account_locks
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
from apps.sidequest import clock

from . import conditions, lifecycle, participation
from .models import ACCEPTED_OPEN_STATES, ChallengeAssignment
from .models import AssignmentState as S

logger = logging.getLogger(__name__)

# A verified payment received before the deadline is committed within this margin; participants are never
# shown it (they see the real deadline).
RECEIPT_COMMIT_MARGIN = timedelta(minutes=2)
BATCH = 500


def _each(rows, operation) -> int:
    done = 0
    for assignment_id, participant_id in rows:
        try:
            with transaction.atomic():
                if not account_locks.lock_accounts(
                    {participant_id: account_locks.KEY_SHARE}, skip_locked=True
                ):
                    continue
                assignment = lifecycle.lock_for_update(assignment_id, skip_locked=True)
                if assignment is None:
                    continue
                account = Account.objects.get(pk=participant_id)
                done += bool(operation(assignment, account, clock.instant()))
        except Exception:  # noqa: BLE001  (one bad row must not stop the rest)
            logger.error("Challenge sweep failed for assignment %s.", assignment_id, exc_info=True)
    return done


def _due(*order, **filters):
    return list(
        ChallengeAssignment.objects.filter(**filters)
        .order_by(*order, "pk")
        .values_list("pk", "participant_id")[:BATCH]
    )


def expire_due() -> int:
    """ASSIGNED past the acceptance deadline becomes EXPIRED."""

    def operation(assignment, account, now):
        if assignment.state != S.ASSIGNED or now < assignment.acceptance_deadline:
            return False
        participation.expire(
            assignment,
            participant=participant_of(account),
            actor=audit.SYSTEM,
            now=now,
            correlation_id=uuid.uuid4(),
        )
        return True

    rows = _due("acceptance_deadline", state=S.ASSIGNED, acceptance_deadline__lte=clock.instant())
    return _each(rows, operation)


def fail_due() -> int:
    """Accepted and not completed by the completion deadline becomes FAILED; the fee stays (FR-CHL-23). A
    registered deferral (4.9c: an in-window payment not yet applied) postpones it."""

    def operation(assignment, account, now):
        if assignment.state not in ACCEPTED_OPEN_STATES:
            return False
        if now < assignment.completion_deadline + RECEIPT_COMMIT_MARGIN:
            return False
        if conditions.failure_deferred(assignment):
            assignment.sweep_deferred_at = now
            assignment.save(update_fields=["sweep_deferred_at"])
            return False
        previous = lifecycle.move(assignment, S.FAILED, closed_at=now, failure_reason="DEADLINE_PASSED")
        lifecycle.record(
            AuditAction.CHALLENGE_FAILED,
            assignment,
            actor=audit.SYSTEM,
            participant=participant_of(account),
            correlation_id=uuid.uuid4(),
            previous=previous,
            cause="DEADLINE_PASSED",
        )
        return True

    # Rows not yet deferred first, then the longest waiting: a deferred row cannot fill every batch.
    rows = _due(
        F("sweep_deferred_at").asc(nulls_first=True),
        "completion_deadline",
        state__in=ACCEPTED_OPEN_STATES,
        completion_deadline__lte=clock.instant() - RECEIPT_COMMIT_MARGIN,
    )
    return _each(rows, operation)


def remind_due() -> int:
    """One "deadline approaching" email per accepted assignment, `challenge_reminder_minutes` before it."""
    lead = timedelta(minutes=current_settings().challenge_reminder_minutes)

    def operation(assignment, account, now):
        if assignment.state not in ACCEPTED_OPEN_STATES or assignment.reminded_at is not None:
            return False
        if not now < assignment.completion_deadline <= now + lead:
            return False
        assignment.reminder_email = queue_email(
            Template.CHALLENGE_DEADLINE_REMINDER,
            account=account,
            trigger="challenge_deadline_reminder",
            correlation_id=uuid.uuid4(),
        )
        assignment.reminded_at = now
        assignment.save(update_fields=["reminder_email", "reminded_at"])
        return True

    now = clock.instant()
    rows = _due(
        "completion_deadline",
        state__in=ACCEPTED_OPEN_STATES,
        reminded_at__isnull=True,
        completion_deadline__gt=now,
        completion_deadline__lte=now + lead,
    )
    return _each(rows, operation)
