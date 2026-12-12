"""Response shapes (plan section 9; FR-API-20, 20c). No internal id leaves the API (I-8): orders and
registrations by `OR-`/`RG-` reference, events by slug. `payment` is read through the payments core
(S-11): null
at checkout (checkout writes no payment, adoption A-H1), then the SUCCESS payment, else the open one."""

from __future__ import annotations

from typing import Any

from django.utils import timezone

from . import qr
from .checkout import DryRun
from .evaluate import Line
from .models import OrderStateChange, Registration, RegistrationOrder


def local_iso(moment) -> str | None:
    return None if moment is None else timezone.localtime(moment).isoformat()


def line_item_json(item, registration: Registration, event) -> dict[str, Any]:
    return {
        "event": event.slug,
        "registration_id": registration.ref,
        "fee_amount": item.fee_amount,
        "mode": item.participation_mode,
        "option": registration.option.title if registration.option_id is not None else None,
        "registration_state": registration.state,
    }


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
    body: dict[str, Any] = {
        "order_id": order.ref,
        "state": order.state,
        "total_amount": order.total_amount,
        "reservation_expires_at": local_iso(order.reservation_expires_at),
        "payment": payment,
        "line_items": [line_item_json(*row) for row in items],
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
        "order_id": registration.order.ref,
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
        "order_id": registration.order.ref,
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


def staff_detail_json(registration: Registration, item, history: list[OrderStateChange]) -> dict[str, Any]:
    """One registration for staff. The order is shown only as far as this registration concerns it: its
    other line items (other events a Coordinator may not see) and its total are left out."""
    order = registration.order
    event = registration.event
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
            "order_id": order.ref,
            "state": order.state,
            "reservation_expires_at": local_iso(order.reservation_expires_at),
            "created_at": local_iso(order.created_at),
            "expired_at": local_iso(order.expired_at),
            "payment": payment_json(order),
            "state_history": [
                {"from": change.from_state, "to": change.to_state, "at": local_iso(change.created_at)}
                for change in history
            ],
        },
    }
