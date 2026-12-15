"""Reversals due from post-reward disqualifications (4.8c C.3, SC-8, SQB-9).

Disqualifying a `REWARDED` attempt records `ReversalDue` without moving coins; a Coin Manager or Admin
then files each due row through 4.4b `corrections.request_reversal` (Admin applies at once; Coin Manager waits
for an Admin), or an Admin waives it with a mandatory reason.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import transaction

from apps.accounts.models import Role
from apps.accounts.passwords import participant_of
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError
from apps.events.scope import lock_actor
from apps.ledger import corrections

from . import clock, errors, hooks, scope
from . import validation as v
from .models import AttemptState, ReversalDue

MAX_LIST = 200


@dataclass(frozen=True)
class FiledReversal:
    reversal_due: ReversalDue
    request_ref: str
    status: int
    already_applied: bool


def reversal_due_payload(due: ReversalDue) -> dict:
    status = "OPEN"
    if due.reversal_request_ref:
        status = "FILED"
    elif due.waived_at is not None:
        status = "WAIVED"
    return {
        "ref": due.ref,
        "status": status,
        "attempt_ref": due.attempt.ref,
        "attempt_state": due.attempt.state,
        "flag_ref": due.flag.ref if due.flag_id else None,
        "transaction_id": due.entry.ref,
        "amount": due.entry.abs_effect,
        "raised_at": due.raised_at.isoformat() if due.raised_at else None,
        "reason": due.reason,
        "reversal_request_ref": due.reversal_request_ref or None,
        "filed_at": due.filed_at.isoformat() if due.filed_at else None,
        "waived_at": due.waived_at.isoformat() if due.waived_at else None,
        "waive_reason": due.waive_reason or None,
    }


def list_due(*, include_closed: bool = False) -> list[dict]:
    qs = ReversalDue.objects.select_related("attempt", "flag", "entry").order_by("-id")
    if not include_closed:
        qs = qs.filter(reversal_request_ref="", waived_at__isnull=True)
    return [reversal_due_payload(row) for row in qs[:MAX_LIST]]


def _map_obstacle(exc: ApiError, due: ReversalDue) -> ApiError:
    if exc.status != 409:
        return exc
    obstacle = corrections.reversal_obstacle(due.entry) or corrections.open_obstacle(due.entry_id)
    if obstacle:
        msg = exc.errors.get("transaction_id") or corrections.OBSTACLE_MESSAGES.get(obstacle, exc.message)
        return errors.reversal_blocked(obstacle, msg)
    return exc


def file_reversal(
    *,
    actor_id: int,
    due_ref: str,
    reason: str,
    request_key: str | None = None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> FiledReversal:
    """File a 4.4b reversal for an open `ReversalDue` row (Coin Manager -> 202 pending, Admin -> 201
    applied)."""
    v.reversal_due_ref_or_404(due_ref)
    clean_reason = v.reason_text(reason, required=True)
    key = v.idempotency_key(request_key) if request_key is not None else f"sqrd-{due_ref}"

    me = current_actor(actor_id, roles=scope.REVERSAL_FILE_ROLES)
    due = (
        ReversalDue.objects.select_related("entry", "attempt__event", "attempt__participant")
        .filter(ref=due_ref)
        .first()
    )
    if due is None:
        raise errors.not_found("There is no such reversal-due record.")
    if due.reversal_request_ref or due.waived_at is not None:
        raise errors.reversal_due_closed()
    target_tx = due.entry.ref
    entry_id = due.entry_id

    try:
        outcome = corrections.request_reversal(
            actor_id=me.pk,
            transaction_id=target_tx,
            reason=clean_reason,
            request_key=key,
            correlation_id=correlation_id,
        )
    except ApiError as exc:
        with transaction.atomic():
            due_now = ReversalDue.objects.select_related("entry").get(ref=due_ref)
            raise _map_obstacle(exc, due_now) from exc

    with transaction.atomic():
        me = lock_actor(actor_id, roles=scope.REVERSAL_FILE_ROLES)
        due = (
            ReversalDue.objects.select_for_update(of=("self",), no_key=True)
            .select_related("entry", "attempt__event", "attempt__participant", "flag")
            .get(ref=due_ref)
        )
        now = clock.instant()
        if due.waived_at is not None:
            raise errors.reversal_due_closed()
        if due.reversal_request_ref and due.reversal_request_ref != outcome.request.ref:
            raise errors.reversal_due_closed()
        if not due.reversal_request_ref:
            due.reversal_request_ref = outcome.request.ref
            due.filed_by = me
            due.filed_at = now
            due.save(update_fields=["reversal_request_ref", "filed_by", "filed_at"])
            if outcome.status == 201 and outcome.entry is not None:
                hooks.fire(hooks.ATTEMPT_REWARD_REVERSED, due.attempt_id, outcome.entry.ref)
            audit.record(
                AuditAction.SIDEQUEST_REVERSAL_DUE_FILED,
                actor=me,
                correlation_id=correlation_id,
                source_address=source_address,
                participant=participant_of(due.attempt.participant),
                event_ref=due.attempt.event.ref,
                target=("reversal_due", due.ref),
                metadata={
                    "reversal_due_ref": due.ref,
                    "reversal_request_ref": outcome.request.ref,
                    "transaction_id": target_tx,
                    "entry_id": entry_id,
                    "attempt_ref": due.attempt.ref,
                    "applied": outcome.status == 201,
                },
            )
            if due.flag_id is not None:
                audit.record(
                    AuditAction.SIDEQUEST_FLAG_REVERSAL_REQUESTED,
                    actor=me,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    participant=participant_of(due.attempt.participant),
                    event_ref=due.attempt.event.ref,
                    target=("proctor_flag", due.flag.ref),
                    reason=clean_reason,
                    metadata={
                        "flag_ref": due.flag.ref,
                        "reversal_due_ref": due.ref,
                        "reversal_request_ref": outcome.request.ref,
                    },
                )
    return FiledReversal(
        reversal_due=due,
        request_ref=outcome.request.ref,
        status=outcome.status,
        already_applied=outcome.status == 201,
    )


def waive_reversal(
    *,
    actor_id: int,
    due_ref: str,
    reason: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> ReversalDue:
    """Admin-only waiver of an open `ReversalDue` row (e.g. already reversed directly via 4.4b)."""
    v.reversal_due_ref_or_404(due_ref)
    clean_reason = v.reason_text(reason, required=True)

    with transaction.atomic():
        me = lock_actor(actor_id, roles={Role.ADMIN})
        due = (
            ReversalDue.objects.select_for_update(of=("self",), no_key=True)
            .select_related("entry", "attempt__event", "attempt__participant", "flag")
            .filter(ref=due_ref)
            .first()
        )
        if due is None:
            raise errors.not_found("There is no such reversal-due record.")
        if due.reversal_request_ref or due.waived_at is not None:
            raise errors.reversal_due_closed()
        if corrections.open_obstacle(due.entry_id) == "REVERSAL_OPEN":
            raise errors.reversal_blocked(
                "REVERSAL_OPEN", "A reversal of that transaction is already waiting for approval."
            )
        now = clock.instant()
        due.waived_by = me
        due.waived_at = now
        due.waive_reason = clean_reason
        due.save(update_fields=["waived_by", "waived_at", "waive_reason"])
        audit.record(
            AuditAction.SIDEQUEST_REVERSAL_DUE_WAIVED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            participant=participant_of(due.attempt.participant),
            event_ref=due.attempt.event.ref,
            target=("reversal_due", due.ref),
            reason=clean_reason,
            metadata={
                "reversal_due_ref": due.ref,
                "attempt_ref": due.attempt.ref,
                "transaction_id": due.entry.ref,
                "attempt_state": due.attempt.state or AttemptState.DISQUALIFIED,
            },
        )
    return due
