# 4.15b CP-1: privacy_purgerun (mutable progress; its name and state literals are read by
# reconciliation_purge_begun()) and privacy_attestation (append-only for every role: trigger and REVOKE). The
# reverse refuses while either holds a row (TD-42).

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models


GUARD = """
CREATE FUNCTION privacy_attestation_refuse_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION 'privacy attestations are append-only: % refused', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""
TRIGGERS = [
    GUARD,
    "CREATE TRIGGER privacy_attestation_no_change BEFORE UPDATE OR DELETE ON privacy_attestation "
    "FOR EACH ROW EXECUTE FUNCTION privacy_attestation_refuse_change()",
    "CREATE TRIGGER privacy_attestation_no_truncate BEFORE TRUNCATE ON privacy_attestation "
    "FOR EACH STATEMENT EXECUTE FUNCTION privacy_attestation_refuse_change()",
]
TRIGGERS_REVERSE = [
    "DROP TRIGGER privacy_attestation_no_truncate ON privacy_attestation",
    "DROP TRIGGER privacy_attestation_no_change ON privacy_attestation",
    "DROP FUNCTION privacy_attestation_refuse_change()",
]


def revoke_append_only(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON privacy_attestation FROM {app}").format(
            app=sql.Identifier(settings.DB_RUNTIME_ROLE)
        )
        cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in ("privacy_purgerun", "privacy_attestation"):
            cursor.execute(f"LOCK TABLE {table} IN SHARE MODE")  # noqa: S608
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")  # noqa: S608
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply privacy.0001: {table} holds rows.")


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Attestation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('SD92_NO_INSTITUTIONAL_HOLD', 'Sd92 No Institutional Hold'), ('INSTITUTIONAL_PURGE_APPROVAL', 'Institutional Purge Approval')], max_length=40)),
                ('reason', models.TextField()),
                ('approval_reference', models.CharField(blank=True, default='', max_length=200)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('correlation_id', models.UUIDField()),
                ('actor', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'privacy_attestation',
                'constraints': [models.CheckConstraint(condition=models.Q(('kind__in', ['SD92_NO_INSTITUTIONAL_HOLD', 'INSTITUTIONAL_PURGE_APPROVAL'])), name='privacy_attestation_kind'), models.CheckConstraint(condition=models.Q(('reason', ''), _negated=True), name='privacy_attestation_reason'), models.CheckConstraint(condition=models.Q(models.Q(('kind', 'INSTITUTIONAL_PURGE_APPROVAL'), _negated=True), models.Q(('approval_reference', ''), _negated=True), _connector='OR'), name='privacy_attestation_reference')],
            },
        ),
        migrations.CreateModel(
            name='PurgeRun',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('state', models.CharField(choices=[('EXPORTED', 'Exported'), ('COOLING_OFF', 'Cooling Off'), ('PURGING', 'Purging'), ('HALTED', 'Halted'), ('COMPLETED', 'Completed'), ('CANCELLED', 'Cancelled'), ('CLOSED_INCOMPLETE', 'Closed Incomplete')], max_length=17)),
                ('phase', models.CharField(choices=[('ACCOUNTS', 'Accounts'), ('FINALISE', 'Finalise')], default='ACCOUNTS', max_length=8)),
                ('cursor', models.BigIntegerField(default=0)),
                ('pass_no', models.IntegerField(default=1)),
                ('pass_purged', models.IntegerField(default=0)),
                ('batch_no', models.IntegerField(default=0)),
                ('purged_count', models.IntegerField(default=0)),
                ('skipped', models.JSONField(default=dict)),
                ('snapshot_max_account_id', models.BigIntegerField()),
                ('reason', models.TextField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('correlation_id', models.UUIDField()),
                ('export_name', models.CharField(max_length=80)),
                ('export_sha256', models.CharField(max_length=64)),
                ('export_bytes', models.BigIntegerField()),
                ('export_rows', models.IntegerField()),
                ('export_snapshot_at', models.DateTimeField()),
                ('export_expires_at', models.DateTimeField()),
                ('export_deleted_at', models.DateTimeField(blank=True, null=True)),
                ('retention_days_at_start', models.IntegerField(blank=True, null=True)),
                ('reconciliation_closed_at', models.DateTimeField(blank=True, null=True)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('purge_not_before', models.DateTimeField(blank=True, null=True)),
                ('purge_begun_at', models.DateTimeField(blank=True, null=True)),
                ('halted_at', models.DateTimeField(blank=True, null=True)),
                ('halt_cause', models.CharField(blank=True, choices=[('ADMIN', 'Admin'), ('GATE', 'Gate'), ('BLOCKERS', 'Blockers'), ('RETENTION_CHANGED', 'Retention Changed'), ('STARTER_INACTIVE', 'Starter Inactive'), ('INCOMPLETE_SCOPE', 'Incomplete Scope')], default='', max_length=20)),
                ('halt_code', models.CharField(blank=True, default='', max_length=40)),
                ('resumed_at', models.DateTimeField(blank=True, null=True)),
                ('ended_at', models.DateTimeField(blank=True, null=True)),
                ('heartbeat_at', models.DateTimeField(blank=True, null=True)),
                ('created_by', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('ended_by', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('halted_by', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('resumed_by', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('started_by', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'privacy_purgerun',
                'constraints': [models.UniqueConstraint(fields=('ref',), name='privacy_run_ref_key'), models.UniqueConstraint(models.Value(1), condition=models.Q(('state__in', ['EXPORTED', 'COOLING_OFF', 'PURGING', 'HALTED'])), name='privacy_run_one_active'), models.CheckConstraint(condition=models.Q(('state__in', ['EXPORTED', 'COOLING_OFF', 'PURGING', 'HALTED', 'COMPLETED', 'CANCELLED', 'CLOSED_INCOMPLETE'])), name='privacy_run_state'), models.CheckConstraint(condition=models.Q(('phase__in', ['ACCOUNTS', 'FINALISE'])), name='privacy_run_phase'), models.CheckConstraint(condition=models.Q(('ref__regex', '^PG-[0-9A-HJKMNP-TV-Z]{8}$')), name='privacy_run_ref_format'), models.CheckConstraint(condition=models.Q(('cursor__gte', 0), ('pass_no__gte', 1), ('pass_purged__gte', 0), ('batch_no__gte', 0), ('purged_count__gte', 0)), name='privacy_run_counters'), models.CheckConstraint(condition=models.Q(models.Q(('started_at__isnull', True), ('state', 'EXPORTED')), models.Q(('purge_begun_at__isnull', True), ('purge_not_before__isnull', False), ('started_at__isnull', False), ('started_by__isnull', False), ('state', 'COOLING_OFF')), models.Q(('purge_begun_at__isnull', False), ('started_by__isnull', False), ('state', 'PURGING')), models.Q(('halted_at__isnull', False), ('started_by__isnull', False), ('state', 'HALTED'), models.Q(('halt_cause', ''), _negated=True)), models.Q(('ended_at__isnull', False), ('purge_begun_at__isnull', False), ('state', 'COMPLETED')), models.Q(('ended_at__isnull', False), ('ended_by__isnull', False), ('state__in', ['CANCELLED', 'CLOSED_INCOMPLETE'])), _connector='OR'), name='privacy_run_state_shape')],
            },
        ),
        migrations.RunSQL(TRIGGERS, reverse_sql=TRIGGERS_REVERSE),
        migrations.RunPython(revoke_append_only, migrations.RunPython.noop),
        # LAST, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
