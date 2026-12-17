# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""One function per export kind (RC-6, B-6 "minimum necessary"; FR-ANL-21).

Each kind declares its exact columns, parses its own query parameters (an unknown parameter is refused) and
builds one parameterised SELECT that returns at most `limit` rows (`closeout_report` instead flattens one
stored report). No kind reads a welfare value (medical, accessibility, emergency contact), a mobile number, a
SAP ID, a year, a gender, an ID document, a gateway signature or a raw body, and `attempts` never reads an
answer, a photograph, a handle, evidence or a note; `challenges` never reads evidence or a reviewer's reason.

`COLUMNS_VERSION` is recorded in the audit row, so a later change of a kind's columns is visible there."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone

from apps.accounts.models import AccountState, ParticipantType
from apps.ledger.types import EntryType
from apps.registrations.types import RegistrationState

from ..errors import invalid
from ..models import CloseoutEvent
from ..types import EXPORT_WINDOW_DAYS, FLOWS, EventKind

COLUMNS_VERSION = 1
_EVENT_REF = re.compile(r"^EV-[0-9A-HJKMNP-TV-Z]{8}\Z", re.ASCII)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z", re.ASCII)
_ID = re.compile(r"^[1-9][0-9]{0,8}\Z", re.ASCII)


@dataclass(frozen=True)
class Kind:
    name: str
    columns: tuple[str, ...]
    allowed: frozenset[str]
    parse: Callable[[dict[str, str]], dict[str, object]]
    query: Callable[[dict[str, object], int], tuple[str, list]] | None
    window_required: bool = False
    rows: Callable[[dict[str, object], int], list] | None = None  # instead of `query`


# --- parameter helpers --------------------------------------------------------------------------------------


def _choice(params: dict[str, str], name: str, allowed: set[str]) -> str | None:
    value = params.get(name)
    if value is None or value == "":
        return None
    if value not in allowed:
        raise invalid(name, "Not a recognised value.")
    return value


def _event(params: dict[str, str]) -> str | None:
    value = params.get("event")
    if value is None or value == "":
        return None
    if not _EVENT_REF.fullmatch(value):
        raise invalid("event", "Must be an event reference.")
    return value


def _day(params: dict[str, str], name: str) -> date:
    value = params.get(name)
    if value is None or not _DATE.fullmatch(value):
        raise invalid(name, "Send the date as YYYY-MM-DD.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise invalid(name, "Send a real date as YYYY-MM-DD.") from None


def _window(params: dict[str, str]) -> dict[str, object]:
    """`from` and `to` (Asia/Kolkata calendar dates, inclusive), at most 31 days: a festival-scale ledger fits."""
    start, end = _day(params, "from"), _day(params, "to")
    if end < start:
        raise invalid("to", "The end date is before the start date.")
    if (end - start).days + 1 > EXPORT_WINDOW_DAYS:
        raise invalid("to", f"Choose at most {EXPORT_WINDOW_DAYS} days.")
    zone = timezone.get_current_timezone()
    return {
        "from": start,
        "to": end,
        "_start": timezone.make_aware(datetime.combine(start, time.min), zone),
        "_end": timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min), zone),
    }


def describe(filters: dict[str, object]) -> dict[str, str]:
    """The filters as plain strings for the audit row: ids and dates only (keys starting `_` are internal)."""
    return {
        k: v.isoformat() if hasattr(v, "isoformat") else str(v)
        for k, v in filters.items()
        if not k.startswith("_")
    }


# --- registrations ------------------------------------------------------------------------------------------


def _registrations_parse(params):
    return {
        "event": _event(params),
        "state": _choice(params, "state", {s.value for s in RegistrationState}),
    }


def _registrations_query(filters, limit):
    where, args = ["TRUE"], []
    if filters["event"]:
        where.append("e.ref = %s")
        args.append(filters["event"])
    if filters["state"]:
        where.append("r.state = %s")
        args.append(filters["state"])
    return (
        "SELECT r.ref, e.ref, e.title, e.participation_mode, a.unique_user_id, a.full_name, r.state, "
        "r.is_paid, r.paid_at, o.ref, r.created_at "
        "FROM registrations_registration r "
        "JOIN events_registerableevent e ON e.id = r.event_id "
        "JOIN accounts_account a ON a.id = r.participant_id "
        "JOIN registrations_registrationorder o ON o.id = r.order_id "
        f"WHERE {' AND '.join(where)} ORDER BY r.id LIMIT %s",  # noqa: S608
        [*args, limit],
    )


# --- participants -------------------------------------------------------------------------------------------


def _participants_parse(params):
    return {
        "participant_type": _choice(params, "participant_type", {t.value for t in ParticipantType}),
        "state": _choice(params, "state", {s.value for s in AccountState}),
    }


def _participants_query(filters, limit):
    where, args = ["a.role = 'PARTICIPANT'"], []
    if filters["participant_type"]:
        where.append("a.participant_type = %s")
        args.append(filters["participant_type"])
    if filters["state"]:
        where.append("a.state = %s")
        args.append(filters["state"])
    return (
        "SELECT a.unique_user_id, a.full_name, a.email, a.participant_type, c.name, a.state, a.created_at "
        "FROM accounts_account a LEFT JOIN festival_campus c ON c.id = a.campus_id "
        f"WHERE {' AND '.join(where)} ORDER BY a.id LIMIT %s",  # noqa: S608
        [*args, limit],
    )


# --- payments -----------------------------------------------------------------------------------------------


def _payments_parse(params):
    flow = _choice(params, "flow", set(FLOWS))
    if flow is None:
        raise invalid("flow", "Choose REGISTRATION, TOPUP or ACCOMMODATION.")
    return {"flow": flow, **_window(params)}


def _payments_query(filters, limit):
    return (
        "SELECT p.ref, p.flow, p.target_type, COALESCE(o.ref, t.ref, ap.ref), p.amount_paise, p.currency, "
        "p.state, p.terminal_reason, p.applied_outcome, p.provider, p.gateway_order_id, "
        "p.gateway_payment_id, p.created_at, p.state_changed_at, a.unique_user_id "
        "FROM payments_payment p JOIN accounts_account a ON a.id = p.payer_id "
        "LEFT JOIN registrations_registrationorder o "
        "ON p.target_type = 'REGISTRATION_ORDER' AND o.id = p.target_id "
        "LEFT JOIN topups_topup t ON p.target_type = 'TOPUP' AND t.id = p.target_id "
        "LEFT JOIN accommodation_application ap "
        "ON p.target_type = 'ACCOMMODATION_APPLICATION' AND ap.id = p.target_id "
        "WHERE p.flow = %s AND p.created_at >= %s AND p.created_at < %s ORDER BY p.created_at, p.id LIMIT %s",
        [filters["flow"], filters["_start"], filters["_end"], limit],
    )


# --- ledger -------------------------------------------------------------------------------------------------


def _ledger_parse(params):
    return {"type": _choice(params, "type", {t.value for t in EntryType}), **_window(params)}


def _ledger_query(filters, limit):
    where, args = ["e.created_at >= %s", "e.created_at < %s"], [filters["_start"], filters["_end"]]
    if filters["type"]:
        where.append("e.type = %s")
        args.append(filters["type"])
    return (
        "SELECT e.ref, a.unique_user_id, e.seq, e.type, e.direction, e.amount, e.shortfall, e.balance_after, "
        "e.held_after, e.reason, e.actor_type, s.unique_user_id, l.ref, e.source_type, e.source_id, e.created_at "
        "FROM ledger_ledgerentry e JOIN accounts_account a ON a.id = e.participant_id "
        "LEFT JOIN accounts_account s ON s.id = e.actor_id "
        "LEFT JOIN ledger_ledgerentry l ON l.id = e.linked_entry_id "
        f"WHERE {' AND '.join(where)} ORDER BY e.created_at, e.id LIMIT %s",  # noqa: S608
        [*args, limit],
    )


# --- predictions --------------------------------------------------------------------------------------------


def _predictions_parse(params):
    return {"event": _event(params)}


def _predictions_query(filters, limit):
    where, args = ["TRUE"], []
    if filters["event"]:
        where.append("e.ref = %s")
        args.append(filters["event"])
    return (
        "SELECT m.ref, e.ref, m.question, m.state, m.resolution, o.label, count(s.id), "
        "coalesce(sum(s.amount), 0), "
        "coalesce(sum(s.amount) FILTER (WHERE s.state IN ('WON', 'RETURNED')), 0), "
        "coalesce(sum(s.amount) FILTER (WHERE s.state = 'LOST'), 0), "
        "coalesce(sum(s.bonus_amount), 0) "
        "FROM predictions_market m JOIN events_registerableevent e ON e.id = m.event_id "
        "JOIN predictions_outcome o ON o.market_id = m.id "
        "LEFT JOIN predictions_stake s ON s.outcome_id = o.id "
        f"WHERE {' AND '.join(where)} GROUP BY m.id, e.ref, o.id ORDER BY m.id, o.position LIMIT %s",  # noqa: S608
        [*args, limit],
    )


# --- attendance ---------------------------------------------------------------------------------------------


def _attendance_parse(params):
    event = _event(params)
    if event is None:
        raise invalid("event", "Choose the event.")
    return {"event": event}


def _attendance_query(filters, limit):
    return (
        "SELECT g.ref, a.unique_user_id, a.full_name, r.attended_at, r.method "
        "FROM attendance_attendancerecord r "
        "JOIN registrations_registration g ON g.id = r.registration_id "
        "JOIN accounts_account a ON a.id = r.participant_id "
        "JOIN events_registerableevent e ON e.id = r.event_id "
        "WHERE e.ref = %s ORDER BY r.id LIMIT %s",
        [filters["event"], limit],
    )


# --- SideQuest attempts -------------------------------------------------------------------------------------


def _attempts_parse(params):
    activity = params.get("activity") or None
    if activity is not None and not _ID.fullmatch(activity):
        raise invalid("activity", "Must be an activity id.")
    return {"activity": activity, **_window(params)}


def _attempts_query(filters, limit):
    where, args = ["t.created_at >= %s", "t.created_at < %s"], [filters["_start"], filters["_end"]]
    if filters["activity"]:
        where.append("t.activity_id = %s")
        args.append(int(filters["activity"]))
    return (
        "SELECT t.ref, a.unique_user_id, q.title, d.code, t.state, s.unique_user_id, coalesce(f.n, 0), "
        "t.created_at "
        "FROM sidequest_attempt t "
        "JOIN accounts_account a ON a.id = t.participant_id "
        "JOIN sidequest_questactivity q ON q.id = t.activity_id "
        "JOIN sidequest_difficultytier d ON d.id = t.tier_id "
        "LEFT JOIN accounts_account s ON s.id = t.reviewed_by_id "
        "LEFT JOIN (SELECT attempt_id, count(*) AS n FROM sidequest_proctorflag GROUP BY attempt_id) f "
        "ON f.attempt_id = t.id "
        f"WHERE {' AND '.join(where)} ORDER BY t.created_at, t.id LIMIT %s",  # noqa: S608
        [*args, limit],
    )


# --- challenge assignments ----------------------------------------------------------------------------------


def _challenges_query(filters, limit):
    return (
        "SELECT c.ref, a.unique_user_id, c.terms_snapshot->>'ref', c.terms_snapshot->>'name', c.festival_day, "
        "c.state, f.amount, r.amount, c.assigned_at, c.accepted_at, c.completed_at, c.closed_at "
        "FROM challenges_challengeassignment c JOIN accounts_account a ON a.id = c.participant_id "
        "LEFT JOIN ledger_ledgerentry f ON f.id = c.acceptance_fee_entry_id "
        "LEFT JOIN ledger_ledgerentry r ON r.id = c.reward_entry_id "
        "WHERE c.assigned_at >= %s AND c.assigned_at < %s ORDER BY c.assigned_at, c.id LIMIT %s",
        [filters["_start"], filters["_end"], limit],
    )


# --- the close-out report (plan 4.14b B.5.4) ----------------------------------------------------------------


def _closeout_parse(params):
    seq = params.get("seq")
    if seq is None or not _ID.fullmatch(seq):
        raise invalid("seq", "Send the number of a close in the history.")
    return {"seq": seq}


def _flatten(prefix: str, value: object) -> list[tuple[str, object]]:
    if isinstance(value, dict):
        return [
            row
            for key in sorted(value)
            for row in _flatten(f"{prefix}.{key}" if prefix else str(key), value[key])
        ]
    if isinstance(value, list):
        return [row for n, item in enumerate(value, 1) for row in _flatten(f"{prefix}.{n}", item)]
    return [(prefix, "" if value is None else value)]


def _closeout_rows(filters, limit):
    """One stored CLOSED report as (section, item, field, value). It holds refs, codes and counts only; check
    refs, details and notes are left out."""
    event = CloseoutEvent.objects.filter(seq=int(filters["seq"]), kind=EventKind.CLOSED.value).first()
    if event is None:
        raise invalid("seq", "That is not a close in the history.")
    report = event.report
    rows = [
        ("report", "", "seq", event.seq),
        ("report", "", "report_sha256", event.report_sha256),
        ("report", "", "computed_at", report.get("computed_at", "")),
    ]
    for check in report.get("checks", []):
        rows.append(("check", check["id"], "status", check["status"]))
        rows.append(("check", check["id"], "code", check.get("code", "")))
        rows.extend(("check", check["id"], name, v) for name, v in _flatten("count", check.get("counts", {})))
    for flow, figures in sorted(report.get("flows", {}).items()):
        rows.extend(("flow", flow, name, v) for name, v in _flatten("", figures))
    for item in report.get("outstanding", []):
        rows.extend(
            ("outstanding", item["subject_key"], name, "" if item.get(name) is None else item[name])
            for name in ("class", "disposition", "acknowledged_at")
        )
    for item in report.get("reversal_waivers", []):
        rows.extend(
            ("reversal_waiver", item["reversal_due"], name, item[name])
            for name in ("reversal_request_ref", "transaction_id", "coins", "waived_at")
        )
    for section in ("counts", "circulation", "holds", "markets", "shortfalls", "vendors", "events"):
        rows.extend((section, "", name, v) for name, v in _flatten("", report.get(section) or {}))
    return rows[:limit]


KINDS: dict[str, Kind] = {
    "registrations": Kind(
        "registrations",
        (
            "Registration ref",
            "Event ref",
            "Event name",
            "Participation mode",
            "Participant Unique User ID",
            "Participant name",
            "State",
            "Paid",
            "Paid at",
            "Order ref",
            "Created at",
        ),  # fmt: skip
        frozenset({"event", "state"}),
        _registrations_parse,
        _registrations_query,
    ),
    "participants": Kind(
        "participants",
        ("Unique User ID", "Name", "Email", "Participant type", "Campus", "Account state", "Created at"),
        frozenset({"participant_type", "state"}),
        _participants_parse,
        _participants_query,
    ),
    "payments": Kind(
        "payments",
        (
            "Payment ref",
            "Flow",
            "Target type",
            "Target ref",
            "Amount (paise)",
            "Currency",
            "State",
            "Terminal reason",
            "Applied outcome",
            "Provider",
            "Gateway order id",
            "Gateway payment id",
            "Created at",
            "State changed at",
            "Payer Unique User ID",
        ),  # fmt: skip
        frozenset({"flow", "from", "to"}),
        _payments_parse,
        _payments_query,
        window_required=True,
    ),
    "ledger": Kind(
        "ledger",
        (
            "TX ref",
            "Participant Unique User ID",
            "Seq",
            "Type",
            "Direction",
            "Amount",
            "Shortfall",
            "Balance after",
            "Held after",
            "Reason",
            "Actor type",
            "Actor Unique User ID",
            "Linked TX ref",
            "Source type",
            "Source id",
            "Created at",
        ),  # fmt: skip
        frozenset({"type", "from", "to"}),
        _ledger_parse,
        _ledger_query,
        window_required=True,
    ),
    "predictions": Kind(
        "predictions",
        (
            "Market ref",
            "Event ref",
            "Question",
            "State",
            "Resolution",
            "Outcome",
            "Stakes",
            "Coins staked",
            "Coins returned",
            "Coins lost",
            "Bonuses paid",
        ),  # fmt: skip
        frozenset({"event"}),
        _predictions_parse,
        _predictions_query,
    ),
    "attendance": Kind(
        "attendance",
        ("Registration ref", "Participant Unique User ID", "Participant name", "Checked in at", "Method"),
        frozenset({"event"}),
        _attendance_parse,
        _attendance_query,
    ),
    "attempts": Kind(
        "attempts",
        (
            "Attempt ref",
            "Participant Unique User ID",
            "Activity",
            "Tier",
            "State",
            "Reviewer Unique User ID",
            "Flags",
            "Created at",
        ),  # fmt: skip
        frozenset({"from", "to", "activity"}),
        _attempts_parse,
        _attempts_query,
        window_required=True,
    ),
    "challenges": Kind(
        "challenges",
        (
            "Assignment ref",
            "Participant Unique User ID",
            "Challenge ref",
            "Challenge",
            "Festival day",
            "State",
            "Fee charged (coins)",
            "Reward paid (coins)",
            "Assigned at",
            "Accepted at",
            "Completed at",
            "Closed at",
        ),  # fmt: skip
        frozenset({"from", "to"}),
        _window,
        _challenges_query,
        window_required=True,
    ),
    "closeout_report": Kind(
        "closeout_report",
        ("Section", "Item", "Field", "Value"),
        frozenset({"seq"}),
        _closeout_parse,
        None,
        rows=_closeout_rows,
    ),
}
