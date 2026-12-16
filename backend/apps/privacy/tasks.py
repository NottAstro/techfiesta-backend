"""The privacy background jobs."""

from __future__ import annotations

from celery import shared_task

from . import service


@shared_task(name="privacy.delete_expired_exports")
def delete_expired_exports() -> int:
    """PG-9: delete exports 30 days old; returns how many."""
    return service.delete_expired_exports()
