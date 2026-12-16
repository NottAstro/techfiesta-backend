"""Platform settings, settings history and the campus list (TB-01, TB-02; SD-14, SD-20)."""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, connection, transaction
from django.db.models import ProtectedError
from psycopg import sql as psycopg_sql

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.audit.models import AuditLog
from apps.core.db import privileges
from apps.festival.models import SETTING_FIELDS, Campus, PlatformSettings, PlatformSettingsHistory

pytestmark = pytest.mark.django_db

CHECK_VIOLATION = "23514"
UNIQUE_VIOLATION = "23505"
INSUFFICIENT_PRIVILEGE = "42501"

TB54_INITIAL = {
    "otp_validity_minutes": 10,
    "otp_max_failed_verifications": 5,
    "otp_cooldown_minutes": 15,
    "otp_requests_per_window": 3,
    "otp_request_window_minutes": 15,
    "setup_link_validity_hours": 24,
    "temporary_password_validity_hours": 24,
    "reset_token_validity_minutes": 10,
    "session_inactivity_staff_minutes": 30,
    "session_inactivity_participant_minutes": 1440,
    "login_failures_per_account": 5,
    "login_failures_per_ip": 100,
    "login_failure_window_minutes": 15,
    "reset_requests_per_account": 3,
    "reset_requests_per_ip": 30,
    "reset_request_window_minutes": 15,
    "signups_per_ip": 50,
    "signup_window_minutes": 60,
    "id_document_max_bytes": 5242880,
}
# Deliberate change (4.2a plan §12.1, review M-1): the version-1 history row keeps the original 19 keys
# (festival.0003 rewrites no history), while the settings row now also has the three public-read limits at
# their column defaults.
TB54_CURRENT = {
    **TB54_INITIAL,
    "public_reads_per_ip": 6000,
    "public_image_reads_per_ip": 20000,
    "public_read_window_minutes": 1,
    # Deliberate change (4.4a plan §12.2, LG-13): festival.0004's column default; TB54_INITIAL (version 1) is
    # unchanged, the migration rewrites no history.
    "redemption_hold_expiry_minutes": 10,
    # Deliberate change (4.6a1 plan §14.3, CK-13): festival.0006's column default; version 1 is unchanged.
    "registration_hold_minutes": 20,
    # Deliberate change (4.12a plan §13.2, RD-15): festival.0006's column defaults; TB54_INITIAL is unchanged.
    "redemption_scans_per_participant": 60,
    "redemption_starts_per_participant": 20,
    "redemption_code_misses_per_stall": 30,
    "redemption_limit_window_minutes": 10,
    # Deliberate change (4.5 plan section 12.2, PY-18): festival.0007's column default; TB54_INITIAL is
    # unchanged.
    "payment_pending_timeout_minutes": 30,
    # Deliberate change (4.13a plan section 13.3, AC-16): festival.0008's column defaults.
    "accommodation_submissions_per_account": 10,
    "accommodation_submission_window_minutes": 60,
    # Deliberate change (4.6c1 plan 13.4, TM-9): festival.0010's column defaults.
    "team_lookups_per_account": 100,
    "team_lookup_window_minutes": 15,
    # Deliberate change (4.11a plan section 13.3, TU-15): festival.0010's column defaults; TB54_INITIAL is
    # unchanged.
    "topup_initiations_per_participant": 10,
    "topup_initiation_window_minutes": 60,
    "announcement_emails_per_minute": 60,  # 4.7b1 AN-9 (deliberate change: 28 -> 29 settings)
    # 4.9b (deliberate change: the three challenge settings deferred from 4.9a, 36 -> 39)
    "challenge_min_window_minutes": 60,
    "challenge_daily_allowance": 1,
    "challenge_reminder_minutes": 60,
}
SEED_REASON = "Initial values (TB-54, approved 2026-12-06)"
SEED_AUDIT_ID = uuid.uuid5(uuid.NAMESPACE_URL, "urn:techfiesta:migration:festival.0001:settings-seed:audit")
SEED_CORRELATION_ID = uuid.uuid5(uuid.NAMESPACE_URL, "urn:techfiesta:migration:festival.0001:settings-seed")


def _sqlstate(statement: str, params=()) -> str | None:
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", None)
    return None


# --- The seed (SD-20) -------------------------------------------------------------------------------------


@pytest.mark.srs("FR-CFG-12", "FR-DATA-18", scope="infrastructure")
def test_the_migration_seeds_settings_version_1_with_the_tb54_values():
    assert set(SETTING_FIELDS) == set(TB54_CURRENT)  # 4.2a: 19 seeded values and 3 column defaults
    row = PlatformSettings.objects.get()
    assert (row.pk, row.version, row.updated_by_id) == (1, 1, None)
    assert {field: getattr(row, field) for field in SETTING_FIELDS} == TB54_CURRENT


@pytest.mark.srs("FR-CFG-15", "FR-DATA-18", scope="infrastructure")
def test_the_migration_records_history_version_1():
    entry = PlatformSettingsHistory.objects.get()
    assert (entry.version, entry.changed_by_id, entry.before) == (1, None, None)
    assert entry.after == TB54_INITIAL
    assert entry.reason == SEED_REASON


@pytest.mark.srs("FR-CFG-13", "FR-AUD-1", scope="infrastructure")
def test_the_migration_writes_exactly_one_deterministic_system_audit_record():
    seeded = AuditLog.objects.filter(action="config.changed")
    assert seeded.count() == 1
    record = seeded.get()
    assert record.audit_id == SEED_AUDIT_ID  # deterministic identity (seed idempotency)
    assert record.correlation_id == SEED_CORRELATION_ID
    assert (record.actor_id, record.actor_role) == (None, "SYSTEM")
    assert record.module == "config"
    assert (record.target_type, record.target_id, record.new_status) == ("platform_settings", "1", "v1")
    assert record.reason == SEED_REASON
    assert record.metadata == {"settings_version": 1, "source": "migration festival.0001"}


# --- Settings integrity --------------------------------------------------------------------------------


def test_settings_are_a_singleton():
    assert _sqlstate("INSERT INTO festival_platformsettings (id, version) VALUES (2, 1)") == CHECK_VIOLATION


@pytest.mark.parametrize("field", ["otp_validity_minutes", "signups_per_ip", "id_document_max_bytes"])
def test_settings_values_must_be_positive(field):
    statement = psycopg_sql.SQL("UPDATE festival_platformsettings SET {} = 0 WHERE id = 1").format(
        psycopg_sql.Identifier(field)
    )
    assert _sqlstate(statement.as_string(connection.connection)) == CHECK_VIOLATION


@pytest.mark.srs("NFR-SEC-3", scope="infrastructure")
def test_staff_sessions_must_time_out_sooner_than_participant_sessions():
    statement = (
        "UPDATE festival_platformsettings SET session_inactivity_staff_minutes = %s,"
        " session_inactivity_participant_minutes = %s WHERE id = 1"
    )
    assert _sqlstate(statement, [60, 60]) == CHECK_VIOLATION
    assert _sqlstate(statement, [90, 60]) == CHECK_VIOLATION
    assert _sqlstate(statement, [20, 60]) is None


# --- Settings history: append-only by privilege removal only (SD-14) -------------------------------------


def test_history_versions_are_unique_and_need_a_reason():
    insert = "INSERT INTO festival_platformsettingshistory (version, reason, after) VALUES (%s, %s, '{}')"
    assert _sqlstate(insert, [1, "duplicate"]) == UNIQUE_VIOLATION
    assert _sqlstate(insert, [2, ""]) == CHECK_VIOLATION
    assert _sqlstate(insert, [0, "zero"]) == CHECK_VIOLATION


@pytest.mark.srs("FR-CFG-15", "FR-DATA-18", scope="infrastructure")
def test_the_runtime_role_can_add_and_read_history_but_never_change_it(as_runtime_role):
    with as_runtime_role():
        insert = "INSERT INTO festival_platformsettingshistory (version, reason, after) VALUES (%s, %s, '{}')"
        assert _sqlstate(insert, [2, "next"]) is None
        assert _sqlstate("SELECT * FROM festival_platformsettingshistory") is None
        assert _sqlstate("UPDATE festival_platformsettingshistory SET reason = 'x'") == INSUFFICIENT_PRIVILEGE
        assert _sqlstate("DELETE FROM festival_platformsettingshistory") == INSUFFICIENT_PRIVILEGE
        assert _sqlstate("TRUNCATE festival_platformsettingshistory") == INSUFFICIENT_PRIVILEGE
    assert PlatformSettingsHistory.objects.get(version=1).reason == SEED_REASON


def test_history_is_registered_append_only_and_has_no_triggers():
    assert "festival_platformsettingshistory" in privileges.APPEND_ONLY_TABLES
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_trigger"
            " WHERE tgrelid = 'festival_platformsettingshistory'::regclass AND NOT tgisinternal"
        )
        assert cursor.fetchone()[0] == 0  # SD-14: privilege removal only


# --- Campus list (TB-01; OD-14: ships empty) -------------------------------------------------------------


def test_the_campus_list_ships_empty():
    assert not Campus.objects.exists()


def test_campus_names_are_unique_ignoring_case_and_never_empty():
    Campus.objects.create(name="Test Campus A")
    assert (
        _sqlstate(
            "INSERT INTO festival_campus (name, display_order, is_active, updated_at)"
            " VALUES ('test campus a', 0, true, now())"
        )
        == UNIQUE_VIOLATION
    )
    assert (
        _sqlstate(
            "INSERT INTO festival_campus (name, display_order, is_active, updated_at)"
            " VALUES ('', 0, true, now())"
        )
        == CHECK_VIOLATION
    )


def test_a_campus_in_use_cannot_be_deleted():
    campus = Campus.objects.create(name="Test Campus B")
    Account.objects.create_account(
        "campus-user@example.com",
        full_name="Test Person",
        role=Role.PARTICIPANT,
        participant_type=ParticipantType.NMIMS,
        state=AccountState.PENDING_OTP,
        campus=campus,
    )
    with pytest.raises(ProtectedError):
        campus.delete()
