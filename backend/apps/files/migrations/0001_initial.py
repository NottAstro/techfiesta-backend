# 4.8b CP-1 (docs/phase-4/4.8a-c-SIDEQUEST-CP0-PLAN.md B.2; TB-11, SB-1): `StoredFile`, the record of one private
# file. Append-only except `deleted_at` (a purge, 4.15b), which may be set once: a trigger refuses every other
# update and every delete or truncate, for every role. The unique `(id, sha256)` key is the target of
# `sidequest.ResultFile`'s composite foreign key. The reverse refuses while any row exists (TD-42), and runs
# first because that operation is last.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models


GUARD = """
CREATE FUNCTION files_storedfile_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION 'stored files are never deleted or truncated: % refused', TG_OP
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id <> OLD.id OR NEW.ref <> OLD.ref OR NEW.purpose <> OLD.purpose
       OR NEW.storage_name <> OLD.storage_name OR NEW.detected_type <> OLD.detected_type
       OR NEW.size_bytes <> OLD.size_bytes OR NEW.sha256 <> OLD.sha256
       OR NEW.owner_account_id <> OLD.owner_account_id OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'a stored file keeps every column but deleted_at' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.deleted_at IS NOT NULL AND NEW.deleted_at IS DISTINCT FROM OLD.deleted_at THEN
        RAISE EXCEPTION 'deleted_at is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""
ROW_TRIGGER = """
CREATE TRIGGER files_storedfile_guard BEFORE UPDATE OR DELETE ON files_storedfile
    FOR EACH ROW EXECUTE FUNCTION files_storedfile_guard()
"""
TRUNCATE_TRIGGER = """
CREATE TRIGGER files_storedfile_no_truncate BEFORE TRUNCATE ON files_storedfile
    FOR EACH STATEMENT EXECUTE FUNCTION files_storedfile_guard()
"""
TRIGGERS_REVERSE = [
    "DROP TRIGGER files_storedfile_no_truncate ON files_storedfile",
    "DROP TRIGGER files_storedfile_guard ON files_storedfile",
    "DROP FUNCTION files_storedfile_guard()",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE files_storedfile IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM files_storedfile)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply files.0001: files_storedfile holds rows.")


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='StoredFile',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('purpose', models.CharField(choices=[('SQ_RESULT', 'SideQuest result file'), ('SQ_EVIDENCE', 'SideQuest evidence')], max_length=24)),
                ('storage_name', models.CharField(max_length=120)),
                ('detected_type', models.CharField(max_length=16)),
                ('size_bytes', models.BigIntegerField()),
                ('sha256', models.CharField(max_length=64)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('deleted_at', models.DateTimeField(blank=True, null=True)),
                ('owner_account', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'indexes': [models.Index(fields=['owner_account'], name='files_storedfile_owner_idx')],
                'constraints': [models.UniqueConstraint(fields=('ref',), name='files_storedfile_ref_key'), models.UniqueConstraint(fields=('storage_name',), name='files_storedfile_name_key'), models.UniqueConstraint(fields=('id', 'sha256'), name='files_storedfile_id_sha_key'), models.CheckConstraint(condition=models.Q(('size_bytes__gt', 0)), name='files_storedfile_size'), models.CheckConstraint(condition=models.Q(('sha256__regex', '^[0-9a-f]{64}$')), name='files_storedfile_sha'), models.CheckConstraint(condition=models.Q(('purpose__in', ['SQ_RESULT', 'SQ_EVIDENCE'])), name='files_storedfile_purpose')],
            },
        ),
        migrations.RunSQL([GUARD, ROW_TRIGGER, TRUNCATE_TRIGGER], reverse_sql=TRIGGERS_REVERSE),
        # LAST, so it runs first in reverse (TD-42): nothing on the way forward, the refusal on the way back.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
