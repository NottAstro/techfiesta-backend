# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""Fixed values of the reconciliation slice (docs/phase-4/4.14-ANALYTICS-CLOSEOUT-CP0-PLAN.md, section 4.14b).

Every value here is written once; the migration's CHECKs and the tests compare against these constants (the
schema tests read the CHECK text back from the database)."""

from __future__ import annotations

import re
from enum import StrEnum

REF_PREFIX = "RR-"
REF_PATTERN = re.compile(r"^RR-[0-9A-HJKMNP-TV-Z]{8}\Z", re.ASCII)
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$", re.ASCII)
PAYMENT_REF_PATTERN = re.compile(r"^PY-[0-9A-HJKMNP-TV-Z]{8}\Z", re.ASCII)
ORDER_REF_PATTERN = re.compile(r"^OR-[0-9A-HJKMNP-TV-Z]{8}\Z", re.ASCII)
LEDGER_REF_PATTERN = re.compile(r"^TX-[0-9A-HJKMNP-TV-Z]{8}\Z", re.ASCII)

CLOSE_CONFIRMATION = "CLOSE RECONCILIATION"
REOPEN_CONFIRMATION = "REOPEN RECONCILIATION"

STALE_RUN_MINUTES = 15  # RC-2: a RUNNING run older than this is failed by the sweep
MAX_ITEMS_PER_RUN = 5000  # a run that finds more is FAILED (TOO_MANY_ITEMS), never a partial report
PAGE_SIZE = 100
BATCH = 500  # order ids per query batch (the registrations.verify pattern)
OPEN_RECEIPT_MINUTES = 10  # P-3: a RECEIVED receipt older than this is an unprocessed webhook
EXPORT_WINDOW_DAYS = 31


class RunState(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"


ACTIVE_RUN_STATES = (RunState.QUEUED, RunState.RUNNING)


class Scope(StrEnum):
    FULL = "FULL"
    WINDOW = "WINDOW"


class RunError(StrEnum):
    GATEWAY_ERROR = "GATEWAY_ERROR"
    STALE = "STALE"
    TOO_MANY_ITEMS = "TOO_MANY_ITEMS"
    INTERNAL = "INTERNAL"


class Kind(StrEnum):
    PAYMENT = "PAYMENT"
    ORDER = "ORDER"
    SHORTFALL = "SHORTFALL"
    VENDOR = "VENDOR"
    OTHER = "OTHER"


class Disposition(StrEnum):
    RESOLVED_OUTSIDE = "RESOLVED_OUTSIDE"
    REFUND_OUTSIDE_SYSTEM = "REFUND_OUTSIDE_SYSTEM"
    ACCEPTED_LOSS = "ACCEPTED_LOSS"
    EXPLAINED = "EXPLAINED"


class CloseState(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class EventKind(StrEnum):
    CLOSED = "CLOSED"
    REOPENED = "REOPENED"


class CheckStatus(StrEnum):
    PASS = "PASS"  # noqa: S105  (a check verdict, not a credential)
    FAIL = "FAIL"
    NOT_BUILT = "NOT_BUILT"
    STALE = "STALE"


# The three flows reconciled against the gateway (P-1), in the order the report lists them.
FLOWS = ("REGISTRATION", "TOPUP", "ACCOMMODATION")

# The order checks of FR-ANL-16a, by the SRS row (1 to 6).
ORDER_CHECKS = (
    "TOTAL_MISMATCH",  # row 1: order total differs from the sum of its line items
    "CHILD_NOT_PAID",  # row 2: order paid, a child registration never marked paid
    "ACTIVE_RESERVATION_ON_CLOSED",  # row 3: order EXPIRED or FAILED with an ACTIVE reservation
    "NO_CONVERTED_RESERVATION",  # row 4: order paid, no reservation converted
    "CHILD_PAID_NO_PAID_ORDER",  # row 5: child paid, no paid parent
    "GATEWAY_AMOUNT_MISMATCH",  # row 6: the gateway amount differs from the order total
)

# The eleven integrity modules of check I-1, a fixed list: an absent one blocks (NOT_BUILT). 4.14b2 added
# attendance, sidequest and results; 4.14c added challenges.
VERIFY_MODULES = (
    "apps.ledger.verify",
    "apps.payments.verify",
    "apps.registrations.verify",
    "apps.predictions.verify",
    "apps.redemption.verify",
    "apps.accommodation.verify",
    "apps.topups.verify",
    "apps.attendance.verify",
    "apps.sidequest.verify",
    "apps.results.verify",
    "apps.challenges.verify",
)
# I-1 runs inside every dry run, close and drift view: database checks only. `manage.py sidequest_verify` and
# `challenges_verify` still re-read and hash every stored file.
VERIFY_OPTIONS = {
    "apps.sidequest.verify": {"hash_files": False},
    "apps.challenges.verify": {"hash_files": False},
}

EXPORT_KINDS = (
    "registrations",
    "participants",
    "payments",
    "ledger",
    "predictions",
    "attendance",
    "attempts",
    "challenges",
    "closeout_report",
)
