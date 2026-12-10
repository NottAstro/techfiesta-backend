# 4.4a LG-13 (docs/phase-4/4.4-LEDGER-CP0-PLAN.md section 4; SD-114): the two coin settings. Additive and
# reversible; the existing singleton row takes the column defaults (nothing is seeded, DP-13), and no history
# row is rewritten.
#
# * `redemption_hold_expiry_minutes` (default 10; 1 to 525,600 in the service, TD-14) joins SETTING_FIELDS, so
#   `festival_ps_values_positive` is dropped and created again over the 23 integer columns.
# * `coin_expiry_at` is nullable (null = no coin expiry, FR-TOP-19b) with a range CHECK: from 2000-01-01 up to
#   (not including) 2100-01-01. Like 4.2a it has an integer `db_default` but no composite foreign key.
# Reversing drops the new constraints, restores the 22-column one, then drops the columns.

from datetime import UTC, datetime

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0003_public_read_limits'),
    ]

    operations = [
        migrations.AddField(
            model_name='platformsettings',
            name='redemption_hold_expiry_minutes',
            field=models.IntegerField(db_default=10),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='coin_expiry_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RemoveConstraint(
            model_name='platformsettings',
            name='festival_ps_values_positive',
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('id_document_max_bytes__gt', 0), ('login_failure_window_minutes__gt', 0), ('login_failures_per_account__gt', 0), ('login_failures_per_ip__gt', 0), ('otp_cooldown_minutes__gt', 0), ('otp_max_failed_verifications__gt', 0), ('otp_request_window_minutes__gt', 0), ('otp_requests_per_window__gt', 0), ('otp_validity_minutes__gt', 0), ('public_image_reads_per_ip__gt', 0), ('public_read_window_minutes__gt', 0), ('public_reads_per_ip__gt', 0), ('redemption_hold_expiry_minutes__gt', 0), ('reset_request_window_minutes__gt', 0), ('reset_requests_per_account__gt', 0), ('reset_requests_per_ip__gt', 0), ('reset_token_validity_minutes__gt', 0), ('session_inactivity_participant_minutes__gt', 0), ('session_inactivity_staff_minutes__gt', 0), ('setup_link_validity_hours__gt', 0), ('signup_window_minutes__gt', 0), ('signups_per_ip__gt', 0), ('temporary_password_validity_hours__gt', 0)), name='festival_ps_values_positive'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('coin_expiry_at__isnull', True), models.Q(('coin_expiry_at__gte', datetime(2000, 1, 1, 0, 0, tzinfo=UTC)), ('coin_expiry_at__lt', datetime(2100, 1, 1, 0, 0, tzinfo=UTC))), _connector='OR'), name='festival_ps_coin_expiry_range'),
        ),
    ]
