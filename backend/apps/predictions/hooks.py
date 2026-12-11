"""What the events lifecycle calls (SD-120 C3; FR-PRD-5; FR-CFG-17 contract, 4.3 plan section 5.5).

* `unresolved_markets_blocker` is the FR-CFG-17 provider for the move to SETTLED: a market that is still OPEN
  or CLOSED (not yet settled or voided) blocks it. Read-only, bounded to 50 references plus a count, no
  personal
  data; any exception fails the transition closed (`blockers.blockers_for`). Opening a market is the only
  creator, and it takes the gate first (`blockers.lock_gate_for_creation`), so a blocker cannot appear between
  the check and the commit.
* `close_open_markets` is called inside the event's move to RESULTS_PENDING (registered with
  `events.transition_hooks`; 4.6f calls it): every OPEN market of the event is closed, by SYSTEM, in the same
  transaction (FR-PRD-5: "in any case must be closed before the event ... reaches RESULTS_PENDING").
"""

from __future__ import annotations

import uuid

from django.db import connection
from django.utils import timezone

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events import locks
from apps.events.blockers import MAX_REFS, Blocker
from apps.events.models import RegisterableEvent

from .models import Market, MarketState

UNRESOLVED_STATES = (MarketState.OPEN.value, MarketState.CLOSED.value)
CLOSE_REASON = "event_results_pending"


def unresolved_markets_blocker(event: RegisterableEvent) -> list[Blocker]:
    rows = Market.objects.filter(event_id=event.pk, state__in=UNRESOLVED_STATES)
    count = rows.count()
    if not count:
        return []
    refs = tuple(rows.order_by("id").values_list("ref", flat=True)[:MAX_REFS])
    return [
        Blocker(
            kind="predictions.unresolved_markets",
            count=count,
            message=(
                f"{count} prediction market{'s are' if count != 1 else ' is'} not yet settled or voided. "
                "Settle or void each one first."
            ),
            refs=refs,
            link=f"/predictions?event={event.pk}&unresolved=true",
        )
    ]


def close_open_markets(event: RegisterableEvent) -> int:
    """Close every OPEN market of `event` (SYSTEM) and return how many. Runs inside the caller's transaction,
    after the event (G8) and its gate (G8g) are locked; takes each market `FOR NO KEY UPDATE`, ascending."""
    if not connection.in_atomic_block:
        raise RuntimeError("close_open_markets runs inside the event transition's transaction.")
    ids = sorted(
        Market.objects.filter(event_id=event.pk, state=MarketState.OPEN.value).values_list("pk", flat=True)
    )
    closed = 0
    correlation_id = uuid.uuid4()
    for market_id in ids:
        if not locks.lock_rows(Market, [market_id], locks.NO_KEY_UPDATE):
            continue
        market = Market.objects.get(pk=market_id)
        if market.state != MarketState.OPEN.value:
            continue
        close_market(market, by=None, now=timezone.now(), correlation_id=correlation_id, reason=CLOSE_REASON)
        closed += 1
    return closed


def close_market(market: Market, *, by, now, correlation_id: uuid.UUID, reason: str) -> Market:
    """OPEN to CLOSED under the caller's market lock; `by` is the Admin, or None for SYSTEM (the job, the
    event's move). One audit row (FR-AUD-1)."""
    market.state = MarketState.CLOSED.value
    market.closed_at = now
    market.closed_by = by
    market.revision += 1
    market.save(update_fields=["state", "closed_at", "closed_by", "revision"])
    audit.record(
        AuditAction.PREDICTIONS_MARKET_CLOSED,
        actor=audit.SYSTEM if by is None else by,
        correlation_id=correlation_id,
        target=("prediction_market", market.ref),
        reason=reason if by is not None else "",
        previous_status=MarketState.OPEN.value,
        new_status=MarketState.CLOSED.value,
        metadata={
            "market": market.ref,
            "closes_at": market.closes_at.isoformat(),
            "cause": "admin" if by is not None else ("event" if reason == CLOSE_REASON else "schedule"),
        },
    )
    return market
