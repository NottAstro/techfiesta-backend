"""The per-event registration funnel (FR-ANL-5, 6; AT-ANL-01 Partial; AN-9).

Registered -> Paid -> Confirmed -> Checked in. "Registered" counts every registration ever created, VOID and
CANCELLED included (AN-9): they were registered. Drop-off between each adjacent pair is a count and a
percentage of the earlier stage; a zero denominator gives null, never an error (FR-ANL-6).

A stage whose producing module is not built answers its count from the data (0) with `available: false`, so
the portal says "no data yet" instead of presenting a zero as a measurement:
  Paid and Confirmed come from 4.6b1's payment transition (`registrations.payable.TRANSITIONS`),
  Checked in comes from 4.6e (attendance).

A team event also carries `teams` (FR-ANL-7, AT-ANL-02): the teams whose order was paid, how many are
confirmed, and those that paid and are not: WAITING (a row pending team confirmation now) or VOIDED (voided
at roster lock or by its event ending, and not confirmed now). Both include a team that was confirmed and fell
back (ED-C19 (c)). A waiting team's reasons are read from its slots now; a voided team's reason is the one the
roster-lock void recorded in the audit log ("other" where there is none). A team may have
several reasons, so the reason counts can add up to more than the teams. Teams are named by ref only.
"""

from __future__ import annotations

from typing import Any

from django.apps import apps as django_apps
from django.db.models import Count, Q

from apps.audit.actions import AuditAction
from apps.events.models import RegisterableEvent
from apps.registrations.hooks import payment_path_registered
from apps.registrations.models import Registration

from . import common
from .common import Snapshot, percent

STAGES = (
    ("registered", "Registered"),
    ("paid", "Paid"),
    ("confirmed", "Confirmed"),
    ("checked_in", "Checked in"),
)


def stage_availability() -> dict[str, bool]:
    payment_path = payment_path_registered()
    return {
        "registered": True,
        "paid": payment_path,
        "confirmed": payment_path,
        "checked_in": django_apps.is_installed("apps.attendance"),
    }


def _drop_off(counts: list[int], available: dict[str, bool]) -> list[dict[str, Any]]:
    out = []
    for i in range(len(STAGES) - 1):
        (from_key, from_label), (to_key, to_label) = STAGES[i], STAGES[i + 1]
        lost = counts[i] - counts[i + 1]
        out.append(
            {
                "from": from_key,
                "to": to_key,
                "label": f"{from_label} to {to_label}",
                "count": lost,
                "percent": percent(lost, counts[i]),
                "available": available[from_key] and available[to_key],
            }
        )
    return out


TEAM_REASONS = ("invitations_outstanding", "accounts_not_activated", "below_minimum", "other")
MAX_TEAM_ROWS = 200
VOID_REASONS = {
    "OUTSTANDING_INVITATIONS": "invitations_outstanding",
    "ACCOUNT_NOT_ACTIVE": "accounts_not_activated",
    "TEAM_SIZE": "below_minimum",
}


def team_blocks(event_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Two statements, whatever the number of events and teams (AN-3)."""
    found = common.fetch(
        """
        SELECT t.event_id, t.ref,
               bool_or(r.state IN ('CONFIRMED', 'CHECKED_IN')),
               bool_or(r.state = 'PENDING_TEAM_CONFIRMATION'),
               bool_or(r.state = 'VOID' AND r.void_reason IN ('ROSTER_LOCK', 'EVENT_ENDED')),
               EXISTS (SELECT 1 FROM registrations_teammembership m
                       WHERE m.team_id = t.id AND m.state = 'INVITED'),
               EXISTS (SELECT 1 FROM registrations_teammembership m
                       JOIN accounts_account a ON a.id = m.account_id
                       WHERE m.team_id = t.id AND m.state = 'ACCEPTED'
                         AND (a.state <> 'ACTIVE' OR a.security_state <> 'NONE')),
               (SELECT count(*) FROM registrations_teammembership m
                WHERE m.team_id = t.id AND m.state = 'ACCEPTED') < e.min_team_size
        FROM registrations_team t
        JOIN registrations_registrationorder o ON o.id = t.order_id AND o.paid_at IS NOT NULL
        JOIN events_registerableevent e ON e.id = t.event_id
        JOIN registrations_registration r ON r.team_id = t.id
        WHERE t.event_id = ANY(%s)
        GROUP BY t.id, t.event_id, t.ref, e.min_team_size
        ORDER BY t.id
        """,
        [event_ids],
    )
    recorded = dict(
        common.fetch(
            "SELECT DISTINCT ON (metadata ->> 'team') metadata ->> 'team', metadata ->> 'held_reason' "
            "FROM audit_auditlog WHERE action = %s AND metadata ->> 'void_reason' = 'ROSTER_LOCK' "
            "AND metadata ->> 'team' IS NOT NULL "
            "ORDER BY metadata ->> 'team', id DESC",
            [AuditAction.REGISTRATION_VOIDED.value],
        )
    )
    blocks: dict[int, dict[str, Any]] = {}
    for event_id, ref, confirmed, waiting, voided, invited, inactive, small in found:
        block = blocks.setdefault(event_id, empty_team_block())
        block["paid"] += 1
        if confirmed:
            block["confirmed"] += 1
            continue
        if waiting:
            status = "WAITING"
            reasons = [
                name
                for name, applies in zip(TEAM_REASONS[:3], (invited, inactive, small), strict=True)
                if applies
            ] or ["other"]
        elif voided:
            status = "VOIDED"
            reasons = [VOID_REASONS.get(recorded.get(ref), "other")]
        else:
            continue  # cancelled: an Admin's decision, not a team left unconfirmed
        block["waiting" if status == "WAITING" else "voided"] += 1
        for reason in reasons:
            block["reasons"][reason] += 1
        if len(block["unconfirmed"]) < MAX_TEAM_ROWS:
            block["unconfirmed"].append({"team": ref, "status": status, "reasons": reasons})
    return blocks


def empty_team_block() -> dict[str, Any]:
    return {
        "paid": 0,
        "confirmed": 0,
        "waiting": 0,
        "voided": 0,
        "reasons": dict.fromkeys(TEAM_REASONS, 0),
        "unconfirmed": [],
    }


def report(snap: Snapshot, *, event_ref: str | None) -> list[dict[str, Any]] | None:
    """One row per event (or the one event), or None when `event_ref` names no event."""
    events = RegisterableEvent.objects.order_by("title", "ref")
    if event_ref is not None:
        events = events.filter(ref=event_ref)
    listed = list(events.values("id", "ref", "title", "participation_mode"))
    if event_ref is not None and not listed:
        return None
    counts = {
        row["event_id"]: row
        for row in Registration.objects.filter(event_id__in=[e["id"] for e in listed])
        .values("event_id")
        .annotate(
            registered=Count("id"),
            paid=Count("id", filter=Q(is_paid=True)),
            confirmed=Count("id", filter=Q(state__in=("CONFIRMED", "CHECKED_IN"))),
            checked_in=Count("id", filter=Q(state="CHECKED_IN")),
        )
    }
    available = stage_availability()
    teams = team_blocks([e["id"] for e in listed])
    out = []
    for event in listed:
        row = counts.get(event["id"], {})
        values = [row.get(key, 0) for key, _label in STAGES]
        out.append(
            {
                "event": {"ref": event["ref"], "title": event["title"]},
                "stages": [
                    {"key": key, "label": label, "count": values[i], "available": available[key]}
                    for i, (key, label) in enumerate(STAGES)
                ],
                "drop_off": _drop_off(values, available),
                "teams": (
                    teams.get(event["id"], empty_team_block())
                    if event["participation_mode"] == "TEAM"
                    else None
                ),
            }
        )
    return out
