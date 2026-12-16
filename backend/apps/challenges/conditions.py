"""Where slice 4.9c plugs into 4.9b (contract in `docs/phase-4/4.9b-CONTRACTS.md`). 4.9b registers nothing
here: no condition can be met until 4.9c exists."""

from __future__ import annotations

from collections.abc import Callable

# Each is `fn(assignment) -> bool`; True means the completion-deadline sweep must not fail it yet (CL-14).
_DEFERRALS: list[Callable] = []
# Each is `fn(assignment, session)`, run inside the acceptance transaction after the state is set.
_ON_ACCEPTED: list[Callable] = []


def register_failure_deferral(check: Callable) -> Callable:
    if check not in _DEFERRALS:
        _DEFERRALS.append(check)
    return check


def register_on_accepted(hook: Callable) -> Callable:
    if hook not in _ON_ACCEPTED:
        _ON_ACCEPTED.append(hook)
    return hook


def failure_deferred(assignment) -> bool:
    return any(check(assignment) for check in list(_DEFERRALS))


def on_accepted(assignment, session) -> None:
    for hook in list(_ON_ACCEPTED):
        hook(assignment, session)


def unmet(assignment) -> list[str]:
    """What the accepted terms still ask for, as codes."""
    terms = assignment.terms_snapshot
    found = []
    if terms["requires_registration"] and assignment.registration_id is None:
        found.append("REGISTRATION")
    if terms["requires_payment"] and assignment.payment_confirmed_at is None:
        found.append("PAYMENT")
    if terms["requires_evidence"] and assignment.evidence_submitted_at is None:
        found.append("EVIDENCE")
    if assignment.completed_at is None and terms["verification_method"] != "AUTOMATIC":
        found.append("VERIFICATION")
    return found
