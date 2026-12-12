"""The audit row of a blocked checkout (4.14a1 AN-7, AN-7a; RD-19 precedent).

`checkout.py` rolls the whole transaction back on CHECKOUT_BLOCKED (FR-REG-5a), so nothing records WHICH
events blocked a participant: FR-ANL-2 "blocked checkouts with the events that caused them" needs a row
written AFTER the rollback, in its own transaction. It is the only write 4.14a makes.

The metadata is the sorted event refs and the sorted blocking codes, nothing else. The append-only audit log
cannot be pruned, so a participant must not be able to fill it by repeating a blocked checkout (AN-7a):
  * one row per (participant, event refs, codes) per 10 minutes, and
  * at most 20 rows per participant per clock-aligned hour, and at most 2,000 in all (L1),
both counted in the cache the attempt limiters use, under keys that hold a keyed hash of the Unique ID and the
refs, never a personal value. An excess is counted only; if the store is unavailable the row is skipped. This
function never raises and never changes the checkout's answer.
"""

from __future__ import annotations

import logging
import math
import uuid

from django.db import transaction

from apps.accounts.models import Account
from apps.accounts.throttles import AttemptLimiter, Scope, hashed
from apps.audit import service as audit
from apps.audit.actions import AuditAction

logger = logging.getLogger(__name__)

DEDUP_SECONDS = 600
HOURLY_LIMIT = 20
GLOBAL_HOURLY_LIMIT = 2000  # review L1: a ceiling over every participant together
HOUR_SECONDS = 3600
_DEDUP_SCOPE = Scope("checkout-blocked-same", "", "")
_HOURLY_SCOPE = Scope("checkout-blocked-hour", "", "")
_GLOBAL_SCOPE = Scope("checkout-blocked-all", "", "")


class _HourlyLimiter(AttemptLimiter):
    """Constant limits (not Admin settings): `consume(payer_id)` counts one row of the hour."""

    limit = HOURLY_LIMIT

    def __init__(self, scope: Scope = _HOURLY_SCOPE, **kwargs) -> None:
        super().__init__(scope, **kwargs)

    def _window(self, identifier: object) -> tuple[str, int, int, int]:
        now = self.clock()
        start = int(now // HOUR_SECONDS) * HOUR_SECONDS
        key = f"rl:{self.scope.name}:{HOUR_SECONDS}:{start}:{hashed(self.scope.name, identifier)}"
        return key, self.limit, HOUR_SECONDS, max(1, math.ceil(start + HOUR_SECONDS - now))


def _worth_recording(payer_id: int, events: list[str], codes: list[str]) -> bool:
    shape = hashed("checkout-blocked-shape", f"{payer_id}|{','.join(events)}|{','.join(codes)}")
    limiter = _HourlyLimiter()
    # The same shape within ten minutes: `add` succeeds only for the first. A store fault raises here.
    if not limiter.cache.add(f"rl:checkout-blocked-same:{shape}", 1, timeout=DEDUP_SECONDS):
        return False
    if not limiter.consume(payer_id).allowed:
        return False
    overall = _HourlyLimiter(_GLOBAL_SCOPE)
    overall.limit = GLOBAL_HOURLY_LIMIT
    return overall.consume("all").allowed


def record_blocked(
    *,
    payer_id: int,
    events: list[str],
    codes: list[str],
    correlation_id: uuid.UUID,
    source_address: str | None,
) -> None:
    events, codes = sorted(set(events)), sorted(set(codes))
    try:
        if not _worth_recording(payer_id, events, codes):
            return
        payer = Account.objects.filter(pk=payer_id).first()
        if payer is None:
            return
        with transaction.atomic():
            audit.record(
                AuditAction.REGISTRATION_CHECKOUT_BLOCKED,
                actor=payer,
                participant=payer,
                correlation_id=correlation_id,
                source_address=source_address,
                metadata={"events": events, "codes": codes},
            )
    except Exception as exc:  # noqa: BLE001  # the limiter, the cache or the insert: never the checkout's problem
        logger.warning("The blocked-checkout audit row was skipped: %s", type(exc).__name__)
