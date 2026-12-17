# 4.13d (docs/phase-4/4.13d-FREE-ACCOMMODATION-RECORD.md; owner decision of 17 December 2026, 22:14 IST,
# which supersedes SRS v1.4's paid accommodation; proposed v1.5 erratum):
#
# * A new application has no amount and no hold: `charge_per_person_paise`, `total_paise` and
#   `hold_expires_at` become NULL together. Historic (charged) rows keep every rule they had. A free row is
#   never PAID or EXPIRED; it goes SUBMITTED -> CONFIRMED or REJECTED. A charged row still goes through PAID.
# * Places are limited per gender option, in persons (`accommodation_genderoption.capacity`; NULL accepts
#   nobody). The total `accommodation_settings.capacity` and the charge column stay, unused.
# * `accommodation_settings.eligible_campus_ids`: the university campuses whose students may apply.
# * No data is changed, so no deferred trigger event is pending when a table is altered.
# * The reverse refuses while any free application, gender limit or chosen campus exists, or while BOOKING is
#   open (TD-42).

import importlib

from django.db import migrations, models

_booking = importlib.import_module("apps.accommodation.migrations.0002_booking")
HOLDING = _booking.HOLDING_SQL


def _replace(function_sql: str) -> str:
    return function_sql.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


_OLD_EDGES = "('CONFIRMED', 'REJECTED'), ('CONFIRMED', 'COMPLETED')\n    ) THEN"
_NEW_EDGES = (
    "('CONFIRMED', 'REJECTED'), ('CONFIRMED', 'COMPLETED'), ('SUBMITTED', 'CONFIRMED'), "
    "('SUBMITTED', 'REJECTED')\n    ) THEN"
)
_END = "    RETURN NEW;\nEND;\n$$\n"
# Added before the guard's final RETURN: the two direct edges are for rows with no amount.
_FREE_ONLY = (
    "    IF OLD.state = 'SUBMITTED' AND NEW.state IN ('CONFIRMED', 'REJECTED') "
    "AND OLD.total_paise IS NOT NULL THEN\n"
    "        RAISE EXCEPTION 'a charged application is paid before it is decided'\n"
    "            USING ERRCODE = 'restrict_violation';\n"
    "    END IF;\n"
)
if _OLD_EDGES not in _booking.APPLICATION_GUARD or _END not in _booking.APPLICATION_GUARD:
    raise RuntimeError("accommodation.0010: the 0002 application guard is not the one expected.")
APPLICATION_GUARD = (
    _replace(_booking.APPLICATION_GUARD).replace(_OLD_EDGES, _NEW_EDGES).rsplit(_END, 1)[0]
    + _FREE_ONLY
    + _END
)

# The settings row stays the capacity mutex: the insert locks it before it counts.
CAPACITY_GUARD = """
CREATE OR REPLACE FUNCTION accommodation_capacity_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    cap integer;
    held bigint;
BEGIN
    PERFORM 1 FROM accommodation_settings WHERE id = 1 FOR NO KEY UPDATE;
    SELECT capacity INTO cap FROM accommodation_genderoption WHERE code = NEW.gender_code;
    SELECT COALESCE(SUM(occupant_count), 0) INTO held FROM accommodation_application
        WHERE state IN __HOLDING__ AND gender_code = NEW.gender_code;
    IF cap IS NULL OR held > cap THEN
        RAISE EXCEPTION 'accommodation capacity is exhausted (FR-ACM-12d)'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'accommodation_capacity';
    END IF;
    RETURN NULL;
END;
$$
""".replace("__HOLDING__", HOLDING)

OPTION_LIMIT_GUARD = """
CREATE FUNCTION accommodation_option_limit_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    held bigint;
BEGIN
    IF NEW.capacity IS NOT DISTINCT FROM OLD.capacity THEN
        RETURN NEW;
    END IF;
    PERFORM 1 FROM accommodation_settings WHERE id = 1 FOR NO KEY UPDATE;
    SELECT COALESCE(SUM(occupant_count), 0) INTO held FROM accommodation_application
        WHERE state IN __HOLDING__ AND gender_code = NEW.code;
    IF held > COALESCE(NEW.capacity, 0) THEN
        RAISE EXCEPTION 'capacity may not be lower than the places held'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'accommodation_capacity';
    END IF;
    RETURN NEW;
END;
$$
""".replace("__HOLDING__", HOLDING)

SETTINGS_GUARD = """
CREATE OR REPLACE FUNCTION accommodation_settings_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.id <> OLD.id OR NEW.version <> OLD.version + 1 THEN
        RAISE EXCEPTION 'accommodation settings change one version at a time'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.intake_mode = 'BOOKING' AND NOT EXISTS (SELECT 1 FROM accommodation_genderoption WHERE active) THEN
        RAISE EXCEPTION 'BOOKING cannot open while no gender option is active (ED-C5)'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'accommodation_open_needs_gender';
    END IF;
    RETURN NEW;
END;
$$
"""

_PAID_IF_CHARGED = "(paid_at IS NOT NULL) = (total_paise IS NOT NULL)"
_UNDECIDED = (
    "confirmed_at IS NULL AND confirmed_by_id IS NULL AND rejected_at IS NULL AND rejected_by_id IS NULL "
    "AND rejection_reason IS NULL"
)
NEW_STATE_SHAPE = (
    "ADD CONSTRAINT accommodation_app_state_shape CHECK (CASE state "
    f"WHEN 'SUBMITTED' THEN paid_at IS NULL AND {_UNDECIDED} AND expired_at IS NULL AND completed_at IS NULL "
    f"WHEN 'PAID' THEN total_paise IS NOT NULL AND paid_at IS NOT NULL AND {_UNDECIDED} "
    "AND expired_at IS NULL AND completed_at IS NULL "
    f"WHEN 'CONFIRMED' THEN {_PAID_IF_CHARGED} AND confirmed_at IS NOT NULL AND rejected_at IS NULL "
    "AND rejected_by_id IS NULL AND rejection_reason IS NULL AND expired_at IS NULL AND completed_at IS NULL "
    f"WHEN 'REJECTED' THEN {_PAID_IF_CHARGED} AND rejected_at IS NOT NULL AND rejected_by_id IS NOT NULL "
    "AND rejection_reason IS NOT NULL AND btrim(rejection_reason) <> '' AND expired_at IS NULL "
    "AND completed_at IS NULL "
    f"WHEN 'EXPIRED' THEN total_paise IS NOT NULL AND paid_at IS NULL AND expired_at IS NOT NULL "
    f"AND {_UNDECIDED} AND completed_at IS NULL "
    f"WHEN 'COMPLETED' THEN {_PAID_IF_CHARGED} AND confirmed_at IS NOT NULL AND completed_at IS NOT NULL "
    "AND rejected_at IS NULL AND rejected_by_id IS NULL AND rejection_reason IS NULL AND expired_at IS NULL "
    "ELSE false END)"
)
NEW_AMOUNTS = (
    "ADD CONSTRAINT accommodation_app_amounts CHECK ("
    "(charge_per_person_paise IS NULL AND total_paise IS NULL AND hold_expires_at IS NULL) "
    "OR (charge_per_person_paise IS NOT NULL AND total_paise IS NOT NULL AND hold_expires_at IS NOT NULL "
    "AND charge_per_person_paise BETWEEN 100 AND 250000000 "
    "AND total_paise = charge_per_person_paise * occupant_count))"
)
NEW_COMPLETE = (
    "ADD CONSTRAINT accommodation_settings_booking_complete CHECK (intake_mode <> 'BOOKING' "
    "OR (first_night IS NOT NULL AND opens_at IS NOT NULL AND closes_at IS NOT NULL "
    "AND btrim(privacy_approval_ref) <> '' AND welfare_retention_days IS NOT NULL))"
)


def _old_check(name: str) -> str:
    """The `ADD CONSTRAINT <name> ...` text of 0002, for the reverse."""
    for statement in _booking.CHECKS:
        start = statement.find(f"ADD CONSTRAINT {name} ")
        if start < 0:
            continue
        rest = statement[start:]
        end = rest.find(", ADD CONSTRAINT ")
        return rest if end < 0 else rest[:end]
    raise RuntimeError(f"accommodation.0010: no constraint {name} in 0002.")


def _swap(table: str, name: str, added: str) -> list[str]:
    return [f"ALTER TABLE {table} DROP CONSTRAINT {name}", f"ALTER TABLE {table} {added}"]


_CHECKS = (
    ("accommodation_application", "accommodation_app_state_shape", NEW_STATE_SHAPE),
    ("accommodation_application", "accommodation_app_amounts", NEW_AMOUNTS),
    ("accommodation_settings", "accommodation_settings_booking_complete", NEW_COMPLETE),
)

FORWARD = [
    *[statement for table, name, added in _CHECKS for statement in _swap(table, name, added)],
    "ALTER TABLE accommodation_genderoption ADD CONSTRAINT accommodation_option_capacity "
    "CHECK (capacity IS NULL OR capacity BETWEEN 0 AND 100000)",
    APPLICATION_GUARD,
    CAPACITY_GUARD,
    SETTINGS_GUARD,
    OPTION_LIMIT_GUARD,
    "CREATE TRIGGER accommodation_option_limit_guard BEFORE UPDATE ON accommodation_genderoption "
    "FOR EACH ROW EXECUTE FUNCTION accommodation_option_limit_guard()",
]
REVERSE = [
    "DROP TRIGGER accommodation_option_limit_guard ON accommodation_genderoption",
    "DROP FUNCTION accommodation_option_limit_guard()",
    _replace(_booking.SETTINGS_GUARD),
    _replace(_booking.CAPACITY_GUARD),
    _replace(_booking.APPLICATION_GUARD),
    "ALTER TABLE accommodation_genderoption DROP CONSTRAINT accommodation_option_capacity",
    *[statement for table, name, _ in _CHECKS for statement in _swap(table, name, _old_check(name))],
]


def refuse_reverse_while_values_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "LOCK TABLE accommodation_settings, accommodation_genderoption, accommodation_application "
            "IN SHARE MODE"
        )
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM accommodation_application WHERE total_paise IS NULL) "
            "OR EXISTS (SELECT 1 FROM accommodation_genderoption WHERE capacity IS NOT NULL) "
            "OR EXISTS (SELECT 1 FROM accommodation_settings "
            "WHERE eligible_campus_ids <> '[]'::jsonb OR intake_mode = 'BOOKING')"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply accommodation.0010: free applications, gender limits, eligible campuses "
                "or an open BOOKING exist (TD-42)."
            )


class Migration(migrations.Migration):

    dependencies = [("accommodation", "0009_gender_options_male_female")]

    operations = [
        migrations.AddField("genderoption", "capacity", models.IntegerField(null=True)),
        migrations.AddField(
            "settings",
            "eligible_campus_ids",
            models.JSONField(db_default=models.Value([], models.JSONField()), default=list),
        ),
        migrations.AlterField("application", "charge_per_person_paise", models.BigIntegerField(null=True)),
        migrations.AlterField("application", "total_paise", models.BigIntegerField(null=True)),
        migrations.AlterField("application", "hold_expires_at", models.DateTimeField(null=True)),
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
        # Last forward operation, first in reverse (TD-42): lock, then check, before anything is dropped.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_values_exist),
    ]
