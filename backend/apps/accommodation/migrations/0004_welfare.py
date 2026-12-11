# 4.13a (ED-33, owner ACC-2, 11 December 16:44): the welfare declaration of an occupant.
#
# A separate, purgeable table: never append-only (no REVOKE, no DELETE trigger), because the retention job
# deletes its rows after the Admin-set retention period. All four parts are required (CHECKs below): medical
# and accessibility are NONE or DECLARED with a description of 1 to 500 characters when DECLARED (and none
# when NONE), the emergency contact has a name (2 to 100), a relationship (1 to 50) and an Indian mobile.
# That the contact differs from the occupant's own mobile is a service rule (the mobile lives on the account).
# The reverse refuses while any row exists (TD-42).

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

CHECKS = [
    "ALTER TABLE accommodation_occupantwelfare "
    "ADD CONSTRAINT accommodation_welfare_medical CHECK ((medical_status = 'NONE' AND medical_description IS NULL) "
    "OR (medical_status = 'DECLARED' AND medical_description IS NOT NULL "
    "AND char_length(btrim(medical_description)) BETWEEN 1 AND 500)), "
    "ADD CONSTRAINT accommodation_welfare_access CHECK ((accessibility_status = 'NONE' "
    "AND accessibility_description IS NULL) OR (accessibility_status = 'DECLARED' "
    "AND accessibility_description IS NOT NULL "
    "AND char_length(btrim(accessibility_description)) BETWEEN 1 AND 500)), "
    "ADD CONSTRAINT accommodation_welfare_contact CHECK (char_length(btrim(contact_name)) BETWEEN 2 AND 100 "
    "AND char_length(btrim(contact_relationship)) BETWEEN 1 AND 50 AND contact_phone ~ '^[6-9][0-9]{9}$' "
    "AND notice_version >= 1)",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE accommodation_occupantwelfare IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM accommodation_occupantwelfare)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply accommodation.0004: welfare rows exist (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ('accommodation', '0003_composite_keys'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='OccupantWelfare',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('medical_status', models.CharField(max_length=8)),
                ('medical_description', models.TextField(null=True)),
                ('accessibility_status', models.CharField(max_length=8)),
                ('accessibility_description', models.TextField(null=True)),
                ('contact_name', models.CharField(max_length=100)),
                ('contact_relationship', models.CharField(max_length=50)),
                ('contact_phone', models.CharField(max_length=10)),
                ('notice_version', models.SmallIntegerField()),
                ('attested_at', models.DateTimeField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('attested_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('entered_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('occupant', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='welfare', to='accommodation.occupant')),
            ],
            options={
                'db_table': 'accommodation_occupantwelfare',
            },
        ),
        migrations.RunSQL(CHECKS, reverse_sql=migrations.RunSQL.noop),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
