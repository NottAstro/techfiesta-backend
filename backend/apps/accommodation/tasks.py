"""The accommodation beat jobs: the hold sweep (every 60 s) and the welfare purge (hourly)."""

from __future__ import annotations

from celery import shared_task

from . import expiry, welfare


@shared_task(name="accommodation.expire_holds")
def expire_holds(limit: int = expiry.BATCH) -> int:
    """Expire the unpaid applications whose hold has lapsed; never waits (`SKIP LOCKED`)."""
    return expiry.expire_due(limit=limit)


@shared_task(name="accommodation.purge_welfare")
def purge_welfare() -> int:
    """Delete welfare rows past their retention period (ED-33); returns the rows deleted."""
    return welfare.purge_due()
