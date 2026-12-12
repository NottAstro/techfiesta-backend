# 4.8a CP-1 (docs/phase-4/4.8a-c-SIDEQUEST-CP0-PLAN.md A.2, A.2.1; SRS section 7, section 16.2; FR-SQ-20, 22;
# SD-14, TB-49): the SideQuest lab tables.
#
# * The three singletons (settings, counter, first configuration version) are seeded by literal SQL: technical
#   defaults only, nothing invented (SQC-3). `ConfigVersion` is append-only: the runtime role loses UPDATE,
#   DELETE and TRUNCATE in this migration's own transaction (SD-14) and a trigger refuses them for every role
#   (TB-49). The counter that numbers the versions is a separate, mutable row (SQ-2).
# * The attempt guard trigger: `participant`, `festival_day`, `event` and the other identity columns never
#   change (a service can read them before it locks), `completed_at` is set once, the state edge is
#   STARTED -> RESULT_PENDING only (4.8b and 4.8c replace the function with `CREATE OR REPLACE` to add their
#   edges), an insert is STARTED (a retrospective attempt, RESULT_PENDING), and a delete or truncate is refused
#   for every role (section 2.2.3: attempts are never deleted).
# * The reverse refuses while any session, check-in, attempt, rule, override or handle exists, then drops the
#   guards (the 4.13a precedent).

import django.db.models.deletion
import django.db.models.functions.comparison
import django.db.models.functions.datetime
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models

SEED = [
    "INSERT INTO sidequest_sidequestsettings (id, default_daily_limit, festival_total_cap, "
    "result_upload_window_minutes, lookup_limit_per_window, lookup_window_minutes, result_file_max_bytes, "
    "result_file_max_rows, evidence_max_bytes, version) "
    "VALUES (1, 1, NULL, 10, 60, 10, 2097152, 500, 5242880, 1)",
    "INSERT INTO sidequest_configcounter (id, version) VALUES (1, 1)",
    "INSERT INTO sidequest_configversion (version, changed_by_id, area, snapshot) "
    "VALUES (1, NULL, 'INITIAL', '{}'::jsonb)",
]
CONFIG_VERSION_REFUSE = """
CREATE FUNCTION sidequest_configversion_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'configuration snapshots are append-only: % refused (TB-49)', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""
CONFIG_VERSION_ROW = """
CREATE TRIGGER sidequest_configversion_append_only
    BEFORE UPDATE OR DELETE ON sidequest_configversion
    FOR EACH ROW EXECUTE FUNCTION sidequest_configversion_refuse_change()
"""
CONFIG_VERSION_TRUNCATE = """
CREATE TRIGGER sidequest_configversion_no_truncate
    BEFORE TRUNCATE ON sidequest_configversion
    FOR EACH STATEMENT EXECUTE FUNCTION sidequest_configversion_refuse_change()
"""

ATTEMPT_GUARD = """
CREATE FUNCTION sidequest_attempt_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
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
    IF NEW.state <> OLD.state AND NOT (OLD.state = 'STARTED' AND NEW.state = 'RESULT_PENDING') THEN
        RAISE EXCEPTION 'attempt state edge % -> % is not allowed', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""
ATTEMPT_GUARD_TRIGGER = """
CREATE TRIGGER sidequest_attempt_guard BEFORE INSERT OR UPDATE ON sidequest_attempt
    FOR EACH ROW EXECUTE FUNCTION sidequest_attempt_guard()
"""
ATTEMPT_REFUSE = """
CREATE FUNCTION sidequest_attempt_refuse_delete() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'attempts are never deleted or truncated: % refused', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""
ATTEMPT_NO_DELETE = """
CREATE TRIGGER sidequest_attempt_no_delete BEFORE DELETE ON sidequest_attempt
    FOR EACH ROW EXECUTE FUNCTION sidequest_attempt_refuse_delete()
"""
ATTEMPT_NO_TRUNCATE = """
CREATE TRIGGER sidequest_attempt_no_truncate BEFORE TRUNCATE ON sidequest_attempt
    FOR EACH STATEMENT EXECUTE FUNCTION sidequest_attempt_refuse_delete()
"""

TRIGGERS = [
    CONFIG_VERSION_REFUSE,
    CONFIG_VERSION_ROW,
    CONFIG_VERSION_TRUNCATE,
    ATTEMPT_GUARD,
    ATTEMPT_GUARD_TRIGGER,
    ATTEMPT_REFUSE,
    ATTEMPT_NO_DELETE,
    ATTEMPT_NO_TRUNCATE,
]
TRIGGERS_REVERSE = [
    "DROP TRIGGER sidequest_attempt_no_truncate ON sidequest_attempt",
    "DROP TRIGGER sidequest_attempt_no_delete ON sidequest_attempt",
    "DROP FUNCTION sidequest_attempt_refuse_delete()",
    "DROP TRIGGER sidequest_attempt_guard ON sidequest_attempt",
    "DROP FUNCTION sidequest_attempt_guard()",
    "DROP TRIGGER sidequest_configversion_no_truncate ON sidequest_configversion",
    "DROP TRIGGER sidequest_configversion_append_only ON sidequest_configversion",
    "DROP FUNCTION sidequest_configversion_refuse_change()",
]


def revoke_runtime_mutation(apps, schema_editor):
    """SD-14: the runtime role may only SELECT and INSERT the configuration snapshots."""
    from django.conf import settings as dj_settings
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
            table=sql.Identifier("sidequest_configversion"), app=sql.Identifier(dj_settings.DB_RUNTIME_ROLE)
        )
        cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in (
            "sidequest_attempt",
            "sidequest_labcheckin",
            "sidequest_labsession",
            "sidequest_attemptlimitrule",
            "sidequest_attemptoverride",
            "sidequest_externalhandle",
            "sidequest_questactivity",
        ):
            cursor.execute(f"LOCK TABLE {table} IN SHARE MODE")
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply sidequest.0001: {table} holds rows.")
        cursor.execute("SELECT version FROM sidequest_configcounter WHERE id = 1")
        row = cursor.fetchone()
        if row is not None and row[0] != 1:
            raise RuntimeError("Refusing to unapply sidequest.0001: configuration changes were recorded.")


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0005_account_campus_other'),
        ('events', '0003_option_owner_key'),
        ('festival', '0011_announcement_settings'),
        ('registrations', '0003_order_payment_link'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ParticipantLimitLock',
            fields=[
                ('participant', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, primary_key=True, related_name='+', serialize=False, to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='ConfigCounter',
            fields=[
                ('id', models.PositiveSmallIntegerField(default=1, primary_key=True, serialize=False)),
                ('version', models.IntegerField(default=1)),
            ],
            options={
                'constraints': [models.CheckConstraint(condition=models.Q(('id', 1)), name='sidequest_counter_singleton'), models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='sidequest_counter_positive')],
            },
        ),
        migrations.CreateModel(
            name='ConfigVersion',
            fields=[
                ('version', models.IntegerField(primary_key=True, serialize=False)),
                ('changed_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('area', models.CharField(max_length=24)),
                ('snapshot', models.JSONField()),
                ('changed_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='ExternalHandle',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('handle', models.CharField(max_length=64)),
                ('set_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('version', models.IntegerField(default=1)),
                ('participant', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('set_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='LabDayWindow',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('opens_local', models.TimeField()),
                ('closes_local', models.TimeField()),
                ('version', models.IntegerField(default=1)),
                ('day', models.ForeignKey(db_column='day_number', db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.festivalday', to_field='day_number')),
            ],
        ),
        migrations.CreateModel(
            name='LabSession',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('label', models.CharField(max_length=80)),
                ('opened_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('closed_at', models.DateTimeField(blank=True, null=True)),
                ('closed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('day', models.ForeignKey(db_column='day_number', db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.festivalday', to_field='day_number')),
                ('opened_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='LabCheckIn',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('checked_in_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('operator', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('participant', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('registration', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.registration')),
                ('session', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.labsession')),
            ],
        ),
        migrations.CreateModel(
            name='QuestActivity',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('quest_type', models.CharField(choices=[('TYPING', 'Typing'), ('MYSTERY', 'Mystery')], max_length=8)),
                ('title', models.CharField(max_length=120)),
                ('active', models.BooleanField(default=True)),
                ('version', models.IntegerField(default=1)),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent')),
            ],
        ),
        migrations.AddField(
            model_name='labsession',
            name='activity',
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.questactivity'),
        ),
        migrations.CreateModel(
            name='DifficultyTier',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('code', models.CharField(max_length=24)),
                ('label', models.CharField(max_length=60)),
                ('sort', models.IntegerField(default=0)),
                ('reward_coins', models.IntegerField(default=0)),
                ('daily_limit', models.IntegerField(blank=True, null=True)),
                ('min_score', models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True)),
                ('min_speed', models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True)),
                ('min_accuracy', models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True)),
                ('active', models.BooleanField(default=True)),
                ('version', models.IntegerField(default=1)),
                ('activity', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='tiers', to='sidequest.questactivity')),
            ],
        ),
        migrations.CreateModel(
            name='AttemptOverride',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('extra_attempts', models.IntegerField()),
                ('reason', models.TextField()),
                ('state', models.CharField(choices=[('PENDING_APPROVAL', 'Pending approval'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected'), ('SUPERSEDED', 'Superseded')], max_length=16)),
                ('requested_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('decided_at', models.DateTimeField(blank=True, null=True)),
                ('decision_reason', models.TextField(blank=True, default='')),
                ('day', models.ForeignKey(db_column='day_number', db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.festivalday', to_field='day_number')),
                ('decided_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('participant', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('requested_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('activity', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.questactivity')),
            ],
        ),
        migrations.CreateModel(
            name='AttemptLimitRule',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('dimension', models.CharField(choices=[('DAY', 'Day'), ('ACTIVITY', 'Activity'), ('TIER', 'Tier'), ('FESTIVAL_TOTAL', 'Festival total')], max_length=16)),
                ('limit', models.IntegerField()),
                ('state', models.CharField(choices=[('PENDING_APPROVAL', 'Pending approval'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected'), ('SUPERSEDED', 'Superseded')], max_length=16)),
                ('proposed_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('proposal_reason', models.TextField()),
                ('decided_at', models.DateTimeField(blank=True, null=True)),
                ('decision_reason', models.TextField(blank=True, default='')),
                ('day', models.ForeignKey(blank=True, db_column='day_number', db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.festivalday', to_field='day_number')),
                ('decided_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('proposed_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('tier', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.difficultytier')),
                ('activity', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.questactivity')),
            ],
        ),
        migrations.CreateModel(
            name='SideQuestSettings',
            fields=[
                ('id', models.PositiveSmallIntegerField(default=1, primary_key=True, serialize=False)),
                ('default_daily_limit', models.IntegerField(default=1)),
                ('festival_total_cap', models.IntegerField(blank=True, null=True)),
                ('result_upload_window_minutes', models.IntegerField(default=10)),
                ('lookup_limit_per_window', models.IntegerField(default=60)),
                ('lookup_window_minutes', models.IntegerField(default=10)),
                ('result_file_max_bytes', models.IntegerField(default=2097152)),
                ('result_file_max_rows', models.IntegerField(default=500)),
                ('evidence_max_bytes', models.IntegerField(default=5242880)),
                ('version', models.IntegerField(default=1)),
            ],
            options={
                'constraints': [models.CheckConstraint(condition=models.Q(('id', 1)), name='sidequest_settings_singleton'), models.CheckConstraint(condition=models.Q(('default_daily_limit__gte', 0), ('default_daily_limit__lte', 100), models.Q(('festival_total_cap__isnull', True), models.Q(('festival_total_cap__gte', 0), ('festival_total_cap__lte', 1000)), _connector='OR'), ('result_upload_window_minutes__gte', 1), ('result_upload_window_minutes__lte', 1440), ('lookup_limit_per_window__gte', 1), ('lookup_limit_per_window__lte', 10000), ('lookup_window_minutes__gte', 1), ('lookup_window_minutes__lte', 1440), ('result_file_max_bytes__gte', 1), ('result_file_max_rows__gte', 1), ('evidence_max_bytes__gte', 1), ('version__gte', 1)), name='sidequest_settings_positive')],
            },
        ),
        migrations.CreateModel(
            name='Terminal',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('code', models.CharField(max_length=24)),
                ('label', models.CharField(blank=True, default='', max_length=60)),
                ('status', models.CharField(choices=[('AVAILABLE', 'Available'), ('OUT_OF_SERVICE', 'Out of service')], default='AVAILABLE', max_length=16)),
                ('version', models.IntegerField(default=1)),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('code',), name='sidequest_terminal_code_key'), models.CheckConstraint(condition=models.Q(('status__in', ['AVAILABLE', 'OUT_OF_SERVICE'])), name='sidequest_terminal_status'), models.CheckConstraint(condition=models.Q(('code', ''), _negated=True), name='sidequest_terminal_code_set'), models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='sidequest_terminal_version')],
            },
        ),
        migrations.CreateModel(
            name='Attempt',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('external_handle', models.CharField(blank=True, default='', max_length=64)),
                ('attempt_number_for_day', models.IntegerField()),
                ('festival_day', models.IntegerField()),
                ('state', models.CharField(choices=[('STARTED', 'Started'), ('RESULT_PENDING', 'Result pending'), ('SUBMITTED', 'Submitted'), ('UNDER_REVIEW', 'Under review'), ('FLAGGED', 'Flagged'), ('APPROVED', 'Approved'), ('REWARDED', 'Rewarded'), ('REJECTED', 'Rejected'), ('DISQUALIFIED', 'Disqualified')], max_length=16)),
                ('started_at', models.DateTimeField()),
                ('completed_at', models.DateTimeField(blank=True, null=True)),
                ('is_retrospective', models.BooleanField(default=False)),
                ('retro_reason', models.TextField(blank=True, default='')),
                ('retro_recorded_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent')),
                ('operator', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('participant', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('config_version', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.configversion')),
                ('tier', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.difficultytier')),
                ('checkin', models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.labcheckin')),
                ('session', models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.labsession')),
                ('activity', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.questactivity')),
                ('terminal_assigned', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='sidequest.terminal')),
            ],
        ),
        migrations.AddConstraint(
            model_name='configversion',
            constraint=models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='sidequest_cv_positive'),
        ),
        migrations.AddConstraint(
            model_name='configversion',
            constraint=models.CheckConstraint(condition=models.Q(('changed_by__isnull', False), ('version', 1), _connector='OR'), name='sidequest_cv_author'),
        ),
        migrations.AddConstraint(
            model_name='externalhandle',
            constraint=models.UniqueConstraint(fields=('participant',), name='sidequest_handle_participant_key'),
        ),
        migrations.AddConstraint(
            model_name='externalhandle',
            constraint=models.UniqueConstraint(django.db.models.functions.text.Lower('handle'), name='sidequest_handle_unique_ci'),
        ),
        migrations.AddConstraint(
            model_name='externalhandle',
            constraint=models.CheckConstraint(condition=models.Q(('handle', ''), _negated=True), name='sidequest_handle_set'),
        ),
        migrations.AddConstraint(
            model_name='externalhandle',
            constraint=models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='sidequest_handle_version'),
        ),
        migrations.AddConstraint(
            model_name='labdaywindow',
            constraint=models.UniqueConstraint(fields=('day',), name='sidequest_window_day_key'),
        ),
        migrations.AddConstraint(
            model_name='labdaywindow',
            constraint=models.CheckConstraint(condition=models.Q(('opens_local__lt', models.F('closes_local'))), name='sidequest_window_order'),
        ),
        migrations.AddConstraint(
            model_name='labdaywindow',
            constraint=models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='sidequest_window_version'),
        ),
        migrations.AddIndex(
            model_name='labcheckin',
            index=models.Index(fields=['participant'], name='sidequest_checkin_part_idx'),
        ),
        migrations.AddConstraint(
            model_name='labcheckin',
            constraint=models.UniqueConstraint(fields=('ref',), name='sidequest_checkin_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='labcheckin',
            constraint=models.UniqueConstraint(fields=('session', 'participant'), name='sidequest_checkin_once'),
        ),
        migrations.AddIndex(
            model_name='questactivity',
            index=models.Index(fields=['event'], name='sidequest_act_event_idx'),
        ),
        migrations.AddConstraint(
            model_name='questactivity',
            constraint=models.CheckConstraint(condition=models.Q(('quest_type__in', ['TYPING', 'MYSTERY'])), name='sidequest_act_type'),
        ),
        migrations.AddConstraint(
            model_name='questactivity',
            constraint=models.CheckConstraint(condition=models.Q(('title', ''), _negated=True), name='sidequest_act_title'),
        ),
        migrations.AddConstraint(
            model_name='questactivity',
            constraint=models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='sidequest_act_version'),
        ),
        migrations.AddConstraint(
            model_name='questactivity',
            constraint=models.UniqueConstraint(condition=models.Q(('active', True)), fields=('quest_type',), name='sidequest_act_one_active'),
        ),
        migrations.AddIndex(
            model_name='labsession',
            index=models.Index(fields=['day', 'id'], name='sidequest_session_day_idx'),
        ),
        migrations.AddIndex(
            model_name='labsession',
            index=models.Index(fields=['activity'], name='sidequest_session_act_idx'),
        ),
        migrations.AddConstraint(
            model_name='labsession',
            constraint=models.UniqueConstraint(fields=('ref',), name='sidequest_session_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='labsession',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('closed_by__isnull', True), ('closed_at__isnull', True)), models.Q(('closed_by__isnull', False), ('closed_at__isnull', False)), _connector='OR'), name='sidequest_session_close_complete'),
        ),
        migrations.AddConstraint(
            model_name='labsession',
            constraint=models.CheckConstraint(condition=models.Q(('label', ''), _negated=True), name='sidequest_session_label'),
        ),
        migrations.AddConstraint(
            model_name='difficultytier',
            constraint=models.UniqueConstraint(fields=('activity', 'code'), name='sidequest_tier_code_key'),
        ),
        migrations.AddConstraint(
            model_name='difficultytier',
            constraint=models.CheckConstraint(condition=models.Q(('reward_coins__gte', 0), ('reward_coins__lte', 1000000)), name='sidequest_tier_reward'),
        ),
        migrations.AddConstraint(
            model_name='difficultytier',
            constraint=models.CheckConstraint(condition=models.Q(('daily_limit__isnull', True), models.Q(('daily_limit__gte', 0), ('daily_limit__lte', 100)), _connector='OR'), name='sidequest_tier_daily_limit'),
        ),
        migrations.AddConstraint(
            model_name='difficultytier',
            constraint=models.CheckConstraint(condition=models.Q(('min_score__isnull', True), ('min_score__gte', 0), _connector='OR'), name='sidequest_tier_min_score'),
        ),
        migrations.AddConstraint(
            model_name='difficultytier',
            constraint=models.CheckConstraint(condition=models.Q(('min_speed__isnull', True), ('min_speed__gte', 0), _connector='OR'), name='sidequest_tier_min_speed'),
        ),
        migrations.AddConstraint(
            model_name='difficultytier',
            constraint=models.CheckConstraint(condition=models.Q(('min_accuracy__isnull', True), models.Q(('min_accuracy__gte', 0), ('min_accuracy__lte', 100)), _connector='OR'), name='sidequest_tier_min_accuracy'),
        ),
        migrations.AddConstraint(
            model_name='difficultytier',
            constraint=models.CheckConstraint(condition=models.Q(('label', ''), _negated=True), name='sidequest_tier_label'),
        ),
        migrations.AddConstraint(
            model_name='difficultytier',
            constraint=models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='sidequest_tier_version'),
        ),
        migrations.AddIndex(
            model_name='attemptoverride',
            index=models.Index(fields=['participant', 'activity', 'day'], name='sidequest_ovr_lookup_idx'),
        ),
        migrations.AddIndex(
            model_name='attemptoverride',
            index=models.Index(fields=['state', 'id'], name='sidequest_ovr_state_idx'),
        ),
        migrations.AddConstraint(
            model_name='attemptoverride',
            constraint=models.CheckConstraint(condition=models.Q(('extra_attempts__gte', 1), ('extra_attempts__lte', 3)), name='sidequest_ovr_extra'),
        ),
        migrations.AddConstraint(
            model_name='attemptoverride',
            constraint=models.CheckConstraint(condition=models.Q(('state__in', ['PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'SUPERSEDED'])), name='sidequest_ovr_state'),
        ),
        migrations.AddConstraint(
            model_name='attemptoverride',
            constraint=models.CheckConstraint(condition=models.Q(('reason', ''), _negated=True), name='sidequest_ovr_reason'),
        ),
        migrations.AddConstraint(
            model_name='attemptoverride',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('decided_at__isnull', True), ('decided_by__isnull', True), ('state', 'PENDING_APPROVAL')), models.Q(('decided_at__isnull', False), ('decided_by__isnull', False), ('state__in', ['APPROVED', 'REJECTED', 'SUPERSEDED'])), _connector='OR'), name='sidequest_ovr_decision'),
        ),
        migrations.AddIndex(
            model_name='attemptlimitrule',
            index=models.Index(fields=['state', 'id'], name='sidequest_rule_state_idx'),
        ),
        migrations.AddConstraint(
            model_name='attemptlimitrule',
            constraint=models.CheckConstraint(condition=models.Q(('dimension__in', ['DAY', 'ACTIVITY', 'TIER', 'FESTIVAL_TOTAL'])), name='sidequest_rule_dimension'),
        ),
        migrations.AddConstraint(
            model_name='attemptlimitrule',
            constraint=models.CheckConstraint(condition=models.Q(('state__in', ['PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'SUPERSEDED'])), name='sidequest_rule_state'),
        ),
        migrations.AddConstraint(
            model_name='attemptlimitrule',
            constraint=models.CheckConstraint(condition=models.Q(('limit__gte', 0), ('limit__lte', 1000)), name='sidequest_rule_limit'),
        ),
        migrations.AddConstraint(
            model_name='attemptlimitrule',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('day__isnull', False), ('dimension', 'DAY'), ('tier__isnull', True)), models.Q(('activity__isnull', False), ('dimension', 'ACTIVITY'), ('tier__isnull', True)), models.Q(('activity__isnull', True), ('dimension', 'TIER'), ('tier__isnull', False)), models.Q(('day__isnull', True), ('dimension', 'FESTIVAL_TOTAL'), ('tier__isnull', True)), _connector='OR'), name='sidequest_rule_shape'),
        ),
        migrations.AddConstraint(
            model_name='attemptlimitrule',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('decided_at__isnull', True), ('decided_by__isnull', True), ('state', 'PENDING_APPROVAL')), models.Q(('decided_at__isnull', False), ('decided_by__isnull', False), ('state__in', ['APPROVED', 'REJECTED', 'SUPERSEDED'])), _connector='OR'), name='sidequest_rule_decision'),
        ),
        migrations.AddConstraint(
            model_name='attemptlimitrule',
            constraint=models.UniqueConstraint(models.F('dimension'), django.db.models.functions.comparison.Coalesce(models.F('activity'), 0), django.db.models.functions.comparison.Coalesce(models.F('tier'), 0), django.db.models.functions.comparison.Coalesce(models.F('day'), 0), condition=models.Q(('state', 'APPROVED')), name='sidequest_rule_one_approved'),
        ),
        migrations.AddIndex(
            model_name='attempt',
            index=models.Index(fields=['participant', 'activity', 'festival_day'], name='sidequest_attempt_pad_idx'),
        ),
        migrations.AddIndex(
            model_name='attempt',
            index=models.Index(fields=['session', 'state'], name='sidequest_attempt_session_idx'),
        ),
        migrations.AddIndex(
            model_name='attempt',
            index=models.Index(fields=['festival_day', 'state'], name='sidequest_attempt_day_idx'),
        ),
        migrations.AddIndex(
            model_name='attempt',
            index=models.Index(fields=['terminal_assigned'], name='sidequest_attempt_terminal_idx'),
        ),
        migrations.AddIndex(
            model_name='attempt',
            index=models.Index(fields=['tier'], name='sidequest_attempt_tier_idx'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.UniqueConstraint(fields=('ref',), name='sidequest_attempt_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.UniqueConstraint(condition=models.Q(('state', 'STARTED')), fields=('terminal_assigned',), name='sidequest_attempt_terminal_live'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.UniqueConstraint(condition=models.Q(('state', 'STARTED')), fields=('participant',), name='sidequest_attempt_participant_live'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.UniqueConstraint(fields=('participant', 'activity', 'festival_day', 'attempt_number_for_day'), name='sidequest_attempt_number_key'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(('state__in', ['STARTED', 'RESULT_PENDING', 'SUBMITTED', 'UNDER_REVIEW', 'FLAGGED', 'APPROVED', 'REWARDED', 'REJECTED', 'DISQUALIFIED'])), name='sidequest_attempt_state'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(('attempt_number_for_day__gte', 1)), name='sidequest_attempt_number'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(('festival_day__gte', 1)), name='sidequest_attempt_day'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(('is_retrospective', True), models.Q(('session__isnull', False), ('checkin__isnull', False)), _connector='OR'), name='sidequest_attempt_lab_shape'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('is_retrospective', False), ('retro_reason', ''), ('retro_recorded_at__isnull', True)), models.Q(('is_retrospective', True), models.Q(('retro_reason', ''), _negated=True), ('retro_recorded_at__isnull', False)), _connector='OR'), name='sidequest_attempt_retro_shape'),
        ),
        migrations.AddConstraint(
            model_name='attempt',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('completed_at__isnull', True), ('state', 'STARTED')), models.Q(models.Q(('state', 'STARTED'), _negated=True), ('completed_at__isnull', False)), _connector='OR'), name='sidequest_attempt_completed'),
        ),
        migrations.RunSQL(SEED, reverse_sql=migrations.RunSQL.noop),
        migrations.RunPython(revoke_runtime_mutation, migrations.RunPython.noop),
        migrations.RunSQL(TRIGGERS, reverse_sql=TRIGGERS_REVERSE),
        # LAST, so it runs first in reverse: nothing on the way forward, the refusal on the way back. The
        # seed rows cannot be deleted while the append-only trigger stands, so the reverse drops the tables.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
