# 4.11b2 (FR-TOP-6b): the stock-aware top-up guard's margin on `PlatformSettings`. Additive and reversible.
# Nullable, no default: null is "off" (nothing is seeded; ED-C23 sets no value). Reverse refuses while a margin is
# set, so unapplying cannot switch the guard off by itself (TD-42).
#
# Numbered 0017 because an unmerged branch holds festival 0016; the dependency is re-pointed at the merge.
#
#   ALTER TABLE festival_platformsettings ADD COLUMN topup_stock_guard_margin_coins bigint NULL;
#   ALTER TABLE festival_platformsettings ADD CONSTRAINT festival_ps_stock_guard_range CHECK (
#     topup_stock_guard_margin_coins IS NULL
#     OR (topup_stock_guard_margin_coins >= 0 AND topup_stock_guard_margin_coins <= 1000000000));

from django.db import migrations, models


def refuse_reverse_while_set(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM festival_platformsettings "
            "WHERE topup_stock_guard_margin_coins IS NOT NULL)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply festival.0017: the top-up stock guard is set (TD-42).")


class Migration(migrations.Migration):
    dependencies = [("festival", "0016_personal_data_retention")]

    operations = [
        migrations.AddField(
            model_name="platformsettings",
            name="topup_stock_guard_margin_coins",
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="platformsettings",
            constraint=models.CheckConstraint(
                condition=models.Q(("topup_stock_guard_margin_coins__isnull", True))
                | models.Q(
                    ("topup_stock_guard_margin_coins__gte", 0),
                    ("topup_stock_guard_margin_coins__lte", 1000000000),
                ),
                name="festival_ps_stock_guard_range",
            ),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_set),
    ]
