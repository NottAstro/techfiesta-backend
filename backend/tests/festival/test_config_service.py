"""The platform settings service (Phase 2 Task 4, checkpoint T4-A; no HTTP yet).

FR-CFG-12 (Admin-configurable security settings, Phase 2 subset), FR-CFG-13 / AT-CFG-07 (every change audited
with before and after values and the acting Admin), FR-DATA-18 (versioned); TB-02, TB-54; SD-36 (audit
metadata shape, credential guard unchanged), SD-37 (full history snapshots), SD-38 (expected version), SD-43
(no-op refused). Everything runs on the throwaway test database.

The concurrency tests never commit an audit row (audit rows are append-only and cannot be removed): the
lock is held on a separate raw connection, and the service either meets a version that moved (and writes
nothing) or completes inside a transaction that is rolled back on purpose. The only committed changes, a
probe Admin account and a version bump, are removed and restored in `finally`.
"""

from __future__ import annotations

import threading
import time
import uuid

import pytest
from django.db import IntegrityError, connection, connections, transaction
from psycopg import sql
from psycopg.types.json import Jsonb

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.audit import service as audit
from apps.audit.models import AuditLog
from apps.audit.service import AuditError
from apps.core.logging import SECRET_KEY_PATTERN
from apps.festival.models import SETTING_FIELDS, PlatformSettings, PlatformSettingsHistory
from apps.festival.service import (
    NoSettingsChange,
    SettingsValidationError,
    StaleSettingsVersion,
    current_settings,
    update_settings,
)
from tests.db_guard import connect_guarded

pytestmark = pytest.mark.django_db

TB54 = {  # the seeded version-1 values (festival.0001)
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
    "id_document_max_bytes": 5_242_880,
    # Deliberate change (4.2a plan §12.1, review M-1, CS-9): the three public-read limits, at the column
    # defaults festival.0003 gives the existing row (nothing is seeded).
    "public_reads_per_ip": 6000,
    "public_image_reads_per_ip": 20000,
    "public_read_window_minutes": 1,
    # Deliberate change (4.4a plan §12.2, LG-13): festival.0004 gives the existing row the column default.
    "redemption_hold_expiry_minutes": 10,
    # Deliberate change (4.6a1 plan §14.3, CK-13): festival.0006 gives the existing row the column default.
    "registration_hold_minutes": 20,
    # Deliberate change (4.12a plan §13.2, RD-15): festival.0006's column defaults.
    "redemption_scans_per_participant": 60,
    "redemption_starts_per_participant": 20,
    "redemption_code_misses_per_stall": 30,
    "redemption_limit_window_minutes": 10,
    # Deliberate change (4.5 plan section 12.2, PY-18): festival.0007 gives the existing row the default of
    # 30.
    "payment_pending_timeout_minutes": 30,
    # Deliberate change (4.13a plan section 13.3, AC-16): festival.0008's column defaults.
    "accommodation_submissions_per_account": 10,
    "accommodation_submission_window_minutes": 60,
    # Deliberate change (4.6c1 plan 13.4, TM-9): festival.0010's column defaults.
    "team_lookups_per_account": 100,
    "team_lookup_window_minutes": 15,
    # Deliberate change (4.11a plan section 13.3, TU-15): festival.0010's column defaults (renumbered at
    # integration).
    "topup_initiations_per_participant": 10,
    "topup_initiation_window_minutes": 60,
    "announcement_emails_per_minute": 60,  # 4.7b1 AN-9 (deliberate change: 28 -> 29 settings)
    # 4.9b (deliberate change: the three challenge settings deferred from 4.9a, 36 -> 39)
    "challenge_min_window_minutes": 60,
    "challenge_daily_allowance": 1,
    "challenge_reminder_minutes": 60,
}
# 4.1 S-2: the keys a snapshot gains beyond the 19 integers, at their defaults (nothing configured yet).
DEFAULT_FESTIVAL_SNAPSHOT = {
    "festival_start_date": None,
    "festival_end_date": None,
    "provisional_timings": True,
    "festival_name": None,
    "edition": None,
    "theme": None,
    "tagline": None,
    "former_name": None,
    "host": None,
    "city": None,
    "contact_email": None,
    "social_links": [],
    # Deliberate change (4.4a plan review M-3): the snapshot gains the coin expiry, unset by default.
    "coin_expiry_at": None,
    # Deliberate change (4.4b plan section 11.3, AJ-15): the snapshot gains the manual-adjustment approval
    # threshold, unset by default (null: every Coin Manager adjustment waits for an Admin).
    "manual_adjustment_approval_threshold": None,
    # Deliberate change (4.11a plan section 13.3, TU-4, TU-6): the snapshot gains the top-up rate and the two
    # limits, unset by default (null: top-ups closed, no minimum, no maximum).
    "topup_coins_per_rupee": None,
    "topup_min_amount_paise": None,
    "topup_max_total_paise": None,
    # 4.15b (PG-5): unset by default, so every purge gate stays closed.
    "personal_data_retention_days": None,
    "topup_closed": False,
    # Deliberate change (4.11b2, FR-TOP-6b): the stock guard margin, unset by default (the guard is off).
    "topup_stock_guard_margin_coins": None,
    "leaderboard_name_display": "NONE",
    "challenges_live_since": None,
    "day_labels": [],
}
# The range of the PostgreSQL `integer` columns: a storage limit, not a business rule.
INT_MAX = 2_147_483_647


@pytest.fixture
def admin() -> Account:
    return Account.objects.create_account(
        "admin@example.com",
        full_name="Test Admin",
        role=Role.ADMIN,
        participant_type=ParticipantType.STAFF,
        state=AccountState.ACTIVE,
    )


def _update(admin: Account, changes: dict, *, expected_version: int = 1, reason: str = "Tighten limits"):
    return update_settings(
        changes,
        expected_version=expected_version,
        actor=admin,
        reason=reason,
        correlation_id=audit.new_correlation_id(),
    )


def _state() -> tuple:
    """Everything a refused update must leave untouched."""
    row = PlatformSettings.objects.values().get()
    return (
        row,
        list(PlatformSettingsHistory.objects.values_list("version", flat=True)),
        set(AuditLog.objects.values_list("pk", flat=True)),
    )


# --- Reading ---------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-CFG-12", "FR-DATA-18", scope="infrastructure")
def test_current_settings_returns_the_single_versioned_row_with_the_tb54_values():
    current = current_settings()
    assert (current.pk, current.version) == (1, 1)
    assert {field: getattr(current, field) for field in SETTING_FIELDS} == TB54
    # Deliberate change (4.4a plan §12.2, LG-13): 22 -> 23, the redemption hold expiry joins the integers.
    # Deliberate change (4.12a plan §13.2, RD-15): 23 -> 27, the four redemption limits join the integers.
    # Deliberate change (4.5 plan section 12.2, PY-18): + the payment pending timeout, 27 -> 28.
    # Deliberate change (4.6a1 + 1; 4.13a + 2; 4.11a + 2; 4.7b1 + 1; 4.6c1 TM-9 + 2; 4.9b + 3): 28 -> 39.
    assert len(SETTING_FIELDS) == 39


def test_current_settings_reads_the_database_every_time():
    first = current_settings()
    PlatformSettings.objects.update(otp_validity_minutes=12)
    assert current_settings().otp_validity_minutes == 12  # no cross-call cache
    assert first.otp_validity_minutes == 10


# --- One update: settings, version, history and audit together (FR-CFG-13, FR-DATA-18) ---------------------


@pytest.mark.srs("FR-CFG-13", "AT-CFG-07", "FR-DATA-18", "FR-CFG-12", scope="infrastructure")
def test_an_update_writes_the_values_the_version_a_full_history_snapshot_and_one_audit_record(admin):
    correlation = audit.new_correlation_id()
    audit_before = set(AuditLog.objects.values_list("pk", flat=True))

    updated = update_settings(
        {"otp_validity_minutes": 8, "login_failures_per_account": 4},
        expected_version=1,
        actor=admin,
        reason="Tighten limits",
        correlation_id=correlation,
    )

    after_values = {**TB54, "otp_validity_minutes": 8, "login_failures_per_account": 4}
    stored = PlatformSettings.objects.get()
    assert updated.version == stored.version == 2
    assert {field: getattr(stored, field) for field in SETTING_FIELDS} == after_values
    assert (
        stored.updated_by == admin
        and stored.updated_at > PlatformSettingsHistory.objects.get(version=1).changed_at
    )

    history = PlatformSettingsHistory.objects.get(version=2)  # SD-37: full snapshots of all 19 settings
    assert (history.changed_by, history.reason) == (admin, "Tighten limits")
    # Deliberate change (4.1 plan 10.2): the 19 integers are unchanged inside the snapshot, which also
    # holds the S-2 keys at their defaults.
    assert {f: history.before[f] for f in SETTING_FIELDS} == TB54
    assert {f: history.after[f] for f in SETTING_FIELDS} == after_values
    assert history.before == {**TB54, **DEFAULT_FESTIVAL_SNAPSHOT}
    assert history.after == {**after_values, **DEFAULT_FESTIVAL_SNAPSHOT}

    (record,) = AuditLog.objects.exclude(pk__in=audit_before)  # exactly one new audit record
    assert record.action == "config.changed" and record.module == "config"
    assert (record.actor, record.actor_role) == (admin, Role.ADMIN)
    assert (record.target_type, record.target_id) == ("platform_settings", "1")
    assert (record.previous_status, record.new_status) == ("v1", "v2")
    assert (record.reason, record.correlation_id) == ("Tighten limits", correlation)
    assert record.metadata == {  # SD-36: setting names are values, in declaration order
        "settings_version": 2,
        "changes": [
            {"field": "otp_validity_minutes", "before": 10, "after": 8},
            {"field": "login_failures_per_account", "before": 5, "after": 4},
        ],
    }


def test_successive_updates_each_take_the_next_version(admin):
    assert _update(admin, {"signups_per_ip": 40}, expected_version=1).version == 2
    assert _update(admin, {"signups_per_ip": 30}, expected_version=2).version == 3
    assert list(PlatformSettingsHistory.objects.order_by("version").values_list("version", flat=True)) == [
        1,
        2,
        3,
    ]
    assert PlatformSettingsHistory.objects.get(version=3).before["signups_per_ip"] == 40


def test_an_unchanged_value_in_the_request_is_not_reported_as_a_change(admin):
    _update(admin, {"otp_validity_minutes": 10, "otp_cooldown_minutes": 20})  # 10 is the current value
    record = AuditLog.objects.filter(action="config.changed").latest("created_at")
    assert record.metadata["changes"] == [{"field": "otp_cooldown_minutes", "before": 15, "after": 20}]


# --- The credential-key guard stays as it is, and every setting is auditable (SD-36) ------------------------


@pytest.mark.srs("FR-CFG-13", "AT-CFG-07", scope="infrastructure")
def test_all_19_settings_change_in_one_update_and_are_audited_with_the_guard_unchanged(admin):
    changes = {field: value + 1 for field, value in TB54.items()}  # staff 31 < participant 1441
    _update(admin, changes)
    record = AuditLog.objects.filter(action="config.changed").latest("created_at")
    assert [change["field"] for change in record.metadata["changes"]] == list(SETTING_FIELDS)
    assert all(change["after"] == change["before"] + 1 for change in record.metadata["changes"])


@pytest.mark.parametrize("field", SETTING_FIELDS)
def test_every_setting_on_its_own_is_auditable(admin, field):
    _update(admin, {field: TB54[field] + 1})
    record = AuditLog.objects.filter(action="config.changed").latest("created_at")
    assert record.metadata["changes"] == [{"field": field, "before": TB54[field], "after": TB54[field] + 1}]


def test_the_credential_guard_is_active_and_would_refuse_setting_names_as_keys(admin):
    # Seven setting names look like credentials; as metadata keys the unchanged guard refuses them, which is
    # why SD-36 records the names as values.
    tripping = [field for field in SETTING_FIELDS if SECRET_KEY_PATTERN.search(field)]
    assert tripping == [
        "otp_validity_minutes",
        "otp_max_failed_verifications",
        "otp_cooldown_minutes",
        "otp_requests_per_window",
        "otp_request_window_minutes",
        "temporary_password_validity_hours",
        "reset_token_validity_minutes",
    ]
    for field in tripping:
        with pytest.raises(AuditError):
            audit.record(
                "config.changed",
                actor=admin,
                reason="x",
                correlation_id=uuid.uuid4(),
                metadata={"before": {field: 1}},
            )


# --- Refusals write nothing (SD-38, SD-43, validation) ------------------------------------------------------


def test_a_stale_expected_version_is_refused_and_nothing_is_written(admin):
    _update(admin, {"signups_per_ip": 40}, expected_version=1)  # now at version 2
    before = _state()
    with pytest.raises(StaleSettingsVersion) as stale:
        _update(admin, {"signups_per_ip": 35}, expected_version=1)
    assert (stale.value.expected, stale.value.current) == (1, 2)
    assert _state() == before


@pytest.mark.parametrize("changes", [{}, {"otp_validity_minutes": 10}, dict(TB54)])
def test_an_update_that_changes_nothing_is_refused_and_writes_nothing(admin, changes):
    before = _state()
    with pytest.raises(NoSettingsChange):
        _update(admin, changes)
    assert _state() == before
    assert isinstance(NoSettingsChange(), SettingsValidationError)  # maps to VALIDATION_FAILED (SD-43)


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"otp_validity_minutes": 0}, "otp_validity_minutes"),
        ({"login_failures_per_ip": -5}, "login_failures_per_ip"),
        ({"otp_cooldown_minutes": True}, "otp_cooldown_minutes"),  # a bool is not an integer here
        ({"signups_per_ip": 2.0}, "signups_per_ip"),
        ({"signups_per_ip": "50"}, "signups_per_ip"),
        ({"signups_per_ip": None}, "signups_per_ip"),
        ({"id_document_max_bytes": INT_MAX + 1}, "id_document_max_bytes"),
        ({"favourite_colour": 3}, "favourite_colour"),  # not a setting
        ({"version": 7}, "version"),  # not editable through changes
    ],
)
def test_invalid_values_and_unknown_fields_are_refused_per_field_and_write_nothing(admin, changes, field):
    before = _state()
    with pytest.raises(SettingsValidationError) as refused:
        _update(admin, changes)
    assert set(refused.value.errors) == {field}
    assert _state() == before


def test_the_largest_permitted_value_is_accepted(admin):
    _update(admin, {"id_document_max_bytes": 52_428_800})  # AUD-21: the per-field bound, below INT_MAX
    assert current_settings().id_document_max_bytes == 52_428_800


@pytest.mark.srs("NFR-SEC-3", scope="infrastructure")
@pytest.mark.parametrize(
    "changes",
    [
        {"session_inactivity_staff_minutes": 1440},  # equal to participant
        {"session_inactivity_staff_minutes": 2000},  # longer than participant
        {"session_inactivity_participant_minutes": 30},  # equal to staff
        {"session_inactivity_staff_minutes": 60, "session_inactivity_participant_minutes": 45},
    ],
)
def test_the_staff_timeout_must_stay_shorter_than_the_participant_timeout(admin, changes):
    before = _state()
    with pytest.raises(SettingsValidationError) as refused:
        _update(admin, changes)
    assert "session_inactivity_staff_minutes" in refused.value.errors
    assert _state() == before


@pytest.mark.parametrize("reason", ["", "   "])
def test_a_reason_is_required(admin, reason):
    before = _state()
    with pytest.raises(SettingsValidationError) as refused:
        _update(admin, {"signups_per_ip": 40}, reason=reason)
    assert set(refused.value.errors) == {"reason"}
    assert _state() == before


def test_the_actor_must_be_a_saved_account():
    with pytest.raises(SettingsValidationError):
        update_settings(
            {"signups_per_ip": 40},
            expected_version=1,
            actor=None,
            reason="x",
            correlation_id=uuid.uuid4(),
        )


# --- The database constraints remain the backstop -----------------------------------------------------------


@pytest.mark.parametrize(
    "values",
    [
        {"otp_validity_minutes": 0},
        {"session_inactivity_staff_minutes": 1440},
        {"version": 0},
    ],
)
def test_the_database_constraints_still_refuse_what_the_service_refuses(values):
    with pytest.raises(IntegrityError), transaction.atomic():
        PlatformSettings.objects.update(**values)


# --- Transaction: all or nothing ----------------------------------------------------------------------------


def test_a_failure_while_auditing_rolls_back_the_settings_and_the_history_row(admin, monkeypatch):
    before = _state()

    def failing_record(*args, **kwargs):
        raise RuntimeError("the audit write failed")

    monkeypatch.setattr("apps.festival.service.audit.record", failing_record)
    with pytest.raises(RuntimeError, match="audit write failed"):
        _update(admin, {"signups_per_ip": 40})
    assert _state() == before


def test_a_failure_while_writing_history_rolls_back_the_settings(admin, monkeypatch):
    before = _state()
    original = PlatformSettingsHistory.objects.create

    def failing_create(**kwargs):
        original(**kwargs)
        raise RuntimeError("the history write failed")

    monkeypatch.setattr(PlatformSettingsHistory.objects, "create", failing_create)
    with pytest.raises(RuntimeError, match="history write failed"):
        _update(admin, {"signups_per_ip": 40})
    assert _state() == before


# --- The restricted runtime role ---------------------------------------------------------------------------


@pytest.mark.srs("FR-CFG-13", "FR-DATA-18", scope="infrastructure")
def test_the_service_runs_as_the_restricted_runtime_role(admin, as_runtime_role):
    with as_runtime_role():
        updated = _update(admin, {"reset_requests_per_ip": 25})
        assert updated.version == 2
        assert PlatformSettingsHistory.objects.filter(version=2).exists()
        assert AuditLog.objects.filter(action="config.changed", new_status="v2").exists()


# --- Two connections (SELECT … FOR UPDATE) -----------------------------------------------------------------


def _params() -> dict:
    db = connection.settings_dict
    return {
        "host": db["HOST"],
        "port": db["PORT"],
        "dbname": db["NAME"],
        "user": db["USER"],
        "password": db["PASSWORD"],
    }


def _in_thread(work):
    outcome: dict = {}

    def run():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
                cursor.execute("SELECT pg_backend_pid()")
                outcome["pid"] = cursor.fetchone()[0]
            outcome["value"] = work()
        except Exception as exc:  # noqa: BLE001  (re-raised by _join)
            outcome["error"] = exc
        finally:
            connections.close_all()

    thread = threading.Thread(target=run)
    thread.start()
    return thread, outcome


def _join(thread, outcome):
    thread.join(timeout=20)
    assert not thread.is_alive(), "the worker thread did not finish"
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


def _wait_until_blocked(observer, outcome) -> None:
    for _ in range(300):
        if "pid" in outcome:
            row = observer.execute(
                "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", [outcome["pid"]]
            ).fetchone()
            if row and row[0] == "Lock":
                return
        time.sleep(0.05)
    pytest.fail("the service never waited for the settings row lock")


class _RolledBack(Exception):
    pass


def _committed_admin(observer) -> int:
    """A committed probe Admin, visible to the worker's own connection; removed with DELETE in `finally`."""
    return observer.execute(
        "INSERT INTO accounts_account (password, role, participant_type, state, full_name, email, mobile,"
        " institution_name, city, programme, year_of_study, security_state, approval_reason, created_at,"
        " updated_at, consent_version, id_document_ref)"
        " VALUES ('!', 'ADMIN', 'STAFF', 'ACTIVE', 'Settings Probe', %s, '', '', '', '', '', 'NONE', '',"
        " now(), now(), '', '') RETURNING id",
        [f"settings-probe-{uuid.uuid4().hex[:12]}@example.com"],
    ).fetchone()[0]


def _connections():
    observer = connect_guarded(**_params(), autocommit=True)
    holder = connect_guarded(**_params())
    for conn in (observer, holder):
        conn.execute("SET lock_timeout = '10s'")  # fail fast rather than hang
    holder.commit()
    return observer, holder


def _snapshot_settings(observer) -> dict:
    """Every column of the settings row plus the history high-water mark, so the probe can restore exactly.

    The history table has no trigger (only the runtime role lacks UPDATE/DELETE); the test connects as the
    owner, so it may delete the history rows the probe added. Audit rows cannot be deleted; none are touched.
    """
    cursor = observer.execute("SELECT * FROM festival_platformsettings WHERE id = 1")
    columns = [column.name for column in cursor.description]
    row = cursor.fetchone()
    history = observer.execute(
        "SELECT coalesce(max(version), 0), count(*) FROM festival_platformsettingshistory"
    ).fetchone()
    return {"columns": columns, "row": row, "history_max": history[0], "history_count": history[1]}


def _restore_settings(observer, snapshot: dict) -> None:
    values = [Jsonb(v) if isinstance(v, dict | list) else v for v in snapshot["row"]]
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = %s").format(sql.Identifier(c)) for c in snapshot["columns"]
    )
    observer.execute(
        sql.SQL("UPDATE festival_platformsettings SET {} WHERE id = 1").format(assignments), values
    )
    observer.execute(
        "DELETE FROM festival_platformsettingshistory WHERE version > %s", [snapshot["history_max"]]
    )
    now = observer.execute(
        "SELECT coalesce(max(version), 0), count(*) FROM festival_platformsettingshistory"
    ).fetchone()
    assert now == (snapshot["history_max"], snapshot["history_count"])


@pytest.mark.srs("FR-DATA-18", scope="infrastructure")
def test_an_update_waits_for_the_row_lock_and_then_refuses_the_version_that_moved():
    # Another transaction holds the settings row and commits a new version; the waiting update then sees that
    # its expected version is stale and writes nothing.
    observer, holder = _connections()
    admin_id = _committed_admin(observer)
    snapshot = _snapshot_settings(observer)
    try:
        holder.execute("SELECT version FROM festival_platformsettings WHERE id = 1 FOR UPDATE")
        thread, outcome = _in_thread(
            lambda: _update(Account.objects.get(pk=admin_id), {"signups_per_ip": 40})
        )
        _wait_until_blocked(observer, outcome)
        holder.execute("UPDATE festival_platformsettings SET version = version + 1 WHERE id = 1")
        holder.commit()
        with pytest.raises(StaleSettingsVersion) as stale:
            _join(thread, outcome)
        assert (stale.value.expected, stale.value.current) == (1, 2)
        history = observer.execute(
            "SELECT max(version), count(*) FROM festival_platformsettingshistory"
        ).fetchone()
        audits = observer.execute(
            "SELECT count(*) FROM audit_auditlog WHERE actor_id = %s", [admin_id]
        ).fetchone()
        assert history == (1, 1) and audits == (0,)  # the refused update wrote nothing
    finally:
        holder.rollback()
        _restore_settings(observer, snapshot)  # the exact row and history as found
        observer.execute("DELETE FROM accounts_account WHERE id = %s", [admin_id])
        holder.close()
        observer.close()


def test_an_update_waits_for_the_row_lock_and_then_completes():
    # The holder releases without changing anything; the waiting update then completes. Its transaction is
    # rolled back on purpose so that no audit row is committed.
    def update_then_roll_back(admin_id: int) -> int:
        try:
            with transaction.atomic():
                updated = _update(Account.objects.get(pk=admin_id), {"signups_per_ip": 40})
                raise _RolledBack(updated.version)
        except _RolledBack as done:
            return done.args[0]
        raise AssertionError("not reached")

    observer, holder = _connections()
    admin_id = _committed_admin(observer)
    try:
        holder.execute("SELECT version FROM festival_platformsettings WHERE id = 1 FOR UPDATE")
        thread, outcome = _in_thread(lambda: update_then_roll_back(admin_id))
        _wait_until_blocked(observer, outcome)
        holder.rollback()  # release the lock
        assert _join(thread, outcome) == 2  # it completed, at version 2, after waiting
        version = observer.execute("SELECT version FROM festival_platformsettings WHERE id = 1").fetchone()[0]
        audits = observer.execute(
            "SELECT count(*) FROM audit_auditlog WHERE actor_id = %s", [admin_id]
        ).fetchone()
        assert (version, audits) == (1, (0,))  # rolled back on purpose, audit row included
    finally:
        holder.rollback()
        observer.execute("DELETE FROM accounts_account WHERE id = %s", [admin_id])
        holder.close()
        observer.close()


@pytest.mark.parametrize("days", [1, 30, 179, 3651])
def test_personal_data_retention_outside_180_to_3650_is_refused_naming_the_field(days):
    from apps.festival.registry import SPECS, ValueProblems

    parse = SPECS["personal_data_retention_days"].parse
    with pytest.raises(ValueProblems) as refused:
        parse("personal_data_retention_days", days)
    assert "from 180 to 3650" in refused.value.errors["personal_data_retention_days"]
    assert parse("personal_data_retention_days", 180) == 180
    assert parse("personal_data_retention_days", None) is None
