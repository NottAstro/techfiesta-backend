"""Participant-facing shapes of the coin routes (4.4a plan section 7; LG-21).

No internal id, idempotency key, actor or source id is ever shown (I-8). Since 4.4b (SD-116, OQ-B1 (a)) a
correction entry also shows its own staff reason, additively: `reason` is the text staff wrote ("The
participant sees this reason") on a manual credit or debit, an adjustment or a reversal, and null on every
other row. A top-up reversal (4.11a) is included by the team's reading of SD-116, to be confirmed there.
A rejection or cancellation note, or an Admin comment, is never shown: those live on the request rows,
which no participant route reads."""

from __future__ import annotations

from django.utils import timezone

from .models import LedgerEntry
from .selectors import BalanceView, CoinSettingsView
from .types import EntryType, participant_effect

# SD-116: the entry types whose own staff reason a participant sees (a staff-written correction).
REASON_SHOWN_TYPES = frozenset(
    t.value
    for t in (
        EntryType.MANUAL_CREDIT,
        EntryType.MANUAL_DEBIT,
        EntryType.ADJUSTMENT,
        EntryType.REVERSAL,
        EntryType.TOPUP_REVERSAL,
    )
)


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
        "reason": entry.reason if entry.type in REASON_SHOWN_TYPES else None,  # SD-116
        "created_at": timezone.localtime(entry.created_at).isoformat(),
    }
