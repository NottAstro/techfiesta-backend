# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The shortfall report (FR-ANL-19, FR-LDG-18 "surfaced in reconciliation").

A reversal (REVERSAL or TOPUP_REVERSAL) that could not take the whole amount back, because the participant had
spent some, is clamped at the balance and records the unrecovered part as its `shortfall` (FR-LDG-14,
FR-TOP-16). This lists every such entry with the reversed entry's reference and the participant's Unique User
ID. The read uses `ledger_entry_shortfall_idx (created_at, id) WHERE shortfall > 0`, so it never scans the whole
ledger. The subject key is `SHORTFALL:<TX-ref>` (RC-3)."""

from __future__ import annotations

from django.db import connection

from .types import PAGE_SIZE

_COLUMNS = (
    "e.id, e.ref, e.type, e.amount, e.shortfall, e.created_at, e.reverses_id, rev.ref AS reversed_ref, "
    "a.unique_user_id"
)
_FROM = (
    "FROM ledger_ledgerentry e JOIN accounts_account a ON a.id = e.participant_id "
    "LEFT JOIN ledger_ledgerentry rev ON rev.id = e.reverses_id"
)


def _row(row) -> dict:
    _id, ref, kind, amount, shortfall, created_at, _reverses, reversed_ref, uid = row
    return {
        "entry": ref,
        "type": kind,
        "participant": uid,
        "amount": amount,
        "shortfall": shortfall,
        "reversed_entry": reversed_ref,
        "created_at": created_at.isoformat(),
        "subject_key": f"SHORTFALL:{ref}",
    }


def page(*, after: str | None = None, limit: int = PAGE_SIZE) -> tuple[list[dict], str | None]:
    """A keyset page in (created_at, id) order. `after` is the `entry` reference of the last row seen; the
    next cursor is returned when more remain."""
    params: list = []
    where = "WHERE e.shortfall > 0"
    with connection.cursor() as cursor:
        if after:
            cursor.execute("SELECT created_at, id FROM ledger_ledgerentry WHERE ref = %s", [after])
            anchor = cursor.fetchone()
            if anchor is None:
                return [], None
            where += " AND (e.created_at, e.id) > (%s, %s)"
            params += [anchor[0], anchor[1]]
        cursor.execute(
            f"SELECT {_COLUMNS} {_FROM} {where} ORDER BY e.created_at, e.id LIMIT %s",  # noqa: S608
            [*params, limit + 1],
        )
        rows = cursor.fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    return [_row(r) for r in rows], (rows[-1][1] if more else None)


def all_refs() -> list[str]:
    """Every entry reference with a shortfall (the checks and the report), oldest first."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT ref FROM ledger_ledgerentry WHERE shortfall > 0 ORDER BY created_at, id")
        return [row[0] for row in cursor.fetchall()]


def total() -> tuple[int, int]:
    """(entries, coins) of the unrecovered amount."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*), coalesce(sum(shortfall), 0) FROM ledger_ledgerentry WHERE shortfall > 0"
        )
        count, coins = cursor.fetchone()
        return count, int(coins)
