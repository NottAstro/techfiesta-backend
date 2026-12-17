"""The FR-SEC-2 fraud indicators (plan A.2; B-1, B-3, B-4; FR-SEC-3).

* `refused_redemptions`: repeated redemption starts refused for INSUFFICIENT_COINS (`redemption.start_refused`
  audit rows, RD-19), per participant per Asia/Kolkata day.
* `stall_concentration`: one participant's CONFIRMED redemptions at one stall, per day.
* `topup_velocity`: one payer's top-ups, per clock-aligned hour (Asia/Kolkata); only while `apps.topups` is
  installed, else the indicator answers NOT_AVAILABLE.
* `terminal_mismatch`: results whose reported terminal is not the assigned one, per participant per day of
  submission. One is already a signal, so its default and floor are 1.
* `lookup_keys`: the distinct key types (SAP ID, Unique User ID) one participant was looked up or checked in
  under in a day.
* `proctor_outliers`: staff whose flag or approval rate deviates from the peer median over the period (B-1;
  the threshold is the minimum number of attempts).

The threshold is a request parameter with the defaults below (B-3): no stored setting, no migration. This
module READS only (B-4, FR-SEC-3): nothing is flagged, blocked, reversed or cancelled. It names a participant
by Unique User ID, a stall by its `VN-` ref, and (proctor outliers only) a staff account by name.
"""

from __future__ import annotations

from typing import Any

from django.apps import apps as django_apps

from apps.audit.actions import AuditAction
from apps.core.errors import ErrorCode

from . import common, oversight
from .common import Snapshot, Window, figure

KINDS = (
    "refused_redemptions",
    "stall_concentration",
    "topup_velocity",
    "terminal_mismatch",
    "lookup_keys",
    "proctor_outliers",
)
DEFAULT_THRESHOLDS = {
    "refused_redemptions": 3,
    "stall_concentration": 5,
    "topup_velocity": 3,
    "terminal_mismatch": 1,
    "lookup_keys": 2,
    "proctor_outliers": oversight.MINIMUM_VOLUME,
}
MINIMUM_THRESHOLDS = {"terminal_mismatch": 1}  # every other kind needs at least 2
LABELS = {
    "refused_redemptions": "Repeated redemptions refused for an insufficient balance",
    "stall_concentration": "Redemptions concentrated at one stall",
    "topup_velocity": "Top-up velocity",
    "terminal_mismatch": "Results submitted from a terminal other than the assigned one",
    "lookup_keys": "One participant under different lookup keys",
    "proctor_outliers": "Proctor approval or flag rate far from their peers",
}
PERIODS = {
    "refused_redemptions": "day",
    "stall_concentration": "day",
    "topup_velocity": "hour",
    "terminal_mismatch": "day",
    "lookup_keys": "day",
    "proctor_outliers": "period",
}
LIMIT = 100
NOT_AVAILABLE = "NOT_AVAILABLE"


def available(kind: str) -> bool:
    return kind != "topup_velocity" or django_apps.is_installed("apps.topups")


def _inner(kind: str, window: Window, threshold: int) -> tuple[str, list]:
    start, end = window.start, window.end
    if kind == "refused_redemptions":
        return (
            """
            SELECT acc.unique_user_id AS who, NULL::text AS stall,
                   to_char((a.created_at AT TIME ZONE 'Asia/Kolkata')::date, 'YYYY-MM-DD') AS period,
                   count(*) AS n
            FROM audit_auditlog a JOIN accounts_account acc ON acc.id = a.participant_id
            WHERE a.action = %s AND a.metadata ->> 'refusal' = %s AND a.created_at >= %s AND a.created_at < %s
            GROUP BY a.participant_id, acc.unique_user_id, period HAVING count(*) >= %s
            """,
            [
                AuditAction.REDEMPTION_START_REFUSED.value,
                str(ErrorCode.INSUFFICIENT_COINS),
                start,
                end,
                threshold,
            ],
        )
    if kind == "stall_concentration":
        return (
            """
            SELECT acc.unique_user_id AS who, v.ref AS stall,
                   to_char((r.confirmed_at AT TIME ZONE 'Asia/Kolkata')::date, 'YYYY-MM-DD') AS period,
                   count(*) AS n
            FROM redemption_redemption r
            JOIN accounts_account acc ON acc.id = r.participant_id
            JOIN redemption_vendor v ON v.id = r.vendor_id
            WHERE r.state = 'CONFIRMED' AND r.confirmed_at >= %s AND r.confirmed_at < %s
            GROUP BY r.participant_id, acc.unique_user_id, r.vendor_id, v.ref, period HAVING count(*) >= %s
            """,
            [start, end, threshold],
        )
    if kind == "terminal_mismatch":
        return (
            """
            SELECT acc.unique_user_id AS who, NULL::text AS stall,
                   to_char((a.submitted_at AT TIME ZONE 'Asia/Kolkata')::date, 'YYYY-MM-DD') AS period,
                   count(*) AS n
            FROM sidequest_attempt a
            JOIN accounts_account acc ON acc.id = a.participant_id
            JOIN sidequest_terminal t ON t.id = a.terminal_assigned_id
            WHERE a.terminal_reported <> '' AND upper(a.terminal_reported) <> upper(t.code)
              AND a.submitted_at >= %s AND a.submitted_at < %s
            GROUP BY a.participant_id, acc.unique_user_id, period HAVING count(*) >= %s
            """,
            [start, end, threshold],
        )
    if kind == "lookup_keys":
        return (
            """
            SELECT acc.unique_user_id AS who, NULL::text AS stall,
                   to_char((a.created_at AT TIME ZONE 'Asia/Kolkata')::date, 'YYYY-MM-DD') AS period,
                   count(DISTINCT a.metadata ->> 'key_type') AS n
            FROM audit_auditlog a JOIN accounts_account acc ON acc.id = a.participant_id
            WHERE a.action = ANY(%s) AND a.metadata ->> 'key_type' IN ('sap_id', 'unique_user_id')
              AND a.created_at >= %s AND a.created_at < %s
            GROUP BY a.participant_id, acc.unique_user_id, period
            HAVING count(DISTINCT a.metadata ->> 'key_type') >= %s
            """,
            [
                [
                    AuditAction.SIDEQUEST_LOOKUP.value,
                    AuditAction.SIDEQUEST_CHECKIN.value,
                    AuditAction.SIDEQUEST_CHECKIN_REFUSED.value,
                ],
                start,
                end,
                threshold,
            ],
        )
    return (
        """
        SELECT acc.unique_user_id AS who, NULL::text AS stall,
               to_char(date_trunc('hour', t.created_at AT TIME ZONE 'Asia/Kolkata'),
                       'YYYY-MM-DD"T"HH24:00') AS period,
               count(*) AS n
        FROM topups_topup t JOIN accounts_account acc ON acc.id = t.payer_id
        WHERE t.created_at >= %s AND t.created_at < %s
        GROUP BY t.payer_id, acc.unique_user_id, period HAVING count(*) >= %s
        """,
        [start, end, threshold],
    )


def _outlier_rows(window: Window, minimum: int, limit: int | None) -> list[dict[str, Any]]:
    period = f"{window.first.isoformat()} to {window.last.isoformat()}"
    return [
        {
            "unique_user_id": None,
            "stall": None,
            "period": period,
            "count": row["handled"],
            "actor": row["actor"],
            "flag_rate": row["flag_rate"],
            "approval_rate": row["approval_rate"],
            "deviates": row["outlier"],
        }
        for row in oversight.outliers(window, minimum)[:limit]
    ]


def rows_of(kind: str, window: Window, threshold: int, *, limit: int | None = LIMIT) -> list[dict[str, Any]]:
    """`limit=None` gives every row, as the dashboard figure counts them (FR-ANL-3)."""
    if kind == "proctor_outliers":
        return _outlier_rows(window, threshold, limit)
    inner, params = _inner(kind, window, threshold)
    sql = f"SELECT who, stall, period, n FROM ({inner}) s ORDER BY n DESC, period DESC, who LIMIT %s"  # noqa: S608
    rows = common.fetch(sql, [*params, limit])
    return [
        {"unique_user_id": who, "stall": stall, "period": period, "count": n}
        for who, stall, period, n in rows
    ]


def count_of(kind: str, window: Window, threshold: int) -> int:
    if kind == "proctor_outliers":
        return len(oversight.outliers(window, threshold))
    inner, params = _inner(kind, window, threshold)
    ((n,),) = common.fetch(f"SELECT count(*) FROM ({inner}) s", params)  # noqa: S608
    return n


def report(snap: Snapshot, window: Window, *, kind: str | None, threshold: int | None) -> dict[str, Any]:
    chosen = [kind] if kind else list(KINDS)
    results = []
    for name in chosen:
        applied = threshold if threshold is not None else DEFAULT_THRESHOLDS[name]
        entry: dict[str, Any] = {
            "kind": name,
            "label": LABELS[name],
            "period": PERIODS[name],
            "threshold": applied,
            "default_threshold": DEFAULT_THRESHOLDS[name],
        }
        if available(name):
            results.append({**entry, "status": "OK", "rows": rows_of(name, window, applied)})
        else:
            results.append({**entry, "status": NOT_AVAILABLE, "rows": []})
    return {"window": window.as_json(), "defaults": DEFAULT_THRESHOLDS, "results": results}


def counts_at_default(snap: Snapshot) -> list[dict[str, Any]]:
    """The dashboard's health figures (B-4): how many participant-periods exceed each default threshold in the
    last 7 days. An unavailable indicator is a figure with `available: false`, not a zero."""
    window = common.window_from({}, today=snap.computed_at.astimezone(common.IST).date())
    figures = []
    for name in KINDS:
        if available(name):
            figures.append(
                figure(
                    f"health.indicator.{name}",
                    LABELS[name],
                    count_of(name, window, DEFAULT_THRESHOLDS[name]),
                    drill=common.records("indicator", kind=name, **window.as_json()),
                )
            )
        else:
            figures.append(figure(f"health.indicator.{name}", LABELS[name], 0, available=False))
    return figures
