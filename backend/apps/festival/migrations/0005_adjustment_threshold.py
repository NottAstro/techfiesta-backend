# 4.4b AJ-15 (docs/phase-4/4.4b-ADJUSTMENTS-CP0-PLAN.md section 4; SD-114 (3)): the manual-adjustment approval
# threshold. Additive and reversible. The column is nullable (null = unset = every Coin Manager adjustment waits
# for an Admin); nothing is seeded, there is no db_default, and no history row is rewritten (a snapshot taken
# before this migration lacks the key and reads as null). The range CHECK is NULL-safe: a null passes by its
# own branch, never by evaluating to NULL.
#
#   ALTER TABLE festival_platformsettings ADD COLUMN manual_adjustment_approval_threshold bigint NULL;
#   ALTER TABLE festival_platformsettings ADD CONSTRAINT festival_ps_adjust_threshold_range CHECK (
#     manual_adjustment_approval_threshold IS NULL
#     OR (manual_adjustment_approval_threshold >= 0 AND manual_adjustment_approval_threshold <= 1000000000));

from django.db import migrations, models

REQUEST_TABLES = ("ledger_adjustmentrequest", "ledger_reversalrequest")


def refuse_reverse_while_in_use(apps, schema_editor):
    """TD-42 style (4.4b review L-5): unapplying drops the column, which would silently lose a threshold an
    Admin set and the settings the requests were judged against. It refuses while the threshold is set or any
    adjustment or reversal request exists. The request tables belong to `ledger`, which does not depend on
    this migration, so each is checked only if it exists. The tables are locked first, so nothing slips in
    between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM festival_platformsettings "
            "WHERE manual_adjustment_approval_threshold IS NOT NULL)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply festival.0005: the manual-adjustment approval threshold is set (TD-42)."
            )
        for table in REQUEST_TABLES:
            cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
            if not cursor.fetchone()[0]:
                continue
            cursor.execute(f"LOCK TABLE {table} IN SHARE MODE")
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply festival.0005: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0004_coin_settings'),
    ]

    operations = [
        migrations.AddField(
            model_name='platformsettings',
            name='manual_adjustment_approval_threshold',
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('manual_adjustment_approval_threshold__isnull', True), models.Q(('manual_adjustment_approval_threshold__gte', 0), ('manual_adjustment_approval_threshold__lte', 1000000000)), _connector='OR'), name='festival_ps_adjust_threshold_range'),
        ),
        # Last, so it runs first in reverse (TD-42, review L-5).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_in_use),
    ]
