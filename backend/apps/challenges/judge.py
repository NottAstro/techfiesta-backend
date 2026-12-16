"""The one judge of a challenge's conditions (slice 4.9c, plan section 5.1; FR-CHL-19 to 24). The accepted
terms govern, never the live definition (FR-DATA-11). It records what is met and completes an AUTOMATIC
challenge; it never fails one (only the deadline sweep does, FR-CHL-23).

A fact counts when its instant is inside `[assigned_at, completion_deadline]` (CL-19), however late we
learn of it. A registration is judged on the earlier of its confirmation and the participant's own payment
receipt (CL-17), so a webhook that waited behind a lock still counts."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.payments import api as payments
from apps.payments.payables import TargetType
from apps.registrations.models import Registration
from apps.registrations.types import CONFIRMED_STATES
from apps.sidequest import clock

from . import facts, lifecycle, rewards
from .models import AssignmentState as S
from .models import ChallengeAssignment, VerificationMethod
from .sweep import RECEIPT_COMMIT_MARGIN

# UNDER_REVIEW only records what is met: a reviewer decides it.
EVALUABLE = (S.PAYMENT_PENDING, S.COMPLETION_PENDING, S.UNDER_REVIEW)
# Team decision (ED-44): payments retries a RECEIVED receipt every minute; a day outlasts a passing fault.
UNAPPLIED_RECEIPT_LIMIT = timedelta(hours=24)


def _in_window(assignment: ChallengeAssignment, instant: datetime) -> bool:
    return assignment.assigned_at <= instant <= assignment.completion_deadline


def new_facts(assignment: ChallengeAssignment) -> dict[str, Any]:
    """The conditions now met and not yet recorded, as assignment columns. Plain reads, no write."""
    terms = assignment.terms_snapshot
    event_id = terms["required_event_id"]
    if event_id is None or not (terms["requires_registration"] or terms["requires_payment"]):
        return {}
    found: dict[str, Any] = {}
    registration_id = assignment.registration_id
    if registration_id is None:
        row = (
            Registration.objects.filter(
                participant_id=assignment.participant_id,
                event_id=event_id,
                state__in=CONFIRMED_STATES,
                confirmed_at__isnull=False,
            )
            .order_by("confirmed_at", "pk")
            .values_list("pk", "confirmed_at")
            .first()
        )
        if row is None:
            return {}
        fact = facts.payment_fact(registration_id=row[0], participant_id=assignment.participant_id)
        instant = row[1] if fact is None else min(row[1], fact.confirmed_at)
        if not _in_window(assignment, instant):
            return {}
        registration_id = row[0]
        found.update(registration_id=registration_id, registration_confirmed_at=instant)
    if terms["requires_payment"] and assignment.payment_confirmed_at is None:
        fact = facts.payment_fact(registration_id=registration_id, participant_id=assignment.participant_id)
        if fact is not None and _in_window(assignment, fact.confirmed_at):
            found.update(payment_id=fact.payment_id, payment_confirmed_at=fact.confirmed_at)
    return found


def waiting_on_us(assignment: ChallengeAssignment) -> bool:
    """The sweep's deferral (CL-14): a condition met in time that we have not recorded yet, or the
    participant's own payment capture received in time and not yet processed. The wait for a capture ends
    `UNAPPLIED_RECEIPT_LIMIT` after the deadline and its margin: a receipt that never applies must not hold
    a challenge open."""
    if assignment.state not in EVALUABLE:
        return False
    if new_facts(assignment):
        return True
    terms = assignment.terms_snapshot
    if not terms["requires_payment"] or assignment.payment_confirmed_at is not None:
        return False
    give_up = assignment.completion_deadline + RECEIPT_COMMIT_MARGIN + UNAPPLIED_RECEIPT_LIMIT
    if clock.instant() >= give_up:
        return False
    event_id = terms["required_event_id"]
    orders = list(
        Registration.objects.filter(
            participant_id=assignment.participant_id, event_id=event_id, order_id__isnull=False
        ).values_list("order_id", flat=True)
    )
    return bool(orders) and payments.unapplied_capture_exists(
        target_type=TargetType.REGISTRATION_ORDER.value,
        target_ids=orders,
        payer_id=assignment.participant_id,
        received_by=assignment.completion_deadline,
    )


def open_conditions(assignment: ChallengeAssignment) -> bool:
    """Whether a registration or payment condition is still unmet."""
    terms = assignment.terms_snapshot
    return (terms["requires_registration"] and assignment.registration_id is None) or (
        terms["requires_payment"] and assignment.payment_confirmed_at is None
    )


def evaluate_locked(session, assignment: ChallengeAssignment, now: datetime) -> None:
    """The caller holds `engine.lock` on the participant and the assignment row."""
    if assignment.state not in EVALUABLE:
        return
    found = new_facts(assignment)
    if found:
        for name, value in found.items():
            setattr(assignment, name, value)
        assignment.save(update_fields=list(found))
    if assignment.state == S.PAYMENT_PENDING and assignment.payment_confirmed_at is not None:
        previous = lifecycle.move(assignment, S.COMPLETION_PENDING)
        lifecycle.record(
            AuditAction.CHALLENGE_PAYMENT_CONFIRMED,
            assignment,
            actor=audit.SYSTEM,
            participant=participant_of(session.accounts[assignment.participant_id]),
            correlation_id=uuid.uuid4(),
            previous=previous,
            payment_confirmed_at=assignment.payment_confirmed_at.isoformat(),
        )
    terms = assignment.terms_snapshot
    automatic = terms["verification_method"] == VerificationMethod.AUTOMATIC
    if assignment.state != S.COMPLETION_PENDING or not automatic:
        return
    if open_conditions(assignment):
        return
    rewards.complete(session, assignment, now=now, verifier=None, correlation_id=uuid.uuid4())
