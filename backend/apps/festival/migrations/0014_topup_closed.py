# 4.11b2 (FR-TOP-6c): `topup_closed` on `PlatformSettings`, the Admin's manual close of top-ups (default false).
# Additive. Reverse refuses while top-ups are closed, so unapplying cannot reopen sales by itself (TD-42).
#
#   ALTER TABLE festival_platformsettings ADD COLUMN topup_closed boolean DEFAULT false NOT NULL;

from django.db import migrations, models


def refuse_reverse_while_closed(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM festival_platformsettings WHERE topup_closed)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply festival.0014: top-ups are closed (TD-42).")


class Migration(migrations.Migration):
    dependencies = [("festival", "0013_leaderboard_name_display")]

    operations = [
        migrations.AddField(
            model_name="platformsettings",
            name="topup_closed",
            field=models.BooleanField(db_default=False, default=False),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_closed),
    ]
