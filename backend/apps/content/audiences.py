"""Event-scoped announcement audience provider registry (slice 4.7b2; V-2, V-3; FR-CNT-9).

`content` never imports `registrations` (an AST guard enforces it); `RegistrationsConfig.ready()` registers
`EventAudience` here. When no provider is registered, event-scoped email fails closed (400 at create/PATCH,
skipped and logged ERROR by the fan-out job, never falling back to all participants)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol


class EventAudienceProvider(Protocol):
    def confirmed_account_ids(self, *, event_id: int, after_account_id: int, limit: int) -> list[int]: ...

    def is_confirmed(self, *, event_id: int, account_id: int) -> bool: ...

    def confirmed_event_ids(self, *, account_id: int, event_ids: Iterable[int]) -> set[int]: ...


_provider: EventAudienceProvider | None = None


def register_event_audience(provider: EventAudienceProvider | None) -> None:
    """Register the audience provider for event-scoped announcements. `None` clears it (tests)."""
    global _provider  # noqa: PLW0603
    _provider = provider


def get_event_audience() -> EventAudienceProvider | None:
    """The registered audience provider, or None when none is registered."""
    return _provider
