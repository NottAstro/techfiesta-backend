"""What the personal-data purge (4.15b) reads from the payments tables. Read-only: the records are kept."""

from __future__ import annotations

from .models import Payment, WebhookReceipt


def open_payers(account_ids) -> set[int]:
    """Who among `account_ids` has a payment still in flight."""
    open_payments = Payment.objects.filter(state__in=("INITIATED", "PENDING"), payer_id__in=account_ids)
    return set(open_payments.values_list("payer_id", flat=True))


def held_webhook_bodies(account_ids) -> int:
    """Raw webhook bodies still stored for these payers (owner item C-9)."""
    return WebhookReceipt.objects.filter(raw_body__isnull=False, payment__payer_id__in=account_ids).count()
