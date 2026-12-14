"""The expiry beat job (plan section 7.2; CK-14; FR-REG-5c, 13). Never waits: every lock is `SKIP LOCKED`."""

from __future__ import annotations

import logging
import uuid

from celery import shared_task
from django.db import connection, transaction

from apps.core.db.retry import retry_on_conflict

from . import capacity, expiry, locks, reevaluation

logger = logging.getLogger(__name__)

BATCH = 500


@shared_task(name="registrations.cancel_event_registrations")
def cancel_event_registrations(limit: int = 200) -> dict[str, int]:
    """4.6d1 RL-4: the event-cancellation cascade (beat every 60 s, plus the marker's on-commit kick). Each
    unit
    is its own transaction and never waits; see `event_cancellation`."""
    from . import event_cancellation

    return event_cancellation.run(limit)


@shared_task(name="registrations.expire_orders")
def expire_orders(limit: int = BATCH) -> dict[str, int]:
    """Expire the unpaid orders whose hold has lapsed, then freshen the capacity counters.

    The candidates are a plain read, oldest first, at most `limit`. Each order runs in its own transaction
    (`expire_order`, under `SKIP LOCKED`), so a busy order is left for the next run (60 s later). An error on
    one order rolls that order back, is logged by its `OR-` reference, and the run goes on (the 4.15a
    pattern). Then the recount pass: each event whose `places_reserved` exceeds its live count is recounted
    in its own transaction, `SKIP LOCKED`; a hot event is recounted by its own checkouts."""
    expired = skipped = 0
    for order_id, ref in expiry.lapsed_candidates(limit):
        try:
            done = retry_on_conflict(
                lambda order_id=order_id: expiry.expire_order(order_id=order_id, correlation_id=uuid.uuid4())
            )
        except Exception:
            logger.exception("Expiring the order %s failed; it stays AWAITING_PAYMENT for the next run.", ref)
            skipped += 1
            continue
        if done:
            expired += 1
        else:
            skipped += 1
    return {"expired": expired, "skipped": skipped, "recounted": recount_pass()}


def stale_events(limit: int = BATCH) -> list[int]:
    """Events whose counter exceeds their live reservations (a lapsed hold not yet recounted)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.id FROM events_registerableevent e WHERE e.places_reserved > ("
            "SELECT count(*) FROM registrations_capacityreservation r "
            "WHERE r.event_id = e.id AND r.state = 'ACTIVE' AND r.expires_at > statement_timestamp()) "
            "ORDER BY e.id LIMIT %s",
            [limit],
        )
        return [row[0] for row in cursor.fetchall()]


def recount_pass() -> int:
    recounted = 0
    for event_id in stale_events():
        try:
            with transaction.atomic():
                if locks.lock_event_skip_locked(event_id):
                    capacity.recount(event_id)
                    recounted += 1
        except Exception:
            logger.exception("Recounting event %s failed; the next run tries again.", event_id)
    return recounted


@shared_task(name="registrations.reevaluate_held")
def reevaluate_held(limit: int = reevaluation.BATCH) -> dict[str, int]:
    """4.6c1 TM-18: bind held slots, then confirm the held registrations whose recipients are active again.
    Never waits (every lock is `SKIP LOCKED`)."""
    return reevaluation.run(limit)


@shared_task(name="registrations.roster_lock")
def roster_lock(limit: int = 200) -> dict[str, int]:
    """4.6d2 RL-11: lock rosters due at `roster_lock_at`, expire INVITED slots, void incomplete teams."""
    from . import roster_lock as job

    return job.run(limit)
