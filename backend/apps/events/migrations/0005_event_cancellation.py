# Slice 4.6d1 (event cancellation core; plan 4.6d section 4, RL-2): the terminal cancellation marker on the
# event, guarded in the database. The columns, CHECKs and index are Django operations; the trigger is RunSQL.
# The reverse refuses while any event is cancelled (TD-42), and runs first.

import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
from django.conf import settings
from django.db import migrations, models

# Each statement is passed whole (a list, not one script): nothing splits the `$$` function body.
GUARD_SQL = [
    """
CREATE FUNCTION events_cancellation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.cancelled_at IS NOT NULL OR NEW.cancellation_completed_at IS NOT NULL THEN
      RAISE EXCEPTION 'an event cannot be created cancelled' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF OLD.cancelled_at IS NULL THEN
    -- the marker is set once, as a whole (the CHECK keeps the three columns together), and never completed
    -- in the same statement
    IF NEW.cancellation_completed_at IS NOT NULL THEN
      RAISE EXCEPTION 'events_registerableevent.cancellation_completed_at needs the cancellation marker first'
        USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.cancelled_at IS DISTINCT FROM OLD.cancelled_at
     OR NEW.cancelled_by_id IS DISTINCT FROM OLD.cancelled_by_id
     OR NEW.cancel_reason IS DISTINCT FROM OLD.cancel_reason THEN
    RAISE EXCEPTION 'the cancellation marker of events_registerableevent is terminal'
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.state IS DISTINCT FROM OLD.state
     OR NEW.archived_at IS DISTINCT FROM OLD.archived_at
     OR NEW.archived_by_id IS DISTINCT FROM OLD.archived_by_id THEN
    RAISE EXCEPTION 'a cancelled event keeps its state and is never archived'
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF OLD.cancellation_completed_at IS NOT NULL
     AND NEW.cancellation_completed_at IS DISTINCT FROM OLD.cancellation_completed_at THEN
    RAISE EXCEPTION 'events_registerableevent.cancellation_completed_at is set once'
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $$""",
    """
CREATE TRIGGER events_cancellation_guard
  BEFORE INSERT OR UPDATE OF cancelled_at, cancelled_by_id, cancel_reason, cancellation_completed_at,
    state, archived_at, archived_by_id ON events_registerableevent
  FOR EACH ROW EXECUTE FUNCTION events_cancellation_guard()
""",
]
GUARD_REVERSE = [
    "DROP TRIGGER events_cancellation_guard ON events_registerableevent",
    "DROP FUNCTION events_cancellation_guard()",
]
# Last operation, so it runs first in reverse: the marker cannot be dropped while any event is cancelled.
REFUSE_WHILE_CANCELLED = [
    "LOCK TABLE events_registerableevent IN SHARE MODE",
    """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM events_registerableevent WHERE cancelled_at IS NOT NULL) THEN
    RAISE EXCEPTION 'events 0005 cannot be reversed while an event is cancelled';
  END IF;
END $$""",
]


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0004_coin_reward_bound'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='registerableevent',
            name='cancel_reason',
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='registerableevent',
            name='cancellation_completed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='registerableevent',
            name='cancelled_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='registerableevent',
            name='cancelled_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddIndex(
            model_name='registerableevent',
            index=models.Index(condition=models.Q(('cancellation_completed_at__isnull', True), ('cancelled_at__isnull', False)), fields=['id'], name='events_event_cancel_open_idx'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(models.Q(('cancelled_at__isnull', True), ('cancelled_by__isnull', True)), models.Q(('cancelled_at__isnull', False), ('cancelled_by__isnull', False)), _connector='OR'), models.Q(models.Q(('cancelled_at__isnull', True), ('cancel_reason__isnull', True)), models.Q(('cancelled_at__isnull', False), ('cancel_reason__isnull', False)), _connector='OR')), name='events_event_cancel_complete'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('cancelled_at__isnull', True), ('state__in', ('PUBLISHED', 'REGISTRATION_OPEN', 'REGISTRATION_CLOSED', 'LIVE')), _connector='OR'), name='events_event_cancel_state'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('cancellation_completed_at__isnull', True), models.Q(('cancelled_at__isnull', False), ('cancellation_completed_at__gte', models.F('cancelled_at'))), _connector='OR'), name='events_event_cancel_done'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('cancelled_at__isnull', True), ('archived_at__isnull', True), _connector='OR'), name='events_event_cancel_not_archived'),
        ),
        migrations.AddConstraint(
            model_name='registerableevent',
            constraint=models.CheckConstraint(condition=models.Q(('cancel_reason__isnull', True), models.Q(django.db.models.lookups.GreaterThanOrEqual(django.db.models.functions.text.Length('cancel_reason'), 1), django.db.models.lookups.LessThanOrEqual(django.db.models.functions.text.Length('cancel_reason'), 500)), _connector='OR'), name='events_event_cancel_reason_len'),
        ),
        migrations.RunSQL(GUARD_SQL, GUARD_REVERSE),
        migrations.RunSQL(migrations.RunSQL.noop, REFUSE_WHILE_CANCELLED),
    ]
