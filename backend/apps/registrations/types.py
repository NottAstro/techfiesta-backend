"""States and codes of the registration records (plan sections 3 and 4; SRS section 5.2a, 5.3)."""

from __future__ import annotations

from enum import StrEnum


class OrderState(StrEnum):
    AWAITING_PAYMENT = "AWAITING_PAYMENT"
    PAID = "PAID"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"
    COMPLETED = "COMPLETED"


class ReservationState(StrEnum):
    ACTIVE = "ACTIVE"
    CONVERTED = "CONVERTED"
    RELEASED = "RELEASED"


class RegistrationState(StrEnum):
    PENDING_PAYMENT = "PENDING_PAYMENT"
    PENDING_TEAM_CONFIRMATION = "PENDING_TEAM_CONFIRMATION"
    CONFIRMED = "CONFIRMED"
    CHECKED_IN = "CHECKED_IN"
    CANCELLED = "CANCELLED"
    VOID = "VOID"


class VoidReason(StrEnum):
    ORDER_EXPIRED = "ORDER_EXPIRED"
    ORDER_FAILED = "ORDER_FAILED"
    ROSTER_LOCK = "ROSTER_LOCK"
    EVENT_ENDED = "EVENT_ENDED"  # 4.6d: a held row when its event ends (RL-23)


class ReleaseReason(StrEnum):
    ORDER_EXPIRED = "ORDER_EXPIRED"
    ORDER_FAILED = "ORDER_FAILED"
    EVENT_CANCELLED = "EVENT_CANCELLED"  # 4.6d: a capture landed after its event's cancellation (H-h)


class HistoryCause(StrEnum):
    SUBMITTED = "SUBMITTED"
    RESERVATION_LAPSED = "RESERVATION_LAPSED"
    PAYMENT_SUCCEEDED = "PAYMENT_SUCCEEDED"
    PAYMENT_FAILED = "PAYMENT_FAILED"
    PAYMENT_EXPIRED = "PAYMENT_EXPIRED"
    ZERO_TOTAL = "ZERO_TOTAL"
    CHILDREN_FINAL = "CHILDREN_FINAL"
    EVENT_CANCELLED = "EVENT_CANCELLED"  # 4.6d: an open order closed by its event's cancellation


class ActorType(StrEnum):
    PARTICIPANT = "PARTICIPANT"
    STAFF = "STAFF"
    SYSTEM = "SYSTEM"


# A registration holds a place (and blocks a duplicate) in every state but these (FR-DATA-2).
INACTIVE_REGISTRATION_STATES = (RegistrationState.CANCELLED.value, RegistrationState.VOID.value)
# The registrations that count as "confirmed" for a prerequisite (SD-106 (1), FR-CFG-9; ED-04).
CONFIRMED_STATES = (RegistrationState.CONFIRMED.value, RegistrationState.CHECKED_IN.value)
