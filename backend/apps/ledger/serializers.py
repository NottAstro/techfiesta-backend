"""Participant-facing shapes of the coin routes (4.4a plan section 7; LG-21).

No internal id, idempotency key, actor or source id is ever shown (I-8), and a `reason` field joins later,
additively, under 4.4b/OQ-B1 (no 4.4a type carries one for a participant)."""

from __future__ import annotations

from django.utils import timezone

from .models import LedgerEntry
from .selectors import BalanceView, CoinSettingsView
from .types import participant_effect


def balance_payload(view: BalanceView, settings: CoinSettingsView) -> dict:
    return {
        "ok": True,
        "confirmed_balance": view.confirmed_balance,
        "active_holds": view.active_holds,
        "available_balance": view.available_balance,
        "coin_expiry_at": (
            None
            if settings.coin_expiry_at is None
            else timezone.localtime(settings.coin_expiry_at).isoformat()
        ),
        "spending_closed": settings.spending_closed,
    }


def history_row(entry: LedgerEntry) -> dict:
    return {
        "transaction_id": entry.ref,
        "type": entry.type,
        "effect": participant_effect(entry.type, entry.direction, entry.balance_effect),
        "amount": entry.amount,
        "balance_change": entry.balance_effect,
        "balance_after": entry.balance_after,
        "available_after": entry.balance_after - entry.held_after,
        "shortfall": entry.shortfall,
        "linked_transaction_id": None if entry.linked_entry_id is None else entry.linked_entry.ref,
        "source_type": entry.source_type,
        "created_at": timezone.localtime(entry.created_at).isoformat(),
    }
