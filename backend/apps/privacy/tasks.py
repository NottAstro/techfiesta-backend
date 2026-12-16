"""The privacy background jobs."""

from __future__ import annotations

import logging

from celery import shared_task

from . import engine, service

logger = logging.getLogger(__name__)


@shared_task(name="privacy.delete_expired_exports")
def delete_expired_exports() -> int:
    """PG-9: delete exports 30 days old; returns how many."""
    return service.delete_expired_exports()


@shared_task(name="privacy.begin_due_purges")
def begin_due_purges() -> int:
    """PG-23: start the runs whose 24-hour wait has passed."""
    return engine.begin_due()


@shared_task(name="privacy.resume_stalled_purges")
def resume_stalled_purges() -> int:
    """PG-15: re-queue a run whose worker stopped."""
    return engine.resume_stalled()


@shared_task(name="privacy.run_purge")
def run_purge(run_id: int) -> str:
    """Run batches until the run completes or halts. An error rolls its batch back and is counted."""
    try:
        while engine.run_batch(run_id) == engine.MORE:
            pass
    except Exception:  # noqa: BLE001  (PG-21: id only; no value, path or error text is logged)
        logger.error("Privacy purge batch failed for run id %s and was rolled back.", run_id)
        engine.record_failure(run_id)
        return "ERROR"
    return "STOPPED"
