"""Plain reads of the top-up slice (TU-1, TU-3): no lock is taken here."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from django.db.models import Sum
from django.db.models.functions import Coalesce

from apps.analytics.reports import circulation
from apps.festival.models import PlatformSettings
from apps.ledger.models import LedgerEntry

from .availability import StockGuard
from .constants import State
from .models import TopUp


@dataclass(frozen=True)
class SettingsStamp:
    """One unlocked read of the settings row (4.1 S-4): the version and the values come from one statement."""

    version: int
    rate: int | None
    min_amount_paise: int | None
    max_total_paise: int | None
    coin_expiry_at: datetime | None
    payment_timeout_minutes: int
    closed_by_admin: bool
    stock_guard_margin_coins: int | None


def settings_stamp() -> SettingsStamp:
    row = PlatformSettings.objects.values(
        "version",
        "topup_coins_per_rupee",
        "topup_min_amount_paise",
        "topup_max_total_paise",
        "coin_expiry_at",
        "payment_pending_timeout_minutes",
        "topup_closed",
        "topup_stock_guard_margin_coins",
    ).get(pk=1)
    return SettingsStamp(
        version=row["version"],
        rate=row["topup_coins_per_rupee"],
        min_amount_paise=row["topup_min_amount_paise"],
        max_total_paise=row["topup_max_total_paise"],
        coin_expiry_at=row["coin_expiry_at"],
        payment_timeout_minutes=row["payment_pending_timeout_minutes"],
        closed_by_admin=row["topup_closed"],
        stock_guard_margin_coins=row["topup_stock_guard_margin_coins"],
    )


def stock_guard(margin_coins: int | None) -> StockGuard | None:
    """The guard with its figures (FR-TOP-6b, the FR-TOP-6a report's), or None when it is off: an unset
    margin reads nothing."""
    if margin_coins is None:
        return None
    spendable, stock_value = circulation.stock_guard_figures()
    return StockGuard(margin_coins, spendable, stock_value)


def topup_for(*, ref: str, payer_id: int) -> TopUp | None:
    """The payer's own top-up by its public ref; another payer's is None (a 404)."""
    return TopUp.objects.filter(ref=ref, payer_id=payer_id).first()


def committed_paise(*, payer_id: int) -> int:
    """What counts against the per-participant maximum (TU-6; adoption M-3): every CREDITED top-up and every
    AWAITING_PAYMENT one, by state, with no clock. Judged under G3 at initiation; informational elsewhere."""
    total = TopUp.objects.filter(
        payer_id=payer_id, state__in=[State.CREDITED.value, State.AWAITING_PAYMENT.value]
    ).aggregate(total=Coalesce(Sum("amount_paise"), 0))["total"]
    return int(total)


def allowance(*, payer_id: int, max_total_paise: int | None) -> int | None:
    """The remaining allowance in paise, or None when there is no maximum."""
    if max_total_paise is None:
        return None
    return max(0, max_total_paise - committed_paise(payer_id=payer_id))


def entry_ref(entry_id: int | None) -> str | None:
    """The `TX-` ref of a ledger entry (the credit's Transaction ID)."""
    if entry_id is None:
        return None
    return LedgerEntry.objects.filter(pk=entry_id).values_list("ref", flat=True).first()


def current_coin_expiry() -> datetime | None:
    """The coin expiry as stored now (the email's expiry statement is rendered at send time, TU-17)."""
    return PlatformSettings.objects.values_list("coin_expiry_at", flat=True).get(pk=1)
