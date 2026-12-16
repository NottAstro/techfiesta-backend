# 4.8e CP-1 (plan `docs/phase-4/4.8d-e-4.9-CP0-PLAN.md` §2; SRS §7.10, §16.2; FR-SQ-54..58):
# Mystery Quest configurations, append-only config versions, and Attempt 4.8e fields & guard v4.
#
# - `MysteryQuestConfigVersion` is append-only (TB-49 triggers + REVOKE UPDATE, DELETE, TRUNCATE).
# - `Attempt` keeps `(mystery_config_version_id, mystery_config_id)` coherent via composite FK.
# - `ATTEMPT_GUARD_V4` extends v3 cleanly with 4.8e identity column freezes and IN_SYSTEM / STAFF_VERIFIED
#   state transitions.
# - LAST, so it runs first in reverse (TD-42): refuses reverse while any 4.8e data exists.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

APPEND_ONLY_TABLE = "sidequest_mysteryquestconfigversion"

VERSION_APPEND_ONLY_FN = """
CREATE FUNCTION sidequest_mystery_version_append_only() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % refused (TB-49)', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

VERSION_TRIGGERS = [
    VERSION_APPEND_ONLY_FN,
    f"CREATE TRIGGER {APPEND_ONLY_TABLE}_append_only BEFORE UPDATE OR DELETE ON {APPEND_ONLY_TABLE} "
    "FOR EACH ROW EXECUTE FUNCTION sidequest_mystery_version_append_only()",
    f"CREATE TRIGGER {APPEND_ONLY_TABLE}_no_truncate BEFORE TRUNCATE ON {APPEND_ONLY_TABLE} "
    "FOR EACH STATEMENT EXECUTE FUNCTION sidequest_mystery_version_append_only()",
]

VERSION_TRIGGERS_REVERSE = [
    f"DROP TRIGGER {APPEND_ONLY_TABLE}_no_truncate ON {APPEND_ONLY_TABLE}",
    f"DROP TRIGGER {APPEND_ONLY_TABLE}_append_only ON {APPEND_ONLY_TABLE}",
    "DROP FUNCTION sidequest_mystery_version_append_only()",
]

COMPOSITE_FK = """
ALTER TABLE sidequest_attempt
    ADD CONSTRAINT sidequest_attempt_mqv_fk
    FOREIGN KEY (mystery_config_version_id, mystery_config_id)
    REFERENCES sidequest_mysteryquestconfigversion (id, config_id)
    ON DELETE RESTRICT NOT DEFERRABLE INITIALLY IMMEDIATE
"""

COMPOSITE_FK_REVERSE = """
ALTER TABLE sidequest_attempt DROP CONSTRAINT sidequest_attempt_mqv_fk
"""

# v4 is v3 (0003_review) with Mystery branches ADDED. Every v3 clause is kept: a Typing attempt is judged
# exactly as before. A Mystery branch always names `verification_method`.
ATTEMPT_GUARD_V4 = """
CREATE OR REPLACE FUNCTION sidequest_attempt_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.result_row_id IS NOT NULL OR NEW.result_file_id IS NOT NULL THEN
            RAISE EXCEPTION 'an attempt is created without a result' USING ERRCODE = 'restrict_violation';
        END IF;
        IF NEW.reviewed_by_id IS NOT NULL OR NEW.reviewed_at IS NOT NULL
           OR NEW.review_decision <> '' OR NEW.review_notes <> ''
           OR NEW.reward_entry_id IS NOT NULL OR NEW.first_completion_entry_id IS NOT NULL
           OR NEW.is_first_completion OR NEW.escalated_at IS NOT NULL THEN
            RAISE EXCEPTION 'an attempt is created unreviewed' USING ERRCODE = 'restrict_violation';
        END IF;
        IF (NEW.state = 'STARTED' AND NEW.mystery_config_id IS NULL)
           OR (NEW.state = 'RESULT_PENDING'
               AND (NEW.is_retrospective OR NEW.mystery_config_id IS NOT NULL)) THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'an attempt starts as STARTED (a retrospective or Mystery one as RESULT_PENDING)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id <> OLD.id OR NEW.ref <> OLD.ref OR NEW.participant_id <> OLD.participant_id
       OR NEW.activity_id <> OLD.activity_id OR NEW.event_id <> OLD.event_id
       OR NEW.session_id IS DISTINCT FROM OLD.session_id OR NEW.checkin_id IS DISTINCT FROM OLD.checkin_id
       OR NEW.tier_id <> OLD.tier_id OR NEW.terminal_assigned_id IS DISTINCT FROM OLD.terminal_assigned_id
       OR NEW.external_handle <> OLD.external_handle OR NEW.operator_id <> OLD.operator_id
       OR NEW.attempt_number_for_day <> OLD.attempt_number_for_day OR NEW.festival_day <> OLD.festival_day
       OR NEW.started_at <> OLD.started_at OR NEW.config_version_id <> OLD.config_version_id
       OR NEW.is_retrospective <> OLD.is_retrospective OR NEW.retro_reason <> OLD.retro_reason
       OR NEW.retro_recorded_at IS DISTINCT FROM OLD.retro_recorded_at
       OR NEW.mystery_config_id IS DISTINCT FROM OLD.mystery_config_id
       OR NEW.mystery_config_version_id IS DISTINCT FROM OLD.mystery_config_version_id
       OR NEW.activity_kind <> OLD.activity_kind
       OR NEW.verification_method <> OLD.verification_method
       OR NEW.answer_submitted <> OLD.answer_submitted
       OR NEW.mystery_photo_id IS DISTINCT FROM OLD.mystery_photo_id THEN
        RAISE EXCEPTION 'an attempt keeps its identity columns' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.completed_at IS NOT NULL AND NEW.completed_at IS DISTINCT FROM OLD.completed_at THEN
        RAISE EXCEPTION 'completed_at is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.result_row_id IS NOT NULL AND (
           NEW.result_row_id IS DISTINCT FROM OLD.result_row_id
           OR NEW.result_file_id IS DISTINCT FROM OLD.result_file_id
           OR NEW.accuracy IS DISTINCT FROM OLD.accuracy
           OR NEW.time_taken_ms IS DISTINCT FROM OLD.time_taken_ms
           OR NEW.score IS DISTINCT FROM OLD.score OR NEW.speed IS DISTINCT FROM OLD.speed
           OR NEW.error_count IS DISTINCT FROM OLD.error_count
           OR NEW.external_result_id <> OLD.external_result_id
           OR NEW.terminal_reported <> OLD.terminal_reported
           OR NEW.submitted_at IS DISTINCT FROM OLD.submitted_at) THEN
        RAISE EXCEPTION 'an attempt keeps its first result' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.version < OLD.version THEN
        RAISE EXCEPTION 'attempt version cannot go backwards' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.reward_entry_id IS NOT NULL AND NEW.reward_entry_id IS DISTINCT FROM OLD.reward_entry_id THEN
        RAISE EXCEPTION 'reward_entry is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.first_completion_entry_id IS NOT NULL
       AND NEW.first_completion_entry_id IS DISTINCT FROM OLD.first_completion_entry_id THEN
        RAISE EXCEPTION 'first_completion_entry is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.is_first_completion AND NOT NEW.is_first_completion THEN
        RAISE EXCEPTION 'is_first_completion is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.escalated_at IS NOT NULL AND NEW.escalated_at IS DISTINCT FROM OLD.escalated_at THEN
        RAISE EXCEPTION 'escalated_at is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state IN ('APPROVED', 'REWARDED') AND (
           NEW.reviewed_by_id IS DISTINCT FROM OLD.reviewed_by_id
           OR NEW.reviewed_at IS DISTINCT FROM OLD.reviewed_at) THEN
        RAISE EXCEPTION 'approval reviewer is fixed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state <> OLD.state AND NOT (
           (OLD.state = 'STARTED' AND NEW.state = 'RESULT_PENDING')
           OR (OLD.state IN ('STARTED', 'RESULT_PENDING')
               AND NEW.state IN ('SUBMITTED', 'UNDER_REVIEW', 'REJECTED')
               AND OLD.result_row_id IS NULL AND NEW.result_row_id IS NOT NULL)
           OR (OLD.state IN ('STARTED', 'RESULT_PENDING', 'SUBMITTED', 'UNDER_REVIEW')
               AND NEW.state = 'FLAGGED')
           OR (OLD.state = 'SUBMITTED' AND NEW.state = 'UNDER_REVIEW' AND NEW.escalated_at IS NOT NULL)
           OR (OLD.state IN ('SUBMITTED', 'UNDER_REVIEW', 'FLAGGED')
               AND NEW.state IN ('APPROVED', 'REWARDED')
               AND (NEW.result_row_id IS NOT NULL
                    OR (NEW.mystery_config_id IS NOT NULL AND NEW.verification_method <> 'FILE_IMPORT')))
           OR (OLD.state IN ('SUBMITTED', 'UNDER_REVIEW', 'FLAGGED')
               AND NEW.state IN ('REJECTED', 'DISQUALIFIED'))
           OR (OLD.state IN ('APPROVED', 'REWARDED', 'REJECTED')
               AND NEW.state = 'DISQUALIFIED')
           OR (OLD.state = 'RESULT_PENDING' AND NEW.state = 'SUBMITTED'
               AND NEW.mystery_config_id IS NOT NULL AND NEW.verification_method = 'STAFF_VERIFIED')
           OR (OLD.state = 'RESULT_PENDING' AND NEW.state IN ('APPROVED', 'REWARDED', 'REJECTED')
               AND NEW.mystery_config_id IS NOT NULL AND NEW.verification_method = 'IN_SYSTEM')
    ) THEN
        RAISE EXCEPTION 'attempt state edge % -> % is not allowed', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state = OLD.state AND OLD.state IN ('STARTED', 'RESULT_PENDING')
       AND OLD.result_row_id IS NULL AND NEW.result_row_id IS NOT NULL THEN
        RAISE EXCEPTION 'a result moves the attempt out of % (it stays only when flagged)', OLD.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""


def restore_previous_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    import importlib

    prev = importlib.import_module("apps.sidequest.migrations.0003_review")
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(prev.ATTEMPT_GUARD_V3)


def revoke_runtime_mutation(apps, schema_editor):
    from django.conf import settings as dj_settings
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        stmt = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
            table=sql.Identifier(APPEND_ONLY_TABLE), app=sql.Identifier(dj_settings.DB_RUNTIME_ROLE)
        )
        cursor.execute(stmt.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in ("sidequest_mysteryquestconfig", APPEND_ONLY_TABLE):
            cursor.execute(f"LOCK TABLE {table} IN SHARE MODE")
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply sidequest.0005: {table} holds rows.")
        cursor.execute("LOCK TABLE sidequest_attempt IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM sidequest_attempt "
            "WHERE mystery_config_id IS NOT NULL OR terminal_assigned_id IS NULL)"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply sidequest.0005: Mystery attempts exist.")


class Migration(migrations.Migration):

    dependencies = [
        ("events", "0003_option_owner_key"),
        ("files", "0002_mystery_and_challenge_purposes"),
        ("sidequest", "0004_leaderboards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="attempt",
            name="sidequest_attempt_terminal_live",
        ),
        migrations.RemoveConstraint(
            model_name="attempt",
            name="sidequest_attempt_lab_shape",
        ),
        migrations.RemoveConstraint(
            model_name="attempt",
            name="sidequest_attempt_submitted_result",
        ),
        migrations.RemoveConstraint(
            model_name="attempt",
            name="sidequest_attempt_review_shape",
        ),
        migrations.RemoveConstraint(
            model_name="attempt",
            name="sidequest_attempt_reviewer_required",
        ),
        migrations.AlterField(
            model_name="attempt",
            name="terminal_assigned",
            field=models.ForeignKey(
                blank=True,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="sidequest.terminal",
            ),
        ),
        migrations.CreateModel(
            name="MysteryQuestConfig",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("ref", models.CharField(max_length=11)),
                ("festival_day", models.IntegerField()),
                ("title", models.CharField(max_length=120)),
                ("description", models.TextField()),
                ("opens_local", models.TimeField()),
                ("closes_local", models.TimeField()),
                ("attempt_limit", models.IntegerField(blank=True, null=True)),
                ("eligibility_rules", models.JSONField(blank=True, db_default={}, default=dict)),
                ("completion_rules", models.JSONField(blank=True, db_default={}, default=dict)),
                ("evidence_required", models.BooleanField(db_default=False, default=False)),
                ("evidence_constraints", models.JSONField(blank=True, db_default={}, default=dict)),
                (
                    "activity_kind",
                    models.CharField(
                        choices=[
                            ("SPONSOR_BOOTH", "Sponsor booth visit"),
                            ("CLUE", "Clue-solving task"),
                            ("PHOTO", "Photo submission"),
                            ("SESSION_ATTENDANCE", "Session attendance"),
                            ("PHYSICAL", "Physical activity"),
                            ("MANUAL", "Manual staff verification"),
                            ("FILE_RESULT", "Excel or file-based result submission"),
                        ],
                        max_length=24,
                    ),
                ),
                (
                    "verification_method",
                    models.CharField(
                        choices=[
                            ("IN_SYSTEM", "In-system automatic"),
                            ("STAFF_VERIFIED", "Staff verified"),
                            ("FILE_IMPORT", "File import"),
                        ],
                        max_length=16,
                    ),
                ),
                ("expected_answer_digest", models.CharField(blank=True, db_default="", default="", max_length=64)),
                ("coin_reward", models.IntegerField()),
                ("version", models.IntegerField(db_default=1, default=1)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("DRAFT", "Draft"),
                            ("PENDING_APPROVAL", "Pending approval"),
                            ("APPROVED", "Approved"),
                            ("ACTIVE", "Active"),
                            ("RETIRED", "Retired"),
                        ],
                        db_default="DRAFT",
                        default="DRAFT",
                        max_length=16,
                    ),
                ),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("submitted_at", models.DateTimeField(blank=True, null=True)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("rejected_at", models.DateTimeField(blank=True, null=True)),
                ("rejection_reason", models.TextField(blank=True, db_default="", default="")),
                ("activated_at", models.DateTimeField(blank=True, null=True)),
                ("retired_at", models.DateTimeField(blank=True, null=True)),
                (
                    "activated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "activity",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="sidequest.questactivity",
                    ),
                ),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "level",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="sidequest.difficultytier",
                    ),
                ),
                (
                    "rejected_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "retired_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "submitted_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "target_event",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="events.registerableevent",
                    ),
                ),
            ],
            options={
                "indexes": [
                    models.Index(fields=["festival_day", "state"], name="sidequest_mq_day_state_idx"),
                    models.Index(
                        fields=["target_event", "festival_day"], name="sidequest_mq_target_event_idx"
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("ref",), name="sidequest_mq_ref_key"),
                    models.UniqueConstraint(
                        condition=models.Q(("state", "ACTIVE")),
                        fields=("festival_day",),
                        name="sidequest_mq_one_active",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("festival_day__gte", 1)), name="sidequest_mq_day"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("title", ""), _negated=True), name="sidequest_mq_title"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("opens_local__lt", models.F("closes_local"))),
                        name="sidequest_mq_window",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("coin_reward__gte", 1), ("coin_reward__lte", 1000000)),
                        name="sidequest_mq_reward",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("attempt_limit__isnull", True))
                        | models.Q(("attempt_limit__gte", 1), ("attempt_limit__lte", 100)),
                        name="sidequest_mq_limit",
                    ),
                    models.CheckConstraint(condition=models.Q(("version__gte", 1)), name="sidequest_mq_version"),
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "activity_kind__in",
                                [
                                    "SPONSOR_BOOTH",
                                    "CLUE",
                                    "PHOTO",
                                    "SESSION_ATTENDANCE",
                                    "PHYSICAL",
                                    "MANUAL",
                                    "FILE_RESULT",
                                ],
                            )
                        ),
                        name="sidequest_mq_kind",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("verification_method__in", ["IN_SYSTEM", "STAFF_VERIFIED", "FILE_IMPORT"])
                        ),
                        name="sidequest_mq_method",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("activity_kind__in", ["CLUE", "SESSION_ATTENDANCE"]),
                            ("verification_method", "IN_SYSTEM"),
                        )
                        | models.Q(
                            ("activity_kind__in", ["SPONSOR_BOOTH", "PHOTO", "PHYSICAL", "MANUAL"]),
                            ("verification_method", "STAFF_VERIFIED"),
                        )
                        | models.Q(("activity_kind", "FILE_RESULT"), ("verification_method", "FILE_IMPORT")),
                        name="sidequest_mq_kind_method",
                    ),
                    models.CheckConstraint(
                        condition=(models.Q(("activity_kind", "CLUE"), _negated=True) & models.Q(("expected_answer_digest", "")))
                        | models.Q(
                            ("activity_kind", "CLUE"),
                            ("expected_answer_digest__regex", "^[0-9a-f]{64}$"),
                        ),
                        name="sidequest_mq_clue_digest",
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(("activity_kind", "SESSION_ATTENDANCE"), _negated=True)
                            & models.Q(("target_event__isnull", True))
                        )
                        | models.Q(("activity_kind", "SESSION_ATTENDANCE"), ("target_event__isnull", False)),
                        name="sidequest_mq_session_event",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("state__in", ["DRAFT", "PENDING_APPROVAL", "APPROVED", "ACTIVE", "RETIRED"])
                        ),
                        name="sidequest_mq_state",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("activated_at__isnull", True),
                            ("activated_by__isnull", True),
                            ("approved_at__isnull", True),
                            ("approved_by__isnull", True),
                            ("retired_at__isnull", True),
                            ("retired_by__isnull", True),
                            ("state__in", ["DRAFT", "PENDING_APPROVAL"]),
                        )
                        | models.Q(
                            ("approved_at__isnull", False),
                            ("approved_by__isnull", False),
                            ("retired_at__isnull", True),
                            ("retired_by__isnull", True),
                            ("state", "APPROVED"),
                        )
                        | models.Q(
                            ("activated_at__isnull", False),
                            ("activated_by__isnull", False),
                            ("approved_at__isnull", False),
                            ("approved_by__isnull", False),
                            ("retired_at__isnull", True),
                            ("retired_by__isnull", True),
                            ("state", "ACTIVE"),
                        )
                        | models.Q(
                            ("approved_at__isnull", False),
                            ("approved_by__isnull", False),
                            ("retired_at__isnull", False),
                            ("retired_by__isnull", False),
                            ("state", "RETIRED"),
                        ),
                        name="sidequest_mq_approval_shape",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="MysteryQuestConfigVersion",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("version", models.IntegerField()),
                ("snapshot", models.JSONField()),
                ("changed_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                (
                    "changed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "config",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="sidequest.mysteryquestconfig",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("config", "version"), name="sidequest_mqv_config_ver_key"),
                    models.UniqueConstraint(fields=("id", "config"), name="sidequest_mqv_id_config_key"),
                    models.CheckConstraint(condition=models.Q(("version__gte", 1)), name="sidequest_mqv_positive"),
                ],
            },
        ),
        migrations.AddField(
            model_name="attempt",
            name="activity_kind",
            field=models.CharField(blank=True, db_default="", default="", max_length=24),
        ),
        migrations.AddField(
            model_name="attempt",
            name="answer_submitted",
            field=models.CharField(blank=True, db_default="", default="", max_length=256),
        ),
        migrations.AddField(
            model_name="attempt",
            name="mystery_config",
            field=models.ForeignKey(
                blank=True,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="sidequest.mysteryquestconfig",
            ),
        ),
        migrations.AddField(
            model_name="attempt",
            name="mystery_config_version",
            field=models.ForeignKey(
                blank=True,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="sidequest.mysteryquestconfigversion",
            ),
        ),
        migrations.AddField(
            model_name="attempt",
            name="mystery_photo",
            field=models.ForeignKey(
                blank=True,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="files.storedfile",
            ),
        ),
        migrations.AddField(
            model_name="attempt",
            name="verification_method",
            field=models.CharField(blank=True, db_default="", default="", max_length=16),
        ),
        migrations.AddIndex(
            model_name="attempt",
            index=models.Index(fields=["mystery_config"], name="sidequest_attempt_mq_idx"),
        ),
        migrations.AddIndex(
            model_name="attempt",
            index=models.Index(fields=["mystery_photo"], name="sidequest_attempt_mqphoto_idx"),
        ),
        migrations.AddConstraint(
            model_name="attempt",
            constraint=models.UniqueConstraint(
                condition=models.Q(("state", "STARTED"), ("terminal_assigned__isnull", False)),
                fields=("terminal_assigned",),
                name="sidequest_attempt_terminal_live",
            ),
        ),
        migrations.AddConstraint(
            model_name="attempt",
            constraint=models.CheckConstraint(
                condition=models.Q(("is_retrospective", True))
                | models.Q(
                    ("session__isnull", False),
                    ("checkin__isnull", False),
                    ("terminal_assigned__isnull", False),
                )
                | models.Q(("mystery_config__isnull", False)),
                name="sidequest_attempt_lab_shape",
            ),
        ),
        migrations.AddConstraint(
            model_name="attempt",
            constraint=models.CheckConstraint(
                condition=models.Q(("state", "SUBMITTED"), _negated=True)
                | models.Q(("result_row__isnull", False))
                | (
                    models.Q(("mystery_config__isnull", False))
                    & models.Q(("verification_method", "FILE_IMPORT"), _negated=True)
                ),
                name="sidequest_attempt_submitted_result",
            ),
        ),
        migrations.AddConstraint(
            model_name="attempt",
            constraint=models.CheckConstraint(
                condition=models.Q(("reviewed_by__isnull", True), ("reviewed_at__isnull", True))
                | models.Q(("reviewed_by__isnull", False), ("reviewed_at__isnull", False))
                | models.Q(
                    ("reviewed_by__isnull", True),
                    ("reviewed_at__isnull", False),
                    ("mystery_config__isnull", False),
                    ("verification_method", "IN_SYSTEM"),
                ),
                name="sidequest_attempt_review_shape",
            ),
        ),
        migrations.AddConstraint(
            model_name="attempt",
            constraint=models.CheckConstraint(
                condition=models.Q(("state__in", ["APPROVED", "REWARDED"]), _negated=True)
                | models.Q(("reviewed_by__isnull", False))
                | models.Q(("mystery_config__isnull", False), ("verification_method", "IN_SYSTEM")),
                name="sidequest_attempt_reviewer_required",
            ),
        ),
        migrations.AddConstraint(
            model_name="attempt",
            constraint=models.UniqueConstraint(fields=("mystery_photo",), name="sidequest_attempt_mqphoto_key"),
        ),
        migrations.AddConstraint(
            model_name="attempt",
            constraint=models.UniqueConstraint(
                condition=models.Q(("activity_kind", "SESSION_ATTENDANCE"), ("mystery_config__isnull", False)),
                fields=("participant", "mystery_config"),
                name="sidequest_attempt_mq_sess_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="attempt",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("activity_kind", ""),
                    ("answer_submitted", ""),
                    ("mystery_config__isnull", True),
                    ("mystery_config_version__isnull", True),
                    ("mystery_photo__isnull", True),
                    ("terminal_assigned__isnull", False),
                    ("verification_method", ""),
                )
                | models.Q(
                    (
                        "activity_kind__in",
                        [
                            "SPONSOR_BOOTH",
                            "CLUE",
                            "PHOTO",
                            "SESSION_ATTENDANCE",
                            "PHYSICAL",
                            "MANUAL",
                            "FILE_RESULT",
                        ],
                    ),
                    ("mystery_config__isnull", False),
                    ("mystery_config_version__isnull", False),
                    ("verification_method__in", ["IN_SYSTEM", "STAFF_VERIFIED", "FILE_IMPORT"]),
                ),
                name="sidequest_attempt_mystery_shape",
            ),
        ),
        migrations.AddConstraint(
            model_name="attempt",
            constraint=models.CheckConstraint(
                condition=models.Q(("mystery_config__isnull", True))
                | (
                    (
                        models.Q(
                            ("activity_kind__in", ["CLUE", "SESSION_ATTENDANCE"]),
                            ("verification_method", "IN_SYSTEM"),
                        )
                        | models.Q(
                            ("activity_kind__in", ["SPONSOR_BOOTH", "PHOTO", "PHYSICAL", "MANUAL"]),
                            ("verification_method", "STAFF_VERIFIED"),
                        )
                        | models.Q(("activity_kind", "FILE_RESULT"), ("verification_method", "FILE_IMPORT"))
                    )
                    & (models.Q(("mystery_photo__isnull", True)) | models.Q(("activity_kind", "PHOTO")))
                ),
                name="sidequest_attempt_mystery_pair",
            ),
        ),
        migrations.RunSQL(COMPOSITE_FK, reverse_sql=COMPOSITE_FK_REVERSE),
        migrations.RunSQL(VERSION_TRIGGERS, reverse_sql=VERSION_TRIGGERS_REVERSE),
        migrations.RunSQL(ATTEMPT_GUARD_V4, reverse_sql=migrations.RunSQL.noop),
        migrations.RunPython(migrations.RunPython.noop, restore_previous_guard),
        migrations.RunPython(revoke_runtime_mutation, migrations.RunPython.noop),
        # LAST, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
