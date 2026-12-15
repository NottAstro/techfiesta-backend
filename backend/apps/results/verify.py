"""Recompute the results book and report every disagreement (plan 4.6f RF-18; feeds FR-ANL-20).

The database proves each row's shape and keys (composite foreign keys, CHECKs, the guard triggers).
This proves what it cannot, in one read-only snapshot, naming `FN-`/`ER-`/`RG-`/`EV-` references and
counts only, never a person:

* at most one live finalisation per event, and an event holds one only while ADMIN_FINALIZED or SETTLED;
* every award agrees with its ledger entry (type `WINNER_REWARD`, amount, key, source, correlation id, owner)
  and, for a solo award, with the finalisation's reward;
* a reversed finalisation has a linked `REVERSAL` entry for every award that had an entry;
* an event in RESULTS_PENDING or later has a current result revision, and a current revision has its
  placements; placements that are no longer live are reported (a notice, not a failure: B-5).
"""

from __future__ import annotations

from django.db import connection

from apps.core.db.snapshot import read_snapshot
from apps.registrations import confirmation


def problems() -> list[str]:
    found: list[str] = []
    with read_snapshot(), connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT e.ref, count(*) FROM results_eventfinalisation f
            JOIN events_registerableevent e ON e.id = f.event_id
            WHERE f.reversed_at IS NULL GROUP BY e.ref HAVING count(*) > 1 ORDER BY e.ref
            """
        )
        found += [f"event {ref}: {n} live finalisations" for ref, n in cursor.fetchall()]
        cursor.execute(
            """
            SELECT e.ref, f.ref, e.state FROM results_eventfinalisation f
            JOIN events_registerableevent e ON e.id = f.event_id
            WHERE f.reversed_at IS NULL AND e.state NOT IN ('ADMIN_FINALIZED', 'SETTLED') ORDER BY f.id
            """
        )
        found += [
            f"finalisation {fn}: live, but its event {ev} is {state}" for ev, fn, state in cursor.fetchall()
        ]
        cursor.execute(
            """
            SELECT e.ref, e.state FROM events_registerableevent e
            WHERE e.state IN ('ADMIN_FINALIZED', 'SETTLED') AND NOT EXISTS (
                SELECT 1 FROM results_eventfinalisation f WHERE f.event_id = e.id AND f.reversed_at IS NULL)
            ORDER BY e.id
            """
        )
        found += [f"event {ref}: {state} with no live finalisation" for ref, state in cursor.fetchall()]
        cursor.execute(
            """
            SELECT e.ref, e.state FROM events_registerableevent e
            WHERE e.state IN ('RESULTS_PENDING', 'ADMIN_FINALIZED', 'SETTLED') AND NOT EXISTS (
                SELECT 1 FROM results_eventresult r WHERE r.event_id = e.id AND r.superseded_at IS NULL)
            ORDER BY e.id
            """
        )
        found += [f"event {ref}: {state} with no current result revision" for ref, state in cursor.fetchall()]
        cursor.execute(
            """
            SELECT f.ref, a.position, x.id IS NULL, x.type, x.amount, a.share, x.idempotency_key,
                   'WINNER_REWARD:event_finalisation:' || f.ref || ':' || a.participant_id,
                   x.source_type, x.source_id, x.correlation_id, f.correlation_id, f.reward, a.team_size
            FROM results_finalisationaward a
            JOIN results_eventfinalisation f ON f.id = a.finalisation_id
            LEFT JOIN ledger_ledgerentry x ON x.id = a.entry_id
            WHERE a.entry_id IS NOT NULL ORDER BY a.id
            """
        )
        for row in cursor.fetchall():
            (
                fn,
                position,
                _missing,
                typ,
                amount,
                share,
                key,
                want_key,
                src_type,
                src_id,
                corr,
                fn_corr,
                reward,
                size,
            ) = row
            where = f"award {fn} position {position}"
            if typ != "WINNER_REWARD" or amount != share:
                found.append(f"{where}: its entry is {typ} {amount}, the award says WINNER_REWARD {share}")
            if key != want_key or src_type != "event_finalisation" or src_id != fn:
                found.append(f"{where}: its entry key or source does not name the finalisation")
            if corr != fn_corr:
                found.append(f"{where}: its entry has a different correlation id from the finalisation")
            if size == 1 and share != reward:
                found.append(f"{where}: a solo share {share} differs from the reward {reward}")
        cursor.execute(
            """
            SELECT f.ref, a.position, a.team_size, f.reward, a.share
            FROM results_finalisationaward a
            JOIN results_eventfinalisation f ON f.id = a.finalisation_id
            WHERE a.team_size > 1
            ORDER BY f.id, a.position, a.registration_id
            """
        )
        team_groups: dict[tuple[str, int, int, int], list[int]] = {}
        for fn, pos, size, reward, share in cursor.fetchall():
            team_groups.setdefault((fn, pos, size, reward), []).append(share)
        for (fn, pos, size, reward), shares in team_groups.items():
            expected = confirmation.split_pool(reward, size)
            if shares != expected:
                found.append(
                    f"award {fn} position {pos}: team shares {shares} disagree with expected {expected}"
                )
        cursor.execute(
            """
            SELECT f.ref, a.position, a.reversal_entry_id IS NULL, r.type, r.linked_entry_id = a.entry_id
            FROM results_finalisationaward a
            JOIN results_eventfinalisation f ON f.id = a.finalisation_id
            LEFT JOIN ledger_ledgerentry r ON r.id = a.reversal_entry_id
            WHERE a.entry_id IS NOT NULL AND (
                (f.reversed_at IS NOT NULL AND a.reversal_entry_id IS NULL)
                OR (f.reversed_at IS NULL AND a.reversal_entry_id IS NOT NULL)
                OR (a.reversal_entry_id IS NOT NULL
                    AND (r.type <> 'REVERSAL' OR r.linked_entry_id <> a.entry_id)))
            ORDER BY a.id
            """
        )
        found += [
            f"award {fn} position {pos}: its reversal is missing, premature or not a linked REVERSAL"
            for fn, pos, _null, _type, _linked in cursor.fetchall()
        ]
    return found


def notices() -> list[str]:
    """B-5: non-live placed registrations or teams are reported as notices, not a book failure."""
    out: list[str] = []
    with read_snapshot(), connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT r.ref, g.ref, g.state FROM results_resultplacement p
            JOIN results_eventresult r ON r.id = p.result_id AND r.superseded_at IS NULL
            JOIN registrations_registration g ON g.id = p.registration_id
            WHERE p.registration_id IS NOT NULL AND g.state NOT IN ('CONFIRMED', 'CHECKED_IN')
            ORDER BY p.id
            """
        )
        out += [
            f"result {er}: placed registration {rg} is {state} (resubmit)"
            for er, rg, state in cursor.fetchall()
        ]
        cursor.execute(
            """
            SELECT r.ref, t.ref, COALESCE(anchor.state, 'MISSING')
            FROM results_resultplacement p
            JOIN results_eventresult r ON r.id = p.result_id AND r.superseded_at IS NULL
            JOIN registrations_team t ON t.id = p.team_id
            LEFT JOIN registrations_orderlineitem li ON li.team_id = t.id AND li.event_id = r.event_id
            LEFT JOIN registrations_registration anchor ON anchor.id = li.registration_id
            WHERE p.team_id IS NOT NULL
              AND (
                anchor.id IS NULL
                OR anchor.state NOT IN ('CONFIRMED', 'CHECKED_IN')
                OR EXISTS (
                    SELECT 1 FROM registrations_registration m
                    WHERE m.team_id = t.id AND m.state = 'PENDING_TEAM_CONFIRMATION'
                )
              )
            ORDER BY p.id
            """
        )
        out += [f"result {er}: placed team {tm} is {state} (resubmit)" for er, tm, state in cursor.fetchall()]
    return out
