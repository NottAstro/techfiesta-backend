# 4.4a (plan section 4; LG-4, LG-5, LG-6, TD-41 (a); review M-5): the composite foreign keys of the ledger.
#
# Every one is NOT DEFERRABLE and `MATCH SIMPLE` by design: a NULL column means "the first entry" (seq 1), "an
# unresolved hold", "no reversal" or "an empty balance", and the key is then not checked. They are added after
# the tables exist and after the unique constraints they point at (0001), never by a parametrised default
# (4.7a L-4).
#
# * chain_fk: an entry's predecessor `(participant, prev_seq, prev_balance_after, prev_held_after)` must exist
#   with exactly those values, so the history is gap-free and unforked.
# * linked_fk: a linked entry belongs to the same participant.
# * reverses_fk (M-5): a reversal's `amount` equals the absolute balance effect of the entry it reverses.
# * hold_entry_fk / hold_resolution_fk: a hold's hold entry and resolution entry belong to the same participant
#   and carry the hold's amount.
# * balance_head_fk: the balance row equals the ledger state after its head entry.

from django.db import migrations

FORWARD = [
    """
    ALTER TABLE ledger_ledgerentry
        ADD CONSTRAINT ledger_entry_chain_fk FOREIGN KEY (participant_id, prev_seq, prev_balance_after, prev_held_after)
            REFERENCES ledger_ledgerentry (participant_id, seq, balance_after, held_after),
        ADD CONSTRAINT ledger_entry_linked_fk FOREIGN KEY (linked_entry_id, participant_id)
            REFERENCES ledger_ledgerentry (id, participant_id),
        ADD CONSTRAINT ledger_entry_reverses_fk FOREIGN KEY (reverses_id, amount)
            REFERENCES ledger_ledgerentry (id, abs_effect)
    """,
    """
    ALTER TABLE ledger_hold
        ADD CONSTRAINT ledger_hold_entry_fk FOREIGN KEY (hold_entry_id, participant_id, amount)
            REFERENCES ledger_ledgerentry (id, participant_id, amount),
        ADD CONSTRAINT ledger_hold_resolution_fk FOREIGN KEY (resolution_entry_id, participant_id, amount)
            REFERENCES ledger_ledgerentry (id, participant_id, amount)
    """,
    """
    ALTER TABLE ledger_balance
        ADD CONSTRAINT ledger_balance_head_fk FOREIGN KEY (participant_id, last_seq, balance, held)
            REFERENCES ledger_ledgerentry (participant_id, seq, balance_after, held_after)
    """,
]
REVERSE = [
    "ALTER TABLE ledger_balance DROP CONSTRAINT ledger_balance_head_fk",
    "ALTER TABLE ledger_hold DROP CONSTRAINT ledger_hold_resolution_fk, DROP CONSTRAINT ledger_hold_entry_fk",
    "ALTER TABLE ledger_ledgerentry DROP CONSTRAINT ledger_entry_reverses_fk, "
    "DROP CONSTRAINT ledger_entry_linked_fk, DROP CONSTRAINT ledger_entry_chain_fk",
]


def refuse_reverse_while_entries_exist(apps, schema_editor):
    """TD-42 (review L-5): unapplying the composite keys of a ledger that holds entries would leave it without
    its chain, head and reversal keys. The table is locked first, so no posting slips in between the check and
    the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE ledger_ledgerentry IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM ledger_ledgerentry)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply ledger.0002: ledger_ledgerentry holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [("ledger", "0001_initial")]

    operations = [
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        # Last, so it runs first in reverse.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_entries_exist),
    ]
