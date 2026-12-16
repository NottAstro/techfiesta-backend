"""Proctor and reviewer oversight (FR-ANL-9, 10; FR-AUD-6; AT-AUD-05; plan B-1).

One grouped statement. Per STAFF account, in the window:
* started: attempts they started (the operator). A self-operated attempt (the participant's own Mystery
  submission) is nobody's; a Mystery attempt a staff member operates counts;
* decided: attempts they approved, rejected or disqualified on review; approved: the APPROVE ones. Forced
  settlements and direct Mystery verifications are not review choices and are in neither;
* verified: Mystery completions they verified and approved in one step (`MYSTERY_VERIFIED`);
* flagged: attempts they flagged;
* handled: the distinct attempts in any of the above, or escalated or force-settled by them.
flag rate = flagged / handled; approval rate = approved / decided (None where the denominator is 0).

A participant is the operator of their own self-service Mystery attempt: participants are excluded here, so
no participant can appear by name in a staff report.

Outliers (B-1): peers are only the accounts that do the thing the rate measures, at least `minimum` times:
for the flag rate, attempts they started or flagged (a pure reviewer is not a Proctor peer); for the approval
rate, attempts they decided. Among those peers, a
rate outside median +/- 2 x MAD, or, when MAD is 0, differing from the median by more than 15 percentage
points. With fewer than three peers no rate can exceed 2 x MAD, so a tiny group flags nobody by that rule.
"""

from __future__ import annotations

from statistics import median
from typing import Any

from . import common
from .common import Window, percent

MINIMUM_VOLUME = 20
MAD_MULTIPLE = 2.0
FLAT_DEVIATION = 0.15
MAX_ROWS = 200
METRICS = (  # rate, numerator, denominator, the count that makes an account a peer
    ("flag_rate", "flagged", "handled", "proctored"),
    ("approval_rate", "approved", "decided", "decided"),
)


def rows(window: Window) -> list[dict[str, Any]]:
    start, end = window.start, window.end
    found = common.fetch(
        """
        SELECT x.actor, acc.full_name, acc.role,
               count(DISTINCT x.attempt),
               count(DISTINCT x.attempt) FILTER (WHERE x.kind = 'STARTED'),
               count(DISTINCT x.attempt) FILTER (WHERE x.kind IN ('APPROVE', 'REJECT', 'DISQUALIFY')),
               count(DISTINCT x.attempt) FILTER (WHERE x.kind = 'APPROVE'),
               count(DISTINCT x.attempt) FILTER (WHERE x.kind = 'FLAGGED'),
               count(DISTINCT x.attempt) FILTER (WHERE x.kind IN ('STARTED', 'FLAGGED')),
               count(DISTINCT x.attempt) FILTER (WHERE x.kind = 'VERIFIED')
        FROM (
            SELECT operator_id AS actor, id AS attempt, 'STARTED' AS kind FROM sidequest_attempt
            WHERE operator_id <> participant_id AND started_at >= %s AND started_at < %s
            UNION ALL
            SELECT reviewer_id, attempt_id,
                   CASE WHEN forced THEN 'FORCED'
                        WHEN reason_code = 'MYSTERY_VERIFIED' THEN 'VERIFIED'
                        ELSE decision END
            FROM sidequest_reviewdecision
            WHERE decided_at >= %s AND decided_at < %s
            UNION ALL
            SELECT raised_by_id, attempt_id, 'FLAGGED' FROM sidequest_proctorflag
            WHERE created_at >= %s AND created_at < %s
        ) x
        JOIN accounts_account acc ON acc.id = x.actor AND acc.role <> 'PARTICIPANT'
        GROUP BY x.actor, acc.full_name, acc.role
        ORDER BY x.actor
        """,
        [start, end, start, end, start, end],
    )
    return [
        {
            "actor": {"id": pk, "name": name, "role": role},
            "handled": handled,
            "started": started,
            "decided": decided,
            "approved": approved,
            "flagged": flagged,
            "proctored": proctored,
            "verified": verified,
        }
        for pk, name, role, handled, started, decided, approved, flagged, proctored, verified in found
    ]


def judge(found: list[dict[str, Any]], minimum: int) -> dict[str, float | None]:
    """Adds `flag_rate`, `approval_rate` (percentages) and `outlier` (the deviating metrics) to each row, and
    returns the peer medians."""
    for row in found:
        row["outlier"] = []
        for metric, part, whole, _volume in METRICS:
            row[metric] = percent(row[part], row[whole])
    medians: dict[str, float | None] = {}
    for metric, part, whole, volume in METRICS:
        peers = [row for row in found if row[volume] >= minimum and row[whole] > 0]
        if not peers:
            medians[metric] = None
            continue
        rates = [row[part] / row[whole] for row in peers]
        middle = median(rates)
        mad = median(abs(rate - middle) for rate in rates)
        medians[metric] = round(100.0 * middle, 1)
        for row, rate in zip(peers, rates, strict=True):
            gap = abs(rate - middle)
            # the tolerance keeps a rate exactly on the boundary inside it despite float rounding
            if gap > (MAD_MULTIPLE * mad if mad > 1e-9 else FLAT_DEVIATION) + 1e-9:
                row["outlier"].append(metric)
    return medians


def report(window: Window) -> dict[str, Any]:
    found = rows(window)
    medians = judge(found, MINIMUM_VOLUME)
    found.sort(key=lambda r: (not r["outlier"], -r["handled"], r["actor"]["id"]))
    return {
        "window": window.as_json(),
        "minimum_volume": MINIMUM_VOLUME,
        "medians": medians,
        "results": found[:MAX_ROWS],
    }


def outliers(window: Window, minimum: int) -> list[dict[str, Any]]:
    found = rows(window)
    judge(found, minimum)
    return [row for row in found if row["outlier"]]
