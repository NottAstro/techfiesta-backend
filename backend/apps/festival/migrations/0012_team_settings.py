# 4.6c1 TM-9 (docs/phase-4/4.6c-TEAMS-CP0-PLAN.md section 4; NFR-SEC-10, SD-40, TB-54; review M-1, M-7): the
# two Admin-editable team-member lookup limits (distinct keys one account may resolve per window, and the
# window in minutes). Additive and reversible; the existing singleton row takes the column defaults (nothing is
# seeded) and no history row is rewritten (4.2a precedent). Plain integer defaults.
#
# `festival_ps_values_positive` is generated from `SETTING_FIELDS`, so it is dropped and created again over
# all 36 integer columns of the merged SETTING_FIELDS (fields sorted); `festival_ps_team_lookup_range` bounds the two new ones (5 to 1,000
# lookups; 1 to 1,440 minutes). Reversing drops both constraints, restores the 34-column one, then drops the
# columns. The reverse refuses while either value differs from its default (TD-42), with IS DISTINCT FROM so a
# NULL cannot slip past (CADO-01).
#
# NUMBERING: renumbered 0010 -> 0012 at the merge of int/final (after 0011_announcement_settings); the
# constraint lists all 36 integer settings, sorted.

from django.db import migrations, models

DEFAULTS = {"team_lookups_per_account": 100, "team_lookup_window_minutes": 15}


def refuse_reverse_while_changed(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        for column, default in DEFAULTS.items():
            cursor.execute(
                f"SELECT EXISTS (SELECT 1 FROM festival_platformsettings WHERE {column} IS DISTINCT FROM %s)",
                [default],
            )
            if cursor.fetchone()[0]:
                raise RuntimeError(
                    f"Refusing to unapply festival.0012: {column} differs from its default (TD-42)."
                )


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0011_announcement_settings'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='platformsettings',
            name='festival_ps_values_positive',
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='team_lookup_window_minutes',
            field=models.IntegerField(db_default=15),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='team_lookups_per_account',
            field=models.IntegerField(db_default=100),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('accommodation_submission_window_minutes__gt', 0), ('accommodation_submissions_per_account__gt', 0), ('announcement_emails_per_minute__gt', 0), ('id_document_max_bytes__gt', 0), ('login_failure_window_minutes__gt', 0), ('login_failures_per_account__gt', 0), ('login_failures_per_ip__gt', 0), ('otp_cooldown_minutes__gt', 0), ('otp_max_failed_verifications__gt', 0), ('otp_request_window_minutes__gt', 0), ('otp_requests_per_window__gt', 0), ('otp_validity_minutes__gt', 0), ('payment_pending_timeout_minutes__gt', 0), ('public_image_reads_per_ip__gt', 0), ('public_read_window_minutes__gt', 0), ('public_reads_per_ip__gt', 0), ('redemption_code_misses_per_stall__gt', 0), ('redemption_hold_expiry_minutes__gt', 0), ('redemption_limit_window_minutes__gt', 0), ('redemption_scans_per_participant__gt', 0), ('redemption_starts_per_participant__gt', 0), ('registration_hold_minutes__gt', 0), ('reset_request_window_minutes__gt', 0), ('reset_requests_per_account__gt', 0), ('reset_requests_per_ip__gt', 0), ('reset_token_validity_minutes__gt', 0), ('session_inactivity_participant_minutes__gt', 0), ('session_inactivity_staff_minutes__gt', 0), ('setup_link_validity_hours__gt', 0), ('signup_window_minutes__gt', 0), ('signups_per_ip__gt', 0), ('team_lookup_window_minutes__gt', 0), ('team_lookups_per_account__gt', 0), ('temporary_password_validity_hours__gt', 0), ('topup_initiation_window_minutes__gt', 0), ('topup_initiations_per_participant__gt', 0)), name='festival_ps_values_positive'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('team_lookup_window_minutes__gte', 1), ('team_lookup_window_minutes__lte', 1440), ('team_lookups_per_account__gte', 5), ('team_lookups_per_account__lte', 1000)), name='festival_ps_team_lookup_range'),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_changed),
    ]
