# ED-C32 (owner, 17 December): the daily challenge's go-live marker. Additive and nullable: no row is
# rewritten, and unset means no challenge is issued. The reverse refuses while a marker is set (TD-42).

import datetime

from django.db import migrations, models


def refuse_reverse_while_set(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM festival_platformsettings WHERE challenges_live_since IS NOT NULL)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply festival.0018: the go-live marker is set (TD-42).")


class Migration(migrations.Migration):
    dependencies = [("festival", "0015_challenge_settings")]

    operations = [
        migrations.AddField(
            model_name="platformsettings",
            name="challenges_live_since",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="platformsettings",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("challenges_live_since__isnull", True),
                    models.Q(
                        ("challenges_live_since__gte", datetime.datetime(2000, 1, 1, 0, 0, tzinfo=datetime.UTC)),
                        ("challenges_live_since__lt", datetime.datetime(2100, 1, 1, 0, 0, tzinfo=datetime.UTC)),
                    ),
                    _connector="OR",
                ),
                name="festival_ps_challenges_live_range",
            ),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_set),
    ]
