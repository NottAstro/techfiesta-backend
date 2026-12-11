"""Vocabularies, the state machine and the CHECK text generated from them (PY-2, PY-4; SRS FR-PAY-8).

`migrations/0001_initial.py` carries the CHECK text as SQL; `tests/payments/test_payment_schema.py` proves it
equals what these builders generate, so the code and the database cannot drift apart.
"""

from __future__ import annotations

from enum import StrEnum


class Flow(StrEnum):
    """FR-PAY-2: three isolated categories of real money."""

    REGISTRATION = "REGISTRATION"
    TOPUP = "TOPUP"
    ACCOMMODATION = "ACCOMMODATION"


class TargetType(StrEnum):
    """FR-PAY-9, FR-DATA-3a. There is no `REGISTRATION` target: a payment never points at one registration."""

    REGISTRATION_ORDER = "REGISTRATION_ORDER"
    TOPUP = "TOPUP"
    ACCOMMODATION_APPLICATION = "ACCOMMODATION_APPLICATION"


FLOW_OF: dict[TargetType, Flow] = {
    TargetType.REGISTRATION_ORDER: Flow.REGISTRATION,
    TargetType.TOPUP: Flow.TOPUP,
    TargetType.ACCOMMODATION_APPLICATION: Flow.ACCOMMODATION,
}


class State(StrEnum):
    """FR-PAY-8, with the exits from INITIATED the owner approved (SD-120, OQ-P3 (a))."""

    INITIATED = "INITIATED"
    PENDING = "PENDING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


OPEN_STATES = (State.INITIATED, State.PENDING)
TERMINAL_STATES = (State.SUCCESS, State.FAILED, State.CANCELLED, State.EXPIRED)

# The only edges (plan section 6.1). Nothing leaves a terminal state.
EDGES: tuple[tuple[State, State], ...] = (
    (State.INITIATED, State.PENDING),
    (State.INITIATED, State.EXPIRED),
    (State.INITIATED, State.CANCELLED),
    (State.PENDING, State.SUCCESS),
    (State.PENDING, State.FAILED),
    (State.PENDING, State.CANCELLED),
    (State.PENDING, State.EXPIRED),
)


class Source(StrEnum):
    """Who moved a payment (a history row's `source`)."""

    INITIATE = "INITIATE"
    GATEWAY_ORDER = "GATEWAY_ORDER"
    WEBHOOK = "WEBHOOK"
    RECONCILIATION = "RECONCILIATION"
    EXPIRY_JOB = "EXPIRY_JOB"
    TARGET_CLOSE = "TARGET_CLOSE"


class Reason(StrEnum):
    """`terminal_reason`: why a payment ended without SUCCESS."""

    TIMEOUT = "TIMEOUT"  # FR-PAY-11: the pending timeout passed (deadline_source SETTING)
    TARGET_DEADLINE = "TARGET_DEADLINE"  # the target's own deadline passed first (deadline_source TARGET)
    TARGET_EXPIRED = "TARGET_EXPIRED"  # the target expired and closed its open payments (S-10)
    TARGET_CLOSED = "TARGET_CLOSED"  # the target was closed another way (S-10)
    GATEWAY_FAILED = "GATEWAY_FAILED"  # the gateway reported the order failed
    GATEWAY_CANCELLED = "GATEWAY_CANCELLED"  # the gateway reported the order cancelled
    SUPERSEDED = "SUPERSEDED"  # a stale INITIATED payment with no gateway order, replaced (OQ-P3 (a))


REASONS_BY_STATE: dict[State, tuple[Reason, ...]] = {
    State.EXPIRED: (Reason.TIMEOUT, Reason.TARGET_DEADLINE, Reason.TARGET_EXPIRED),
    State.CANCELLED: (Reason.TARGET_CLOSED, Reason.GATEWAY_CANCELLED, Reason.SUPERSEDED),
    State.FAILED: (Reason.GATEWAY_FAILED,),
}


class DeadlineSource(StrEnum):
    SETTING = "SETTING"  # now + the payment pending timeout was the earlier bound
    TARGET = "TARGET"  # the target's own deadline (`Quote.not_after`) was the earlier or equal bound


class AppliedOutcome(StrEnum):
    APPLIED = "APPLIED"
    NOT_APPLIED = "NOT_APPLIED"


class EventKind(StrEnum):
    """What a verified gateway event means, normalised by the adapter (PY-6, review M-6)."""

    CAPTURED = "CAPTURED"
    ATTEMPT_FAILED = "ATTEMPT_FAILED"  # one failed attempt: never terminal, the gateway lets the payer retry
    ORDER_FAILED = "ORDER_FAILED"
    CANCELLED = "CANCELLED"
    REFUNDED = "REFUNDED"  # listed in reconciliation, no state change
    DISPUTED = "DISPUTED"  # listed in reconciliation, no state change
    OTHER = "OTHER"


class ReceiptOutcome(StrEnum):
    RECEIVED = "RECEIVED"  # stored, not yet decided
    APPLIED = "APPLIED"  # the event moved the payment
    DUPLICATE = "DUPLICATE"  # the effect was already in place
    ATTEMPT_FAILED = "ATTEMPT_FAILED"
    LATE_CAPTURE = "LATE_CAPTURE"  # a capture after the payment ended (OQ-P2 (a)): never applied
    DUPLICATE_CAPTURE = "DUPLICATE_CAPTURE"  # a second gateway payment against one target (FR-ANL-16)
    ORDER_MISMATCH = "ORDER_MISMATCH"  # the gateway order is not the one recorded (review H-3): never applied
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"  # amount or currency differs (PY-8): never applied
    REFUNDED = "REFUNDED"
    DISPUTED = "DISPUTED"
    UNMATCHED = "UNMATCHED"  # no payment: only the hash and ids are kept (review M-3)
    IGNORED = "IGNORED"  # nothing to do: only the hash and ids are kept (review M-3)


FINAL_OUTCOMES = tuple(o for o in ReceiptOutcome if o is not ReceiptOutcome.RECEIVED)
BODYLESS_OUTCOMES = (ReceiptOutcome.UNMATCHED, ReceiptOutcome.IGNORED)


class ReceiptSource(StrEnum):
    WEBHOOK = "WEBHOOK"
    RECONCILIATION = "RECONCILIATION"  # OQ-P1 (a): an Admin applied a missed capture


MAX_AMOUNT_PAISE = 1_000_000_000  # TD-14: one billion paise, as one coin amount
MAX_BODY_BYTES = 65_536  # the webhook body cap (plan section 10)


def sql_list(values) -> str:
    return ", ".join(f"'{value}'" for value in values)


def edge_check_sql() -> str:
    """`hist_edge`: the first row of a chain, or a drawn edge. NULL-safe (every branch tests the nullable
    `from_state` with IS [NOT] NULL)."""
    pairs = ", ".join(f"('{a}', '{b}')" for a, b in EDGES)
    return (
        "(from_state IS NULL AND to_state = 'INITIATED') "
        f"OR (from_state IS NOT NULL AND (from_state, to_state) IN ({pairs}))"
    )


def flow_target_check_sql() -> str:
    pairs = ", ".join(f"('{FLOW_OF[t]}', '{t}')" for t in TargetType)
    return f"(flow, target_type) IN ({pairs})"
