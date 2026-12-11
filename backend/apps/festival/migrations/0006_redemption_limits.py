# 4.12a RD-15 (docs/phase-4/4.12-REDEMPTION-CP0-PLAN.md section 4; NFR-SEC-8, SD-40, TB-54): the four
# Admin-editable redemption limits: scans and starts per participant, code misses per stall, one shared
# window. Additive and reversible; the existing singleton row takes the column defaults (nothing is seeded)
# and no history row is rewritten (4.2a precedent). Plain integer defaults, no composite key in this table.
#
# `festival_ps_values_positive` is generated from `SETTING_FIELDS`, so it is dropped and created again over the
# 27 integer columns. Reversing drops the new constraint, restores the 23-column one, then drops the columns.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0005_adjustment_threshold'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='platformsettings',
            name='festival_ps_values_positive',
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='redemption_code_misses_per_stall',
            field=models.IntegerField(db_default=30),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='redemption_limit_window_minutes',
            field=models.IntegerField(db_default=10),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='redemption_scans_per_participant',
            field=models.IntegerField(db_default=60),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='redemption_starts_per_participant',
            field=models.IntegerField(db_default=20),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('id_document_max_bytes__gt', 0), ('login_failure_window_minutes__gt', 0), ('login_failures_per_account__gt', 0), ('login_failures_per_ip__gt', 0), ('otp_cooldown_minutes__gt', 0), ('otp_max_failed_verifications__gt', 0), ('otp_request_window_minutes__gt', 0), ('otp_requests_per_window__gt', 0), ('otp_validity_minutes__gt', 0), ('public_image_reads_per_ip__gt', 0), ('public_read_window_minutes__gt', 0), ('public_reads_per_ip__gt', 0), ('redemption_code_misses_per_stall__gt', 0), ('redemption_hold_expiry_minutes__gt', 0), ('redemption_limit_window_minutes__gt', 0), ('redemption_scans_per_participant__gt', 0), ('redemption_starts_per_participant__gt', 0), ('reset_request_window_minutes__gt', 0), ('reset_requests_per_account__gt', 0), ('reset_requests_per_ip__gt', 0), ('reset_token_validity_minutes__gt', 0), ('session_inactivity_participant_minutes__gt', 0), ('session_inactivity_staff_minutes__gt', 0), ('setup_link_validity_hours__gt', 0), ('signup_window_minutes__gt', 0), ('signups_per_ip__gt', 0), ('temporary_password_validity_hours__gt', 0)), name='festival_ps_values_positive'),
        ),
    ]
