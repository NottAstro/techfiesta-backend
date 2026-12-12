"""The top-up beat job (TU-16): every 60 seconds."""

from __future__ import annotations

from celery import shared_task

from . import expiry


@shared_task(name="topups.expire_due")
def expire_due() -> int:
    """Close the top-ups past their window or the coin expiry; returns the number closed."""
    return expiry.expire_due().done
