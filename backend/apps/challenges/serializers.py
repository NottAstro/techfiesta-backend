"""The participant's view of an assignment (slice 4.9b; SRS §15.4.3; FR-CHL-15). Built from the terms snapshot
(FR-DATA-11): never the live definition, never the draw, the pool or an internal id."""

from __future__ import annotations

from datetime import datetime

from django.utils import timezone

from apps.events.models import RegisterableEvent

from . import conditions
from .models import ACCEPTED_OPEN_STATES, ChallengeAssignment
from .models import AssignmentState as S

OPEN_STATES = (S.ASSIGNED, *ACCEPTED_OPEN_STATES, S.UNDER_REVIEW)


def _local(when: datetime | None) -> str | None:
    return None if when is None else timezone.localtime(when).isoformat()


def participant_assignment(assignment: ChallengeAssignment, now: datetime) -> dict:
    terms = assignment.terms_snapshot
    event = None
    if terms["required_event_id"]:
        found = RegisterableEvent.objects.filter(pk=terms["required_event_id"]).values("slug", "title")
        event = found.first()
    open_accept = assignment.state == S.ASSIGNED and now < assignment.acceptance_deadline
    open_complete = assignment.state in ACCEPTED_OPEN_STATES and now < assignment.completion_deadline
    past = (assignment.state == S.ASSIGNED and not open_accept) or (
        assignment.state in ACCEPTED_OPEN_STATES and not open_complete
    )
    return {
        "challenge_id": assignment.ref,
        "festival_day": assignment.festival_day,
        "state": assignment.state,
        "name": terms["name"],
        "description": terms["description"],
        "failure_conditions": terms["failure_conditions"],
        "requires_registration": terms["requires_registration"],
        "requires_payment": terms["requires_payment"],
        "requires_evidence": terms["requires_evidence"],
        "required_event": event,
        "verification_method": terms["verification_method"],
        "is_free": terms["is_free"],
        "acceptance_fee": terms["acceptance_fee"],
        "reward_coins": terms["reward_coins"],
        "assigned_at": _local(assignment.assigned_at),
        "acceptance_deadline": _local(assignment.acceptance_deadline),
        "completion_deadline": _local(assignment.completion_deadline),
        "accepted_at": _local(assignment.accepted_at),
        "rejected_after_accept": assignment.rejected_after_accept,
        "past_deadline": past,
        "can_accept": open_accept,
        "can_reject": open_accept or (open_complete and assignment.evidence_submitted_at is None),
        "unmet": conditions.unmet(assignment) if assignment.state in OPEN_STATES else [],
    }
