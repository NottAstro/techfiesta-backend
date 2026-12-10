# 4.4b (plan section 4; TD-41 (a); AJ-2, AJ-11): the composite foreign keys of the request tables, separate from
# `0003` as `0002` is from `0001`.
#
# Every one is NOT DEFERRABLE and `MATCH SIMPLE` by design: a NULL column means "not linked" (an adjustment's
# `linked_entry_id` for a manual credit or debit) or "not applied yet" (`applied_entry_id` while pending), and
# the key is then not checked. They point at the 4.4a unique keys `ledger_entry_owner_key`,
# `ledger_entry_owner_amount_key` and `ledger_entry_abs_key`.
#
# * adjreq_linked_fk: an ADJUSTMENT's linked entry belongs to the same participant.
# * adjreq_applied_fk / revreq_applied_fk: the entry a request applied belongs to the same participant and carries
#   the request's amount.
# * revreq_target_fk: a reversal request's target belongs to the same participant.
# * revreq_magnitude_fk: a reversal request's amount equals the absolute balance effect of its target (M-5).
#
# What the database does not prove, and `ledger_verify` and the service do (AJ-20): that a reversal's applied
# entry links its target, and that an adjustment's applied entry has the matching type and source.

from django.db import migrations

FORWARD = [
    """
    ALTER TABLE ledger_adjustmentrequest
        ADD CONSTRAINT ledger_adjreq_linked_fk FOREIGN KEY (linked_entry_id, participant_id)
            REFERENCES ledger_ledgerentry (id, participant_id),
        ADD CONSTRAINT ledger_adjreq_applied_fk FOREIGN KEY (applied_entry_id, participant_id, amount)
            REFERENCES ledger_ledgerentry (id, participant_id, amount)
    """,
    """
    ALTER TABLE ledger_reversalrequest
        ADD CONSTRAINT ledger_revreq_target_fk FOREIGN KEY (target_entry_id, participant_id)
            REFERENCES ledger_ledgerentry (id, participant_id),
        ADD CONSTRAINT ledger_revreq_magnitude_fk FOREIGN KEY (target_entry_id, amount)
            REFERENCES ledger_ledgerentry (id, abs_effect),
        ADD CONSTRAINT ledger_revreq_applied_fk FOREIGN KEY (applied_entry_id, participant_id, amount)
            REFERENCES ledger_ledgerentry (id, participant_id, amount)
    """,
]
REVERSE = [
    "ALTER TABLE ledger_reversalrequest DROP CONSTRAINT ledger_revreq_applied_fk, "
    "DROP CONSTRAINT ledger_revreq_magnitude_fk, DROP CONSTRAINT ledger_revreq_target_fk",
    "ALTER TABLE ledger_adjustmentrequest DROP CONSTRAINT ledger_adjreq_applied_fk, "
    "DROP CONSTRAINT ledger_adjreq_linked_fk",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42 (as ledger.0002): unapplying the composite keys of request tables that hold rows would leave them
    without the proof that each request's entries are the participant's own. Both tables are locked first, so
    no request slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    tables = ("ledger_adjustmentrequest", "ledger_reversalrequest")
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(tables) + " IN SHARE MODE")
        for table in tables:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply ledger.0004: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [("ledger", "0003_corrections")]

    operations = [
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        # Last, so it runs first in reverse.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
