"""Check what the database cannot prove about payments (plan section 3, PY-12): `problems()` returns messages
that name payment refs and receipt ids only, never a payload or a signature.

The database already proves the shape of every row, the state edges, the history chain and the target link.
What remains, and is checked here (in one snapshot):

* each payment's `state` equals the `to_state` of its last history row, and it has a history row;
* a SUCCESS payment has a decided-by receipt that is APPLIED, a CAPTURED event, with the same gateway payment
  id and the same amount, and a history row naming that receipt; and an APPLIED CAPTURED receipt belongs to a
  SUCCESS payment;
* at most one SUCCESS payment per target (the partial unique index also proves it);
* every payment of a registered flow has the payable's link row is a per-payable check made by that payable's
  own verify (the link table belongs to its app), so it is not made here.
"""

from __future__ import annotations

from django.db import connection

from apps.core.db.snapshot import read_snapshot


def problems() -> list[str]:
    found: list[str] = []
    with read_snapshot(), connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT p.ref, p.state, h.to_state
            FROM payments_payment p
            LEFT JOIN LATERAL (
                SELECT to_state FROM payments_paymenthistory WHERE payment_id = p.id ORDER BY seq DESC LIMIT 1
            ) h ON TRUE
            WHERE h.to_state IS DISTINCT FROM p.state
            ORDER BY p.id
            """
        )
        found += [
            f"payment {ref}: state {state} but its last history row says {last}"
            for ref, state, last in cursor.fetchall()
        ]
        cursor.execute(
            """
            SELECT p.ref FROM payments_payment p
            LEFT JOIN payments_webhookreceipt r ON r.id = p.decided_by_receipt_id AND r.payment_id = p.id
            WHERE p.state = 'SUCCESS' AND (
                  r.id IS NULL OR r.outcome <> 'APPLIED' OR r.event_kind <> 'CAPTURED'
                  OR r.gateway_payment_id IS DISTINCT FROM p.gateway_payment_id
                  OR r.amount_paise IS DISTINCT FROM p.amount_paise
                  OR NOT EXISTS (SELECT 1 FROM payments_paymenthistory h
                                 WHERE h.payment_id = p.id AND h.to_state = 'SUCCESS'
                                   AND h.receipt_id = r.id))
            ORDER BY p.id
            """,
        )
        found += [
            f"payment {ref}: SUCCESS without a matching APPLIED capture receipt"
            for (ref,) in cursor.fetchall()
        ]
        cursor.execute(
            """
            SELECT r.id, p.ref FROM payments_webhookreceipt r JOIN payments_payment p ON p.id = r.payment_id
            WHERE r.outcome = 'APPLIED' AND r.event_kind = 'CAPTURED'
              AND p.decided_by_receipt_id IS DISTINCT FROM r.id
            ORDER BY r.id
            """
        )
        found += [
            f"receipt {rid}: APPLIED capture but payment {ref} was not decided by it"
            for rid, ref in cursor.fetchall()
        ]
        cursor.execute(
            "SELECT target_type, target_id FROM payments_payment WHERE state = 'SUCCESS' "
            "GROUP BY target_type, target_id HAVING count(*) > 1",
        )
        found += [f"target {ttype}#{tid}: more than one SUCCESS payment" for ttype, tid in cursor.fetchall()]
    return found
