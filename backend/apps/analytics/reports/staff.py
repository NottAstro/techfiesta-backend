"""Staff activity and Coin Manager reports (FR-ANL-8, 11; plan A.2).

Both name STAFF accounts (their display name and role), never a participant: the audit query excludes rows
whose actor acted as a participant, and the request tables are grouped by the requester and the decider.
Windows are Asia/Kolkata calendar dates, inclusive (AN-10).
"""

from __future__ import annotations

from typing import Any

from django.db.models import Count, Sum

from apps.accounts.models import Account, Role
from apps.audit.models import AuditLog
from apps.ledger.models import AdjustmentRequest, ReversalRequest

from .common import Snapshot, Window

MAX_ACTORS = 200


def _actors(ids) -> dict[int, dict[str, Any]]:
    rows = Account.objects.filter(pk__in=ids).values("id", "full_name", "role")
    return {r["id"]: {"id": r["id"], "name": r["full_name"], "role": r["role"]} for r in rows}


def activity(snap: Snapshot, window: Window, *, actor_id: int | None) -> dict[str, Any]:
    rows = AuditLog.objects.filter(
        actor_id__isnull=False, created_at__gte=window.start, created_at__lt=window.end
    ).exclude(actor_role=Role.PARTICIPANT.value)
    if actor_id is not None:
        rows = rows.filter(actor_id=actor_id)
    grouped = rows.values("actor_id", "action").annotate(n=Count("id")).order_by("actor_id", "action")
    per_actor: dict[int, list[tuple[str, int]]] = {}
    for row in grouped:
        per_actor.setdefault(row["actor_id"], []).append((row["action"], row["n"]))
    actors = _actors(per_actor)
    results = [
        {
            "actor": actors.get(pk, {"id": pk, "name": "", "role": ""}),
            "total": sum(n for _a, n in items),
            "actions": [{"action": action, "count": n} for action, n in items],
        }
        for pk, items in per_actor.items()
    ]
    results.sort(key=lambda r: (-r["total"], r["actor"]["id"]))
    return {"window": window.as_json(), "results": results[:MAX_ACTORS]}


def _tally() -> dict[str, int]:
    return {"count": 0, "value": 0}


def coin_managers(snap: Snapshot, window: Window) -> dict[str, Any]:
    """FR-ANL-11: per requester, the manual credits and debits applied (count and value), the approvals
    requested, and how many were granted, refused, are pending or were cancelled; and, per decider, the
    approvals granted and refused. Requests are windowed on their creation date."""
    start, end = window.start, window.end
    requested: dict[int, dict[str, Any]] = {}

    def bucket(requester_id: int, role: str) -> dict[str, Any]:
        return requested.setdefault(
            requester_id,
            {
                "role": role,
                "manual_credit": _tally(),
                "manual_debit": _tally(),
                "adjustment_credit": _tally(),
                "adjustment_debit": _tally(),
                "reversal": _tally(),
                "approvals_requested": 0,
                "approvals_granted": 0,
                "approvals_refused": 0,
                "pending": 0,
                "cancelled": 0,
            },
        )

    def apply(row: dict[str, Any], kind: str) -> None:
        entry = bucket(row["requested_by_id"], row["requested_role"])
        if row["state"] == "APPLIED":
            entry[kind]["count"] += row["n"]
            entry[kind]["value"] += row["value"] or 0
        if row["approval_required"]:
            entry["approvals_requested"] += row["n"]
            if row["state"] == "APPLIED":
                entry["approvals_granted"] += row["n"]
            elif row["state"] == "REJECTED":
                entry["approvals_refused"] += row["n"]
        if row["state"] == "PENDING_APPROVAL":
            entry["pending"] += row["n"]
        elif row["state"] == "CANCELLED":
            entry["cancelled"] += row["n"]

    adjustments = (
        AdjustmentRequest.objects.filter(created_at__gte=start, created_at__lt=end)
        .values("requested_by_id", "requested_role", "kind", "direction", "state", "approval_required")
        .annotate(n=Count("id"), value=Sum("amount"))
    )
    for row in adjustments:
        kind = (
            "manual_credit"
            if row["kind"] == "MANUAL_CREDIT"
            else "manual_debit"
            if row["kind"] == "MANUAL_DEBIT"
            else "adjustment_credit"
            if row["direction"] == "CREDIT"
            else "adjustment_debit"
        )
        apply(row, kind)
    reversals = (
        ReversalRequest.objects.filter(created_at__gte=start, created_at__lt=end)
        .values("requested_by_id", "requested_role", "state", "approval_required")
        .annotate(n=Count("id"), value=Sum("amount"))
    )
    for row in reversals:
        apply(row, "reversal")
    decided: dict[int, dict[str, int]] = {}
    for model in (AdjustmentRequest, ReversalRequest):
        rows = (
            model.objects.filter(decided_at__gte=start, decided_at__lt=end, decided_by_id__isnull=False)
            .values("decided_by_id", "state")
            .annotate(n=Count("id"))
        )
        for row in rows:
            entry = decided.setdefault(row["decided_by_id"], {"granted": 0, "refused": 0})
            if row["state"] == "APPLIED":
                entry["granted"] += row["n"]
            elif row["state"] == "REJECTED":
                entry["refused"] += row["n"]
    actors = _actors({*requested, *decided})

    def named(pk: int) -> dict[str, Any]:
        return actors.get(pk, {"id": pk, "name": "", "role": ""})

    def rows_for(role: str) -> list[dict[str, Any]]:
        return [
            {"actor": named(pk), **{k: v for k, v in data.items() if k != "role"}}
            for pk, data in sorted(requested.items())
            if data["role"] == role
        ]

    return {
        "window": window.as_json(),
        "coin_managers": rows_for(Role.COIN_MANAGER.value),
        "admins": rows_for(Role.ADMIN.value),  # shown separately (A.2)
        "decisions": [{"actor": named(pk), **data} for pk, data in sorted(decided.items())],
    }
