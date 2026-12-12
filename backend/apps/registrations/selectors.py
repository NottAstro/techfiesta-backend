"""Reads for checkout, the orders and the participant's registrations (plan sections 9, 11; CK-18).

Own data only: every lookup is filtered by the payer or participant, so another participant's ref answers
exactly as an unknown one (404)."""

from __future__ import annotations

from apps.events.models import RegisterableEvent

from .models import OrderLineItem, OrderStateChange, Registration, RegistrationOrder
from .types import INACTIVE_REGISTRATION_STATES


def event_has_registrations(event: RegisterableEvent) -> bool:
    """CK-18 / E-14: an active registration exists (state not VOID or CANCELLED). The caller holds the event
    lock, so the answer cannot change under it."""
    return (
        Registration.objects.filter(event_id=event.pk)
        .exclude(state__in=INACTIVE_REGISTRATION_STATES)
        .exists()
    )


def participant_is_registered(event_id: int, participant_id: int) -> bool:
    """FR-PRD-14: the participant holds a live registration (any state but CANCELLED or VOID) in the event."""
    return (
        Registration.objects.filter(event_id=event_id, participant_id=participant_id)
        .exclude(state__in=INACTIVE_REGISTRATION_STATES)
        .exists()
    )


def orders_of(payer_id: int):
    return RegistrationOrder.objects.filter(payer_id=payer_id).order_by("-created_at", "-id")


def order_of(payer_id: int, ref: str) -> RegistrationOrder | None:
    return RegistrationOrder.objects.filter(payer_id=payer_id, ref=ref).first()


def line_items_of(order_ids: list[int]) -> dict[int, list[tuple]]:
    """{order id: [(line item, registration, event), ...]} in submission order, in one query."""
    rows = (
        OrderLineItem.objects.filter(order_id__in=order_ids)
        .select_related("event")
        .order_by("order_id", "position")
    )
    registrations = {
        r.pk: r for r in Registration.objects.filter(order_id__in=order_ids).select_related("option")
    }
    found: dict[int, list[tuple]] = {pk: [] for pk in order_ids}
    for item in rows:
        found[item.order_id].append((item, registrations[item.registration_id], item.event))
    return found


def history_of(order_id: int) -> list[OrderStateChange]:
    return list(OrderStateChange.objects.filter(order_id=order_id).order_by("id"))


def registrations_of(participant_id: int):
    return (
        Registration.objects.filter(participant_id=participant_id)
        .select_related("event", "order", "option")
        .order_by("-created_at", "-id")
    )


def registration_of(participant_id: int, ref: str) -> Registration | None:
    return registrations_of(participant_id).filter(ref=ref).first()


def line_item_of_registration(registration_id: int) -> OrderLineItem:
    return OrderLineItem.objects.get(registration_id=registration_id)
