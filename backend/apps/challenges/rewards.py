"""Completion and the single writer of `CHALLENGE_REWARD` (slice 4.9c, plan sections 5.6 and 7; FR-CHL-24 to
27). The ledger key is the assignment, so a replay returns the same entry (FR-CHL-26). The acceptance fee is
never touched here."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.ledger.errors import LedgerRefusal, Refusal
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.sidequest import clock

from . import assignment as assignments
from . import cancellation, facts, lifecycle
from .models import AssignmentState as S
from .models import ChallengeAssignment

SYSTEM = "SYSTEM"  # the verifier of an AUTOMATIC completion
CONDITION_WITHDRAWN = "CONDITION_WITHDRAWN"


def complete(
    session,
    assignment: ChallengeAssignment,
    *,
    now: datetime,
    verifier,
    correlation_id: uuid.UUID,
    reason: str = "",
) -> None:
    """COMPLETED, then the reward in the same transaction. `verifier` is None for SYSTEM."""
    fields = {"completed_at": now}
    if verifier is not None:
        fields.update(verified_by_id=verifier.pk, verification_reason=reason)
    lifecycle.move(assignment, S.COMPLETED, **fields)
    reward_locked(session, assignment, correlation_id=correlation_id)


def reward_locked(session, assignment: ChallengeAssignment, *, correlation_id: uuid.UUID) -> bool:
    """For a COMPLETED assignment under `engine.lock` and its row lock. The registration and payment are
    checked again here: one cancelled or refunded since it was met fails the challenge (ED-C35). A participant
    who is not active keeps it COMPLETED, marked and retried by the worker (CL-11); nothing is raised to the
    caller."""
    if assignment.state != S.COMPLETED:
        return False
    me = session.accounts[assignment.participant_id]
    lapsed = facts.condition_withdrawn(registration_id=assignment.registration_id)
    # Read after `lapsed`: an event's cascade cancels registrations only after its cancellation has committed.
    if cancellation.ends_challenge(assignment):
        return False  # ED-C34: left COMPLETED for `cancellation`, which returns the fee
    if lapsed:
        previous = lifecycle.move(
            assignment,
            S.FAILED,
            closed_at=clock.instant(),
            failure_reason=CONDITION_WITHDRAWN,
            reward_blocked_reason="",
        )
        lifecycle.record(
            AuditAction.CHALLENGE_FAILED,
            assignment,
            actor=audit.SYSTEM,
            participant=participant_of(me),
            correlation_id=correlation_id,
            previous=previous,
            cause=CONDITION_WITHDRAWN,
        )
        return False
    terms = assignment.terms_snapshot
    try:
        entry = session.credit(
            participant=me.pk,
            type=EntryType.CHALLENGE_REWARD,
            amount=terms["reward_coins"],
            source=Source(lifecycle.SOURCE_TYPE, str(assignment.pk)),
            correlation_id=correlation_id,
            reason=f"Challenge reward ({assignment.ref} {terms['ref']} v{terms['version']})",
        )
    except LedgerRefusal as refusal:
        if refusal.reason != Refusal.ACCOUNT_NOT_ACTIVE:
            raise
        if assignment.reward_blocked_reason != refusal.code:
            assignment.reward_blocked_reason = refusal.code
            assignment.save(update_fields=["reward_blocked_reason"])
            lifecycle.record(
                AuditAction.CHALLENGE_REWARD_BLOCKED,
                assignment,
                actor=audit.SYSTEM,
                participant=participant_of(me),
                correlation_id=correlation_id,
                previous=S.COMPLETED,
                blocked_reason=refusal.code,
            )
        return False
    previous = lifecycle.move(assignment, S.REWARDED, reward_entry_id=entry.id, reward_blocked_reason="")
    verifier = assignment.verified_by_id
    lifecycle.record(
        AuditAction.CHALLENGE_COMPLETED,
        assignment,
        actor=audit.SYSTEM,
        participant=participant_of(me),
        correlation_id=correlation_id,
        previous=previous,
        challenge_ref=terms["ref"],
        definition_version=assignment.definition_version,
        pool_version=assignment.pool_version.version,
        evidence_ref=assignment.evidence_ref,
        verifier=SYSTEM if verifier is None else verifier,
        entry_ref=entry.ref,
        idempotency_key=entry.idempotency_key,
    )
    assignments.offer_next(assignment)
    return True
