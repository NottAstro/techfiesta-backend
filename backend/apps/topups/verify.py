"""Check what the database cannot prove about top-ups (TU-20; plan section 7): `problems()` returns messages
that name top-up and payment refs only, never a payload.

The database already proves the shape of every row, the coins formula, the state shape, that the pending and
credit entries are the payer's for exactly `coins` (composite keys), one credit and one email per record, and
that each linked payment targets this top-up with type TOPUP. What remains is checked here, in one snapshot
(4.11a1a shipped checks 1, 2, 4 and 8; 4.11a1b adds 3 and 5 to 7):

1. each top-up has exactly one `TOPUP_PENDING` entry, with its key and source;
2. a CREDITED top-up has exactly one `TOPUP_CREDIT` with its key and source, and exactly one SUCCESS payment
   linked with `applied_outcome = APPLIED`, the same payer and the same amount;
3. a SUCCESS payment that was not applied (apart from the defensive TOPUP_NOT_AWAITING, check 7) belongs to a
   top-up closed `UNFULFILLED(SPENDING_CLOSED)` and carries `NOT_APPLIED` with `COIN_SPENDING_CLOSED`; no
   other top-up has a SUCCESS payment but a CREDITED one (check 2). The converse is deliberately one-way:
   since the adoption's H-1 the expiry job also closes top-ups `SPENDING_CLOSED` whose payment never
   succeeded;
4. every `TOPUP_CREDIT` in the ledger belongs to exactly one CREDITED top-up (the converse of TU-19);
5. every CREDITED top-up has a `topup_confirmed` confirmation email row for the payer's account;
6. (a warning, `warnings()`, not a failure) no AWAITING_PAYMENT top-up is more than 10 minutes past its
   `expires_at`: the expiry job is not keeping up;
7. no linked payment was recorded `NotApplied("TOPUP_NOT_AWAITING")` (the handler's defensive branch);
8. every payment of the TOPUP target type has its link row, and every linked payment has the top-up's
   payer and amount.
"""

from __future__ import annotations

from django.db import connection

from apps.core.db.snapshot import read_snapshot
from apps.ledger.types import EntryType
from apps.payments.payables import TargetType

from .constants import SOURCE_TYPE
from .crediting import CREDIT, PENDING
from .payable import NOT_AWAITING, SPENDING_CLOSED

STALE_MINUTES = 10  # check 6
REVERSAL_TYPE = EntryType.TOPUP_REVERSAL.value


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
        # 3. a SUCCESS payment not applied (but TOPUP_NOT_AWAITING, check 7): a SPENDING_CLOSED top-up
        cursor.execute(
            """
            SELECT p.ref, t.ref FROM topups_topuppayment l
            JOIN payments_payment p ON p.id = l.payment_id JOIN topups_topup t ON t.id = l.topup_id
            WHERE p.state = 'SUCCESS' AND t.state <> 'CREDITED' AND p.applied_reason <> %s
              AND NOT (t.state = 'UNFULFILLED' AND t.close_reason = 'SPENDING_CLOSED'
                       AND p.applied_outcome = 'NOT_APPLIED' AND p.applied_reason = %s)
            ORDER BY l.id
            """,
            [NOT_AWAITING, SPENDING_CLOSED],
        )
        found += [
            f"payment {pref}: SUCCESS but top-up {tref} is not closed as SPENDING_CLOSED with it not applied"
            for pref, tref in cursor.fetchall()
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
        # 5. every CREDITED top-up's email row: the template and the payer's account
        cursor.execute(
            """
            SELECT t.ref FROM topups_topup t
            WHERE t.state = 'CREDITED' AND NOT EXISTS (
                  SELECT 1 FROM notifications_emaillog m
                  WHERE m.id = t.confirmation_email_id AND m.template = 'topup_confirmed'
                    AND m.account_id = t.payer_id)
            ORDER BY t.id
            """
        )
        found += [
            f"top-up {ref}: CREDITED without its topup_confirmed email for the payer"
            for (ref,) in cursor.fetchall()
        ]
        # 7. the defensive NotApplied("TOPUP_NOT_AWAITING") branch ran
        cursor.execute(
            """
            SELECT p.ref, t.ref FROM topups_topuppayment l
            JOIN payments_payment p ON p.id = l.payment_id JOIN topups_topup t ON t.id = l.topup_id
            WHERE p.applied_reason = %s
            ORDER BY l.id
            """,
            [NOT_AWAITING],
        )
        found += [
            f"payment {pref}: TOPUP_NOT_AWAITING recorded against top-up {tref} (captured after resolution)"
            for pref, tref in cursor.fetchall()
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
        # 9. every TOPUP_REVERSAL links a TOPUP_CREDIT of a CREDITED top-up and has an APPLIED request whose
        #    evidence_ref is a SUCCESS payment linked to that top-up (4.11a2 §C.2)
        cursor.execute(
            """
            SELECT e.ref FROM ledger_ledgerentry e
            LEFT JOIN ledger_ledgerentry c ON c.id = e.linked_entry_id AND c.type = %s
            LEFT JOIN topups_topup t
              ON t.credit_entry_id = c.id AND t.state = 'CREDITED' AND t.payer_id = e.participant_id
            WHERE e.type = %s AND (c.id IS NULL OR t.id IS NULL)
            ORDER BY e.id
            """,
            [CREDIT, REVERSAL_TYPE],
        )
        found += [
            f"ledger entry {ref}: a top-up reversal without a CREDITED top-up" for (ref,) in cursor.fetchall()
        ]
        cursor.execute(
            """
            SELECT e.ref FROM ledger_ledgerentry e
            JOIN ledger_ledgerentry c ON c.id = e.linked_entry_id AND c.type = %s
            JOIN topups_topup t
              ON t.credit_entry_id = c.id AND t.state = 'CREDITED' AND t.payer_id = e.participant_id
            WHERE e.type = %s
              AND NOT EXISTS (
                  SELECT 1 FROM ledger_reversalrequest r
                  JOIN topups_topuppayment l ON l.topup_id = t.id
                  JOIN payments_payment p ON p.id = l.payment_id
                  WHERE r.applied_entry_id = e.id
                    AND r.state = 'APPLIED'
                    AND r.target_entry_id = c.id
                    AND p.ref = r.evidence_ref
                    AND p.state = 'SUCCESS'
              )
            ORDER BY e.id
            """,
            [CREDIT, REVERSAL_TYPE],
        )
        found += [
            f"ledger entry {ref}: top-up reversal lacks an APPLIED request with a linked SUCCESS payment"
            for (ref,) in cursor.fetchall()
        ]
    return found


def warnings() -> list[str]:
    """Check 6 (job health): AWAITING_PAYMENT top-ups more than `STALE_MINUTES` past `expires_at`. A warning,
    not a failure: the command prints it and still exits 0 when `problems()` is empty."""
    with read_snapshot(), connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT t.ref FROM topups_topup t
            WHERE t.state = 'AWAITING_PAYMENT' AND t.expires_at < now() - make_interval(mins => %s)
            ORDER BY t.id
            """,
            [STALE_MINUTES],
        )
        return [
            f"warning: top-up {ref} is more than {STALE_MINUTES} minutes past its expiry and still awaiting "
            "payment (is topups.expire_due running?)"
            for (ref,) in cursor.fetchall()
        ]
