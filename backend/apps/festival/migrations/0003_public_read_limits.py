# 4.2a CS-9 (plan section 4, review M-4; SD-112): the three Admin-editable public-content read limits (NFR-SEC-8,
# TB-54). Additive and reversible; the existing singleton row takes the column defaults (nothing is seeded,
# DP-13), and no history row is rewritten: version 1 keeps its original 19 keys.
#
# `festival_ps_values_positive` is generated from `SETTING_FIELDS`, so it is dropped and created again over the
# 22 integer columns. Reversing drops the new constraint, restores the 19-column one, then drops the columns.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0002_festival_configuration'),
    ]

    operations = [
        migrations.AddField(
            model_name='platformsettings',
            name='public_reads_per_ip',
            field=models.IntegerField(db_default=6000),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='public_image_reads_per_ip',
            field=models.IntegerField(db_default=20000),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='public_read_window_minutes',
            field=models.IntegerField(db_default=1),
        ),
        migrations.RemoveConstraint(
            model_name='platformsettings',
            name='festival_ps_values_positive',
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('id_document_max_bytes__gt', 0), ('login_failure_window_minutes__gt', 0), ('login_failures_per_account__gt', 0), ('login_failures_per_ip__gt', 0), ('otp_cooldown_minutes__gt', 0), ('otp_max_failed_verifications__gt', 0), ('otp_request_window_minutes__gt', 0), ('otp_requests_per_window__gt', 0), ('otp_validity_minutes__gt', 0), ('public_image_reads_per_ip__gt', 0), ('public_read_window_minutes__gt', 0), ('public_reads_per_ip__gt', 0), ('reset_request_window_minutes__gt', 0), ('reset_requests_per_account__gt', 0), ('reset_requests_per_ip__gt', 0), ('reset_token_validity_minutes__gt', 0), ('session_inactivity_participant_minutes__gt', 0), ('session_inactivity_staff_minutes__gt', 0), ('setup_link_validity_hours__gt', 0), ('signup_window_minutes__gt', 0), ('signups_per_ip__gt', 0), ('temporary_password_validity_hours__gt', 0)), name='festival_ps_values_positive'),
        ),
    ]
