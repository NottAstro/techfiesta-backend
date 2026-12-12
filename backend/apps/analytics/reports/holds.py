"""The active-holds report (FR-ANL-14, AT-ANL-05; FR-LDG-20, FR-PRD-19; plan A.2).

Every ACTIVE hold with its kind, the participant's Unique User ID (and nothing else about them, B-5), the
amount, its age and its source (the prediction market's `PM-` ref, or the redemption's `RD-` ref). Keyset
paged by the hold's id (`after`), oldest first, so a page is stable while new holds arrive. The totals cover
every active hold the filters select, not only the page. `active_summary()` is what the 4.14b close-out reads.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.db.models import Count

from apps.predictions.hooks import UNRESOLVED_STATES
from apps.predictions.models import Market

from . import common
from .common import Snapshot

PAGE_SIZE = 100
KINDS = ("PREDICTION", "REDEMPTION")
BUCKETS = (  # key, lower bound seconds (inclusive), upper bound (exclusive)
    ("lt_5_minutes", 0, 300),
    ("5_minutes_to_1_hour", 300, 3600),
    ("1_hour_to_1_day", 3600, 86400),
    ("over_1_day", 86400, None),
)


def _where(kind: str | None, older_than_minutes: int | None, snap: Snapshot) -> tuple[str, list]:
    clauses, params = ["h.state = 'ACTIVE'"], []
    if kind is not None:
        clauses.append("h.kind = %s")
        params.append(kind)
    if older_than_minutes is not None:
        clauses.append("h.created_at <= %s")
        params.append(snap.computed_at - timedelta(minutes=older_than_minutes))
    return " AND ".join(clauses), params


def totals(
    snap: Snapshot, *, kind: str | None = None, older_than_minutes: int | None = None
) -> dict[str, Any]:
    where, params = _where(kind, older_than_minutes, snap)
    bucket_sql, bucket_params = [], []
    for _key, low, high in BUCKETS:
        condition, args = "h.created_at <= %s", [snap.computed_at - timedelta(seconds=low)]
        if high is not None:
            condition += " AND h.created_at > %s"
            args.append(snap.computed_at - timedelta(seconds=high))
        bucket_sql.append(f"count(*) FILTER (WHERE {condition})")
        bucket_params += args
    # Only constant fragments are formatted in; every value is a parameter.
    sql = (
        f"SELECT h.kind, count(*), COALESCE(sum(h.amount), 0), {', '.join(bucket_sql)} "  # noqa: S608
        f"FROM ledger_hold h WHERE {where} GROUP BY h.kind ORDER BY h.kind"
    )
    rows = common.fetch(sql, [*bucket_params, *params])
    by_kind = [
        {
            "kind": row[0],
            "count": row[1],
            "coins": int(row[2]),
            "age_buckets": {key: row[3 + i] for i, (key, _l, _h) in enumerate(BUCKETS)},
        }
        for row in rows
    ]
    return {
        "count": sum(r["count"] for r in by_kind),
        "coins": sum(r["coins"] for r in by_kind),
        "by_kind": by_kind,
    }


def unresolved_markets() -> int:
    return Market.objects.filter(state__in=UNRESOLVED_STATES).aggregate(n=Count("id"))["n"]


def active_summary(snap: Snapshot) -> dict[str, Any]:
    """What the close-out reads (A.6): the totals and the unresolved markets, no rows."""
    return {**totals(snap), "unresolved_markets": unresolved_markets()}


def report(
    snap: Snapshot, *, kind: str | None, older_than_minutes: int | None, after: int | None
) -> dict[str, Any]:
    where, params = _where(kind, older_than_minutes, snap)
    if after is not None:
        where += " AND h.id > %s"
        params = [*params, after]
    sql = f"""
        SELECT h.id, h.ref, h.kind, a.unique_user_id, h.amount, h.created_at, h.expires_at, h.source_id, m.ref
        FROM ledger_hold h
        JOIN accounts_account a ON a.id = h.participant_id
        LEFT JOIN predictions_stake s ON h.kind = 'PREDICTION' AND s.ref = h.source_id
        LEFT JOIN predictions_market m ON m.id = s.market_id
        WHERE {where}
        ORDER BY h.id LIMIT %s
        """  # noqa: S608  (only the constant WHERE fragments are formatted in)
    rows = common.fetch(sql, [*params, PAGE_SIZE + 1])
    more = len(rows) > PAGE_SIZE
    rows = rows[:PAGE_SIZE]
    results = [
        {
            "cursor": row[0],
            "ref": row[1],
            "kind": row[2],
            "unique_user_id": row[3],
            "amount": row[4],
            "age_seconds": max(int((snap.computed_at - row[5]).total_seconds()), 0),
            "created_at": row[5].isoformat(),
            "expires_at": None if row[6] is None else row[6].isoformat(),
            "source": {
                "type": "market" if row[2] == "PREDICTION" else "redemption",
                "ref": row[8] if row[2] == "PREDICTION" else row[7],
            },
        }
        for row in rows
    ]
    return {
        "filters": {"kind": kind, "older_than_minutes": older_than_minutes},
        "totals": totals(snap, kind=kind, older_than_minutes=older_than_minutes),
        "unresolved_markets": unresolved_markets(),
        "results": results,
        "next_after": results[-1]["cursor"] if more and results else None,
    }
