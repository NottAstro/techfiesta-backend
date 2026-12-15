"""Evidence checker registered with `ledger.corrections` for top-up reversals (4.11a2 §C.4, X-2).

Plain reads of immutable rows only: the CREDITED top-up whose `credit_entry_id` matches the target ledger
entry, its `TopUpPayment` link rows, and the payment through `apps.payments.api`. The `ledger` app never
imports `topups` or `payments`; this checker is registered from `TopupsConfig.ready()`.
"""

from __future__ import annotations

from apps.ledger import corrections
from apps.ledger.models import LedgerEntry
from apps.payments import api
from apps.payments.payables import TargetType

from .constants import State
from .crediting import CREDIT
from .models import TopUp, TopUpPayment


def check_topup_reversal_evidence(target: LedgerEntry, evidence_ref: str) -> bool:
    """True when `evidence_ref` is a `PY-` reference of a SUCCESS payment linked to the top-up whose
    credit entry is `target`."""
    topup = TopUp.objects.filter(
        credit_entry_id=target.pk,
        payer_id=target.participant_id,
        state=State.CREDITED.value,
    ).first()
    if topup is None:
        return False
    linked_ids = set(TopUpPayment.objects.filter(topup_id=topup.pk).values_list("payment_id", flat=True))
    payments = api.payments_for_target(target_type=TargetType.TOPUP.value, target_id=topup.pk)
    return any(
        payment.ref == evidence_ref and payment.state == "SUCCESS" and payment.id in linked_ids
        for payment in payments
    )


def register() -> None:
    """Register the top-up reversal evidence checker (fail closed when unregistered)."""
    corrections.register_reversal_evidence(CREDIT, check_topup_reversal_evidence)
