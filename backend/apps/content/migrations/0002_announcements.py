# 4.7b1 (docs/phase-4/4.7b1-ANNOUNCEMENTS-CP0-PLAN.md section 4; AN-2, AN-3, AN-7 to AN-10, AN-13): the
# announcement and its one email dispatch.
#
# * Triggers (every role, the owner included) make both tables DELETE- and TRUNCATE-proof; keep `ref`,
#   `created_by` and `created_at` fixed; freeze an unpublished announcement completely (AN-3: terminal);
#   let `published_at` change only while it is NULL or in the future; keep `email_dispatch` and `event`
#   fixed once a dispatch exists; and require every update to raise `version` by exactly one. The dispatch
#   keeps its snapshot, audience, rate, correlation id, start time and announcement fixed, allows only the
#   state edges FANNING_OUT to QUEUED or CANCELLED and QUEUED to CANCELLED, and never lowers a counter or the
#   cursor (AN-9, AN-13).
# * Every CHECK tests `IS [NOT] NULL` explicitly where a column is nullable (a NULL must never pass one).
# * The reverse refuses while either table holds a row (TD-42), after locking both.
# * No append-only privilege change: both tables take the runtime role's ordinary DML; the triggers refuse
#   DELETE.

import django.db.models.deletion
import django.db.models.functions.datetime
import django.db.models.functions.text
import django.db.models.lookups
from django.conf import settings
from django.db import migrations, models


GUARDS = [
    """
CREATE FUNCTION content_announcement_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
        RAISE EXCEPTION 'announcements are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.ref IS DISTINCT FROM OLD.ref OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at OR NEW.id IS DISTINCT FROM OLD.id THEN
        RAISE EXCEPTION 'an announcement reference, creator and creation time never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.unpublished_at IS NOT NULL THEN
        RAISE EXCEPTION 'an unpublished announcement can no longer change' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.published_at IS DISTINCT FROM OLD.published_at
       AND OLD.published_at IS NOT NULL AND OLD.published_at <= statement_timestamp() THEN
        RAISE EXCEPTION 'a published announcement keeps its publication time' USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.email_dispatch IS DISTINCT FROM OLD.email_dispatch OR NEW.event_id IS DISTINCT FROM OLD.event_id)
       AND EXISTS (SELECT 1 FROM content_announcementdispatch WHERE announcement_id = OLD.id) THEN
        RAISE EXCEPTION 'the email setting and the event scope are fixed once the email started'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.version IS DISTINCT FROM OLD.version + 1 THEN
        RAISE EXCEPTION 'each announcement update raises the version by one' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
""",
    """
CREATE FUNCTION content_dispatch_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
        RAISE EXCEPTION 'announcement dispatches are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id OR NEW.announcement_id IS DISTINCT FROM OLD.announcement_id
       OR NEW.correlation_id IS DISTINCT FROM OLD.correlation_id OR NEW.title IS DISTINCT FROM OLD.title
       OR NEW.body IS DISTINCT FROM OLD.body OR NEW.severity IS DISTINCT FROM OLD.severity
       OR NEW.audience IS DISTINCT FROM OLD.audience OR NEW.rate_per_minute IS DISTINCT FROM OLD.rate_per_minute
       OR NEW.started_at IS DISTINCT FROM OLD.started_at THEN
        RAISE EXCEPTION 'a dispatch keeps its snapshot, audience, rate and identity'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state IS DISTINCT FROM OLD.state AND NOT (
           (OLD.state = 'FANNING_OUT' AND NEW.state IN ('QUEUED', 'CANCELLED'))
        OR (OLD.state = 'QUEUED' AND NEW.state = 'CANCELLED')) THEN
        RAISE EXCEPTION 'a dispatch only moves forward' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.queued_count < OLD.queued_count OR NEW.suppressed_count < OLD.suppressed_count
       OR (OLD.cursor_account_id IS NOT NULL
           AND (NEW.cursor_account_id IS NULL OR NEW.cursor_account_id < OLD.cursor_account_id)) THEN
        RAISE EXCEPTION 'dispatch counters and the cursor never decrease' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
""",
    "CREATE TRIGGER content_announcement_guard BEFORE UPDATE OR DELETE ON content_announcement "
    "FOR EACH ROW EXECUTE FUNCTION content_announcement_guard()",
    "CREATE TRIGGER content_announcement_no_truncate BEFORE TRUNCATE ON content_announcement "
    "FOR EACH STATEMENT EXECUTE FUNCTION content_announcement_guard()",
    "CREATE TRIGGER content_dispatch_guard BEFORE UPDATE OR DELETE ON content_announcementdispatch "
    "FOR EACH ROW EXECUTE FUNCTION content_dispatch_guard()",
    "CREATE TRIGGER content_dispatch_no_truncate BEFORE TRUNCATE ON content_announcementdispatch "
    "FOR EACH STATEMENT EXECUTE FUNCTION content_dispatch_guard()",
]
DROP_GUARDS = [
    "DROP TRIGGER content_dispatch_no_truncate ON content_announcementdispatch",
    "DROP TRIGGER content_dispatch_guard ON content_announcementdispatch",
    "DROP TRIGGER content_announcement_no_truncate ON content_announcement",
    "DROP TRIGGER content_announcement_guard ON content_announcement",
    "DROP FUNCTION content_dispatch_guard()",
    "DROP FUNCTION content_announcement_guard()",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42: the reverse drops both tables, so it refuses while either holds a row. Both are locked first,
    so no request slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE content_announcement, content_announcementdispatch IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM content_announcement) "
            "OR EXISTS (SELECT 1 FROM content_announcementdispatch)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply content.0002: announcements exist (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ('content', '0001_initial'),
        ('events', '0002_current_config_fk'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Announcement',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('title', models.CharField(max_length=150)),
                ('body', models.TextField()),
                ('severity', models.CharField(choices=[('INFO', 'Info'), ('IMPORTANT', 'Important'), ('URGENT', 'Urgent')], max_length=9)),
                ('published_at', models.DateTimeField(blank=True, null=True)),
                ('expires_at', models.DateTimeField(blank=True, null=True)),
                ('is_pinned', models.BooleanField()),
                ('email_dispatch', models.BooleanField()),
                ('email_acknowledged_at', models.DateTimeField(blank=True, null=True)),
                ('unpublished_at', models.DateTimeField(blank=True, null=True)),
                ('unpublish_reason', models.TextField(blank=True, null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('version', models.IntegerField()),
                ('created_by', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('event', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent')),
                ('unpublished_by', models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('updated_by', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='AnnouncementDispatch',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('correlation_id', models.UUIDField()),
                ('title', models.CharField(max_length=150)),
                ('body', models.TextField()),
                ('severity', models.CharField(max_length=9)),
                ('audience', models.CharField(choices=[('ALL_PARTICIPANTS', 'All Participants')], max_length=20)),
                ('rate_per_minute', models.IntegerField()),
                ('state', models.CharField(choices=[('FANNING_OUT', 'Fanning Out'), ('QUEUED', 'Queued'), ('CANCELLED', 'Cancelled')], max_length=12)),
                ('cursor_account_id', models.BigIntegerField(blank=True, null=True)),
                ('queued_count', models.IntegerField()),
                ('suppressed_count', models.IntegerField()),
                ('started_at', models.DateTimeField()),
                ('fanned_out_at', models.DateTimeField(blank=True, null=True)),
                ('cancelled_at', models.DateTimeField(blank=True, null=True)),
                ('announcement', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='content.announcement')),
            ],
        ),
        migrations.AddIndex(
            model_name='announcement',
            index=models.Index(models.OrderBy(models.F('is_pinned'), descending=True), models.OrderBy(models.F('published_at'), descending=True), models.OrderBy(models.F('id'), descending=True), condition=models.Q(('published_at__isnull', False), ('unpublished_at__isnull', True)), name='content_ann_active_idx'),
        ),
        migrations.AddIndex(
            model_name='announcement',
            index=models.Index(condition=models.Q(('email_dispatch', True), ('unpublished_at__isnull', True)), fields=['published_at', 'id'], name='content_ann_due_email_idx'),
        ),
        migrations.AddIndex(
            model_name='announcement',
            index=models.Index(condition=models.Q(('event__isnull', False)), fields=['event'], name='content_ann_event_idx'),
        ),
        migrations.AddConstraint(
            model_name='announcement',
            constraint=models.UniqueConstraint(fields=('ref',), name='content_ann_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='announcement',
            constraint=models.CheckConstraint(condition=models.Q(('ref__regex', '^AN-[0-9A-HJKMNP-TV-Z]{8}$')), name='content_ann_ref_format'),
        ),
        migrations.AddConstraint(
            model_name='announcement',
            constraint=models.CheckConstraint(condition=models.Q(django.db.models.lookups.GreaterThanOrEqual(django.db.models.functions.text.Length(django.db.models.functions.text.Trim('title')), 2), django.db.models.lookups.LessThanOrEqual(django.db.models.functions.text.Length('title'), 150), models.Q(('title__contains', '=?'), _negated=True), django.db.models.lookups.GreaterThanOrEqual(django.db.models.functions.text.Length('body'), 1), django.db.models.lookups.LessThanOrEqual(django.db.models.functions.text.Length('body'), 5000)), name='content_ann_text'),
        ),
        migrations.AddConstraint(
            model_name='announcement',
            constraint=models.CheckConstraint(condition=models.Q(('severity__in', ['INFO', 'IMPORTANT', 'URGENT'])), name='content_ann_severity'),
        ),
        migrations.AddConstraint(
            model_name='announcement',
            constraint=models.CheckConstraint(condition=models.Q(('expires_at__isnull', True), models.Q(('published_at__isnull', False), ('expires_at__gt', models.F('published_at'))), ('published_at__isnull', True), _connector='OR'), name='content_ann_window'),
        ),
        migrations.AddConstraint(
            model_name='announcement',
            constraint=models.CheckConstraint(condition=models.Q(('email_dispatch', False), ('email_acknowledged_at__isnull', False), _connector='OR'), name='content_ann_email_ack'),
        ),
        migrations.AddConstraint(
            model_name='announcement',
            constraint=models.CheckConstraint(condition=models.Q(('email_dispatch', False), ('event__isnull', True), _connector='OR'), name='content_ann_email_scope_4_7b1'),
        ),
        migrations.AddConstraint(
            model_name='announcement',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('unpublish_reason__isnull', True), ('unpublished_at__isnull', True), ('unpublished_by__isnull', True)), models.Q(('published_at__isnull', False), ('unpublish_reason__isnull', False), ('unpublished_at__isnull', False), ('unpublished_by__isnull', False), models.Q(django.db.models.lookups.Exact(django.db.models.functions.text.Trim('unpublish_reason'), ''), _negated=True)), _connector='OR'), name='content_ann_unpublish_shape'),
        ),
        migrations.AddConstraint(
            model_name='announcement',
            constraint=models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='content_ann_version_positive'),
        ),
        migrations.AddConstraint(
            model_name='announcementdispatch',
            constraint=models.UniqueConstraint(fields=('announcement',), name='content_dispatch_announcement_key'),
        ),
        migrations.AddConstraint(
            model_name='announcementdispatch',
            constraint=models.UniqueConstraint(fields=('correlation_id',), name='content_dispatch_correlation_key'),
        ),
        migrations.AddConstraint(
            model_name='announcementdispatch',
            constraint=models.CheckConstraint(condition=models.Q(('audience__in', ['ALL_PARTICIPANTS']), ('rate_per_minute__gte', 1), ('rate_per_minute__lte', 100), ('queued_count__gte', 0), ('suppressed_count__gte', 0), ('severity__in', ['INFO', 'IMPORTANT', 'URGENT']), ('state__in', ['FANNING_OUT', 'QUEUED', 'CANCELLED']), models.Q(models.Q(('state', 'QUEUED'), _negated=True), ('fanned_out_at__isnull', False), _connector='OR'), models.Q(models.Q(('cancelled_at__isnull', False), ('state', 'CANCELLED')), models.Q(models.Q(('state', 'CANCELLED'), _negated=True), ('cancelled_at__isnull', True)), _connector='OR')), name='content_dispatch_shape'),
        ),
        migrations.RunSQL(sql=GUARDS, reverse_sql=DROP_GUARDS),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
