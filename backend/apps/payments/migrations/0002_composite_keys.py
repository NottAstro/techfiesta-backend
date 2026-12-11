# 4.5 (plan section 4; TD-41 (a)): the composite foreign keys of the payment tables, separate from `0001` as
# ledger `0002` is from `0001`.
#
# Every one is NOT DEFERRABLE and `MATCH SIMPLE` by design: a NULL column means "undecided" (a payment not yet
# SUCCESS), "the first history row" (seq 1) or "no receipt" (a system transition), and the key is then not
# checked. They point at the 0001 unique keys `rcpt_owner_key` and `hist_chain_target`.
#
# * pay_decided_receipt_fk: the receipt that decided a payment belongs to that payment.
# * hist_chain_fk: a history row's predecessor `(payment, prev_seq, from_state)` exists and ended in exactly the
#   state this row leaves, so the chain is gap-free, unforked and continuous.
# * hist_receipt_fk: the receipt a history row names belongs to that payment.

from django.db import migrations

FORWARD = [
    """
    ALTER TABLE payments_payment
        ADD CONSTRAINT pay_decided_receipt_fk FOREIGN KEY (decided_by_receipt_id, id)
            REFERENCES payments_webhookreceipt (id, payment_id)
    """,
    """
    ALTER TABLE payments_paymenthistory
        ADD CONSTRAINT hist_chain_fk FOREIGN KEY (payment_id, prev_seq, from_state)
            REFERENCES payments_paymenthistory (payment_id, seq, to_state),
        ADD CONSTRAINT hist_receipt_fk FOREIGN KEY (receipt_id, payment_id)
            REFERENCES payments_webhookreceipt (id, payment_id)
    """,
]
REVERSE = [
    "ALTER TABLE payments_paymenthistory DROP CONSTRAINT hist_receipt_fk, DROP CONSTRAINT hist_chain_fk",
    "ALTER TABLE payments_payment DROP CONSTRAINT pay_decided_receipt_fk",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42: unapplying the composite keys of tables that hold payments would leave them without the proof
    that each payment's receipt and history are its own. The tables are locked first, so no payment slips in
    between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    tables = ("payments_payment", "payments_paymenthistory")
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(tables) + " IN SHARE MODE")
        for table in tables:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply payments.0002: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [("payments", "0001_initial")]

    operations = [
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        # Last, so it runs first in reverse.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
