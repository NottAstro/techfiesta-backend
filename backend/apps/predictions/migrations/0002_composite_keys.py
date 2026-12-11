# 4.10 (plan section 3; TD-41 (a)): the composite foreign keys of the predictions tables, separate from `0001`
# as `ledger.0002` is from `ledger.0001`.
#
# Every one is NOT DEFERRABLE and `MATCH SIMPLE` by design: a NULL column means "not declared" (a market's
# winning outcome), "not resolved" or "no bonus" (a stake's resolution and bonus entries), and the key is then
# not checked.
#
# * predictions_market_winner_fk: the winning outcome belongs to the market.
# * predictions_stake_outcome_fk: the stake's outcome belongs to its market and the stake's rate snapshot IS the
#   outcome's rate (FR-PRD-4: it also freezes the rate once a stake exists).
# * predictions_stake_basis_fk: the stake's `basis_version` IS the market's (FR-PRD-16); a market whose basis is
#   bumped while a stake exists is refused.
# * predictions_stake_mode_fk: the copied `multiple_outcomes` IS the market's (FR-PRD-12's exclusion reads it).
# * predictions_stake_hold_fk / _hold_row_fk: the stake's hold entry belongs to the participant, has the stake's
#   amount, and has a hold row.
# * predictions_stake_resolution_fk / _bonus_fk: the resolution and bonus entries belong to the participant and
#   carry the stake's amount, and the bonus's (the participant's total bonus on the market).
#
# What the database does not prove, and `predictions_verify` does: that a resolution entry is a LOSS or RETURN
# linked to the stake's hold and a bonus entry a BONUS; that a stake is WON exactly when its outcome won and LOST
# otherwise; that a VOIDED market's stakes are all RETURNED; that the bonus is the rounded-up total.

from django.db import migrations

FORWARD = [
    """
    ALTER TABLE predictions_market
        ADD CONSTRAINT predictions_market_winner_fk FOREIGN KEY (id, winning_outcome_id)
            REFERENCES predictions_outcome (market_id, id)
    """,
    """
    ALTER TABLE predictions_stake
        ADD CONSTRAINT predictions_stake_outcome_fk FOREIGN KEY (market_id, outcome_id, bonus_rate_x100)
            REFERENCES predictions_outcome (market_id, id, bonus_rate_x100),
        ADD CONSTRAINT predictions_stake_basis_fk FOREIGN KEY (market_id, basis_version)
            REFERENCES predictions_market (id, basis_version),
        ADD CONSTRAINT predictions_stake_mode_fk FOREIGN KEY (market_id, multiple_outcomes)
            REFERENCES predictions_market (id, multiple_outcomes),
        ADD CONSTRAINT predictions_stake_hold_fk FOREIGN KEY (hold_entry_id, participant_id, amount)
            REFERENCES ledger_ledgerentry (id, participant_id, amount),
        ADD CONSTRAINT predictions_stake_hold_row_fk FOREIGN KEY (hold_entry_id)
            REFERENCES ledger_hold (hold_entry_id),
        ADD CONSTRAINT predictions_stake_resolution_fk FOREIGN KEY (resolution_entry_id, participant_id, amount)
            REFERENCES ledger_ledgerentry (id, participant_id, amount),
        ADD CONSTRAINT predictions_stake_bonus_fk FOREIGN KEY (bonus_entry_id, participant_id, bonus_amount)
            REFERENCES ledger_ledgerentry (id, participant_id, amount)
    """,
]
REVERSE = [
    "ALTER TABLE predictions_stake DROP CONSTRAINT predictions_stake_bonus_fk, "
    "DROP CONSTRAINT predictions_stake_resolution_fk, DROP CONSTRAINT predictions_stake_hold_row_fk, "
    "DROP CONSTRAINT predictions_stake_hold_fk, DROP CONSTRAINT predictions_stake_mode_fk, "
    "DROP CONSTRAINT predictions_stake_basis_fk, DROP CONSTRAINT predictions_stake_outcome_fk",
    "ALTER TABLE predictions_market DROP CONSTRAINT predictions_market_winner_fk",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42 (as ledger.0004): unapplying the composite keys of tables that hold rows would leave them without
    the proof that each stake's entries and terms are its own. The tables are locked first."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    tables = ("predictions_market", "predictions_outcome", "predictions_stake")
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(tables) + " IN SHARE MODE")
        for table in tables:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply predictions.0002: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [("predictions", "0001_initial")]

    operations = [
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        # Last, so it runs first in reverse.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
