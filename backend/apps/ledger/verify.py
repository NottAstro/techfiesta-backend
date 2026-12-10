"""Recompute the ledger from its entries and report every disagreement (4.4a plan 5.8, LG-19; AT-PAY-07).

`problems()` is the SRS section 18.2 "ledger-replay check". It trusts nothing a service wrote: the database
constraints already make a forked, gapped, negative or inconsistent history impossible (LG-4), so what remains
to check is the cache and the holds against the entries:

* each balance row equals the head entry, `SUM(balance_effect)`, `SUM(held_effect)` and the entry count, and
  `seq` runs 1..n without a gap;
* `held` equals the sum of the participant's ACTIVE holds;
* each hold's state matches its single resolution entry, and the kinds match (the database does not tie a
  settlement or release to a hold entry of the matching kind, so this is where it is proved; Lows, LG-4);
* each hold entry has exactly one hold row;
* each reversal goes the opposite way to the entry it reverses.

It runs in one snapshot (`read_snapshot`), 500 participants per batch, and returns messages that name internal
ids only (no reference, key or personal value).
"""

from __future__ import annotations

from collections.abc import Collection, Iterator

from django.db import connection

from apps.core.db.snapshot import read_snapshot

from .types import HOLD_TYPE, RELEASE_TYPE, SETTLE_TYPE, EntryType, HoldKind, HoldState

BATCH_SIZE = 500


def _batches(ids: list[int]) -> Iterator[list[int]]:
    for start in range(0, len(ids), BATCH_SIZE):
        yield ids[start : start + BATCH_SIZE]


def _all_participants(cursor) -> list[int]:
    cursor.execute(
        "SELECT participant_id FROM ledger_balance UNION SELECT participant_id FROM ledger_ledgerentry "
        "UNION SELECT participant_id FROM ledger_hold ORDER BY 1"
    )
    return [row[0] for row in cursor.fetchall()]


def problems(participant_ids: Collection[int] | None = None) -> list[str]:
    """Every way the stored ledger differs from its own entries. Empty means consistent."""
    found: list[str] = []
    with read_snapshot(), connection.cursor() as cursor:
        ids = _all_participants(cursor) if participant_ids is None else sorted(set(participant_ids))
        for batch in _batches(ids):
            found.extend(_balances(cursor, batch))
            found.extend(_holds(cursor, batch))
            found.extend(_reversals(cursor, batch))
    return found


def _balances(cursor, ids: list[int]) -> list[str]:
    out: list[str] = []
    cursor.execute(
        """
        SELECT p.id, b.participant_id IS NOT NULL, b.balance, b.held, b.last_seq,
               COALESCE(e.entries, 0), e.max_seq, COALESCE(e.sum_balance, 0), COALESCE(e.sum_held, 0),
               head.balance_after, head.held_after, COALESCE(h.active, 0)
          FROM unnest(%s::bigint[]) AS p(id)
          LEFT JOIN ledger_balance b ON b.participant_id = p.id
          LEFT JOIN (SELECT participant_id, count(*) AS entries, max(seq) AS max_seq,
                            sum(balance_effect) AS sum_balance, sum(held_effect) AS sum_held
                       FROM ledger_ledgerentry WHERE participant_id = ANY(%s) GROUP BY participant_id) e
                 ON e.participant_id = p.id
          LEFT JOIN ledger_ledgerentry head ON head.participant_id = p.id AND head.seq = e.max_seq
          LEFT JOIN (SELECT participant_id, sum(amount) AS active FROM ledger_hold
                      WHERE state = 'ACTIVE' AND participant_id = ANY(%s) GROUP BY participant_id) h
                 ON h.participant_id = p.id
        """,
        [ids, ids, ids],
    )
    for (
        pid,
        has_row,
        balance,
        held,
        last_seq,
        entries,
        max_seq,
        sum_balance,
        sum_held,
        head_balance,
        head_held,
        active,
    ) in cursor.fetchall():
        if not has_row:
            if entries:
                out.append(f"participant {pid}: {entries} entries but no balance row")
            continue
        if entries == 0:
            if (balance, held, last_seq) != (0, 0, None):
                out.append(f"participant {pid}: no entries but a non-empty balance row")
            continue
        if last_seq != max_seq or entries != max_seq:
            out.append(
                f"participant {pid}: seq is not contiguous or last_seq is not the head ({entries} entries)"
            )
        if balance != sum_balance:
            out.append(f"participant {pid}: balance {balance} differs from the sum of effects {sum_balance}")
        if held != sum_held:
            out.append(f"participant {pid}: held {held} differs from the sum of held effects {sum_held}")
        if (balance, held) != (head_balance, head_held):
            out.append(f"participant {pid}: the balance row differs from its head entry")
        if held != active:
            out.append(f"participant {pid}: held {held} differs from the active holds {active}")
    return out


def _holds(cursor, ids: list[int]) -> list[str]:
    out: list[str] = []
    cursor.execute(
        """
        SELECT h.id, h.participant_id, h.kind, h.state, he.type, re.type, h.resolution_entry_id,
               (SELECT count(*) FROM ledger_ledgerentry r
                 WHERE r.linked_entry_id = h.hold_entry_id AND r.type = ANY(%s))
          FROM ledger_hold h
          JOIN ledger_ledgerentry he ON he.id = h.hold_entry_id
          LEFT JOIN ledger_ledgerentry re ON re.id = h.resolution_entry_id
         WHERE h.participant_id = ANY(%s)
        """,
        [[*(t.value for t in SETTLE_TYPE.values()), *(t.value for t in RELEASE_TYPE.values())], ids],
    )
    for (
        hold_id,
        pid,
        kind,
        state,
        hold_type,
        resolution_type,
        resolution_id,
        resolutions,
    ) in cursor.fetchall():
        where = f"hold {hold_id} (participant {pid})"
        if kind not in {k.value for k in HoldKind} or hold_type != HOLD_TYPE[HoldKind(kind)].value:
            out.append(f"{where}: the hold entry is not a {kind} hold entry")
            continue
        kind = HoldKind(kind)
        if state == HoldState.ACTIVE.value:
            if resolution_id is not None or resolutions:
                out.append(f"{where}: ACTIVE but a resolution entry exists")
            continue
        expected = SETTLE_TYPE[kind] if state == HoldState.SETTLED.value else RELEASE_TYPE[kind]
        if resolution_type != expected.value:
            out.append(
                f"{where}: {state} but the resolution entry is {resolution_type}, not {expected.value}"
            )
        if resolutions != 1:
            out.append(f"{where}: {resolutions} resolution entries link its hold entry, not 1")
    cursor.execute(
        """
        SELECT e.id, e.participant_id FROM ledger_ledgerentry e
          LEFT JOIN ledger_hold h ON h.hold_entry_id = e.id
         WHERE e.participant_id = ANY(%s) AND e.type = ANY(%s) AND h.id IS NULL
        """,
        [ids, [EntryType.PREDICTION_HOLD.value, EntryType.REDEMPTION_HOLD.value]],
    )
    out.extend(
        f"entry {entry_id} (participant {pid}): a hold entry with no hold row" for entry_id, pid in cursor
    )
    return out


def _reversals(cursor, ids: list[int]) -> list[str]:
    cursor.execute(
        """
        SELECT r.id, r.participant_id, r.type, r.direction, t.type, t.balance_effect, r.amount, t.abs_effect
          FROM ledger_ledgerentry r JOIN ledger_ledgerentry t ON t.id = r.linked_entry_id
         WHERE r.participant_id = ANY(%s) AND r.type IN ('REVERSAL', 'TOPUP_REVERSAL')
        """,
        [ids],
    )
    out: list[str] = []
    for entry_id, pid, rtype, direction, target_type, target_effect, amount, magnitude in cursor.fetchall():
        where = f"entry {entry_id} (participant {pid})"
        if amount != magnitude:
            out.append(f"{where}: the reversal amount differs from the entry it reverses")
        if rtype == "REVERSAL":
            if target_type == "REVERSAL":
                out.append(f"{where}: a reversal of a reversal")
            wanted = "DEBIT" if target_effect > 0 else "CREDIT"
            if direction != wanted:
                out.append(f"{where}: the reversal goes the same way as the entry it reverses")
        elif target_type != "TOPUP_CREDIT":
            out.append(f"{where}: a top-up reversal of something other than a top-up credit")
    return out
