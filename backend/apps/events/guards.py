"""Hooks that later slices fill (4.3 E-14, §5.4)."""

from __future__ import annotations

from collections.abc import Callable

from .models import RegisterableEvent

_registrations_check: Callable[[RegisterableEvent], bool] | None = None


def register_registrations_check(check: Callable[[RegisterableEvent], bool] | None) -> None:
    """4.6a registers the real lookup. `None` restores the default (tests)."""
    global _registrations_check  # noqa: PLW0603
    _registrations_check = check


_team_size_check: Callable[[RegisterableEvent], int] | None = None


def register_team_size_check(check: Callable[[RegisterableEvent], int] | None) -> None:
    """4.6c1 TM-11: registrations registers `largest live team` (its leader, invited and accepted slots)."""
    global _team_size_check  # noqa: PLW0603
    _team_size_check = check


def largest_team(event: RegisterableEvent) -> int:
    """The slot count of the event's largest live team (0 until registrations registers a check). The caller
    holds the event `FOR NO KEY UPDATE`, which roster operations (`FOR SHARE`) and checkouts wait for."""
    return int(_team_size_check(event)) if _team_size_check else 0


def has_registrations(event: RegisterableEvent) -> bool:
    """Whether the event has registrations. False until 4.6a registers a check: structural fields are frozen
    once registrations exist (FR-CFG-14)."""
    return bool(_registrations_check(event)) if _registrations_check else False
