"""The only writer of `TOPUP_PENDING` and `TOPUP_CREDIT` (TU-7, TU-19; FR-TOP-7 to 11).

Both are posted by `Actor.system()`, or by the Admin when the Admin applies a missed capture (4.5 OQ-P1 (a));
a participant actor may post neither (ledger L-8). `TOPUP_CREDIT` is `Group.OTHER`: it reaches a
participant in any account state, because money was received (SD-115). The ledger replaying either
entry is an invariant breach, never a result (4.12a M-2): the creator raises and the transaction rolls back.

An AST guard (`tests/topups/test_topup_guards.py`) proves no other module of the app posts either type, in any
form; the readers (`verify.py`, tests) take the names `PENDING` and `CREDIT` from here.
"""

from __future__ import annotations

import uuid

from apps.ledger.engine import Entry, Session
from apps.ledger.sources import Source
from apps.ledger.types import EntryType

from .constants import SOURCE_TYPE
from .errors import TopupInvariant
from .models import TopUp

PENDING = EntryType.TOPUP_PENDING.value  # the type names, for readers that never post
CREDIT = EntryType.TOPUP_CREDIT.value


def post_pending(
    *, session: Session, payer_id: int, ref: str, coins: int, correlation_id: uuid.UUID
) -> Entry:
    """The zero-effect note of a started top-up (FR-TOP-7, 8): the amount is the coins to be credited."""
    return session.note(
        participant=payer_id,
        type=EntryType.TOPUP_PENDING,
        amount=coins,
        source=Source(SOURCE_TYPE, ref),
        correlation_id=correlation_id,
    )


def post_credit(*, session: Session, topup: TopUp, correlation_id: uuid.UUID) -> Entry:
    """The credit: exactly the stored coins (FR-TOP-11), never recomputed from the rate. The caller is the
    payable's `on_success`, inside the core's confirmation transaction."""
    entry = session.credit(
        participant=topup.payer_id,
        type=EntryType.TOPUP_CREDIT,
        amount=topup.coins,
        source=Source(SOURCE_TYPE, topup.ref),
        correlation_id=correlation_id,
    )
    if entry.replayed:
        raise TopupInvariant(f"The ledger already holds a credit for top-up {topup.ref}.")
    return entry
