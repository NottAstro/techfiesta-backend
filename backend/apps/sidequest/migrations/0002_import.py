# 4.8b CP-1 (plan `docs/phase-4/4.8a-c-SIDEQUEST-CP0-PLAN.md` B.2; FR-SQ-30c, 33, 52; SB-1 to SB-3, SB-5):
# the result import tables and the attempt's result columns.
#
# * `ResultFile` is append-only (a trigger for every role, and the runtime role loses UPDATE, DELETE and
#   TRUNCATE in this migration's own transaction, SD-14). `ResultRow` is append-only except the one-time bind
#   (`attempt`, `bound_by`, `bound_at`, `bind_reason`, and the outcome edge UNMATCHED -> REVIEW_REQUIRED): a
#   trigger. Triggers and functions carry `SET search_path = pg_catalog, public, pg_temp`.
# * Two composite foreign keys the ORM cannot express: `ResultFile (stored_file_id, sha256)` to
#   `StoredFile (id, sha256)` proves the copied hash is the real one (so `UNIQUE (session, sha256)` is a plain
#   key), and `Attempt (result_row_id, result_file_id)` to `ResultRow (id, result_file_id)` proves an attempt's
#   result row belongs to its result file.
# * The attempt guard function is REPLACED (`CREATE OR REPLACE`, with `search_path`): the 4.8a identity columns
#   stay frozen, a result is written once, and the edges added are STARTED or RESULT_PENDING to SUBMITTED,
#   UNDER_REVIEW or REJECTED (a result row is required, and the attempt had none). 4.8c replaces it again.
# * LAST, so it runs first in reverse (TD-42): the reverse refuses while any result file, row or attempt
#   result exists, then restores the 4.8a function and drops the guards.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models


ATTEMPT_GUARD_V2 = """
CREATE OR REPLACE FUNCTION sidequest_attempt_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.result_row_id IS NOT NULL OR NEW.result_file_id IS NOT NULL THEN
            RAISE EXCEPTION 'an attempt is created without a result' USING ERRCODE = 'restrict_violation';
        END IF;
        IF NEW.state = 'STARTED' OR (NEW.state = 'RESULT_PENDING' AND NEW.is_retrospective) THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'an attempt starts as STARTED (a retrospective one as RESULT_PENDING)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id <> OLD.id OR NEW.ref <> OLD.ref OR NEW.participant_id <> OLD.participant_id
       OR NEW.activity_id <> OLD.activity_id OR NEW.event_id <> OLD.event_id
       OR NEW.session_id IS DISTINCT FROM OLD.session_id OR NEW.checkin_id IS DISTINCT FROM OLD.checkin_id
       OR NEW.tier_id <> OLD.tier_id OR NEW.terminal_assigned_id <> OLD.terminal_assigned_id
       OR NEW.external_handle <> OLD.external_handle OR NEW.operator_id <> OLD.operator_id
       OR NEW.attempt_number_for_day <> OLD.attempt_number_for_day OR NEW.festival_day <> OLD.festival_day
       OR NEW.started_at <> OLD.started_at OR NEW.config_version_id <> OLD.config_version_id
       OR NEW.is_retrospective <> OLD.is_retrospective OR NEW.retro_reason <> OLD.retro_reason
       OR NEW.retro_recorded_at IS DISTINCT FROM OLD.retro_recorded_at THEN
        RAISE EXCEPTION 'an attempt keeps its identity columns' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.completed_at IS NOT NULL AND NEW.completed_at IS DISTINCT FROM OLD.completed_at THEN
        RAISE EXCEPTION 'completed_at is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.result_row_id IS NOT NULL AND (
           NEW.result_row_id IS DISTINCT FROM OLD.result_row_id
           OR NEW.result_file_id IS DISTINCT FROM OLD.result_file_id
           OR NEW.accuracy IS DISTINCT FROM OLD.accuracy
           OR NEW.time_taken_ms IS DISTINCT FROM OLD.time_taken_ms
           OR NEW.score IS DISTINCT FROM OLD.score OR NEW.speed IS DISTINCT FROM OLD.speed
           OR NEW.error_count IS DISTINCT FROM OLD.error_count
           OR NEW.external_result_id <> OLD.external_result_id
           OR NEW.terminal_reported <> OLD.terminal_reported
           OR NEW.submitted_at IS DISTINCT FROM OLD.submitted_at) THEN
        RAISE EXCEPTION 'an attempt keeps its first result' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state <> OLD.state AND NOT (
           (OLD.state = 'STARTED' AND NEW.state = 'RESULT_PENDING')
           OR (OLD.state IN ('STARTED', 'RESULT_PENDING')
               AND NEW.state IN ('SUBMITTED', 'UNDER_REVIEW', 'REJECTED')
               AND OLD.result_row_id IS NULL AND NEW.result_row_id IS NOT NULL)) THEN
        RAISE EXCEPTION 'attempt state edge % -> % is not allowed', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state = OLD.state AND OLD.state IN ('STARTED', 'RESULT_PENDING')
       AND OLD.result_row_id IS NULL AND NEW.result_row_id IS NOT NULL THEN
        RAISE EXCEPTION 'a result moves the attempt out of % (it stays only when flagged)', OLD.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

RESULT_ROW_GUARD = """
CREATE FUNCTION sidequest_resultrow_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION 'result rows are never deleted or truncated: % refused', TG_OP
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id <> OLD.id OR NEW.result_file_id <> OLD.result_file_id OR NEW.row_number <> OLD.row_number
       OR NEW.check_failed <> OLD.check_failed OR NEW.message <> OLD.message
       OR NEW.unique_user_id <> OLD.unique_user_id OR NEW.sap_id <> OLD.sap_id
       OR NEW.handle <> OLD.handle OR NEW.event_ref <> OLD.event_ref
       OR NEW.festival_day IS DISTINCT FROM OLD.festival_day
       OR NEW.attempt_number IS DISTINCT FROM OLD.attempt_number OR NEW.tier_code <> OLD.tier_code
       OR NEW.accuracy IS DISTINCT FROM OLD.accuracy OR NEW.time_taken_ms IS DISTINCT FROM OLD.time_taken_ms
       OR NEW.score IS DISTINCT FROM OLD.score OR NEW.speed IS DISTINCT FROM OLD.speed
       OR NEW.error_count IS DISTINCT FROM OLD.error_count
       OR NEW.external_result_id <> OLD.external_result_id OR NEW.terminal_code <> OLD.terminal_code THEN
        RAISE EXCEPTION 'a result row keeps its content' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.bound_at IS NOT NULL THEN
        RAISE EXCEPTION 'a result row is bound once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.outcome <> OLD.outcome AND NOT (OLD.outcome = 'UNMATCHED' AND NEW.outcome = 'REVIEW_REQUIRED'
                                           AND NEW.bound_at IS NOT NULL) THEN
        RAISE EXCEPTION 'result row outcome edge % -> % is not allowed', OLD.outcome, NEW.outcome
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.attempt_id IS NOT NULL AND NEW.attempt_id IS DISTINCT FROM OLD.attempt_id THEN
        RAISE EXCEPTION 'a result row keeps its attempt' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""
RESULT_ROW_TRIGGER = """
CREATE TRIGGER sidequest_resultrow_guard BEFORE UPDATE OR DELETE ON sidequest_resultrow
    FOR EACH ROW EXECUTE FUNCTION sidequest_resultrow_guard()
"""
RESULT_ROW_TRUNCATE = """
CREATE TRIGGER sidequest_resultrow_no_truncate BEFORE TRUNCATE ON sidequest_resultrow
    FOR EACH STATEMENT EXECUTE FUNCTION sidequest_resultrow_guard()
"""
RESULT_FILE_GUARD = """
CREATE FUNCTION sidequest_resultfile_refuse_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION 'result files are append-only: % refused (FR-SQ-33)', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""
RESULT_FILE_TRIGGER = """
CREATE TRIGGER sidequest_resultfile_append_only BEFORE UPDATE OR DELETE ON sidequest_resultfile
    FOR EACH ROW EXECUTE FUNCTION sidequest_resultfile_refuse_change()
"""
RESULT_FILE_TRUNCATE = """
CREATE TRIGGER sidequest_resultfile_no_truncate BEFORE TRUNCATE ON sidequest_resultfile
    FOR EACH STATEMENT EXECUTE FUNCTION sidequest_resultfile_refuse_change()
"""
COMPOSITE_FKS = [
    "ALTER TABLE sidequest_resultfile ADD CONSTRAINT sidequest_resultfile_stored_sha_fk "
    "FOREIGN KEY (stored_file_id, sha256) REFERENCES files_storedfile (id, sha256) "
    "DEFERRABLE INITIALLY DEFERRED",
    "ALTER TABLE sidequest_attempt ADD CONSTRAINT sidequest_attempt_row_file_fk "
    "FOREIGN KEY (result_row_id, result_file_id) REFERENCES sidequest_resultrow (id, result_file_id) "
    "DEFERRABLE INITIALLY DEFERRED",
]
COMPOSITE_FKS_REVERSE = [
    "ALTER TABLE sidequest_attempt DROP CONSTRAINT sidequest_attempt_row_file_fk",
    "ALTER TABLE sidequest_resultfile DROP CONSTRAINT sidequest_resultfile_stored_sha_fk",
]
TRIGGERS = [
    RESULT_FILE_GUARD,
    RESULT_FILE_TRIGGER,
    RESULT_FILE_TRUNCATE,
    RESULT_ROW_GUARD,
    RESULT_ROW_TRIGGER,
    RESULT_ROW_TRUNCATE,
    ATTEMPT_GUARD_V2,
]
TRIGGERS_REVERSE = [
    "DROP TRIGGER sidequest_resultrow_no_truncate ON sidequest_resultrow",
    "DROP TRIGGER sidequest_resultrow_guard ON sidequest_resultrow",
    "DROP FUNCTION sidequest_resultrow_guard()",
    "DROP TRIGGER sidequest_resultfile_no_truncate ON sidequest_resultfile",
    "DROP TRIGGER sidequest_resultfile_append_only ON sidequest_resultfile",
    "DROP FUNCTION sidequest_resultfile_refuse_change()",
]


def _previous_attempt_guard() -> str:
    """The 4.8a function (the `sidequest.0001` text), restored on reverse, with the search path."""
    import importlib

    first = importlib.import_module("apps.sidequest.migrations.0001_initial")
    return first.ATTEMPT_GUARD.replace(
        "CREATE FUNCTION sidequest_attempt_guard() RETURNS trigger\nLANGUAGE plpgsql AS",
        "CREATE OR REPLACE FUNCTION sidequest_attempt_guard() RETURNS trigger\n"
        "LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS",
    )


def restore_previous_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(_previous_attempt_guard())


def revoke_runtime_mutation(apps, schema_editor):
    """SD-14: the runtime role may only SELECT and INSERT result files."""
    from django.conf import settings as dj_settings
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
            table=sql.Identifier("sidequest_resultfile"), app=sql.Identifier(dj_settings.DB_RUNTIME_ROLE)
        )
        cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in ("sidequest_resultfile", "sidequest_resultrow"):
            cursor.execute(f"LOCK TABLE {table} IN SHARE MODE")
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply sidequest.0002: {table} holds rows.")
        cursor.execute("LOCK TABLE sidequest_attempt IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM sidequest_attempt WHERE result_row_id IS NOT NULL)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply sidequest.0002: an attempt holds a result.")


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0004_coin_reward_bound'),
        ('files', '0001_initial'),
        ('sidequest', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='attempt',
            name='accuracy',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True),
        ),
        migrations.AddField(
            model_name='attempt',
            name='error_count',
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='attempt',
            name='external_result_id',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.AddField(
            model_name='attempt',
            name='review_reason',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.AddField(
            model_name='attempt',
            name='review_reasons',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='attempt',
            name='score',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True),
        ),
        migrations.AddField(
            model_name='attempt',
            name='speed',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=8, null=True),
        ),
        migrations.AddField(
            model_name='attempt',
            name='submitted_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='attempt',
            name='terminal_reported',
            field=models.CharField(blank=True, default='', max_length=24),
        ),
        migrations.AddField(
            model_name='attempt',
            name='time_taken_ms',
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name='ResultFile',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('sha256', models.CharField(max_length=64)),
                ('source_kind', models.CharField(choices=[('EXCEL', 'Excel file'), ('API_STUB', 'Stub API (tests)')], max_length=12)),
                ('uploaded_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('original_filename_display', models.CharField(blank=True, default='', max_length=120)),
                ('row_count', models.IntegerField()),
                ('raw_retained', models.BooleanField(default=True)),
                ('session', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.labsession')),
                ('stored_file', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='files.storedfile')),
                ('uploaded_by', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddField(
            model_name='attempt',
            name='result_file',
            field=models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.resultfile'),
        ),
        migrations.CreateModel(
            name='ResultRow',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('row_number', models.IntegerField()),
                ('outcome', models.CharField(choices=[('APPLIED', 'Applied'), ('REVIEW_REQUIRED', 'Review required'), ('REJECTED_ROW', 'Row rejected'), ('UNMATCHED', 'Unmatched'), ('DUPLICATE', 'Duplicate')], max_length=16)),
                ('check_failed', models.CharField(blank=True, default='', max_length=64)),
                ('message', models.CharField(blank=True, default='', max_length=200)),
                ('unique_user_id', models.CharField(blank=True, default='', max_length=24)),
                ('sap_id', models.CharField(blank=True, default='', max_length=12)),
                ('handle', models.CharField(blank=True, default='', max_length=64)),
                ('event_ref', models.CharField(blank=True, default='', max_length=64)),
                ('festival_day', models.IntegerField(blank=True, null=True)),
                ('attempt_number', models.IntegerField(blank=True, null=True)),
                ('tier_code', models.CharField(blank=True, default='', max_length=24)),
                ('accuracy', models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True)),
                ('time_taken_ms', models.IntegerField(blank=True, null=True)),
                ('score', models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True)),
                ('speed', models.DecimalField(blank=True, decimal_places=2, max_digits=8, null=True)),
                ('error_count', models.IntegerField(blank=True, null=True)),
                ('external_result_id', models.CharField(blank=True, default='', max_length=64)),
                ('terminal_code', models.CharField(blank=True, default='', max_length=24)),
                ('bound_at', models.DateTimeField(blank=True, null=True)),
                ('bind_reason', models.TextField(blank=True, default='')),
                ('attempt', models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.attempt')),
                ('bound_by', models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('result_file', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.resultfile')),
            ],
        ),
        migrations.AddField(
            model_name='attempt',
            name='result_row',
            field=models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.resultrow'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.UniqueConstraint(fields=('result_row',), name='sidequest_attempt_result_row_key'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('accuracy__isnull', True), ('result_file__isnull', True), ('result_row__isnull', True), ('submitted_at__isnull', True), ('time_taken_ms__isnull', True)), models.Q(('accuracy__isnull', False), ('result_file__isnull', False), ('result_row__isnull', False), ('submitted_at__isnull', False), ('time_taken_ms__isnull', False)), _connector='OR'), name='sidequest_attempt_result_shape'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('state', 'SUBMITTED'), _negated=True), ('result_row__isnull', False), _connector='OR'), name='sidequest_attempt_submitted_result'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(('accuracy__isnull', True), models.Q(('accuracy__gte', 0), ('accuracy__lte', 100)), _connector='OR'), name='sidequest_attempt_accuracy'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(('time_taken_ms__isnull', True), ('time_taken_ms__gt', 0), _connector='OR'), name='sidequest_attempt_time'),
        ),
        migrations.AddIndex(
            model_name='resultfile',
            index=models.Index(fields=['session', 'uploaded_at'], name='sidequest_rf_session_idx'),
        ),
        migrations.AddConstraint(
            model_name='resultfile',
            constraint=models.UniqueConstraint(fields=('ref',), name='sidequest_resultfile_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='resultfile',
            constraint=models.UniqueConstraint(fields=('stored_file',), name='sidequest_resultfile_stored_key'),
        ),
        migrations.AddConstraint(
            model_name='resultfile',
            constraint=models.UniqueConstraint(fields=('session', 'sha256'), name='sidequest_resultfile_session_sha_key'),
        ),
        migrations.AddConstraint(
            model_name='resultfile',
            constraint=models.CheckConstraint(condition=models.Q(('row_count__gte', 0)), name='sidequest_resultfile_rows'),
        ),
        migrations.AddConstraint(
            model_name='resultfile',
            constraint=models.CheckConstraint(condition=models.Q(('source_kind__in', ['EXCEL', 'API_STUB'])), name='sidequest_resultfile_source'),
        ),
        migrations.AddConstraint(
            model_name='resultfile',
            constraint=models.CheckConstraint(condition=models.Q(('sha256__regex', '^[0-9a-f]{64}$')), name='sidequest_resultfile_sha'),
        ),
        migrations.AddIndex(
            model_name='resultrow',
            index=models.Index(fields=['result_file', 'row_number'], name='sidequest_rr_file_idx'),
        ),
        migrations.AddIndex(
            model_name='resultrow',
            index=models.Index(fields=['attempt'], name='sidequest_rr_attempt_idx'),
        ),
        migrations.AddIndex(
            model_name='resultrow',
            index=models.Index(condition=models.Q(('outcome', 'UNMATCHED')), fields=['outcome'], name='sidequest_rr_open_idx'),
        ),
        migrations.AddConstraint(
            model_name='resultrow',
            constraint=models.UniqueConstraint(fields=('result_file', 'row_number'), name='sidequest_resultrow_file_row_key'),
        ),
        migrations.AddConstraint(
            model_name='resultrow',
            constraint=models.UniqueConstraint(fields=('id', 'result_file'), name='sidequest_resultrow_id_file_key'),
        ),
        migrations.AddConstraint(
            model_name='resultrow',
            constraint=models.CheckConstraint(condition=models.Q(('row_number__gte', 1)), name='sidequest_resultrow_number'),
        ),
        migrations.AddConstraint(
            model_name='resultrow',
            constraint=models.CheckConstraint(condition=models.Q(('outcome__in', ['APPLIED', 'REVIEW_REQUIRED', 'REJECTED_ROW', 'UNMATCHED', 'DUPLICATE'])), name='sidequest_resultrow_outcome'),
        ),
        migrations.AddConstraint(
            model_name='resultrow',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('outcome__in', ['APPLIED', 'DUPLICATE', 'REVIEW_REQUIRED']), ('attempt__isnull', False)), ('outcome', 'UNMATCHED'), models.Q(('outcome', 'REJECTED_ROW'), ('attempt__isnull', True)), _connector='OR'), name='sidequest_resultrow_attempt_shape'),
        ),
        migrations.AddConstraint(
            model_name='resultrow',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('bind_reason', ''), ('bound_at__isnull', True), ('bound_by__isnull', True)), models.Q(('attempt__isnull', False), ('bound_at__isnull', False), ('bound_by__isnull', False), models.Q(('bind_reason', ''), _negated=True)), _connector='OR'), name='sidequest_resultrow_bind_shape'),
        ),
        migrations.AddConstraint(
            model_name='resultrow',
            constraint=models.CheckConstraint(condition=models.Q(('accuracy__isnull', True), models.Q(('accuracy__gte', 0), ('accuracy__lte', 100)), _connector='OR'), name='sidequest_resultrow_accuracy'),
        ),
        migrations.AddConstraint(
            model_name='resultrow',
            constraint=models.CheckConstraint(condition=models.Q(('time_taken_ms__isnull', True), ('time_taken_ms__gt', 0), _connector='OR'), name='sidequest_resultrow_time'),
        ),
        migrations.RunSQL(COMPOSITE_FKS, reverse_sql=COMPOSITE_FKS_REVERSE),
        migrations.RunSQL(TRIGGERS, reverse_sql=TRIGGERS_REVERSE),
        migrations.RunPython(revoke_runtime_mutation, migrations.RunPython.noop),
        migrations.RunPython(migrations.RunPython.noop, restore_previous_guard),
        # LAST, so it runs first in reverse (TD-42): nothing on the way forward, the refusal on the way back.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
