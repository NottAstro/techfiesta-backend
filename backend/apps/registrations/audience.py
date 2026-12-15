"""Read-only audience queries for event-scoped announcements (slice 4.7b2; V-1, V-2, §E; FR-CNT-9).

Plain reads only (no locks, no writes; an AST guard enforces it).
4.6e / §E decision (Category B): `EVENT_EMAIL_STATES = ("CONFIRMED", "CHECKED_IN")` so an attendee who has
already checked in still receives announcements for their event."""

from __future__ import annotations

from collections.abc import Iterable

from .models import Registration
from .types import RegistrationState

EVENT_EMAIL_STATES: tuple[str, ...] = (
    RegistrationState.CONFIRMED.value,
    RegistrationState.CHECKED_IN.value,
)


class EventAudience:
    """Confirmed-registration audience for one event (FR-CNT-9)."""

    def confirmed_account_ids(self, *, event_id: int, after_account_id: int, limit: int) -> list[int]:
        if limit <= 0:
            return []
        return list(
            Registration.objects.filter(
                event_id=event_id,
                state__in=EVENT_EMAIL_STATES,
                participant_id__gt=after_account_id,
            )
            .order_by("participant_id")
            .values_list("participant_id", flat=True)[:limit]
        )

    def is_confirmed(self, *, event_id: int, account_id: int) -> bool:
        return Registration.objects.filter(
            event_id=event_id,
            participant_id=account_id,
            state__in=EVENT_EMAIL_STATES,
        ).exists()

    def confirmed_event_ids(self, *, account_id: int, event_ids: Iterable[int]) -> set[int]:
        wanted = list(event_ids)
        if not wanted:
            return set()
        return set(
            Registration.objects.filter(
                participant_id=account_id,
                event_id__in=wanted,
                state__in=EVENT_EMAIL_STATES,
            ).values_list("event_id", flat=True)
        )
