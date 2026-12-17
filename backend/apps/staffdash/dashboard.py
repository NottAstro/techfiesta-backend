"""The scoped dashboard of the staff roles SRS §2.4 marks `S` (FR-ANL-1; 4.14 plan C-1; ED-35, ED-C16).

One builder per role, chosen from the account's own role: the caller names no module, event or stall, so there
is nothing to widen. A Coin Manager gets the coin module, a SideQuest Manager the SideQuest module, an Event
Coordinator the events they are effectively assigned to (E-10), a Vendor its own stall. Aggregates only: no
name, identifier, contact or welfare value. The Admin has the full dashboard (`VIEW_ANALYTICS`) instead.
"""

from __future__ import annotations

from typing import Any

from django.db.models import Count, Q

from apps.accounts.models import Account, Role
from apps.analytics.reports import dashboard as analytics_dashboard
from apps.analytics.reports import operations
from apps.analytics.reports.common import UNIT_COINS, Snapshot, figure
from apps.attendance.models import AttendanceRecord
from apps.events import scope
from apps.events.models import RegisterableEvent
from apps.ledger.models import AdjustmentRequest, ReversalRequest
from apps.ledger.types import RequestState
from apps.redemption import selectors as redemption_selectors
from apps.redemption.services import settlement
from apps.registrations.models import Registration
from apps.registrations.types import CONFIRMED_STATES, RegistrationState

Report = dict[str, Any]
NOT_LIVE_STATES = (RegistrationState.CANCELLED.value, RegistrationState.VOID.value)


def _report(figures: list, events: list | None = None) -> Report:
    return {"figures": figures, "events": events or []}


def coin_manager(actor: Account, snap: Snapshot) -> Report:
    stock = analytics_dashboard._stock_summary()
    pending = RequestState.PENDING_APPROVAL.value
    return _report(
        [
            *analytics_dashboard.coins(snap).figures,
            figure(
                "coin_requests.adjustments_pending",
                "Adjustment requests waiting for approval",
                AdjustmentRequest.objects.filter(state=pending).count(),
            ),
            figure(
                "coin_requests.reversals_pending",
                "Reversal requests waiting for approval",
                ReversalRequest.objects.filter(state=pending).count(),
            ),
            figure("inventory.low_stock", "Pools below their low-stock threshold", stock["low"]),
            figure("inventory.out_of_stock", "Pools out of stock", stock["out"]),
        ]
    )


def sidequest_manager(actor: Account, snap: Snapshot) -> Report:
    return _report(operations.sidequest(snap).figures)


def event_coordinator(actor: Account, snap: Snapshot) -> Report:
    events = list(
        RegisterableEvent.objects.filter(pk__in=scope.assigned_event_ids(actor.pk))
        .order_by("title", "pk")
        .values("pk", "ref", "title", "state")
    )
    ids = [event["pk"] for event in events]
    registrations = {
        row["event_id"]: row
        for row in Registration.objects.filter(event_id__in=ids)
        .values("event_id")
        .annotate(
            registered=Count("pk", filter=~Q(state__in=NOT_LIVE_STATES)),
            confirmed=Count("pk", filter=Q(state__in=CONFIRMED_STATES)),
        )
    }
    checked_in = dict(
        AttendanceRecord.objects.filter(event_id__in=ids)
        .values("event_id")
        .annotate(n=Count("pk"))
        .values_list("event_id", "n")
    )
    rows = [
        {
            "ref": event["ref"],
            "title": event["title"],
            "state": event["state"],
            "registered": registrations.get(event["pk"], {}).get("registered", 0),
            "confirmed": registrations.get(event["pk"], {}).get("confirmed", 0),
            "checked_in": checked_in.get(event["pk"], 0),
        }
        for event in events
    ]
    figures = [figure("events.assigned", "Events assigned to you", len(rows))]
    figures += [
        figure(f"events.{key}", label, sum(row[key] for row in rows))
        for key, label in (
            ("registered", "Registrations"),
            ("confirmed", "Confirmed registrations"),
            ("checked_in", "Checked in"),
        )
    ]
    return _report(figures, rows)


def vendor(actor: Account, snap: Snapshot) -> Report:
    """The stall's own settlement figures (FR-RDM-26), as `/api/vendor/settlement` serves them."""
    stall = redemption_selectors.stall_of(actor.pk)
    if stall is None:  # no stall yet: nothing of anyone's to show
        return _report([])
    own = settlement.vendor_settlement(stall)
    figures = [
        figure("stall.redemptions", "Redemptions completed", own["redemptions_completed"]),
        figure("stall.coins", "Coins redeemed", own["coins_redeemed"], unit=UNIT_COINS),
        figure("stall.coins_reversed", "Coins reversed", own["coins_reversed"], unit=UNIT_COINS),
        figure("stall.items_dispensed", "Items handed over", own["items_dispensed"]["total"]),
    ]
    figures += [
        figure(f"stall.dispensed.{row['item']['ref']}", f"Handed over: {row['item']['name']}", row["units"])
        for row in own["items_dispensed"]["by_item"]
    ]
    figures += [
        figure(
            f"stall.stock.{row['item']['ref']}", f"In stock: {row['item']['name']}", row["stock_remaining"]
        )
        for row in own["stock"]
    ]
    return _report(figures)


BUILDERS = {
    Role.COIN_MANAGER: coin_manager,
    Role.SIDEQUEST_MANAGER: sidequest_manager,
    Role.EVENT_COORDINATOR: event_coordinator,
    Role.VENDOR: vendor,
}
