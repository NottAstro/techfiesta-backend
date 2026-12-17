"""The record listings behind every other dashboard figure (FR-ANL-3, AT-ANL-06); redemptions and issued coins
are in `records.py`.

One entry in `DATASETS` per kind of record: the capability of the module that owns the records, the filters it
accepts, and a builder. A listing reconciles with its figure by the figure's unit: a count with the number of
rows; coins and paise with the sum of the listing's `total` column; a percentage with `matched` out of the
rows; a ratio with `total` over the rows.

A participant is named by Unique User ID only; staff by name. No contact detail, SAP ID, gender, free-text
reason or evidence is listed. The housed occupants carry no gender and there is no gender filter (AN-8a).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.db.models import (
    BooleanField,
    Count,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
)
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.access.capabilities import Capability
from apps.accommodation.models import Application, Occupant
from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.attendance.models import AttendanceRecord
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.challenges.models import AssignmentState, ChallengeAssignment
from apps.ledger.models import AdjustmentRequest, Balance, Hold, LedgerEntry, ReversalRequest
from apps.ledger.types import RequestState
from apps.notifications.models import EmailLog, EmailState
from apps.payments.models import Payment, WebhookReceipt
from apps.predictions.hooks import UNRESOLVED_STATES
from apps.predictions.models import Market, MarketState, Stake
from apps.redemption.models import Allocation, InventoryItem
from apps.registrations.models import (
    CapacityReservation,
    OrderLineItem,
    Registration,
    RegistrationOrder,
    Team,
    TeamMembership,
)
from apps.registrations.types import CONFIRMED_STATES, OrderState, RegistrationState, ReservationState
from apps.sidequest.models import Attempt, FirstCompletion, FlagResolution, ProctorFlag

from . import circulation, common, dashboard, indicators, operations

TEXT, COINS, PAISE, COUNT, TIME, FLAG = "text", common.UNIT_COINS, common.UNIT_PAISE, "count", "time", "flag"
UID = "participant__unique_user_id"
PARTICIPANT = ("unique_user_id", "Participant", TEXT)
EVENT = ("event", "Event", TEXT)
PAYMENT_STATES = {  # read filters only: analytics never writes a payment
    "success": Q(state="SUCCESS"),
    "pending": Q(state__in=("INITIATED", "PENDING")),
    "failed": Q(state="FAILED"),
}


class BadFilter(ValueError):
    def __init__(self, message: str, field: str = "as_of") -> None:
        super().__init__(message)
        self.field = field


@dataclass
class Listing:
    rows: Any  # a values() queryset, or a list for the few sets one queryset cannot express
    columns: list[tuple[str, str, str]]  # (key, label, unit)
    total: str | None = None  # the column whose sum is the figure (coins, paise, or a ratio's numerator)
    matched: str | None = None  # the flag column a percentage counts
    shape: Callable[[dict], dict] | None = None

    def total_value(self) -> int | None:
        if self.total is None:
            return None
        if isinstance(self.rows, list):
            return sum(row[self.total] for row in self.rows)
        return int(self.rows.aggregate(n=Sum(self.total))["n"] or 0)

    def matched_value(self) -> int | None:
        return None if self.matched is None else self.rows.filter(**{self.matched: True}).count()

    def row(self, raw: dict) -> dict:
        shaped = raw if self.shape is None else self.shape(raw)
        out = {}
        for key, _label, _unit in self.columns:
            value = shaped[key]
            out[key] = timezone.localtime(value).isoformat() if isinstance(value, datetime) else value
        return out


@dataclass(frozen=True)
class Dataset:
    title: str
    capability: Capability
    build: Callable[[Mapping[str, Any]], Listing]
    filters: Mapping[str, Callable[[str], Any]]
    required: tuple[str, ...] = ()


# --- Filter values ----------------------------------------------------------------------------------------


def one_of(*allowed: str) -> Callable[[str], str]:
    def check(value: str) -> str:
        if value not in allowed:
            raise BadFilter("Not one of: " + ", ".join(allowed) + ".")
        return value

    return check


def matching(pattern: str, example: str) -> Callable[[str], str]:
    compiled = re.compile(pattern, re.ASCII)

    def check(value: str) -> str:
        if not compiled.fullmatch(value):
            raise BadFilter(f"Use a value such as {example}.")
        return value

    return check


def instant(value: str) -> datetime:
    """The `computed_at` of the figure, so an age is judged at the same instant."""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise BadFilter("Use an ISO 8601 date and time.") from None
    if parsed.tzinfo is None or not 2000 <= parsed.year <= 2999:
        raise BadFilter("Use an ISO 8601 date and time with its offset.")
    return parsed


event_ref = matching(r"EV-[0-9A-HJKMNP-TV-Z]{8}", "EV-ABCD2345")
short_text = matching(r"[^\x00-\x1f]{1,40}", "A_CODE")
small_number = matching(r"[0-9]{1,3}", "1")
date_text = matching(r"2[0-9]{3}-[0-9]{2}-[0-9]{2}", "2027-02-01")


def _given(queryset, params, **lookups):
    """Apply each filter that was given: `{parameter: ORM lookup}`."""
    for name, lookup in lookups.items():
        if name in params:
            queryset = queryset.filter(**{lookup: params[name]})
    return queryset


def _aged(queryset, params, buckets):
    if "bucket" not in params:
        return queryset
    if "as_of" not in params:
        raise BadFilter("An age bucket needs the instant it was counted at.")
    low, high = next((low, high) for name, low, high in buckets if name == params["bucket"])
    return queryset.filter(dashboard._age_filter("created_at", common.Snapshot(params["as_of"]), low, high))


# --- Registrations, orders, payments ----------------------------------------------------------------------


def registrations(params) -> Listing:
    rows = Registration.objects.annotate(
        checked_in=Exists(AttendanceRecord.objects.filter(registration_id=OuterRef("pk")))
    )
    rows = _given(rows, params, state="state", event="event__ref", mode="event__participation_mode")
    if params.get("set") == "confirmed":
        rows = rows.filter(state__in=CONFIRMED_STATES)
    return Listing(
        rows.values(
            "ref",
            "state",
            "created_at",
            "checked_in",
            event_code=F("event__ref"),
            mode=F("event__participation_mode"),
            unique_user_id=F(UID),
        ).order_by("-created_at", "-id"),
        [
            ("ref", "Registration", TEXT),
            EVENT,
            ("mode", "Mode", TEXT),
            ("state", "State", TEXT),
            PARTICIPANT,
            ("checked_in", "Checked in", FLAG),
            ("created_at", "Created", TIME),
        ],
        matched="checked_in",
        shape=lambda r: {**r, "event": r["event_code"]},
    )


def orders(params) -> Listing:
    lines = OrderLineItem.objects.filter(order_id=OuterRef("pk"))
    rows = _given(RegistrationOrder.objects.all(), params, state="state")
    if params.get("set") == "paid":
        rows = rows.filter(state__in=dashboard.PAID_ORDER_STATES)
    elif params.get("set") == "with_events":
        rows = rows.filter(Exists(lines))
    counted = lines.values("order_id").annotate(n=Count("id")).values("n")
    return Listing(
        rows.annotate(events=Coalesce(Subquery(counted), 0))
        .values(
            "ref",
            "state",
            "events",
            "total_amount",
            "created_at",
            unique_user_id=F("payer__unique_user_id"),
        )
        .order_by("-created_at", "-id"),
        [
            ("ref", "Order", TEXT),
            ("state", "State", TEXT),
            PARTICIPANT,
            ("events", "Events", COUNT),
            ("total_amount", "Amount", PAISE),
            ("created_at", "Created", TIME),
        ],
        total="events",
    )


def blocked_checkouts(params) -> Listing:
    rows = AuditLog.objects.filter(action=AuditAction.REGISTRATION_CHECKOUT_BLOCKED.value)
    if "event" in params:
        rows = rows.filter(metadata__events__contains=[params["event"]])
    if "code" in params:
        rows = rows.filter(metadata__codes__contains=[params["code"]])
    return Listing(
        rows.values("audit_id", "metadata", "created_at", unique_user_id=F(UID)).order_by(
            "-created_at", "-id"
        ),
        [
            PARTICIPANT,
            ("events", "Events named", TEXT),
            ("codes", "Reasons", TEXT),
            ("created_at", "When", TIME),
            ("audit_id", "Audit record", TEXT),
        ],
        shape=lambda r: {
            **r,
            "audit_id": str(r["audit_id"]),
            "events": ", ".join(r["metadata"].get("events", [])),
            "codes": ", ".join(r["metadata"].get("codes", [])),
        },
    )


def reservations(params) -> Listing:
    rows = _aged(
        CapacityReservation.objects.filter(state=ReservationState.ACTIVE.value),
        params,
        dashboard.RESERVATION_BUCKETS,
    )
    return Listing(
        rows.values(
            "created_at", "expires_at", order_ref=F("order__ref"), event_code=F("event__ref")
        ).order_by("created_at", "id"),
        [("order", "Order", TEXT), EVENT, ("created_at", "Reserved", TIME), ("expires_at", "Expires", TIME)],
        shape=lambda r: {**r, "order": r["order_ref"], "event": r["event_code"]},
    )


def payments(params) -> Listing:
    rows = _given(Payment.objects.filter(flow__in=dashboard.PAYMENT_FLOWS), params, flow="flow")
    if "status" in params:
        rows = rows.filter(PAYMENT_STATES[params["status"]])
    return Listing(
        rows.values(
            "ref", "flow", "state", "amount_paise", "created_at", unique_user_id=F("payer__unique_user_id")
        ).order_by("-created_at", "-id"),
        [
            ("ref", "Payment", TEXT),
            ("flow", "Flow", TEXT),
            ("state", "State", TEXT),
            PARTICIPANT,
            ("amount_paise", "Amount", PAISE),
            ("created_at", "Created", TIME),
        ],
        total="amount_paise",
    )


def event_fees(params) -> Listing:
    rows = _given(
        OrderLineItem.objects.filter(order__state__in=dashboard.PAID_ORDER_STATES), params, event="event__ref"
    )
    return Listing(
        rows.values(
            "fee_amount",
            "created_at",
            order_ref=F("order__ref"),
            event_code=F("event__ref"),
            unique_user_id=F("order__payer__unique_user_id"),
        ).order_by("-created_at", "-id"),
        [
            ("order", "Order", TEXT),
            EVENT,
            PARTICIPANT,
            ("fee_amount", "Fee", PAISE),
            ("created_at", "Created", TIME),
        ],
        total="fee_amount",
        shape=lambda r: {**r, "order": r["order_ref"], "event": r["event_code"]},
    )


# --- Coins ------------------------------------------------------------------------------------------------


def ledger(params) -> Listing:
    """Entries on the circulation report's own lines. Removed coins are shown positive; purchased is top-ups
    less their reversals, so a reversal is negative there (FR-TOP-25)."""
    removed = tuple(k for k, (_label, side) in circulation.LINES.items() if side == circulation.REMOVED)
    if "line" in params:
        wanted, sign = (params["line"],), -1 if params["line"] in removed else 1
    elif params.get("set") == "removed":
        wanted, sign = removed, -1
    elif params.get("set") == "purchased":
        wanted, sign = circulation.PURCHASED_LINES, 1
    elif params.get("set") == "earned":  # everything issued except top-ups
        wanted, sign = tuple(k for k in circulation.ISSUED_LINES if k != "topup"), 1
    else:
        raise BadFilter("Choose a set or a line.", "set")

    def shape(r: dict) -> dict:
        line = circulation.line_for(r["type"], r["direction"])
        return {**r, "route": circulation.LINES[line][0]}

    return Listing(
        LedgerEntry.objects.filter(circulation.lines_filter(wanted))
        .annotate(coins=F("balance_effect") * Value(sign))
        .values("ref", "type", "direction", "coins", "created_at", unique_user_id=F(UID))
        .order_by("-created_at", "-id"),
        [
            ("ref", "Transaction", TEXT),
            PARTICIPANT,
            ("route", "Route", TEXT),
            ("type", "Type", TEXT),
            ("coins", "Coins", COINS),
            ("created_at", "When", TIME),
        ],
        total="coins",
        shape=shape,
    )


def balances(params) -> Listing:
    coins = {"balance": F("balance"), "held": F("held"), "spendable": F("balance") - F("held")}
    rows = Balance.objects.annotate(coins=coins[params["measure"]]).exclude(coins=0)
    return Listing(
        rows.values("balance", "held", "coins", unique_user_id=F(UID)).order_by("-coins", "participant_id"),
        [
            PARTICIPANT,
            ("balance", "Balance", COINS),
            ("held", "Held", COINS),
            ("coins", "Counted here", COINS),
        ],
        total="coins",
    )


def holds(params) -> Listing:
    rows = _given(Hold.objects.filter(state="ACTIVE"), params, kind="kind")
    rows = _aged(rows, params, dashboard.HOLD_AGE_BUCKETS)
    return Listing(
        rows.values("ref", "kind", "amount", "created_at", unique_user_id=F(UID)).order_by(
            "created_at", "id"
        ),
        [
            ("ref", "Hold", TEXT),
            ("kind", "Type", TEXT),
            PARTICIPANT,
            ("amount", "Coins", COINS),
            ("created_at", "Held since", TIME),
        ],
        total="amount",
    )


def requests(params) -> Listing:
    model = AdjustmentRequest if params["kind"] == "adjustment" else ReversalRequest
    return Listing(
        model.objects.filter(state=RequestState.PENDING_APPROVAL.value)
        .values("ref", "amount", "created_at", unique_user_id=F(UID))
        .order_by("created_at", "id"),
        [
            ("ref", "Request", TEXT),
            PARTICIPANT,
            ("amount", "Coins", COINS),
            ("created_at", "Requested", TIME),
        ],
        total="amount",
    )


# --- Stock, predictions -----------------------------------------------------------------------------------


def stock(params) -> Listing:
    """The pools behind the low-stock, out-of-stock and inventory-value figures: a PLATFORM item is one pool,
    a PER_VENDOR item one pool per active allocation. A list: two tables, a festival's worth of rows."""
    platform = InventoryItem.objects.filter(archived_at__isnull=True, stock_scope="PLATFORM")
    per_vendor = Allocation.objects.filter(
        active=True, item__archived_at__isnull=True, item__stock_scope="PER_VENDOR"
    )
    if params.get("set") == "low":
        platform = platform.filter(stock_remaining__lt=F("low_stock_threshold"))
        per_vendor = per_vendor.filter(stock_remaining__lt=F("item__low_stock_threshold"))
    elif params.get("set") == "out":
        platform = platform.filter(stock_remaining=0)
        per_vendor = per_vendor.filter(stock_remaining=0)
    pools = [
        {
            "item": row["ref"],
            "item_name": row["name"],
            "stall": None,
            "stock_remaining": row["stock_remaining"],
            "price_coins": row["price_coins"],
        }
        for row in platform.values("ref", "name", "stock_remaining", "price_coins")
    ]
    pools += [
        {
            "item": row["item__ref"],
            "item_name": row["item__name"],
            "stall": row["vendor__ref"],
            "stock_remaining": row["stock_remaining"],
            "price_coins": row["item__price_coins"],
        }
        for row in per_vendor.values(
            "item__ref", "item__name", "vendor__ref", "stock_remaining", "item__price_coins"
        )
    ]
    pools = [{**p, "coins": p["stock_remaining"] * p["price_coins"]} for p in pools]
    pools.sort(key=lambda p: (p["item_name"], p["item"], p["stall"] or ""))
    return Listing(
        pools,
        [
            ("item", "Item", TEXT),
            ("item_name", "Name", TEXT),
            ("stall", "Stall", TEXT),
            ("stock_remaining", "Remaining", COUNT),
            ("price_coins", "Price", COINS),
            ("coins", "Value", COINS),
        ],
        total="coins",
    )


def markets(params) -> Listing:
    rows = Market.objects.all()
    wanted = params.get("set")
    if wanted == "unresolved":
        rows = rows.filter(state__in=UNRESOLVED_STATES)
    elif wanted == "open":
        rows = rows.filter(state=MarketState.OPEN.value)
    elif wanted == "settled":
        rows = rows.filter(state=MarketState.SETTLED.value)
    return Listing(
        rows.values("ref", "question", "state", "closes_at", event_code=F("event__ref")).order_by(
            "-created_at", "-id"
        ),
        [
            ("ref", "Market", TEXT),
            EVENT,
            ("question", "Question", TEXT),
            ("state", "State", TEXT),
            ("closes_at", "Closes", TIME),
        ],
        shape=lambda r: {**r, "event": r["event_code"]},
    )


def stakes(params) -> Listing:
    return Listing(
        Stake.objects.values(
            "ref", "amount", "state", "placed_at", market_ref=F("market__ref"), unique_user_id=F(UID)
        ).order_by("-placed_at", "-id"),
        [
            ("ref", "Stake", TEXT),
            ("market", "Market", TEXT),
            PARTICIPANT,
            ("amount", "Coins", COINS),
            ("state", "State", TEXT),
            ("placed_at", "Placed", TIME),
        ],
        total="amount",
        shape=lambda r: {**r, "market": r["market_ref"]},
    )


# --- Accommodation, accounts, operations ------------------------------------------------------------------


def applications(params) -> Listing:
    rows = _given(Application.objects.all(), params, state="state")
    return Listing(
        rows.values("ref", "state", "created_at", unique_user_id=F("applicant__unique_user_id")).order_by(
            "-created_at", "-id"
        ),
        [
            ("ref", "Application", TEXT),
            ("state", "State", TEXT),
            PARTICIPANT,
            ("created_at", "Applied", TIME),
        ],
    )


def housed(params) -> Listing:
    rows = Occupant.objects.filter(
        application__state__in=("CONFIRMED", "COMPLETED"), released_at__isnull=True
    )
    return Listing(
        rows.values(
            application_ref=F("application__ref"), unique_user_id=F("account__unique_user_id")
        ).order_by("application_id", "id"),
        [("application", "Application", TEXT), PARTICIPANT],
        shape=lambda r: {**r, "application": r["application_ref"]},
    )


def accounts(params) -> Listing:
    rows = Account.objects.all()
    if params.get("group") == "participants":
        rows = rows.filter(role=Role.PARTICIPANT)
    elif params.get("group") == "staff":
        rows = rows.exclude(role=Role.PARTICIPANT)
    rows = _given(rows, params, role="role", state="state", type="participant_type")
    if params.get("security") == "set":
        rows = rows.exclude(security_state="NONE")

    def shape(r: dict) -> dict:
        is_staff = r["role"] != Role.PARTICIPANT
        return {**r, "account": r["id"], "staff_name": r["full_name"] if is_staff else None}

    return Listing(
        rows.values(
            "id",
            "unique_user_id",
            "full_name",
            "role",
            "participant_type",
            "state",
            "security_state",
            "created_at",
        ).order_by("-created_at", "-id"),
        [
            ("account", "Account number", COUNT),
            PARTICIPANT,
            ("staff_name", "Staff name", TEXT),
            ("role", "Role", TEXT),
            ("participant_type", "Type", TEXT),
            ("state", "State", TEXT),
            ("security_state", "Security state", TEXT),
            ("created_at", "Created", TIME),
        ],
        shape=shape,
    )


def failed_emails(params) -> Listing:
    """No recipient address: the email log has it, under its own screen."""
    return Listing(
        EmailLog.objects.filter(state=EmailState.FAILED.value)
        .values("id", "template", "trigger", "attempts", "created_at")
        .order_by("-created_at", "-id"),
        [
            ("id", "Email number", COUNT),
            ("template", "Template", TEXT),
            ("trigger", "Trigger", TEXT),
            ("attempts", "Attempts", COUNT),
            ("created_at", "Created", TIME),
        ],
    )


def webhooks(params) -> Listing:
    cutoff = params["as_of"] - timedelta(seconds=dashboard.STALE_WEBHOOK_SECONDS)
    return Listing(
        WebhookReceipt.objects.filter(outcome="RECEIVED", received_at__lt=cutoff)
        .values("id", "provider", "event_kind", "payment_ref", "received_at")
        .order_by("received_at", "id"),
        [
            ("id", "Receipt number", COUNT),
            ("provider", "Provider", TEXT),
            ("event_kind", "Event", TEXT),
            ("payment_ref", "Payment", TEXT),
            ("received_at", "Received", TIME),
        ],
    )


def indicator(params) -> Listing:
    """Every participant-period (or outlier) the indicator figure counts, in the figure's own window."""
    window = common.window_from(params)
    kind = params["kind"]
    return Listing(
        indicators.rows_of(kind, window, indicators.DEFAULT_THRESHOLDS[kind], limit=None),
        [
            PARTICIPANT,
            ("stall", "Stall", TEXT),
            ("staff_name", "Staff name", TEXT),
            ("period", "Period", TEXT),
            ("count", "Count", COUNT),
        ],
        shape=lambda r: {**r, "staff_name": r["actor"]["name"] if "actor" in r else None},
    )


# --- Teams, attendance, SideQuest -------------------------------------------------------------------------


def teams(params) -> Listing:
    rows = Team.objects.all()
    mine = Registration.objects.filter(team_id=OuterRef("pk"))
    wanted = params.get("set")
    if wanted == "live":
        rows = rows.filter(Exists(mine.exclude(state__in=("CANCELLED", "VOID"))))
    elif wanted == "confirmed":
        rows = rows.filter(Exists(mine.filter(state__in=CONFIRMED_STATES)))
    elif wanted == "at_risk":
        if "as_of" not in params:
            raise BadFilter("Teams at risk need the instant they were counted at.")
        rows = rows.filter(pk__in=operations.at_risk_ids(params["as_of"]))
    return Listing(
        rows.values(
            "ref", "created_at", event_code=F("event__ref"), leader_uid=F("leader__unique_user_id")
        ).order_by("-created_at", "-id"),
        [("ref", "Team", TEXT), EVENT, ("leader", "Leader", TEXT), ("created_at", "Created", TIME)],
        shape=lambda r: {**r, "event": r["event_code"], "leader": r["leader_uid"]},
    )


def invitations(params) -> Listing:
    return Listing(
        TeamMembership.objects.filter(state="INVITED")
        .values(
            "ref",
            "invited_at",
            team_ref=F("team__ref"),
            event_code=F("event__ref"),
            unique_user_id=F("account__unique_user_id"),
        )
        .order_by("invited_at", "id"),
        [
            ("ref", "Invitation", TEXT),
            ("team", "Team", TEXT),
            EVENT,
            PARTICIPANT,
            ("invited_at", "Invited", TIME),
        ],
        shape=lambda r: {**r, "team": r["team_ref"], "event": r["event_code"]},
    )


def check_ins(params) -> Listing:
    rows = _given(
        AttendanceRecord.objects.filter(registration__state__in=CONFIRMED_STATES),
        params,
        event="event__ref",
        method="method",
    )
    return Listing(
        rows.values(
            "ref",
            "method",
            "attended_at",
            event_code=F("event__ref"),
            registration_ref=F("registration__ref"),
            unique_user_id=F(UID),
        ).order_by("-attended_at", "-id"),
        [
            ("ref", "Check-in", TEXT),
            EVENT,
            ("registration", "Registration", TEXT),
            PARTICIPANT,
            ("method", "Method", TEXT),
            ("attended_at", "Attended", TIME),
        ],
        shape=lambda r: {**r, "event": r["event_code"], "registration": r["registration_ref"]},
    )


def attempts(params) -> Listing:
    """Every attempt, or one tier's. `measure` marks the attempts a rate counts, out of all of them."""
    rows = _given(Attempt.objects.all(), params, tier="tier__code")
    columns = [
        ("ref", "Attempt", TEXT),
        PARTICIPANT,
        ("tier", "Tier", TEXT),
        ("state", "State", TEXT),
        ("festival_day", "Day", COUNT),
        ("started_at", "Started", TIME),
    ]
    fields = ["ref", "state", "festival_day", "started_at"]
    matched = None
    if "measure" in params:
        counted = {
            "approved": Q(state__in=operations.APPROVED_STATES),
            "disqualified": Q(state="DISQUALIFIED"),
            "flagged": Q(Exists(ProctorFlag.objects.filter(attempt_id=OuterRef("pk")))),
        }[params["measure"]]
        rows = rows.annotate(counted=ExpressionWrapper(counted, output_field=BooleanField()))
        columns.append(("counted", f"Counted as {params['measure']}", FLAG))
        fields.append("counted")
        matched = "counted"
    return Listing(
        rows.values(*fields, tier_code=F("tier__code"), unique_user_id=F(UID)).order_by("-started_at", "-id"),
        columns,
        matched=matched,
        shape=lambda r: {**r, "tier": r["tier_code"]},
    )


def participant_days(params) -> Listing:
    """One row per participant and festival day with attempts: "active participants", and the denominator of
    "attempts per active participant per day"."""
    rows = _given(Attempt.objects.all(), params, day="festival_day")
    return Listing(
        rows.values("festival_day", "participant_id", unique_user_id=F(UID))
        .annotate(attempts=Count("id"))
        .order_by("festival_day", "participant_id"),
        [("festival_day", "Day", COUNT), PARTICIPANT, ("attempts", "Attempts", COUNT)],
        total="attempts",
    )


def unresolved_flags(params) -> Listing:
    rows = ProctorFlag.objects.filter(~Exists(FlagResolution.objects.filter(flag_id=OuterRef("pk"))))
    return Listing(
        rows.values("ref", "observation", "created_at", attempt_ref=F("attempt__ref")).order_by(
            "created_at", "id"
        ),
        [
            ("ref", "Flag", TEXT),
            ("attempt", "Attempt", TEXT),
            ("observation", "Observation", TEXT),
            ("created_at", "Raised", TIME),
        ],
        shape=lambda r: {**r, "attempt": r["attempt_ref"]},
    )


def first_completions(params) -> Listing:
    return Listing(
        FirstCompletion.objects.filter(reward_posted=True)
        .values("decided_at", attempt_ref=F("attempt__ref"), unique_user_id=F(UID))
        .order_by("-decided_at", "participant_id"),
        [("attempt", "Attempt", TEXT), PARTICIPANT, ("decided_at", "Decided", TIME)],
        shape=lambda r: {**r, "attempt": r["attempt_ref"]},
    )


# --- Challenges -------------------------------------------------------------------------------------------


def challenge_assignments(params) -> Listing:
    """Every assignment, or one state's or set's. "Accepted" is every acceptance ever made; `completed` marks
    the ones the completion rate counts. No evidence, failure or verification reason is listed."""
    done = (AssignmentState.COMPLETED, AssignmentState.REWARDED)
    rows = _given(ChallengeAssignment.objects.all(), params, state="state")
    if params.get("set") == "accepted":
        rows = rows.filter(accepted_at__isnull=False)
    elif params.get("set") == "completed":
        rows = rows.filter(state__in=done)
    return Listing(
        rows.annotate(completed=ExpressionWrapper(Q(state__in=done), output_field=BooleanField()))
        .values(
            "ref",
            "state",
            "festival_day",
            "assigned_at",
            "accepted_at",
            "completed",
            challenge=F("definition__ref"),
            unique_user_id=F(UID),
        )
        .order_by("-assigned_at", "-id"),
        [
            ("ref", "Assignment", TEXT),
            PARTICIPANT,
            ("challenge", "Challenge", TEXT),
            ("festival_day", "Day", COUNT),
            ("state", "State", TEXT),
            ("assigned_at", "Assigned", TIME),
            ("accepted_at", "Accepted", TIME),
            ("completed", "Completed", FLAG),
        ],
        matched="completed",
    )


def _names(buckets) -> tuple[str, ...]:
    return tuple(item[0] for item in buckets)


C = Capability
DATASETS: dict[str, Dataset] = {
    "registrations": Dataset(
        "Registrations",
        C.VIEW_EVENTS,
        registrations,
        {
            "state": one_of(*(s.value for s in RegistrationState)),
            "set": one_of("confirmed"),
            "mode": one_of("SOLO", "TEAM"),
            "event": event_ref,
        },
    ),
    "orders": Dataset(
        "Orders",
        C.VIEW_EVENTS,
        orders,
        {"state": one_of(*(s.value for s in OrderState)), "set": one_of("paid", "with_events")},
    ),
    "blocked-checkouts": Dataset(
        "Blocked checkouts",
        C.VIEW_FULL_AUDIT,
        blocked_checkouts,
        {"event": event_ref, "code": short_text},
    ),
    "reservations": Dataset(
        "Active capacity reservations",
        C.VIEW_EVENTS,
        reservations,
        {"bucket": one_of(*_names(dashboard.RESERVATION_BUCKETS)), "as_of": instant},
    ),
    "payments": Dataset(
        "Payments",
        C.MANAGE_RECONCILIATION,
        payments,
        {"flow": one_of(*dashboard.PAYMENT_FLOWS), "status": one_of(*PAYMENT_STATES)},
    ),
    "event-fees": Dataset("Fees of paid orders", C.MANAGE_RECONCILIATION, event_fees, {"event": event_ref}),
    "ledger": Dataset(
        "Coin ledger entries",
        C.VIEW_COIN_LEDGER,
        ledger,
        {"line": one_of(*circulation.LINES), "set": one_of("removed", "purchased", "earned")},
    ),
    "balances": Dataset(
        "Coin balances",
        C.VIEW_COIN_LEDGER,
        balances,
        {"measure": one_of("balance", "held", "spendable")},
        required=("measure",),
    ),
    "holds": Dataset(
        "Active holds",
        C.VIEW_COIN_LEDGER,
        holds,
        {
            "kind": one_of("PREDICTION", "REDEMPTION"),
            "bucket": one_of(*_names(dashboard.HOLD_AGE_BUCKETS)),
            "as_of": instant,
        },
    ),
    "requests": Dataset(
        "Requests waiting for approval",
        C.ADJUST_COINS,
        requests,
        {"kind": one_of("adjustment", "reversal")},
        required=("kind",),
    ),
    "stock": Dataset("Stock pools", C.MANAGE_INVENTORY, stock, {"set": one_of("low", "out")}),
    "markets": Dataset(
        "Prediction markets", C.MANAGE_PREDICTIONS, markets, {"set": one_of("open", "unresolved", "settled")}
    ),
    "stakes": Dataset("Stakes", C.MANAGE_PREDICTIONS, stakes, {}),
    "applications": Dataset(
        "Accommodation applications",
        C.MANAGE_ACCOMMODATION,
        applications,
        {"state": one_of(*(state for state, _word in dashboard.APPLICATION_STATES))},
    ),
    "housed": Dataset("People housed", C.MANAGE_ACCOMMODATION, housed, {}),
    "accounts": Dataset(
        "Accounts",
        C.CREATE_STAFF_ACCOUNT,
        accounts,
        {
            "group": one_of("participants", "staff"),
            "role": one_of(*Role.values),
            "state": one_of(*AccountState.values),
            "type": one_of(*ParticipantType.values),
            "security": one_of("set"),
        },
    ),
    "failed-emails": Dataset("Failed email deliveries", C.VIEW_FULL_AUDIT, failed_emails, {}),
    "webhooks": Dataset(
        "Webhooks not processed",
        C.MANAGE_RECONCILIATION,
        webhooks,
        {"as_of": instant},
        required=("as_of",),
    ),
    "indicator": Dataset(
        "Indicator rows",
        C.VIEW_ANALYTICS,
        indicator,
        {"kind": one_of(*indicators.KINDS), "from": date_text, "to": date_text},
        required=("kind", "from", "to"),
    ),
    "teams": Dataset(
        "Teams",
        C.VIEW_TEAM_ROSTERS,
        teams,
        {"set": one_of("live", "confirmed", "at_risk"), "as_of": instant},
    ),
    "invitations": Dataset("Invitations outstanding", C.VIEW_TEAM_ROSTERS, invitations, {}),
    "check-ins": Dataset(
        "Check-ins",
        C.VIEW_ATTENDANCE,
        check_ins,
        {"event": event_ref, "method": one_of(*_names(operations.METHODS))},
    ),
    "attempts": Dataset(
        "SideQuest attempts",
        C.VIEW_ATTEMPTS,
        attempts,
        {"tier": short_text, "measure": one_of("approved", "flagged", "disqualified")},
    ),
    "participant-days": Dataset(
        "Active participants by day", C.VIEW_ATTEMPTS, participant_days, {"day": small_number}
    ),
    "unresolved-flags": Dataset("Unresolved flags", C.VIEW_ATTEMPTS, unresolved_flags, {}),
    "first-completions": Dataset("First-completion rewards", C.VIEW_ATTEMPTS, first_completions, {}),
    "challenge-assignments": Dataset(
        "Challenge assignments",
        C.VIEW_CHALLENGE_ASSIGNMENTS,
        challenge_assignments,
        {"state": one_of(*AssignmentState.values), "set": one_of("accepted", "completed")},
    ),
}
