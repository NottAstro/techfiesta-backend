"""Fixed values and patterns of the top-up slice (docs/phase-4/4.11a-TOPUPS-CP0-PLAN.md, with
docs/phase-4/4.6b-4.11a-CP0-ADOPTION.md, which wins where they differ)."""

from __future__ import annotations

import re
from enum import StrEnum

SOURCE_TYPE = "topup"  # the ledger source type (`sources.register` in `TopupsConfig.ready`)
REF_PREFIX = "TU-"
REF_PATTERN = re.compile(r"^TU-[0-9A-HJKMNP-TV-Z]{8}\Z", re.ASCII)
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$", re.ASCII)
MAX_REF_ATTEMPTS = 3  # TU-21: reference redraws on a collision (4.12a M-1)

# TU-5, B-2: a top-up is a whole number of rupees. 10^9 paise is the payments ceiling (`MAX_AMOUNT_PAISE`) and
# 10^9 coins is the ledger's `MAX_AMOUNT`.
PAISE_PER_RUPEE = 100
MAX_AMOUNT_PAISE = 1_000_000_000
MAX_COINS = 1_000_000_000
MIN_RATE, MAX_RATE = 1, 10_000  # TU-4, B-1: whole coins per rupee

# TU-8: the terms are code-owned and versioned. Bump this with any edit to `terms.py`.
TERMS_VERSION = 1
MAX_ISO_LENGTH = 40  # the `coin_expiry_at` echoed by the client

EXPIRE_BATCH = 500  # TU-16
MAX_PAYMENT_LABEL = 80


class State(StrEnum):
    AWAITING_PAYMENT = "AWAITING_PAYMENT"  # FR-TOP-7: TOPUP_PENDING written
    CREDITED = "CREDITED"
    UNFULFILLED = "UNFULFILLED"  # "closed unfulfilled"


class CloseReason(StrEnum):
    PAYMENT_FAILED = "PAYMENT_FAILED"
    PAYMENT_CANCELLED = "PAYMENT_CANCELLED"
    EXPIRED = "EXPIRED"
    SPENDING_CLOSED = "SPENDING_CLOSED"


class ClosedBy(StrEnum):
    """Why the availability check refuses """

    RATE_UNSET = "RATE_UNSET"
    SPENDING_CLOSED = "SPENDING_CLOSED"
    CLOSED_BY_ADMIN = "CLOSED_BY_ADMIN"  # FR-TOP-6c
    STOCK_GUARD = "STOCK_GUARD"  # FR-TOP-6b; participants are told only "CLOSED"
