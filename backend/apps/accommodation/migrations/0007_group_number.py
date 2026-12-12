# 4.13b (docs/phase-4/4.13b-WARDEN-EXPORT-CP0-PLAN.md section 4; FR-ACM-21, FR-ACM-22, FR-ACM-25): the permanent
# group number of a confirmed application, so a delta file's group numbers match the full list the warden holds.
#
# * `accommodation_application.group_no`: NULL until the application first enters CONFIRMED, then set once from
#   the sequence `accommodation_group_no_seq` by a BEFORE trigger, never changed, never reused (a rejection
#   keeps it). Applications that are CONFIRMED or COMPLETED when this migration runs are numbered in
#   `confirmed_at, id` order, before any constraint or trigger below exists.
# * CHECK `accommodation_app_group_no_shape`: a CONFIRMED or COMPLETED row has a number, and a number implies a
#   confirmation time. Both branches test the nullable columns with IS [NOT] NULL, so the CHECK cannot be NULL.
# * The partial unique index is a non-key index (4.4b M-1), so setting the number is a non-key UPDATE and the
#   Tx-P `FOR NO KEY UPDATE` lock stays compatible with it.
# * The trigger `accommodation_group_no_guard` runs after 0002's application guard (its name sorts after it)
#   and refuses a number on INSERT and any change of a number once set.
# * The runtime role gets USAGE on the sequence (`nextval` inside the invoker-rights trigger). `reconcile
#   privileges` grants it again after every migrate.
# * The reverse is the last operation's: it locks the table and refuses a number outside CONFIRMED and COMPLETED
#   (impossible by the CHECK; kept for symmetry, TD-42), then drops the trigger, index, CHECK, column and
#   sequence. Numbers are derived data: re-running the forward migration numbers the rows again.

from django.conf import settings
from django.db import migrations, models

CREATE_SEQUENCE = ["CREATE SEQUENCE accommodation_group_no_seq AS integer START 1 NO CYCLE"]
DROP_SEQUENCE = ["DROP SEQUENCE accommodation_group_no_seq"]

BACKFILL = [
    # row_number(), not nextval() in the select list: PostgreSQL may evaluate nextval before the ORDER BY.
    "UPDATE accommodation_application a SET group_no = s.n FROM ("
    "SELECT id, row_number() OVER (ORDER BY confirmed_at, id) AS n FROM accommodation_application "
    "WHERE state IN ('CONFIRMED', 'COMPLETED')) s WHERE a.id = s.id",
    "SELECT setval('accommodation_group_no_seq', "
    "COALESCE((SELECT max(group_no) FROM accommodation_application), 0) + 1, false)",
]

CHECK = (
    "ALTER TABLE accommodation_application ADD CONSTRAINT accommodation_app_group_no_shape CHECK ("
    "(state NOT IN ('CONFIRMED', 'COMPLETED') OR group_no IS NOT NULL) "
    "AND (group_no IS NULL OR (group_no >= 1 AND confirmed_at IS NOT NULL)))"
)
INDEX = (
    "CREATE UNIQUE INDEX accommodation_app_group_no_key ON accommodation_application (group_no) "
    "WHERE group_no IS NOT NULL"
)

GUARD_FUNCTION = """
CREATE FUNCTION accommodation_group_no_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.group_no IS NOT NULL THEN
            RAISE EXCEPTION 'a group number is assigned when an application is confirmed'
                USING ERRCODE = 'restrict_violation', CONSTRAINT = 'accommodation_app_group_no_immutable';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.group_no IS NULL AND NEW.state = 'CONFIRMED' AND OLD.state <> 'CONFIRMED' THEN
        NEW.group_no := nextval('accommodation_group_no_seq');
    ELSIF NEW.group_no IS DISTINCT FROM OLD.group_no THEN
        RAISE EXCEPTION 'a group number is set once and never changed'
            USING ERRCODE = 'restrict_violation', CONSTRAINT = 'accommodation_app_group_no_immutable';
    END IF;
    RETURN NEW;
END;
$$
"""
GUARD_TRIGGER = (
    "CREATE TRIGGER accommodation_group_no_guard BEFORE INSERT OR UPDATE ON accommodation_application "
    "FOR EACH ROW EXECUTE FUNCTION accommodation_group_no_guard()"
)

FORWARD = [*BACKFILL, CHECK, INDEX, GUARD_FUNCTION, GUARD_TRIGGER]
REVERSE = [
    "DROP TRIGGER accommodation_group_no_guard ON accommodation_application",
    "DROP FUNCTION accommodation_group_no_guard()",
    "DROP INDEX accommodation_app_group_no_key",
    "ALTER TABLE accommodation_application DROP CONSTRAINT accommodation_app_group_no_shape",
]


def grant_sequence(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    statement = sql.SQL("GRANT USAGE ON SEQUENCE {seq} TO {app}").format(
        seq=sql.Identifier("accommodation_group_no_seq"), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
    )
    with connection.cursor() as cursor:
        cursor.execute(statement.as_string(connection.connection))


def lock_and_check_on_reverse(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE accommodation_application IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM accommodation_application "
            "WHERE group_no IS NOT NULL AND state NOT IN ('CONFIRMED', 'COMPLETED', 'REJECTED'))"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply accommodation.0007: a group number is on a bad row (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ("accommodation", "0006_welfare_access_note"),
    ]

    operations = [
        migrations.RunSQL(CREATE_SEQUENCE, reverse_sql=DROP_SEQUENCE),
        migrations.AddField(
            model_name="application",
            name="group_no",
            field=models.IntegerField(null=True),
        ),
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
        migrations.RunPython(grant_sequence, migrations.RunPython.noop),
        # Last forward operation, first in reverse (TD-42): lock, then check, before anything is dropped.
        migrations.RunPython(migrations.RunPython.noop, lock_and_check_on_reverse),
    ]
