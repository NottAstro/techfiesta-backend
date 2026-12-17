"""The FR-ANL-2 dashboard groups (plan A.2, A.3; AN-2, AN-3); teams, attendance and SideQuest are in
`operations.py` (4.14a2) and Challenges in `challenges.py` (4.14c).

One function per group. Each runs a FIXED number of grouped queries, whatever the number of rows (AN-3):
`GROUP BY` in SQL, joins instead of per-row lookups, every list capped in SQL. An unknown group is a 404,
never an invented zero.

Aggregates only (§A.4): no name, email, mobile, SAP ID or college appears in any figure. The accommodation
split by gender is the only suppressed group (AN-8). Nothing here imports the welfare module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.db.models import Count, F, Q, Sum

from apps.accommodation.models import Application, GenderOption, Occupant
from apps.accounts.models import Account, Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.ledger.models import AdjustmentRequest, Hold, ReversalRequest
from apps.ledger.types import EntryType, RequestState
from apps.notifications.models import EmailLog, EmailState
from apps.payments.models import Payment, WebhookReceipt
from apps.predictions.hooks import UNRESOLVED_STATES
from apps.predictions.models import Market, MarketState, Stake
from apps.redemption.models import Allocation, InventoryItem, Redemption
from apps.registrations.models import CapacityReservation, OrderLineItem, Registration, RegistrationOrder
from apps.registrations.types import OrderState, RegistrationState, ReservationState

from . import challenges, circulation, common, indicators, operations
from .common import UNIT_COINS, UNIT_PAISE, UNIT_RATIO, Snapshot, drill, figure, records

TOP_EVENTS = 50  # per-event lists are capped in SQL
TOP_ITEMS = 10  # FR-ANL-2 "top items"
TOP_STALLS = 50
HOLD_AGE_BUCKETS = (  # label, lower bound in seconds (inclusive), upper bound (exclusive)
    ("lt_5_minutes", 0, 300),
    ("5_minutes_to_1_hour", 300, 3600),
    ("1_hour_to_1_day", 3600, 86400),
    ("over_1_day", 86400, None),
)
RESERVATION_BUCKETS = (
    ("lt_5_minutes", 0, 300),
    ("5_to_10_minutes", 300, 600),
    ("over_10_minutes", 600, None),
)
STALE_WEBHOOK_SECONDS = 600
PAYMENT_FLOWS = ("REGISTRATION", "TOPUP", "ACCOMMODATION")
FLOW_LABELS = {"REGISTRATION": "Registration fees", "TOPUP": "Top-ups", "ACCOMMODATION": "Accommodation"}
PAID_ORDER_STATES = (OrderState.PAID.value, OrderState.COMPLETED.value)


@dataclass
class Group:
    figures: list[dict[str, Any]]
    extra: dict[str, Any] = field(default_factory=dict)
    available: bool = True


def _count_by(rows, key: str) -> dict[str, int]:
    return {row[key]: row["n"] for row in rows}


# --- Registrations ----------------------------------------------------------------------------------------


def registrations(snap: Snapshot) -> Group:
    rows = list(
        Registration.objects.values(
            "event_id", "event__ref", "event__title", "event__participation_mode", "state"
        ).annotate(n=Count("id"))
    )
    by_state: dict[str, int] = {}
    by_mode: dict[str, int] = {}
    by_event: dict[str, tuple[str, int]] = {}
    for row in rows:
        by_state[row["state"]] = by_state.get(row["state"], 0) + row["n"]
        mode = row["event__participation_mode"]
        by_mode[mode] = by_mode.get(mode, 0) + row["n"]
        title, count = by_event.get(row["event__ref"], (row["event__title"], 0))
        by_event[row["event__ref"]] = (title, count + row["n"])
    figures = [
        figure(
            "registrations.total",
            "Total registrations",
            sum(by_state.values()),
            drill=records("registrations"),
        )
    ]
    for state in RegistrationState:
        figures.append(
            figure(
                f"registrations.state.{state.value}",
                f"Registrations: {state.value.replace('_', ' ').lower()}",
                by_state.get(state.value, 0),
                drill=records("registrations", state=state.value),
            )
        )
    for mode, word in (("SOLO", "Solo"), ("TEAM", "Team")):
        figures.append(
            figure(
                f"registrations.{word.lower()}",
                f"{word} registrations",
                by_mode.get(mode, 0),
                drill=records("registrations", mode=mode),
            )
        )
    top = sorted(by_event.items(), key=lambda item: (-item[1][1], item[0]))[:TOP_EVENTS]
    for ref, (title, count) in top:
        figures.append(
            figure(
                f"registrations.event.{ref}",
                f"Registrations: {title}",
                count,
                drill=records("registrations", event=ref),
            )
        )
    return Group(figures)


# --- Orders -----------------------------------------------------------------------------------------------


def orders(snap: Snapshot) -> Group:
    states = _count_by(RegistrationOrder.objects.values("state").annotate(n=Count("id")), "state")
    ((average,),) = common.fetch(
        "SELECT COALESCE(avg(c), 0) FROM "
        "(SELECT count(*) AS c FROM registrations_orderlineitem GROUP BY order_id) s"
    )
    blocked_events = common.fetch(
        """
        SELECT e.ref, count(*) AS n
        FROM audit_auditlog a
        CROSS JOIN LATERAL jsonb_array_elements_text(a.metadata -> 'events') AS ev(ref)
        JOIN events_registerableevent e ON e.ref = ev.ref
        WHERE a.action = %s
        GROUP BY e.ref ORDER BY n DESC, e.ref LIMIT %s
        """,
        [AuditAction.REGISTRATION_CHECKOUT_BLOCKED.value, TOP_EVENTS],
    )
    blocked_codes = common.fetch(
        """
        SELECT cd.code, count(*) AS n
        FROM audit_auditlog a
        CROSS JOIN LATERAL jsonb_array_elements_text(a.metadata -> 'codes') AS cd(code)
        WHERE a.action = %s
        GROUP BY cd.code ORDER BY n DESC, cd.code LIMIT %s
        """,
        [AuditAction.REGISTRATION_CHECKOUT_BLOCKED.value, TOP_EVENTS],
    )
    blocked_total = AuditLog.objects.filter(action=AuditAction.REGISTRATION_CHECKOUT_BLOCKED.value).count()
    buckets = CapacityReservation.objects.filter(state=ReservationState.ACTIVE.value).aggregate(
        **{
            name: Count("id", filter=_age_filter("created_at", snap, low, high))
            for name, low, high in RESERVATION_BUCKETS
        }
    )
    figures = [
        figure("orders.created", "Orders created", sum(states.values()), drill=records("orders")),
        figure(
            "orders.awaiting_payment",
            "Orders awaiting payment",
            states.get("AWAITING_PAYMENT", 0),
            drill=records("orders", state="AWAITING_PAYMENT"),
        ),
        figure(
            "orders.paid",
            "Orders paid",
            sum(states.get(s, 0) for s in PAID_ORDER_STATES),
            drill=records("orders", set="paid"),
        ),
        figure(
            "orders.expired",
            "Orders expired",
            states.get("EXPIRED", 0),
            drill=records("orders", state="EXPIRED"),
        ),
        figure(
            "orders.failed",
            "Orders failed",
            states.get("FAILED", 0),
            drill=records("orders", state="FAILED"),
        ),
        figure(
            "orders.average_events",
            "Average events per order",
            round(float(average), 2),
            unit=UNIT_RATIO,
            drill=records("orders", set="with_events"),
        ),
        figure(
            "orders.blocked_checkouts",
            "Blocked checkouts (de-duplicated)",
            blocked_total,
            drill=records("blocked-checkouts"),
        ),
    ]
    figures += [
        figure(
            f"orders.blocked_by_event.{ref}",
            f"Blocked checkouts naming {ref}",
            n,
            drill=records("blocked-checkouts", event=ref),
        )
        for ref, n in blocked_events
    ]
    figures += [
        figure(
            f"orders.blocked_by_code.{code}",
            f"Blocked checkouts: {code}",
            n,
            drill=records("blocked-checkouts", code=code),
        )
        for code, n in blocked_codes
    ]
    figures += [
        figure(
            f"orders.reservations.{name}",
            f"Active reservations: {name.replace('_', ' ')}",
            buckets[name],
            drill=records("reservations", bucket=name, as_of=snap.iso()),
        )
        for name, _low, _high in RESERVATION_BUCKETS
    ]
    return Group(figures)


def _age_filter(column: str, snap: Snapshot, low: int, high: int | None) -> Q:
    """Rows whose age at the snapshot instant is in [low, high) seconds."""
    from datetime import timedelta

    newest = snap.computed_at - timedelta(seconds=low)
    condition = Q(**{f"{column}__lte": newest})
    if high is not None:
        condition &= Q(**{f"{column}__gt": snap.computed_at - timedelta(seconds=high)})
    return condition


# --- Revenue ----------------------------------------------------------------------------------------------


def revenue(snap: Snapshot) -> Group:
    rows = Payment.objects.values("flow", "state").annotate(n=Count("id"), paise=Sum("amount_paise"))
    cell: dict[tuple[str, str], tuple[int, int]] = {
        (r["flow"], r["state"]): (r["n"], r["paise"] or 0) for r in rows
    }
    per_event = (
        OrderLineItem.objects.filter(order__state__in=PAID_ORDER_STATES)
        .values("event__ref", "event__title")
        .annotate(paise=Sum("fee_amount"))
        .order_by("-paise", "event__ref")[:TOP_EVENTS]
    )
    figures = []
    total = 0
    for flow in PAYMENT_FLOWS:
        collected = cell.get((flow, "SUCCESS"), (0, 0))[1]
        total += collected
        figures.append(
            figure(
                f"revenue.{flow}",
                f"Collected: {FLOW_LABELS[flow]}",
                collected,
                unit=UNIT_PAISE,
                drill=records("payments", flow=flow, status="success"),
            )
        )
    everything = records("payments", status="success")
    figures.insert(0, figure("revenue.total", "Total collected", total, unit=UNIT_PAISE, drill=everything))
    for flow in PAYMENT_FLOWS:
        pending = sum(cell.get((flow, s), (0, 0))[0] for s in ("INITIATED", "PENDING"))
        failed = cell.get((flow, "FAILED"), (0, 0))[0]
        for status, word, number in (("pending", "Pending", pending), ("failed", "Failed", failed)):
            figures.append(
                figure(
                    f"payments.{flow}.{status}",
                    f"{word} payments: {FLOW_LABELS[flow]}",
                    number,
                    drill=records("payments", flow=flow, status=status),
                )
            )
    for row in per_event:
        figures.append(
            figure(
                f"revenue.event.{row['event__ref']}",
                f"Fee revenue: {row['event__title']}",
                row["paise"] or 0,
                unit=UNIT_PAISE,
                drill=records("event-fees", event=row["event__ref"]),
            )
        )
    return Group(figures)


# --- Coin economy -----------------------------------------------------------------------------------------


def coins(snap: Snapshot) -> Group:
    report = circulation.compute()
    lines = {line["key"]: line["coins"] for line in report["lines"]}
    figures = [
        figure(
            "coins.issued",
            "Total coins issued",
            report["issued_total"],
            unit=UNIT_COINS,
            drill=drill("/reports/issued-coins"),
        ),
        figure(
            "coins.removed",
            "Total coins removed",
            report["removed_total"],
            unit=UNIT_COINS,
            drill=records("ledger", set="removed"),
        ),
        figure(
            "coins.redeemed",
            "Redeemed at stalls",
            lines.get("redeemed", 0),
            unit=UNIT_COINS,
            drill=records("ledger", line="redeemed"),
        ),
        figure(
            "coins.in_circulation",
            "Total still in circulation",
            report["in_circulation"],
            unit=UNIT_COINS,
            drill=records("balances", measure="balance"),
        ),
        figure(
            "coins.held",
            "Held (not spendable)",
            report["held"],
            unit=UNIT_COINS,
            drill=records("balances", measure="held"),
        ),
        figure(
            "coins.spendable",
            "Spendable",
            report["spendable"],
            unit=UNIT_COINS,
            drill=records("balances", measure="spendable"),
        ),
        figure(
            "coins.purchased",
            "Purchased",
            report["purchased"],
            unit=UNIT_COINS,
            drill=records("ledger", set="purchased"),
        ),
        figure(
            "coins.earned",
            "Earned",
            report["earned"],
            unit=UNIT_COINS,
            drill=records("ledger", set="earned"),
        ),
        figure(
            "coins.inventory_value",
            "Coin value of remaining inventory",
            report["inventory_value"],
            unit=UNIT_COINS,
            drill=records("stock"),
        ),
    ]
    for line in report["lines"]:
        if line["side"] == "ISSUED":
            figures.append(
                figure(
                    f"coins.issued.{line['key']}",
                    f"Issued: {line['label']}",
                    line["coins"],
                    unit=UNIT_COINS,
                    drill=drill("/reports/issued-coins", line=line["key"]),
                )
            )
    return Group(figures, extra={"balanced": report["balanced"]})


# --- Predictions ------------------------------------------------------------------------------------------


def predictions(snap: Snapshot) -> Group:
    markets = _count_by(Market.objects.values("state").annotate(n=Count("id")), "state")
    stakes = {
        row["state"]: (row["n"], row["coins"] or 0)
        for row in Stake.objects.values("state").annotate(n=Count("id"), coins=Sum("amount"))
    }
    ((bonus,),) = common.fetch(
        "SELECT COALESCE(sum(balance_effect), 0) FROM ledger_ledgerentry WHERE type = %s",
        [EntryType.PREDICTION_BONUS.value],
    )
    active_holds = Hold.objects.filter(kind="PREDICTION", state="ACTIVE").aggregate(
        n=Count("id"), coins=Sum("amount")
    )
    unresolved = sum(markets.get(s, 0) for s in UNRESOLVED_STATES)
    staked_total = sum(coins for _n, coins in stakes.values())
    figures = [
        figure(
            "predictions.open",
            "Open markets",
            markets.get(MarketState.OPEN.value, 0),
            drill=records("markets", set="open"),
        ),
        figure(
            "predictions.unresolved",
            "Markets not yet settled or voided",
            unresolved,
            drill=records("markets", set="unresolved"),
        ),
        figure(
            "predictions.settled",
            "Settled markets",
            markets.get(MarketState.SETTLED.value, 0),
            drill=records("markets", set="settled"),
        ),
        figure("predictions.staked", "Total staked", staked_total, unit=UNIT_COINS, drill=records("stakes")),
        figure(
            "predictions.active_holds",
            "Active prediction holds",
            active_holds["n"],
            drill=records("holds", kind="PREDICTION"),
        ),
        figure(
            "predictions.held_coins",
            "Coins held on predictions",
            active_holds["coins"] or 0,
            unit=UNIT_COINS,
            drill=records("holds", kind="PREDICTION"),
        ),
        figure(
            "predictions.payouts",
            "Settled payouts (bonuses)",
            int(bonus),
            unit=UNIT_COINS,
            drill=drill("/reports/issued-coins", line="prediction_bonus"),
        ),
    ]
    return Group(figures)


# --- Vendors ----------------------------------------------------------------------------------------------


def vendors(snap: Snapshot) -> Group:
    confirmed = Redemption.objects.filter(state="CONFIRMED")
    ((total, coins_total),) = common.fetch(
        "SELECT count(*), COALESCE(sum(price_coins), 0) FROM redemption_redemption WHERE state = 'CONFIRMED'"
    )
    by_stall = list(
        confirmed.values("vendor__ref", "vendor__stall_name")
        .annotate(n=Count("id"), coins=Sum("price_coins"))
        .order_by("-n", "vendor__ref")[:TOP_STALLS]
    )
    top_items = list(
        confirmed.values("item__ref", "item__name")
        .annotate(n=Count("id"))
        .order_by("-n", "item__ref")[:TOP_ITEMS]
    )
    stock = _stock_summary()
    figures = [
        figure("vendors.redemptions", "Total redemptions", total, drill=drill("/reports/redemptions")),
        figure(
            "vendors.coins",
            "Coins redeemed",
            int(coins_total),
            unit=UNIT_COINS,
            drill=drill("/reports/redemptions"),
        ),
        figure(
            "vendors.low_stock",
            "Pools below their low-stock threshold",
            stock["low"],
            drill=records("stock", set="low"),
        ),
        figure("vendors.out_of_stock", "Pools out of stock", stock["out"], drill=records("stock", set="out")),
    ]
    for row in by_stall:
        stall_drill = drill("/reports/redemptions", vendor=row["vendor__ref"])
        figures.append(
            figure(
                f"vendors.stall.{row['vendor__ref']}.redemptions",
                f"Redemptions: {row['vendor__stall_name']}",
                row["n"],
                drill=stall_drill,
            )
        )
        figures.append(
            figure(
                f"vendors.stall.{row['vendor__ref']}.coins",
                f"Coins: {row['vendor__stall_name']}",
                row["coins"] or 0,
                unit=UNIT_COINS,
                drill=stall_drill,
            )
        )
    for row in top_items:
        figures.append(
            figure(
                f"vendors.item.{row['item__ref']}",
                f"Top item: {row['item__name']}",
                row["n"],
                drill=drill("/reports/redemptions", item=row["item__ref"]),
            )
        )
    return Group(figures)


def _stock_summary() -> dict[str, int]:
    """The low-stock and out-of-stock pools, as `redemption.selectors.stock_rows` counts them (a PLATFORM item
    is one pool, a PER_VENDOR item one pool per active allocation; low is remaining BELOW the threshold), in
    two grouped queries instead of one lookup per item."""
    platform = InventoryItem.objects.filter(archived_at__isnull=True, stock_scope="PLATFORM").aggregate(
        low=Count("id", filter=Q(stock_remaining__lt=F("low_stock_threshold"))),
        out=Count("id", filter=Q(stock_remaining=0)),
    )
    per_vendor = Allocation.objects.filter(
        active=True, item__archived_at__isnull=True, item__stock_scope="PER_VENDOR"
    ).aggregate(
        low=Count("id", filter=Q(stock_remaining__lt=F("item__low_stock_threshold"))),
        out=Count("id", filter=Q(stock_remaining=0)),
    )
    return {"low": platform["low"] + per_vendor["low"], "out": platform["out"] + per_vendor["out"]}


# --- Accommodation ----------------------------------------------------------------------------------------

APPLICATION_STATES = (
    ("SUBMITTED", "submitted"),
    ("PAID", "paid"),
    ("CONFIRMED", "confirmed"),
    ("REJECTED", "rejected"),
    ("EXPIRED", "expired"),
    ("COMPLETED", "completed"),
)


def accommodation(snap: Snapshot) -> Group:
    states = _count_by(Application.objects.values("state").annotate(n=Count("id")), "state")
    housed_rows = (
        Occupant.objects.filter(application__state__in=("CONFIRMED", "COMPLETED"), released_at__isnull=True)
        .values("gender_code")
        .annotate(n=Count("id"))
    )
    labels = {row["code"]: row["label"] for row in GenderOption.objects.values("code", "label")}
    ((revenue_paise,),) = common.fetch(
        "SELECT COALESCE(sum(amount_paise), 0) FROM payments_payment "
        "WHERE flow = 'ACCOMMODATION' AND state = 'SUCCESS'"
    )
    figures = [
        figure(
            f"accommodation.{word}",
            f"Applications {word}",
            states.get(state, 0),
            drill=records("applications", state=state),
        )
        for state, word in APPLICATION_STATES
    ]
    cells: dict[str | None, int] = {}
    for row in housed_rows:
        cells[row["gender_code"]] = cells.get(row["gender_code"], 0) + row["n"]
    total = sum(cells.values())
    shown, total_ok = common.suppress_split(cells)
    figures.append(
        figure(
            "accommodation.housed",
            "People housed",
            total if total_ok else common.COMPLEMENT,
            drill=records("housed") if total_ok else None,
        )
    )
    for code in sorted(cells, key=lambda c: (c is None, str(c))):
        label = common.CLEARED_LABEL if code is None else labels.get(code, code)
        key = "cleared" if code is None else code
        figures.append(
            figure(f"accommodation.housed.gender.{key}", f"Housed: {label}", shown[code])
        )  # no drill
    figures.append(
        figure(
            "accommodation.revenue",
            "Accommodation revenue",
            int(revenue_paise),
            unit=UNIT_PAISE,
            drill=records("payments", flow="ACCOMMODATION", status="success"),
        )
    )
    return Group(figures)


# --- Accounts ---------------------------------------------------------------------------------------------


def accounts(snap: Snapshot) -> Group:
    rows = list(
        Account.objects.values("role", "participant_type", "state", "security_state").annotate(n=Count("id"))
    )
    participants = [r for r in rows if r["role"] == Role.PARTICIPANT]

    def count(*, where=lambda r: True, among=participants) -> int:
        return sum(r["n"] for r in among if where(r))

    staff = [r for r in rows if r["role"] != Role.PARTICIPANT]

    def people(**params: str):
        return records("accounts", group="participants", **params)

    figures = [
        figure("accounts.participants", "Total participants", count(), drill=people()),
        figure(
            "accounts.nmims",
            "NMIMS participants",
            count(where=lambda r: r["participant_type"] == "NMIMS"),
            drill=people(type="NMIMS"),
        ),
        figure(
            "accounts.external",
            "External participants",
            count(where=lambda r: r["participant_type"] == "EXTERNAL"),
            drill=people(type="EXTERNAL"),
        ),
        figure(
            "accounts.pending_otp",
            "Pending OTP verification",
            count(where=lambda r: r["state"] == "PENDING_OTP"),
            drill=people(state="PENDING_OTP"),
        ),
        figure(
            "accounts.pending_approval",
            "External participants waiting for approval",
            count(where=lambda r: r["state"] == "PENDING_APPROVAL"),
            drill=people(state="PENDING_APPROVAL"),
        ),
        figure(
            "accounts.suspended",
            "Suspended participants",
            count(where=lambda r: r["state"] == "SUSPENDED"),
            drill=people(state="SUSPENDED"),
        ),
        figure(
            "accounts.staff", "Staff accounts", count(among=staff), drill=records("accounts", group="staff")
        ),
        figure(
            "accounts.staff_security_pending",
            "Staff accounts with a security state set",
            count(where=lambda r: r["security_state"] != "NONE", among=staff),
            drill=records("accounts", group="staff", security="set"),
        ),
    ]
    for role in Role:
        if role != Role.PARTICIPANT:
            figures.append(
                figure(
                    f"accounts.role.{role.value}",
                    f"Accounts: {role.label}",
                    count(where=lambda r, role=role: r["role"] == role.value, among=staff),
                    drill=records("accounts", role=role.value),
                )
            )
    return Group(figures)


# --- Operational health -----------------------------------------------------------------------------------


def health(snap: Snapshot) -> Group:
    from datetime import timedelta

    pending_adjustments = AdjustmentRequest.objects.filter(state=RequestState.PENDING_APPROVAL.value).count()
    pending_reversals = ReversalRequest.objects.filter(state=RequestState.PENDING_APPROVAL.value).count()
    holds = Hold.objects.filter(state="ACTIVE").aggregate(
        **{
            name: Count("id", filter=_age_filter("created_at", snap, low, high))
            for name, low, high in HOLD_AGE_BUCKETS
        }
    )
    failed_emails = EmailLog.objects.filter(state=EmailState.FAILED.value).count()
    stale = WebhookReceipt.objects.filter(
        outcome="RECEIVED", received_at__lt=snap.computed_at - timedelta(seconds=STALE_WEBHOOK_SECONDS)
    ).count()
    flagged = indicators.counts_at_default(snap)
    figures = [
        figure(
            "health.pending_adjustments",
            "Manual adjustments waiting for approval",
            pending_adjustments,
            drill=records("requests", kind="adjustment"),
        ),
        figure(
            "health.pending_reversals",
            "Reversals waiting for approval",
            pending_reversals,
            drill=records("requests", kind="reversal"),
        ),
    ]
    figures += [
        figure(
            f"health.holds.{name}",
            f"Active holds: {name.replace('_', ' ')}",
            holds[name],
            drill=records("holds", bucket=name, as_of=snap.iso()),
        )
        for name, _low, _high in HOLD_AGE_BUCKETS
    ]
    figures += [
        figure(
            "health.failed_emails",
            "Failed email deliveries",
            failed_emails,
            drill=records("failed-emails"),
        ),
        figure(
            "health.unprocessed_webhooks",
            "Webhooks received and not processed for 10 minutes",
            stale,
            drill=records("webhooks", as_of=snap.iso()),
        ),
    ]
    figures += flagged
    return Group(figures)


GROUPS = {
    "registrations": registrations,
    "orders": orders,
    "revenue": revenue,
    "coins": coins,
    "predictions": predictions,
    "vendors": vendors,
    "accommodation": accommodation,
    "accounts": accounts,
    "health": health,
    **operations.GROUPS,
    **challenges.GROUPS,
}
