"""TEST-ONLY helpers for the 4.5 payments tests (absolute imports: `from tests.payments.helpers import ...`).

Requests go through the real middleware, CSRF enforcement and a real session (`tests.security.probe_urls`:
use `pytest.mark.urls("tests.security.probe_urls")` in the module)."""

from __future__ import annotations

import itertools
import json
import uuid

from django.conf import settings
from django.test import Client

from apps.accounts.models import Account, Role
from apps.payments import clock
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment, PaymentHistory, WebhookReceipt
from tests.festival.fest_helpers import client_for, make_account
from tests.payments import stub

INITIATE = "/api/payments/initiate"
WEBHOOK = "/api/webhooks/payment"
_keys = itertools.count(1)


def payer() -> Account:
    return make_account(Role.PARTICIPANT)


def signed_in(account: Account) -> Client:
    return client_for(account)


def new_key() -> str:
    return f"key-{next(_keys):06d}-{uuid.uuid4().hex[:8]}"


def post(client: Client, url: str, body: dict | None = None, **headers):
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    return client.generic(
        "POST",
        url,
        json.dumps(body if body is not None else {}),
        "application/json",
        HTTP_X_CSRFTOKEN=token,
        **headers,
    )


def initiate(
    client: Client, target_id: int, *, key: str | None = None, target_type: str = stub.TARGET_TYPE, **extra
):
    """`POST /api/payments/initiate` for a probe target."""
    body = {"target_type": target_type, "target_id": f"TP-{target_id}", **extra}
    headers = {} if key == "" else {"HTTP_IDEMPOTENCY_KEY": key or new_key()}
    return post(client, INITIATE, body, **headers)


def started(client: Client, target_id: int, **kwargs) -> Payment:
    """Initiate and return the PENDING payment (the gateway order recorded)."""
    response = initiate(client, target_id, **kwargs)
    assert response.status_code == 201, response.content
    return Payment.objects.get(ref=response.json()["payment"]["id"])


def webhook(body: bytes, *, headers: dict[str, str] | None = None, client: Client | None = None, **meta):
    """POST raw bytes to the webhook, signed with the first test secret unless `headers` is given."""
    # signed at the time the payments code reads (`clock.now()`, which a test may have moved)
    sent = sim.signed_headers(body, timestamp=int(clock.now().timestamp())) if headers is None else headers
    return (client or Client()).generic("POST", WEBHOOK, body, "application/json", headers=sent, **meta)


def capture_event(
    payment: Payment, *, event_id: str | None = None, payment_id: str | None = None, **overrides
) -> bytes:
    fields = {
        "event": "payment.captured",
        "order_id": payment.gateway_order_id,
        "payment_id": payment_id or "pay_" + uuid.uuid4().hex[:12],
        "receipt": payment.ref,
        "amount": payment.amount_paise,
        "currency": payment.currency,
        "event_id": event_id,
    }
    fields.update(overrides)
    return sim.event_body(**fields)


def deliver(payment: Payment, **kwargs):
    return webhook(capture_event(payment, **kwargs))


def receipts(payment: Payment) -> list[WebhookReceipt]:
    return list(WebhookReceipt.objects.filter(payment=payment).order_by("id"))


def history(payment: Payment) -> list[str]:
    return list(
        PaymentHistory.objects.filter(payment=payment).order_by("seq").values_list("to_state", flat=True)
    )


def refresh(payment: Payment) -> Payment:
    return Payment.objects.get(pk=payment.pk)
