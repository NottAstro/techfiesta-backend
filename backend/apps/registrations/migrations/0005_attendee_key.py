# 4.6e (plan 4.6e section 4): the attendee key, `(id, event_id, participant_id)`, the target of the composite
# foreign keys of `attendance_attendancerecord` (4.6e) and of 4.6f's `FinalisationAward`. A UNIQUE constraint
# (its index is not partial: the three columns never change, the guard of 0001 refuses it). It is its own
# migration, so either slice can be built first; 4.6e owns it and 4.6f adds no copy.
#
# Reverse drops the constraint; the database refuses while a foreign key still references it.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("registrations", "0004_confirmation"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="registration",
            constraint=models.UniqueConstraint(
                fields=("id", "event", "participant"), name="registrations_registration_attendee_key"
            ),
        ),
    ]
