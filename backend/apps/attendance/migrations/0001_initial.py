# 4.6e (docs/phase-4/4.6e-CHECKIN-CP0-PLAN.md section 4; CI-2, CI-10, CI-11): the attendance record.
#
# * One row per registration: `UNIQUE (registration_id)` is the exactly-once guarantee (FR-REG-28, CI-10).
#   `(registration_id, event_id, participant_id)` is a composite foreign key to the attendee key of
#   `registrations.0005`, so a record's event and participant ARE its registration's. NOT DEFERRABLE, MATCH
#   SIMPLE (every column is NOT NULL).
# * The method-shape CHECK (every branch tests each nullable column with IS [NOT] NULL, so it cannot evaluate
#   to NULL and let a row through): QR and KEY are recorded at the instant of the scan (`attended_at =
#   recorded_at`); KEY needs a reason code; MANUAL needs the free-text reason and may be dated earlier.
# * A deferred constraint trigger on `registrations_registration` (CI-11): a registration that ends a
#   transaction `CHECKED_IN` (inserted so, or moved there by an UPDATE of its state) has its attendance record
#   (review L2). The edge itself
#   (CONFIRMED -> CHECKED_IN) is `registrations.0006`.
# * Append-only by privilege: the runtime role's UPDATE, DELETE and TRUNCATE are revoked by the last operation,
#   inside this migration's transaction (self-contained, as audit.0001). The reverse refuses while the table has
#   a row (TD-42), after locking it, and runs first in reverse.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

TABLE = "attendance_attendancerecord"

CHECKS = [
    ("attendance_record_ref_format", "ref ~ '^CI-[0-9A-HJKMNP-TV-Z]{8}$'"),
    (
        "attendance_record_method_shape",
        "(method = 'QR' AND key_reason IS NULL AND reason IS NULL AND attended_at = recorded_at) "
        "OR (method = 'KEY' AND key_reason IS NOT NULL "
        "AND key_reason IN ('CAMERA_UNAVAILABLE', 'QR_UNREADABLE', 'NO_QR_PRESENTED') "
        "AND reason IS NULL AND attended_at = recorded_at) "
        "OR (method = 'MANUAL' AND key_reason IS NULL AND reason IS NOT NULL "
        "AND char_length(btrim(reason)) BETWEEN 1 AND 500 AND attended_at <= recorded_at)",
    ),
    (
        "attendance_record_device_label",
        "device_label IS NULL OR char_length(device_label) BETWEEN 1 AND 40",
    ),
    (
        "attendance_record_session_format",
        "staff_session_id IS NULL OR staff_session_id ~ '^[0-9a-f]{64}$'",
    ),
]
FORWARD = [
    f"ALTER TABLE {TABLE}\n    "
    + ",\n    ".join(f"ADD CONSTRAINT {name} CHECK ({expression})" for name, expression in CHECKS),
    f"""ALTER TABLE {TABLE}
    ADD CONSTRAINT attendance_record_attendee_fk FOREIGN KEY (registration_id, event_id, participant_id)
        REFERENCES registrations_registration (id, event_id, participant_id)""",
]
REVERSE = [
    f"ALTER TABLE {TABLE} DROP CONSTRAINT attendance_record_attendee_fk",
    f"ALTER TABLE {TABLE} " + ", ".join(f"DROP CONSTRAINT {name}" for name, _ in reversed(CHECKS)),
]

REQUIRE_RECORD_FUNCTION = """
CREATE FUNCTION attendance_require_record() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.state = 'CHECKED_IN' AND NOT EXISTS (
        SELECT 1 FROM attendance_attendancerecord WHERE registration_id = NEW.id
    ) THEN
        RAISE EXCEPTION 'a registration is checked in only with its attendance record'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NULL;
END;
$$
"""
REQUIRE_RECORD_TRIGGER = """
CREATE CONSTRAINT TRIGGER attendance_checked_in_needs_record
    AFTER INSERT OR UPDATE OF state ON registrations_registration
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.state = 'CHECKED_IN')
    EXECUTE FUNCTION attendance_require_record()
"""
DROP_TRIGGER = [
    "DROP TRIGGER attendance_checked_in_needs_record ON registrations_registration",
    "DROP FUNCTION attendance_require_record()",
]


def revoke_runtime_mutation(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
        table=sql.Identifier(TABLE), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
    )
    with connection.cursor() as cursor:
        cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """TD-42: the reverse drops the table, never while it holds a row. It is locked first."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {TABLE} IN SHARE MODE")
        cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {TABLE})")
        if cursor.fetchone()[0]:
            raise RuntimeError(f"Refusing to unapply attendance.0001: {TABLE} holds rows (TD-42).")


class Migration(migrations.Migration):

    atomic = True
    initial = True

    dependencies = [
        ("events", "0003_option_owner_key"),
        ("registrations", "0006_checked_in"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AttendanceRecord",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ref", models.CharField(max_length=11)),
                ("method", models.CharField(max_length=6)),
                ("key_reason", models.CharField(max_length=20, null=True)),
                ("reason", models.CharField(max_length=500, null=True)),
                ("attended_at", models.DateTimeField()),
                ("recorded_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("staff_session_id", models.CharField(max_length=64, null=True)),
                ("device_label", models.CharField(max_length=40, null=True)),
                ("correlation_id", models.UUIDField()),
                ("event", models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="events.registerableevent")),
                ("participant", models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("registration", models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="registrations.registration")),
                ("staff", models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddConstraint(
            model_name="attendancerecord",
            constraint=models.UniqueConstraint(fields=("ref",), name="attendance_record_ref_key"),
        ),
        migrations.AddConstraint(
            model_name="attendancerecord",
            constraint=models.UniqueConstraint(fields=("registration",), name="attendance_record_registration_key"),
        ),
        migrations.AddIndex(
            model_name="attendancerecord",
            index=models.Index(fields=["event", "method"], name="attendance_record_event_idx"),
        ),
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        migrations.RunSQL(
            sql=[REQUIRE_RECORD_FUNCTION, REQUIRE_RECORD_TRIGGER],
            reverse_sql=DROP_TRIGGER,
        ),
        migrations.RunPython(revoke_runtime_mutation, refuse_reverse_while_rows_exist),
    ]
