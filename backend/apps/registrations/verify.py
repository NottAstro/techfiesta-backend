"""Check the registration records against each other and report every disagreement (plan section 7.3;
AT-PAY-23 and AT-PAY-25 at infrastructure scope; FR-DATA-2b).

`problems()` trusts nothing a service wrote. The database already proves the shapes (CHECKs, the guards, the
composite keys); what remains is what it cannot join:

* per event, `places_reserved` is at least its live reservations and `taken + reserved` is within the limit;
* per order, the total equals the line-item sum, and line items, registrations and reservations are one
to one;
* each line item's registration is the payer's, and each fee equals the fee in its config snapshot;
* the states agree: AWAITING_PAYMENT with every reservation ACTIVE and every registration PENDING_PAYMENT;
  EXPIRED with every reservation RELEASED and every registration VOID `ORDER_EXPIRED`; no ACTIVE reservation
  on a closed order;
* no AWAITING_PAYMENT order is more than ten minutes past its expiry (a stuck job);
* each order has a history row for its current state;
* no AWAITING_PAYMENT order has a SUCCESS payment (listed whether or not its callback applied it).

`notices()` (ED-05) is not a problem: payers with repeated unpaid expiries, so staff can act on hoarding. It
runs in one snapshot, 500 orders per batch, and returns messages naming `OR-`/`EV-` references and counts
only.
"""

from __future__ import annotations

from collections.abc import Iterator

from django.db import connection

from apps.core.db.snapshot import read_snapshot

BATCH_SIZE = 500
STUCK_MINUTES = 10
REPEATED_EXPIRY_THRESHOLD = 3  # unpaid expiries by one payer that are worth a look (ED-05)


def _batches(ids: list[int]) -> Iterator[list[int]]:
    for start in range(0, len(ids), BATCH_SIZE):
        yield ids[start : start + BATCH_SIZE]


def _event_problems(cursor) -> list[str]:
    cursor.execute(
        "SELECT e.ref, e.places_reserved, e.places_taken, e.capacity_limit, "
        "(SELECT count(*) FROM registrations_capacityreservation r WHERE r.event_id = e.id "
        " AND r.state = 'ACTIVE' AND r.expires_at > statement_timestamp()) AS live "
        "FROM events_registerableevent e ORDER BY e.id"
    )
    found = []
    for ref, reserved, taken, limit, live in cursor.fetchall():
        if reserved < live:
            found.append(f"event {ref}: places_reserved {reserved} is below its {live} live reservations")
        if limit is not None and taken + reserved > limit:
            found.append(f"event {ref}: taken {taken} + reserved {reserved} exceeds the limit {limit}")
    return found


# Each query returns (order ref, detail) rows for a batch of order ids.
_ORDER_QUERIES: tuple[tuple[str, str], ...] = (
    (
        "total differs from the line items",
        "SELECT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) AND o.total_amount <> "
        "(SELECT COALESCE(sum(fee_amount), 0) FROM registrations_orderlineitem WHERE order_id = o.id)",
    ),
    (
        "line items, registrations and reservations are not one to one",
        "SELECT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) AND NOT ("
        "(SELECT count(*) FROM registrations_orderlineitem WHERE order_id = o.id) = "
        "(SELECT count(*) FROM registrations_registration WHERE order_id = o.id) AND "
        "(SELECT count(*) FROM registrations_orderlineitem WHERE order_id = o.id) = "
        "(SELECT count(*) FROM registrations_capacityreservation WHERE order_id = o.id))",
    ),
    (
        "a line item's registration is not the payer's",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_orderlineitem li ON li.order_id = o.id "
        "JOIN registrations_registration r ON r.id = li.registration_id "
        "WHERE o.id = ANY(%s) AND r.participant_id <> o.payer_id",
    ),
    (
        "a line item's fee differs from its config snapshot",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_orderlineitem li ON li.order_id = o.id "
        "JOIN events_eventconfigversion v ON v.event_id = li.event_id AND v.version = "
        "li.event_config_version "
        "WHERE o.id = ANY(%s) AND (v.snapshot->>'fee_amount') IS DISTINCT FROM li.fee_amount::text",
    ),
    (
        "AWAITING_PAYMENT but a reservation is not ACTIVE or a registration is not PENDING_PAYMENT",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) "
        "AND o.state = 'AWAITING_PAYMENT' AND (EXISTS (SELECT 1 FROM registrations_capacityreservation r "
        "WHERE r.order_id = o.id AND r.state <> 'ACTIVE') OR EXISTS (SELECT 1 FROM "
        "registrations_registration g "
        "WHERE g.order_id = o.id AND g.state <> 'PENDING_PAYMENT'))",
    ),
    (
        "EXPIRED but a reservation is not RELEASED or a registration is not VOID ORDER_EXPIRED",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) "
        "AND o.state = 'EXPIRED' AND (EXISTS (SELECT 1 FROM registrations_capacityreservation r "
        "WHERE r.order_id = o.id AND r.state <> 'RELEASED') OR EXISTS (SELECT 1 FROM "
        "registrations_registration g "
        "WHERE g.order_id = o.id AND (g.state <> 'VOID' OR g.void_reason IS DISTINCT FROM 'ORDER_EXPIRED')))",
    ),
    (
        "an ACTIVE reservation on an order that is not AWAITING_PAYMENT",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_capacityreservation r ON r.order_id = o.id "
        "WHERE o.id = ANY(%s) AND o.state <> 'AWAITING_PAYMENT' AND r.state = 'ACTIVE'",
    ),
    (
        f"AWAITING_PAYMENT more than {STUCK_MINUTES} minutes past its expiry (the expiry job is stuck)",
        "SELECT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) AND o.state = "
        "'AWAITING_PAYMENT' "
        "AND o.reservation_expires_at < statement_timestamp() - interval '10 minutes'",  # = STUCK_MINUTES
    ),
    (
        "AWAITING_PAYMENT but a SUCCESS payment exists (the money moved; reconcile it)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_orderpayment l ON l.order_id = o.id "
        "JOIN payments_payment p ON p.id = l.payment_id "
        "WHERE o.id = ANY(%s) AND o.state = 'AWAITING_PAYMENT' AND p.state = 'SUCCESS'",
    ),
    (
        "no history row for the current state",
        "SELECT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) AND NOT EXISTS ("
        "SELECT 1 FROM registrations_orderstatechange h WHERE h.order_id = o.id AND h.to_state = o.state)",
    ),
)


def problems() -> list[str]:
    """Every disagreement; empty means consistent."""
    found: list[str] = []
    with read_snapshot(), connection.cursor() as cursor:
        found.extend(_event_problems(cursor))
        cursor.execute("SELECT id FROM registrations_registrationorder ORDER BY id")
        ids = [row[0] for row in cursor.fetchall()]
        for batch in _batches(ids):
            for label, query in _ORDER_QUERIES:
                cursor.execute(query, [batch])
                found.extend(f"order {row[0]}: {label}" for row in cursor.fetchall())
    return found


def notices(threshold: int = REPEATED_EXPIRY_THRESHOLD) -> list[str]:
    """ED-05: payers with at least `threshold` unpaid expiries (internal id and count only, no personal "
    "value)."""
    with read_snapshot(), connection.cursor() as cursor:
        cursor.execute(
            "SELECT o.payer_id, count(*) FROM registrations_registrationorder o WHERE o.state = 'EXPIRED' "
            "GROUP BY o.payer_id HAVING count(*) >= %s ORDER BY count(*) DESC, o.payer_id",
            [threshold],
        )
        return [f"payer #{payer}: {count} unpaid expiries" for payer, count in cursor.fetchall()]
