"""ED-C34 (owner, 17 December): the organisers cancel the event a challenge requires. An accepted challenge
ends without reward and its acceptance fee comes back once, as a linked REVERSAL (the fee entry is never
changed). Cancellation only: an event that ended or filled up keeps the earlier rules.

State-based, not event-driven: the minute job (`worker.process_due`) finds what is owed, so a lost kick, an
acceptance racing the cancellation or an open coin reversal is picked up again. This is the only place a
challenge is ended for a cancellation; the sweep, the reward, the reviewer and the participant step aside
(`ends_challenge`). Lock order: `engine.lock` on the participant (G1, G3), then the assignment (G12)."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from django.db import transaction
from django.db.models import Q

from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events.models import RegisterableEvent
from apps.ledger import corrections, engine
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from apps.sidequest import clock

from . import lifecycle
from .models import ACCEPTED_OPEN_STATES, ChallengeAssignment
from .models import AssignmentState as S

logger = logging.getLogger(__name__)

EVENT_CANCELLED = "EVENT_CANCELLED"
# Accepted, and neither rewarded nor ended.
ENDABLE_STATES = (*ACCEPTED_OPEN_STATES, S.UNDER_REVIEW, S.COMPLETED)
BATCH = 500


def _cancelled_at(assignment: ChallengeAssignment) -> datetime | None:
    event_id = assignment.terms_snapshot["required_event_id"]
    if event_id is None:
        return None
    return RegisterableEvent.objects.values_list("cancelled_at", flat=True).filter(pk=event_id).first()


def ends_challenge(assignment: ChallengeAssignment) -> bool:
    """Whether the cancellation of its event ends this open challenge. One whose completion deadline had
    already passed at the cancellation failed for that instead; evidence sent or a completion recorded in
    time is still open."""
    if assignment.state not in ENDABLE_STATES:
        return False
    at = _cancelled_at(assignment)
    if at is None:
        return False
    return assignment.state not in ACCEPTED_OPEN_STATES or at <= assignment.completion_deadline


def _fee_owed(assignment: ChallengeAssignment) -> bool:
    """An ended challenge whose fee has not come back: one this module ended while a coin reversal of the fee
    was waiting for a decision, or one failed at its deadline although its event was cancelled before it."""
    fee = assignment.acceptance_fee_entry_id
    if assignment.state != S.FAILED or fee is None:
        return False
    if assignment.failure_reason == "DEADLINE_PASSED":
        at = _cancelled_at(assignment)
        if at is None or at > assignment.completion_deadline:
            return False
    elif assignment.failure_reason != EVENT_CANCELLED:
        return False
    return not LedgerEntry.objects.filter(linked_entry_id=fee, type=EntryType.REVERSAL.value).exists()


def process(assignment_id: int) -> str:
    """One assignment, one transaction. Returns ENDED, RETURNED, PENDING (the fee waits for an open coin
    reversal) or NOTHING."""
    participant_id = (
        ChallengeAssignment.objects.filter(pk=assignment_id).values_list("participant_id", flat=True).get()
    )

    def attempt():
        with transaction.atomic():
            session = engine.lock(participants=[participant_id], actor=engine.Actor.system())
            return _process_locked(session, lifecycle.lock_for_update(assignment_id))

    return engine.run(attempt)


def _process_locked(session, assignment: ChallengeAssignment) -> str:
    ending = ends_challenge(assignment)
    if not ending and not _fee_owed(assignment):
        return "NOTHING"
    correlation_id = uuid.uuid4()
    previous = ""
    if ending:
        previous = lifecycle.move(
            assignment,
            S.FAILED,
            closed_at=clock.instant(),
            failure_reason=EVENT_CANCELLED,
            reward_blocked_reason="",
        )
    outcome, entry_ref = "ENDED" if ending else "RETURNED", None
    if assignment.acceptance_fee_entry_id is not None:
        try:
            # An Admin's own reversal of the fee answers as already done: never a second return.
            entry_ref = corrections.reverse_linked(
                session=session,
                target_entry_id=assignment.acceptance_fee_entry_id,
                authority=corrections.system_authority(),
                reason=f"Challenge fee returned: the event was cancelled ({assignment.ref})",
                request_key=f"chl-cancel-{assignment.ref}",
                correlation_id=correlation_id,
            ).entry_ref
        except corrections.ReversalPending:
            outcome = "ENDED" if ending else "PENDING"
    if ending:
        lifecycle.record(
            AuditAction.CHALLENGE_FAILED,
            assignment,
            actor=audit.SYSTEM,
            participant=participant_of(session.accounts[assignment.participant_id]),
            correlation_id=correlation_id,
            previous=previous,
            cause=EVENT_CANCELLED,
            fee_return_entry_ref=entry_ref,
        )
    return outcome


def process_due(limit: int = BATCH) -> int:
    """Every open or unpaid challenge of a cancelled event. Returns how many changed."""
    cancelled = list(
        RegisterableEvent.objects.filter(cancelled_at__isnull=False).values_list("pk", flat=True)
    )
    if not cancelled:
        return 0
    returned = LedgerEntry.objects.filter(
        type=EntryType.REVERSAL.value, linked_entry_id__isnull=False
    ).values("linked_entry_id")
    unpaid = Q(
        state=S.FAILED,
        failure_reason__in=[EVENT_CANCELLED, "DEADLINE_PASSED"],
        acceptance_fee_entry__isnull=False,
    ) & ~Q(acceptance_fee_entry_id__in=returned)
    rows = ChallengeAssignment.objects.filter(
        Q(state__in=ENDABLE_STATES) | unpaid, terms_snapshot__required_event_id__in=cancelled
    ).order_by("pk")
    due = [row.pk for row in rows.iterator(chunk_size=limit) if ends_challenge(row) or _fee_owed(row)]
    done = 0
    for pk in due[:limit]:
        try:
            done += process(pk) in ("ENDED", "RETURNED")
        except Exception:  # noqa: BLE001  (one bad row must not stop the rest)
            logger.error("Challenge cancellation work failed for row %s.", pk, exc_info=True)
    return done
