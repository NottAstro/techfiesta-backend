# 4.7b1 AN-9 (docs/phase-4/4.7b1-ANNOUNCEMENTS-CP0-PLAN.md sections 3, 4): the announcement email rate
# (FR-CNT-11 "rate-controlled"). Additive and reversible; the existing singleton row takes the column default
# (nothing is seeded) and no history row is rewritten.
#
#   ALTER TABLE festival_platformsettings ADD COLUMN announcement_emails_per_minute integer NOT NULL DEFAULT 60;
#   ALTER TABLE festival_platformsettings ADD CONSTRAINT festival_ps_announcement_rate_range
#     CHECK (announcement_emails_per_minute >= 1 AND announcement_emails_per_minute <= 100);
#
# `festival_ps_values_positive` is dropped and created again over the 29 integer columns, in the SORTED order
# the model generates (as festival.0007). The range CHECK follows the festival.0005 pattern; the column has no
# NULL, so it cannot evaluate to NULL.
# RENUMBERED AT INTEGRATION: this was festival 0008 on the feature branch. It is 0011 now, depends on
# 0010_topup_settings, and its values_positive CHECK lists all 34 integer settings of the merged SETTING_FIELDS.

from django.db import migrations, models

DEFAULT_RATE = 60


def refuse_reverse_while_in_use(apps, schema_editor):
    """TD-42 style reverse guard (plan section 4): unapplying drops the column, which would silently lose a rate
    an Admin changed. It refuses while the value is not the default. The table is locked first, so nothing slips
    in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM festival_platformsettings "
            "WHERE announcement_emails_per_minute IS DISTINCT FROM %s)",
            [DEFAULT_RATE],
        )
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply festival.0011: the announcement email rate is not the default (TD-42)."
            )


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0010_topup_settings'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='platformsettings',
            name='festival_ps_values_positive',
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='announcement_emails_per_minute',
            field=models.IntegerField(db_default=60),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('accommodation_submission_window_minutes__gt', 0), ('accommodation_submissions_per_account__gt', 0), ('announcement_emails_per_minute__gt', 0), ('id_document_max_bytes__gt', 0), ('login_failure_window_minutes__gt', 0), ('login_failures_per_account__gt', 0), ('login_failures_per_ip__gt', 0), ('otp_cooldown_minutes__gt', 0), ('otp_max_failed_verifications__gt', 0), ('otp_request_window_minutes__gt', 0), ('otp_requests_per_window__gt', 0), ('otp_validity_minutes__gt', 0), ('payment_pending_timeout_minutes__gt', 0), ('public_image_reads_per_ip__gt', 0), ('public_read_window_minutes__gt', 0), ('public_reads_per_ip__gt', 0), ('redemption_code_misses_per_stall__gt', 0), ('redemption_hold_expiry_minutes__gt', 0), ('redemption_limit_window_minutes__gt', 0), ('redemption_scans_per_participant__gt', 0), ('redemption_starts_per_participant__gt', 0), ('registration_hold_minutes__gt', 0), ('reset_request_window_minutes__gt', 0), ('reset_requests_per_account__gt', 0), ('reset_requests_per_ip__gt', 0), ('reset_token_validity_minutes__gt', 0), ('session_inactivity_participant_minutes__gt', 0), ('session_inactivity_staff_minutes__gt', 0), ('setup_link_validity_hours__gt', 0), ('signup_window_minutes__gt', 0), ('signups_per_ip__gt', 0), ('temporary_password_validity_hours__gt', 0), ('topup_initiation_window_minutes__gt', 0), ('topup_initiations_per_participant__gt', 0)), name='festival_ps_values_positive'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('announcement_emails_per_minute__gte', 1), ('announcement_emails_per_minute__lte', 100)), name='festival_ps_announcement_rate_range'),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_in_use),
    ]
