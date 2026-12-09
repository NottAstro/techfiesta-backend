"""Scheduled grant housekeeping (TB-68; Task 11, C-7)."""

from __future__ import annotations

from celery import shared_task

from . import services


@shared_task(name="access.record_expired_grants")
def record_expired_grants() -> int:
    """Audit each lapsed grant once (FR-RBAC-9, FR-AUD-1). Never touches sessions or the grants themselves."""
    return services.record_expired_grants()
