"""What a participant does with an assignment (slice 4.9b; SRS §8.6, §15.4.3; FR-CHL-8 to 10, 16 to 18;
ED-13; plan CL-06).

Lock order, the ledger first: a plain read of the owner, then G1 and G3 (`engine.lock`), then G12 the
assignment `FOR UPDATE`. Time is the database's, read once after the locks. A refusal for a passed acceptance
deadline is raised AFTER the EXPIRED mark has committed (AT-CHL-11). Nothing here credits a fee back
(only `cancellation` does, ED-C34)."""

from __future__ import annotations

import uuid

from django.db import transaction

from apps.accounts.models import Account, AccountState
from apps.accounts.purge_hooks import refuse_if_purged
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.ledger import engine
from apps.ledger.errors import LedgerRefusal
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.sidequest import clock
from apps.sidequest.errors import coded, conflict, not_found

from . import assignment as assignments
from . import cancellation, conditions, lifecycle, refs
from .models import ACCEPTED_OPEN_STATES, ChallengeAssignment
from .models import AssignmentState as S

NOT_FOUND = "There is no such challenge."
_PAST = "PAST"  # the deadline refusal, carried out of the transaction


def _deadline_passed() -> ApiError:
    return coded(ErrorCode.CHALLENGE_DEADLINE_PASSED, "The deadline for this challenge has passed.")


def _resolved() -> ApiError:
    return coded(ErrorCode.CHALLENGE_ALREADY_RESOLVED, "This challenge can no longer be changed.")


def _owned(account: Account, ref: str) -> int:
    """Another participant's reference and an unknown one answer alike."""
    pk = None
    if refs.ASSIGNMENT_PATTERN.fullmatch(ref):
        pk = (
            ChallengeAssignment.objects.filter(ref=ref, participant_id=account.pk)
            .values_list("pk", flat=True)
            .first()
        )
    if pk is None:
        raise not_found(NOT_FOUND)
    return pk


def _in_transaction(account: Account, ref: str, operation):
    """Run `operation(session, me, assignment, now)` under the locks, then raise a carried deadline
    refusal."""
    assignment_id = _owned(account, ref)

    def attempt():
        with transaction.atomic():
            session = engine.lock(participants=[account.pk], actor=engine.Actor.participant(account.pk))
            assignment = lifecycle.lock_for_update(assignment_id)
            me = session.accounts[account.pk]
            refuse_if_purged(me)  # 4.15b L-1: read under the lock; a purge keeps the account state
            if me.state != AccountState.ACTIVE:
                raise coded(ErrorCode.ACCOUNT_NOT_ACTIVE, "Your account is not active.", status=403)
            return operation(session, me, assignment, clock.instant())

    outcome = engine.run(attempt)
    if outcome == _PAST:
        raise _deadline_passed()
    return outcome


def expire(assignment: ChallengeAssignment, *, participant, actor, now, correlation_id) -> None:
    """ASSIGNED past its acceptance deadline: EXPIRED. No fee entry exists, so nothing to refund (ED-13)."""
    previous = lifecycle.move(assignment, S.EXPIRED, closed_at=now)
    lifecycle.record(
        AuditAction.CHALLENGE_EXPIRED,
        assignment,
        actor=actor,
        participant=participant,
        correlation_id=correlation_id,
        previous=previous,
    )


def accept(*, account: Account, ref: str, correlation_id: uuid.UUID, source_address=None):
    """FR-CHL-8, 9, 16, 18: the fee, if any, is debited in the acceptance's own transaction."""

    def operation(session, me, assignment, now):
        if assignment.state != S.ASSIGNED:
            raise _resolved()
        if now >= assignment.acceptance_deadline:
            expire(assignment, participant=me, actor=me, now=now, correlation_id=correlation_id)
            return _PAST
        terms = assignment.terms_snapshot
        # No fee is taken for what can no longer be done (ED-C34). The challenge stays ASSIGNED.
        if not assignments.still_completable(terms, me, now):
            raise conflict(
                "state",
                "The event this challenge needs can no longer be joined.",
                reason="NO_LONGER_COMPLETABLE",
            )
        entry = None
        if not terms["is_free"]:
            try:
                entry = session.debit(
                    participant=me.pk,
                    type=EntryType.CHALLENGE_ACCEPT_FEE,
                    amount=terms["acceptance_fee"],
                    source=Source(lifecycle.SOURCE_TYPE, str(assignment.pk)),
                    correlation_id=correlation_id,
                    reason=f"Challenge acceptance fee ({assignment.ref})",
                )
            except LedgerRefusal as refusal:
                raise coded(ErrorCode(refusal.code), refusal.message) from None
        state = S.PAYMENT_PENDING if terms["requires_payment"] else S.COMPLETION_PENDING
        previous = lifecycle.move(
            assignment, state, accepted_at=now, acceptance_fee_entry_id=None if entry is None else entry.id
        )
        lifecycle.record(
            AuditAction.CHALLENGE_ACCEPTED,
            assignment,
            actor=me,
            participant=me,
            correlation_id=correlation_id,
            previous=previous,
            source_address=source_address,
            fee=0 if entry is None else entry.amount,
            fee_entry_ref=None if entry is None else entry.ref,
        )
        conditions.on_accepted(assignment, session)
        return assignment

    return _in_transaction(account, ref, operation)


def reject(*, account: Account, ref: str, correlation_id: uuid.UUID, source_address=None):
    """FR-CHL-17: final. From ASSIGNED no fee exists; after accepting (ED-13) the fee is kept. Refused once
    evidence is in or the challenge is completed."""

    def operation(session, me, assignment, now):
        accepted = assignment.state in ACCEPTED_OPEN_STATES
        if assignment.state == S.ASSIGNED:
            if now >= assignment.acceptance_deadline:
                expire(assignment, participant=me, actor=me, now=now, correlation_id=correlation_id)
                return _PAST
        elif not accepted or assignment.evidence_submitted_at is not None:
            raise _resolved()
        elif now >= assignment.completion_deadline:
            raise _deadline_passed()  # the sweep will fail it
        if cancellation.ends_challenge(assignment):  # ED-C34: it ends with the fee returned, not withdrawn
            raise conflict(
                "state",
                "The event this challenge needs was cancelled. Any fee is returned.",
                reason=cancellation.EVENT_CANCELLED,
            )
        previous = lifecycle.move(assignment, S.REJECTED, closed_at=now, rejected_after_accept=accepted)
        lifecycle.record(
            AuditAction.CHALLENGE_REJECTED,
            assignment,
            actor=me,
            participant=me,
            correlation_id=correlation_id,
            previous=previous,
            source_address=source_address,
            after_accept=accepted,
        )
        return assignment

    return _in_transaction(account, ref, operation)
