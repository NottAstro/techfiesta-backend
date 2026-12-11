# 4.6a1 CK-13 / A-M3 (docs/phase-4/4.6a-CHECKOUT-CP0-PLAN.md section 4; adoption section 4): the unpaid
# registration hold, `registration_hold_minutes` (default 20; 5 to 1,440). Additive and reversible. The column
# joins SETTING_FIELDS, so `festival_ps_values_positive` is dropped and created again over the 29 integer
# columns, and the range CHECK `festival_ps_registration_hold_range` is added (the 0005 pattern; both bounds
# are NOT NULL-safe because the column is NOT NULL).
# NUMBERING: renumbered 0006 -> 0008 at integration (4.12a holds 0006, 4.5 holds 0007). Reverse: refuses while
# the value differs from 20 or any order exists
# (TD-42), with the tables locked first.

from django.db import migrations, models

ORDER_TABLE = "registrations_registrationorder"


def refuse_reverse_while_in_use(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        cursor.execute("SELECT registration_hold_minutes FROM festival_platformsettings WHERE id = 1")
        row = cursor.fetchone()
        if row is not None and row[0] != 20:
            raise RuntimeError(
                "Refusing to unapply festival.0006: registration_hold_minutes is not the default 20 (TD-42)."
            )
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{ORDER_TABLE}"])
        if cursor.fetchone()[0]:
            cursor.execute(f"LOCK TABLE {ORDER_TABLE} IN SHARE MODE")
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {ORDER_TABLE})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply festival.0006: {ORDER_TABLE} holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0007_payment_settings'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='platformsettings',
            name='festival_ps_values_positive',
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='registration_hold_minutes',
            field=models.IntegerField(db_default=20),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('id_document_max_bytes__gt', 0), ('login_failure_window_minutes__gt', 0), ('login_failures_per_account__gt', 0), ('login_failures_per_ip__gt', 0), ('otp_cooldown_minutes__gt', 0), ('otp_max_failed_verifications__gt', 0), ('otp_request_window_minutes__gt', 0), ('otp_requests_per_window__gt', 0), ('otp_validity_minutes__gt', 0), ('payment_pending_timeout_minutes__gt', 0), ('public_image_reads_per_ip__gt', 0), ('public_read_window_minutes__gt', 0), ('public_reads_per_ip__gt', 0), ('redemption_code_misses_per_stall__gt', 0), ('redemption_hold_expiry_minutes__gt', 0), ('redemption_limit_window_minutes__gt', 0), ('redemption_scans_per_participant__gt', 0), ('redemption_starts_per_participant__gt', 0), ('registration_hold_minutes__gt', 0), ('reset_request_window_minutes__gt', 0), ('reset_requests_per_account__gt', 0), ('reset_requests_per_ip__gt', 0), ('reset_token_validity_minutes__gt', 0), ('session_inactivity_participant_minutes__gt', 0), ('session_inactivity_staff_minutes__gt', 0), ('setup_link_validity_hours__gt', 0), ('signup_window_minutes__gt', 0), ('signups_per_ip__gt', 0), ('temporary_password_validity_hours__gt', 0)), name='festival_ps_values_positive'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('registration_hold_minutes__gte', 5), ('registration_hold_minutes__lte', 1440)), name='festival_ps_registration_hold_range'),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_in_use),
    ]
