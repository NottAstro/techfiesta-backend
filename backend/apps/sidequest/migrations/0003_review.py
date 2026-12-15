# 4.8c CP-1 (plan `docs/phase-4/4.8a-c-SIDEQUEST-CP0-PLAN.md` C.2): flags, resolutions, notes, evidence,
# first completion, review decisions, reversals due, attempt review/reward columns, first-completion reward
# setting and the v3 attempt guard trigger.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

APPEND_ONLY_TABLES = (
    "sidequest_proctorflag",
    "sidequest_flagresolution",
    "sidequest_attemptnote",
    "sidequest_reviewdecision",
    "sidequest_firstcompletion",
)

REVIEW_APPEND_ONLY_FN = """
CREATE FUNCTION sidequest_review_append_only() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % refused (TB-49)', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

REVERSAL_DUE_GUARD = """
CREATE FUNCTION sidequest_reversaldue_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION 'reversals due are never deleted or truncated: % refused', TG_OP
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id <> OLD.id OR NEW.ref <> OLD.ref OR NEW.attempt_id <> OLD.attempt_id
       OR NEW.flag_id IS DISTINCT FROM OLD.flag_id OR NEW.entry_id <> OLD.entry_id
       OR NEW.raised_at <> OLD.raised_at OR NEW.reason <> OLD.reason THEN
        RAISE EXCEPTION 'a reversal-due record keeps its entry and reason'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.filed_at IS NOT NULL OR OLD.waived_at IS NOT NULL THEN
        RAISE EXCEPTION 'reversal-due outcome is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

ATTEMPT_GUARD_V3 = """
CREATE OR REPLACE FUNCTION sidequest_attempt_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.result_row_id IS NOT NULL OR NEW.result_file_id IS NOT NULL THEN
            RAISE EXCEPTION 'an attempt is created without a result' USING ERRCODE = 'restrict_violation';
        END IF;
        IF NEW.reviewed_by_id IS NOT NULL OR NEW.reviewed_at IS NOT NULL
           OR NEW.review_decision <> '' OR NEW.review_notes <> ''
           OR NEW.reward_entry_id IS NOT NULL OR NEW.first_completion_entry_id IS NOT NULL
           OR NEW.is_first_completion OR NEW.escalated_at IS NOT NULL THEN
            RAISE EXCEPTION 'an attempt is created unreviewed' USING ERRCODE = 'restrict_violation';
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
    IF NEW.version < OLD.version THEN
        RAISE EXCEPTION 'attempt version cannot go backwards' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.reward_entry_id IS NOT NULL AND NEW.reward_entry_id IS DISTINCT FROM OLD.reward_entry_id THEN
        RAISE EXCEPTION 'reward_entry is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.first_completion_entry_id IS NOT NULL
       AND NEW.first_completion_entry_id IS DISTINCT FROM OLD.first_completion_entry_id THEN
        RAISE EXCEPTION 'first_completion_entry is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.is_first_completion AND NOT NEW.is_first_completion THEN
        RAISE EXCEPTION 'is_first_completion is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.escalated_at IS NOT NULL AND NEW.escalated_at IS DISTINCT FROM OLD.escalated_at THEN
        RAISE EXCEPTION 'escalated_at is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state IN ('APPROVED', 'REWARDED') AND (
           NEW.reviewed_by_id IS DISTINCT FROM OLD.reviewed_by_id
           OR NEW.reviewed_at IS DISTINCT FROM OLD.reviewed_at) THEN
        RAISE EXCEPTION 'approval reviewer is fixed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state <> OLD.state AND NOT (
           (OLD.state = 'STARTED' AND NEW.state = 'RESULT_PENDING')
           OR (OLD.state IN ('STARTED', 'RESULT_PENDING')
               AND NEW.state IN ('SUBMITTED', 'UNDER_REVIEW', 'REJECTED')
               AND OLD.result_row_id IS NULL AND NEW.result_row_id IS NOT NULL)
           OR (OLD.state IN ('STARTED', 'RESULT_PENDING', 'SUBMITTED', 'UNDER_REVIEW')
               AND NEW.state = 'FLAGGED')
           OR (OLD.state = 'SUBMITTED' AND NEW.state = 'UNDER_REVIEW' AND NEW.escalated_at IS NOT NULL)
           OR (OLD.state IN ('SUBMITTED', 'UNDER_REVIEW', 'FLAGGED')
               AND NEW.state IN ('APPROVED', 'REWARDED')
               AND NEW.result_row_id IS NOT NULL)
           OR (OLD.state IN ('SUBMITTED', 'UNDER_REVIEW', 'FLAGGED')
               AND NEW.state IN ('REJECTED', 'DISQUALIFIED'))
           OR (OLD.state IN ('APPROVED', 'REWARDED', 'REJECTED')
               AND NEW.state = 'DISQUALIFIED')
    ) THEN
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

APPEND_ONLY_TRIGGERS = [
    item
    for table in APPEND_ONLY_TABLES
    for item in (
        f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION sidequest_review_append_only()",
        f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
        f"FOR EACH STATEMENT EXECUTE FUNCTION sidequest_review_append_only()",
    )
]
APPEND_ONLY_TRIGGERS_REVERSE = [
    item
    for table in reversed(APPEND_ONLY_TABLES)
    for item in (
        f"DROP TRIGGER {table}_no_truncate ON {table}",
        f"DROP TRIGGER {table}_append_only ON {table}",
    )
]

REVERSAL_DUE_TRIGGERS = [
    "CREATE TRIGGER sidequest_reversaldue_guard BEFORE UPDATE OR DELETE ON sidequest_reversaldue "
    "FOR EACH ROW EXECUTE FUNCTION sidequest_reversaldue_guard()",
    "CREATE TRIGGER sidequest_reversaldue_no_truncate BEFORE TRUNCATE ON sidequest_reversaldue "
    "FOR EACH STATEMENT EXECUTE FUNCTION sidequest_reversaldue_guard()",
]
REVERSAL_DUE_TRIGGERS_REVERSE = [
    "DROP TRIGGER sidequest_reversaldue_no_truncate ON sidequest_reversaldue",
    "DROP TRIGGER sidequest_reversaldue_guard ON sidequest_reversaldue",
    "DROP FUNCTION sidequest_reversaldue_guard()",
]


def restore_previous_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    import importlib

    prev = importlib.import_module("apps.sidequest.migrations.0002_import")
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(prev.ATTEMPT_GUARD_V2)


def revoke_runtime_mutation(apps, schema_editor):
    from django.conf import settings as dj_settings
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in APPEND_ONLY_TABLES:
            stmt = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
                table=sql.Identifier(table), app=sql.Identifier(dj_settings.DB_RUNTIME_ROLE)
            )
            cursor.execute(stmt.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in (*APPEND_ONLY_TABLES, "sidequest_reversaldue"):
            cursor.execute(f"LOCK TABLE {table} IN SHARE MODE")
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply sidequest.0003: {table} holds rows.")
        cursor.execute("LOCK TABLE sidequest_attempt IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM sidequest_attempt WHERE reviewed_by_id IS NOT NULL "
            "OR reward_entry_id IS NOT NULL OR first_completion_entry_id IS NOT NULL "
            "OR escalated_at IS NOT NULL OR state IN ('FLAGGED', 'APPROVED', 'REWARDED', 'DISQUALIFIED'))"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply sidequest.0003: an attempt holds review or reward data.")


class Migration(migrations.Migration):

    dependencies = [
        ('files', '0001_initial'),
        ('ledger', '0008_system_reversals'),
        ('sidequest', '0002_import'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='sidequestsettings',
            name='sidequest_settings_positive',
        ),
        migrations.AddField(
            model_name='sidequestsettings',
            name='first_completion_reward_coins',
            field=models.IntegerField(default=0),
        ),
        migrations.AddConstraint(
            model_name='sidequestsettings',
            constraint=models.CheckConstraint(
                condition=models.Q(('default_daily_limit__gte', 0), ('default_daily_limit__lte', 100))
                & (
                    models.Q(('festival_total_cap__isnull', True))
                    | models.Q(('festival_total_cap__gte', 0), ('festival_total_cap__lte', 1000))
                )
                & models.Q(('result_upload_window_minutes__gte', 1), ('result_upload_window_minutes__lte', 1440))
                & models.Q(('lookup_limit_per_window__gte', 1), ('lookup_limit_per_window__lte', 10000))
                & models.Q(('lookup_window_minutes__gte', 1), ('lookup_window_minutes__lte', 1440))
                & models.Q(('result_file_max_bytes__gte', 1))
                & models.Q(('result_file_max_rows__gte', 1))
                & models.Q(('evidence_max_bytes__gte', 1))
                & models.Q(('first_completion_reward_coins__gte', 0), ('first_completion_reward_coins__lte', 1000000))
                & models.Q(('version__gte', 1)),
                name='sidequest_settings_positive',
            ),
        ),
        migrations.AddField(
            model_name='attempt',
            name='escalated_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='attempt',
            name='first_completion_entry',
            field=models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.ledgerentry'),
        ),
        migrations.AddField(
            model_name='attempt',
            name='is_first_completion',
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AddField(
            model_name='attempt',
            name='review_decision',
            field=models.CharField(blank=True, db_default='', default='', max_length=16),
        ),
        migrations.AddField(
            model_name='attempt',
            name='review_notes',
            field=models.TextField(blank=True, db_default='', default=''),
        ),
        migrations.AddField(
            model_name='attempt',
            name='reviewed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='attempt',
            name='reviewed_by',
            field=models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='attempt',
            name='reward_entry',
            field=models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.ledgerentry'),
        ),
        migrations.AddField(
            model_name='attempt',
            name='version',
            field=models.IntegerField(db_default=1, default=1),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='sidequest_attempt_version'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.UniqueConstraint(fields=('reward_entry',), name='sidequest_attempt_reward_entry_key'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.UniqueConstraint(fields=('first_completion_entry',), name='sidequest_attempt_first_entry_key'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(
                condition=models.Q(('review_decision', ''))
                | models.Q(('review_decision__in', ['APPROVE', 'REJECT', 'DISQUALIFY', 'ESCALATE'])),
                name='sidequest_attempt_review_decision',
            ),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(
                condition=models.Q(('reviewed_by__isnull', True), ('reviewed_at__isnull', True))
                | models.Q(('reviewed_by__isnull', False), ('reviewed_at__isnull', False)),
                name='sidequest_attempt_review_shape',
            ),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(
                condition=models.Q(('state__in', ['APPROVED', 'REWARDED']), _negated=True)
                | models.Q(('reviewed_by__isnull', False)),
                name='sidequest_attempt_reviewer_required',
            ),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(
                condition=models.Q(('state', 'REWARDED'), _negated=True)
                | models.Q(('reward_entry__isnull', False))
                | models.Q(('first_completion_entry__isnull', False)),
                name='sidequest_attempt_rewarded_entry',
            ),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(
                condition=models.Q(('state', 'APPROVED'), _negated=True)
                | models.Q(('reward_entry__isnull', True), ('first_completion_entry__isnull', True)),
                name='sidequest_attempt_approved_no_entry',
            ),
        ),
        migrations.AddIndex(
            model_name='attempt',
            index=models.Index(fields=['state', 'review_reason'], name='sidequest_attempt_review_idx'),
        ),
        migrations.CreateModel(
            name='ProctorFlag',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('observation', models.CharField(choices=[('PHONE', 'Phone use'), ('SECOND_PERSON', 'Second person'), ('CHANGED_TERMINAL', 'Changed terminal'), ('SHARED_TERMINAL', 'Shared terminal'), ('SWAPPED_SEATS', 'Swapped seats'), ('OUTSIDE_ASSISTANCE', 'Outside assistance'), ('OTHER', 'Other')], max_length=24)),
                ('reason', models.TextField()),
                ('recommended_outcome', models.CharField(blank=True, db_default='', default='', max_length=16)),
                ('terminal_code', models.CharField(blank=True, db_default='', default='', max_length=24)),
                ('is_post_reward', models.BooleanField(db_default=False, default=False)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('attempt', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='flags', to='sidequest.attempt')),
                ('raised_by', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('session', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.labsession')),
            ],
            options={
                'indexes': [
                    models.Index(fields=['attempt', 'created_at'], name='sidequest_flag_attempt_idx'),
                    models.Index(fields=['session'], name='sidequest_flag_session_idx'),
                    models.Index(fields=['raised_by'], name='sidequest_flag_actor_idx'),
                ],
                'constraints': [
                    models.UniqueConstraint(fields=('ref',), name='sidequest_proctorflag_ref_key'),
                    models.CheckConstraint(condition=models.Q(('observation__in', ['PHONE', 'SECOND_PERSON', 'CHANGED_TERMINAL', 'SHARED_TERMINAL', 'SWAPPED_SEATS', 'OUTSIDE_ASSISTANCE', 'OTHER'])), name='sidequest_flag_observation'),
                    models.CheckConstraint(condition=models.Q(('reason', ''), _negated=True), name='sidequest_flag_reason'),
                    models.CheckConstraint(condition=models.Q(('recommended_outcome', '')) | models.Q(('recommended_outcome__in', ['DISQUALIFY'])), name='sidequest_flag_recommendation'),
                ],
            },
        ),
        migrations.CreateModel(
            name='FlagResolution',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('REVIEWED', 'Reviewed'), ('FORCE_SETTLED', 'Force-settled'), ('DISMISSED', 'Dismissed'), ('DISQUALIFIED', 'Disqualified')], max_length=16)),
                ('decision', models.CharField(max_length=24)),
                ('resolved_at', models.DateTimeField()),
                ('reason', models.TextField()),
                ('flag', models.OneToOneField(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='resolution', to='sidequest.proctorflag')),
                ('resolved_by', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'indexes': [models.Index(fields=['resolved_by'], name='sidequest_flagres_actor_idx')],
                'constraints': [
                    models.CheckConstraint(condition=models.Q(('kind__in', ['REVIEWED', 'FORCE_SETTLED', 'DISMISSED', 'DISQUALIFIED'])), name='sidequest_flagres_kind'),
                    models.CheckConstraint(condition=models.Q(('decision', ''), _negated=True), name='sidequest_flagres_decision'),
                    models.CheckConstraint(condition=models.Q(('reason', ''), _negated=True), name='sidequest_flagres_reason'),
                ],
            },
        ),
        migrations.CreateModel(
            name='ReversalDue',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('raised_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('reason', models.TextField()),
                ('reversal_request_ref', models.CharField(blank=True, db_default='', default='', max_length=16)),
                ('filed_at', models.DateTimeField(blank=True, null=True)),
                ('waived_at', models.DateTimeField(blank=True, null=True)),
                ('waive_reason', models.TextField(blank=True, db_default='', default='')),
                ('attempt', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='reversals_due', to='sidequest.attempt')),
                ('entry', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.ledgerentry')),
                ('filed_by', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('flag', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.proctorflag')),
                ('waived_by', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'indexes': [
                    models.Index(fields=['attempt'], name='sidequest_revdue_attempt_idx'),
                    models.Index(fields=['raised_at'], name='sidequest_revdue_raised_idx'),
                ],
                'constraints': [
                    models.UniqueConstraint(fields=('ref',), name='sidequest_reversaldue_ref_key'),
                    models.UniqueConstraint(fields=('entry',), name='sidequest_reversaldue_entry_key'),
                    models.CheckConstraint(condition=models.Q(('reason', ''), _negated=True), name='sidequest_revdue_reason'),
                    models.CheckConstraint(
                        condition=models.Q(('filed_at__isnull', True), ('filed_by__isnull', True), ('reversal_request_ref', ''), ('waive_reason', ''), ('waived_at__isnull', True), ('waived_by__isnull', True))
                        | (
                            models.Q(('reversal_request_ref', ''), _negated=True)
                            & models.Q(('filed_at__isnull', False), ('filed_by__isnull', False), ('waive_reason', ''), ('waived_at__isnull', True), ('waived_by__isnull', True))
                        )
                        | (
                            models.Q(('filed_at__isnull', True), ('filed_by__isnull', True), ('reversal_request_ref', ''))
                            & models.Q(('waived_at__isnull', False), ('waived_by__isnull', False))
                            & models.Q(('waive_reason', ''), _negated=True)
                        ),
                        name='sidequest_revdue_outcome',
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name='FirstCompletion',
            fields=[
                ('participant', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, primary_key=True, related_name='+', serialize=False, to=settings.AUTH_USER_MODEL)),
                ('decided_at', models.DateTimeField()),
                ('reward_posted', models.BooleanField(db_default=False, default=False)),
                ('attempt', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.attempt')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('attempt',), name='sidequest_firstcomp_attempt_key')],
            },
        ),
        migrations.CreateModel(
            name='AttemptNote',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('NOTE', 'Note'), ('EVIDENCE', 'Evidence'), ('REASON_CODE', 'Reason code'), ('TERMINAL_INFO', 'Terminal info'), ('OBSERVED_BEHAVIOUR', 'Observed behaviour')], max_length=24)),
                ('text', models.TextField(blank=True, db_default='', default='')),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('attempt', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='notes', to='sidequest.attempt')),
                ('author', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('flag', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='notes', to='sidequest.proctorflag')),
                ('stored_file', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='files.storedfile')),
            ],
            options={
                'indexes': [
                    models.Index(fields=['attempt', 'created_at'], name='sidequest_note_attempt_idx'),
                    models.Index(fields=['flag'], name='sidequest_note_flag_idx'),
                    models.Index(fields=['stored_file'], name='sidequest_note_file_idx'),
                ],
                'constraints': [
                    models.CheckConstraint(condition=models.Q(('kind__in', ['NOTE', 'EVIDENCE', 'REASON_CODE', 'TERMINAL_INFO', 'OBSERVED_BEHAVIOUR'])), name='sidequest_note_kind'),
                    models.CheckConstraint(condition=models.Q(('kind', 'EVIDENCE'), _negated=True) | models.Q(('stored_file__isnull', False)), name='sidequest_note_evidence_file'),
                    models.CheckConstraint(condition=models.Q(('text', ''), _negated=True) | models.Q(('stored_file__isnull', False)), name='sidequest_note_non_empty'),
                ],
            },
        ),
        migrations.CreateModel(
            name='ReviewDecision',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('decision', models.CharField(choices=[('APPROVE', 'Approve'), ('REJECT', 'Reject'), ('DISQUALIFY', 'Disqualify'), ('ESCALATE', 'Escalate')], max_length=16)),
                ('reason_code', models.CharField(blank=True, db_default='', default='', max_length=64)),
                ('notes', models.TextField(blank=True, db_default='', default='')),
                ('decided_at', models.DateTimeField()),
                ('forced', models.BooleanField(db_default=False, default=False)),
                ('threshold_unmet', models.CharField(blank=True, db_default='', default='', max_length=64)),
                ('attempt', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='decisions', to='sidequest.attempt')),
                ('reviewer', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'indexes': [
                    models.Index(fields=['attempt', 'decided_at'], name='sidequest_dec_attempt_idx'),
                    models.Index(fields=['reviewer'], name='sidequest_dec_reviewer_idx'),
                ],
                'constraints': [
                    models.CheckConstraint(condition=models.Q(('decision__in', ['APPROVE', 'REJECT', 'DISQUALIFY', 'ESCALATE'])), name='sidequest_decision_kind'),
                ],
            },
        ),
        migrations.RunSQL(
            [REVIEW_APPEND_ONLY_FN, *APPEND_ONLY_TRIGGERS],
            reverse_sql=[*APPEND_ONLY_TRIGGERS_REVERSE, "DROP FUNCTION sidequest_review_append_only()"],
        ),
        migrations.RunSQL(
            [REVERSAL_DUE_GUARD, *REVERSAL_DUE_TRIGGERS],
            reverse_sql=REVERSAL_DUE_TRIGGERS_REVERSE,
        ),
        migrations.RunSQL(ATTEMPT_GUARD_V3, reverse_sql=migrations.RunSQL.noop),
        migrations.RunPython(migrations.RunPython.noop, restore_previous_guard),
        migrations.RunPython(revoke_runtime_mutation, migrations.RunPython.noop),
        # LAST, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
