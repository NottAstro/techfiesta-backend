# 4.11a (docs/phase-4/4.11a-TOPUPS-CP0-PLAN.md section 4; TD-41 (a)): the composite foreign keys of the top-up
# tables.
#
# Every one is NOT DEFERRABLE and `MATCH SIMPLE` by design: a NULL column means "not credited yet" (the credit
# entry of a top-up awaiting payment), and the key is then not checked. They are added after the tables exist
# and after the unique constraints they point at (0001, ledger.0001, payments.0001), never by a parametrised
# default (4.7a L-4).
#
# * pending_entry_fk, credit_entry_fk: each ledger entry is the payer's, for exactly the stored coins (FR-TOP-11).
# * topuppayment_payment_fk (FR-DATA-3a, adoption section 2): the linked payment targets THIS top-up with type
#   TOPUP, in both directions. The payments table's `pay_target_key` is the unique key it points at.

from django.db import migrations

FORWARD = [
    """
    ALTER TABLE topups_topup
        ADD CONSTRAINT topups_pending_entry_fk FOREIGN KEY (pending_entry_id, payer_id, coins)
            REFERENCES ledger_ledgerentry (id, participant_id, amount),
        ADD CONSTRAINT topups_credit_entry_fk FOREIGN KEY (credit_entry_id, payer_id, coins)
            REFERENCES ledger_ledgerentry (id, participant_id, amount)
    """,
    """
    ALTER TABLE topups_topuppayment
        ADD CONSTRAINT topups_topuppayment_payment_fk FOREIGN KEY (payment_id, target_type, topup_id)
            REFERENCES payments_payment (id, target_type, target_id)
    """,
]
REVERSE = [
    "ALTER TABLE topups_topuppayment DROP CONSTRAINT topups_topuppayment_payment_fk",
    "ALTER TABLE topups_topup DROP CONSTRAINT topups_credit_entry_fk, DROP CONSTRAINT topups_pending_entry_fk",
]
GUARDED_TABLES = ("topups_topup", "topups_topuppayment")


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42: unapplying the composite keys of a database that holds top-ups would leave them without their
    ledger and payment keys. The tables are locked first, so nothing slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(GUARDED_TABLES) + " IN SHARE MODE")
        for table in GUARDED_TABLES:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")  # noqa: S608
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply topups.0002: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [("topups", "0001_initial")]

    operations = [
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        # Last, so it runs first in reverse.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
