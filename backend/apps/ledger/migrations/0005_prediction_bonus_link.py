# 4.10 (docs/phase-4/4.10-PREDICTIONS-CP0-PLAN.md section 3, PR-14; review L-5; FR-PRD-16, AT-PRD-07): a
# PREDICTION_BONUS is linked to the PREDICTION_HOLD it follows.
#
# * `ledger_entry_linked_shape` (frozen text in 0001) is replaced by the same CHECK with PREDICTION_BONUS added
#   to the link-required types. The new one is added NOT VALID (a brief lock, no scan) and then VALIDATEd (a scan
#   that blocks no write), as the review asks. The table is append-only for every role, and no PREDICTION_BONUS
#   row exists anywhere before this slice (the type was never postable with a link), so validation succeeds.
# * `ledger_entry_one_bonus`: at most one bonus per linked hold entry (4.10 settles one bonus per participant
#   and market, linked to that participant's first winning hold).
# * Both are declared in the model's Meta (the state operations below); the database text is SQL, as in 0001.
#
# Reverse: it refuses while a PREDICTION_BONUS row exists (TD-42) after locking the table, then drops the
# index and restores the 0001 text of the CHECK (also NOT VALID, then VALIDATEd).

from django.db import migrations, models

NEW_CHECK = (
    "(type IN ('PREDICTION_BONUS', 'PREDICTION_LOSS', 'REDEMPTION_DEBIT', 'PREDICTION_RETURN', "
    "'REDEMPTION_RETURN', 'TOPUP_REVERSAL', 'REVERSAL', 'ADJUSTMENT')) = (linked_entry_id IS NOT NULL) "
    "AND (linked_entry_id IS NULL OR linked_entry_id <> id)"
)
OLD_CHECK = (
    "(type IN ('PREDICTION_LOSS', 'REDEMPTION_DEBIT', 'PREDICTION_RETURN', 'REDEMPTION_RETURN', "
    "'TOPUP_REVERSAL', 'REVERSAL', 'ADJUSTMENT')) = (linked_entry_id IS NOT NULL) "
    "AND (linked_entry_id IS NULL OR linked_entry_id <> id)"
)

FORWARD = [
    "ALTER TABLE ledger_ledgerentry DROP CONSTRAINT ledger_entry_linked_shape",
    f"ALTER TABLE ledger_ledgerentry ADD CONSTRAINT ledger_entry_linked_shape CHECK ({NEW_CHECK}) NOT VALID",
    "ALTER TABLE ledger_ledgerentry VALIDATE CONSTRAINT ledger_entry_linked_shape",
    "CREATE UNIQUE INDEX ledger_entry_one_bonus ON ledger_ledgerentry (linked_entry_id) "
    "WHERE type = 'PREDICTION_BONUS'",
]
REVERSE = [
    "DROP INDEX ledger_entry_one_bonus",
    "ALTER TABLE ledger_ledgerentry DROP CONSTRAINT ledger_entry_linked_shape",
    f"ALTER TABLE ledger_ledgerentry ADD CONSTRAINT ledger_entry_linked_shape CHECK ({OLD_CHECK}) NOT VALID",
    "ALTER TABLE ledger_ledgerentry VALIDATE CONSTRAINT ledger_entry_linked_shape",
]

_LINKED = [
    "ADJUSTMENT",
    "PREDICTION_BONUS",
    "PREDICTION_LOSS",
    "PREDICTION_RETURN",
    "REDEMPTION_DEBIT",
    "REDEMPTION_RETURN",
    "REVERSAL",
    "TOPUP_REVERSAL",
]


def refuse_reverse_while_a_bonus_exists(apps, schema_editor):
    """TD-42: without the link-required CHECK a bonus row could not be told from a plain credit, so the
    reverse is refused while one exists. The table is locked first, so none slips in before the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE ledger_ledgerentry IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM ledger_ledgerentry WHERE type = 'PREDICTION_BONUS')")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply ledger.0005: a PREDICTION_BONUS entry exists (TD-42).")


class Migration(migrations.Migration):

    dependencies = [("ledger", "0004_correction_keys")]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)],
            state_operations=[
                migrations.AddConstraint(
                    model_name="ledgerentry",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(("type", "PREDICTION_BONUS")),
                        fields=("linked_entry",),
                        name="ledger_entry_one_bonus",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="ledgerentry",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                models.Q(("linked_entry__isnull", False), ("type__in", _LINKED)),
                                models.Q(
                                    models.Q(("type__in", _LINKED), _negated=True),
                                    ("linked_entry__isnull", True),
                                ),
                                _connector="OR",
                            ),
                            models.Q(
                                ("linked_entry__isnull", True),
                                models.Q(("linked_entry", models.F("id")), _negated=True),
                                _connector="OR",
                            ),
                        ),
                        name="ledger_entry_linked_shape",
                    ),
                ),
            ],
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_a_bonus_exists),
    ]
