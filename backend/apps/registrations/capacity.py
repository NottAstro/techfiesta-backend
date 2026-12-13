"""Capacity reservation (plan section 6; CK-7; FR-REG-5b, 5d, 10, 10b, 11).

THE GUARANTEE (no oversell). Every new ACTIVE reservation for event E is written by a transaction that holds E
`FOR NO KEY UPDATE` (G8). Under that lock it counts E's live reservations (ACTIVE and `expires_at` in the
future), refuses at `taken + live + 1 > limit`, inserts, and recounts `places_reserved`. Three layers: (1) the
lock, so two checkouts of E serialise and the second counts the first; (2) the CHECK
`events_event_capacity_respected` (no counter state above the limit); (3) the deferred trigger
`registrations_reserved_bound` (`places_reserved >= live count`), which fails a commit made without the lock.

A lapsed reservation is live nowhere: it is not counted, before or after the expiry job runs (CK-7 (a)).

4.6d1 RL-7: `release` returns a place (`places_taken - 1`) when a registration whose reservation was CONVERTED
ends (an Admin's cancellation, FR-REG-12). There is no other decrement anywhere.

THIS MODULE IS THE ONLY WRITER OF `places_reserved` (CK-7 (b)); an AST guard enforces it. The recount changes
that column only, bumping neither `version` nor `updated_at`, so a checkout never invalidates an Admin's
versioned PATCH (R-d).
"""

from __future__ import annotations

from datetime import datetime

from django.db import connection

from apps.events.models import RegisterableEvent

from .models import CapacityReservation
from .types import ReservationState


def live_count(event_id: int, instant: datetime) -> int:
    """The event's live reservations at `instant` (the partial index `registrations_resv_live_idx`)."""
    return CapacityReservation.objects.filter(
        event_id=event_id, state=ReservationState.ACTIVE.value, expires_at__gt=instant
    ).count()


def has_room(event: RegisterableEvent, live: int) -> bool:
    """The pre-check: one more place fits under the limit. A replaceable function so the race tests can
    bypass it and prove the lower layers (CHECK, trigger) still hold."""
    if event.capacity_limit is None:
        return True
    return event.places_taken + live + 1 <= event.capacity_limit


def places_remaining(event: RegisterableEvent, live: int) -> int | None:
    if event.capacity_limit is None:
        return None
    return max(0, event.capacity_limit - event.places_taken - live)


def recount(event_id: int) -> int:
    """`places_reserved = count(live ACTIVE)`, in one statement; the caller holds the event's lock. A result
    above the limit violates `events_event_capacity_respected`, which the caller maps to EVENT_FULL."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE events_registerableevent SET places_reserved = ("
            "SELECT count(*) FROM registrations_capacityreservation "
            "WHERE event_id = %s AND state = 'ACTIVE' AND expires_at > statement_timestamp()) "
            "WHERE id = %s RETURNING places_reserved",
            [event_id, event_id],
        )
        row = cursor.fetchone()
    return row[0] if row else 0


def release(*, event_id: int) -> None:
    """A converted place came back (4.6d1 RL-7; FR-REG-12, AT-REG-11): `places_taken - 1` and
    `places_reserved = count(live ACTIVE)` in one UPDATE, under the event's lock (G8). The reservation row is
    not touched (its guard allows one change); the counter alone returns the place. Bumps neither `version`
    nor `updated_at` (R-d). `events_event_counters_nonneg` is the last layer against a second release."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE events_registerableevent SET places_taken = places_taken - 1, places_reserved = ("
            "SELECT count(*) FROM registrations_capacityreservation "
            "WHERE event_id = %s AND state = 'ACTIVE' AND expires_at > statement_timestamp()) "
            "WHERE id = %s",
            [event_id, event_id],
        )


def convert(*, event_id: int, instant: datetime) -> None:
    """A reservation became a place (4.6b CF-7): `places_taken + 1` and `places_reserved = count(live ACTIVE)`
    in one UPDATE, under the event's lock (G8). The converted reservation was written CONVERTED first, so the
    recount no longer includes it and `taken + reserved` never grows (the capacity CHECK cannot fail). Like
    `recount`, it bumps neither `version` nor `updated_at` (R-d). This module is the only writer of both
    counters (an AST guard enforces it)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE events_registerableevent SET places_taken = places_taken + 1, places_reserved = ("
            "SELECT count(*) FROM registrations_capacityreservation "
            "WHERE event_id = %s AND state = 'ACTIVE' AND expires_at > %s) "
            "WHERE id = %s",
            [event_id, instant, event_id],
        )
