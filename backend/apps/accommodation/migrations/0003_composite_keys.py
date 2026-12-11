# 4.13a1 (plan section 4; FR-DATA-15, TD-41 (a)): the composite foreign key of the accommodation tables.
#
# `accommodation_occupant_gender_fk`: an occupant's `gender_code` must equal its application's, so all the
# occupants of one application share one gender (FR-DATA-15). NOT DEFERRABLE and added after the unique
# constraint it points at (0002_booking), never by a parametrised default. The composite key from the payment link to
# the payment table (FR-DATA-3a) is here too (L-8: depends on payments 0002).
#
# The reverse refuses while any occupant exists (TD-42): dropping the key would leave the table without the
# rule that proves FR-DATA-15.

from django.db import migrations

FORWARD = [
    "ALTER TABLE accommodation_occupant ADD CONSTRAINT accommodation_occupant_gender_fk "
    "FOREIGN KEY (application_id, gender_code) REFERENCES accommodation_application (id, gender_code)",
    # FR-DATA-3a: a linked payment targets this application, with this target type.
    "ALTER TABLE accommodation_applicationpayment ADD CONSTRAINT accommodation_ap_payment_fk "
    "FOREIGN KEY (payment_id, target_type, application_id) "
    "REFERENCES payments_payment (id, target_type, target_id)",
]
REVERSE = [
    "ALTER TABLE accommodation_applicationpayment DROP CONSTRAINT accommodation_ap_payment_fk",
    "ALTER TABLE accommodation_occupant DROP CONSTRAINT accommodation_occupant_gender_fk",
]


def refuse_reverse_while_occupants_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE accommodation_occupant IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM accommodation_occupant)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply accommodation.0003: occupants exist (TD-42).")
        cursor.execute("LOCK TABLE accommodation_applicationpayment IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM accommodation_applicationpayment)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply accommodation.0003: payment links exist (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ("accommodation", "0002_booking"),
        ("payments", "0002_composite_keys"),
    ]

    operations = [
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_occupants_exist),
    ]
