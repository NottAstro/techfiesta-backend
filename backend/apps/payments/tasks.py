"""The payments beat jobs (PY-11, review M-4): every 60 seconds each."""

from __future__ import annotations

from celery import shared_task

from . import jobs


@shared_task(name="payments.expire_due")
def expire_due() -> int:
    """Move the payments past their deadline to EXPIRED; returns the number expired."""
    return jobs.expire_due().done


@shared_task(name="payments.reprocess_received")
def reprocess_received() -> int:
    """Decide verified receipts stuck in RECEIVED; returns the number decided."""
    return jobs.reprocess_received().done
