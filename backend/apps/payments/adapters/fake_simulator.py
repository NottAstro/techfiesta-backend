"""TEST AND DEVELOPMENT ONLY: the fake gateway's own side (simulated payer actions and signed events).

Nothing in production code imports this module (an AST guard in `tests/payments/test_fake_guard.py` proves
it): it
simulates what a real gateway does to us (a capture the payer made, a signed webhook). The only importers
allowed are
tests and the development command `payments_fake_settle`, which itself refuses to run unless the fake
gateway is
allowed (`DEBUG` or the test settings). The fake ADAPTER (`fake.py`) holds only the adapter interface.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets as _secrets
from datetime import UTC, datetime

from django.conf import settings

from ..types import EventKind  # noqa: F401
from . import fake
from .base import GatewayPayment, GatewayUnavailable
from .fake import HEADER, _from_iso, _iso, _store

FAILURES = fake.FAILURES


def reset() -> None:
    """Forget the fake gateway's state and failures (tests)."""
    fake._MEMORY.clear()
    fake.FAILURES.clear()


# --- Building and signing events (the fake gateway's side; used by tests and `payments_fake_settle`) -------


def signature_header(body: bytes, *, secret: str, timestamp: int) -> str:
    stamp = str(int(timestamp))
    mac = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={mac}"


def event_body(
    *,
    event: str,
    order_id: str | None = None,
    payment_id: str | None = None,
    receipt: str | None = None,
    amount: int | None = None,
    currency: str | None = "INR",
    event_id: str | None = None,
    created_at: int | None = None,
) -> bytes:
    payload = {
        key: value
        for key, value in (
            ("order_id", order_id),
            ("payment_id", payment_id),
            ("receipt", receipt),
            ("amount", amount),
            ("currency", currency),
        )
        if value is not None
    }
    document = {
        "id": event_id or "evt_" + _secrets.token_hex(8),
        "event": event,
        "created_at": int(created_at if created_at is not None else datetime.now(UTC).timestamp()),
        "payload": payload,
    }
    return json.dumps(document, separators=(",", ":")).encode()


def signed_headers(body: bytes, *, secret: str | None = None, timestamp: int | None = None) -> dict[str, str]:
    key = secret if secret is not None else settings.PAYMENT_WEBHOOK_SECRETS[0]
    stamp = int(timestamp if timestamp is not None else datetime.now(UTC).timestamp())
    return {HEADER: signature_header(body, secret=key, timestamp=stamp)}


def capture(
    *,
    gateway_order_id: str,
    gateway_payment_id: str | None = None,
    amount_paise: int | None = None,
    at: datetime | None = None,
    force: bool = False,
) -> GatewayPayment:
    """The payer paid: record the capture on the gateway. A real gateway refuses a capture after the
    order's expiry; `force=True` skips that (a late capture, which the tests need)."""
    receipt = _store.get(f"order_id:{gateway_order_id}")
    order = None if receipt is None else _store.get(f"order:{receipt}")
    if order is None:
        raise GatewayUnavailable("no such order at the fake gateway")
    moment = at or datetime.now(UTC)
    if not force and moment >= _from_iso(order["expires_at"]):
        raise GatewayUnavailable("the order expired at the fake gateway")
    order["capture"] = {
        "payment_id": gateway_payment_id or "pay_" + _secrets.token_hex(8),
        "amount": amount_paise if amount_paise is not None else order["amount"],
        "captured_at": _iso(moment),
    }
    _store.set(f"order:{receipt}", order)
    return fake.FakeAdapter._payment_of(order)
