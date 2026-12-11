# 4.7b1 AN-15, AN-10 (docs/phase-4/4.7b1-ANNOUNCEMENTS-CP0-PLAN.md section 4): the participant's email
# preferences (one row per account; no row means "receive", B-3), and the partial unique index that makes
# "one announcement email per recipient per dispatch" a database fact.
#
#   CREATE UNIQUE INDEX notif_email_announcement_once ON notifications_emaillog (correlation_id, account_id)
#     WHERE template = 'announcement';
#
# The reverse refuses while any preference row or any announcement email row exists (TD-42), after locking
# both tables.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models


def refuse_reverse_while_in_use(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE notifications_notificationpreference, notifications_emaillog IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM notifications_notificationpreference) "
            "OR EXISTS (SELECT 1 FROM notifications_emaillog WHERE template = 'announcement')"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply notifications.0003: preferences or announcement emails exist (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0005_account_campus_other'),
        ('notifications', '0002_email_templates'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='NotificationPreference',
            fields=[
                ('account', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, primary_key=True, related_name='+', serialize=False, to=settings.AUTH_USER_MODEL)),
                ('announcement_email', models.BooleanField()),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
        ),
        migrations.AddConstraint(
            model_name='emaillog',
            constraint=models.UniqueConstraint(condition=models.Q(('template', 'announcement')), fields=('correlation_id', 'account'), name='notif_email_announcement_once'),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_in_use),
    ]
