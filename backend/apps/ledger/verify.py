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
* each reversal goes the opposite way to the entry it reverses;
* 4.4b (AJ-20, review M-2, M-3): each APPLIED adjustment request has exactly one entry under its
  source, of its type, amount and (for an ADJUSTMENT) direction and link; each APPLIED reversal request's
  entry is a REVERSAL of its target; no other request has an entry under its source; and each request's
  `threshold_seen` equals the threshold in the `after` snapshot of its `settings_version` history row (a
  missing key reads as null). With `strict_corrections` (the `ledger_verify` command), also the converse:
  every MANUAL_CREDIT, MANUAL_DEBIT, ADJUSTMENT and REVERSAL entry is the applied entry of exactly one
  APPLIED request, so a correction posted by any path that skips the approval workflow is found (FR-RBAC-5,
  FR-LDG-17).
* 4.11b (ED-12): each release, stock return or bonus from a hold that a sweep marked has exactly one linked
  EXPIRY of the right size; each linked EXPIRY follows such an entry.
* 4.10 (PR-14, review M-4): each PREDICTION_BONUS links a PREDICTION_HOLD entry of the same participant whose
  hold is RELEASED, and at most one bonus links a hold entry. That a bonus belongs to a market that has a
  winning stake is `predictions_verify`'s converse check; the ledger knows no business module.

It runs in one snapshot (`read_snapshot`), 500 participants per batch, and returns messages that name internal
ids only (no reference, key or personal value).
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator

from django.db import connection

from apps.core.db.snapshot import read_snapshot

from .types import (
    HOLD_TYPE,
    RELEASE_TYPE,
    SETTLE_TYPE,
    AdjustmentKind,
    EntryType,
    HoldKind,
    HoldState,
    RequestState,
)

BATCH_SIZE = 500


def _batches(ids: list[int]) -> Iterator[list[int]]:
    for start in range(0, len(ids), BATCH_SIZE):
        yield ids[start : start + BATCH_SIZE]


def _all_participants(cursor) -> list[int]:
    cursor.execute(
        "SELECT participant_id FROM ledger_balance UNION SELECT participant_id FROM ledger_ledgerentry "
        "UNION SELECT participant_id FROM ledger_hold "
        "UNION SELECT participant_id FROM ledger_adjustmentrequest "
        "UNION SELECT participant_id FROM ledger_reversalrequest ORDER BY 1"
    )
    return [row[0] for row in cursor.fetchall()]


def problems(
    participant_ids: Collection[int] | None = None, *, strict_corrections: bool = False
) -> list[str]:
    """Every way the stored ledger differs from its own entries. Empty means consistent.

    `strict_corrections` adds the converse check of review M-3 (see the module docstring). The engine's own
    tests post correction entries directly, with no request row, so the library default leaves it off; the
    `ledger_verify` command, the operator's check, turns it on."""
    found: list[str] = []
    with read_snapshot(), connection.cursor() as cursor:
        ids = _all_participants(cursor) if participant_ids is None else sorted(set(participant_ids))
        for batch in _batches(ids):
            found.extend(_balances(cursor, batch))
            found.extend(_holds(cursor, batch))
            found.extend(_reversals(cursor, batch))
            found.extend(_bonuses(cursor, batch))
            found.extend(_linked_expiries(cursor, batch))
            found.extend(_adjustment_requests(cursor, batch))
            found.extend(_reversal_requests(cursor, batch))
            if strict_corrections:
                found.extend(_unrequested_corrections(cursor, batch))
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


def _bonuses(cursor, ids: list[int]) -> list[str]:
    """4.10 PR-14: a PREDICTION_BONUS follows the release of its own participant's PREDICTION hold, once."""
    cursor.execute(
        """
        SELECT b.id, b.participant_id, he.type, he.participant_id, h.state,
               (SELECT count(*) FROM ledger_ledgerentry o
                 WHERE o.linked_entry_id = b.linked_entry_id AND o.type = 'PREDICTION_BONUS')
          FROM ledger_ledgerentry b
          LEFT JOIN ledger_ledgerentry he ON he.id = b.linked_entry_id
          LEFT JOIN ledger_hold h ON h.hold_entry_id = he.id
         WHERE b.participant_id = ANY(%s) AND b.type = 'PREDICTION_BONUS'
        """,
        [ids],
    )
    out: list[str] = []
    for entry_id, pid, linked_type, linked_owner, hold_state, bonuses in cursor.fetchall():
        where = f"entry {entry_id} (participant {pid})"
        if linked_type != EntryType.PREDICTION_HOLD.value:
            out.append(f"{where}: a prediction bonus that does not link a PREDICTION_HOLD entry")
            continue
        if linked_owner != pid:
            out.append(f"{where}: a prediction bonus linked to another participant's hold")
        if hold_state != HoldState.RELEASED.value:
            out.append(f"{where}: a prediction bonus whose hold is {hold_state}, not RELEASED")
        if bonuses != 1:
            out.append(f"{where}: {bonuses} prediction bonuses link its hold entry, not 1")
    return out


def _linked_expiries(cursor, ids: list[int]) -> list[str]:
    """4.11b (ED-12, H-1, L-1, L-6): the expiry rules, checked from the stored entries.

    * A release, stock return or bonus is DUE a linked EXPIRY when one of its holds (a bonus: any
    hold released
      under its correlation id, L-6) has a mark whose run is not SUPERSEDED and, for a GLOBAL run, whose
      timestamp is not before the `coin_expiry_at` that was in force (the `after` snapshot of the entry's own
      settings version, H-1). The EXPIRY is exactly min(amount, available right after the entry), or none when
      that is 0. A mark of a SUPERSEDED run may have been counted when the entry was posted (the run was
      superseded afterwards), so then one linked EXPIRY is permitted but not required.
    * Every linked EXPIRY follows such an entry of the same participant (source `after`, the entry's id).
    * Each mark was written inside its hold's life (L-1).
    * Each unlinked EXPIRY names an existing run by `expiry_run` and its participant was in the
    run's scope; and
      every hold active at that entry has a mark by that run (L-1).
    Staff corrections are never re-expired, so they are not looked at."""
    due_types = [
        EntryType.PREDICTION_RETURN.value,
        EntryType.REDEMPTION_RETURN.value,
        EntryType.PREDICTION_BONUS.value,
    ]
    cursor.execute(
        """
        SELECT r.id, r.participant_id, r.amount, r.balance_after - r.held_after,
               (SELECT count(*) FROM ledger_ledgerentry x
                 WHERE x.linked_entry_id = r.id AND x.type = 'EXPIRY'),
               (SELECT max(x.amount) FROM ledger_ledgerentry x
                 WHERE x.linked_entry_id = r.id AND x.type = 'EXPIRY'),
               EXISTS (SELECT 1 FROM ledger_holdexpirymark m JOIN ledger_expiryrun u ON u.id = m.run_id
                        WHERE m.hold_id = ANY(hs.hold_ids)
                          AND u.state <> 'SUPERSEDED'
                          AND (u.kind = 'COHORT'
                               OR (hist.cx IS NOT NULL AND u.expiry_at >= hist.cx))),
               EXISTS (SELECT 1 FROM ledger_holdexpirymark m WHERE m.hold_id = ANY(hs.hold_ids))
          FROM ledger_ledgerentry r
          JOIN ledger_hold h ON h.hold_entry_id = r.linked_entry_id
          CROSS JOIN LATERAL (
               SELECT CASE WHEN r.type = 'PREDICTION_BONUS' THEN
                  array_cat(ARRAY[h.id], COALESCE((
                     SELECT array_agg(h2.id) FROM ledger_hold h2
                       JOIN ledger_ledgerentry re ON re.id = h2.resolution_entry_id
                      WHERE h2.participant_id = r.participant_id AND h2.kind = 'PREDICTION'
                        AND re.correlation_id = r.correlation_id), ARRAY[]::bigint[]))
                  ELSE ARRAY[h.id] END AS hold_ids) hs
          CROSS JOIN LATERAL (
               SELECT (SELECT (p.after ->> 'coin_expiry_at')::timestamptz
                         FROM festival_platformsettingshistory p
                         WHERE p.version = r.settings_version) AS cx) hist
         WHERE r.participant_id = ANY(%s) AND r.type = ANY(%s)
        """,
        [ids, due_types],
    )
    out: list[str] = []
    for entry_id, pid, amount, available, expiries, expired, required, permitted in cursor.fetchall():
        where = f"entry {entry_id} (participant {pid})"
        expected = min(amount, max(available, 0))
        if expiries > 1:
            out.append(f"{where}: {expiries} linked expiries after one release, not at most 1")
        elif required:
            wanted = 1 if expected > 0 else 0
            if expiries != wanted:
                out.append(
                    f"{where}: {expiries} linked expiries after a release from a swept hold, not {wanted}"
                )
        elif expiries == 1 and not permitted:
            out.append(f"{where}: a linked expiry after a release from a hold no sweep marked")
        if expiries == 1 and expired != expected:
            out.append(f"{where}: its linked expiry is {expired} coins, not {expected}")
    cursor.execute(
        """
        SELECT x.id, x.participant_id, x.source_type, x.source_id, r.id, r.participant_id, r.type
          FROM ledger_ledgerentry x
          LEFT JOIN ledger_ledgerentry r ON r.id = x.linked_entry_id
         WHERE x.participant_id = ANY(%s) AND x.type = 'EXPIRY' AND x.linked_entry_id IS NOT NULL
        """,
        [ids],
    )
    for entry_id, pid, source_type, source_id, linked_id, linked_owner, linked_type in cursor.fetchall():
        where = f"entry {entry_id} (participant {pid})"
        if source_type != "after" or source_id != str(linked_id):
            out.append(f"{where}: a linked expiry whose source is not the entry it follows")
        if linked_owner != pid:
            out.append(f"{where}: a linked expiry of another participant's entry")
        if linked_type not in due_types:
            out.append(f"{where}: a linked expiry that does not follow a release or a bonus")
    cursor.execute(
        """
        SELECT m.id, h.participant_id FROM ledger_holdexpirymark m JOIN ledger_hold h ON h.id = m.hold_id
          WHERE h.participant_id = ANY(%s)
            AND (m.created_at < h.created_at OR (h.resolved_at IS NOT NULL AND m.created_at > h.resolved_at))
        """,
        [ids],
    )
    out.extend(
        f"mark {mark_id} (participant {pid}): written outside its hold's life"
        for mark_id, pid in cursor.fetchall()
    )
    cursor.execute(
        """
        SELECT x.id, x.participant_id, x.source_type, u.id, u.kind,
               a.participant_type, a.campus_id, c.participant_type, c.campus_id
          FROM ledger_ledgerentry x
          LEFT JOIN ledger_expiryrun u ON x.source_type = 'expiry_run' AND u.ref = x.source_id
          LEFT JOIN ledger_expirycohort c ON c.id = u.cohort_id
          JOIN accounts_account a ON a.id = x.participant_id
         WHERE x.participant_id = ANY(%s) AND x.type = 'EXPIRY' AND x.linked_entry_id IS NULL
        """,
        [ids],
    )
    for (
        entry_id,
        pid,
        source_type,
        run_id,
        kind,
        ptype,
        campus,
        c_type,
        c_campus,
    ) in cursor.fetchall():
        where = f"entry {entry_id} (participant {pid})"
        if source_type != "expiry_run" or run_id is None:
            out.append(f"{where}: an expiry that names no expiry run")
        elif kind == "COHORT" and (
            (c_type is not None and ptype != c_type) or (c_campus is not None and campus != c_campus)
        ):
            out.append(f"{where}: an expiry of a participant outside its run's cohort")
    cursor.execute(
        """
        SELECT x.id, x.participant_id, h.id
          FROM ledger_ledgerentry x
          JOIN ledger_expiryrun u ON x.source_type = 'expiry_run' AND u.ref = x.source_id
          JOIN ledger_hold h ON h.participant_id = x.participant_id
          JOIN ledger_ledgerentry he ON he.id = h.hold_entry_id
          LEFT JOIN ledger_ledgerentry re ON re.id = h.resolution_entry_id
         WHERE x.participant_id = ANY(%s) AND x.type = 'EXPIRY' AND x.linked_entry_id IS NULL
           AND he.seq < x.seq AND (re.id IS NULL OR re.seq > x.seq)
           AND NOT EXISTS (SELECT 1 FROM ledger_holdexpirymark m WHERE m.hold_id = h.id AND m.run_id = u.id)
        """,
        [ids],
    )
    out.extend(
        f"entry {entry_id} (participant {pid}): hold {hold_id} was active at this expiry but has no mark"
        for entry_id, pid, hold_id in cursor.fetchall()
    )
    return out


THRESHOLD_KEY = "manual_adjustment_approval_threshold"
SOURCE_TYPE = "coin_adjustment"  # corrections.SOURCE_TYPE; not imported, so `verify` trusts no workflow code
CORRECTION_TYPES = (
    EntryType.MANUAL_CREDIT.value,
    EntryType.MANUAL_DEBIT.value,
    EntryType.ADJUSTMENT.value,
    EntryType.REVERSAL.value,
    EntryType.TOPUP_REVERSAL.value,
)


def _adjustment_requests(cursor, ids: list[int]) -> list[str]:
    """AJ-20 and review M-2 for the adjustment table."""
    cursor.execute(
        """
        SELECT r.id, r.participant_id, r.ref, r.kind, r.direction, r.amount, r.state, r.linked_entry_id,
               r.applied_entry_id, r.threshold_seen, h.version IS NOT NULL, h.after -> %s::text,
               (SELECT count(*) FROM ledger_ledgerentry e
                 WHERE e.source_type = %s AND e.source_id = r.ref),
               a.type, a.direction, a.amount, a.linked_entry_id, a.source_type, a.source_id,
               r.approval_required, r.requested_by_id, r.decided_by_id, a.actor_id
          FROM ledger_adjustmentrequest r
          LEFT JOIN festival_platformsettingshistory h ON h.version = r.settings_version
          LEFT JOIN ledger_ledgerentry a ON a.id = r.applied_entry_id
         WHERE r.participant_id = ANY(%s)
        """,
        [THRESHOLD_KEY, SOURCE_TYPE, ids],
    )
    out: list[str] = []
    for (
        rid,
        pid,
        ref,
        kind,
        direction,
        amount,
        state,
        linked,
        applied,
        seen,
        has_history,
        snapshot,
        under_source,
        a_type,
        a_direction,
        a_amount,
        a_linked,
        a_source_type,
        a_source_id,
        needed_approval,
        requester,
        decider,
        a_actor,
    ) in cursor.fetchall():
        where = f"adjustment request {rid} (participant {pid})"
        # Django loads jsonb as text (its JSONField decodes it), so decode the snapshot value here.
        snapshot = json.loads(snapshot) if isinstance(snapshot, str) else snapshot
        out.extend(_threshold_problems(where, seen, has_history, snapshot))
        if state != RequestState.APPLIED.value:
            if under_source:
                out.append(f"{where}: {state} but {under_source} entries exist under its source")
            continue
        if under_source != 1:
            out.append(f"{where}: APPLIED but {under_source} entries exist under its source, not 1")
        if applied is None or a_type is None:
            out.append(f"{where}: APPLIED with no applied entry")
            continue
        if a_type != kind:
            out.append(f"{where}: the applied entry is {a_type}, not {kind}")
        if (a_source_type, a_source_id) != (SOURCE_TYPE, ref):
            out.append(f"{where}: the applied entry does not name the request as its source")
        if a_amount != amount:
            out.append(f"{where}: the applied entry's amount differs from the request's")
        out.extend(_actor_problems(where, needed_approval, requester, decider, a_actor))
        if kind == AdjustmentKind.ADJUSTMENT.value:
            if a_direction != direction or a_linked != linked:
                out.append(f"{where}: the applied entry's direction or link differs from the request's")
        elif a_linked is not None or direction is not None or linked is not None:
            out.append(f"{where}: a manual credit or debit carries a direction or a link")
    return out


def _actor_problems(where: str, needed_approval: bool, requester, decider, entry_actor) -> list[str]:
    """AJ-9: the entry's actor is the staff member whose authority wrote it: the approving Admin for an
    approved request, the requester for one applied at once."""
    wanted = decider if needed_approval else requester
    if entry_actor != wanted:
        return [f"{where}: the applied entry's actor is not the staff member who held the authority (AJ-9)"]
    return []


def _threshold_problems(where: str, seen, has_history: bool, snapshot) -> list[str]:
    """Review M-2: `threshold_seen` must be the threshold of the settings version the request is stamped with.
    The CHECK only proves that the stored fields agree with each other; this proves they agree with the
    configuration that was in force. A missing key, or a JSON null, reads as null (unset)."""
    if not has_history:
        return [f"{where}: its settings version has no history row"]
    if snapshot is not None and (isinstance(snapshot, bool) or not isinstance(snapshot, int)):
        return [f"{where}: the settings snapshot holds a threshold that is not a whole number"]
    if snapshot != seen:
        return [f"{where}: threshold_seen differs from the threshold in its settings version"]
    return []


def _reversal_requests(cursor, ids: list[int]) -> list[str]:
    """AJ-20 for the reversal table: an APPLIED request's entry is a REVERSAL (or TOPUP_REVERSAL for a
    TOPUP_CREDIT) linked to its target."""
    cursor.execute(
        """
        SELECT r.id, r.participant_id, r.state, r.target_entry_id, r.applied_entry_id, a.type,
               a.linked_entry_id, r.approval_required, r.requested_by_id, r.decided_by_id, a.actor_id,
               t.type
          FROM ledger_reversalrequest r
          LEFT JOIN ledger_ledgerentry a ON a.id = r.applied_entry_id
          LEFT JOIN ledger_ledgerentry t ON t.id = r.target_entry_id
         WHERE r.participant_id = ANY(%s)
        """,
        [ids],
    )
    out: list[str] = []
    for (
        rid,
        pid,
        state,
        target,
        applied,
        a_type,
        a_linked,
        needed_approval,
        requester,
        decider,
        a_actor,
        t_type,
    ) in cursor.fetchall():
        where = f"reversal request {rid} (participant {pid})"
        if state != RequestState.APPLIED.value:
            if applied is not None:
                out.append(f"{where}: {state} but it names an applied entry")
            continue
        expected_type = (
            EntryType.TOPUP_REVERSAL.value
            if t_type == EntryType.TOPUP_CREDIT.value
            else EntryType.REVERSAL.value
        )
        if applied is None or a_type is None:
            out.append(f"{where}: APPLIED with no applied entry")
        elif a_type != expected_type or a_linked != target:
            out.append(f"{where}: the applied entry is not a reversal of its target")
        else:
            out.extend(_actor_problems(where, needed_approval, requester, decider, a_actor))
    return out


def _unrequested_corrections(cursor, ids: list[int]) -> list[str]:
    """The converse (review M-3): each correction entry belongs to exactly one APPLIED request."""
    cursor.execute(
        """
        SELECT e.id, e.participant_id, e.type,
               (SELECT count(*) FROM ledger_adjustmentrequest r
                 WHERE r.applied_entry_id = e.id AND r.state = 'APPLIED')
             + (SELECT count(*) FROM ledger_reversalrequest r
                 WHERE r.applied_entry_id = e.id AND r.state = 'APPLIED')
          FROM ledger_ledgerentry e
         WHERE e.participant_id = ANY(%s) AND e.type = ANY(%s)
        """,
        [ids, list(CORRECTION_TYPES)],
    )
    return [
        f"entry {entry_id} (participant {pid}): a {entry_type} that is the applied entry of {count} "
        "APPLIED requests, not 1"
        for entry_id, pid, entry_type, count in cursor.fetchall()
        if count != 1
    ]
