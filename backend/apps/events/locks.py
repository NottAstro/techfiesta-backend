"""The 4.3 side of the merged lock order (plan §10.1, E-24, E-32, E-33).

Within a transaction locks are taken only in ascending level, and within a level in ascending key:

    G0 advisory locks (admin_set < grant_expiry < slug_claim < prereq_graph) | G1 account rows
    G5 festival days | G7 exhibits | G8 events (ascending pk) | G8g event gates | G9 event children
    G10 grants | G12 business rows and audit inserts

Django's `select_for_update` has no `FOR SHARE`, so every row lock here is one explicit statement followed by
an ordinary read in a new statement (which sees whatever the lock waited for). Each function requires an open
transaction: a lock outside one would release at once and prove nothing.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

from django.db import connection

from apps.festival.models import FestivalDay

from .models import EventGate, ParentExhibit, RegisterableEvent

# The 4.3 advisory locks, in their fixed order within G0. `admin_set` and `grant_expiry` are taken by Phase 2
# code and sort before these; a transaction that needs several takes them in this order.
SLUG_CLAIM = "techfiesta.events.slug_claim"
PREREQ_GRAPH = "techfiesta.events.prereq_graph"
G0_ORDER = (SLUG_CLAIM, PREREQ_GRAPH)

KEY_SHARE = "FOR KEY SHARE"
SHARE = "FOR SHARE"
NO_KEY_UPDATE = "FOR NO KEY UPDATE"
UPDATE = "FOR UPDATE"
MODES = (KEY_SHARE, SHARE, NO_KEY_UPDATE, UPDATE)


def advisory_key(name: str) -> int:
    """A signed 64-bit key from the namespaced name (as `accounts.admin_set`). Never change it."""
    return int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], "big", signed=True)


def _in_transaction() -> None:
    if not connection.in_atomic_block:
        raise RuntimeError("Locks must be taken inside a transaction.")


def after_advisory() -> None:
    """Called after the advisory locks are granted. A no-op; race tests replace it to pause a holder."""


def advisory(*names: str) -> None:
    """Take transaction-scoped advisory locks (G0), always in the fixed order whatever the call order."""
    _in_transaction()
    unknown = set(names) - set(G0_ORDER)
    if unknown:
        raise ValueError(f"Unknown advisory lock: {sorted(unknown)}")
    with connection.cursor() as cursor:
        for name in G0_ORDER:
            if name in names:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [advisory_key(name)])
    after_advisory()


def lock_rows(model, keys: Iterable[int], mode: str, *, column: str | None = None) -> list[int]:
    """Lock the rows of `model` whose `column` (default: the primary key) is in `keys`, ascending, in one
    statement per key with `mode`. Returns the keys found. A key with no row is simply not locked."""
    _in_transaction()
    if mode not in MODES:
        raise ValueError(mode)
    wanted = sorted(set(keys))
    table = connection.ops.quote_name(model._meta.db_table)
    col = connection.ops.quote_name(column or model._meta.pk.column)
    found: list[int] = []
    with connection.cursor() as cursor:
        for (
            key
        ) in wanted:  # one statement per key: the acquisition order is the ascending key, by construction
            cursor.execute(f"SELECT {col} FROM {table} WHERE {col} = %s {mode}", [key])  # noqa: S608
            found.extend(row[0] for row in cursor.fetchall())
    return found


def lock_days_key_share(day_numbers: Iterable[int]) -> list[int]:
    """G5, taken before the event lock by every slot writer: `FOR KEY SHARE`, ascending `day_number`. The
    caller compares the rows returned with the days it asked for (4.1 S-3, C 4.1-3)."""
    return lock_rows(FestivalDay, day_numbers, KEY_SHARE, column="day_number")


def lock_exhibit(exhibit_id: int, mode: str) -> ParentExhibit | None:
    """G7: `FOR SHARE` by event create, restore, a move into the exhibit and -> PUBLISHED (C 4.3-3, E-33);
    `FOR NO KEY UPDATE` for an exhibit edit or archive; `FOR UPDATE` when its slug changes. The exhibit is
    read after the lock, in a new statement."""
    if not lock_rows(ParentExhibit, [exhibit_id], mode):
        return None
    return ParentExhibit.objects.get(pk=exhibit_id)


def lock_event(event_id: int, mode: str = NO_KEY_UPDATE) -> RegisterableEvent | None:
    """G8: one event, read after the lock. `FOR UPDATE` only when the slug changes (R2)."""
    if not lock_rows(RegisterableEvent, [event_id], mode):
        return None
    return RegisterableEvent.objects.get(pk=event_id)


def lock_event_and_prerequisites(
    event_id: int, prerequisite_ids: Iterable[int], *, event_mode: str = NO_KEY_UPDATE
) -> RegisterableEvent | None:
    """-> REGISTRATION_OPEN (E-33): the event `FOR NO KEY UPDATE` and each prerequisite event `FOR SHARE`, all
    in one ascending-pk pass (all are G8 rows). 4.6a1 ED-03 uses it too for an edit that adds a prerequisite
    to an event that has opened."""
    _in_transaction()
    for pk in sorted({event_id, *prerequisite_ids}):
        lock_rows(RegisterableEvent, [pk], event_mode if pk == event_id else SHARE)
    return RegisterableEvent.objects.filter(pk=event_id).first()


def lock_gate(event_id: int, mode: str) -> bool:
    """G8g: the per-event blocker gate (E-31). True when the gate row exists."""
    return bool(lock_rows(EventGate, [event_id], mode, column="event_id"))
