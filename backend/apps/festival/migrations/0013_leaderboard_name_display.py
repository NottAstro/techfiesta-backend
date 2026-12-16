# 4.8d LB-C1 (FR-SQ-61b): `leaderboard_name_display` on `PlatformSettings` ('NONE' or 'FIRST_NAME_INITIAL',
# default 'NONE'). Kept outside `SETTING_FIELDS` (following `COIN_SETTING_FIELDS`), so `festival_ps_values_positive`
# stays over the 36 integer settings. Reverse refuses if the column differs from `'NONE'` (TD-42).

from django.db import migrations, models

DEFAULT_DISPLAY = "NONE"


def refuse_reverse_while_changed(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM festival_platformsettings WHERE leaderboard_name_display IS DISTINCT FROM %s)",
            [DEFAULT_DISPLAY],
        )
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply festival.0013: leaderboard_name_display differs from its default (TD-42)."
            )


class Migration(migrations.Migration):

    dependencies = [
        ("festival", "0012_team_settings"),
    ]

    operations = [
        migrations.AddField(
            model_name="platformsettings",
            name="leaderboard_name_display",
            field=models.CharField(
                choices=[("NONE", "None (Participant)"), ("FIRST_NAME_INITIAL", "First name and last initial")],
                db_default="NONE",
                default="NONE",
                max_length=24,
            ),
        ),
        migrations.AddConstraint(
            model_name="platformsettings",
            constraint=models.CheckConstraint(
                condition=models.Q(("leaderboard_name_display__in", ["NONE", "FIRST_NAME_INITIAL"])),
                name="festival_ps_leaderboard_name_display",
            ),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_changed),
    ]
