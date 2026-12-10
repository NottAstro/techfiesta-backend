"""The ledger's side of the lock order (4.4a plan section 5.3; G0 to G12 of 4.3 plan section 10.1).

A posting takes, in this order and never waiting on a lower level after a higher one:

    G1  the accounts, `FOR KEY SHARE` (a staff actor `FOR SHARE`), ascending id, one statement per row
    G3  `ledger_balance`, ascending participant id, `FOR NO KEY UPDATE` (created lazily, never by waiting
    on an
        in-flight posting's row: see `lock_balances`)
    G11 inventory (through 4.12's releaser)
    G12 the consumer's business rows, then `ledger_hold` rows ascending, then the inserts

`lock()` in `engine.py` is the transaction's G1 step. This module holds the statements, the single-lock guard
(review H-1) and the two test hooks that let a race pause a holder.

THE SINGLE-LOCK GUARD (H-1). A second `lock()` could reverse the ascending order (a deadlock between two
multi-participant postings, race 9), so a block that already holds a ledger lock may not take another. The
guard
is scoped to the atomic block, not the transaction: a lock is remembered as the path (transaction id, then the
savepoint ids of the open atomic blocks). `lock()` refuses (`LedgerMisuse`) when a remembered path is a
prefix of
the current one, which means it was taken in this block or in an enclosing one that is still open. A sibling
block, after the earlier one has ended, is allowed; so are several postings by one eager Celery job, each
in its
own block. A remembered path that is no longer a prefix belongs to a block that has ended and is dropped.

LIMITATION. An `atomic(savepoint=False)` block makes no savepoint, so two such sibling blocks (or one
inside the
other) show the same path and cannot be told apart: the second `lock()` is refused as nested. This is a loud,
fail-safe refusal; the message tells the caller to run each posting in its own `atomic()` block with a
savepoint
(the default). Django's `Atomic` is deliberately not patched to tell the blocks apart (TD-53).

ORDER ACROSS SIBLINGS (review L-4, documented, not refused). Ascending order holds inside one `lock()`
call. Two
sibling blocks of one outer transaction may name lower ids after higher ones, so the ascending order is not
guaranteed across them and two such transactions could deadlock (40P01). That is acceptable because every
production caller is an outermost transaction wrapped in `engine.run()`, which retries a 40P01 once the whole
transaction has rolled back; nested inside an open transaction (the main test suite, an eager Celery run)
`run()` runs once, as nothing can be retried from inside an aborted transaction.
"""

from __future__ import annotations

from collections.abc import Iterable

from django.db import connection

from .errors import LedgerMisuse

KEY_SHARE = "FOR KEY SHARE"
SHARE = "FOR SHARE"
NO_KEY_UPDATE = "FOR NO KEY UPDATE"
ACCOUNT_TABLE = "accounts_account"
_RECORDS = "_ledger_lock_paths"


def after_balances_locked() -> None:
    """Called once G1 and G3 are granted. A no-op; race tests replace it to pause a holder."""


def after_hold_locked() -> None:
    """Called once a hold row is locked. A no-op; race tests replace it to pause a holder."""


def in_transaction() -> None:
    if not connection.in_atomic_block:
        raise LedgerMisuse("The ledger engine must be used inside transaction.atomic().")


def current_path() -> tuple:
    """(transaction id, savepoint ids...) of the atomic blocks open right now."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT txid_current()")
        txid = cursor.fetchone()[0]
    return (txid, *connection.savepoint_ids)


def is_live(path: tuple) -> bool:
    """True while the block that took `path` is still open (its path is a prefix of the current one)."""
    return connection.in_atomic_block and current_path()[: len(path)] == path


def refuse_nested(path: tuple) -> None:
    """H-1: refuse when this block, or an enclosing open one, already holds a ledger lock."""
    live = [held for held in getattr(connection, _RECORDS, []) if path[: len(held)] == held]
    setattr(connection, _RECORDS, live)  # blocks that have ended are forgotten here
    if live:
        raise LedgerMisuse(
            "A ledger lock is already held in this atomic block. If this is a separate posting, run it in"
            " its "
            "own atomic() block with a savepoint (the default), not atomic(savepoint=False); otherwise pass "
            "every participant to one lock() call (plan section 5.3, L-1)."
        )


def remember(path: tuple) -> None:
    setattr(connection, _RECORDS, [*getattr(connection, _RECORDS, []), path])


def lock_accounts(modes: dict[int, str], *, skip_locked: bool) -> list[int]:
    """G1: one statement per account, in ascending id. Returns the ids locked; a missing account (or, with
    `skip_locked`, one that a conflicting lock holds) is simply absent from the result."""
    in_transaction()
    found: list[int] = []
    suffix = " SKIP LOCKED" if skip_locked else ""
    with connection.cursor() as cursor:
        for pk in sorted(modes):
            cursor.execute(f"SELECT id FROM {ACCOUNT_TABLE} WHERE id = %s {modes[pk]}{suffix}", [pk])  # noqa: S608
            found.extend(row[0] for row in cursor.fetchall())
    return found


def lock_balances(participants: Iterable[int], *, skip_locked: bool) -> bool:
    """G3: the participants' balance rows `FOR NO KEY UPDATE`, ascending. True when every row is locked.

    With `skip_locked` (the expiry job) the only statement is `SELECT ... FOR NO KEY UPDATE SKIP LOCKED`: a
    hold
    implies its balance row exists, and an `INSERT ... ON CONFLICT DO NOTHING` would wait for the transaction
    that has updated the row (review M-1). A row that is absent, or locked by someone else, is skipped and the
    function returns False.

    Otherwise it selects first, and inserts the empty row only when it is absent; two first postings for a new
    participant meet in the insert (the second waits for the first to commit, then finds the row; race 11).
    """
    in_transaction()
    with connection.cursor() as cursor:
        for pk in sorted(set(participants)):
            if skip_locked:
                cursor.execute(
                    "SELECT participant_id FROM ledger_balance WHERE participant_id = %s "
                    "FOR NO KEY UPDATE SKIP LOCKED",
                    [pk],
                )
                if cursor.fetchone() is None:
                    return False
                continue
            select = "SELECT participant_id FROM ledger_balance WHERE participant_id = %s FOR NO KEY UPDATE"
            cursor.execute(select, [pk])
            if cursor.fetchone() is not None:
                continue
            cursor.execute(
                "INSERT INTO ledger_balance (participant_id, balance, held, last_seq, updated_at) "
                "VALUES (%s, 0, 0, NULL, statement_timestamp()) ON CONFLICT (participant_id) DO NOTHING",
                [pk],
            )
            cursor.execute(select, [pk])
            if cursor.fetchone() is None:  # cannot happen: the row is ours or committed by the winner
                raise LedgerMisuse("The balance row could not be created.")
    return True


def lock_hold(hold_id: int, *, skip_locked: bool) -> bool:
    """G12: one hold row `FOR NO KEY UPDATE`. False when it is absent or (with `skip_locked`) busy."""
    in_transaction()
    suffix = " SKIP LOCKED" if skip_locked else ""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT id FROM ledger_hold WHERE id = %s FOR NO KEY UPDATE{suffix}", [hold_id])  # noqa: S608
        found = cursor.fetchone() is not None
    if found:
        after_hold_locked()
    return found
