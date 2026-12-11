# 4.13a1 (plan section 4; FR-DATA-15, TD-41 (a)): the composite foreign key of the accommodation tables.
#
# `accommodation_occupant_gender_fk`: an occupant's `gender_code` must equal its application's, so all the
# occupants of one application share one gender (FR-DATA-15). NOT DEFERRABLE and added after the unique
# constraint it points at (0001), never by a parametrised default. The composite key from the payment link to
# the payment table (FR-DATA-3a) is added with the payment handler (4.13a2), in the migration that depends on
# `payments`.
#
# The reverse refuses while any occupant exists (TD-42): dropping the key would leave the table without the
# rule that proves FR-DATA-15.

from django.db import migrations

FORWARD = [
    "ALTER TABLE accommodation_occupant ADD CONSTRAINT accommodation_occupant_gender_fk "
    "FOREIGN KEY (application_id, gender_code) REFERENCES accommodation_application (id, gender_code)",
]
REVERSE = ["ALTER TABLE accommodation_occupant DROP CONSTRAINT accommodation_occupant_gender_fk"]


def refuse_reverse_while_occupants_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE accommodation_occupant IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM accommodation_occupant)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply accommodation.0002: occupants exist (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ("accommodation", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_occupants_exist),
    ]
