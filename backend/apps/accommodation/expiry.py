"""Releasing a lapsed hold exactly once (plan section 5.5; ED-19 (2); adoption H-2, M-2, M-3).

`expire_locked` is the ONE place an application becomes EXPIRED: it needs the application row locked, moves
SUBMITTED to EXPIRED once (the database edge guard and the state check), sets `released_at` on each occupant
once, and deletes the welfare rows of an application that never became a booking (data minimisation, ED-33).
The places return implicitly: the held count no longer includes the application.

Callers: `payable.on_expired` (the payment expired: ALWAYS expires, H-2, so a second payment can never start
while the first can still be captured, since refunds are forbidden) and `expire_due` (the beat sweep).

The sweep never waits: `SKIP LOCKED` at every step. It calls `payments.api.close_open` from its own CLOSE lock
and never from a payment callback; a SUCCESS payment that was APPLIED is impossible here (the application
would
be PAID), and one that was NOT_APPLIED is ignored: the application still expires (M-2).
"""

from __future__ import annotations

import logging
import uuid

from django.db import transaction
from django.db.models.functions import Now

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.payments import api as payments_api
from apps.payments.payables import PaymentBusy, Purpose

from . import clock
from .models import Application, Occupant, OccupantWelfare
from .types import ApplicationState

logger = logging.getLogger(__name__)
BATCH = 500


def release_occupants(application_id: int) -> int:
    """Set `released_at` on each still-held occupant, once (ascending id, `FOR NO KEY UPDATE`)."""
    rows = list(
        Occupant.objects.select_for_update(no_key=True)
        .filter(application_id=application_id, released_at__isnull=True)
        .order_by("id")
    )
    for row in rows:
        Occupant.objects.filter(pk=row.pk, released_at__isnull=True).update(released_at=Now())
    return len(rows)


def expire_locked(
    application: Application, *, source: str, correlation_id: uuid.UUID, payments_closed: tuple[str, ...] = ()
) -> bool:
    """SUBMITTED -> EXPIRED, release the people, drop the welfare rows. False (a no-op) in any other state.
    The caller holds the application row lock (`payable.acquire`)."""
    fresh = Application.objects.get(pk=application.pk)
    if fresh.state != ApplicationState.SUBMITTED or fresh.total_paise is None:
        return False  # 4.13d: an application with no amount has nothing to lapse
    released = release_occupants(fresh.pk)
    Application.objects.filter(pk=fresh.pk, state=ApplicationState.SUBMITTED).update(
        state=ApplicationState.EXPIRED, expired_at=Now()
    )
    OccupantWelfare.objects.filter(occupant__application_id=fresh.pk).delete()
    audit.record(
        AuditAction.ACCOMMODATION_EXPIRED,
        actor=audit.SYSTEM,
        correlation_id=correlation_id,
        participant=fresh.applicant,
        target=("accommodation_application", fresh.ref),
        metadata={"source": source, "released": released, "payments_closed": list(payments_closed)},
    )
    return True


class _Skip(Exception):
    """Roll this application's transaction back and go on with the next one."""


def expire_due(*, limit: int = BATCH) -> int:
    """The hold sweep (historic charged rows only: a row with no amount has no hold): expire every unpaid
    application whose hold has lapsed; returns how many. Per-item
    transactions; an error on one is logged by its `AC-` ref and the run goes on (the 4.15a pattern)."""
    from .payable import AccommodationPayable

    handler = AccommodationPayable()
    now = clock.instant()
    due = list(
        Application.objects.filter(state=ApplicationState.SUBMITTED, hold_expires_at__lte=now)
        .order_by("hold_expires_at", "id")
        .values_list("pk", "ref")[:limit]
    )
    expired = 0
    for pk, ref in due:
        try:
            with transaction.atomic():
                lock = handler.acquire(target_id=pk, purpose=Purpose.CLOSE, actor_id=None, skip_locked=True)
                if lock is None:
                    raise _Skip  # busy: the next run
                application = Application.objects.get(pk=pk)
                if (
                    application.state != ApplicationState.SUBMITTED
                    or application.hold_expires_at > clock.instant()
                ):
                    raise _Skip
                correlation_id = audit.new_correlation_id()
                try:
                    closed = payments_api.close_open(
                        lock=lock,
                        to_state="EXPIRED",
                        reason="TARGET_EXPIRED",
                        actor_id=None,
                        correlation_id=correlation_id,
                        skip_locked=True,
                    )
                except PaymentBusy:
                    raise _Skip from None
                if closed.succeeded is not None and closed.succeeded.applied_outcome != "NOT_APPLIED":
                    # Impossible by construction: an applied success makes the application PAID. Never expire.
                    logger.error("Accommodation %s has an applied payment yet is unpaid.", ref)
                    raise _Skip
                if expire_locked(
                    application,
                    source="HOLD_SWEEP",
                    correlation_id=correlation_id,
                    payments_closed=tuple(p.ref for p in closed.closed),
                ):
                    expired += 1
        except _Skip:
            continue
        except Exception:
            logger.exception("Accommodation hold sweep failed for %s.", ref)
    return expired
