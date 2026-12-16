# 4.9b (ED-14, FR-CHL-11e, FR-CHL-14, FR-CNT-13; docs/phase-4/4.8d-e-4.9-CP0-PLAN.md section 3.2): the minimum
# usable challenge window, the daily allowance and the reminder lead. Additive: the existing singleton row takes
# the column defaults and no history row is rewritten. `festival_ps_values_positive` is dropped and created
# again over all 39 integer columns. The reverse refuses while any of the three differs from its default (TD-42).

from django.db import migrations, models

DEFAULTS = {
    "challenge_min_window_minutes": 60,
    "challenge_daily_allowance": 1,
    "challenge_reminder_minutes": 60,
}


def refuse_reverse_while_changed(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        for column, default in DEFAULTS.items():
            cursor.execute(
                f"SELECT EXISTS (SELECT 1 FROM festival_platformsettings WHERE {column} IS DISTINCT FROM %s)",  # noqa: S608
                [default],
            )
            if cursor.fetchone()[0]:
                raise RuntimeError(
                    f"Refusing to unapply festival.0014: {column} differs from its default (TD-42)."
                )


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0013_leaderboard_name_display'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='platformsettings',
            name='festival_ps_values_positive',
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='challenge_daily_allowance',
            field=models.IntegerField(db_default=1),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='challenge_min_window_minutes',
            field=models.IntegerField(db_default=60),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='challenge_reminder_minutes',
            field=models.IntegerField(db_default=60),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('accommodation_submission_window_minutes__gt', 0), ('accommodation_submissions_per_account__gt', 0), ('announcement_emails_per_minute__gt', 0), ('challenge_daily_allowance__gt', 0), ('challenge_min_window_minutes__gt', 0), ('challenge_reminder_minutes__gt', 0), ('id_document_max_bytes__gt', 0), ('login_failure_window_minutes__gt', 0), ('login_failures_per_account__gt', 0), ('login_failures_per_ip__gt', 0), ('otp_cooldown_minutes__gt', 0), ('otp_max_failed_verifications__gt', 0), ('otp_request_window_minutes__gt', 0), ('otp_requests_per_window__gt', 0), ('otp_validity_minutes__gt', 0), ('payment_pending_timeout_minutes__gt', 0), ('public_image_reads_per_ip__gt', 0), ('public_read_window_minutes__gt', 0), ('public_reads_per_ip__gt', 0), ('redemption_code_misses_per_stall__gt', 0), ('redemption_hold_expiry_minutes__gt', 0), ('redemption_limit_window_minutes__gt', 0), ('redemption_scans_per_participant__gt', 0), ('redemption_starts_per_participant__gt', 0), ('registration_hold_minutes__gt', 0), ('reset_request_window_minutes__gt', 0), ('reset_requests_per_account__gt', 0), ('reset_requests_per_ip__gt', 0), ('reset_token_validity_minutes__gt', 0), ('session_inactivity_participant_minutes__gt', 0), ('session_inactivity_staff_minutes__gt', 0), ('setup_link_validity_hours__gt', 0), ('signup_window_minutes__gt', 0), ('signups_per_ip__gt', 0), ('team_lookup_window_minutes__gt', 0), ('team_lookups_per_account__gt', 0), ('temporary_password_validity_hours__gt', 0), ('topup_initiation_window_minutes__gt', 0), ('topup_initiations_per_participant__gt', 0)), name='festival_ps_values_positive'),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_changed),
    ]
