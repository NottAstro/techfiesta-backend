# 4.13a security review M-4: the free-text note of a welfare read, lookup or disclosure moves out of the
# append-only audit log into this purgeable table, keyed by the audit row's `audit_id`. A note can carry health
# details; the audit row keeps ids and the purpose only. Purged with the welfare retention (no REVOKE, no DELETE
# trigger). The reverse refuses while any note exists (TD-42).

import django.db.models.functions.datetime
from django.db import migrations, models


def refuse_reverse_while_notes_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE accommodation_welfareaccessnote IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM accommodation_welfareaccessnote)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply accommodation.0006: access notes exist (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ('accommodation', '0005_requests_gate'),
    ]

    operations = [
        migrations.CreateModel(
            name='WelfareAccessNote',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('audit_id', models.UUIDField(unique=True)),
                ('note', models.CharField(max_length=120)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'accommodation_welfareaccessnote',
            },
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_notes_exist),
    ]
