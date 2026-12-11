"""The two beat jobs of slice 4.10 (plan PR-20; ARCHITECTURE section 11). Neither touches a hold except
through a
declared resolution, so no prediction hold ever ends on a timer (FR-LDG-19, AT-PRD-16)."""

from __future__ import annotations

import logging
import uuid

from celery import shared_task
from django.db import transaction
from django.db.models.functions import Now
from django.utils import timezone

from . import hooks, settlement
from .models import Market, MarketState

logger = logging.getLogger(__name__)

BATCH = 500


@shared_task(name="predictions.close_due_markets")
def close_due_markets(limit: int = BATCH) -> int:
    """Close the OPEN markets whose `closes_at` has passed (FR-PRD-5); returns the number closed.

    Each is handled in its own transaction under `FOR NO KEY UPDATE SKIP LOCKED`, so the job never waits: a
    market busy with a stake in flight is closed on the next run (a stake judges its own window, so a late job
    admits nothing). An error on one market rolls it back, is logged by reference, and the run goes on."""
    due = list(
        Market.objects.filter(state=MarketState.OPEN.value, closes_at__lte=Now())
        .order_by("closes_at", "id")
        .values_list("pk", "ref")[:limit]
    )
    closed = 0
    for market_id, ref in due:
        try:
            with transaction.atomic():
                market = (
                    Market.objects.select_for_update(no_key=True, skip_locked=True)
                    .filter(pk=market_id, state=MarketState.OPEN.value, closes_at__lte=Now())
                    .first()
                )
                if market is None:
                    continue
                hooks.close_market(
                    market, by=None, now=timezone.now(), correlation_id=uuid.uuid4(), reason=""
                )
                closed += 1
        except Exception:
            logger.exception("Closing the market %s failed; the next run retries.", ref)
    return closed


@shared_task(name="predictions.apply_resolutions")
def apply_resolutions() -> int:
    """Apply every declared resolution that is not finished (PR-13): resumed each minute and started
    on commit by a declaration. Returns the number of participants resolved."""
    return settlement.apply_pending()
