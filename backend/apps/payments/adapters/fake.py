"""The signed fake gateway (PY-3, OD-01): the only adapter built. No network, no live key, no table.

Its gateway-side state (orders, captures) lives in process memory (tests) or the Django cache (the development
walk, `PAYMENT_FAKE_STORE = "cache"`), never in a database table. `create_order` is idempotent on the receipt.
The fake's own side (simulated captures, signed events) is `fake_simulator.py`, which production code never
imports; the registry hands this adapter out only when DEBUG is true or the test settings allow it.

Signature (plan section 5.3, review L-3): `X-Fake-Signature: t=<unix seconds>,v1=<hex>` where `v1` is
`HMAC-SHA256(secret, t.encode() + b"." + body)`. A timestamp more than 300 s old or 60 s ahead is refused
(PY-9). Up to two secrets are accepted, for rotation; each must be at least 32 characters.

Events: `payment.captured`, `payment.attempt_failed`, `order.failed`, `payment.cancelled`, `payment.refunded`,
`payment.disputed`. The body is JSON:
    {"id": "evt_...", "event": "payment.captured", "created_at": 1700000000,
     "payload": {"order_id": "...", "payment_id": "...", "receipt": "PY-...", "amount": 60000,
                 "currency": "INR"}}
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime

from django.conf import settings
from django.core.cache import cache

from ..refs import PATTERN as REF_PATTERN
from ..types import MAX_AMOUNT_PAISE, MAX_BODY_BYTES, EventKind
from . import base
from .base import GatewayEvent, GatewayOrder, GatewayPayment, GatewayUnavailable, Rejection, Verified

HEADER = "X-Fake-Signature"
HEADER_PATTERN = re.compile(r"^t=(\d{1,12}),v1=([0-9a-f]{64})\Z")
PRINTABLE = re.compile(r"^[ -~]{1,512}\Z")
EVENT_ID = re.compile(r"^[A-Za-z0-9_-]{1,100}\Z")
GATEWAY_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z")
MAX_AGE_SECONDS = 300
MAX_AHEAD_SECONDS = 60
MIN_SECRET_LENGTH = 32
EVENT_KINDS = {
    "payment.captured": EventKind.CAPTURED,
    "payment.attempt_failed": EventKind.ATTEMPT_FAILED,
    "order.failed": EventKind.ORDER_FAILED,
    "payment.cancelled": EventKind.CANCELLED,
    "payment.refunded": EventKind.REFUNDED,
    "payment.disputed": EventKind.DISPUTED,
}
CAPTURE_LIKE = (EventKind.CAPTURED,)

_MEMORY: dict[str, object] = {}
# Test hook: `FAILURES["create_order"] = n` makes the next n calls raise GatewayUnavailable.
FAILURES: dict[str, int] = {}


class _Store:
    """Tiny key-value store over memory or the cache; values are JSON-able."""

    def get(self, key: str, default=None):
        if getattr(settings, "PAYMENT_FAKE_STORE", "memory") == "cache":
            return cache.get(f"fakegw:{key}", default)
        return _MEMORY.get(key, default)

    def set(self, key: str, value) -> None:
        if getattr(settings, "PAYMENT_FAKE_STORE", "memory") == "cache":
            cache.set(f"fakegw:{key}", value, timeout=7 * 86400)
        else:
            _MEMORY[key] = value


_store = _Store()


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _from_iso(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _other(body: bytes) -> GatewayEvent:
    return GatewayEvent(
        event_key="sha256:" + hashlib.sha256(body).hexdigest(),
        kind=EventKind.OTHER,
        gateway_order_id=None,
        gateway_payment_id=None,
        payment_ref=None,
        amount_paise=None,
        currency=None,
        occurred_at=None,
    )


class FakeAdapter:
    name = "fake"

    # --- network (against the fake gateway's own state) ---------------------------------------------------

    def create_order(
        self, *, receipt: str, amount_paise: int, currency: str, expires_at: datetime
    ) -> GatewayOrder:
        if FAILURES.get("create_order", 0) > 0:
            FAILURES["create_order"] -= 1
            raise GatewayUnavailable("the fake gateway is set to fail")
        existing = _store.get(f"order:{receipt}")
        if existing is not None:  # idempotent on the receipt (review H-3)
            return GatewayOrder(gateway_order_id=existing["order_id"])
        order_id = "order_" + hashlib.sha256(receipt.encode()).hexdigest()[:16]
        _store.set(
            f"order:{receipt}",
            {
                "order_id": order_id,
                "receipt": receipt,
                "amount": amount_paise,
                "currency": currency,
                "expires_at": _iso(expires_at),
                "capture": None,
            },
        )
        _store.set(f"order_id:{order_id}", receipt)
        index = list(_store.get("orders", []))
        index.append(receipt)
        _store.set("orders", index)
        return GatewayOrder(gateway_order_id=order_id)

    def checkout_params(self, *, gateway_order_id: str) -> dict[str, str]:
        return {
            "provider": self.name,
            "gateway_order_id": gateway_order_id,
            "key_id": str(getattr(settings, "PAYMENT_KEY_ID", "")),
        }

    def fetch_order(self, *, gateway_order_id: str) -> GatewayPayment | None:
        receipt = _store.get(f"order_id:{gateway_order_id}")
        order = None if receipt is None else _store.get(f"order:{receipt}")
        return None if order is None else self._payment_of(order)

    def list_payments(self, *, since: datetime, until: datetime) -> list[GatewayPayment]:
        found = []
        for receipt in _store.get("orders", []):
            order = _store.get(f"order:{receipt}")
            payment = None if order is None else self._payment_of(order)
            if payment is not None and since <= payment.captured_at <= until:
                found.append(payment)
        return found

    @staticmethod
    def _payment_of(order: dict) -> GatewayPayment | None:
        capture = order["capture"]
        if capture is None:
            return None
        record = {
            "order_id": order["order_id"],
            "payment_id": capture["payment_id"],
            "receipt": order["receipt"],
            "amount": capture["amount"],
            "currency": order["currency"],
            "captured_at": capture["captured_at"],
        }
        return GatewayPayment(
            gateway_order_id=order["order_id"],
            gateway_payment_id=capture["payment_id"],
            payment_ref=order["receipt"],
            amount_paise=capture["amount"],
            currency=order["currency"],
            captured_at=_from_iso(capture["captured_at"]),
            raw=json.dumps(record, separators=(",", ":")).encode(),
        )

    # --- pure -----------------------------------------------------------------------------------------------

    def verify(self, *, body: bytes, headers: Mapping[str, str], now: datetime) -> Verified | Rejection:
        if len(body) > MAX_BODY_BYTES:
            return Rejection(base.TOO_LARGE)
        if not body:
            return Rejection(base.MALFORMED)
        header = next((value for key, value in headers.items() if key.lower() == HEADER.lower()), None)
        if header is None:
            return Rejection(base.SIGNATURE_MISSING)
        if not isinstance(header, str) or not PRINTABLE.match(header):
            return Rejection(base.MALFORMED)
        parsed = HEADER_PATTERN.match(header)
        if parsed is None:
            return Rejection(base.MALFORMED)
        stamp, presented = parsed.group(1), parsed.group(2)
        valid = False
        for secret in self._secrets():  # every secret is tried: no early exit
            expected = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
            valid |= hmac.compare_digest(expected, presented)
        if not valid:
            return Rejection(base.SIGNATURE_INVALID)
        signed_at = datetime.fromtimestamp(int(stamp), UTC)
        age = (now - signed_at).total_seconds()
        if age > MAX_AGE_SECONDS or age < -MAX_AHEAD_SECONDS:
            return Rejection(base.TIMESTAMP_OUT_OF_RANGE)
        return Verified(body=body, signature=header, signed_at=signed_at)

    @staticmethod
    def _secrets() -> list[str]:
        configured = [
            s for s in getattr(settings, "PAYMENT_WEBHOOK_SECRETS", []) if len(s) >= MIN_SECRET_LENGTH
        ]
        return configured[:2]

    def parse(self, *, verified: Verified) -> GatewayEvent:
        body = verified.body
        try:
            document = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return _other(body)
        if not isinstance(document, dict):
            return _other(body)
        event_id, name, payload = document.get("id"), document.get("event"), document.get("payload", {})
        if not isinstance(event_id, str) or not EVENT_ID.match(event_id) or not isinstance(payload, dict):
            return _other(body)
        kind = EVENT_KINDS.get(name) if isinstance(name, str) else None
        created = document.get("created_at")
        occurred = (
            datetime.fromtimestamp(created, UTC)
            if isinstance(created, int) and not isinstance(created, bool) and 0 < created < 4_102_444_800
            else None
        )
        order_id, payment_id = payload.get("order_id"), payload.get("payment_id")
        receipt, amount, currency = payload.get("receipt"), payload.get("amount"), payload.get("currency")
        fields_valid = (
            (order_id is None or (isinstance(order_id, str) and GATEWAY_ID.match(order_id)))
            and (payment_id is None or (isinstance(payment_id, str) and GATEWAY_ID.match(payment_id)))
            and (receipt is None or (isinstance(receipt, str) and REF_PATTERN.match(receipt)))
            and (
                amount is None
                or (
                    isinstance(amount, int)
                    and not isinstance(amount, bool)
                    and 1 <= amount <= MAX_AMOUNT_PAISE
                )
            )
            and (currency is None or currency == "INR")
        )
        if not fields_valid:
            return _other(body)
        if kind is None:
            kind = EventKind.OTHER
        if kind in CAPTURE_LIKE and None in (order_id, payment_id, amount, currency):
            return _other(body)
        return GatewayEvent(
            event_key=f"evt:{event_id}",
            kind=kind,
            gateway_order_id=order_id,
            gateway_payment_id=payment_id,
            payment_ref=receipt,
            amount_paise=amount,
            currency=currency,
            occurred_at=occurred,
        )
