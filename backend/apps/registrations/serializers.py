"""Response shapes (plan section 9; FR-API-20, 20c). No internal id leaves the API (I-8): orders and
registrations by `OR-`/`RG-` reference, events by slug. `payment` is null: checkout writes no payment
(adoption A-H1); the order detail reads payments through the payments app's plain reads when that app is
integrated."""

from __future__ import annotations

from typing import Any

from django.utils import timezone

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


def order_json(
    order: RegistrationOrder,
    items: list[tuple],
    *,
    payment: dict | None = None,
    history: list[OrderStateChange] | None = None,
) -> dict[str, Any]:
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
        "order_id": registration.order.ref,
        "option": registration.option.title if registration.option_id is not None else None,
        "is_paid": registration.is_paid,
        "void_reason": registration.void_reason,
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
