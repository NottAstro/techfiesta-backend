"""Read-only queries for the Coin Manager / Admin top-up exceptions views (4.11a2 §C.3, §C.4; TU-1).

Every query runs inside the view's `read_snapshot()` (TD-36). Payments are read only through
`apps.payments.api` (X-4).
"""

from __future__ import annotations

from django.db.models import QuerySet

from apps.ledger.models import ReversalRequest
from apps.ledger.types import RequestState
from apps.payments import api
from apps.payments.payables import PaymentView, TargetType

from .models import TopUp

RECEIPT_EXCEPTION_OUTCOMES = frozenset(
    {
        "LATE_CAPTURE",
        "DUPLICATE_CAPTURE",
        "REFUNDED",
        "DISPUTED",
        "AMOUNT_MISMATCH",
        "ORDER_MISMATCH",
    }
)
EXCEPTION_FILTERS = frozenset(
    {
        "SUCCESS_NOT_APPLIED",
        *RECEIPT_EXCEPTION_OUTCOMES,
        "REVERSED",
        "SHORTFALL",
    }
)
_OPEN_OR_APPLIED = (RequestState.PENDING_APPROVAL.value, RequestState.APPLIED.value)


def topup_queryset(
    *, state: str | None, exception: str | None, participant_uid: str | None
) -> QuerySet[TopUp]:
    """Filtered `TopUp` queryset, newest first."""
    qs = TopUp.objects.select_related("payer").order_by("-created_at", "-id")
    if state is not None:
        qs = qs.filter(state=state)
    if participant_uid is not None:
        qs = qs.filter(payer__unique_user_id=participant_uid)
    if exception is not None:
        if exception == "SUCCESS_NOT_APPLIED" or exception in RECEIPT_EXCEPTION_OUTCOMES:
            target_ids = api.target_ids_with_outcome(target_type=TargetType.TOPUP.value, outcome=exception)
            qs = qs.filter(pk__in=target_ids)
        elif exception == "REVERSED":
            credit_ids = ReversalRequest.objects.filter(state__in=_OPEN_OR_APPLIED).values_list(
                "target_entry_id", flat=True
            )
            qs = qs.filter(credit_entry_id__in=credit_ids)
        elif exception == "SHORTFALL":
            credit_ids = ReversalRequest.objects.filter(
                state=RequestState.APPLIED.value, applied_entry__shortfall__gt=0
            ).values_list("target_entry_id", flat=True)
            qs = qs.filter(credit_entry_id__in=credit_ids)
    return qs


def topup_by_ref(ref: str) -> TopUp | None:
    return TopUp.objects.select_related("payer").filter(ref=ref).first()


def reversals_for_credits(credit_entry_ids: list[int]) -> dict[int, ReversalRequest]:
    """Map each `credit_entry_id` to its active/applied `ReversalRequest`, else its newest closed one."""
    if not credit_entry_ids:
        return {}
    rows = (
        ReversalRequest.objects.filter(target_entry_id__in=credit_entry_ids)
        .select_related("applied_entry")
        .order_by("created_at", "id")
    )
    chosen: dict[int, ReversalRequest] = {}
    for row in rows:
        prev = chosen.get(row.target_entry_id)
        if prev is None or row.state in _OPEN_OR_APPLIED or prev.state not in _OPEN_OR_APPLIED:
            chosen[row.target_entry_id] = row
    return chosen


def payments_and_counts(
    topup_ids: list[int],
) -> tuple[dict[int, tuple[PaymentView, ...]], dict[int, dict[str, int]]]:
    """Read payments for each top-up and batch-count their receipt outcomes through `payments.api`."""
    by_topup = api.payments_for_targets(target_type=TargetType.TOPUP.value, target_ids=topup_ids)
    all_payment_ids = [p.id for payments in by_topup.values() for p in payments]
    counts = api.receipt_outcome_counts(payment_ids=all_payment_ids)
    return by_topup, counts
