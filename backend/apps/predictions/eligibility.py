"""FR-PRD-14: a participant may not stake on a market about an event they are registered for, where the market
carries that restriction (`exclude_registered`, true by default, B-18 (a), SD-120 C4).

No registration table exists yet (4.6a and 4.6b build it), so this module is the hook. The registrations slice
calls `register_checker()` from its `AppConfig.ready()`; until then nobody is registered. A guard test
(`tests/predictions/test_eligibility.py`) fails once an app named `registrations` is installed without a
registered checker, so the restriction cannot silently stay off (review L-3: 4.6a or 4.6b registers it).
"""

from __future__ import annotations

from collections.abc import Callable

Checker = Callable[[int, int], bool]  # (event_id, participant_id) -> registered?
_CHECKER: Checker | None = None


def register_checker(checker: Checker) -> None:
    global _CHECKER
    _CHECKER = checker


def clear_checker() -> None:
    global _CHECKER
    _CHECKER = None


def has_checker() -> bool:
    return _CHECKER is not None


def is_registered(event_id: int, participant_id: int) -> bool:
    """Whether the participant is a registered participant of the event (any live registration state)."""
    return False if _CHECKER is None else bool(_CHECKER(event_id, participant_id))
