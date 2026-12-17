"""The one way an assignment is locked and changed (slice 4.9b; contract in
`docs/phase-4/4.9b-CONTRACTS.md`). The database trigger of migration 0004 refuses every move this module
does not list; 4.9c uses the same two functions for the moves it adds."""

from __future__ import annotations

import uuid
from typing import Any

from apps.audit import service as audit
from apps.audit.actions import AuditAction

from .models import AssignmentState as S
from .models import ChallengeAssignment

SOURCE_TYPE = "challenge_assignment"  # the ledger source of the fee (4.9b) and the reward (4.9c)

TRANSITIONS: dict[str, frozenset[str]] = {
    S.ASSIGNED: frozenset({S.PAYMENT_PENDING, S.COMPLETION_PENDING, S.REJECTED, S.EXPIRED}),
    S.PAYMENT_PENDING: frozenset({S.COMPLETION_PENDING, S.REJECTED, S.FAILED}),
    S.COMPLETION_PENDING: frozenset({S.UNDER_REVIEW, S.COMPLETED, S.REJECTED, S.FAILED}),
    S.UNDER_REVIEW: frozenset({S.COMPLETED, S.FAILED}),
    S.COMPLETED: frozenset({S.REWARDED, S.FAILED}),  # FAILED: ED-C35, ED-C34
    S.REWARDED: frozenset(),
    S.REJECTED: frozenset(),
    S.EXPIRED: frozenset(),
    S.FAILED: frozenset(),
}


def lock_for_update(assignment_id: int, *, skip_locked: bool = False) -> ChallengeAssignment | None:
    """G12: the assignment row. The caller already holds the participant's account (G1), and G3 if it will
    post."""
    return (
        ChallengeAssignment.objects.select_for_update(of=("self",), skip_locked=skip_locked)
        .filter(pk=assignment_id)
        .first()
    )


def move(assignment: ChallengeAssignment, to: str, **fields: Any) -> str:
    """Change the state (and `fields`) of a locked assignment. Returns the state before."""
    before = assignment.state
    if to not in TRANSITIONS[before]:
        raise RuntimeError(f"A challenge assignment cannot move from {before} to {to}.")
    assignment.state = to
    for name, value in fields.items():
        setattr(assignment, name, value)
    assignment.save(update_fields=["state", *fields])
    return before


def record(
    action: AuditAction,
    assignment: ChallengeAssignment,
    *,
    actor: Any,
    participant: Any,
    correlation_id: uuid.UUID,
    previous: str = "",
    source_address: str | None = None,
    reason: str = "",
    **metadata: Any,
) -> None:
    audit.record(
        action,
        actor=actor,
        correlation_id=correlation_id,
        source_address=source_address,
        reason=reason,
        participant=participant,
        target=("challenge_assignment", assignment.ref),
        previous_status=previous,
        new_status=assignment.state,
        metadata={"assignment_ref": assignment.ref, **metadata},
    )
