# 4.12a (docs/phase-4/4.12-REDEMPTION-CP0-PLAN.md section 4; TD-41 (a)): the composite foreign keys of the
# redemption tables.
#
# Every one is NOT DEFERRABLE and `MATCH SIMPLE` by design: a NULL column means "not resolved yet" (a ledger
# entry of a pending redemption) or "shared stock" (no allocation), and the key is then not checked. They are
# added after the tables exist and after the unique constraints they point at (0001), never by a parametrised
# default (4.7a L-4).
#
# * allocation_scope_fk: an allocation's `item_scope` equals its item's `stock_scope`; the cascade carries a
#   scope change to the allocations (whose counters must still be zero, by the guard trigger).
# * assignment_fk: the redemption's stall is assigned the redemption's item, through its allocation.
# * hold_entry_fk, debit_fk, settlement_fk, return_fk: each ledger entry is this participant's, at this price.
# * hold_row_fk: the hold row is the one that belongs to the hold entry.
# * movement_scope_fk, movement_allocation_fk, movement_redemption_fk: a movement carries its item's scope, an
#   assigned (item, stall) pair, and a redemption of the same item. The scope key is ON UPDATE NO ACTION
#   (adoption L-3): it refuses a scope change once any movement exists, as the guard trigger does.

from django.db import migrations

FORWARD = [
    """
    ALTER TABLE redemption_allocation
        ADD CONSTRAINT redemption_allocation_scope_fk FOREIGN KEY (item_id, item_scope)
            REFERENCES redemption_inventoryitem (id, stock_scope) ON UPDATE CASCADE
    """,
    """
    ALTER TABLE redemption_redemption
        ADD CONSTRAINT redemption_assignment_fk FOREIGN KEY (allocation_id, item_id, vendor_id)
            REFERENCES redemption_allocation (id, item_id, vendor_id),
        ADD CONSTRAINT redemption_hold_entry_fk FOREIGN KEY (hold_entry_id, participant_id, price_coins)
            REFERENCES ledger_ledgerentry (id, participant_id, amount),
        ADD CONSTRAINT redemption_debit_fk FOREIGN KEY (debit_entry_id, participant_id, price_coins)
            REFERENCES ledger_ledgerentry (id, participant_id, amount),
        ADD CONSTRAINT redemption_settlement_fk FOREIGN KEY (settlement_entry_id, participant_id, price_coins)
            REFERENCES ledger_ledgerentry (id, participant_id, amount),
        ADD CONSTRAINT redemption_return_fk FOREIGN KEY (return_entry_id, participant_id, price_coins)
            REFERENCES ledger_ledgerentry (id, participant_id, amount),
        ADD CONSTRAINT redemption_hold_row_fk FOREIGN KEY (hold_entry_id)
            REFERENCES ledger_hold (hold_entry_id)
    """,
    """
    ALTER TABLE redemption_stockmovement
        ADD CONSTRAINT redemption_movement_scope_fk FOREIGN KEY (item_id, item_scope)
            REFERENCES redemption_inventoryitem (id, stock_scope),
        ADD CONSTRAINT redemption_movement_allocation_fk FOREIGN KEY (allocation_id, item_id, vendor_id)
            REFERENCES redemption_allocation (id, item_id, vendor_id),
        ADD CONSTRAINT redemption_movement_redemption_fk FOREIGN KEY (redemption_id, item_id)
            REFERENCES redemption_redemption (id, item_id)
    """,
]
REVERSE = [
    "ALTER TABLE redemption_stockmovement DROP CONSTRAINT redemption_movement_redemption_fk, "
    "DROP CONSTRAINT redemption_movement_allocation_fk, DROP CONSTRAINT redemption_movement_scope_fk",
    "ALTER TABLE redemption_redemption DROP CONSTRAINT redemption_hold_row_fk, "
    "DROP CONSTRAINT redemption_return_fk, DROP CONSTRAINT redemption_settlement_fk, "
    "DROP CONSTRAINT redemption_debit_fk, DROP CONSTRAINT redemption_hold_entry_fk, "
    "DROP CONSTRAINT redemption_assignment_fk",
    "ALTER TABLE redemption_allocation DROP CONSTRAINT redemption_allocation_scope_fk",
]
GUARDED_TABLES = ("redemption_allocation", "redemption_redemption", "redemption_stockmovement")


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42: unapplying the composite keys of a database that holds allocations, redemptions or stock
    movements would leave them without their assignment, scope and ledger keys. The tables are locked first, so
    nothing slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(GUARDED_TABLES) + " IN SHARE MODE")
        for table in GUARDED_TABLES:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply redemption.0002: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [("redemption", "0001_initial")]

    operations = [
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        # Last, so it runs first in reverse.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
