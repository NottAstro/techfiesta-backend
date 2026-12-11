# 4.13a AC-16 (docs/phase-4/4.13-ACCOMMODATION-CP0-PLAN.md section 4; NFR-SEC-8, SD-40, TB-54): the two
# Admin-editable accommodation submission limits (submissions per account, one window). Additive and
# reversible; the existing singleton row takes the column defaults (nothing is seeded) and no history row is
# rewritten (4.2a precedent). Plain integer defaults, no composite key in this table.
#
# `festival_ps_values_positive` is generated from `SETTING_FIELDS`, so it is dropped and created again over
# the 25 integer columns. Reversing drops the new constraint, restores the 23-column one, then drops the
# columns. The reverse refuses while either value differs from its default (TD-42): an Admin's change would
# be lost silently.
#
# Numbered 0008 on the feature branch (the coordinator renumbers it to 0009 at integration) `wip/4.13-accommodation`; renumbered on the integration leaf (SD-117).

from django.db import migrations, models

DEFAULTS = {"accommodation_submissions_per_account": 10, "accommodation_submission_window_minutes": 60}


def refuse_reverse_while_changed(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        for column, default in DEFAULTS.items():
            cursor.execute(
                f"SELECT EXISTS (SELECT 1 FROM festival_platformsettings WHERE {column} <> %s)", [default]
            )
            if cursor.fetchone()[0]:
                raise RuntimeError(
                    f"Refusing to unapply festival.0008: {column} differs from its default (TD-42)."
                )


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0008_registration_hold'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='platformsettings',
            name='festival_ps_values_positive',
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='accommodation_submission_window_minutes',
            field=models.IntegerField(db_default=60),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='accommodation_submissions_per_account',
            field=models.IntegerField(db_default=10),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('accommodation_submission_window_minutes__gt', 0), ('accommodation_submissions_per_account__gt', 0), ('id_document_max_bytes__gt', 0), ('login_failure_window_minutes__gt', 0), ('login_failures_per_account__gt', 0), ('login_failures_per_ip__gt', 0), ('otp_cooldown_minutes__gt', 0), ('otp_max_failed_verifications__gt', 0), ('otp_request_window_minutes__gt', 0), ('otp_requests_per_window__gt', 0), ('otp_validity_minutes__gt', 0), ('payment_pending_timeout_minutes__gt', 0), ('public_image_reads_per_ip__gt', 0), ('public_read_window_minutes__gt', 0), ('public_reads_per_ip__gt', 0), ('redemption_code_misses_per_stall__gt', 0), ('redemption_hold_expiry_minutes__gt', 0), ('redemption_limit_window_minutes__gt', 0), ('redemption_scans_per_participant__gt', 0), ('redemption_starts_per_participant__gt', 0), ('registration_hold_minutes__gt', 0), ('reset_request_window_minutes__gt', 0), ('reset_requests_per_account__gt', 0), ('reset_requests_per_ip__gt', 0), ('reset_token_validity_minutes__gt', 0), ('session_inactivity_participant_minutes__gt', 0), ('session_inactivity_staff_minutes__gt', 0), ('setup_link_validity_hours__gt', 0), ('signup_window_minutes__gt', 0), ('signups_per_ip__gt', 0), ('temporary_password_validity_hours__gt', 0)), name='festival_ps_values_positive'),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_changed),
    ]
