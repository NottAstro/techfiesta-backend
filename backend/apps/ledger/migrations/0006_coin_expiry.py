# 4.11b (docs/phase-4/4.11b-EXPIRY-CP0-PLAN.md section 2; FR-TOP-17, 18, 20; ED-12, ED-C6).
#
# * Three tables: `ledger_expirycohort` (an Admin cohort by stored attributes: ED-C6), `ledger_expiryrun` (one
#   application of an expiry, the scheduled global sweep or an applied cohort) and `ledger_holdexpirymark` (a
#   hold that was ACTIVE when a run swept its participant: ED-12). Cohorts and marks are never changed or deleted
#   (the 0001 trigger function `ledger_refuse_change` guards them for every role); a run moves only forward and
#   is never deleted (it is the record of what was expired and why).
# * `ledger_entry_linked_shape` (frozen text in 0005) is replaced: an EXPIRY may link the release, stock return
#   or bonus it follows and then carries the source type `after`; the sweep's own EXPIRY has no link and no
#   `after` source. Every other type is as in 0005. Added NOT VALID and then VALIDATEd (a brief lock, then a
#   scan that blocks no write), as 0005 did; no EXPIRY row carries a link before this slice, so it validates.
# * `ledger_entry_one_linked_expiry`: at most one linked EXPIRY per linked entry (partial unique index).
# * Reverse: refuses while an EXPIRY, a run, a cohort or a mark exists (TD-42), after locking the tables.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

NEW_CHECK = (
    "(type IN ('EXPIRY') AND ((linked_entry_id IS NULL) = (source_type <> 'after')) "
    "OR type NOT IN ('EXPIRY') "
    "AND (type IN ('PREDICTION_BONUS', 'PREDICTION_LOSS', 'REDEMPTION_DEBIT', 'PREDICTION_RETURN', "
    "'REDEMPTION_RETURN', 'TOPUP_REVERSAL', 'REVERSAL', 'ADJUSTMENT')) = (linked_entry_id IS NOT NULL)) "
    "AND (linked_entry_id IS NULL OR linked_entry_id <> id)"
)
OLD_CHECK = (
    "(type IN ('PREDICTION_BONUS', 'PREDICTION_LOSS', 'REDEMPTION_DEBIT', 'PREDICTION_RETURN', "
    "'REDEMPTION_RETURN', 'TOPUP_REVERSAL', 'REVERSAL', 'ADJUSTMENT')) = (linked_entry_id IS NOT NULL) "
    "AND (linked_entry_id IS NULL OR linked_entry_id <> id)"
)

ENTRY_FORWARD = [
    "ALTER TABLE ledger_ledgerentry DROP CONSTRAINT ledger_entry_linked_shape",
    f"ALTER TABLE ledger_ledgerentry ADD CONSTRAINT ledger_entry_linked_shape CHECK ({NEW_CHECK}) NOT VALID",
    "ALTER TABLE ledger_ledgerentry VALIDATE CONSTRAINT ledger_entry_linked_shape",
    "CREATE UNIQUE INDEX ledger_entry_one_linked_expiry ON ledger_ledgerentry (linked_entry_id) "
    "WHERE type = 'EXPIRY'",
]
ENTRY_REVERSE = [
    "DROP INDEX ledger_entry_one_linked_expiry",
    "ALTER TABLE ledger_ledgerentry DROP CONSTRAINT ledger_entry_linked_shape",
    f"ALTER TABLE ledger_ledgerentry ADD CONSTRAINT ledger_entry_linked_shape CHECK ({OLD_CHECK}) NOT VALID",
    "ALTER TABLE ledger_ledgerentry VALIDATE CONSTRAINT ledger_entry_linked_shape",
]

TABLE_CHECKS = [
    "ALTER TABLE ledger_expirycohort ADD CONSTRAINT ledger_expcohort_shape CHECK ("
    "ref ~ '^XC-[0-9A-HJKMNP-TV-Z]{8}$' AND btrim(name) <> '' "
    "AND (participant_type IS NOT NULL OR campus_id IS NOT NULL) "
    "AND (participant_type IS NULL OR participant_type IN ('NMIMS', 'EXTERNAL')) "
    "AND (campus_id IS NULL OR participant_type = 'NMIMS'))",
    "ALTER TABLE ledger_expiryrun ADD CONSTRAINT ledger_exprun_text_shape CHECK ("
    "ref ~ '^XR-[0-9A-HJKMNP-TV-Z]{8}$' AND btrim(reason) <> '' AND char_length(reason) <= 2000 "
    "AND (kind = 'GLOBAL' OR requested_by_id IS NOT NULL) "
    "AND (state = 'RUNNING') = (completed_at IS NULL))",
]
CREATE_RUN_GUARD = """
CREATE FUNCTION ledger_exprun_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    -- L-2: a run moves forward only: a rising cursor, and one RUNNING -> DONE or SUPERSEDED step that sets
    -- the totals and the completion time. Nothing else about it ever changes.
    IF OLD.state <> 'RUNNING' THEN
        IF to_jsonb(NEW) IS DISTINCT FROM to_jsonb(OLD) THEN
            RAISE EXCEPTION 'a finished expiry run never changes' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.last_participant_id < OLD.last_participant_id
       OR NEW.state NOT IN ('RUNNING', 'DONE', 'SUPERSEDED')
       OR (to_jsonb(NEW) - '{state,last_participant_id,affected_count,total_expired,completed_at}'::text[])
          IS DISTINCT FROM
          (to_jsonb(OLD) - '{state,last_participant_id,affected_count,total_expired,completed_at}'::text[])
       OR (NEW.state = 'RUNNING' AND (NEW.affected_count IS DISTINCT FROM OLD.affected_count
            OR NEW.total_expired IS DISTINCT FROM OLD.total_expired
            OR NEW.completed_at IS DISTINCT FROM OLD.completed_at))
    THEN
        RAISE EXCEPTION 'an expiry run only moves its cursor forward and ends once'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

GUARDS = [
    CREATE_RUN_GUARD,
    "CREATE TRIGGER ledger_exprun_guard BEFORE UPDATE ON ledger_expiryrun "
    "FOR EACH ROW EXECUTE FUNCTION ledger_exprun_guard()",
    "CREATE TRIGGER ledger_expcohort_append_only BEFORE UPDATE OR DELETE ON ledger_expirycohort "
    "FOR EACH ROW EXECUTE FUNCTION ledger_refuse_change()",
    "CREATE TRIGGER ledger_expcohort_no_truncate BEFORE TRUNCATE ON ledger_expirycohort "
    "FOR EACH STATEMENT EXECUTE FUNCTION ledger_refuse_change()",
    "CREATE TRIGGER ledger_holdmark_append_only BEFORE UPDATE OR DELETE ON ledger_holdexpirymark "
    "FOR EACH ROW EXECUTE FUNCTION ledger_refuse_change()",
    "CREATE TRIGGER ledger_holdmark_no_truncate BEFORE TRUNCATE ON ledger_holdexpirymark "
    "FOR EACH STATEMENT EXECUTE FUNCTION ledger_refuse_change()",
    "CREATE TRIGGER ledger_exprun_no_delete BEFORE DELETE ON ledger_expiryrun "
    "FOR EACH ROW EXECUTE FUNCTION ledger_refuse_change()",
    "CREATE TRIGGER ledger_exprun_no_truncate BEFORE TRUNCATE ON ledger_expiryrun "
    "FOR EACH STATEMENT EXECUTE FUNCTION ledger_refuse_change()",
]
DROP_GUARDS = [
    "DROP TRIGGER ledger_exprun_guard ON ledger_expiryrun",
    "DROP FUNCTION ledger_exprun_guard()",
    "DROP TRIGGER ledger_exprun_no_truncate ON ledger_expiryrun",
    "DROP TRIGGER ledger_exprun_no_delete ON ledger_expiryrun",
    "DROP TRIGGER ledger_holdmark_no_truncate ON ledger_holdexpirymark",
    "DROP TRIGGER ledger_holdmark_append_only ON ledger_holdexpirymark",
    "DROP TRIGGER ledger_expcohort_no_truncate ON ledger_expirycohort",
    "DROP TRIGGER ledger_expcohort_append_only ON ledger_expirycohort",
]


_LINKED = [
    "ADJUSTMENT",
    "PREDICTION_BONUS",
    "PREDICTION_LOSS",
    "PREDICTION_RETURN",
    "REDEMPTION_DEBIT",
    "REDEMPTION_RETURN",
    "REVERSAL",
    "TOPUP_REVERSAL",
]
_OPT = ["EXPIRY"]
LINKED_SHAPE_STATE = models.Q(
    models.Q(
        models.Q(
            ("linked_entry__isnull", True),
            ("type__in", _OPT),
            models.Q(("source_type", "after"), _negated=True),
        ),
        models.Q(("linked_entry__isnull", False), ("source_type", "after"), ("type__in", _OPT)),
        models.Q(
            models.Q(("type__in", _OPT), _negated=True),
            models.Q(
                models.Q(("linked_entry__isnull", False), ("type__in", _LINKED)),
                models.Q(models.Q(("type__in", _LINKED), _negated=True), ("linked_entry__isnull", True)),
                _connector="OR",
            ),
        ),
        _connector="OR",
    ),
    models.Q(
        ("linked_entry__isnull", True),
        models.Q(("linked_entry", models.F("id")), _negated=True),
        _connector="OR",
    ),
)


def refuse_reverse_while_expiry_rows_exist(apps, schema_editor):
    """TD-42: the reverse drops the run, cohort and mark records and the link of a linked EXPIRY. Never while any
    exists; the tables are locked first so none slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "LOCK TABLE ledger_ledgerentry, ledger_expirycohort, ledger_expiryrun, ledger_holdexpirymark "
            "IN SHARE MODE"
        )
        for sql in (
            "SELECT EXISTS (SELECT 1 FROM ledger_ledgerentry WHERE type = 'EXPIRY')",
            "SELECT EXISTS (SELECT 1 FROM ledger_expirycohort)",
            "SELECT EXISTS (SELECT 1 FROM ledger_expiryrun)",
            "SELECT EXISTS (SELECT 1 FROM ledger_holdexpirymark)",
        ):
            cursor.execute(sql)
            if cursor.fetchone()[0]:
                raise RuntimeError("Refusing to unapply ledger.0006: an expiry record exists (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ("festival", "0004_coin_settings"),
        ("ledger", "0005_prediction_bonus_link"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ExpiryCohort",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ref", models.CharField(max_length=11)),
                ("name", models.CharField(max_length=100)),
                ("participant_type", models.CharField(max_length=16, null=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("campus", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="festival.campus")),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("ref",), name="ledger_expcohort_ref_key"),
                    models.UniqueConstraint(fields=("name",), name="ledger_expcohort_name_key"),
                ],
            },
        ),
        migrations.CreateModel(
            name="ExpiryRun",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ref", models.CharField(max_length=11)),
                ("kind", models.CharField(max_length=6)),
                ("expiry_at", models.DateTimeField(null=True)),
                ("state", models.CharField(max_length=10)),
                ("last_participant_id", models.BigIntegerField(default=0)),
                ("reason", models.TextField()),
                ("request_key", models.CharField(max_length=64, null=True)),
                ("request_hash", models.CharField(max_length=64, null=True)),
                ("preview_count", models.IntegerField(null=True)),
                ("preview_total", models.BigIntegerField(null=True)),
                ("affected_count", models.IntegerField(null=True)),
                ("total_expired", models.BigIntegerField(null=True)),
                ("correlation_id", models.UUIDField()),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("completed_at", models.DateTimeField(null=True)),
                ("cohort", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="ledger.expirycohort")),
                ("requested_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "indexes": [models.Index(condition=models.Q(("state", "RUNNING")), fields=["id"], name="ledger_exprun_running_idx")],
                "constraints": [
                    models.UniqueConstraint(fields=("ref",), name="ledger_exprun_ref_key"),
                    models.UniqueConstraint(condition=models.Q(("kind", "GLOBAL"), models.Q(("state", "SUPERSEDED"), _negated=True)), fields=("expiry_at",), name="ledger_exprun_global_key"),
                    models.UniqueConstraint(condition=models.Q(("request_key__isnull", False)), fields=("requested_by", "request_key"), name="ledger_exprun_request_key"),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                models.Q(("cohort__isnull", True), ("expiry_at__isnull", False), ("kind", "GLOBAL")),
                                models.Q(("cohort__isnull", False), ("expiry_at__isnull", True), ("kind", "COHORT")),
                                _connector="OR",
                            ),
                            ("state__in", ["DONE", "RUNNING", "SUPERSEDED"]),
                        ),
                        name="ledger_exprun_shape",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="HoldExpiryMark",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("hold", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="ledger.hold")),
                ("run", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="ledger.expiryrun")),
            ],
            options={
                "indexes": [models.Index(fields=["hold"], name="ledger_holdmark_hold_idx")],
                "constraints": [models.UniqueConstraint(fields=("hold", "run"), name="ledger_holdmark_key")],
            },
        ),
        migrations.RunSQL(sql=TABLE_CHECKS, reverse_sql=migrations.RunSQL.noop),
        migrations.RunSQL(sql=GUARDS, reverse_sql=DROP_GUARDS),
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(sql=ENTRY_FORWARD, reverse_sql=ENTRY_REVERSE)],
            state_operations=[
                migrations.RemoveConstraint(model_name="ledgerentry", name="ledger_entry_linked_shape"),
                migrations.AddConstraint(
                    model_name="ledgerentry",
                    constraint=models.CheckConstraint(
                        condition=LINKED_SHAPE_STATE,
                        name="ledger_entry_linked_shape",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="ledgerentry",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(("type", "EXPIRY")),
                        fields=("linked_entry",),
                        name="ledger_entry_one_linked_expiry",
                    ),
                ),
            ],
        ),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_expiry_rows_exist),
    ]
