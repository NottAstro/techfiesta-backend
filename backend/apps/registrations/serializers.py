"""Response shapes (plan section 9; FR-API-20, 20c). No internal id leaves the API (I-8): orders and
registrations by `OR-`/`RG-` reference, events by slug. `payment` is read through the payments core
(S-11): null
at checkout (checkout writes no payment, adoption A-H1), then the SUCCESS payment, else the open one."""

from __future__ import annotations

from typing import Any

from django.utils import timezone

from apps.accounts.models import Account, Role

from . import qr, selectors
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
        body["paid_at"] = local_iso(order.paid_at)  # 4.6b CF-17
        body["failed_at"] = local_iso(order.failed_at)
        body["state_history"] = [
            {"from": change.from_state, "to": change.to_state, "at": local_iso(change.created_at)}
            for change in history
        ]
    return body


def qr_json(registration: Registration) -> dict[str, Any] | None:
    """The check-in payload, only while CONFIRMED or CHECKED_IN (FR-REG-19, 20); computed, never stored."""
    if (
        registration.state not in ("CONFIRMED", "CHECKED_IN")
        or not registration.qr_token
        or registration.qr_invalidated_at
        is not None  # 4.6d1 RL-8: the token is kept, the payload is not shown
    ):
        return None
    return {"payload": qr.payload(event_ref=registration.event.ref, token=registration.qr_token)}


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
        "cancelled_at": local_iso(registration.cancelled_at),  # 4.6d1 (B-5: the reason is shown to its owner)
        "cancellation_reason": registration.cancellation_reason,
        "paid_at": local_iso(registration.paid_at),  # 4.6b CF-17
        "confirmed_at": local_iso(registration.confirmed_at),
        "base_coins_awarded": registration.base_coins_awarded,
        "qr": qr_json(registration),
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
    role = "LEADER" if registration.participant_id == registration.team.leader_id else "MEMBER"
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
        "roster_locked_at": local_iso(team.locked_at),
        "size": {
            "current": live,
            "min": event.min_team_size,
            "max": event.max_team_size,
            "slots_open": max(0, event.max_team_size - live),
        },
        "members": [member_json(s) for s in shown],
    }
    if viewer_id == team.order.payer_id:
        body["order_id"] = team.order.ref
    if is_leader:
        body["blocking"] = readiness.blocking(team, event)
    return body


def staff_team_member_json(slot, reg_by_id: dict[int, Registration], leader_id: int) -> dict[str, Any]:
    """Staff roster entry: name + unique_user_id + states only; zero SAP, email, or mobile (ED-07)."""
    account = slot.account if slot.account_id is not None else None
    reg = reg_by_id.get(slot.registration_id) if slot.registration_id is not None else None
    return {
        "member_id": slot.ref,
        "name": account.full_name if account is not None else None,
        "unique_user_id": account.unique_user_id if account is not None else None,
        "role": slot.role,
        "is_leader": slot.account_id == leader_id,
        "account_state": account.state if account is not None else "NOT_ACTIVATED",
        "invitation_state": slot.state,
        "registration_id": reg.ref if reg is not None else None,
        "registration_state": reg.state if reg is not None else None,
    }


def staff_teams_json(teams_page) -> list[dict[str, Any]]:
    """Batch-serialize a page of teams with 3 queries total (no N+1; ED-07 redacted)."""
    from . import teams
    from .models import OrderLineItem, TeamMembership

    team_list = list(teams_page)
    if not team_list:
        return []
    team_ids = [t.pk for t in team_list]
    slots_by_team: dict[int, list[TeamMembership]] = {tid: [] for tid in team_ids}
    for slot in TeamMembership.objects.filter(team_id__in=team_ids).select_related("account").order_by("id"):
        slots_by_team[slot.team_id].append(slot)

    regs_by_id: dict[int, Registration] = {r.pk: r for r in Registration.objects.filter(team_id__in=team_ids)}
    leader_reg_by_team: dict[int, Registration] = {
        item.team_id: item.registration
        for item in OrderLineItem.objects.filter(team_id__in=team_ids).select_related("registration")
        if item.team_id is not None
    }

    now = timezone.now()
    out: list[dict[str, Any]] = []
    for team in team_list:
        event = team.event
        slots = slots_by_team[team.pk]
        leader_row = leader_reg_by_team.get(team.pk) or teams.leader_registration(team)
        leader_slot = next(
            (s for s in slots if s.account_id == team.leader_id and s.state in teams.LIVE_SLOT_STATES),
            None,
        )
        live = sum(1 for s in slots if s.state in teams.LIVE_SLOT_STATES)
        out.append(
            {
                "team_id": team.ref,
                "name": team.name,
                "event": {"id": event.pk, "ref": event.ref, "slug": event.slug, "title": event.title},
                "state": teams.state_of(leader_row),
                "held_reason": leader_row.held_reason,
                "roster_lock_at": local_iso(event.roster_lock_at),
                "roster_locked": teams.roster_locked(event, now),
                "roster_locked_at": local_iso(team.locked_at),
                "leader_changed_at": local_iso(team.leader_changed_at),
                "leader_member_id": leader_slot.ref if leader_slot is not None else None,
                "size": {
                    "current": live,
                    "min": event.min_team_size,
                    "max": event.max_team_size,
                    "slots_open": max(0, event.max_team_size - live),
                },
                "members": [staff_team_member_json(s, regs_by_id, team.leader_id) for s in slots],
            }
        )
    return out


def staff_team_json(team) -> dict[str, Any]:
    """Full staff view of a team and its slots/registrations (`VIEW_TEAM_ROSTERS` / `MANAGE_TEAM_ROSTERS`;
    ED-07 redacted)."""
    return staff_teams_json([team])[0]


def review_flag_json(flag) -> dict[str, Any]:
    """4.6c2 (FR-TEAM-51): Admin review flag with ED-08 redacted participant identity (name and UUID only)."""
    return {
        "flag_id": flag.ref,
        "state": flag.state,
        "event": {
            "id": flag.event.pk,
            "ref": flag.event.ref,
            "slug": flag.event.slug,
            "title": flag.event.title,
        },
        "registration_id": flag.registration.ref,
        "registration_state": flag.registration.state,
        "participant": {
            "name": flag.participant.full_name,
            "unique_user_id": flag.participant.unique_user_id,
        },
        "changed_fields": list(flag.changed_fields),
        "reasons": list(flag.reasons),
        "created_at": local_iso(flag.created_at),
        "resolved_at": local_iso(flag.resolved_at),
        "resolved_by": {"name": flag.resolved_by.full_name} if flag.resolved_by_id else None,
        "resolution_reason": flag.resolution_reason,
    }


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


def _participant(registration: Registration) -> dict[str, Any]:
    """NFR-PRIV-1: the name and the Unique User ID, nothing else of the person."""
    who = registration.participant
    return {"name": who.full_name, "unique_user_id": who.unique_user_id}


def staff_row_json(registration: Registration) -> dict[str, Any]:
    return {
        "registration_id": registration.ref,
        "participant": _participant(registration),
        "state": registration.state,
        "option": registration.option.title if registration.option_id is not None else None,
        "is_paid": registration.is_paid,
        "void_reason": registration.void_reason,
        "created_at": local_iso(registration.created_at),
    }


def staff_event_json(event) -> dict[str, Any]:
    """The event's place counts (taken, reserved, remaining; remaining is null when there is no limit)."""
    limit = event.capacity_limit
    remaining = None if limit is None else max(limit - event.places_taken - event.places_reserved, 0)
    return {
        "id": event.pk,
        "ref": event.ref,
        "slug": event.slug,
        "title": event.title,
        "capacity_limit": limit,
        "places_taken": event.places_taken,
        "places_reserved": event.places_reserved,
        "places_remaining": remaining,
    }


def staff_detail_json(
    registration: Registration, item, history: list[OrderStateChange], *, viewer: Account
) -> dict[str, Any]:
    """One registration for staff. The order is shown only as far as this registration concerns it: its
    other line items (other events a Coordinator may not see) and its total are left out, and so is its
    reference (owner decision of 17 December 2026, 4.6a2/I2: a Coordinator of two events must not see that
    two registrations share an order). For the same reason only an Admin gets the payment's reference."""
    order = registration.order
    event = registration.event
    payment = payment_json(order)
    if payment is not None and viewer.role != Role.ADMIN:
        payment = {"state": payment["state"]}
    return {
        "registration_id": registration.ref,
        "event": {"id": event.pk, "ref": event.ref, "slug": event.slug, "title": event.title},
        "participant": _participant(registration),
        "state": registration.state,
        "option": registration.option.title if registration.option_id is not None else None,
        "is_paid": registration.is_paid,
        "fee_amount": item.fee_amount,
        "mode": item.participation_mode,
        "void_reason": registration.void_reason,
        "created_at": local_iso(registration.created_at),
        "paid_at": local_iso(registration.paid_at),
        "voided_at": local_iso(registration.voided_at),
        "cancelled_at": local_iso(registration.cancelled_at),  # 4.6d1
        "cancellation_reason": registration.cancellation_reason,
        "qr_invalidated_at": local_iso(registration.qr_invalidated_at),
        "order": {
            "state": order.state,
            "reservation_expires_at": local_iso(order.reservation_expires_at),
            "created_at": local_iso(order.created_at),
            "expired_at": local_iso(order.expired_at),
            "payment": payment,
            "state_history": [
                {"from": change.from_state, "to": change.to_state, "at": local_iso(change.created_at)}
                for change in history
            ],
        },
    }
