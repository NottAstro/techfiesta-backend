"""Response shapes (plan section 9; FR-API-20, 20c). No internal id leaves the API (I-8): orders and
registrations by `OR-`/`RG-` reference, events by slug. `payment` is read through the payments core
(S-11): null
at checkout (checkout writes no payment, adoption A-H1), then the SUCCESS payment, else the open one."""

from __future__ import annotations

from typing import Any

from django.utils import timezone

from . import selectors
from .checkout import DryRun
from .evaluate import Line
from .models import OrderStateChange, Registration, RegistrationOrder


def local_iso(moment) -> str | None:
    return None if moment is None else timezone.localtime(moment).isoformat()


def line_item_json(item, registration: Registration, event, summaries=None) -> dict[str, Any]:
    body = {
        "event": event.slug,
        "registration_id": registration.ref,
        "fee_amount": item.fee_amount,
        "mode": item.participation_mode,
        "option": registration.option.title if registration.option_id is not None else None,
        "registration_state": registration.state,
        "team_id": item.team.ref if item.team_id is not None else None,
    }
    if item.team_id is not None:  # 4.6c1: the line's team (FR-PAY-3d)
        found = (summaries or {}).get(item.team_id)
        body["team"] = {
            "name": item.team.name,
            "size": found["size"] if found else None,
            "invited": found["invited"] if found else None,
            "held": found["held"] if found else None,
        }
    return body


def payment_json(order: RegistrationOrder) -> dict[str, Any] | None:
    """The order's payment as the payments core shows it (S-11): the SUCCESS one, else the open one, else
    null.
    Null too for an order that never started a payment. The id is the payment's public ref."""
    from .payable import open_payment

    view = open_payment(order)
    return None if view is None else {"payment_id": view.ref, "state": view.state}


def order_json(
    order: RegistrationOrder,
    items: list[tuple],
    *,
    history: list[OrderStateChange] | None = None,
) -> dict[str, Any]:
    payment = payment_json(order)
    summaries = selectors.team_summaries([row[0].team_id for row in items if row[0].team_id is not None])
    body: dict[str, Any] = {
        "order_id": order.ref,
        "state": order.state,
        "total_amount": order.total_amount,
        "reservation_expires_at": local_iso(order.reservation_expires_at),
        "payment": payment,
        "line_items": [line_item_json(*row, summaries) for row in items],
    }
    if history is not None:  # the detail (FR-API-20c)
        body["created_at"] = local_iso(order.created_at)
        body["expired_at"] = local_iso(order.expired_at)
        body["state_history"] = [
            {"from": change.from_state, "to": change.to_state, "at": local_iso(change.created_at)}
            for change in history
        ]
    return body


def registration_json(registration: Registration) -> dict[str, Any]:
    event = registration.event
    return {
        "registration_id": registration.ref,
        "event": {"id": event.ref, "slug": event.slug, "title": event.title},
        "state": registration.state,
        # TM-21: the order is the payer's; a member's registration sits on the leader's order, which it hides.
        "order_id": registration.order.ref
        if registration.order.payer_id == registration.participant_id
        else None,
        "option": registration.option.title if registration.option_id is not None else None,
        "is_paid": registration.is_paid,
        "void_reason": registration.void_reason,
        "created_at": local_iso(registration.created_at),
        "team": _registration_team(registration),
        "pending_reason": registration.held_reason,
    }


def dry_run_line(line: Line) -> dict[str, Any]:
    return {
        "event": line.slug,
        "title": line.event.title,
        "fee_amount": line.fee_amount,
        "mode": line.mode,
        "option": line.option.title if line.option is not None else None,
        "places_remaining": line.places_remaining,
    }


def dry_run_json(result: DryRun) -> dict[str, Any]:
    return {
        "ok": True,
        "checkout_allowed": result.checkout_allowed,
        "total_amount": result.evaluation.total,
        "line_items": [dry_run_line(line) for line in result.evaluation.lines],
        "blocking": [item.as_json() for item in result.evaluation.blocking],
    }


def _registration_team(registration: Registration) -> dict[str, Any] | None:
    if registration.team_id is None:
        return None
    role = "LEADER" if registration.capacity_reservation_id is not None else "MEMBER"
    return {"team_id": registration.team.ref, "name": registration.team.name, "role": role}


# --- Teams and invitations (4.6c1 TM-21; ED-07: names and states only) -----------------------------------


def member_json(slot) -> dict[str, Any]:
    """A roster entry: name and states only. A held slot is a person we do not know yet: no name, no key."""
    account = slot.account if slot.account_id is not None else None
    return {
        "member_id": slot.ref,
        "role": slot.role,
        "name": account.full_name if account is not None else None,
        "account_state": account.state if account is not None else "NOT_ACTIVATED",
        "invitation_state": slot.state,
    }


def team_json(team, viewer_id: int, *, now) -> dict[str, Any]:
    """The team as `viewer_id` may see it (the leader, an accepted member or a current invitee)."""
    from . import readiness, teams

    event = team.event
    leader_row = teams.leader_registration(team)
    slots = selectors.slots_of(team.pk)
    is_leader = viewer_id == team.leader_id
    shown = slots if is_leader else [s for s in slots if s.state in teams.LIVE_SLOT_STATES]
    live = sum(1 for s in slots if s.state in teams.LIVE_SLOT_STATES)
    body: dict[str, Any] = {
        "team_id": team.ref,
        "name": team.name,
        "event": {"id": event.ref, "slug": event.slug, "title": event.title},
        "state": teams.state_of(leader_row),
        "held_reason": leader_row.held_reason,
        "fee": {"type": event.fee_type, "paid": leader_row.is_paid},
        "roster_lock_at": local_iso(event.roster_lock_at),
        "roster_locked": teams.roster_locked(event, now),
        "size": {
            "current": live,
            "min": event.min_team_size,
            "max": event.max_team_size,
            "slots_open": max(0, event.max_team_size - live),
        },
        "members": [member_json(s) for s in shown],
    }
    if is_leader:
        body["order_id"] = team.order.ref
        body["blocking"] = readiness.blocking(team, event)
    return body


def invitation_json(slot, *, now, committed: bool) -> dict[str, Any]:
    from . import teams

    team = slot.team
    event = team.event
    live = slot.state in teams.LIVE_SLOT_STATES
    blocked = None
    if slot.state == "INVITED":
        if teams.roster_locked(event, now):
            blocked = "ROSTER_LOCKED"
        elif committed:
            blocked = "MEMBER_ALREADY_ON_TEAM"
        elif team.order.state == "AWAITING_PAYMENT" and now >= team.order.reservation_expires_at:
            blocked = "HOLD_LAPSED"
    leader_row = teams.leader_registration(team)
    body: dict[str, Any] = {
        "invitation_id": slot.ref,
        "state": slot.state,
        "event": {"id": event.ref, "slug": event.slug, "title": event.title},
        "team": {
            "team_id": team.ref,
            "name": team.name,
            "leader_name": team.leader.full_name,
            "fee": {"type": event.fee_type, "paid": leader_row.is_paid},
        },
        "invited_at": local_iso(slot.invited_at),
        "responded_at": local_iso(slot.responded_at),
        "can_respond": slot.state == "INVITED" and blocked is None,
        "blocked_reason": blocked,
    }
    if live:  # the roster only while the invitation is open or accepted
        body["team"]["members"] = [
            member_json(s) for s in selectors.slots_of(team.pk) if s.state in teams.LIVE_SLOT_STATES
        ]
    return body


def invite_json(outcome) -> dict[str, Any]:
    """The invite's 201 (or replay): the only response that ever echoes the submitted key."""
    from . import lookup

    found = lookup.describe(outcome.resolution)
    slot = outcome.slot
    return {
        "member_id": slot.ref,
        "role": slot.role,
        "name": found.name,
        "account_state": found.account_state or "NO_ACCOUNT",
        "invitation_state": slot.state,
        "held": slot.account_id is None,
        "key": outcome.resolution.key.value,
    }
