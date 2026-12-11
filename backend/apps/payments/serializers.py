"""Response bodies for payments (plan section 8). Built from the stored row, never from a gateway reply.

A participant sees the public ref, the flow, the target's public ref, the state, the amount, the deadline and
the state history. The raw payload, the signature, the internal ids and receipt details never leave the API
(I-8); the checkout block carries publishable values only.
"""

from __future__ import annotations

from django.conf import settings
from django.utils import timezone

from .adapters.registry import AdapterUnavailable, get_adapter
from .models import Payment, PaymentHistory
from .payables import Payable
from .types import State


def _iso(moment) -> str:
    return timezone.localtime(moment).isoformat()


def payment_payload(payment: Payment, handler: Payable | None) -> dict:
    history = PaymentHistory.objects.filter(payment_id=payment.pk).order_by("seq")
    return {
        "id": payment.ref,
        "flow": payment.flow,
        "target": {
            "type": payment.target_type,
            "id": handler.public_ref(target_id=payment.target_id) if handler is not None else None,
        },
        "state": payment.state,
        "amount_paise": payment.amount_paise,
        "currency": payment.currency,
        "expires_at": _iso(payment.expires_at),
        "history": [{"state": row.to_state, "at": _iso(row.created_at)} for row in history],
        "confirmed": State(payment.state) is State.SUCCESS,
    }


def checkout_payload(payment: Payment) -> dict | None:
    """The client's checkout block while the payment is PENDING: publishable values, never a secret."""
    if payment.state != State.PENDING or not payment.gateway_order_id:
        return None
    try:
        return get_adapter().checkout_params(gateway_order_id=payment.gateway_order_id)
    except AdapterUnavailable:
        return {
            "provider": payment.provider,
            "gateway_order_id": payment.gateway_order_id,
            "key_id": str(getattr(settings, "PAYMENT_KEY_ID", "")),
        }
