"""The registrations side of the lock order (plan section 6.2; 4.3 plan section 10.1; G0 to G12).

    G1  the payer `FOR KEY SHARE` (a ledger posting would take it as part of `ledger.lock()`, L1: 4.6a1 moves
        no coins, so it is taken here)
    G8  the selected events `FOR NO KEY UPDATE`, ascending pk (`events.locks.lock_rows`); read again in a new
        statement afterwards (L3: `lock_rows` returns keys only)
    G12 business rows: the prerequisite registrations `FOR SHARE` (ED-04), a lapsed own order, the new order
        and its children, history, audit

4.6c1 (teams, plan section 6; reviews M-2, L-5): G1 is one ascending pass over every account the transaction
will reference (`lock_accounts`): the payer, the bound invitees of a team checkout, the accepted members of an
order a closing transaction voids. The roster operations take the event `FOR SHARE` (R-h) and the order
`FOR NO KEY UPDATE`; team and slot rows are written only by a holder of the order lock, so they need no lock
of their own. R-f: an order-lock holder never waits on an account it did not lock at G1.

The expiry job and the recount pass never wait: every lock they take is `SKIP LOCKED`, and the job never locks
an event row (CK-14). Each function requires an open transaction.
"""

from __future__ import annotations

from collections.abc import Iterable

from django.db import connection

from apps.accounts.models import Account, Role
from apps.events.locks import SHARE, lock_rows
from apps.events.models import EventGate, RegisterableEvent

from .models import OrderLineItem, Registration, RegistrationOrder, TeamMembership
from .types import SlotState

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


class StaleLockSet(Exception):  # noqa: N818  (a control-flow signal, not an error of its own)
    """R-g: the set of accounts or key resolutions read before the locks changed under them. The owned
    transaction that raises it is run again from its plain reads (at most three times)."""


def lock_accounts(account_ids: Iterable[int], *, skip_locked: bool = False) -> set[int] | None:
    """G1: every account `FOR KEY SHARE`, ascending id, one statement each (conflicts only with a key
    update or
    delete, so two roster operations never queue on a shared leader). Returns the ids locked, or None when
    `skip_locked` and one is busy."""
    locked: set[int] = set()
    for pk in sorted(set(account_ids)):
        if not _lock_one(Account._meta.db_table, pk, KEY_SHARE, skip_locked=skip_locked):
            if skip_locked:
                return None
            continue  # an absent account: nothing to lock (the caller judges the row it re-reads)
        locked.add(pk)
    if locked:
        after_payer_locked()
    return locked


def lock_event_share(event_id: int, *, skip_locked: bool = False) -> bool:
    """G8 for a roster operation (R-h): the event `FOR SHARE`. It changes no counter, lets operations on
    different teams of one event run together, and waits for (and blocks) an Admin PATCH and a checkout of
    the event for the length of the transaction."""
    found = _lock_one(RegisterableEvent._meta.db_table, event_id, SHARE_MODE, skip_locked=skip_locked)
    if found:
        after_events_locked()
    return found


def accepted_member_ids(order_id: int) -> set[int]:
    """The accounts of the order's ACCEPTED slots (a plain read; the leader's own slot included)."""
    return set(
        TeamMembership.objects.filter(
            order_id=order_id, state=SlotState.ACCEPTED.value, account_id__isnull=False
        ).values_list("account_id", flat=True)
    )


def lock_order(order_id: int, *, skip_locked: bool = False) -> bool:
    """G12: the order `FOR NO KEY UPDATE` (never `FOR UPDATE`: no order column that a foreign key names ever
    changes)."""
    return _lock_one(RegistrationOrder._meta.db_table, order_id, NO_KEY_UPDATE, skip_locked=skip_locked)


def lock_order_only(
    order_id: int, *, skip_locked: bool, held_accounts: set[int] | None = None
) -> RegistrationOrder | None:
    """G12 for a caller that already holds G1 (the checkout's inline expiry, CK-15). `held_accounts` is that
    G1 set: an order with an accepted member outside it is left alone (None), because voiding the member's
    registration would audit an account this transaction did not lock (R-f, review M-2)."""
    if not lock_order(order_id, skip_locked=skip_locked):
        return None
    after_order_locked()
    if held_accounts is not None and accepted_member_ids(order_id) - held_accounts:
        return None
    return RegistrationOrder.objects.get(pk=order_id)


def lock_account_modes(modes: dict[int, str], *, skip_locked: bool) -> bool:
    """G1: lock accounts ascending with per-account lock modes; return False if missing or busy."""
    for pk in sorted(modes):
        if not _lock_one(Account._meta.db_table, pk, modes[pk], skip_locked=skip_locked):
            return False
    return True


def acquire_target(
    order_id: int, *, actor_id: int | None, skip_locked: bool, lock_gates: bool = False
) -> RegistrationOrder | None:
    """S-3 (adoption section 2): the block's first locks for one order. G1: the payer `FOR KEY SHARE` and,
    when a staff actor acts, the actor `FOR SHARE`, one statement per account in ascending id; for INITIATE
    (`lock_gates=True`), G8g: each event's gate `FOR SHARE` ascending by `event_id` (4.6f RF-21); then G12:
    the order `FOR NO KEY UPDATE`, each `SKIP LOCKED` on request. None when the order is absent or busy. The
    order is read after the locks. 4.6b adds `ledger.lock()` and the order's events for CONFIRM only."""
    payer_id = RegistrationOrder.objects.filter(pk=order_id).values_list("payer_id", flat=True).first()
    if payer_id is None:
        return None
    event_ids = (
        sorted(OrderLineItem.objects.filter(order_id=order_id).values_list("event_id", flat=True))
        if lock_gates
        else []
    )
    modes = {payer_id: KEY_SHARE}
    # 4.6c1 review M-2: the accepted members of the order's teams join the same ascending G1 pass, so a
    # closing
    # transaction that audits a member's registration never waits on an account it did not lock (R-f).
    members = accepted_member_ids(order_id)
    for pk in members:
        modes.setdefault(pk, KEY_SHARE)
    if actor_id is not None:
        modes[actor_id] = SHARE_MODE
    if not lock_account_modes(modes, skip_locked=skip_locked):
        return None
    after_payer_locked()
    if event_ids:
        lock_rows(EventGate, event_ids, SHARE, column="event_id")
    if not lock_order(order_id, skip_locked=skip_locked):
        return None
    after_order_locked()
    late = accepted_member_ids(order_id) - members  # R-g: a member accepted between the read and the lock
    if late:
        if skip_locked:
            return None  # the job tries again on its next run
        # A caller that waits may not skip. The late member is locked now, out of ascending order: the only
        # holder that could wait for this order while holding that account is a binding or a profile change
        # (both account `FOR UPDATE`), and PostgreSQL ends such a cycle with 40P01, which an owned
        # transaction retries. Documented residual (4.6c1 slice record).
        for pk in sorted(late):
            _lock_one(Account._meta.db_table, pk, KEY_SHARE, skip_locked=False)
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


def lock_registration_share_skip(registration_id: int) -> bool:
    """The job's ED-20: one prerequisite registration `FOR SHARE SKIP LOCKED` (False when busy)."""
    return _lock_one(Registration._meta.db_table, registration_id, SHARE_MODE, skip_locked=True)


# --- CONFIRM (plan 4.6b CF-3; adoption S-3, 4.6b H-2) -----------------------------------------------

_SESSIONS = "_registrations_confirm_sessions"


def acquire_confirm(order_id: int, *, actor_id: int | None, skip_locked: bool):
    """S-3 for CONFIRM: a plain read of the payer and the order's event ids (immutable, append-only), then
    `ledger.engine.lock()` as the block's G1 + G3 (SYSTEM, or the Admin for `apply_missed`), then G8
    the events ascending, then G12 the order. When any event already has `cancelled_at` set, its
    `cancelled_by_id` is included in the sorted G1 account lock set `FOR KEY SHARE` so
    `cancel_paid_after_marker` does not incur an implicit FK `FOR KEY SHARE` after G8/G12. The ledger
    `Session` is kept by lock path for `on_success` (`take_session`). Returns the order, or None when absent
    or busy (`skip_locked`)."""
    from apps.ledger import engine

    payer_id = RegistrationOrder.objects.filter(pk=order_id).values_list("payer_id", flat=True).first()
    if payer_id is None:
        return None
    event_ids = sorted(OrderLineItem.objects.filter(order_id=order_id).values_list("event_id", flat=True))
    cancelled_by_ids = sorted(
        {
            cid
            for cid in RegisterableEvent.objects.filter(
                pk__in=event_ids, cancelled_at__isnull=False, cancelled_by_id__isnull=False
            ).values_list("cancelled_by_id", flat=True)
        }
    )
    actor = engine.Actor.system() if actor_id is None else engine.Actor.staff(actor_id, roles={Role.ADMIN})
    # 4.6c1 CP-3 (S-3 extension, review M-6): the recipients of a team's shares, the accepted members,
    # join the payer in the ledger session (a plain read; a member who accepts before the order lock is caught
    # by R-g: confirmation holds that team with LOCK_SET_STALE and the job finishes it).
    participants = sorted({payer_id, *accepted_member_ids(order_id)})
    held: tuple[int, ...] = ()
    if cancelled_by_ids:
        modes = dict.fromkeys({*cancelled_by_ids, *participants}, KEY_SHARE)
        if actor_id is not None:
            modes[actor_id] = SHARE_MODE
        if not lock_account_modes(modes, skip_locked=skip_locked) and skip_locked:
            return None
        held = tuple(sorted({*participants, actor_id} if actor_id is not None else participants))
    session = engine.lock(
        participants=participants, actor=actor, skip_locked=skip_locked, held_for_update=held
    )
    if session is None:
        # H-2: a brand-new payer or member has no balance row, and SKIP LOCKED never creates one. If one has
        # none, wait for it (Tx-P's 5 s lock_timeout bounds the wait); if all exist, one is busy: skip.
        if not skip_locked or all(_balance_row_exists(pid) for pid in participants):
            return None
        session = engine.lock(participants=participants, actor=actor, skip_locked=False, held_for_update=held)
    after_payer_locked()
    if event_ids:
        if skip_locked:  # review L-1: G8 honours SKIP LOCKED too; a busy event is a skip, not an error
            for event_id in event_ids:
                if not _lock_one(RegisterableEvent._meta.db_table, event_id, NO_KEY_UPDATE, skip_locked=True):
                    return None
            after_events_locked()
        else:
            lock_events(event_ids)
    if not lock_order(order_id, skip_locked=skip_locked):
        return None
    after_order_locked()
    remember_session(session)
    return RegistrationOrder.objects.get(pk=order_id)


def _balance_row_exists(participant_id: int) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM ledger_balance WHERE participant_id = %s", [participant_id])
        return cursor.fetchone() is not None


def remember_session(session) -> None:
    from apps.ledger import locks as ledger_locks

    live = {
        path: held for path, held in getattr(connection, _SESSIONS, {}).items() if ledger_locks.is_live(path)
    }
    live[session._path] = session  # noqa: SLF001  (the ledger's own block path, the key of the hand-over)
    setattr(connection, _SESSIONS, live)


def take_session(path: tuple):
    """The session `acquire_confirm` kept for this lock path, or None (missing or no longer live)."""
    from apps.ledger import locks as ledger_locks

    held = getattr(connection, _SESSIONS, {})
    session = held.get(path)
    if session is None or not ledger_locks.is_live(path):
        return None
    return session
