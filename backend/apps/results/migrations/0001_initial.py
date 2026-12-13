# 4.6f (docs/phase-4/4.6f-RESULTS-CP0-PLAN.md section 4; RF-2): results, placements, finalisations and awards.
#
# * `EventResult`: one row per revision, `UNIQUE (event, revision)`, at most one current row per event
#   (`superseded_at IS NULL`), a reason on every revision (SD-106 (6)). Immutable except `superseded_at`
#   (NULL -> a time, once); never deleted (a trigger; the runtime role keeps UPDATE for that one column).
# * `ResultPlacement`: append-only by privilege (REVOKE UPDATE, DELETE, TRUNCATE for the runtime role, in this
#   migration's transaction). Composite foreign keys: the placement's (result, event) is the result's, and its
#   (registration, event, participant) is the registration's attendee key (`registrations.0005`, owned by 4.6e;
#   4.6f adds no copy). Until `results.0002_team_placements` (CP-5, after 4.6c1) a placement names a registration.
# * `EventFinalisation`: at most one LIVE finalisation per event (`reversed_at IS NULL`); immutable except the
#   four reversal columns, set together, once.
# * `FinalisationAward`: one per recipient per finalisation; the entry and the reversal entry belong to the
#   award's participant (composite foreign keys to `ledger_entry_owner_key`); immutable except `reversal_entry`
#   (NULL -> a value, once).
# * Every guard function pins `search_path = pg_catalog, public, pg_temp`.
# * Reverse: the guard triggers and CHECKs are dropped by the SQL reverse; the reverse guard (TD-42) refuses
#   while any results table has a row, after locking them, and runs first in reverse.
#
# Re-parenting after the 4.6c/4.6d merge: this migration depends on `registrations.0005_attendee_key` (the one
# thing it needs) and on no registrations migration that 4.6c1 or 4.6d1 adds, so it needs no change when
# `0007_teams`, `0008_team_keys` and `0009_cancellation` land. Only its number in `results` is its own.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

EVENTRESULT = "results_eventresult"
PLACEMENT = "results_resultplacement"
FINALISATION = "results_eventfinalisation"
AWARD = "results_finalisationaward"
TABLES = (EVENTRESULT, PLACEMENT, FINALISATION, AWARD)

CHECKS = {
    EVENTRESULT: [
        ("results_result_ref_format", "ref ~ '^ER-[0-9A-HJKMNP-TV-Z]{8}$'"),
        ("results_result_revision_positive", "revision >= 1"),
        ("results_result_mode_valid", "participation_mode IN ('SOLO', 'TEAM')"),
        ("results_result_notes_length", "char_length(notes) <= 1000"),
        ("results_result_reason_shape", "reason IS NOT NULL AND char_length(btrim(reason)) BETWEEN 1 AND 500"),
        ("results_result_superseded_after", "superseded_at IS NULL OR superseded_at >= submitted_at"),
    ],
    PLACEMENT: [
        ("results_placement_position_range", "position BETWEEN 1 AND 50"),
        (
            "results_placement_one_entrant",
            "registration_id IS NOT NULL AND participant_id IS NOT NULL",
        ),
    ],
    FINALISATION: [
        ("results_finalisation_ref_format", "ref ~ '^FN-[0-9A-HJKMNP-TV-Z]{8}$'"),
        ("results_finalisation_reward_range", "reward BETWEEN 0 AND 1000000000"),
        ("results_finalisation_config_positive", "event_config_version >= 1"),
        ("results_finalisation_reason_shape", "char_length(btrim(reason)) BETWEEN 1 AND 500"),
        (
            "results_finalisation_positions_format",
            "rewarded_positions ~ '^[1-9][0-9]?(,[1-9][0-9]?)*$'",
        ),
        (
            "results_finalisation_reversal_shape",
            "num_nulls(reversed_at, reversed_by_id, reversal_reason, reversal_correlation_id) IN (0, 4) "
            "AND (reversal_reason IS NULL OR char_length(btrim(reversal_reason)) BETWEEN 1 AND 500) "
            "AND (reversed_at IS NULL OR reversed_at >= finalised_at)",
        ),
    ],
    AWARD: [
        ("results_award_share_range", "share BETWEEN 0 AND 1000000000"),
        ("results_award_team_size_range", "team_size BETWEEN 1 AND 50"),
        ("results_award_position_range", "position BETWEEN 1 AND 50"),
        ("results_award_entry_shape", "(share = 0) = (entry_id IS NULL)"),
        ("results_award_reversal_needs_entry", "reversal_entry_id IS NULL OR entry_id IS NOT NULL"),
    ],
}

COMPOSITE_FKS = [
    (
        PLACEMENT,
        "results_placement_result_fk",
        "(result_id, event_id) REFERENCES results_eventresult (id, event_id)",
    ),
    (
        PLACEMENT,
        "results_placement_attendee_fk",
        "(registration_id, event_id, participant_id) "
        "REFERENCES registrations_registration (id, event_id, participant_id)",
    ),
    (
        FINALISATION,
        "results_finalisation_result_fk",
        "(result_id, event_id) REFERENCES results_eventresult (id, event_id)",
    ),
    (
        AWARD,
        "results_award_finalisation_fk",
        "(finalisation_id, event_id) REFERENCES results_eventfinalisation (id, event_id)",
    ),
    (
        AWARD,
        "results_award_attendee_fk",
        "(registration_id, event_id, participant_id) "
        "REFERENCES registrations_registration (id, event_id, participant_id)",
    ),
    (AWARD, "results_award_entry_fk", "(entry_id, participant_id) REFERENCES ledger_ledgerentry (id, participant_id)"),
    (
        AWARD,
        "results_award_reversal_fk",
        "(reversal_entry_id, participant_id) REFERENCES ledger_ledgerentry (id, participant_id)",
    ),
]

FORWARD: list[str] = []
REVERSE: list[str] = []
for _table, _checks in CHECKS.items():
    FORWARD.append(
        f"ALTER TABLE {_table}\n    "
        + ",\n    ".join(f"ADD CONSTRAINT {name} CHECK ({expression})" for name, expression in _checks)
    )
    REVERSE.insert(0, f"ALTER TABLE {_table} " + ", ".join(f"DROP CONSTRAINT {n}" for n, _ in reversed(_checks)))
for _table, _name, _body in COMPOSITE_FKS:
    FORWARD.append(f"ALTER TABLE {_table} ADD CONSTRAINT {_name} FOREIGN KEY {_body}")
    REVERSE.insert(0, f"ALTER TABLE {_table} DROP CONSTRAINT {_name}")

GUARD_FUNCTIONS = """
CREATE FUNCTION results_guard_result() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a submitted result is never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF (to_jsonb(NEW) - 'superseded_at') IS DISTINCT FROM (to_jsonb(OLD) - 'superseded_at') THEN
        RAISE EXCEPTION 'a submitted result changes only when it is superseded'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.superseded_at IS NOT NULL AND NEW.superseded_at IS DISTINCT FROM OLD.superseded_at THEN
        RAISE EXCEPTION 'a superseded result is final' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
CREATE FUNCTION results_guard_finalisation() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a finalisation is never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF (to_jsonb(NEW) - 'reversed_at' - 'reversed_by_id' - 'reversal_reason' - 'reversal_correlation_id')
        IS DISTINCT FROM
       (to_jsonb(OLD) - 'reversed_at' - 'reversed_by_id' - 'reversal_reason' - 'reversal_correlation_id') THEN
        RAISE EXCEPTION 'a finalisation changes only when it is reversed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.reversed_at IS NOT NULL AND (
        NEW.reversed_at IS DISTINCT FROM OLD.reversed_at
        OR NEW.reversed_by_id IS DISTINCT FROM OLD.reversed_by_id
        OR NEW.reversal_reason IS DISTINCT FROM OLD.reversal_reason
        OR NEW.reversal_correlation_id IS DISTINCT FROM OLD.reversal_correlation_id) THEN
        RAISE EXCEPTION 'a reversed finalisation is final' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
CREATE FUNCTION results_guard_award() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'an award is never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF (to_jsonb(NEW) - 'reversal_entry_id') IS DISTINCT FROM (to_jsonb(OLD) - 'reversal_entry_id') THEN
        RAISE EXCEPTION 'an award changes only when it is reversed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.reversal_entry_id IS NOT NULL AND NEW.reversal_entry_id IS DISTINCT FROM OLD.reversal_entry_id THEN
        RAISE EXCEPTION 'a reversed award is final' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""
GUARD_TRIGGERS = [
    f"CREATE TRIGGER results_result_guard BEFORE UPDATE OR DELETE ON {EVENTRESULT} "
    "FOR EACH ROW EXECUTE FUNCTION results_guard_result()",
    f"CREATE TRIGGER results_finalisation_guard BEFORE UPDATE OR DELETE ON {FINALISATION} "
    "FOR EACH ROW EXECUTE FUNCTION results_guard_finalisation()",
    f"CREATE TRIGGER results_award_guard BEFORE UPDATE OR DELETE ON {AWARD} "
    "FOR EACH ROW EXECUTE FUNCTION results_guard_award()",
]
DROP_GUARDS = [
    f"DROP TRIGGER results_award_guard ON {AWARD}",
    f"DROP TRIGGER results_finalisation_guard ON {FINALISATION}",
    f"DROP TRIGGER results_result_guard ON {EVENTRESULT}",
    "DROP FUNCTION results_guard_award()",
    "DROP FUNCTION results_guard_finalisation()",
    "DROP FUNCTION results_guard_result()",
]


def revoke_runtime_mutation(apps, schema_editor):
    """The placements: UPDATE, DELETE and TRUNCATE revoked. The other three tables keep UPDATE and DELETE (the
    privilege reconciliation requires them) and are guarded by their triggers; TRUNCATE is revoked on all four."""
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    app = sql.Identifier(settings.DB_RUNTIME_ROLE)
    with connection.cursor() as cursor:
        for table in TABLES:
            privileges = "UPDATE, DELETE, TRUNCATE" if table == PLACEMENT else "TRUNCATE"
            statement = sql.SQL("REVOKE " + privileges + " ON {table} FROM {app}").format(
                table=sql.Identifier(table), app=app
            )
            cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42: the reverse drops the tables, never while one holds a row. They are locked first."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in TABLES:
            cursor.execute(f"LOCK TABLE {table} IN SHARE MODE")
        for table in TABLES:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply results.0001: {table} holds rows (TD-42).")


def _pk():
    return ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID"))


def _fk(name, to, *, null=False):
    return (
        name,
        models.ForeignKey(
            db_index=False,
            null=null,
            on_delete=django.db.models.deletion.PROTECT,
            related_name="+",
            to=to,
        ),
    )


class Migration(migrations.Migration):

    atomic = True
    initial = True

    dependencies = [
        ("accounts", "0005_account_campus_other"),
        ("events", "0004_coin_reward_bound"),
        ("ledger", "0006_coin_expiry"),
        ("registrations", "0005_attendee_key"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EventResult",
            fields=[
                _pk(),
                ("ref", models.CharField(max_length=11)),
                ("revision", models.IntegerField()),
                ("participation_mode", models.CharField(max_length=4)),
                ("notes", models.TextField(blank=True, default="")),
                ("submitted_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("reason", models.CharField(max_length=500)),
                ("superseded_at", models.DateTimeField(null=True)),
                ("correlation_id", models.UUIDField()),
                _fk("event", "events.registerableevent"),
                _fk("submitted_by", settings.AUTH_USER_MODEL),
            ],
        ),
        migrations.CreateModel(
            name="ResultPlacement",
            fields=[
                _pk(),
                ("position", models.SmallIntegerField()),
                ("checked_in_at_submission", models.BooleanField()),
                _fk("event", "events.registerableevent"),
                _fk("participant", settings.AUTH_USER_MODEL, null=True),
                _fk("registration", "registrations.registration", null=True),
                _fk("result", "results.eventresult"),
            ],
        ),
        migrations.CreateModel(
            name="EventFinalisation",
            fields=[
                _pk(),
                ("ref", models.CharField(max_length=11)),
                ("finalised_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("reward", models.IntegerField()),
                ("event_config_version", models.IntegerField()),
                ("rewarded_positions", models.CharField(max_length=40)),
                ("reason", models.CharField(max_length=500)),
                ("correlation_id", models.UUIDField()),
                ("reversed_at", models.DateTimeField(null=True)),
                ("reversal_reason", models.CharField(max_length=500, null=True)),
                ("reversal_correlation_id", models.UUIDField(null=True)),
                _fk("event", "events.registerableevent"),
                _fk("finalised_by", settings.AUTH_USER_MODEL),
                _fk("result", "results.eventresult"),
                _fk("reversed_by", settings.AUTH_USER_MODEL, null=True),
            ],
        ),
        migrations.CreateModel(
            name="FinalisationAward",
            fields=[
                _pk(),
                ("position", models.SmallIntegerField()),
                ("team_size", models.SmallIntegerField()),
                ("share", models.IntegerField()),
                _fk("entry", "ledger.ledgerentry", null=True),
                _fk("event", "events.registerableevent"),
                _fk("finalisation", "results.eventfinalisation"),
                _fk("participant", settings.AUTH_USER_MODEL),
                _fk("registration", "registrations.registration"),
                _fk("reversal_entry", "ledger.ledgerentry", null=True),
            ],
        ),
        migrations.AddConstraint(
            model_name="eventresult",
            constraint=models.UniqueConstraint(fields=("ref",), name="results_result_ref_key"),
        ),
        migrations.AddConstraint(
            model_name="eventresult",
            constraint=models.UniqueConstraint(fields=("event", "revision"), name="results_result_revision_key"),
        ),
        migrations.AddConstraint(
            model_name="eventresult",
            constraint=models.UniqueConstraint(fields=("id", "event"), name="results_result_owner_key"),
        ),
        migrations.AddConstraint(
            model_name="eventresult",
            constraint=models.UniqueConstraint(
                condition=models.Q(("superseded_at__isnull", True)),
                fields=("event",),
                name="results_result_current_key",
            ),
        ),
        migrations.AddConstraint(
            model_name="resultplacement",
            constraint=models.UniqueConstraint(fields=("result", "position"), name="results_placement_position_key"),
        ),
        migrations.AddConstraint(
            model_name="resultplacement",
            constraint=models.UniqueConstraint(
                fields=("result", "registration"), name="results_placement_entrant_key"
            ),
        ),
        migrations.AddConstraint(
            model_name="eventfinalisation",
            constraint=models.UniqueConstraint(fields=("ref",), name="results_finalisation_ref_key"),
        ),
        migrations.AddConstraint(
            model_name="eventfinalisation",
            constraint=models.UniqueConstraint(fields=("id", "event"), name="results_finalisation_owner_key"),
        ),
        migrations.AddConstraint(
            model_name="eventfinalisation",
            constraint=models.UniqueConstraint(
                condition=models.Q(("reversed_at__isnull", True)),
                fields=("event",),
                name="results_finalisation_live_key",
            ),
        ),
        migrations.AddIndex(
            model_name="eventfinalisation",
            index=models.Index(fields=["event", "id"], name="results_finalisation_event_idx"),
        ),
        migrations.AddConstraint(
            model_name="finalisationaward",
            constraint=models.UniqueConstraint(
                fields=("finalisation", "participant"), name="results_award_participant_key"
            ),
        ),
        migrations.AddConstraint(
            model_name="finalisationaward",
            constraint=models.UniqueConstraint(
                fields=("finalisation", "registration"), name="results_award_registration_key"
            ),
        ),
        migrations.AddConstraint(
            model_name="finalisationaward",
            constraint=models.UniqueConstraint(
                condition=models.Q(("entry__isnull", False)), fields=("entry",), name="results_award_entry_key"
            ),
        ),
        migrations.AddConstraint(
            model_name="finalisationaward",
            constraint=models.UniqueConstraint(
                condition=models.Q(("reversal_entry__isnull", False)),
                fields=("reversal_entry",),
                name="results_award_reversal_key",
            ),
        ),
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        migrations.RunSQL(sql=[GUARD_FUNCTIONS, *GUARD_TRIGGERS], reverse_sql=DROP_GUARDS),
        migrations.RunPython(revoke_runtime_mutation, refuse_reverse_while_rows_exist),
    ]
