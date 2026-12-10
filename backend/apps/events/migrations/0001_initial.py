# 4.3 event catalogue and lifecycle core (plan section 4; E-1..E-9, E-16, C 4.3-1, -5, -7, -8, -9, H M-6).
# Generated CreateModel/AddConstraint operations, then (hand-written, inside this migration's single
# transaction) RunSQL for what Django cannot express: the `ref`/`first_published_at` immutability trigger
# (C 4.3-8) and the two array CHECKs (C 4.3-9). The composite deferred foreign key
# `events_event_current_config_fk` (C 4.3-5) is migration 0002: Django defers this migration's constraints
# (the unique key it references among them) to the end of the migration when a field has a parametrised
# database default, so it cannot run here. RunPython revokes UPDATE/DELETE/TRUNCATE on the two append-only tables from the runtime
# role (SD-14 pattern), so they never commit with those privileges. Every reverse drops what its forward
# created, in the right order (the FK before the tables it joins). Seeds nothing (AT-CFG-01).

import django.contrib.postgres.fields
import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.datetime
import django.db.models.functions.text
import django.db.models.lookups
from django.conf import settings
from django.db import migrations, models


def revoke_append_only_mutation(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in ("events_eventconfigversion", "events_eventslugalias"):
            statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
                table=sql.Identifier(table), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
            )
            cursor.execute(statement.as_string(connection.connection))


# Each statement is passed whole (a list, not one script): nothing splits the `$$` function body.
TRIGGER_SQL = [
    """
CREATE FUNCTION events_event_ref_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.ref IS DISTINCT FROM OLD.ref THEN
    RAISE EXCEPTION 'events_registerableevent.ref is immutable' USING ERRCODE = 'restrict_violation';
  END IF;
  IF OLD.first_published_at IS NOT NULL
     AND NEW.first_published_at IS DISTINCT FROM OLD.first_published_at THEN
    RAISE EXCEPTION 'events_registerableevent.first_published_at is set once'
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $$""",
    """
CREATE TRIGGER events_event_ref_immutable BEFORE UPDATE OF ref, first_published_at ON events_registerableevent
  FOR EACH ROW EXECUTE FUNCTION events_event_ref_immutable()
""",
]
TRIGGER_REVERSE = [
    "DROP TRIGGER events_event_ref_immutable ON events_registerableevent",
    "DROP FUNCTION events_event_ref_immutable()",
]


ARRAY_CHECKS = """
ALTER TABLE events_registerableevent
  ADD CONSTRAINT events_event_years_valid CHECK (eligible_years IS NULL OR (cardinality(eligible_years) >= 1
      AND array_ndims(eligible_years) = 1 AND array_position(eligible_years, NULL) IS NULL
      AND eligible_years <@ ARRAY['1','2','3','4','5','PG']::varchar(2)[])),
  ADD CONSTRAINT events_event_programmes_valid CHECK (eligible_programmes IS NULL OR (
      cardinality(eligible_programmes) >= 1 AND array_ndims(eligible_programmes) = 1
      AND array_position(eligible_programmes, NULL) IS NULL));
"""
ARRAY_CHECKS_REVERSE = """
ALTER TABLE events_registerableevent
  DROP CONSTRAINT events_event_years_valid, DROP CONSTRAINT events_event_programmes_valid;
"""


class Migration(migrations.Migration):

    atomic = True  # tables, constraints, trigger and REVOKEs commit together or not at all
    initial = True

    dependencies = [
        ('festival', '0002_festival_configuration'),
        ('accounts', '0004_emailotp_last_failed_at'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='RegisterableEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('title', models.CharField(max_length=200)),
                ('slug', models.CharField(max_length=80)),
                ('organising_club', models.CharField(blank=True, default='', db_default='', max_length=200)),
                ('description', models.TextField(blank=True, default='', db_default='')),
                ('participation_mode', models.CharField(choices=[('SOLO', 'Solo'), ('TEAM', 'Team')], default='SOLO', db_default='SOLO', max_length=4)),
                ('min_team_size', models.SmallIntegerField(blank=True, null=True)),
                ('max_team_size', models.SmallIntegerField(blank=True, null=True)),
                ('fee_type', models.CharField(choices=[('FREE', 'Free'), ('PAID', 'Paid')], default='FREE', db_default='FREE', max_length=4)),
                ('fee_amount', models.IntegerField(default=0, db_default=0)),
                ('capacity_limit', models.IntegerField(blank=True, null=True)),
                ('places_taken', models.IntegerField(default=0, db_default=0)),
                ('places_reserved', models.IntegerField(default=0, db_default=0)),
                ('base_coin_reward', models.IntegerField(default=0, db_default=0)),
                ('winner_coin_reward', models.IntegerField(default=0, db_default=0)),
                ('registration_opens_at', models.DateTimeField(blank=True, null=True)),
                ('registration_closes_at', models.DateTimeField(blank=True, null=True)),
                ('roster_lock_at', models.DateTimeField(blank=True, null=True)),
                ('state', models.CharField(choices=[('DRAFT', 'Draft'), ('PUBLISHED', 'Published'), ('REGISTRATION_OPEN', 'Registration Open'), ('REGISTRATION_CLOSED', 'Registration Closed'), ('LIVE', 'Live'), ('RESULTS_PENDING', 'Results Pending'), ('ADMIN_FINALIZED', 'Admin Finalized'), ('SETTLED', 'Settled')], default='DRAFT', db_default='DRAFT', max_length=20)),
                ('first_published_at', models.DateTimeField(blank=True, null=True)),
                ('requires_sidequest_linkage', models.BooleanField(default=False, db_default=False)),
                ('option_required', models.BooleanField(default=False, db_default=False)),
                ('allow_nmims', models.BooleanField(default=True, db_default=True)),
                ('allow_external', models.BooleanField(default=True, db_default=True)),
                ('eligible_years', django.contrib.postgres.fields.ArrayField(base_field=models.CharField(max_length=2), blank=True, null=True, size=None)),
                ('eligible_programmes', django.contrib.postgres.fields.ArrayField(base_field=models.CharField(max_length=120), blank=True, null=True, size=None)),
                ('config_version', models.IntegerField(default=1, db_default=1)),
                ('version', models.IntegerField(default=1, db_default=1)),
                ('archived_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('archived_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('category', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.eventcategory')),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='ParentExhibit',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=200)),
                ('slug', models.CharField(max_length=80)),
                ('description', models.TextField(blank=True, default='', db_default='')),
                ('display_order', models.IntegerField(default=0, db_default=0)),
                ('version', models.IntegerField(default=1, db_default=1)),
                ('archived_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('archived_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='EventGate',
            fields=[
                ('event', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, primary_key=True, related_name='gate', serialize=False, to='events.registerableevent')),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
        ),
        migrations.AddField(
            model_name='registerableevent',
            name='parent_exhibit',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='events', to='events.parentexhibit'),
        ),
        migrations.CreateModel(
            name='ScheduleSlot',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('starts_at', models.TimeField()),
                ('ends_at', models.TimeField(blank=True, null=True)),
                ('venue', models.CharField(blank=True, max_length=200, null=True)),
                ('note', models.CharField(blank=True, max_length=300, null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('day', models.ForeignKey(db_column='day_number', db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.festivalday', to_field='day_number')),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='slots', to='events.registerableevent')),
            ],
        ),
        migrations.CreateModel(
            name='EventEligibleCampus',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('campus', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.campus')),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='eligible_campuses', to='events.registerableevent')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('event', 'campus'), name='events_eligcampus_key')],
            },
        ),
        migrations.CreateModel(
            name='EventConfigVersion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('version', models.IntegerField()),
                ('snapshot', models.JSONField()),
                ('reason', models.TextField(blank=True, default='', db_default='')),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('changed_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='config_versions', to='events.registerableevent')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('event', 'version'), name='events_ecv_event_version_key'), models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='events_ecv_version_positive'), models.CheckConstraint(condition=models.Q(django.db.models.lookups.Exact(models.Func(models.F('snapshot'), function='jsonb_typeof', output_field=models.CharField()), 'object')), name='events_ecv_snapshot_object')],
            },
        ),
        migrations.CreateModel(
            name='EventOption',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=120)),
                ('display_order', models.IntegerField(default=0, db_default=0)),
                ('is_active', models.BooleanField(default=True, db_default=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='options', to='events.registerableevent')),
            ],
            options={
                'constraints': [models.UniqueConstraint(models.F('event'), django.db.models.functions.text.Lower('title'), name='events_option_event_title_ci_unique'), models.CheckConstraint(condition=models.Q(('title', ''), _negated=True), name='events_option_title_not_empty')],
            },
        ),
        migrations.CreateModel(
            name='EventPrerequisite',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='prerequisites', to='events.registerableevent')),
                ('required_event', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('event', 'required_event'), name='events_prereq_key'), models.CheckConstraint(condition=models.Q(('event', models.F('required_event')), _negated=True), name='events_prereq_not_self')],
            },
        ),
        migrations.CreateModel(
            name='EventSlugAlias',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('slug', models.CharField(max_length=80)),
                ('retired_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('event', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='slug_aliases', to='events.registerableevent')),
                ('retired_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('slug',), name='events_alias_slug_key'), models.CheckConstraint(condition=models.Q(('slug__regex', '^[a-z0-9]+(-[a-z0-9]+)*$')), name='events_alias_slug_format')],
            },
        ),
        migrations.CreateModel(
            name='EventStaffAssignment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('EVENT_COORDINATOR', 'Event Coordinator'), ('VOLUNTEER', 'Volunteer')], max_length=20)),
                ('assigned_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('removed_at', models.DateTimeField(blank=True, null=True)),
                ('account', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('assigned_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='assignments', to='events.registerableevent')),
                ('removed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'indexes': [models.Index(condition=models.Q(('removed_at__isnull', True)), fields=['account'], name='events_assign_account_live_idx')],
                'constraints': [models.UniqueConstraint(condition=models.Q(('removed_at__isnull', True)), fields=('event', 'account'), name='events_assign_live_key'), models.CheckConstraint(condition=models.Q(('kind__in', ['EVENT_COORDINATOR', 'VOLUNTEER'])), name='events_assign_kind_valid'), models.CheckConstraint(condition=models.Q(models.Q(('removed_at__isnull', True), ('removed_by__isnull', True)), models.Q(('removed_at__isnull', False), ('removed_by__isnull', False)), _connector='OR'), name='events_assign_removal_complete'), models.CheckConstraint(condition=models.Q(('removed_at__isnull', True), ('removed_at__gte', models.F('assigned_at')), _connector='OR'), name='events_assign_removed_after')],
            },
        ),
        migrations.AddIndex(
            model_name='registerableevent',
            index=models.Index(condition=models.Q(('archived_at__isnull', True)), fields=['state'], name='events_event_state_live_idx'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.UniqueConstraint(fields=('ref',), name='events_event_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('ref__regex', '^EV-[0-9A-HJKMNP-TV-Z]{8}$')), name='events_event_ref_format'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.UniqueConstraint(fields=('slug',), name='events_event_slug_key'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('slug__regex', '^[a-z0-9]+(-[a-z0-9]+)*$')), name='events_event_slug_format'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('title', ''), _negated=True), name='events_event_title_not_empty'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('participation_mode__in', ['SOLO', 'TEAM'])), name='events_event_mode_valid'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('max_team_size__isnull', True), ('min_team_size__isnull', True), ('participation_mode', 'SOLO')), models.Q(('max_team_size__isnull', False), ('min_team_size__isnull', False), ('participation_mode', 'TEAM'), ('max_team_size__gte', 2), ('min_team_size__gte', 1), ('max_team_size__gte', models.F('min_team_size'))), _connector='OR'), name='events_event_team_sizes'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('fee_amount', 0), ('fee_type', 'FREE')), models.Q(('fee_amount__gt', 0), ('fee_type', 'PAID')), _connector='OR'), name='events_event_fee_valid'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('capacity_limit__isnull', True), ('capacity_limit__gte', 1), _connector='OR'), name='events_event_capacity_positive'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('places_reserved__gte', 0), ('places_taken__gte', 0)), name='events_event_counters_nonneg'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('capacity_limit__isnull', True), django.db.models.lookups.LessThanOrEqual(django.db.models.expressions.CombinedExpression(models.F('places_taken'), '+', models.F('places_reserved')), models.F('capacity_limit')), _connector='OR'), name='events_event_capacity_respected'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('base_coin_reward__gte', 0), ('winner_coin_reward__gte', 0)), name='events_event_rewards_nonneg'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('registration_opens_at__isnull', True), ('registration_closes_at__isnull', True), ('registration_opens_at__lt', models.F('registration_closes_at')), _connector='OR'), name='events_event_window_order'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('state__in', ['DRAFT', 'PUBLISHED', 'REGISTRATION_OPEN', 'REGISTRATION_CLOSED', 'LIVE', 'RESULTS_PENDING', 'ADMIN_FINALIZED', 'SETTLED'])), name='events_event_state_valid'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('state', 'DRAFT'), ('first_published_at__isnull', False), _connector='OR'), name='events_event_published_stamped'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('state', 'DRAFT'), ('category__isnull', False), _connector='OR'), name='events_event_category_when_public'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('allow_nmims', True), ('allow_external', True), _connector='OR'), name='events_event_some_participant_type'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('config_version__gte', 1), ('version__gte', 1)), name='events_event_versions_positive'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('archived_at__isnull', True), ('archived_by__isnull', True)), models.Q(('archived_at__isnull', False), ('archived_by__isnull', False)), _connector='OR'), name='events_event_archive_complete'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('archived_at__isnull', True), ('state__in', ['DRAFT', 'PUBLISHED']), _connector='OR'), name='events_event_archive_state'),
        ),
        migrations.AddConstraint(
            model_name='parentexhibit',
            constraint=models.UniqueConstraint(fields=('slug',), name='events_exhibit_slug_key'),
        ),
        migrations.AddConstraint(
            model_name='parentexhibit',
            constraint=models.CheckConstraint(condition=models.Q(('slug__regex', '^[a-z0-9]+(-[a-z0-9]+)*$')), name='events_exhibit_slug_format'),
        ),
        migrations.AddConstraint(
            model_name='parentexhibit',
            constraint=models.CheckConstraint(condition=models.Q(('title', ''), _negated=True), name='events_exhibit_title_not_empty'),
        ),
        migrations.AddConstraint(
            model_name='parentexhibit',
            constraint=models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='events_exhibit_version_positive'),
        ),
        migrations.AddConstraint(
            model_name='parentexhibit',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('archived_at__isnull', True), ('archived_by__isnull', True)), models.Q(('archived_at__isnull', False), ('archived_by__isnull', False)), _connector='OR'), name='events_exhibit_archive_complete'),
        ),
        migrations.AddIndex(
            model_name='scheduleslot',
            index=models.Index(fields=['event', 'day', 'starts_at'], name='events_slot_event_day_idx'),
        ),
        migrations.AddIndex(
            model_name='scheduleslot',
            index=models.Index(fields=['day'], name='events_slot_day_idx'),
        ),
        migrations.AddConstraint(
            model_name='scheduleslot',
            constraint=models.CheckConstraint(condition=models.Q(('ends_at__isnull', True), ('ends_at__gt', models.F('starts_at')), _connector='OR'), name='events_slot_end_after_start'),
        ),
        migrations.AddConstraint(
            model_name='scheduleslot',
            constraint=models.CheckConstraint(condition=models.Q(('venue__isnull', True), models.Q(('venue', ''), _negated=True), _connector='OR'), name='events_slot_venue_not_blank'),
        ),
        migrations.AddConstraint(
            model_name='scheduleslot',
            constraint=models.CheckConstraint(condition=models.Q(('note__isnull', True), models.Q(('note', ''), _negated=True), _connector='OR'), name='events_slot_note_not_blank'),
        ),
        migrations.RunSQL(TRIGGER_SQL, TRIGGER_REVERSE),
        migrations.RunSQL(ARRAY_CHECKS, ARRAY_CHECKS_REVERSE),
        migrations.RunPython(revoke_append_only_mutation, migrations.RunPython.noop),
    ]
