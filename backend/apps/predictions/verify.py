"""Recompute the predictions book against the ledger and report every disagreement (plan 3 "What the database
does not prove"; SD-120; review M-4). Separate from `ledger_verify`, so the ledger imports no business module.

The database proves the shape of each row and that a stake's entries belong to its participant and carry its
amounts (composite foreign keys). This proves what it cannot:

* every prediction hold has a stake (nothing holds coins for a stake that does not exist);
* every `PREDICTION_BONUS` belongs to exactly one stake, of the same participant, that is WON and whose
  hold the
  bonus links; no (participant, market) has two bonuses; every (participant, market) with a WON stake has
  exactly one, of exactly the rounded-up total (SD-120 C2);
* a resolution entry is the matching RETURN or LOSS linked to the stake's hold; a stake is WON exactly when
  its
  outcome won and LOST otherwise; a VOIDED market's stakes are all RETURNED;
* a SETTLED or VOIDED market keeps no ACTIVE stake, and a market whose resolution is declared and whose stakes
  are all resolved has completed.

One read-only snapshot; messages name internal ids only.
"""

from __future__ import annotations

from django.db import connection

from apps.core.db.snapshot import read_snapshot

from . import payout


def problems() -> list[str]:
    found: list[str] = []
    with read_snapshot(), connection.cursor() as cursor:
        found.extend(_holds_without_stakes(cursor))
        found.extend(_bonus_entries(cursor))
        found.extend(_bonus_totals(cursor))
        found.extend(_resolution_entries(cursor))
        found.extend(_markets(cursor))
    return found


def _holds_without_stakes(cursor) -> list[str]:
    cursor.execute(
        """
        SELECT h.id, h.participant_id FROM ledger_hold h
          LEFT JOIN predictions_stake s ON s.hold_entry_id = h.hold_entry_id
         WHERE h.kind = 'PREDICTION' AND s.id IS NULL
        """
    )
    return [
        f"hold {hold} (participant {pid}): a PREDICTION hold with no stake" for hold, pid in cursor.fetchall()
    ]


def _bonus_entries(cursor) -> list[str]:
    cursor.execute(
        """
        SELECT e.id, e.participant_id, e.linked_entry_id,
               (SELECT count(*) FROM predictions_stake o WHERE o.bonus_entry_id = e.id),
               s.id, s.state, s.hold_entry_id, s.participant_id
          FROM ledger_ledgerentry e
          LEFT JOIN predictions_stake s ON s.bonus_entry_id = e.id
         WHERE e.type = 'PREDICTION_BONUS'
        """
    )
    out: list[str] = []
    for entry, pid, linked, owners, stake, state, stake_hold, stake_owner in cursor.fetchall():
        where = f"entry {entry} (participant {pid})"
        if owners != 1:
            out.append(f"{where}: a prediction bonus that belongs to {owners} stakes, not 1")
            continue
        if state != "WON":
            out.append(f"stake {stake}: carries a bonus but is {state}, not WON")
        if stake_hold != linked or stake_owner != pid:
            out.append(
                f"stake {stake}: its bonus does not link its own hold or belongs to another participant"
            )
    return out


def _bonus_totals(cursor) -> list[str]:
    cursor.execute(
        """
        SELECT s.participant_id, s.market_id,
               count(*) FILTER (WHERE s.state = 'WON'),
               count(*) FILTER (WHERE s.bonus_entry_id IS NOT NULL),
               sum(s.amount) FILTER (WHERE s.state = 'WON'),
               min(s.bonus_rate_x100) FILTER (WHERE s.state = 'WON'),
               max(s.bonus_rate_x100) FILTER (WHERE s.state = 'WON'),
               max(s.bonus_amount)
          FROM predictions_stake s
         GROUP BY s.participant_id, s.market_id
        HAVING count(*) FILTER (WHERE s.state = 'WON') > 0
            OR count(*) FILTER (WHERE s.bonus_entry_id IS NOT NULL) > 0
        """
    )
    out: list[str] = []
    for pid, market, won, bonuses, total, low, high, bonus in cursor.fetchall():
        where = f"market {market} (participant {pid})"
        if bonuses > 1:
            out.append(f"{where}: {bonuses} bonuses, not 1")
        elif won and bonuses == 0:
            out.append(f"{where}: a winning stake and no bonus")
        elif not won:
            out.append(f"{where}: a bonus and no winning stake")
        elif low != high:
            out.append(f"{where}: winning stakes carry different rates")
        elif bonus != payout.bonus_for(int(total), low):
            out.append(f"{where}: the bonus {bonus} is not the rounded-up {total} at rate {low}")
    return out


def _resolution_entries(cursor) -> list[str]:
    cursor.execute(
        """
        SELECT s.id, s.state, s.outcome_id, s.hold_entry_id, re.type, re.linked_entry_id,
               m.resolution, m.winning_outcome_id
          FROM predictions_stake s
          JOIN predictions_market m ON m.id = s.market_id
          LEFT JOIN ledger_ledgerentry re ON re.id = s.resolution_entry_id
         WHERE s.state <> 'ACTIVE'
        """
    )
    out: list[str] = []
    for stake, state, outcome, hold_entry, entry_type, linked, resolution, winner in cursor.fetchall():
        where = f"stake {stake}"
        wanted = "PREDICTION_LOSS" if state == "LOST" else "PREDICTION_RETURN"
        if entry_type != wanted or linked != hold_entry:
            out.append(
                f"{where}: {state} but its resolution entry is {entry_type}, or not linked to its hold"
            )
        if resolution == "VOID" and state != "RETURNED":
            out.append(f"{where}: {state} on a voided market, not RETURNED")
        elif resolution == "OUTCOME" and state != ("WON" if outcome == winner else "LOST"):
            out.append(f"{where}: {state} does not follow the winning outcome")
        elif resolution is None:
            out.append(f"{where}: {state} on a market with no declared resolution")
    return out


def _markets(cursor) -> list[str]:
    cursor.execute(
        """
        SELECT m.id, m.state, m.resolution IS NOT NULL,
               (SELECT count(*) FROM predictions_stake s WHERE s.market_id = m.id AND s.state = 'ACTIVE')
          FROM predictions_market m
         WHERE m.state IN ('SETTLED', 'VOIDED', 'CLOSED')
        """
    )
    out: list[str] = []
    for market, state, declared, active in cursor.fetchall():
        if state in ("SETTLED", "VOIDED") and active:
            out.append(f"market {market}: {state} but {active} stakes are still ACTIVE")
        if state == "CLOSED" and declared and not active:
            out.append(f"market {market}: every stake is resolved but the market has not completed")
    return out
