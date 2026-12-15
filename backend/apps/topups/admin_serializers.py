"""Staff-facing shapes for top-up exceptions (4.11a2 §C.3, X-9).

Participants are identified by `unique_user_id` only: never `full_name`, email, mobile or SAP ID (X-9).
No gateway ids or raw webhook bodies are ever exposed.
"""

from __future__ import annotations

from apps.ledger.models import ReversalRequest
from apps.ledger.types import RequestState
from apps.payments.payables import PaymentView

from . import selectors
from .admin_selectors import _OPEN_OR_APPLIED, RECEIPT_EXCEPTION_OUTCOMES
from .models import TopUp
from .serializers import iso

_EXCEPTION_ORDER = (
    "SUCCESS_NOT_APPLIED",
    "LATE_CAPTURE",
    "DUPLICATE_CAPTURE",
    "REFUNDED",
    "DISPUTED",
    "AMOUNT_MISMATCH",
    "ORDER_MISMATCH",
    "REVERSED",
    "SHORTFALL",
)


def _reversal_summary(reversal: ReversalRequest | None) -> dict | None:
    if reversal is None:
        return None
    applied = reversal.applied_entry
    if applied is None:
        recovered = None
        shortfall = None
    else:
        recovered = abs(applied.balance_effect)
        shortfall = applied.shortfall
    return {
        "ref": reversal.ref,
        "state": reversal.state,
        "amount": reversal.amount,
        "recovered": recovered,
        "shortfall": shortfall,
    }


def _exceptions_for(
    *,
    payments: tuple[PaymentView, ...],
    counts: dict[int, dict[str, int]],
    reversal: ReversalRequest | None,
) -> list[str]:
    found: set[str] = set()
    for payment in payments:
        if payment.state == "SUCCESS" and payment.applied_outcome == "NOT_APPLIED":
            found.add("SUCCESS_NOT_APPLIED")
        payment_counts = counts.get(payment.id, {})
        for outcome in RECEIPT_EXCEPTION_OUTCOMES:
            if payment_counts.get(outcome, 0) > 0:
                found.add(outcome)
    if reversal is not None:
        if reversal.state in _OPEN_OR_APPLIED:
            found.add("REVERSED")
        if (
            reversal.state == RequestState.APPLIED.value
            and reversal.applied_entry is not None
            and reversal.applied_entry.shortfall > 0
        ):
            found.add("SHORTFALL")
    return [code for code in _EXCEPTION_ORDER if code in found]


def list_row(
    topup: TopUp,
    *,
    payments: tuple[PaymentView, ...],
    counts: dict[int, dict[str, int]],
    reversal: ReversalRequest | None,
) -> dict:
    return {
        "ref": topup.ref,
        "participant": {"unique_user_id": topup.payer.unique_user_id},
        "state": topup.state,
        "close_reason": topup.close_reason,
        "amount_paise": topup.amount_paise,
        "coins": topup.coins,
        "created_at": iso(topup.created_at),
        "resolved_at": iso(topup.resolved_at),
        "exceptions": _exceptions_for(payments=payments, counts=counts, reversal=reversal),
        "reversal": _reversal_summary(reversal),
    }


def detail_payload(
    topup: TopUp,
    *,
    payments: tuple[PaymentView, ...],
    counts: dict[int, dict[str, int]],
    reversal: ReversalRequest | None,
) -> dict:
    return {
        **list_row(topup, payments=payments, counts=counts, reversal=reversal),
        "transaction_id": selectors.entry_ref(topup.credit_entry_id),
        "payments": [
            {
                "ref": payment.ref,
                "state": payment.state,
                "terminal_reason": payment.terminal_reason,
                "applied_outcome": payment.applied_outcome,
                "amount_paise": payment.amount_paise,
                "receipt_outcomes": counts.get(payment.id, {}),
            }
            for payment in payments
        ],
    }
