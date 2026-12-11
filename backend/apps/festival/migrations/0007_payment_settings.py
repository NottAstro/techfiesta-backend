# 4.5 PY-18 (docs/phase-4/4.5-PAYMENTS-CP0-PLAN.md section 4; docs/phase-4/4.5-4.6a-CP0-ADOPTION.md section 3 item 5):
# the payment pending timeout (FR-PAY-11, FR-CFG-12 "Payment pending timeout"). Additive and reversible; the
# existing singleton row takes the column default (nothing is seeded) and no history row is rewritten.
#
#   ALTER TABLE festival_platformsettings ADD COLUMN payment_pending_timeout_minutes integer NOT NULL DEFAULT 30;
#   ALTER TABLE festival_platformsettings ADD CONSTRAINT festival_ps_payment_timeout_range
#     CHECK (payment_pending_timeout_minutes >= 5 AND payment_pending_timeout_minutes <= 1440);
#
# `festival_ps_values_positive` is dropped and created again over the 24 integer columns (as festival.0004).
# The range CHECK follows the festival.0005 pattern; the column has no NULL, so it cannot evaluate to NULL.
# NOTE for integration: the coordinator renumbers this file (4.12a holds festival.0006).

from django.db import migrations, models

DEFAULT_TIMEOUT = 30


def refuse_reverse_while_in_use(apps, schema_editor):
    """TD-42 style reverse guard (4.5 adoption section 3 item 5): unapplying drops the column, which would
    silently lose a timeout an Admin changed and the policy the payments were judged against. It refuses while
    the value is not the default or any payment exists. `payments` depends on this migration, so its tables
    are normally gone already; each is checked only if it exists. The tables are locked first, so nothing
    slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM festival_platformsettings "
            "WHERE payment_pending_timeout_minutes <> %s)",
            [DEFAULT_TIMEOUT],
        )
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply festival.0006: the payment pending timeout is not the default (TD-42)."
            )
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", ["public.payments_payment"])
        if cursor.fetchone()[0]:
            cursor.execute("LOCK TABLE payments_payment IN SHARE MODE")
            cursor.execute("SELECT EXISTS (SELECT 1 FROM payments_payment)")
            if cursor.fetchone()[0]:
                raise RuntimeError("Refusing to unapply festival.0006: payments_payment holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0006_redemption_limits'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='platformsettings',
            name='festival_ps_values_positive',
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='payment_pending_timeout_minutes',
            field=models.IntegerField(db_default=30),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('id_document_max_bytes__gt', 0), ('login_failure_window_minutes__gt', 0), ('login_failures_per_account__gt', 0), ('login_failures_per_ip__gt', 0), ('otp_cooldown_minutes__gt', 0), ('otp_max_failed_verifications__gt', 0), ('otp_request_window_minutes__gt', 0), ('otp_requests_per_window__gt', 0), ('otp_validity_minutes__gt', 0), ('payment_pending_timeout_minutes__gt', 0), ('public_image_reads_per_ip__gt', 0), ('public_read_window_minutes__gt', 0), ('public_reads_per_ip__gt', 0), ('redemption_code_misses_per_stall__gt', 0), ('redemption_hold_expiry_minutes__gt', 0), ('redemption_limit_window_minutes__gt', 0), ('redemption_scans_per_participant__gt', 0), ('redemption_starts_per_participant__gt', 0), ('reset_request_window_minutes__gt', 0), ('reset_requests_per_account__gt', 0), ('reset_requests_per_ip__gt', 0), ('reset_token_validity_minutes__gt', 0), ('session_inactivity_participant_minutes__gt', 0), ('session_inactivity_staff_minutes__gt', 0), ('setup_link_validity_hours__gt', 0), ('signup_window_minutes__gt', 0), ('signups_per_ip__gt', 0), ('temporary_password_validity_hours__gt', 0)), name='festival_ps_values_positive'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('payment_pending_timeout_minutes__gte', 5), ('payment_pending_timeout_minutes__lte', 1440)), name='festival_ps_payment_timeout_range'),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_in_use),
    ]
