"""The payments side of the lock order (docs/phase-4/4.5-PAYMENTS-CP0-PLAN.md section 7; adoption section 2).

The target is always locked before the payment, and the core locks nothing before `acquire()` returns:

    handler.acquire()   G1 the accounts (KEY SHARE; a staff actor SHARE), ascending id
                        [G3 balances and G8 capacity rows for a payable that posts coins]
                        G12 the target row, FOR NO KEY UPDATE
    then, in the core   the payment row(s), FOR NO KEY UPDATE, ascending id
                        the receipt row, FOR NO KEY UPDATE
                        the callback's own writes, history, audit

Every payment update is a non-key update (the gateway-id unique indexes are partial; the target and ref
columns never change, by trigger), so every payment lock is `FOR NO KEY UPDATE` and a foreign key insert that
references a payment (`KEY SHARE`) never waits on it.

`TargetLock.path` is the (transaction id, savepoint ids...) of the atomic blocks open when the lock was
issued, as `ledger.locks.current_path` / `is_live`. It is copied here, not imported, because the payments core
never imports `ledger` (PY-1, FR-PAY-1). A lock is live while the block that took it is open.
"""

from __future__ import annotations

from django.db import connection

from .models import Payment, WebhookReceipt
from .payables import PayableMisuse, Purpose, TargetLock

_ISSUED = "_payments_target_locks"


def current_path() -> tuple:
    """(transaction id, savepoint ids...) of the atomic blocks open right now."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT txid_current()")
        txid = cursor.fetchone()[0]
    return (txid, *connection.savepoint_ids)


def is_live(path: tuple) -> bool:
    return connection.in_atomic_block and current_path()[: len(path)] == path


def issue_lock(*, target_type: str, target_id: int, payer_id: int, purpose: Purpose) -> TargetLock:
    """Issue the proof that the caller holds the target's locks. A handler reaches this through
    `payables.target_locked()`, at the end of its `acquire()`, inside the atomic block that holds the
    locks."""
    if not connection.in_atomic_block:
        raise PayableMisuse("A target lock exists only inside transaction.atomic().")
    lock = TargetLock(
        target_type=str(target_type),
        target_id=int(target_id),
        payer_id=int(payer_id),
        purpose=Purpose(purpose),
        path=current_path(),
    )
    live = [held for held in getattr(connection, _ISSUED, []) if is_live(held.path)]
    setattr(connection, _ISSUED, [*live, lock])
    return lock


def require_live(lock: object, *, target_type: str | None = None, target_id: int | None = None) -> TargetLock:
    """The lock must be one `target_locked()` issued, still live, and (when given) for this target."""
    if not isinstance(lock, TargetLock):
        raise PayableMisuse("A TargetLock is required.")
    # Identity, not equality: a lock built by hand with a copied path is not one `target_locked()` issued.
    if not any(held is lock for held in getattr(connection, _ISSUED, [])) or not is_live(lock.path):
        raise PayableMisuse("The target lock is stale: it was not issued here or its block has ended.")
    if target_type is not None and str(lock.target_type) != str(target_type):
        raise PayableMisuse("The target lock is for another target type.")
    if target_id is not None and lock.target_id != target_id:
        raise PayableMisuse("The target lock is for another target.")
    return lock


def require_purpose(lock: TargetLock, *allowed: Purpose) -> None:
    if lock.purpose not in allowed:
        wanted = ", ".join(sorted(p.value for p in allowed))
        raise PayableMisuse(f"The target lock was taken for {lock.purpose}, not {wanted}.")


def lock_payment(payment_id: int, *, skip_locked: bool) -> Payment | None:
    """One payment row `FOR NO KEY UPDATE` (`SKIP LOCKED` for the jobs). None when absent or skipped."""
    if not connection.in_atomic_block:
        raise PayableMisuse("A payment lock exists only inside transaction.atomic().")
    return (
        Payment.objects.select_for_update(no_key=True, skip_locked=skip_locked).filter(pk=payment_id).first()
    )


def lock_receipt(receipt_id: int, *, skip_locked: bool) -> WebhookReceipt | None:
    if not connection.in_atomic_block:
        raise PayableMisuse("A receipt lock exists only inside transaction.atomic().")
    return (
        WebhookReceipt.objects.select_for_update(no_key=True, skip_locked=skip_locked)
        .filter(pk=receipt_id)
        .first()
    )
