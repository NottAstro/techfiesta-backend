# 4.9c database guards (FR-CHL-22, 25, 26; FR-DATA-11, 12):
# - evidence_ref, registration_confirmed_at, the verifier and the reviewer's reason are written once;
# - a submitted evidence row is never changed or removed (trigger and REVOKE);
# - at commit, an assignment's reward entry is a CHALLENGE_REWARD of the same participant for that assignment.
# LAST, so it runs first in reverse (TD-42): the reverse refuses while evidence or a rewarded row exists.

import django.db.models.deletion
from django.conf import settings as dj_settings
from django.db import migrations, models
from django.db.models.functions import Now
from psycopg import sql

EVIDENCE = "challenges_challengeevidence"

FORWARD = [
    """
CREATE FUNCTION challenges_assignment_evidence_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF (OLD.evidence_ref IS NOT NULL AND NEW.evidence_ref IS DISTINCT FROM OLD.evidence_ref)
       OR (OLD.registration_confirmed_at IS NOT NULL
           AND NEW.registration_confirmed_at IS DISTINCT FROM OLD.registration_confirmed_at)
       OR (OLD.verified_by_id IS NOT NULL AND NEW.verified_by_id IS DISTINCT FROM OLD.verified_by_id)
       OR (OLD.verification_reason <> ''
           AND NEW.verification_reason IS DISTINCT FROM OLD.verification_reason) THEN
        RAISE EXCEPTION 'evidence and verification are recorded once (FR-CHL-25)'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_assignment_evidence_frozen';
    END IF;
    RETURN NEW;
END;
$$
""",
    "CREATE TRIGGER challenges_assignment_evidence_guard BEFORE UPDATE ON challenges_challengeassignment "
    "FOR EACH ROW EXECUTE FUNCTION challenges_assignment_evidence_guard()",
    """
CREATE FUNCTION challenges_reward_link() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF NEW.reward_entry_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM ledger_ledgerentry e
        WHERE e.id = NEW.reward_entry_id AND e.type = 'CHALLENGE_REWARD'
          AND e.participant_id = NEW.participant_id
          AND e.source_type = 'challenge_assignment' AND e.source_id = NEW.id::text
    ) THEN
        RAISE EXCEPTION 'the reward entry must be this assignment''s challenge reward (FR-DATA-12)'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_assignment_reward_link';
    END IF;
    RETURN NULL;
END;
$$
""",
    "CREATE CONSTRAINT TRIGGER challenges_assignment_reward_link "
    "AFTER INSERT OR UPDATE ON challenges_challengeassignment DEFERRABLE INITIALLY DEFERRED "
    "FOR EACH ROW EXECUTE FUNCTION challenges_reward_link()",
    """
CREATE FUNCTION challenges_evidence_append_only() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION 'submitted challenge evidence is append-only'
        USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_evidence_append_only';
END;
$$
""",
    f"CREATE TRIGGER {EVIDENCE}_append_only BEFORE UPDATE OR DELETE ON {EVIDENCE} "
    "FOR EACH ROW EXECUTE FUNCTION challenges_evidence_append_only()",
    f"CREATE TRIGGER {EVIDENCE}_no_truncate BEFORE TRUNCATE ON {EVIDENCE} "
    "FOR EACH STATEMENT EXECUTE FUNCTION challenges_evidence_append_only()",
]

REVERSE = [
    f"DROP TRIGGER {EVIDENCE}_no_truncate ON {EVIDENCE}",
    f"DROP TRIGGER {EVIDENCE}_append_only ON {EVIDENCE}",
    "DROP FUNCTION challenges_evidence_append_only()",
    "DROP TRIGGER challenges_assignment_reward_link ON challenges_challengeassignment",
    "DROP FUNCTION challenges_reward_link()",
    "DROP TRIGGER challenges_assignment_evidence_guard ON challenges_challengeassignment",
    "DROP FUNCTION challenges_assignment_evidence_guard()",
]


def revoke_runtime_mutation(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        stmt = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
            table=sql.Identifier(EVIDENCE), app=sql.Identifier(dj_settings.DB_RUNTIME_ROLE)
        )
        cursor.execute(stmt.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE challenges_challengeassignment IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM challenges_challengeassignment "
            "WHERE evidence_ref IS NOT NULL OR reward_entry_id IS NOT NULL)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply challenges.0007: evidence or rewards exist.")


class Migration(migrations.Migration):

    dependencies = [
        ("challenges", "0006_merge_4_9b_4_9c"),
        ("files", "0001_initial"),
        ("ledger", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="challengeassignment",
            name="registration_confirmed_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AddField(
            model_name="challengeassignment",
            name="evidence_ref",
            field=models.CharField(max_length=11, null=True),
        ),
        migrations.AddField(
            model_name="challengeassignment",
            name="verification_reason",
            field=models.CharField(blank=True, db_default="", default="", max_length=500),
        ),
        migrations.AddConstraint(
            model_name="challengeassignment",
            constraint=models.UniqueConstraint(
                fields=("evidence_ref",), name="challenges_assignment_evidence_ref"
            ),
        ),
        migrations.AddConstraint(
            model_name="challengeassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("evidence_ref__isnull", True), ("evidence_submitted_at__isnull", False), _connector="OR"
                ),
                name="challenges_assignment_evidence_time",
            ),
        ),
        migrations.CreateModel(
            name="ChallengeEvidence",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("position", models.PositiveSmallIntegerField()),
                ("created_at", models.DateTimeField(db_default=Now())),
                (
                    "assignment",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="evidence",
                        to="challenges.challengeassignment",
                    ),
                ),
                (
                    "stored_file",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="files.storedfile",
                    ),
                ),
            ],
            options={
                "ordering": ["assignment_id", "position"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("assignment", "position"), name="challenges_evidence_position"
                    ),
                    models.UniqueConstraint(fields=("stored_file",), name="challenges_evidence_file"),
                    models.CheckConstraint(
                        condition=models.Q(("position__gte", 1), ("position__lte", 3)),
                        name="challenges_evidence_count",
                    ),
                ],
            },
        ),
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
        migrations.RunPython(revoke_runtime_mutation, migrations.RunPython.noop),
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
