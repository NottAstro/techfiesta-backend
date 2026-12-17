"""Plain reads of what another app knows about a condition (slice 4.9c, plan section 5.1). No lock, no write,
no judgement of state or deadline: the condition judge does that under its own locks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from apps.payments import api as payments
from apps.payments.payables import PaymentView, TargetType
from apps.registrations.models import Registration
from apps.registrations.types import CONFIRMED_STATES


@dataclass(frozen=True)
class PaymentFact:
    payment_id: int
    confirmed_at: datetime  # our server's receipt of the signed webhook (CL-13)


def payer_payment(*, registration_id: int, participant_id: int) -> PaymentView | None:
    """The successful payment behind the participant's own registration, only if the participant paid it
    (CL-21: a team member whose leader paid has none)."""
    order_id = (
        Registration.objects.filter(pk=registration_id, participant_id=participant_id)
        .values_list("order_id", flat=True)
        .first()
    )
    if order_id is None:
        return None
    payment = payments.succeeded_payment(target_type=TargetType.REGISTRATION_ORDER.value, target_id=order_id)
    if payment is None or payment.payer_id != participant_id:
        return None
    return payment


def payment_fact(*, registration_id: int, participant_id: int) -> PaymentFact | None:
    """`payer_payment` with its webhook receipt instant (CL-17). None when no signed webhook confirmed it."""
    payment = payer_payment(registration_id=registration_id, participant_id=participant_id)
    if payment is None:
        return None
    confirmed_at = payments.first_webhook_capture_at(payment_id=payment.id)
    return None if confirmed_at is None else PaymentFact(payment.id, confirmed_at)


def condition_withdrawn(*, registration_id: int | None) -> bool:
    """ED-C35 (owner, 17 December): whether the registration a challenge was met with is no longer held,
    or the payment behind it was refunded. A refund moves no payment state: it is the payment's `REFUNDED`
    receipt."""
    if registration_id is None:
        return False
    state, order_id = Registration.objects.values_list("state", "order_id").get(pk=registration_id)
    if state not in CONFIRMED_STATES:
        return True
    if order_id is None:
        return False
    payment = payments.succeeded_payment(target_type=TargetType.REGISTRATION_ORDER.value, target_id=order_id)
    if payment is None:
        return False
    return bool(payments.receipt_outcome_counts(payment_ids=[payment.id]).get(payment.id, {}).get("REFUNDED"))
