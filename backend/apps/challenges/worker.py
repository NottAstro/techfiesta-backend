"""The condition worker (slice 4.9c, plan section 5.3; CL-11, CL-14). Lock order: the ledger first
(`engine.lock` on the participant), then the signal, then the assignments in ascending id."""

from __future__ import annotations

import logging
import uuid

from django.db import transaction

from apps.accounts.models import AccountState
from apps.ledger import engine
from apps.sidequest import clock

from . import cancellation, judge, lifecycle, rewards
from .models import ACCEPTED_OPEN_STATES, ChallengeAssignment, ChallengeConditionSignal, SignalState
from .models import AssignmentState as S

logger = logging.getLogger(__name__)

BATCH = 500
OPEN_STATES = (S.ASSIGNED, *ACCEPTED_OPEN_STATES, S.UNDER_REVIEW)


def _locked(participant_id: int, operation):
    """`operation(session)` in one transaction holding G1 and G3 of the participant."""

    def attempt():
        with transaction.atomic():
            session = engine.lock(participants=[participant_id], actor=engine.Actor.system())
            return operation(session)

    return engine.run(attempt)


def process_signal(signal_id: int) -> str:
    """One signal. Returns PROCESSED, IGNORED, PENDING (an assignment not accepted yet) or BUSY."""
    participant_id = (
        ChallengeConditionSignal.objects.filter(pk=signal_id, state=SignalState.PENDING)
        .values_list("participant_id", flat=True)
        .first()
    )  # immutable
    if participant_id is None:
        return "BUSY"

    def operation(session):
        signal = (
            ChallengeConditionSignal.objects.select_for_update(skip_locked=True)
            .filter(pk=signal_id, state=SignalState.PENDING)
            .first()
        )
        if signal is None:
            return "BUSY"
        ids = list(
            ChallengeAssignment.objects.filter(
                participant_id=participant_id,
                state__in=OPEN_STATES,
                terms_snapshot__required_event_id=signal.event_id,
            )
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        now = clock.instant()
        matched, waiting = False, False
        for assignment_id in ids:
            assignment = lifecycle.lock_for_update(assignment_id)
            if assignment.state == S.ASSIGNED:
                waiting = waiting or now < assignment.acceptance_deadline
                continue
            matched = True
            judge.evaluate_locked(session, assignment, now)
        if waiting:
            return "PENDING"  # accepting it evaluates it, and the next pass closes the signal
        # accepting may already have judged it, so the assignment that holds this registration also counts
        used = ChallengeAssignment.objects.filter(
            participant_id=participant_id, registration_id=signal.registration_id
        )
        signal.state = SignalState.PROCESSED if matched or used.exists() else SignalState.IGNORED
        signal.processed_at = now
        signal.save(update_fields=["state", "processed_at"])
        return str(signal.state)

    return _locked(participant_id, operation)


def evaluate(assignment_id: int) -> str:
    """One assignment on its own: reconciliation, and the retry of a blocked reward."""
    participant_id = (
        ChallengeAssignment.objects.filter(pk=assignment_id).values_list("participant_id", flat=True).get()
    )

    def operation(session):
        assignment = lifecycle.lock_for_update(assignment_id)
        if assignment.state == S.COMPLETED:
            rewards.reward_locked(session, assignment, correlation_id=uuid.uuid4())
        else:
            judge.evaluate_locked(session, assignment, clock.instant())
        return str(assignment.state)

    return _locked(participant_id, operation)


def _each(ids, operation, found: dict[str, int]) -> None:
    for pk in ids:
        try:
            outcome = operation(pk)
        except Exception:  # noqa: BLE001  (one bad row must not stop the rest)
            logger.error("Challenge condition work failed for row %s.", pk, exc_info=True)
            outcome = "ERROR"
        found[outcome] = found.get(outcome, 0) + 1


def process_due(limit: int = BATCH) -> dict[str, int]:
    """Every minute: the challenges of cancelled events (ED-C34); pending signals; then every open assignment
    whose facts were never recorded (a lost or refused signal, a registration confirmed again, a webhook
    applied late); then blocked rewards of participants who are active again."""
    found: dict[str, int] = {"cancelled": cancellation.process_due(limit)}
    signals = ChallengeConditionSignal.objects.filter(state=SignalState.PENDING).order_by("pk")
    _each(list(signals.values_list("pk", flat=True)[:limit]), process_signal, found)

    open_rows = ChallengeAssignment.objects.filter(
        state__in=judge.EVALUABLE, terms_snapshot__required_event_id__isnull=False
    ).order_by("pk")
    stale = [row.pk for row in open_rows.iterator(chunk_size=limit) if judge.new_facts(row)]
    reconciled: dict[str, int] = {}
    _each(stale[:limit], evaluate, reconciled)
    found["reconciled"] = sum(reconciled.values())

    blocked = ChallengeAssignment.objects.filter(
        state=S.COMPLETED, participant__state=AccountState.ACTIVE
    ).order_by("pk")
    retried: dict[str, int] = {}
    _each(list(blocked.values_list("pk", flat=True)[:limit]), evaluate, retried)
    found["retried"] = sum(retried.values())
    return found
