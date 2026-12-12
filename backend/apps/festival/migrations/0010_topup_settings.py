# 4.11a TU-4, TU-6, TU-15 (docs/phase-4/4.11a-TOPUPS-CP0-PLAN.md section 4; docs/phase-4/4.6b-4.11a-CP0-ADOPTION.md
# L-5, L-6): the top-up settings. Additive and reversible. Nothing is seeded: the rate and the two limits are
# nullable (unset = top-ups closed, no minimum, no maximum), the two rate-limit settings take their column
# defaults, and no history row is rewritten (a snapshot taken before this migration lacks the keys and reads as
# null).
#
#   ALTER TABLE festival_platformsettings
#     ADD COLUMN topup_coins_per_rupee integer NULL,                              -- FR-TOP-1, 2
#     ADD COLUMN topup_min_amount_paise bigint NULL,                              -- FR-TOP-6, B-05
#     ADD COLUMN topup_max_total_paise bigint NULL,                               -- FR-TOP-6, TB-60
#     ADD COLUMN topup_initiations_per_participant integer NOT NULL DEFAULT 10,   -- NFR-SEC-8, TU-15
#     ADD COLUMN topup_initiation_window_minutes integer NOT NULL DEFAULT 60;
#   ALTER TABLE festival_platformsettings
#     ADD CONSTRAINT festival_ps_topup_rate_range
#       CHECK (topup_coins_per_rupee IS NULL OR topup_coins_per_rupee BETWEEN 1 AND 10000),
#     ADD CONSTRAINT festival_ps_topup_amounts CHECK (
#           (topup_min_amount_paise IS NULL OR (topup_min_amount_paise BETWEEN 100 AND 1000000000
#                                               AND topup_min_amount_paise % 100 = 0))
#       AND (topup_max_total_paise IS NULL OR (topup_max_total_paise BETWEEN 100 AND 1000000000
#                                              AND topup_max_total_paise % 100 = 0))
#       AND (topup_min_amount_paise IS NULL OR topup_max_total_paise IS NULL
#            OR topup_min_amount_paise <= topup_max_total_paise));
#
# `festival_ps_values_positive` is dropped and created again over the SETTING_FIELDS of the integration leaf
# (the festival.0004 pattern). The Q(...) fields below are in exactly the SORTED order the model generates
# (`topup_initiation_window_minutes` sorts before `topup_initiations_per_participant`): `dd6fa86` showed that
# any other order is a spurious migration. Every branch tests its nullable column with IS NULL.
#
# RENUMBERED AT INTEGRATION (CADO-01, CADO-02): this was festival 0008 on the feature branch. It is 0010 now,
# depends on 0009_accommodation_limits, and its values_positive CHECK lists all 33 integer settings of the
# merged SETTING_FIELDS (adoption L-5).

import django.db.models.functions.math
import django.db.models.lookups
from django.db import migrations, models

DEFAULTS = {"topup_initiations_per_participant": 10, "topup_initiation_window_minutes": 60}
NULLABLE = ("topup_coins_per_rupee", "topup_min_amount_paise", "topup_max_total_paise")


def refuse_reverse_while_in_use(apps, schema_editor):
    """TD-42 style (adoption L-6): unapplying drops the columns, which would silently lose a rate or a limit an
    Admin set and the policy the top-ups were judged against. It refuses while any of the five differs from
    its default (`IS DISTINCT FROM`, so a NULL is never skipped) or any top-up exists. `topups` depends on this
    migration, so its table is normally gone already; it is checked only if it exists. The tables are locked
    first, so nothing slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    differs = " OR ".join(
        [f"{name} IS NOT NULL" for name in NULLABLE]
        + [f"{name} IS DISTINCT FROM {default}" for name, default in DEFAULTS.items()]
    )
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE festival_platformsettings IN SHARE MODE")
        cursor.execute(f"SELECT EXISTS (SELECT 1 FROM festival_platformsettings WHERE {differs})")  # noqa: S608
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply festival.0010: a top-up setting is not its default (TD-42).")
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", ["public.topups_topup"])
        if cursor.fetchone()[0]:
            cursor.execute("LOCK TABLE topups_topup IN SHARE MODE")
            cursor.execute("SELECT EXISTS (SELECT 1 FROM topups_topup)")
            if cursor.fetchone()[0]:
                raise RuntimeError("Refusing to unapply festival.0010: topups_topup holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ('festival', '0009_accommodation_limits'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='platformsettings',
            name='festival_ps_values_positive',
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='topup_coins_per_rupee',
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='topup_initiation_window_minutes',
            field=models.IntegerField(db_default=60),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='topup_initiations_per_participant',
            field=models.IntegerField(db_default=10),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='topup_max_total_paise',
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='platformsettings',
            name='topup_min_amount_paise',
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('accommodation_submission_window_minutes__gt', 0), ('accommodation_submissions_per_account__gt', 0), ('id_document_max_bytes__gt', 0), ('login_failure_window_minutes__gt', 0), ('login_failures_per_account__gt', 0), ('login_failures_per_ip__gt', 0), ('otp_cooldown_minutes__gt', 0), ('otp_max_failed_verifications__gt', 0), ('otp_request_window_minutes__gt', 0), ('otp_requests_per_window__gt', 0), ('otp_validity_minutes__gt', 0), ('payment_pending_timeout_minutes__gt', 0), ('public_image_reads_per_ip__gt', 0), ('public_read_window_minutes__gt', 0), ('public_reads_per_ip__gt', 0), ('redemption_code_misses_per_stall__gt', 0), ('redemption_hold_expiry_minutes__gt', 0), ('redemption_limit_window_minutes__gt', 0), ('redemption_scans_per_participant__gt', 0), ('redemption_starts_per_participant__gt', 0), ('registration_hold_minutes__gt', 0), ('reset_request_window_minutes__gt', 0), ('reset_requests_per_account__gt', 0), ('reset_requests_per_ip__gt', 0), ('reset_token_validity_minutes__gt', 0), ('session_inactivity_participant_minutes__gt', 0), ('session_inactivity_staff_minutes__gt', 0), ('setup_link_validity_hours__gt', 0), ('signup_window_minutes__gt', 0), ('signups_per_ip__gt', 0), ('temporary_password_validity_hours__gt', 0), ('topup_initiation_window_minutes__gt', 0), ('topup_initiations_per_participant__gt', 0)), name='festival_ps_values_positive'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(('topup_coins_per_rupee__isnull', True), models.Q(('topup_coins_per_rupee__gte', 1), ('topup_coins_per_rupee__lte', 10000)), _connector='OR'), name='festival_ps_topup_rate_range'),
        ),
        migrations.AddConstraint(
            model_name='platformsettings',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('topup_min_amount_paise__isnull', True), models.Q(('topup_min_amount_paise__gte', 100), ('topup_min_amount_paise__lte', 1000000000), django.db.models.lookups.Exact(django.db.models.functions.math.Mod(models.F('topup_min_amount_paise'), 100), 0)), _connector='OR'), models.Q(('topup_max_total_paise__isnull', True), models.Q(('topup_max_total_paise__gte', 100), ('topup_max_total_paise__lte', 1000000000), django.db.models.lookups.Exact(django.db.models.functions.math.Mod(models.F('topup_max_total_paise'), 100), 0)), _connector='OR'), models.Q(('topup_min_amount_paise__isnull', True), ('topup_max_total_paise__isnull', True), ('topup_min_amount_paise__lte', models.F('topup_max_total_paise')), _connector='OR')), name='festival_ps_topup_amounts'),
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_in_use),
    ]
