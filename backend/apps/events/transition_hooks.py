"""Hooks that run INSIDE an event's lifecycle transition (slice 4.10, SD-120 C3; FR-PRD-5).

A consumer that must act on an event's move into a state, in the same transaction as the move, registers a
hook here (`predictions.close_open_markets` for RESULTS_PENDING, from `PredictionsConfig.ready()`). A hook is
`(event) -> None`; it runs after the event row (G8) and its gate (G8g) are locked and after the blockers have
been checked, so it sees the state the move will commit, and an exception aborts the move (fail closed).

STATUS (4.6f): `lifecycle.move_locked` calls `run(event, to)` once, on a FORWARD move only (LIVE to
RESULTS_PENDING, RESULTS_PENDING to ADMIN_FINALIZED, ADMIN_FINALIZED to SETTLED), after the FR-CFG-17
providers
have passed; a backward move (unfinalise, unsettle) runs none. `apps.results.service` is its only caller, so a
hook registered for RESULTS_PENDING runs inside the results submission's transaction (4.10's
`close_open_markets`; 4.6d's `void_held_at_end`).
"""

from __future__ import annotations

from collections.abc import Callable

from .models import RegisterableEvent

Hook = Callable[[RegisterableEvent], None]
_HOOKS: dict[str, list[Hook]] = {}


def register(target_state: str, hook: Hook) -> Hook:
    """Register `hook` for `target_state`. Idempotent."""
    hooks = _HOOKS.setdefault(target_state, [])
    if hook not in hooks:
        hooks.append(hook)
    return hook


def unregister(target_state: str, hook: Hook) -> None:
    if hook in _HOOKS.get(target_state, []):
        _HOOKS[target_state].remove(hook)


def registered(target_state: str) -> list[Hook]:
    return list(_HOOKS.get(target_state, []))


def run(event: RegisterableEvent, target_state: str) -> None:
    """Call every hook registered for `target_state`, in registration order. Called inside the transition's
    transaction; nothing is caught here."""
    for hook in registered(target_state):
        hook(event)
