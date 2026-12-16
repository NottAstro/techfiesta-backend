# 4.6c2 (docs/phase-4/4.6c-TEAMS-CP0-PLAN.md §21; FR-TEAM-51): `RegistrationReviewFlag` with its
# state/resolution CHECK constraints, composite attendee FK to `registrations_registration`, append-only
# transition guard, NO_TRUNCATE trigger, and TD-42 reverse guard.

from django.db import migrations, models
from django.db.models.functions import Now

FLAG = "registrations_registrationreviewflag"
REG = "registrations_registration"

FORWARD_SQL = [
    f"ALTER TABLE {FLAG} ADD CONSTRAINT registrations_reviewflag_attendee_fk "
    f"FOREIGN KEY (registration_id, event_id, participant_id) "
    f"REFERENCES {REG} (id, event_id, participant_id) ON DELETE RESTRICT NOT DEFERRABLE",
    f"ALTER TABLE {FLAG} ADD CONSTRAINT registrations_reviewflag_ref_shape "
    "CHECK (ref ~ '^RF-[0-9A-HJKMNP-TV-Z]{8}$')",
    f"ALTER TABLE {FLAG} ADD CONSTRAINT registrations_reviewflag_state_valid "
    "CHECK (state IN ('OPEN', 'RESOLVED'))",
    f"ALTER TABLE {FLAG} ADD CONSTRAINT registrations_reviewflag_resolution_shape "
    "CHECK ((state = 'OPEN' AND resolved_at IS NULL AND resolved_by_id IS NULL AND resolution_reason IS NULL) "
    "OR (state = 'RESOLVED' AND resolved_at IS NOT NULL AND resolved_by_id IS NOT NULL "
    "AND resolution_reason IS NOT NULL AND char_length(btrim(resolution_reason)) BETWEEN 1 AND 500))",
    f"ALTER TABLE {FLAG} ADD CONSTRAINT registrations_reviewflag_fields_array "
    "CHECK (jsonb_typeof(changed_fields) = 'array' AND jsonb_array_length(changed_fields) > 0)",
    f"ALTER TABLE {FLAG} ADD CONSTRAINT registrations_reviewflag_reasons_array "
    "CHECK (jsonb_typeof(reasons) = 'array' AND jsonb_array_length(reasons) > 0)",
    """
    CREATE FUNCTION registrations_reviewflag_guard() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'review flags are never deleted' USING ERRCODE = 'restrict_violation';
        END IF;
        IF ROW(NEW.id, NEW.ref, NEW.registration_id, NEW.event_id, NEW.participant_id,
               NEW.changed_fields, NEW.reasons, NEW.created_at)
           IS DISTINCT FROM
           ROW(OLD.id, OLD.ref, OLD.registration_id, OLD.event_id, OLD.participant_id,
               OLD.changed_fields, OLD.reasons, OLD.created_at)
        THEN
            RAISE EXCEPTION 'review flag facts never change' USING ERRCODE = 'restrict_violation';
        END IF;
        IF OLD.state <> 'OPEN' OR NEW.state <> 'RESOLVED' THEN
            RAISE EXCEPTION 'a review flag resolves at most once' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    f"CREATE TRIGGER registrations_reviewflag_guard_tg "
    f"BEFORE UPDATE OR DELETE ON {FLAG} FOR EACH ROW EXECUTE FUNCTION registrations_reviewflag_guard()",
    f"CREATE TRIGGER registrations_reviewflag_no_truncate BEFORE TRUNCATE ON {FLAG} "
    "FOR EACH STATEMENT EXECUTE FUNCTION registrations_refuse_change()",
]

REVERSE_SQL = [
    f"DROP TRIGGER registrations_reviewflag_no_truncate ON {FLAG}",
    f"DROP TRIGGER registrations_reviewflag_guard_tg ON {FLAG}",
    "DROP FUNCTION registrations_reviewflag_guard()",
    f"ALTER TABLE {FLAG} DROP CONSTRAINT registrations_reviewflag_reasons_array",
    f"ALTER TABLE {FLAG} DROP CONSTRAINT registrations_reviewflag_fields_array",
    f"ALTER TABLE {FLAG} DROP CONSTRAINT registrations_reviewflag_resolution_shape",
    f"ALTER TABLE {FLAG} DROP CONSTRAINT registrations_reviewflag_state_valid",
    f"ALTER TABLE {FLAG} DROP CONSTRAINT registrations_reviewflag_ref_shape",
    f"ALTER TABLE {FLAG} DROP CONSTRAINT registrations_reviewflag_attendee_fk",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42: never drop `registrations_reviewflag` while any flag row exists."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {FLAG} IN SHARE MODE")
        cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {FLAG})")  # noqa: S608
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply registrations.0011_review_flags: review flag rows exist (TD-42)."
            )


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0001_initial"),
        ("registrations", "0010_roster_lock"),
    ]

    operations = [
        migrations.CreateModel(
            name="RegistrationReviewFlag",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("ref", models.CharField(max_length=11)),
                ("changed_fields", models.JSONField()),
                ("reasons", models.JSONField()),
                ("state", models.CharField(max_length=10)),
                ("created_at", models.DateTimeField(db_default=Now())),
                ("resolved_at", models.DateTimeField(null=True)),
                ("resolution_reason", models.TextField(null=True)),
                (
                    "event",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=models.PROTECT,
                        related_name="+",
                        to="events.registerableevent",
                    ),
                ),
                (
                    "participant",
                    models.ForeignKey(
                        db_index=False, on_delete=models.PROTECT, related_name="+", to="accounts.account"
                    ),
                ),
                (
                    "registration",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=models.PROTECT,
                        related_name="+",
                        to="registrations.registration",
                    ),
                ),
                (
                    "resolved_by",
                    models.ForeignKey(
                        db_index=False,
                        null=True,
                        on_delete=models.PROTECT,
                        related_name="+",
                        to="accounts.account",
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="registrationreviewflag",
            constraint=models.UniqueConstraint(fields=["ref"], name="registrations_reviewflag_ref_key"),
        ),
        migrations.AddConstraint(
            model_name="registrationreviewflag",
            constraint=models.UniqueConstraint(
                fields=["registration"],
                condition=models.Q(state="OPEN"),
                name="registrations_reviewflag_one_open",
            ),
        ),
        migrations.AddIndex(
            model_name="registrationreviewflag",
            index=models.Index(fields=["state", "created_at", "id"], name="registrations_rflag_state_idx"),
        ),
        migrations.AddIndex(
            model_name="registrationreviewflag",
            index=models.Index(fields=["registration", "id"], name="registrations_rflag_reg_idx"),
        ),
        migrations.AddIndex(
            model_name="registrationreviewflag",
            index=models.Index(fields=["event", "state", "id"], name="registrations_rflag_ev_idx"),
        ),
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
        # Last so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
