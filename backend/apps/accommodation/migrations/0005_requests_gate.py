# 4.13a CADO-06 (owner access policy, 11 December): REQUESTS mode (PR #4's hostel request) also collects
# medical, accessibility and emergency-contact text, so it gets the same launch gate as BOOKING for its sensitive
# fields: `intake_mode = 'REQUESTS'` needs a privacy-approval reference and a retention period. A CHECK, so no
# writer can bypass the service. The reverse drops it; no rows are touched, so nothing needs guarding.

from django.db import migrations

FORWARD = [
    "ALTER TABLE accommodation_settings ADD CONSTRAINT accommodation_settings_requests_complete "
    "CHECK (intake_mode <> 'REQUESTS' OR (btrim(privacy_approval_ref) <> '' "
    "AND welfare_retention_days IS NOT NULL))",
]
REVERSE = ["ALTER TABLE accommodation_settings DROP CONSTRAINT accommodation_settings_requests_complete"]


class Migration(migrations.Migration):

    dependencies = [
        ("accommodation", "0004_welfare"),
    ]

    operations = [
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
    ]
