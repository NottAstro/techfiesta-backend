# 4.12b2 (docs/phase-4/SMALL-SLICES-4.6b2-4.7b2-4.11a2-4.12b2-CP0-PLAN.md §D.2; ED-C16, O-2, O-6).
#
# * Adds `redemption_stalloperator`: Admin-made, stall-scoped Volunteer operator assignments with at most
#   one live row per Volunteer (`redemption_operator_one_live` partial unique index).
# * Adds `NOT VALID` CHECK `redemption_operator_required` on `redemption_redemption`: enforced for every
#   new confirmation (`operator_account_id IS NOT NULL`) while preserving historical NULL rows confirmed
#   before 4.12b2 (FR-RDM-12d fallback).
# * Trigger `redemption_stalloperator_guard`: no DELETE or TRUNCATE; identity columns immutable; `ended_*`
#   transitions from NULL to a value at most once (restrict_violation).
# * Reverse guard (TD-42; last operation, runs first in reverse): LOCK both tables IN SHARE MODE; refuse
#   unapply while any `redemption_stalloperator` row exists or any redemption has `operator_account_id`.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

CHECKS = [
    (
        "redemption_stalloperator",
        "redemption_operator_ref_format",
        "ref ~ '^SO-[0-9A-HJKMNP-TV-Z]{8}$'",
    ),
    (
        "redemption_stalloperator",
        "redemption_operator_reasons",
        "char_length(btrim(assign_reason)) BETWEEN 1 AND 2000",
    ),
    (
        "redemption_stalloperator",
        "redemption_operator_end_shape",
        "(ended_at IS NULL AND ended_by_id IS NULL AND end_reason IS NULL) "
        "OR (ended_at IS NOT NULL AND ended_by_id IS NOT NULL AND end_reason IS NOT NULL "
        "AND char_length(btrim(end_reason)) BETWEEN 1 AND 2000 AND ended_at >= assigned_at)",
    ),
]

OPERATOR_REQUIRED_ADD = (
    "ALTER TABLE redemption_redemption ADD CONSTRAINT redemption_operator_required "
    "CHECK (state <> 'CONFIRMED' OR operator_account_id IS NOT NULL) NOT VALID"
)
OPERATOR_REQUIRED_DROP = (
    "ALTER TABLE redemption_redemption DROP CONSTRAINT IF EXISTS redemption_operator_required"
)

CREATE_OPERATOR_GUARD = """
CREATE FUNCTION redemption_stalloperator_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'redemption: stall operators are never deleted'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.vendor_id, NEW.account_id, NEW.assigned_by_id,
           NEW.assigned_at, NEW.assign_reason)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.ref, OLD.vendor_id, OLD.account_id, OLD.assigned_by_id,
           OLD.assigned_at, OLD.assign_reason)
    THEN
        RAISE EXCEPTION 'redemption: stall operator identity columns are immutable'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.ended_at IS NOT NULL
       AND ROW(NEW.ended_at, NEW.ended_by_id, NEW.end_reason)
           IS DISTINCT FROM
           ROW(OLD.ended_at, OLD.ended_by_id, OLD.end_reason)
    THEN
        RAISE EXCEPTION 'redemption: a stall operator assignment ends once'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

TRIGGERS = [
    CREATE_OPERATOR_GUARD,
    "CREATE TRIGGER redemption_stalloperator_guard BEFORE UPDATE OR DELETE ON redemption_stalloperator "
    "FOR EACH ROW EXECUTE FUNCTION redemption_stalloperator_guard()",
    "CREATE TRIGGER redemption_stalloperator_no_truncate BEFORE TRUNCATE ON redemption_stalloperator "
    "FOR EACH STATEMENT EXECUTE FUNCTION redemption_refuse_change()",
]

DROP_TRIGGERS = [
    "DROP TRIGGER IF EXISTS redemption_stalloperator_no_truncate ON redemption_stalloperator",
    "DROP TRIGGER IF EXISTS redemption_stalloperator_guard ON redemption_stalloperator",
    "DROP FUNCTION IF EXISTS redemption_stalloperator_guard()",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42: never unapply while operator rows exist or any redemption stamps `operator_account_id`."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE redemption_stalloperator, redemption_redemption IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM redemption_stalloperator)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply redemption.0003: redemption_stalloperator holds rows.")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM redemption_redemption WHERE operator_account_id IS NOT NULL)")
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply redemption.0003: redemption_redemption holds operator_account_id."
            )


class Migration(migrations.Migration):
    atomic = True

    dependencies = [
        ("redemption", "0002_composite_keys"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="StallOperator",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("ref", models.CharField(max_length=11)),
                ("assigned_at", models.DateTimeField()),
                ("assign_reason", models.TextField()),
                ("ended_at", models.DateTimeField(null=True)),
                ("end_reason", models.TextField(null=True)),  # noqa: DJ001
                (
                    "account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "assigned_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "ended_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "vendor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="redemption.vendor",
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="stalloperator",
            constraint=models.UniqueConstraint(fields=("ref",), name="redemption_operator_ref_key"),
        ),
        migrations.AddConstraint(
            model_name="stalloperator",
            constraint=models.UniqueConstraint(
                condition=models.Q(("ended_at__isnull", True)),
                fields=("account",),
                name="redemption_operator_one_live",
            ),
        ),
        migrations.AddIndex(
            model_name="stalloperator",
            index=models.Index(fields=["vendor", "ended_at"], name="redemption_operator_vendor_idx"),
        ),
        migrations.RunSQL(
            sql=[
                f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({expression})"
                for table, name, expression in CHECKS
            ],
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.RunSQL(sql=OPERATOR_REQUIRED_ADD, reverse_sql=OPERATOR_REQUIRED_DROP),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
