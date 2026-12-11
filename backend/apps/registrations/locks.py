"""The registrations side of the lock order (plan section 6.2; 4.3 plan section 10.1; G0 to G12).

    G1  the payer `FOR KEY SHARE` (a ledger posting would take it as part of `ledger.lock()`, L1: 4.6a1 moves
        no coins, so it is taken here)
    G8  the selected events `FOR NO KEY UPDATE`, ascending pk (`events.locks.lock_rows`); read again in a new
        statement afterwards (L3: `lock_rows` returns keys only)
    G12 business rows: the prerequisite registrations `FOR SHARE` (ED-04), a lapsed own order, the new order
        and its children, history, audit

The expiry job and the recount pass never wait: every lock they take is `SKIP LOCKED`, and the job never locks
an event row (CK-14). Each function requires an open transaction.
"""

from __future__ import annotations

from collections.abc import Iterable

from django.db import connection

from apps.accounts.models import Account
from apps.events.locks import SHARE, lock_rows
from apps.events.models import RegisterableEvent

from .models import Registration, RegistrationOrder

KEY_SHARE = "FOR KEY SHARE"
SHARE_MODE = "FOR SHARE"
NO_KEY_UPDATE = "FOR NO KEY UPDATE"


def _in_transaction() -> None:
    if not connection.in_atomic_block:
        raise RuntimeError("Locks must be taken inside a transaction.")


def after_events_locked() -> None:
    """Called once G8 is granted. A no-op; race tests replace it to pause a holder."""


def after_registrations_locked() -> None:
    """Called once the prerequisite registrations are locked (ED-04). A no-op; race tests pause a holder."""


def after_order_locked() -> None:
    """Called once an order is locked (S-3 and the checkout's inline expiry), before anything is judged. A
    no-op; race tests pause a holder."""


def after_payer_locked() -> None:
    """Called once G1 is granted. A no-op; race tests replace it to pause a holder."""


def _lock_one(table: str, pk: int, mode: str, *, skip_locked: bool) -> bool:
    _in_transaction()
    suffix = " SKIP LOCKED" if skip_locked else ""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT id FROM {table} WHERE id = %s {mode}{suffix}", [pk])  # noqa: S608
        return cursor.fetchone() is not None


def lock_payer(payer_id: int, *, skip_locked: bool = False) -> bool:
    """G1: the payer `FOR KEY SHARE` (conflicts only with a key update or delete, so concurrent checkouts of
    one payer do not queue on each other; the Phase 2 `FOR UPDATE` holders do conflict)."""
    found = _lock_one(Account._meta.db_table, payer_id, KEY_SHARE, skip_locked=skip_locked)
    if found:
        after_payer_locked()
    return found


def lock_order(order_id: int, *, skip_locked: bool = False) -> bool:
    """G12: the order `FOR NO KEY UPDATE` (never `FOR UPDATE`: no order column that a foreign key names ever
    changes)."""
    return _lock_one(RegistrationOrder._meta.db_table, order_id, NO_KEY_UPDATE, skip_locked=skip_locked)


def lock_order_only(order_id: int, *, skip_locked: bool) -> RegistrationOrder | None:
    """G12 for a caller that already holds G1 (the checkout's inline expiry, CK-15)."""
    if not lock_order(order_id, skip_locked=skip_locked):
        return None
    after_order_locked()
    return RegistrationOrder.objects.get(pk=order_id)


def acquire_target(order_id: int, *, actor_id: int | None, skip_locked: bool) -> RegistrationOrder | None:
    """S-3 (adoption section 2): the block's first locks for one order. G1: the payer `FOR KEY SHARE`
    and, when
    a staff actor acts, the actor `FOR SHARE`, one statement per account in ascending id; then G12: the order
    `FOR NO KEY UPDATE`, each `SKIP LOCKED` on request. None when the order is absent or busy. The order is
    read after the locks. 4.6b adds `ledger.lock()` and the order's events for CONFIRM only."""
    payer_id = RegistrationOrder.objects.filter(pk=order_id).values_list("payer_id", flat=True).first()
    if payer_id is None:
        return None
    modes = {payer_id: KEY_SHARE}
    if actor_id is not None:
        modes[actor_id] = SHARE_MODE
    for pk in sorted(modes):
        if not _lock_one(Account._meta.db_table, pk, modes[pk], skip_locked=skip_locked):
            return None
    after_payer_locked()
    if not lock_order(order_id, skip_locked=skip_locked):
        return None
    after_order_locked()
    return RegistrationOrder.objects.get(pk=order_id)


def lock_event_skip_locked(event_id: int) -> bool:
    """The recount pass: one event `FOR NO KEY UPDATE SKIP LOCKED` (a hot event is recounted by its own
    checkouts)."""
    return _lock_one(RegisterableEvent._meta.db_table, event_id, NO_KEY_UPDATE, skip_locked=True)


def lock_events(event_ids: Iterable[int]) -> list[int]:
    """G8: the events `FOR NO KEY UPDATE`, ascending pk, one statement each."""
    found = lock_rows(RegisterableEvent, event_ids, NO_KEY_UPDATE)
    after_events_locked()
    return found


def lock_registrations_share(registration_ids: Iterable[int]) -> list[int]:
    """ED-04: the payer's confirmed prerequisite registrations `FOR SHARE`, ascending. A concurrent Admin
    cancellation (which updates the row) waits for this transaction, so it cannot interleave between the
    eligibility judgement and the commit."""
    found = lock_rows(Registration, registration_ids, SHARE)
    after_registrations_locked()
    return found
