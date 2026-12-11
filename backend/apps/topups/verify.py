"""Check what the database cannot prove about top-ups (TU-20; plan section 7): `problems()` returns messages
that name top-up and payment refs only, never a payload.

The database already proves the shape of every row, the coins formula, the state shape, that the pending and
credit entries are the payer's for exactly `coins` (composite keys), one credit and one email per record, and
that each linked payment targets this top-up with type TOPUP. What remains is checked here, in one snapshot
(4.11a1a ships checks 1, 2, 4 and 8; 3 and 5 to 7 are 4.11a1b's):

1. each top-up has exactly one `TOPUP_PENDING` entry, with its key and source;
2. a CREDITED top-up has exactly one `TOPUP_CREDIT` with its key and source, and exactly one SUCCESS payment
   linked with `applied_outcome = APPLIED`, the same payer and the same amount;
4. every `TOPUP_CREDIT` in the ledger belongs to exactly one CREDITED top-up (the converse of TU-19);
8. every payment of the TOPUP target type has its link row, and every linked payment has the top-up's
   payer and amount.
"""

from __future__ import annotations

from django.db import connection

from apps.core.db.snapshot import read_snapshot
from apps.payments.payables import TargetType

from .constants import SOURCE_TYPE
from .crediting import CREDIT, PENDING


def problems() -> list[str]:
    found: list[str] = []
    with read_snapshot(), connection.cursor() as cursor:
        # 1. exactly one TOPUP_PENDING per top-up, with its key and source
        cursor.execute(
            """
            SELECT t.ref FROM topups_topup t
            WHERE (SELECT count(*) FROM ledger_ledgerentry e
                   WHERE e.type = %s AND e.source_type = %s AND e.source_id = t.ref) <> 1
               OR NOT EXISTS (SELECT 1 FROM ledger_ledgerentry e
                              WHERE e.id = t.pending_entry_id AND e.type = %s AND e.source_type = %s
                                AND e.source_id = t.ref
                                AND e.idempotency_key = %s::text || ':' || %s::text || ':' || t.ref
                                                        || ':' || t.payer_id::text)
            ORDER BY t.id
            """,
            [PENDING, SOURCE_TYPE, PENDING, SOURCE_TYPE, PENDING, SOURCE_TYPE],
        )
        found += [
            f"top-up {ref}: not exactly one pending-note entry with its key" for (ref,) in cursor.fetchall()
        ]
        # 2. CREDITED <=> one TOPUP_CREDIT, and one SUCCESS payment, APPLIED, same payer and amount
        cursor.execute(
            """
            SELECT t.ref FROM topups_topup t
            WHERE t.state = 'CREDITED' AND (
                  (SELECT count(*) FROM ledger_ledgerentry e
                   WHERE e.type = %s AND e.source_type = %s AND e.source_id = t.ref) <> 1
               OR NOT EXISTS (SELECT 1 FROM ledger_ledgerentry e
                              WHERE e.id = t.credit_entry_id AND e.type = %s AND e.source_type = %s
                                AND e.source_id = t.ref
                                AND e.idempotency_key = %s::text || ':' || %s::text || ':' || t.ref
                                                        || ':' || t.payer_id::text)
               OR (SELECT count(*) FROM topups_topuppayment l
                   JOIN payments_payment p ON p.id = l.payment_id
                   WHERE l.topup_id = t.id AND p.state = 'SUCCESS' AND p.applied_outcome = 'APPLIED'
                     AND p.payer_id = t.payer_id AND p.amount_paise = t.amount_paise) <> 1)
            ORDER BY t.id
            """,
            [CREDIT, SOURCE_TYPE, CREDIT, SOURCE_TYPE, CREDIT, SOURCE_TYPE],
        )
        found += [
            f"top-up {ref}: CREDITED without exactly one credit entry and one APPLIED SUCCESS payment"
            for (ref,) in cursor.fetchall()
        ]
        # 4. every TOPUP_CREDIT belongs to exactly one CREDITED top-up
        cursor.execute(
            """
            SELECT e.ref FROM ledger_ledgerentry e
            WHERE e.type = %s AND (
                  e.source_type <> %s
               OR (SELECT count(*) FROM topups_topup t
                   WHERE t.ref = e.source_id AND t.state = 'CREDITED' AND t.credit_entry_id = e.id
                     AND t.payer_id = e.participant_id) <> 1)
            ORDER BY e.id
            """,
            [CREDIT, SOURCE_TYPE],
        )
        found += [
            f"ledger entry {ref}: a top-up credit entry with no CREDITED top-up"
            for (ref,) in cursor.fetchall()
        ]
        # 8. every TOPUP payment has its link row; every link has the top-up's payer and amount
        cursor.execute(
            """
            SELECT p.ref FROM payments_payment p
            WHERE p.target_type = %s
              AND NOT EXISTS (SELECT 1 FROM topups_topuppayment l WHERE l.payment_id = p.id)
            ORDER BY p.id
            """,
            [TargetType.TOPUP.value],
        )
        found += [f"payment {ref}: a TOPUP payment with no link row" for (ref,) in cursor.fetchall()]
        cursor.execute(
            """
            SELECT p.ref, t.ref FROM topups_topuppayment l
            JOIN payments_payment p ON p.id = l.payment_id JOIN topups_topup t ON t.id = l.topup_id
            WHERE p.payer_id <> t.payer_id OR p.amount_paise <> t.amount_paise
            ORDER BY l.id
            """
        )
        found += [
            f"payment {pref}: its payer or amount differs from top-up {tref}"
            for pref, tref in cursor.fetchall()
        ]
    return found
