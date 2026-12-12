"""Payment confirmation: the ONLY writer of order PAID, registration `is_paid`/`paid_at`, CONFIRMED,
PENDING_TEAM_CONFIRMATION (from payment), `confirmed_at`, `qr_token` and `base_coins_awarded`, and the only
caller that posts `REGISTRATION_REWARD` (plan 4.6b CF-2; an AST guard enforces it). Slice 4.6b1a.

`confirm_locked` is called by the payable's `on_success` (S-6, a verified capture or an Admin-applied missed
one) and by the zero-total checkout (CF-13). The caller holds, in order: G1 and G3 (the ledger `session`, from
`engine.lock`), G8 every event of the order (ascending) and G12 the order. Steps (plan section 5.1):

  1. order AWAITING_PAYMENT -> PAID, one history row;      2. reservations ACTIVE -> CONVERTED;
  3. counters (`capacity.convert`, ascending);              4. children `is_paid`/`paid_at`;
  5. each child, in line-item position order (CF-6): an ACTIVE payer's SOLO child -> CONFIRMED with its
     reward (the event's LIVE `base_coin_reward`, read after G8; AT-CFG-05) and QR token; otherwise ->
     PENDING_TEAM_CONFIRMATION, paid, no reward and no token (B-1, SD-115);
  6. audit.

4.6d1 (handover H-h, FR-REG-34): an event cancelled before the capture landed is read under G8. For its
line the
reservation is RELEASED `EVENT_CANCELLED` (not converted, no place), the child is CANCELLED with the marker's
Admin and reason (`cancellation.cancel_paid_after_marker`), no reward, no QR; the payment stays SUCCESS and
nothing is refunded. The order is still PAID and its other lines confirm as usual.

Eligibility, fee, window, capacity are NOT re-judged (FR-REG-7 (6); CK-17). A business condition is never an
exception here: the callers decide `NotApplied` first, so no gateway retry can repeat a failure.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, AccountState
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events.models import RegisterableEvent
from apps.ledger.engine import Session
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from . import cancellation, capacity, qr
from .models import CapacityReservation, OrderLineItem, OrderStateChange, Registration, RegistrationOrder
from .types import ActorType, HistoryCause, OrderState, RegistrationState, ReleaseReason, ReservationState

PURPOSE_NOTE = "registration"
TOKEN_ATTEMPTS = 3


def before_postings() -> None:
    """Between steps 4 and 5. A no-op; race tests replace it to pause a holder."""


def after_confirmed() -> None:
    """After every child is advanced. A no-op; race tests replace it."""


class ConfirmationMisuse(RuntimeError):
    """A caller broke the contract (a state that the callers' checks already exclude): fail closed."""


def _confirm_with_token(registration_id: int, *, instant: datetime, reward: int) -> str:
    """Set CONFIRMED with a fresh token; a collision (23505 on the partial unique index) retries in a
    savepoint."""
    for attempt in range(TOKEN_ATTEMPTS):
        token = qr.new_token()
        try:
            with transaction.atomic():
                Registration.objects.filter(pk=registration_id).update(
                    qr_token=token,
                    state=RegistrationState.CONFIRMED.value,
                    confirmed_at=instant,
                    base_coins_awarded=reward,
                    updated_at=instant,
                )
            return token
        except IntegrityError as exc:
            # review L-3: only a token collision is retried; any other violation is a real fault
            if constraint_name(exc) != "registrations_registration_qr_key" or attempt == TOKEN_ATTEMPTS - 1:
                raise
    raise AssertionError("unreachable")  # pragma: no cover


def confirm_locked(
    *,
    order: RegistrationOrder,
    session: Session,
    instant: datetime,
    cause: HistoryCause,
    history_actor: ActorType,
    audit_actor: Any,
    correlation_id: uuid.UUID,
    payment_ref: str | None,
) -> dict[str, int]:
    """Advance a locked AWAITING_PAYMENT order. Returns `{"confirmed": n, "held": m, "cancelled": c}`."""
    items = list(OrderLineItem.objects.filter(order_id=order.pk).order_by("position"))
    event_ids = sorted(item.event_id for item in items)
    paid = RegistrationOrder.objects.filter(pk=order.pk, state=OrderState.AWAITING_PAYMENT.value).update(
        state=OrderState.PAID.value, paid_at=instant
    )
    if paid != 1:
        raise ConfirmationMisuse("The order is not AWAITING_PAYMENT.")
    OrderStateChange.objects.create(
        order_id=order.pk,
        from_state=OrderState.AWAITING_PAYMENT.value,
        to_state=OrderState.PAID.value,
        cause=cause.value,
        actor_type=history_actor.value,
        correlation_id=correlation_id,
        created_at=instant,
    )
    cancelled_events = set(  # H-h: read under G8, which every caller holds on all of the order's events
        RegisterableEvent.objects.filter(pk__in=event_ids, cancelled_at__isnull=False).values_list(
            "pk", flat=True
        )
    )
    active = CapacityReservation.objects.filter(order_id=order.pk, state=ReservationState.ACTIVE.value)
    released = active.filter(event_id__in=cancelled_events).update(
        state=ReservationState.RELEASED.value,
        resolved_at=instant,
        release_reason=ReleaseReason.EVENT_CANCELLED.value,
    )
    converted = active.exclude(event_id__in=cancelled_events).update(
        state=ReservationState.CONVERTED.value, resolved_at=instant
    )
    if converted + released != len(items):
        raise ConfirmationMisuse("Every line item needs its live reservation.")
    for event_id in event_ids:
        if event_id in cancelled_events:
            capacity.recount(event_id)  # the released reservation no longer counts as reserved
        else:
            capacity.convert(event_id=event_id, instant=instant)
    advanced = Registration.objects.filter(
        order_id=order.pk, state=RegistrationState.PENDING_PAYMENT.value
    ).update(is_paid=True, paid_at=instant, updated_at=instant)
    if advanced != len(items):
        raise ConfirmationMisuse("Every child must be PENDING_PAYMENT.")
    before_postings()

    payer = Account.objects.get(pk=order.payer_id)
    confirmed = held = cancelled = 0
    events = {event.pk: event for event in RegisterableEvent.objects.filter(pk__in=event_ids)}
    base = {"order": order.ref, "payment": payment_ref}
    for item in items:
        registration = Registration.objects.get(pk=item.registration_id)
        event = events[item.event_id]
        if event.pk in cancelled_events:
            cancellation.cancel_paid_after_marker(
                registration=registration,
                event=event,
                payer=payer,
                audit_actor=audit_actor,
                instant=instant,
                correlation_id=correlation_id,
            )
            cancelled += 1
            continue
        stored = session.accounts.get(registration.participant_id)
        if stored is not None and stored.state == AccountState.ACTIVE:
            reward = int(event.base_coin_reward)
            ledger_ref = ""
            if reward > 0:
                entry = session.credit(
                    participant=registration.participant_id,
                    type=EntryType.REGISTRATION_REWARD,
                    amount=reward,
                    source=Source("registration", registration.ref),
                    correlation_id=correlation_id,
                )
                ledger_ref = entry.ref
            _confirm_with_token(registration.pk, instant=instant, reward=reward)
            audit.record(
                AuditAction.REGISTRATION_CONFIRMED,
                actor=audit_actor,
                correlation_id=correlation_id,
                participant=payer,
                target=("registration", registration.ref),
                event_ref=event.ref,
                previous_status=RegistrationState.PENDING_PAYMENT.value,
                new_status=RegistrationState.CONFIRMED.value,
                metadata={**base, "base_coins_awarded": reward, "ledger_entry": ledger_ref},
            )
            queue_email(  # the outbox: an EmailLog row in this transaction (a rollback queues nothing)
                Template.REGISTRATION_CONFIRMED,
                account=payer,
                trigger="registration_confirmed",
                correlation_id=correlation_id,
                purpose=registration.ref,
            )
            confirmed += 1
        else:
            Registration.objects.filter(pk=registration.pk).update(
                state=RegistrationState.PENDING_TEAM_CONFIRMATION.value, updated_at=instant
            )
            audit.record(
                AuditAction.REGISTRATION_CONFIRMATION_HELD,
                actor=audit_actor,
                correlation_id=correlation_id,
                participant=payer,
                target=("registration", registration.ref),
                event_ref=event.ref,
                previous_status=RegistrationState.PENDING_PAYMENT.value,
                new_status=RegistrationState.PENDING_TEAM_CONFIRMATION.value,
                metadata={**base, "held_reason": "ACCOUNT_NOT_ACTIVE"},
            )
            held += 1
    after_confirmed()
    audit.record(
        AuditAction.REGISTRATION_ORDER_PAID,
        actor=audit_actor,
        correlation_id=correlation_id,
        participant=payer,
        target=("registration_order", order.ref),
        previous_status=OrderState.AWAITING_PAYMENT.value,
        new_status=OrderState.PAID.value,
        metadata={
            **base,
            "cause": cause.value,
            "total_amount": order.total_amount,
            "events": [events[event_id].ref for event_id in event_ids],
            "confirmed": confirmed,
            "held": held,
            "cancelled": cancelled,
        },
    )
    if order.total_amount > 0:  # a free order has no payment to confirm
        queue_email(
            Template.REGISTRATION_PAYMENT_CONFIRMED,
            account=payer,
            trigger="registration_payment_confirmed",
            correlation_id=correlation_id,
            purpose=order.ref,
        )
    return {"confirmed": confirmed, "held": held, "cancelled": cancelled}
