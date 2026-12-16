"""Manual bind of an unmatched result row (slice 4.8b; plan B.3; FR-SQ-35d, AT-SQ-40).

A SideQuest Manager or an Admin binds a row whose handle matched no attempt to a checked-in attempt of the
same session, with a mandatory reason. The bind is audited and the attempt goes to `UNDER_REVIEW` with
`review_reason = MANUAL_BIND`: a bound attempt always needs a human review before any reward.

Lock order (the merged one): G0 the shared day lock | G1 the operator and the attempt's participant together,
ascending | G12 the session `FOR SHARE`, the attempt `FOR NO KEY UPDATE`, then the row `FOR UPDATE`.
Authority, the row's state and the attempt's state are re-judged on the locked rows; the instant is read
after them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import transaction

from apps.accounts.models import Account, Role
from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events import locks as event_locks
from apps.events.scope import lock_actor

from . import attempts as attempt_service
from . import clock, errors, refs, routing
from . import locks as sq_locks
from .models import Attempt, AttemptState, ResultRow, RowOutcome

BIND_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER})


@dataclass
class Bound:
    row: ResultRow
    attempt: Attempt


def bind_row(
    *,
    actor_id: int,
    row_id: int,
    attempt_ref: str,
    reason: str,
    correlation_id: uuid.UUID,
    source_address=None,
) -> Bound:
    row = ResultRow.objects.select_related("result_file__session__activity__event").filter(pk=row_id).first()
    if row is None:
        raise errors.not_found("There is no such result row.")
    if not refs.ATTEMPT_PATTERN.fullmatch(attempt_ref):
        raise errors.invalid("attempt", "Send an attempt reference, for example AT-ABCD1234.")
    pre = Attempt.objects.filter(ref=attempt_ref).values("pk", "participant_id").first()
    if pre is None:
        raise errors.invalid("attempt", "There is no such attempt.")
    session = row.result_file.session
    event = session.activity.event
    with transaction.atomic():
        sq_locks.day_lock(session.day_id, shared=True)  # G0
        me = lock_actor(actor_id, roles=BIND_ROLES, also=[pre["participant_id"]])  # G1
        sq_locks.lock_session(session.pk, sq_locks.SHARE)  # G12
        event_locks.lock_rows(Attempt, [pre["pk"]], sq_locks.NO_KEY_UPDATE)
        event_locks.lock_rows(ResultRow, [row.pk], sq_locks.UPDATE)
        now = clock.instant()  # after every lock
        row = ResultRow.objects.get(pk=row.pk)
        attempt = Attempt.objects.select_related("terminal_assigned").get(pk=pre["pk"])
        if row.outcome != RowOutcome.UNMATCHED or row.bound_at is not None:
            raise errors.row_not_unmatched()
        if attempt.result_row_id is not None:
            raise errors.duplicate_submission()
        in_session = attempt.session_id == session.pk or (
            attempt.is_retrospective
            and attempt.session_id is None
            and attempt.activity_id == session.activity_id
            and attempt.festival_day == session.day_id
        )
        if not in_session:
            raise errors.attempt_not_bindable("ATTEMPT_NOT_IN_SESSION")
        if attempt.state not in (AttemptState.STARTED, AttemptState.RESULT_PENDING):
            raise errors.attempt_not_bindable("ATTEMPT_NOT_OPEN")
        # LB-09: manual bind on a settled day is accepted as a late result (never re-ranks); G0 shared lock
        # above serialises it with settlement.
        completed_at = routing.effective_completed_at(
            attempt, row.time_taken_ms, started_at=attempt.started_at
        )
        previous = attempt.state
        ResultRow.objects.filter(pk=row.pk).update(
            attempt_id=attempt.pk,
            bound_by_id=me.pk,
            bound_at=now,
            bind_reason=reason,
            outcome=RowOutcome.REVIEW_REQUIRED,
        )
        row = ResultRow.objects.get(pk=row.pk)
        attempt_service.apply_result(
            attempt,
            AttemptState.UNDER_REVIEW,
            {
                "result_file_id": row.result_file_id,
                "result_row_id": row.pk,
                "terminal_reported": row.terminal_code,
                "score": row.score,
                "speed": row.speed,
                "accuracy": row.accuracy,
                "time_taken_ms": row.time_taken_ms,
                "error_count": row.error_count,
                "external_result_id": row.external_result_id,
                "review_reason": routing.MANUAL_BIND,
                "review_reasons": [routing.MANUAL_BIND],
                "submitted_at": now,
            },
            completed_at=completed_at,
        )
        participant = Account.objects.get(pk=attempt.participant_id)
        audit.record(
            AuditAction.SIDEQUEST_RESULT_ROW_BOUND,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            participant=participant_of(participant),
            event_ref=event.ref,
            terminal_ref=attempt.terminal_assigned.code if attempt.terminal_assigned_id else "",
            reason=reason,
            target=("sidequest_attempt", attempt.ref),
            previous_status=previous,
            new_status=attempt.state,
            metadata={
                "session_ref": session.ref,
                "event_ref": event.ref,
                "result_file_ref": row.result_file.ref,
                "row_number": row.row_number,
                "attempt_ref": attempt.ref,
                "participant_id": attempt.participant_id,
            },
        )
    return Bound(row, attempt)


__all__ = ["Bound", "bind_row"]
