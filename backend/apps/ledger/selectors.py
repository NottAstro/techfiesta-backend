"""Reads for the participant's coin balance and history (4.4a plan section 7; LG-21)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from django.db import connection

from apps.accounts.models import Account

from .models import LedgerEntry
from .types import EntryType

HIDDEN_FROM_PARTICIPANTS = (EntryType.VENDOR_SETTLEMENT.value,)  # an "Internal" type (SRS 3.3.2)


@dataclass(frozen=True)
class BalanceView:
    confirmed_balance: int
    active_holds: int
    available_balance: int


def balance_row(account_id: int) -> BalanceView:
    """The participant's balance, holds and available coins; zeros when no entry was ever posted."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT balance, held FROM ledger_balance WHERE participant_id = %s", [account_id])
        row = cursor.fetchone()
    balance, held = row if row else (0, 0)
    return BalanceView(balance, held, balance - held)


@dataclass(frozen=True)
class CoinSettingsView:
    coin_expiry_at: datetime | None
    spending_closed: bool


def coin_settings() -> CoinSettingsView:
    """The coin expiry and whether spending is closed now, by the database clock (FR-TOP-21; `>=` is closed,
    as the engine's cut-off)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT coin_expiry_at, coin_expiry_at IS NOT NULL AND statement_timestamp() >= coin_expiry_at "
            "FROM festival_platformsettings WHERE id = 1"
        )
        expiry, closed = cursor.fetchone()
    return CoinSettingsView(expiry, bool(closed))


def history(account: Account):
    """The participant's own entries, newest first (`seq` descending), without the internal types."""
    return (
        LedgerEntry.objects.filter(participant=account)
        .exclude(type__in=HIDDEN_FROM_PARTICIPANTS)
        .select_related("linked_entry")
        .order_by("-seq")
    )
