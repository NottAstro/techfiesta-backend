# 4.13c addendum row A4 (owner, 17 December 2026): the gender options Male and Female exist after migration.
#
# * Seeded only when the option list is empty: an Admin's own list is never touched.
# * The intake mode is not changed and no other launch gate is satisfied by this.
# * The reverse removes the two rows only while they are exactly as seeded and they are the whole list. A
#   recorded gender or an application that uses one makes the DELETE fail on its foreign key. Options are
#   otherwise never deleted, so the owner-role reverse lifts that trigger for its own two rows only.

from django.db import migrations

SEED = (
    "INSERT INTO accommodation_genderoption (code, label, display_order, active, version) "
    "SELECT v.code, v.label, v.display_order, true, 1 "
    "FROM (VALUES ('MALE', 'Male', 1), ('FEMALE', 'Female', 2)) AS v (code, label, display_order) "
    "WHERE NOT EXISTS (SELECT 1 FROM accommodation_genderoption)"
)
_AS_SEEDED = (
    "(code, label, display_order, active, version) "
    "IN (('MALE', 'Male', 1, true, 1), ('FEMALE', 'Female', 2, true, 1))"
)


def unseed(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE accommodation_genderoption IN EXCLUSIVE MODE")
        cursor.execute(f"SELECT EXISTS (SELECT 1 FROM accommodation_genderoption WHERE NOT {_AS_SEEDED})")
        if cursor.fetchone()[0]:
            return  # changed by an Admin: left alone (0002's reverse then refuses)
        cursor.execute("ALTER TABLE accommodation_genderoption DISABLE TRIGGER accommodation_option_no_delete")
        cursor.execute(f"DELETE FROM accommodation_genderoption WHERE {_AS_SEEDED}")
        # The deferred foreign-key checks queued by the DELETE run now: PostgreSQL refuses ALTER TABLE
        # while any are pending.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
        cursor.execute("ALTER TABLE accommodation_genderoption ENABLE TRIGGER accommodation_option_no_delete")


class Migration(migrations.Migration):

    dependencies = [("accommodation", "0008_stay_times_city")]

    operations = [
        migrations.RunSQL(SEED, reverse_sql=migrations.RunSQL.noop),
        migrations.RunPython(migrations.RunPython.noop, unseed),
    ]
