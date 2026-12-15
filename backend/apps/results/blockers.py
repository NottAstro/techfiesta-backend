"""The FR-CFG-17 / ED-11 blocker providers of the results module (plan 4.6f RF-12, RF-21).

Each provider is read-only, bounded to `MAX_REFS` public refs plus a count, names no person, and is called
under the event row and its gate (`events.blockers` contract). A fault fails the move closed.

* RESULTS_PENDING: `open_orders_blocker` (RF-21), an AWAITING order of the event with a live payment.
* SETTLED (and ADMIN_FINALIZED's, re-run at settle): `winner_rewards_incomplete`, `base_coins_missing`,
  `event_holds_active` (SETTLED only: at SETTLED every market is resolved, so an active stake hold is a
  declaration not yet applied; **no hold provider exists for ADMIN_FINALIZED**, `events/blockers.py`),
  `pending_event_corrections` (a PENDING reversal or adjustment request on an entry of the event).
"""

from __future__ import annotations

from django.db import connection

from apps.events.blockers import MAX_REFS, Blocker
from apps.events.models import RegisterableEvent
from apps.registrations import confirmation

from .resolvers import ENTRY_OF_EVENT_SQL


def _rows(sql: str, params: dict) -> list[tuple]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def _plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


def open_orders_blocker(event: RegisterableEvent) -> list[Blocker]:
    """RF-21: a registration of the event still PENDING_PAYMENT whose order is AWAITING_PAYMENT with a payment
    in INITIATED or PENDING. The submission waits until the payment ends (paid, failed, cancelled or expired)
    or the order is cancelled. An AWAITING order with no live payment expires on its own and is not listed."""
    rows = _rows(
        """
        SELECT o.ref FROM registrations_registrationorder o
        WHERE o.state = 'AWAITING_PAYMENT'
          AND EXISTS (SELECT 1 FROM registrations_registration g
                      WHERE g.order_id = o.id AND g.event_id = %(event)s AND g.state = 'PENDING_PAYMENT')
          AND EXISTS (SELECT 1 FROM payments_payment p
                      WHERE p.target_type = 'REGISTRATION_ORDER' AND p.target_id = o.id
                        AND p.state IN ('INITIATED', 'PENDING'))
        ORDER BY o.id
        """,
        {"event": event.pk},
    )
    if not rows:
        return []
    count = len(rows)
    return [
        Blocker(
            kind="results.open_orders",
            count=count,
            message=(
                f"{count} registration {_plural(count, 'order has', 'orders have')} a payment still in "
                "progress. Wait for each payment to end, or cancel the order."
            ),
            refs=tuple(ref for (ref,) in rows[:MAX_REFS]),
            link=f"/events/{event.pk}/registrations",
        )
    ]


def winner_rewards_incomplete(event: RegisterableEvent) -> list[Blocker]:
    """RF-12: any finalisation's awards disagree with the ledger (aligned with `verify.py`: type, amount,
    key, source, owner, correlation id, solo share against reward), or a live/reversed finalisation has a
    missing, premature or mislinked `REVERSAL`."""
    rows = _rows(
        """
        SELECT DISTINCT f.ref FROM results_eventfinalisation f
        JOIN results_finalisationaward a ON a.finalisation_id = f.id
        LEFT JOIN ledger_ledgerentry e ON e.id = a.entry_id
        LEFT JOIN ledger_ledgerentry r ON r.id = a.reversal_entry_id
        WHERE f.event_id = %(event)s AND (
            (a.entry_id IS NOT NULL AND (
                e.id IS NULL
                OR e.type <> 'WINNER_REWARD'
                OR e.amount <> a.share
                OR e.idempotency_key
                <> 'WINNER_REWARD:event_finalisation:' || f.ref || ':' || a.participant_id
                OR e.source_type <> 'event_finalisation'
                OR e.source_id <> f.ref
                OR e.participant_id <> a.participant_id
                OR e.correlation_id <> f.correlation_id
                OR (f.reversed_at IS NOT NULL AND a.reversal_entry_id IS NULL)
                OR (f.reversed_at IS NULL AND a.reversal_entry_id IS NOT NULL)
                OR (a.reversal_entry_id IS NOT NULL
                    AND (r.id IS NULL OR r.type <> 'REVERSAL' OR r.linked_entry_id <> a.entry_id))
            ))
            OR (a.team_size = 1 AND a.share <> f.reward)
        )
        ORDER BY f.ref
        """,
        {"event": event.pk},
    )
    team_rows = _rows(
        """
        SELECT f.ref, a.position, a.team_size, f.reward, a.share
        FROM results_finalisationaward a
        JOIN results_eventfinalisation f ON f.id = a.finalisation_id
        WHERE f.event_id = %(event)s AND a.team_size > 1
        ORDER BY f.ref, a.position, a.registration_id
        """,
        {"event": event.pk},
    )
    grouped: dict[tuple[str, int, int, int], list[int]] = {}
    for f_ref, pos, size, reward, share in team_rows:
        grouped.setdefault((f_ref, pos, size, reward), []).append(share)
    refs = [ref for (ref,) in rows]
    for (f_ref, _pos, size, reward), shares in grouped.items():
        if f_ref not in refs and (len(shares) != size or shares != confirmation.split_pool(reward, size)):
            refs.append(f_ref)
    live = _rows(
        "SELECT 1 FROM results_eventfinalisation WHERE event_id = %(event)s AND reversed_at IS NULL",
        {"event": event.pk},
    )
    if not live and event.state == "ADMIN_FINALIZED":
        refs.append("no live finalisation")
    if not refs:
        return []
    return [
        Blocker(
            kind="results.winner_rewards_incomplete",
            count=len(refs),
            message="The winner rewards of this event do not match the coin ledger. Resolve them first.",
            refs=tuple(refs[:MAX_REFS]),
            link=f"/events/{event.pk}/results",
        )
    ]


def base_coins_missing(event: RegisterableEvent) -> list[Blocker]:
    """RF-12: a CONFIRMED or CHECKED_IN registration with `base_coins_awarded > 0` and no
    `REGISTRATION_REWARD` entry under its idempotency key."""
    rows = _rows(
        """
        SELECT g.ref FROM registrations_registration g
        WHERE g.event_id = %(event)s AND g.state IN ('CONFIRMED', 'CHECKED_IN') AND g.base_coins_awarded > 0
          AND NOT EXISTS (SELECT 1 FROM ledger_ledgerentry e
                          WHERE e.idempotency_key = 'REGISTRATION_REWARD:registration:' || g.ref || ':' ||
                          g.participant_id)
        ORDER BY g.id
        """,
        {"event": event.pk},
    )
    if not rows:
        return []
    count = len(rows)
    return [
        Blocker(
            kind="results.base_coins_missing",
            count=count,
            message=(
                f"{count} confirmed {_plural(count, 'registration is', 'registrations are')} "
                "missing its Base Coins entry in the ledger."
            ),
            refs=tuple(ref for (ref,) in rows[:MAX_REFS]),
            link=f"/events/{event.pk}/registrations",
        )
    ]


def event_holds_active(event: RegisterableEvent) -> list[Blocker]:
    """RF-12, SETTLED only: an ACTIVE hold whose source is a stake on one of the event's markets."""
    rows = _rows(
        """
        SELECT h.ref FROM ledger_hold h
        JOIN predictions_stake s ON h.source_type = 'prediction_stake' AND s.ref = h.source_id
        JOIN predictions_market m ON m.id = s.market_id
        WHERE m.event_id = %(event)s AND h.state = 'ACTIVE'
        ORDER BY h.id
        """,
        {"event": event.pk},
    )
    if not rows:
        return []
    count = len(rows)
    return [
        Blocker(
            kind="results.event_holds_active",
            count=count,
            message=(
                f"{count} stake {_plural(count, 'hold is', 'holds are')} still active on this "
                "event's markets. A settlement or void is not yet applied."
            ),
            refs=tuple(ref for (ref,) in rows[:MAX_REFS]),
            link=f"/predictions?event={event.pk}",
        )
    ]


def pending_event_corrections(event: RegisterableEvent) -> list[Blocker]:
    """RF-12 (review M3): a PENDING_APPROVAL reversal request whose target, or adjustment request whose linked
    entry, is an entry of this event."""
    rows = _rows(
        f"""
        SELECT r.ref FROM ledger_reversalrequest r JOIN ledger_ledgerentry e ON e.id = r.target_entry_id
        WHERE r.state = 'PENDING_APPROVAL' AND {ENTRY_OF_EVENT_SQL}
        UNION ALL
        SELECT r.ref FROM ledger_adjustmentrequest r JOIN ledger_ledgerentry e ON e.id = r.linked_entry_id
        WHERE r.state = 'PENDING_APPROVAL' AND {ENTRY_OF_EVENT_SQL}
        ORDER BY 1
        """,  # noqa: S608  (the fragment is a module constant; the event id is a bound parameter)
        {"event": event.pk},
    )
    if not rows:
        return []
    count = len(rows)
    return [
        Blocker(
            kind="results.pending_event_corrections",
            count=count,
            message=(
                f"{count} coin correction {_plural(count, 'request is', 'requests are')} waiting for "
                "a decision on this event's entries. Approve, reject or cancel each one first."
            ),
            refs=tuple(ref for (ref,) in rows[:MAX_REFS]),
            link="/coins/requests",
        )
    ]
