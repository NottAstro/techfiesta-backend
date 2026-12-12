"""Closing a top-up unfulfilled (TU-3, TU-11, TU-12, TU-16): one UPDATE, once, with its audit record.

Called only with the top-up locked (`acquire()` or the job's `acquire(CLOSE)`), so the UPDATE is a non-key
update: `close_reason` and `resolved_at` are unindexed. The guard trigger refuses a second transition.
"""

from __future__ import annotations

import uuid

from django.db.models.functions import Now

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction

from .constants import CloseReason, State
from .errors import TopupInvariant
from .models import TopUp


def close_unfulfilled(
    *, topup: TopUp, reason: CloseReason, payment_ref: str, correlation_id: uuid.UUID
) -> bool:
    """AWAITING_PAYMENT to UNFULFILLED with `reason`. Returns False (and writes nothing) when the top-up is no
    longer awaiting payment: a no-op for the seam's callbacks, which may arrive after a resolution."""
    changed = TopUp.objects.filter(pk=topup.pk, state=State.AWAITING_PAYMENT.value).update(
        state=State.UNFULFILLED.value, close_reason=reason.value, resolved_at=Now()
    )
    if changed == 0:
        return False
    if changed != 1:
        raise TopupInvariant("A top-up UPDATE changed more than one row.")
    payer = Account.objects.get(pk=topup.payer_id)  # held at G1 by the caller
    audit.record(
        AuditAction.TOPUPS_CLOSED,
        actor=audit.SYSTEM,
        correlation_id=correlation_id,
        participant=payer,
        target=("topup", topup.ref),
        previous_status=State.AWAITING_PAYMENT.value,
        new_status=State.UNFULFILLED.value,
        metadata={"topup": topup.ref, "close_reason": reason.value, "payment": payment_ref},
    )
    return True
