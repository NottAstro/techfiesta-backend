"""A reviewer's decision (slice 4.9c, plan section 5.5; FR-CHL-22, 24; CL-12, CL-20).

One path for both decisions: `engine.lock` on the participant with the reviewer as staff actor (role re-read
as stored now), then the assignment, then the authority test."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db import transaction

from apps.access.selectors import NO_CONTEXT, has_permission
from apps.accounts.models import Account, Role
from apps.accounts.passwords import participant_of
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.events import scope as event_scope
from apps.events.models import RegisterableEvent
from apps.ledger import engine
from apps.sidequest import clock
from apps.sidequest.errors import coded, conflict, invalid, not_found

from . import cancellation, judge, lifecycle, refs, rewards
from .models import AssignmentState as S
from .models import ChallengeAssignment, VerificationMethod

COMPLETE, FAIL = "COMPLETE", "FAIL"
REASON_MAX = 500
DIRECT_ROLES = (Role.ADMIN, Role.SIDEQUEST_MANAGER)
VERIFIER_ROLES = (*DIRECT_ROLES, Role.EVENT_COORDINATOR)
PERMISSION = "SIDEQUEST_REVIEW"
NOT_FOUND = "There is no such challenge assignment."
EVENT_CANCELLED_MESSAGE = "The event this challenge needs was cancelled."


def may_review(account: Account, terms: dict, *, now: datetime | None = None) -> bool:
    """CL-20: an Admin or SideQuest Manager; an Event Coordinator only with a `SIDEQUEST_REVIEW` grant that
    counts for the challenge's required event (an unscoped one when the challenge has no event)."""
    if account.role in DIRECT_ROLES:
        return True
    if account.role != Role.EVENT_COORDINATOR:
        return False
    event_id = terms["required_event_id"]
    context = NO_CONTEXT
    if event_id is not None:
        event = RegisterableEvent.objects.filter(pk=event_id).first()
        if event is not None:
            context = event_scope.grant_context(event)
    return has_permission(account, PERMISSION, context=context, now=now)


def _clean(decision: object, reason: object) -> tuple[str, str]:
    if decision not in (COMPLETE, FAIL):
        raise invalid("decision", "Use COMPLETE or FAIL.")
    text = reason.strip() if isinstance(reason, str) else ""
    if not text:
        raise invalid("reason", "A reason is required.")
    if len(text) > REASON_MAX:
        raise invalid("reason", f"At most {REASON_MAX} characters.")
    if any(ch < " " and ch not in "\n\t\r" for ch in text):
        raise invalid("reason", "Must not contain control characters.")
    return str(decision), text


def _unmet_conditions(message: str) -> ApiError:
    return conflict("state", message, reason="CONDITIONS_UNMET")


def verify(
    *,
    actor: Account,
    ref: str,
    decision: object,
    reason: object,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> ChallengeAssignment:
    decision, reason = _clean(decision, reason)
    found = None
    if refs.ASSIGNMENT_PATTERN.fullmatch(ref):
        found = ChallengeAssignment.objects.filter(ref=ref).values_list("pk", "participant_id").first()
    if found is None:
        raise not_found(NOT_FOUND)
    assignment_id, participant_id = found

    def attempt():
        with transaction.atomic():
            session = engine.lock(
                participants=[participant_id],
                actor=engine.Actor.staff(actor.pk, roles=VERIFIER_ROLES),
            )
            assignment = lifecycle.lock_for_update(assignment_id)
            now = clock.instant()
            reviewer = session.actor_account
            if not may_review(reviewer, assignment.terms_snapshot, now=now):
                raise not_found(NOT_FOUND)  # outside their grants it reads like unknown
            participant = participant_of(session.accounts[participant_id])
            _decide(
                session,
                assignment,
                decision,
                reason,
                now=now,
                reviewer=reviewer,
                participant=participant,
                correlation_id=correlation_id,
                source_address=source_address,
            )
            return assignment

    return engine.run(attempt)


def _decide(
    session, assignment, decision, reason, *, now, reviewer, participant, correlation_id, source_address
) -> None:
    method = assignment.terms_snapshot["verification_method"]
    if method == VerificationMethod.AUTOMATIC:
        raise conflict("state", "This challenge completes automatically.", reason="AUTOMATIC")
    if assignment.state not in (S.PAYMENT_PENDING, S.COMPLETION_PENDING, S.UNDER_REVIEW):
        raise coded(ErrorCode.CHALLENGE_ALREADY_RESOLVED, "This challenge is not waiting for a review.")
    if cancellation.ends_challenge(assignment):
        raise conflict("state", EVENT_CANCELLED_MESSAGE, reason=cancellation.EVENT_CANCELLED)
    before = assignment.state

    def audit_decision(action, **metadata):
        lifecycle.record(
            action,
            assignment,
            actor=reviewer,
            participant=participant,
            correlation_id=correlation_id,
            previous=before,
            source_address=source_address,
            reason=reason,
            **metadata,
        )

    if decision == FAIL:
        if assignment.state == S.PAYMENT_PENDING:
            raise _unmet_conditions("The payment condition is still open.")
        if method == VerificationMethod.EVIDENCE_REVIEWED and assignment.state != S.UNDER_REVIEW:
            raise _unmet_conditions("No evidence has been submitted yet.")
        lifecycle.move(
            assignment,
            S.FAILED,
            closed_at=now,
            failure_reason="REVIEW_FAILED",
            verified_by_id=reviewer.pk,
            verification_reason=reason,
        )
        audit_decision(AuditAction.CHALLENGE_VERIFIED, decision=FAIL)
        audit_decision(AuditAction.CHALLENGE_FAILED, cause="REVIEW_FAILED")
        return

    judge.evaluate_locked(session, assignment, now)
    wanted = S.UNDER_REVIEW if method == VerificationMethod.EVIDENCE_REVIEWED else S.COMPLETION_PENDING
    if assignment.state != wanted or judge.open_conditions(assignment):
        raise _unmet_conditions("The conditions of this challenge are not met yet.")
    # FR-CHL-23: only evidence submitted in time may be judged after the deadline (CL-12).
    if wanted == S.COMPLETION_PENDING and now >= assignment.completion_deadline:
        raise coded(ErrorCode.CHALLENGE_DEADLINE_PASSED, "The deadline for this challenge has passed.")
    rewards.complete(
        session,
        assignment,
        now=now,
        verifier=reviewer,
        correlation_id=correlation_id,
        reason=reason,
    )
    before = wanted
    audit_decision(AuditAction.CHALLENGE_VERIFIED, decision=COMPLETE)
