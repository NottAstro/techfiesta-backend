"""The payable seam, word for word (docs/phase-4/4.5-4.6a-CP0-ADOPTION.md section 2, S-1 to S-11).

A payable is a business app's side of a payment: the thing being paid for (a registration order, a top-up, an
accommodation application). The payments core never imports a business app; a business app registers one
handler per target type from its `AppConfig.ready` (`apps.payments.api.register`) and imports only
`apps.payments.api` and `apps.payments.payables`. An AST guard checks each direction.

Principles (adoption section 2):
* Payments are inserted only by 4.5's initiation transaction.
* Ids crossing the seam are bigint primary keys; refs appear only at the HTTP boundary (S-2, S-9).
* The target is always locked before the payment, and the core locks nothing before `acquire()`.
* Each side writes only its own tables and its own audit rows.

Everything is keyword-only (TD-49 (a)); there is no `**`.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import ClassVar, Literal, Protocol

from .types import MAX_AMOUNT_PAISE
from .types import TargetType as TargetType  # re-exported: a handler imports only `api` and `payables` (C-1)

LABEL_MAX = 80
NOT_APPLIED_REASON = re.compile(r"^[A-Z_]{3,64}$")
# The only refusals a handler may raise from `quote()`: codes of the SRS section 15.5 catalogue.
REFUSAL_CODES = frozenset({"RESERVATION_EXPIRED", "ORDER_ALREADY_PAID"})


class Purpose(StrEnum):
    """Why a block takes the target's locks (S-3)."""

    INITIATE = "INITIATE"  # payment initiation, Tx1
    RECORD_ORDER = "RECORD_ORDER"  # payment initiation, Tx2: the gateway order is recorded
    CONFIRM = "CONFIRM"  # a CAPTURED receipt, or `apply_missed`
    FAIL = "FAIL"  # ORDER_FAILED or CANCELLED
    EXPIRE = "EXPIRE"  # the payments expiry job
    CLOSE = "CLOSE"  # the payable's own close (S-10)


@dataclass(frozen=True)
class TargetLock:
    """Proof that the target's locks are held in the current atomic block. Built only by
    `payables.target_locked()`, called at the end of `acquire`. `path` is (transaction id, savepoint
    ids...), as `ledger.locks.current_path`: it stops being live when its block ends."""

    target_type: str
    target_id: int
    payer_id: int
    purpose: Purpose
    path: tuple


@dataclass(frozen=True)
class Quote:
    """What a target asks the payer to pay. `not_after` is the target's own deadline (a reservation's expiry),
    or None when it has none."""

    amount_paise: int
    not_after: datetime | None
    label: str

    def __post_init__(self) -> None:
        amount = self.amount_paise
        if isinstance(amount, bool) or not isinstance(amount, int) or not 1 <= amount <= MAX_AMOUNT_PAISE:
            raise ValueError("A quote is a whole number of paise from 1 to 10^9.")
        if not isinstance(self.label, str) or not self.label or len(self.label) > LABEL_MAX:
            raise ValueError(f"A quote label is 1 to {LABEL_MAX} characters.")
        if self.not_after is not None and self.not_after.tzinfo is None:
            raise ValueError("A quote deadline carries an offset.")


@dataclass(frozen=True)
class PaymentView:
    """A frozen read of one payment, as handed to a callback or returned by `api` reads (S-11)."""

    id: int
    ref: str
    target_type: str
    target_id: int
    payer_id: int
    amount_paise: int
    currency: str
    state: str
    gateway_order_id: str | None
    gateway_payment_id: str | None
    expires_at: datetime
    deadline_source: str
    terminal_reason: str | None
    applied_outcome: str | None
    created_at: datetime
    state_changed_at: datetime
    correlation_id: uuid.UUID  # of the transaction that produced this view: callbacks reuse it (FR-AUD-2)
    # `on_success` only: when the signed webhook notice of this capture was received (owner decision 16), so a
    # payable judges its own deadline on that instant; None for an Admin-applied capture and for plain reads.
    notice_received_at: datetime | None = None


@dataclass(frozen=True)
class Applied:
    """`on_success` confirmed the target."""


@dataclass(frozen=True)
class NotApplied:
    """`on_success` could not confirm the target (a business refusal, never an exception, H-5). The payment is
    still SUCCESS (the money moved) and reconciliation lists it as SUCCESS_NOT_APPLIED."""

    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.reason, str) or not NOT_APPLIED_REASON.fullmatch(self.reason):
            raise ValueError("A NotApplied reason is 3 to 64 capital letters and underscores.")


@dataclass(frozen=True)
class ClosedPayments:
    """What `close_open` did: the payments it moved, and the SUCCESS payment the target already has, if any
    (the caller then must not expire or cancel the target)."""

    closed: tuple[PaymentView, ...]
    succeeded: PaymentView | None


class PayableRefusal(Exception):
    """`quote()` refuses: the answer is 409 with this catalogue code and field."""

    def __init__(self, code: str, field: str, message: str) -> None:
        super().__init__(message)
        if code not in REFUSAL_CODES:
            raise ValueError(f"{code!r} is not a code a payable may refuse with.")
        self.code = code
        self.field = field
        self.message = message


class PayableNotReady(Exception):
    """The handler cannot run this callback yet (4.6a before 4.6b). The webhook answers 503, the receipt stays
    RECEIVED and the jobs skip."""


class PaymentBusy(Exception):
    """`close_open(skip_locked=True)` skipped a payment that another transaction holds."""


class PayableMisuse(Exception):
    """A handler or caller broke the seam's rules (a stale lock, a wrong purpose). A programming
    error: 500."""


class Payable(Protocol):
    """The handler a business app registers (S-2 to S-9). Every method is keyword-only.

    Optional, so not declared here: `recheck_new_order(*, lock)`. The core calls it under the target lock
    before a resumed request opens the FIRST gateway order of an INITIATED payment; `PayableRefusal` cancels
    that payment and answers 409. A handler without it resumes as before.

    Also optional: `on_late_capture(*, lock, payment)`, under a CONFIRM lock, when money was captured for a
    payment that already ended and so is never applied. It may run more than once for one payment."""

    target_type: ClassVar[str]

    def resolve(self, *, ref: str, payer_id: int) -> int | None:
        """S-2. The target's primary key for the payer's own ref; None (404) for an unknown, malformed or
        foreign ref, or one of another kind (an `RG-` ref). A plain read: no lock."""

    def acquire(
        self, *, target_id: int, purpose: Purpose, actor_id: int | None, skip_locked: bool
    ) -> TargetLock | None:
        """S-3. The block's first lock, in the handler's own order; None if the target is absent, or busy
        with `skip_locked`. Ends with `payables.target_locked(...)`."""

    def quote(self, *, lock: TargetLock) -> Quote:
        """S-4. Read-only. `PayableRefusal` RESERVATION_EXPIRED or ORDER_ALREADY_PAID."""

    def on_initiated(self, *, lock: TargetLock, payment: PaymentView) -> None:
        """S-5. The payment was inserted in this transaction: write the link row, nothing else."""

    def on_success(self, *, lock: TargetLock, payment: PaymentView) -> Applied | NotApplied:
        """S-6. At most once per payment (H-5)."""

    def on_failure(self, *, lock: TargetLock, payment: PaymentView) -> None:
        """S-7. FAILED or CANCELLED by the gateway. Never confirms the target (H-6)."""

    def on_expired(self, *, lock: TargetLock, payment: PaymentView) -> None:
        """S-8. EXPIRED; `payment.deadline_source` tells why. Never confirms the target (H-6)."""

    def public_ref(self, *, target_id: int) -> str:
        """S-9. The target's public ref, for responses."""


def target_locked(*, target_type: str, target_id: int, payer_id: int, purpose: Purpose) -> TargetLock:
    """S-3. The only way a handler builds a `TargetLock`: call it at the end of `acquire()`, after the last
    lock was granted, inside the atomic block that holds the locks."""
    from .locking import issue_lock  # deferred: `locking` imports this module

    return issue_lock(target_type=target_type, target_id=target_id, payer_id=payer_id, purpose=purpose)


CloseTo = Literal["EXPIRED", "CANCELLED"]
CloseReason = Literal["TARGET_EXPIRED", "TARGET_CLOSED"]
