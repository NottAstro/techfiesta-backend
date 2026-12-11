"""The hold-expiry beat job (4.4a plan 5.7, LG-18; FR-LDG-19, FR-LDG-20)."""

from __future__ import annotations

import logging
import uuid

from celery import shared_task
from django.db.models.functions import Now

from . import engine, expiry, releasers
from .models import Hold
from .types import HoldKind, HoldState

logger = logging.getLogger(__name__)

BATCH = 500


@shared_task(name="ledger.release_expired_holds")
def release_expired_holds(limit: int = BATCH) -> int:
    """Release the REDEMPTION holds whose `expires_at` has passed; returns the number released.

    The candidates are a plain read, oldest first, at most `limit`. Each hold is handled in its own
    transaction
    by the releaser registered for its source type, under `SKIP LOCKED`, so the job never waits: a busy
    hold is
    left for the next run (60 s later). An error on one hold (including a source type with no releaser) rolls
    that hold back, is logged by its `HD-` reference, and the run goes on (the 4.15a pattern). PREDICTION
    holds
    are never selected: they end with the market (FR-LDG-19; AT-PRD-16 is 4.10's)."""
    candidates = list(
        Hold.objects.filter(
            kind=HoldKind.REDEMPTION.value,
            state=HoldState.ACTIVE.value,
            expires_at__lte=Now(),
            # review L-7: a hold whose source type has no releaser fails closed and stays ACTIVE, so it
            # must not
            # fill the batch and starve the holds behind it
            source_type__in=releasers.registered(),
        )
        .order_by("expires_at", "id")
        .values_list("id", "ref", "source_type")[:limit]
    )
    released = 0
    for hold_id, ref, source_type in candidates:
        try:
            releaser = releasers.get(source_type)
            if engine.run(lambda releaser=releaser, hold_id=hold_id: releaser(hold_id, uuid.uuid4())):
                released += 1
        except Exception:
            logger.exception("Releasing the expired hold %s failed; it stays ACTIVE for the next run.", ref)
    return released


@shared_task(name="ledger.run_coin_expiry")
def run_coin_expiry(limit: int = expiry.BATCH) -> int:
    """The coin expiry beat job (4.11b; FR-TOP-18): the scheduled sweep once `coin_expiry_at` is
    reached, and the
    batches of every RUNNING run (an applied cohort expiry too). Returns the EXPIRY entries written."""
    return expiry.run_due(limit=limit)
