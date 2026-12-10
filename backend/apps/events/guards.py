"""Hooks that later slices fill (4.3 E-14, §5.4)."""

from __future__ import annotations

from collections.abc import Callable

from .models import RegisterableEvent

_registrations_check: Callable[[RegisterableEvent], bool] | None = None


def register_registrations_check(check: Callable[[RegisterableEvent], bool] | None) -> None:
    """4.6a registers the real lookup. `None` restores the default (tests)."""
    global _registrations_check  # noqa: PLW0603
    _registrations_check = check


def has_registrations(event: RegisterableEvent) -> bool:
    """Whether the event has registrations. False until 4.6a registers a check: structural fields are frozen
    once registrations exist (FR-CFG-14)."""
    return bool(_registrations_check(event)) if _registrations_check else False
