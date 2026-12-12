"""The per-event registration funnel (FR-ANL-5, 6; AT-ANL-01 Partial; AN-9).

Registered -> Paid -> Confirmed -> Checked in. "Registered" counts every registration ever created, VOID and
CANCELLED included (AN-9): they were registered. Drop-off between each adjacent pair is a count and a
percentage of the earlier stage; a zero denominator gives null, never an error (FR-ANL-6).

A stage whose producing module is not built answers its count from the data (0) with `available: false`, so
the portal says "no data yet" instead of presenting a zero as a measurement:
  Paid and Confirmed come from 4.6b1's payment transition (`registrations.payable.TRANSITIONS`),
  Checked in comes from 4.6e (attendance, not an installed app yet).
Team blocks (FR-ANL-7) are 4.14a2.
"""

from __future__ import annotations

from typing import Any

from django.apps import apps as django_apps
from django.db.models import Count, Q

from apps.events.models import RegisterableEvent
from apps.registrations.hooks import payment_path_registered
from apps.registrations.models import Registration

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


def report(snap: Snapshot, *, event_ref: str | None) -> list[dict[str, Any]] | None:
    """One row per event (or the one event), or None when `event_ref` names no event."""
    events = RegisterableEvent.objects.order_by("title", "ref")
    if event_ref is not None:
        events = events.filter(ref=event_ref)
    listed = list(events.values("id", "ref", "title"))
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
            }
        )
    return out
