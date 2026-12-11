"""The provider-neutral gateway adapter (plan section 5.3; OD-01: the fake only, no live gateway).

Pure functions (`verify`, `parse`) never touch the network or the database. The network calls (`create_order`,
`fetch_order`, `list_payments`) run between transactions, never inside an atomic block (R6), each with a 10 s
timeout. A live adapter must pass `tests/payments/adapter_contract.py`, and AT-PAY-03 is re-run on it before
go-live (review L-8).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from ..types import EventKind

NETWORK_TIMEOUT_SECONDS = 10

# Reason codes of a rejected webhook (plan section 6.2 step 3).
SIGNATURE_INVALID = "SIGNATURE_INVALID"
SIGNATURE_MISSING = "SIGNATURE_MISSING"
TIMESTAMP_OUT_OF_RANGE = "TIMESTAMP_OUT_OF_RANGE"
TOO_LARGE = "TOO_LARGE"
MALFORMED = "MALFORMED"
REJECTION_CODES = (SIGNATURE_INVALID, SIGNATURE_MISSING, TIMESTAMP_OUT_OF_RANGE, TOO_LARGE, MALFORMED)


class GatewayUnavailable(Exception):
    """The gateway could not be reached or refused the call: initiation answers 503 and may be retried with
    the same `Idempotency-Key`."""


@dataclass(frozen=True)
class GatewayOrder:
    gateway_order_id: str


@dataclass(frozen=True)
class Rejection:
    """A webhook that failed verification. Carries a code only: nothing from the body (it is untrusted)."""

    code: str


@dataclass(frozen=True)
class Verified:
    """A webhook whose signature checked out. `signature` is the verified header value; `signed_at` the
    gateway's own timestamp, when the provider signs one."""

    body: bytes
    signature: str
    signed_at: datetime | None


@dataclass(frozen=True)
class GatewayEvent:
    """A verified event's validated scalars. An event with an invalid field is kind OTHER with an
    `event_key` of `sha256:<hex of the signed bytes>`. Every value is taken from the signed bytes only."""

    event_key: str
    kind: EventKind
    gateway_order_id: str | None
    gateway_payment_id: str | None
    payment_ref: str | None  # our `PY-` receipt, as the gateway echoes it
    amount_paise: int | None
    currency: str | None
    occurred_at: datetime | None


@dataclass(frozen=True)
class GatewayPayment:
    """One captured payment as the gateway reports it (reconciliation)."""

    gateway_order_id: str
    gateway_payment_id: str
    payment_ref: str | None
    amount_paise: int
    currency: str
    captured_at: datetime
    raw: bytes  # the fetched record, stored as evidence by `apply_missed` (at most MAX_BODY_BYTES)


class GatewayAdapter(Protocol):
    """The whole interface a gateway adapter implements; a live adapter (OD-01 follow-up, Razorpay first)
    slots in
    here and passes `tests/payments/adapter_contract.py`. Mapping of the neutral names: `create_order`
    creates the
    order idempotently on our receipt; `verify` is the webhook signature check over the RAW body (it never
    parses
    first); `fetch_order` is the fetch of a captured payment by gateway order; `list_payments` serves
    reconciliation; `parse` normalises a verified event; `checkout_params` is what the client may see."""

    name: str

    def create_order(
        self, *, receipt: str, amount_paise: int, currency: str, expires_at: datetime
    ) -> GatewayOrder:
        """Network. Must be idempotent on `receipt` (our `PY-` ref): a second call returns the same order.
        An adapter whose gateway is not idempotent emulates it (review H-3). Raises `GatewayUnavailable`."""

    def checkout_params(self, *, gateway_order_id: str) -> dict[str, str]:
        """Publishable values only, for the client's checkout widget. Never a secret."""

    def verify(self, *, body: bytes, headers: Mapping[str, str], now: datetime) -> Verified | Rejection:
        """Pure. Constant-time (`hmac.compare_digest`), up to two secrets for rotation, a replay window
        when the provider signs a timestamp. Called before any parsing."""

    def parse(self, *, verified: Verified) -> GatewayEvent:
        """Pure. Only after `verify`."""

    def fetch_order(self, *, gateway_order_id: str) -> GatewayPayment | None:
        """Network (reconciliation): the order's captured payment, or None when none was captured."""

    def list_payments(self, *, since: datetime, until: datetime) -> list[GatewayPayment]:
        """Network (reconciliation): every payment captured in the window."""
