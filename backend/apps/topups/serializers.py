"""Response bodies of the top-up routes (plan section 8.2). Amounts are integer paise, coins integers, times
ISO 8601 with an offset; no internal id leaves the API (I-8)."""

from __future__ import annotations

from datetime import datetime

from django.utils import timezone

from apps.payments import api
from apps.payments.payables import PaymentView, TargetType

from . import selectors, terms
from .constants import ClosedBy
from .models import TopUp

# FR-TOP-6b: a participant is told that sales are closed, not that the stock guard closed them.
PARTICIPANT_CLOSED = "CLOSED"


def iso(moment: datetime | None) -> str | None:
    return None if moment is None else timezone.localtime(moment).isoformat()


def payment_summary(view: PaymentView | None) -> dict | None:
    if view is None:
        return None
    return {"id": view.ref, "state": view.state, "confirmed": view.state == "SUCCESS"}


def topup_payload(topup: TopUp, *, payment: PaymentView | None = None) -> dict:
    """The top-up as the participant sees it. `terms` is regenerated from `terms_version` and
    `disclosed_expiry_at`: the exact text that was acknowledged."""
    shown = terms.for_version(topup.terms_version, topup.disclosed_expiry_at)
    return {
        "id": topup.ref,
        "state": topup.state,
        "close_reason": topup.close_reason,
        "amount_paise": topup.amount_paise,
        "coins": topup.coins,
        "rate": {"rupees": 1, "coins": topup.rate_coins_per_rupee},
        "expires_at": iso(topup.expires_at),
        "created_at": iso(topup.created_at),
        "resolved_at": iso(topup.resolved_at),
        "transaction_id": selectors.entry_ref(topup.credit_entry_id),
        "payment": payment_summary(payment),
        "terms": shown.as_payload(),
    }


def detail_payload(topup: TopUp) -> dict:
    """The detail route: the newest payment (S-11, newest first), or null."""
    payments = api.payments_for_target(target_type=TargetType.TOPUP.value, target_id=topup.pk)
    return topup_payload(topup, payment=payments[0] if payments else None)


def terms_payload(*, payer_id: int, stamp: selectors.SettingsStamp, instant: datetime) -> dict:
    """`GET /api/topups/terms` (plan 5.2): a plain read, no lock. `remaining_allowance_paise` is
    informational; it is judged again under G3 at initiation."""
    from . import availability

    shown = availability.check(
        rate=stamp.rate,
        coin_expiry_at=stamp.coin_expiry_at,
        closed_by_admin=stamp.closed_by_admin,
        stock_guard=selectors.stock_guard(stamp.stock_guard_margin_coins),
        instant=instant,
    )
    reason = None if shown.closed_reason is None else shown.closed_reason.value
    if shown.closed_reason is ClosedBy.STOCK_GUARD:
        reason = PARTICIPANT_CLOSED
    return {
        "open": shown.open,
        "closed_reason": reason,
        "rate": None if stamp.rate is None else {"rupees": 1, "coins": stamp.rate},
        "amount_step_paise": 100,
        "min_amount_paise": stamp.min_amount_paise,
        "max_total_paise": stamp.max_total_paise,
        "remaining_allowance_paise": selectors.allowance(
            payer_id=payer_id, max_total_paise=stamp.max_total_paise
        ),
        "coin_expiry_at": iso(stamp.coin_expiry_at),
        "terms": terms.current(coin_expiry_at=stamp.coin_expiry_at).as_payload(),
    }
