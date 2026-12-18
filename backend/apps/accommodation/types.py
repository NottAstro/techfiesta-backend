"""Vocabulary of the accommodation app: states, the allowed state edges, formats (4.13a plan sections 3, 5.7).

The state set and the edges are also written, as SQL, in `migrations/0001_initial.py`; a test compares the
two.
"""

from __future__ import annotations

import re
from enum import StrEnum


class ApplicationState(StrEnum):
    SUBMITTED = "SUBMITTED"  # form completed, charge computed, payment not yet made (SRS 12.5)
    PAID = "PAID"  # payment webhook-confirmed
    CONFIRMED = "CONFIRMED"  # accepted, included in the warden export
    REJECTED = "REJECTED"  # Admin declined, with reason
    EXPIRED = "EXPIRED"  # the hold lapsed before payment (ED-19 (2))
    COMPLETED = "COMPLETED"  # festival over (4.13b)


# Places are held (FR-ACM-12d) while the application is in one of these states.
HOLDING_STATES = (
    ApplicationState.SUBMITTED,
    ApplicationState.PAID,
    ApplicationState.CONFIRMED,
    ApplicationState.COMPLETED,
)
# Held and not yet paid: the hold lapses (the sweep), and payment is still possible.
UNPAID_STATES = (ApplicationState.SUBMITTED,)
# Paid for: the money has been received (the organisers may still reject, FR-ACM-16).
PAID_STATES = (ApplicationState.PAID, ApplicationState.CONFIRMED, ApplicationState.COMPLETED)
# The edges the database guard allows (AC-9).
EDGES = (
    ("SUBMITTED", "PAID"),  # adoption M-1: PENDING_PAYMENT is not stored; "awaiting payment" is derived
    ("SUBMITTED", "EXPIRED"),
    ("PAID", "CONFIRMED"),
    ("PAID", "REJECTED"),
    ("CONFIRMED", "REJECTED"),
    ("CONFIRMED", "COMPLETED"),
    # 4.13d: an application with no amount is decided without a payment (the database refuses these two for a
    # charged row).
    ("SUBMITTED", "CONFIRMED"),
    ("SUBMITTED", "REJECTED"),
)


class GenderSource(StrEnum):
    SELF = "SELF"  # the person recorded their own (ED-32: the only kind a participant writes)
    ADMIN = "ADMIN"  # an Admin corrected it


class IdentityKind(StrEnum):
    SELF = "SELF"  # the applicant
    SAP = "SAP"
    UUID = "UUID"  # a Unique User ID


class Preference(StrEnum):
    YES = "YES"
    NO = "NO"


class MyState(StrEnum):
    """The participant's "My Accommodation" states (product design section 1)."""

    NOT_REQUESTED = "NOT_REQUESTED"
    NOT_NEEDED = "NOT_NEEDED"
    INTERESTED = "INTERESTED"
    AWAITING_PAYMENT = "AWAITING_PAYMENT"
    PAYMENT_VERIFICATION_PENDING = "PAYMENT_VERIFICATION_PENDING"
    UNDER_REVIEW = "UNDER_REVIEW"  # paid, waiting for the organisers (review required, ED-19 (1))
    CONFIRMED = "CONFIRMED"
    PAYMENT_NOT_COMPLETED = "PAYMENT_NOT_COMPLETED"
    REJECTED = "REJECTED"


class ClosedReason(StrEnum):
    NOT_OPEN = "NOT_OPEN"  # the Admin has not opened applications
    NOT_YET_OPEN = "NOT_YET_OPEN"
    CLOSED = "CLOSED"
    FULL = "FULL"


REF_PREFIX = "AC-"
REF_PATTERN = re.compile(r"^AC-[0-9A-HJKMNP-TV-Z]{8}\Z")
CASH_REF_PATTERN = re.compile(r"^CS-[0-9A-HJKMNP-TV-Z]{8}\Z")  # 4.13e: a cash record
CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,23}\Z")  # a gender option code
UNIQUE_USER_ID_REGEX = re.compile(r"^TF26-[0-9A-HJKMNP-TV-Z]{8}\Z")
SAP_PATTERN = re.compile(r"^[0-9]{8,12}\Z")
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}\Z")  # Idempotency-Key

MAX_PEOPLE = 4
MAX_OTHERS = MAX_PEOPLE - 1
MAX_NIGHTS = 31
MAX_OPTIONS = 20
MAX_INSTRUCTIONS = 4000
MAX_CAPACITY = 100_000
MIN_HOLD_MINUTES = 5
MAX_HOLD_MINUTES = 1440
