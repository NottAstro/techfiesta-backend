# 4.7b2 (docs/phase-4/SMALL-SLICES-4.6b2-4.7b2-4.11a2-4.12b2-CP0-PLAN.md §B.2; FR-CNT-9, V-5):
# event-scoped announcement email.
#
# * Drops 4.7b1's interim `content_ann_email_scope_4_7b1` CHECK on `Announcement`.
# * Adds `content_ann_id_event_key` UNIQUE (id, event_id) on `Announcement` as the composite-FK target.
# * Adds `event_id` (snapshot, nullable) and `EVENT_CONFIRMED` audience on `AnnouncementDispatch`, widens
#   `content_dispatch_shape`, adds `content_dispatch_audience_event`, and binds `(announcement_id, event_id)`
#   to `content_announcement (id, event_id)` via `content_dispatch_event_fk` (NOT DEFERRABLE MATCH SIMPLE).
# * Replaces `content_dispatch_guard()` so `event_id` joins the immutable snapshot columns.
# * Depends on `registrations.0010_roster_lock` for ordering only (no FK to `registrations`).
# * Reverse guard (TD-42; runs first in reverse): locks both tables IN SHARE MODE and refuses while any
#   dispatch has audience `EVENT_CONFIRMED`, or any announcement has `email_dispatch AND event_id IS NOT NULL`.

import django.db.models.deletion
from django.db import migrations, models

DISPATCH_GUARD_0002 = """
CREATE OR REPLACE FUNCTION content_dispatch_guard() RETURNS trigger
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
"""

DISPATCH_GUARD_0003 = """
CREATE OR REPLACE FUNCTION content_dispatch_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
        RAISE EXCEPTION 'announcement dispatches are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id OR NEW.announcement_id IS DISTINCT FROM OLD.announcement_id
       OR NEW.correlation_id IS DISTINCT FROM OLD.correlation_id OR NEW.title IS DISTINCT FROM OLD.title
       OR NEW.body IS DISTINCT FROM OLD.body OR NEW.severity IS DISTINCT FROM OLD.severity
       OR NEW.audience IS DISTINCT FROM OLD.audience OR NEW.event_id IS DISTINCT FROM OLD.event_id
       OR NEW.rate_per_minute IS DISTINCT FROM OLD.rate_per_minute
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
"""

ADD_EVENT_FK = (
    "ALTER TABLE content_announcementdispatch "
    "ADD CONSTRAINT content_dispatch_event_fk FOREIGN KEY (announcement_id, event_id) "
    "REFERENCES content_announcement (id, event_id)"
)
DROP_EVENT_FK = "ALTER TABLE content_announcementdispatch DROP CONSTRAINT content_dispatch_event_fk"


def refuse_reverse_while_event_email_exists(apps, schema_editor):
    """TD-42: reversing restores `content_ann_email_scope_4_7b1` and drops `event_id` on dispatches, so it
    refuses while any event-scoped email announcement or dispatch exists (locked IN SHARE MODE first)."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE content_announcement, content_announcementdispatch IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM content_announcementdispatch WHERE audience = 'EVENT_CONFIRMED') "
            "OR EXISTS (SELECT 1 FROM content_announcement WHERE email_dispatch AND event_id IS NOT NULL)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply content.0003: event-scoped announcement emails exist (TD-42)."
            )


class Migration(migrations.Migration):

    dependencies = [
        ("content", "0002_announcements"),
        ("registrations", "0010_roster_lock"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="announcement",
            name="content_ann_email_scope_4_7b1",
        ),
        migrations.AddConstraint(
            model_name="announcement",
            constraint=models.UniqueConstraint(fields=("id", "event"), name="content_ann_id_event_key"),
        ),
        migrations.AddField(
            model_name="announcementdispatch",
            name="event",
            field=models.ForeignKey(
                blank=True,
                db_constraint=False,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="events.registerableevent",
            ),
        ),
        migrations.AlterField(
            model_name="announcementdispatch",
            name="audience",
            field=models.CharField(
                choices=[("ALL_PARTICIPANTS", "All Participants"), ("EVENT_CONFIRMED", "Event Confirmed")],
                max_length=20,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="announcementdispatch",
            name="content_dispatch_shape",
        ),
        migrations.AddConstraint(
            model_name="announcementdispatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("audience__in", ["ALL_PARTICIPANTS", "EVENT_CONFIRMED"]),
                    ("rate_per_minute__gte", 1),
                    ("rate_per_minute__lte", 100),
                    ("queued_count__gte", 0),
                    ("suppressed_count__gte", 0),
                    ("severity__in", ["INFO", "IMPORTANT", "URGENT"]),
                    ("state__in", ["FANNING_OUT", "QUEUED", "CANCELLED"]),
                    models.Q(
                        models.Q(("state", "QUEUED"), _negated=True),
                        ("fanned_out_at__isnull", False),
                        _connector="OR",
                    ),
                    models.Q(
                        models.Q(("cancelled_at__isnull", False), ("state", "CANCELLED")),
                        models.Q(models.Q(("state", "CANCELLED"), _negated=True), ("cancelled_at__isnull", True)),
                        _connector="OR",
                    ),
                ),
                name="content_dispatch_shape",
            ),
        ),
        migrations.AddConstraint(
            model_name="announcementdispatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("audience", "ALL_PARTICIPANTS"), ("event__isnull", True)),
                    models.Q(("audience", "EVENT_CONFIRMED"), ("event__isnull", False)),
                    _connector="OR",
                ),
                name="content_dispatch_audience_event",
            ),
        ),
        migrations.RunSQL(
            sql=[ADD_EVENT_FK, DISPATCH_GUARD_0003],
            reverse_sql=[DISPATCH_GUARD_0002, DROP_EVENT_FK],
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_event_email_exists),
    ]
