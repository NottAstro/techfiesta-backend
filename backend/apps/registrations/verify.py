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

4.6b1 (plan 4.6b section 5.8; AT-PAY-24, AT-REG-22, AT-PAY-25 at infrastructure scope; FR-ANL-16a):

* PAID: every reservation CONVERTED with `resolved_at = paid_at`, every child `is_paid` with `paid_at =
  order.paid_at` and a state in {CONFIRMED, PENDING_TEAM_CONFIRMATION, CHECKED_IN, CANCELLED};
* PAID with a total above 0 has exactly one SUCCESS payment for exactly the total (a zero total has none);
* FAILED: every reservation RELEASED `ORDER_FAILED`, every child VOID `ORDER_FAILED`;
* a child marked paid on an order that is neither PAID nor COMPLETED;
* a CONFIRMED or CHECKED_IN child with `base_coins_awarded > 0` has exactly one `REGISTRATION_REWARD` entry
  with its key and amount, one with 0 has none, and no reward exists for a child that never confirmed;
* `places_taken` equals the event's converted places that are still held.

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
    cursor.execute(
        "SELECT e.ref, e.places_taken, (SELECT count(*) FROM registrations_capacityreservation r "
        "JOIN registrations_registration g ON g.capacity_reservation_id = r.id WHERE r.event_id = e.id "
        "AND r.state = 'CONVERTED' AND g.state NOT IN ('CANCELLED', 'VOID')) FROM events_registerableevent e "
        "ORDER BY e.id"
    )
    for ref, taken, converted in cursor.fetchall():
        if taken != converted:
            found.append(f"event {ref}: places_taken {taken} differs from its {converted} converted places")
    return found


def _cancellation_problems(cursor, found: list[str]) -> None:
    """4.6d1 (plan 5.9): what the database cannot join. Refs and counts only."""
    cursor.execute(
        "SELECT e.ref FROM events_registerableevent e WHERE e.cancellation_completed_at IS NOT NULL AND ("
        "EXISTS (SELECT 1 FROM registrations_registration g WHERE g.event_id = e.id AND g.state IN "
        "('PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'CHECKED_IN')) OR EXISTS (SELECT 1 FROM "
        "registrations_orderlineitem li JOIN registrations_registrationorder o ON o.id = li.order_id "
        "WHERE li.event_id = e.id AND o.state = 'AWAITING_PAYMENT')) ORDER BY e.id"
    )
    found.extend(
        f"event {ref}: its cancellation is complete but a live registration or an unpaid order remains"
        for (ref,) in cursor.fetchall()
    )
    cursor.execute(
        "SELECT a.target_id FROM audit_auditlog a WHERE a.action = 'registration.team_cancelled' "
        "AND EXISTS (SELECT 1 FROM registrations_team t "
        "JOIN registrations_registration g ON g.team_id = t.id "
        "WHERE t.ref = a.target_id AND g.state IN ('PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'CHECKED_IN')) "
        "ORDER BY a.target_id LIMIT 50"
    )
    found.extend(
        f"team {ref}: audited as cancelled but a live registration remains" for (ref,) in cursor.fetchall()
    )
    cursor.execute(
        "SELECT e.ref, count(*) FROM events_registerableevent e "
        "JOIN predictions_market m ON m.event_id = e.id "
        "WHERE e.cancelled_at IS NOT NULL AND m.state = 'OPEN' GROUP BY e.ref ORDER BY e.ref"
    )
    found.extend(
        f"event {ref}: cancelled but {n} prediction market(s) are OPEN" for ref, n in cursor.fetchall()
    )
    cursor.execute(
        "SELECT a.target_id FROM audit_auditlog a WHERE a.action = 'registration.cancelled' AND NOT EXISTS ("
        "SELECT 1 FROM registrations_registration g WHERE g.ref = a.target_id AND g.state = 'CANCELLED') "
        "ORDER BY a.target_id LIMIT 50"
    )
    found.extend(
        f"registration {ref}: audited as cancelled but not CANCELLED" for (ref,) in cursor.fetchall()
    )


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
        "(SELECT count(*) FROM registrations_registration WHERE order_id = o.id "
        " AND NOT (team_id IS NOT NULL AND capacity_reservation_id IS NULL)) AND "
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
        "WHERE g.order_id = o.id AND g.state <> 'PENDING_PAYMENT' "
        "AND g.void_reason IS DISTINCT FROM 'MEMBER_REMOVED'))",
    ),
    (
        "EXPIRED but a reservation is not RELEASED or a registration is not VOID ORDER_EXPIRED",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) "
        "AND o.state = 'EXPIRED' AND (EXISTS (SELECT 1 FROM registrations_capacityreservation r "
        "WHERE r.order_id = o.id AND r.state <> 'RELEASED') OR EXISTS (SELECT 1 FROM "
        "registrations_registration g "
        "WHERE g.order_id = o.id AND (g.state <> 'VOID' "
        "OR g.void_reason NOT IN ('ORDER_EXPIRED', 'MEMBER_REMOVED'))))",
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
        "a pending team registration has no held reason (4.6c1)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_registration r ON r.order_id = o.id "
        "WHERE o.id = ANY(%s) AND r.team_id IS NOT NULL AND r.state = 'PENDING_TEAM_CONFIRMATION' "
        "AND r.held_reason IS NULL",
    ),
    (
        "an ended team (its leader's registration is VOID or CANCELLED) still has a live slot",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_team t ON t.order_id = o.id "
        "JOIN registrations_orderlineitem li ON li.team_id = t.id "
        "JOIN registrations_registration lr ON lr.id = li.registration_id "
        "JOIN registrations_teammembership m ON m.team_id = t.id "
        "WHERE o.id = ANY(%s) AND lr.state IN ('VOID', 'CANCELLED') AND m.state IN ('INVITED', 'ACCEPTED')",
    ),
    (
        "a team has more live slots than its event's maximum team size",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_team t ON t.order_id = o.id "
        "JOIN events_registerableevent e ON e.id = t.event_id "
        "WHERE o.id = ANY(%s) AND (SELECT count(*) FROM registrations_teammembership m "
        "WHERE m.team_id = t.id AND m.state IN ('INVITED', 'ACCEPTED')) > e.max_team_size",
    ),
    (
        "a held SAP ID belongs to an ACTIVE account (a binding miss; the sweep binds it)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_teammembership m ON m.order_id = o.id "
        "JOIN accounts_account a ON a.sap_id = m.held_sap_id "
        "WHERE o.id = ANY(%s) AND m.state = 'INVITED' AND a.state = 'ACTIVE' AND a.role = 'PARTICIPANT'",
    ),
    (
        "an ACCEPTED slot's registration is not on the team's order, or holds a reservation",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_teammembership m ON m.order_id = o.id AND m.state = 'ACCEPTED' "
        "AND m.role = 'MEMBER' "
        "JOIN registrations_registration r ON r.id = m.registration_id "
        "WHERE o.id = ANY(%s) AND (r.team_id IS DISTINCT FROM m.team_id "
        "OR r.capacity_reservation_id IS NOT NULL)",
    ),
    (
        "PAID but a reservation is not CONVERTED at paid_at, or a child is not paid at paid_at",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) "
        "AND o.state IN ('PAID', 'COMPLETED') AND (EXISTS (SELECT 1 FROM registrations_capacityreservation r "
        "WHERE r.order_id = o.id AND ((r.state <> 'CONVERTED' AND NOT (r.state = 'RELEASED' "
        "AND r.release_reason = 'EVENT_CANCELLED')) OR r.resolved_at IS DISTINCT FROM o.paid_at)) "
        "OR EXISTS (SELECT 1 FROM registrations_registration g WHERE g.order_id = o.id "
        "AND g.void_reason IS DISTINCT FROM 'MEMBER_REMOVED' AND ("
        "NOT g.is_paid OR g.paid_at IS DISTINCT FROM o.paid_at OR (g.state NOT IN "
        "('CONFIRMED', 'PENDING_TEAM_CONFIRMATION', 'CHECKED_IN', 'CANCELLED') AND NOT "
        "(g.state = 'VOID' AND g.void_reason IN ('EVENT_ENDED', 'ROSTER_LOCK'))))))",
    ),
    (
        "PAID with a total above 0 but not exactly one SUCCESS payment for the total",
        "SELECT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) AND o.state IN "
        "('PAID', 'COMPLETED') AND o.total_amount > 0 AND (SELECT count(*) FROM registrations_orderpayment l "
        "JOIN payments_payment p ON p.id = l.payment_id WHERE l.order_id = o.id AND p.state = 'SUCCESS' "
        "AND p.amount_paise = o.total_amount) <> 1",
    ),
    (
        "PAID with a zero total but a payment exists",
        "SELECT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) AND o.state IN "
        "('PAID', 'COMPLETED') AND o.total_amount = 0 AND EXISTS ("
        "SELECT 1 FROM registrations_orderpayment l WHERE l.order_id = o.id)",
    ),
    (
        "FAILED but a reservation is not RELEASED ORDER_FAILED or a registration is not VOID ORDER_FAILED",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o WHERE o.id = ANY(%s) "
        "AND o.state = 'FAILED' AND (EXISTS (SELECT 1 FROM registrations_capacityreservation r "
        "WHERE r.order_id = o.id AND (r.state <> 'RELEASED' OR r.release_reason IS DISTINCT FROM "
        "'ORDER_FAILED')) OR EXISTS (SELECT 1 FROM registrations_registration g WHERE g.order_id = o.id "
        "AND NOT ((g.state = 'VOID' AND g.void_reason = 'ORDER_FAILED') "
        "OR g.state = 'CANCELLED')))",  # 4.6d1: the cancelled event's own row is CANCELLED, never VOID
    ),
    (
        "a registration is marked paid on an order that is not PAID or COMPLETED",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_registration g ON g.order_id = o.id "
        "WHERE o.id = ANY(%s) AND o.state NOT IN ('PAID', 'COMPLETED') AND g.is_paid",
    ),
    (
        "a confirmed registration's Base Coin reward entry is missing, repeated or different",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_registration g ON g.order_id = o.id "
        "WHERE o.id = ANY(%s) AND (g.state IN ('CONFIRMED', 'CHECKED_IN') OR (g.state = "
        "'PENDING_TEAM_CONFIRMATION' AND g.confirmed_at IS NOT NULL)) AND ("
        "(g.base_coins_awarded > 0 AND (SELECT count(*) FROM ledger_ledgerentry e WHERE e.type = "
        "'REGISTRATION_REWARD' AND e.source_type = 'registration' AND e.source_id = g.ref "
        "AND e.participant_id = g.participant_id AND e.amount = g.base_coins_awarded) <> 1) "
        "OR (g.base_coins_awarded = 0 AND EXISTS (SELECT 1 FROM ledger_ledgerentry e WHERE e.type = "
        "'REGISTRATION_REWARD' AND e.source_type = 'registration' AND e.source_id = g.ref)))",
    ),
    (
        "a Base Coin reward exists for a registration that never confirmed",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_registration g ON g.order_id = o.id "
        "WHERE o.id = ANY(%s) AND g.confirmed_at IS NULL AND EXISTS (SELECT 1 FROM ledger_ledgerentry e "
        "WHERE e.type = 'REGISTRATION_REWARD' AND e.source_type = 'registration' AND e.source_id = g.ref)",
    ),
    (
        "a member removed while holding Base Coins has not exactly one reversal of that reward (ED-37)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_registration g ON g.order_id = o.id "
        "WHERE o.id = ANY(%s) AND g.state = 'VOID' AND g.void_reason = 'MEMBER_REMOVED' "
        "AND g.base_coins_awarded > 0 AND (SELECT count(*) FROM ledger_ledgerentry r "
        "JOIN ledger_ledgerentry e ON e.id = r.linked_entry_id WHERE r.type = 'REVERSAL' "
        "AND e.type = 'REGISTRATION_REWARD' AND e.source_type = 'registration' AND e.source_id = g.ref) <> 1",
    ),
    (
        "a team's net Base Coin issuance (rewards minus their linked reversals) is above the event's reward "
        "(ED-C26, or the reward was lowered after it was issued)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_team t ON t.order_id = o.id "
        "JOIN events_registerableevent e ON e.id = t.event_id "
        "WHERE o.id = ANY(%s) AND ("
        "SELECT COALESCE(sum(en.amount), 0) - COALESCE(sum((SELECT COALESCE(sum(rv.abs_effect), 0) "
        "FROM ledger_ledgerentry rv WHERE rv.linked_entry_id = en.id AND rv.type = 'REVERSAL')), 0) "
        "FROM ledger_ledgerentry en JOIN registrations_registration g ON g.ref = en.source_id "
        "WHERE g.team_id = t.id AND en.type = 'REGISTRATION_REWARD' AND en.source_type = 'registration') "
        "> e.base_coin_reward",
    ),
    (
        "a CANCELLED registration's reward was not reversed exactly once (FR-REG-36, H-a)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_registration g ON g.order_id = o.id "
        "WHERE o.id = ANY(%s) AND g.state = 'CANCELLED' AND g.base_coins_awarded > 0 AND ("
        "SELECT count(*) FROM ledger_reversalrequest q JOIN ledger_ledgerentry e ON e.id = q.target_entry_id "
        "WHERE e.type = 'REGISTRATION_REWARD' AND e.source_type = 'registration' AND e.source_id = g.ref "
        "AND q.state = 'APPLIED') <> 1",
    ),
    (
        "a CANCELLED or VOID registration with a QR token has no qr_invalidated_at (RL-8)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_registration g ON g.order_id = o.id "
        "WHERE o.id = ANY(%s) AND g.state IN ('CANCELLED', 'VOID') AND g.qr_token IS NOT NULL "
        "AND g.qr_invalidated_at IS NULL",
    ),
    (
        "a team's VOID ROSTER_LOCK registration with kept Base Coins has not one applied reversal (RL-19)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_registration g ON g.order_id = o.id "
        "WHERE o.id = ANY(%s) AND g.state = 'VOID' AND g.void_reason = 'ROSTER_LOCK' "
        "AND g.base_coins_awarded > 0 AND ("
        "SELECT count(*) FROM ledger_reversalrequest q JOIN ledger_ledgerentry e ON e.id = q.target_entry_id "
        "WHERE e.type = 'REGISTRATION_REWARD' AND e.source_type = 'registration' AND e.source_id = g.ref "
        "AND q.state = 'APPLIED') <> 1",
    ),
    (
        "a locked team still holds an INVITED slot or held SAP ID (RL-19)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_team t ON t.order_id = o.id "
        "JOIN registrations_teammembership m ON m.team_id = t.id "
        "WHERE o.id = ANY(%s) AND t.locked_at IS NOT NULL "
        "AND (m.state = 'INVITED' OR m.held_sap_id IS NOT NULL)",
    ),
    (
        "a live team's leader has no ACCEPTED membership slot (RL-19)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_team t ON t.order_id = o.id "
        "JOIN registrations_registration r ON r.team_id = t.id "
        "WHERE o.id = ANY(%s) "
        "AND r.state IN ('PENDING_PAYMENT', 'PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'CHECKED_IN') "
        "AND NOT EXISTS (SELECT 1 FROM registrations_teammembership m "
        "WHERE m.team_id = t.id AND m.account_id = t.leader_id AND m.state = 'ACCEPTED')",
    ),
    (
        f"a team is unlocked or held more than {STUCK_MINUTES} minutes past roster_lock_at (RL-19)",
        "SELECT DISTINCT o.ref FROM registrations_registrationorder o "
        "JOIN registrations_team t ON t.order_id = o.id "
        "JOIN events_registerableevent e ON e.id = t.event_id "
        "WHERE o.id = ANY(%s) AND e.cancelled_at IS NULL "
        "AND e.roster_lock_at IS NOT NULL "
        "AND e.roster_lock_at < statement_timestamp() - interval '10 minutes' "
        "AND ((t.locked_at IS NULL AND ("
        "EXISTS (SELECT 1 FROM registrations_teammembership m "
        "WHERE m.team_id = t.id AND m.state = 'INVITED') "
        "OR EXISTS (SELECT 1 FROM registrations_registration r WHERE r.team_id = t.id "
        "AND r.state IN ('PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'CHECKED_IN')))) "
        "OR EXISTS (SELECT 1 FROM registrations_registration r "
        "WHERE r.team_id = t.id AND r.state = 'PENDING_TEAM_CONFIRMATION')) "
        "AND NOT EXISTS (SELECT 1 FROM registrations_registration r "
        "JOIN ledger_ledgerentry en ON en.type = 'REGISTRATION_REWARD' AND en.source_type = 'registration' "
        "AND en.source_id = r.ref AND en.participant_id = r.participant_id "
        "JOIN ledger_reversalrequest q ON q.target_entry_id = en.id AND q.state = 'PENDING_APPROVAL' "
        "WHERE r.team_id = t.id)",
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
        _cancellation_problems(cursor, found)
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
            "SELECT o.payer_id, count(*) FROM registrations_registrationorder o "
            "WHERE o.state IN ('EXPIRED', 'FAILED') "
            "GROUP BY o.payer_id HAVING count(*) >= %s ORDER BY count(*) DESC, o.payer_id",
            [threshold],
        )
        found = [f"payer #{payer}: {count} unpaid expiries" for payer, count in cursor.fetchall()]
        # B-1 (ED-21): paid registrations held back because the account was not ACTIVE when payment arrived.
        cursor.execute(
            "SELECT g.ref, a.state FROM registrations_registration g "
            "JOIN accounts_account a ON a.id = g.participant_id "
            "WHERE g.state = 'PENDING_TEAM_CONFIRMATION' ORDER BY g.id"
        )
        # Review M-1: every such row is SOLO until 4.6c, so it is listed whatever the account's state is now
        # (a reinstated payer's row stays held until the 4.6c re-evaluation).
        found.extend(
            f"registration {row[0]}: paid but held (the account is {row[1]})" for row in cursor.fetchall()
        )
        return found
