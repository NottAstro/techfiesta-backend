# 4.13c addendum rows A1 and A3 (docs/phase-4/4.13c-ACCOMMODATION-AND-SIGNUP-ADDENDUM.md).
#
# * `accommodation_application.arrival_time`, `departure_time`: NULL only for applications made before this
#   migration (the service requires both). Both or neither.
# * The date CHECK now allows a same-day stay, and only with a later departure time.
# * A separate trigger keeps the two times as submitted (0002's guard lists its own columns).
# * `accommodation_occupantwelfare.travelling_from`: the city, in the purgeable table. NULL only for rows made
#   before this migration.
# * The reverse refuses while any time or city is stored, or any same-day stay exists (TD-42).

from django.db import migrations, models

OLD_DATES = (
    "ADD CONSTRAINT accommodation_app_dates CHECK (covered_first_night <= covered_last_night "
    "AND arrival_date >= covered_first_night AND arrival_date <= covered_last_night "
    "AND departure_date > arrival_date AND departure_date <= covered_last_night + 1 "
    "AND nights = departure_date - arrival_date)"
)
# Every branch over the nullable columns tests IS [NOT] NULL, so the CHECK cannot evaluate to NULL.
NEW_DATES = (
    "ADD CONSTRAINT accommodation_app_dates CHECK (covered_first_night <= covered_last_night "
    "AND arrival_date >= covered_first_night AND arrival_date <= covered_last_night "
    "AND (departure_date > arrival_date OR (departure_date = arrival_date "
    "AND arrival_time IS NOT NULL AND departure_time IS NOT NULL AND departure_time > arrival_time)) "
    "AND departure_date <= covered_last_night + 1 "
    "AND nights = departure_date - arrival_date), "
    "ADD CONSTRAINT accommodation_app_times CHECK ((arrival_time IS NULL) = (departure_time IS NULL))"
)

GUARD_FUNCTION = """
CREATE FUNCTION accommodation_stay_times_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF ROW(NEW.arrival_time, NEW.departure_time) IS DISTINCT FROM ROW(OLD.arrival_time, OLD.departure_time)
    THEN
        RAISE EXCEPTION 'an application keeps what it was submitted with' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

FORWARD = [
    "ALTER TABLE accommodation_application DROP CONSTRAINT accommodation_app_dates",
    "ALTER TABLE accommodation_application " + NEW_DATES,
    "ALTER TABLE accommodation_occupantwelfare ADD CONSTRAINT accommodation_welfare_city CHECK ("
    "travelling_from IS NULL OR char_length(btrim(travelling_from)) BETWEEN 2 AND 100)",
    GUARD_FUNCTION,
    "CREATE TRIGGER accommodation_stay_times_guard BEFORE UPDATE ON accommodation_application "
    "FOR EACH ROW EXECUTE FUNCTION accommodation_stay_times_guard()",
]
REVERSE = [
    "DROP TRIGGER accommodation_stay_times_guard ON accommodation_application",
    "DROP FUNCTION accommodation_stay_times_guard()",
    "ALTER TABLE accommodation_occupantwelfare DROP CONSTRAINT accommodation_welfare_city",
    "ALTER TABLE accommodation_application DROP CONSTRAINT accommodation_app_times",
    "ALTER TABLE accommodation_application DROP CONSTRAINT accommodation_app_dates",
    "ALTER TABLE accommodation_application " + OLD_DATES,
]


def refuse_reverse_while_values_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE accommodation_application, accommodation_occupantwelfare IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM accommodation_application WHERE arrival_time IS NOT NULL) "
            "OR EXISTS (SELECT 1 FROM accommodation_occupantwelfare WHERE travelling_from IS NOT NULL)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply accommodation.0008: stay times or cities exist (TD-42).")


class Migration(migrations.Migration):

    dependencies = [("accommodation", "0007_group_number")]

    operations = [
        migrations.AddField("application", "arrival_time", models.TimeField(null=True)),
        migrations.AddField("application", "departure_time", models.TimeField(null=True)),
        migrations.AddField("occupantwelfare", "travelling_from", models.CharField(max_length=100, null=True)),
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
        # Last forward operation, first in reverse (TD-42): lock, then check, before anything is dropped.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_values_exist),
    ]
