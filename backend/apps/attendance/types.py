"""Codes of the check-in API (plan 4.6e CI-2, CI-6, CI-7; B-1)."""

from __future__ import annotations

from enum import StrEnum


class Method(StrEnum):
    QR = "QR"
    KEY = "KEY"
    MANUAL = "MANUAL"


class KeyReason(StrEnum):
    CAMERA_UNAVAILABLE = "CAMERA_UNAVAILABLE"
    QR_UNREADABLE = "QR_UNREADABLE"
    NO_QR_PRESENTED = "NO_QR_PRESENTED"


class Outcome(StrEnum):
    CHECKED_IN = "CHECKED_IN"
    ALREADY_CHECKED_IN = "ALREADY_CHECKED_IN"
    REFUSED = "REFUSED"


class Refusal(StrEnum):
    """CI-7. `WRONG_EVENT` never names the other event; `NOT_REGISTERED` is one answer for every miss."""

    UNPAID = "UNPAID"
    AWAITING_TEAM_CONFIRMATION = "AWAITING_TEAM_CONFIRMATION"
    CANCELLED = "CANCELLED"
    VOID = "VOID"
    WRONG_EVENT = "WRONG_EVENT"
    QR_INVALID = "QR_INVALID"
    NOT_REGISTERED = "NOT_REGISTERED"
    ACCOUNT_RESTRICTED = "ACCOUNT_RESTRICTED"
    ROSTER_NOT_LOCKED = "ROSTER_NOT_LOCKED"


# A registration in one of these states is refused with the matching reason (FR-REG-30).
STATE_REFUSALS = {
    "PENDING_PAYMENT": Refusal.UNPAID,
    "PENDING_TEAM_CONFIRMATION": Refusal.AWAITING_TEAM_CONFIRMATION,
    "CANCELLED": Refusal.CANCELLED,
    "VOID": Refusal.VOID,
}
