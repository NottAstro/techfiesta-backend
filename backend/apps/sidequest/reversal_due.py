"""Reversals due from post-reward disqualifications (4.8c C.3, SC-8, SQB-9).

Disqualifying a `REWARDED` attempt records `ReversalDue` without moving coins; a Coin Manager or Admin
then files each due row through 4.4b `corrections.request_reversal` (Admin applies at once; Coin Manager waits
for an Admin), or an Admin waives it with a mandatory reason.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Q

from apps.accounts.models import Role
from apps.accounts.passwords import participant_of
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.events.scope import lock_actor
from apps.ledger import corrections
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType, RequestState

from . import clock, errors, hooks, scope
from . import validation as v
from .models import AttemptState, ReversalDue, ReversalRejectionWaiver

MAX_LIST = 200


@dataclass(frozen=True)
class FiledReversal:
    reversal_due: ReversalDue
    request_ref: str
    status: int
    already_applied: bool


def _rejected_refs(refs) -> set[str]:
    """Which of these filed request refs ended REJECTED (one query)."""
    rows = ReversalRequest.objects.filter(ref__in=list(refs), state=RequestState.REJECTED.value)
    return set(rows.values_list("ref", flat=True))


def reversal_due_payload(due: ReversalDue, *, rejected: set[str] | None = None) -> dict:
    waiver = getattr(due, "rejection_waiver", None)
    status, waived_at, waive_reason = "OPEN", due.waived_at, due.waive_reason
    if waiver is not None:
        status, waived_at, waive_reason = "WAIVED", waiver.waived_at, waiver.reason
    elif due.reversal_request_ref:
        rejected = _rejected_refs([due.reversal_request_ref]) if rejected is None else rejected
        status = "REJECTED" if due.reversal_request_ref in rejected else "FILED"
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
        "waived_at": waived_at.isoformat() if waived_at else None,
        "waive_reason": waive_reason or None,
    }


def list_due(*, include_closed: bool = False) -> list[dict]:
    """Without `include_closed`: what still needs someone, which is the unfiled rows and the rows whose filed
    reversal was rejected, neither waived nor reversed since (those block close-out)."""
    qs = ReversalDue.objects.select_related("attempt", "flag", "entry", "rejection_waiver").order_by("-id")
    if not include_closed:
        rejected = ReversalRequest.objects.filter(state=RequestState.REJECTED.value).values("ref")
        reversed_entries = LedgerEntry.objects.filter(
            type=EntryType.REVERSAL.value, reverses_id__isnull=False
        ).values("reverses_id")
        unresolved = Q(reversal_request_ref__in=rejected, rejection_waiver__isnull=True) & ~Q(
            entry_id__in=reversed_entries
        )
        qs = qs.filter(Q(reversal_request_ref="", waived_at__isnull=True) | unresolved)
    rows = list(qs[:MAX_LIST])
    found = _rejected_refs(row.reversal_request_ref for row in rows if row.reversal_request_ref)
    return [reversal_due_payload(row, rejected=found) for row in rows]


def _waive_rejected(due: ReversalDue, me, reason: str, now) -> None:
    """Owner decision 13: the filed reversal ended REJECTED, so only a waiver or a new reversal ends it. A
    waiver is stale, and refused, once the entry is reversed or another reversal of it is waiting. As with
    deciding a request (AJ-8), nobody waives their own."""
    request = ReversalRequest.objects.filter(ref=due.reversal_request_ref).first()
    if (
        ReversalRejectionWaiver.objects.filter(due=due).exists()
        or request is None
        or request.state != RequestState.REJECTED.value
        or LedgerEntry.objects.filter(type=EntryType.REVERSAL.value, reverses_id=due.entry_id).exists()
    ):
        raise errors.reversal_due_closed()
    if request.requested_by_id == me.pk:
        raise ApiError(ErrorCode.FORBIDDEN, "You may not waive your own rejected request.", status=403)
    if corrections.open_obstacle(due.entry_id) == "REVERSAL_OPEN":
        raise errors.reversal_blocked(
            "REVERSAL_OPEN", "A reversal of that transaction is already waiting for approval."
        )
    due.rejection_waiver = ReversalRejectionWaiver.objects.create(
        due=due, request_ref=request.ref, waived_by=me, waived_at=now, reason=reason
    )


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
    """Admin-only waiver of an open `ReversalDue` row (e.g. already reversed directly via 4.4b), or of a row
    whose filed reversal was rejected (`_waive_rejected`)."""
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
        if due.waived_at is not None:
            raise errors.reversal_due_closed()
        now = clock.instant()
        metadata = {}
        if due.reversal_request_ref:
            _waive_rejected(due, me, clean_reason, now)
            metadata["reversal_request_ref"] = due.reversal_request_ref
        else:
            if corrections.open_obstacle(due.entry_id) == "REVERSAL_OPEN":
                raise errors.reversal_blocked(
                    "REVERSAL_OPEN", "A reversal of that transaction is already waiting for approval."
                )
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
                **metadata,
            },
        )
    return due
