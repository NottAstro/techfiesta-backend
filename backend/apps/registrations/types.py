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
    MEMBER_REMOVED = "MEMBER_REMOVED"  # 4.6c1 TM-3: a member the leader removed (CANCELLED is the Admin's)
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


class TeamRole(StrEnum):
    LEADER = "LEADER"
    MEMBER = "MEMBER"


class SlotState(StrEnum):
    """A team slot (SRS section 16.2 TeamMember / Invitation; 4.6c1 plan section 3)."""

    INVITED = "INVITED"
    ACCEPTED = "ACCEPTED"
    DECLINED = "DECLINED"
    REMOVED = "REMOVED"
    EXPIRED = "EXPIRED"


class ExpireReason(StrEnum):
    ORDER_EXPIRED = "ORDER_EXPIRED"
    ORDER_FAILED = "ORDER_FAILED"
    ROSTER_LOCK = "ROSTER_LOCK"  # 4.6d
    TEAM_CANCELLED = "TEAM_CANCELLED"  # 4.6d


class HeldReason(StrEnum):
    """Why a PENDING_TEAM_CONFIRMATION registration waits (4.6c1 TM-13, review M-4; ED-C19 (c)). The set is
    complete for CP-3: SLOT_OPEN (the plan's B-1 (b)) is gone because a ready team confirms at payment."""

    ROSTER_LOCKED = "ROSTER_LOCKED"
    OUTSTANDING_INVITATIONS = "OUTSTANDING_INVITATIONS"
    TEAM_SIZE = "TEAM_SIZE"
    ACCOUNT_NOT_ACTIVE = "ACCOUNT_NOT_ACTIVE"
    INELIGIBLE = "INELIGIBLE"
    LOCK_SET_STALE = "LOCK_SET_STALE"
    EVENT_CLOSED = "EVENT_CLOSED"


# A registration holds a place (and blocks a duplicate) in every state but these (FR-DATA-2).
INACTIVE_REGISTRATION_STATES = (RegistrationState.CANCELLED.value, RegistrationState.VOID.value)
# The registrations that count as "confirmed" for a prerequisite (SD-106 (1), FR-CFG-9; ED-04).
CONFIRMED_STATES = (RegistrationState.CONFIRMED.value, RegistrationState.CHECKED_IN.value)
