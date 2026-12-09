"""Password change, setup links, temporary passwords and forced resets (Phase 2 Task 9), through the real
endpoints; plus a two-connection race on reset-token consumption.

FR-RBAC-14a–14m, 14s, 14t; FR-DATA-27, 28; OD-30 b; TB-45; I-6, I-10, I-11; AT-ACC-36, 38–44, 51–53.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import timedelta

import pytest
from django.conf import settings
from django.core import mail
from django.db import connection, connections
from django.utils import timezone

from apps.accounts import admin_set, credentials
from apps.accounts.credentials import CredentialError
from apps.accounts.models import (
    Account,
    AccountSession,
    AccountState,
    CredentialSetupToken,
    Role,
    SecurityState,
)
from apps.accounts.services import password as password_service
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, account, refused
from tests.db_guard import connect_guarded
from tests.security.routes import walk

pytestmark = pytest.mark.django_db
CHANGE, SETUP = "/api/auth/password/change", "/api/auth/password/setup"
NEW = "a brand new password"


@pytest.fixture(autouse=True)
def no_floor(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _admin() -> Api:
    api = Api()
    assert api.login(account(role=Role.ADMIN).email).status_code == 200
    return api


def _signed_in(person: Account, password: str = PASSWORD) -> Api:
    api = Api()
    assert api.login(person.email, password).status_code == 200, "sign-in failed"
    return api


def _issue(admin: Api, target: Account, mechanism: str, **extra):
    return admin.post(f"/api/admin/accounts/{target.pk}/credential-setup", {"mechanism": mechanism, **extra})


def _force(admin: Api, target: Account, reason: str = "Suspected compromise"):
    return admin.post(f"/api/admin/accounts/{target.pk}/force-password-reset", {"reason": reason})


def _link_token() -> str:
    return re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)


def _setup(token: str, new: str = NEW, confirm: str | None = None):
    return Api().post(
        SETUP, {"setup_token": token, "new_password": new, "new_password_confirm": confirm or new}
    )


# --- Password change (I-10, TB-45, OD-30 b) -----------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14i", "FR-RBAC-14j", "FR-RBAC-14t", "NFR-SEC-2", scope="infrastructure")
def test_a_must_change_account_changes_its_password_and_every_session_ends(sent):
    staff = account(role=Role.VOLUNTEER, security=SecurityState.MUST_CHANGE_PASSWORD)
    laptop, phone = _signed_in(staff), _signed_in(staff)
    response = sent(lambda: laptop.post(CHANGE, {"current": PASSWORD, "next": NEW}))
    assert response.json() == {
        "ok": True,
        "message": "Password changed. Sign in again with the new password.",
    }
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.NONE and staff.check_password(NEW)
    for client in (laptop, phone):  # TB-45: the current session too
        refused(client.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
    assert _signed_in(staff, NEW).get("/api/admin/config").status_code == 403  # now past the gate
    assert mail.outbox[-1].to == [staff.email] and "was changed on" in mail.outbox[-1].body


@pytest.mark.srs("FR-RBAC-14p", "FR-RBAC-14l", scope="infrastructure")
def test_od_30_b_a_forced_reset_cannot_be_cleared_by_password_change():
    staff = account(role=Role.VOLUNTEER, security=SecurityState.FORCE_PASSWORD_RESET)
    api = _signed_in(staff)  # allowed to sign in; the gate restricts it
    body = refused(api.post(CHANGE, {"current": PASSWORD, "next": NEW}), 403, "PASSWORD_CHANGE_REQUIRED")
    assert "reset" in body["message"]
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.FORCE_PASSWORD_RESET and staff.check_password(PASSWORD)


@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_a_wrong_current_password_is_refused_on_its_field_audited_and_limited():
    person = account()
    api = _signed_in(person)
    for _ in range(5):
        body = refused(api.post(CHANGE, {"current": "wrong", "next": NEW}), 401, "INVALID_CREDENTIALS")
        assert (body["field"], body["error"]) == ("current", "That isn't your current password.")
    refused(api.post(CHANGE, {"current": PASSWORD, "next": NEW}), 429, "RATE_LIMITED")
    failures = AuditLog.objects.filter(action=AuditAction.LOGIN_FAILED, actor=person)
    assert failures.count() == 5 and failures.first().metadata == {"outcome": "wrong_current_password"}
    person.refresh_from_db()
    assert person.check_password(PASSWORD)


@pytest.mark.parametrize(
    ("body", "field"), [({"current": PASSWORD, "next": "short"}, "next"), ({"next": NEW}, "current")]
)
def test_an_invalid_change_request_is_refused_per_field(body, field):
    assert field in refused(_signed_in(account()).post(CHANGE, body), 400, "VALIDATION_FAILED")["errors"]


def test_password_change_needs_a_session_and_the_csrf_token():
    refused(Api().post(CHANGE, {"current": PASSWORD, "next": NEW}), 401, "AUTHENTICATION_REQUIRED")
    refused(
        _signed_in(account()).post(CHANGE, {"current": PASSWORD, "next": NEW}, csrf=False), 403, "FORBIDDEN"
    )


@pytest.mark.srs("FR-RBAC-14p", "AT-ACC-48")
def test_AT_ACC_48_a_restricted_account_reaches_each_real_allowlisted_endpoint():
    api = _signed_in(account(security=SecurityState.MUST_CHANGE_PASSWORD))
    reached = {
        "me": api.get("/api/auth/me").status_code,
        "change": api.post(CHANGE, {}).status_code,
        "reset request": api.post("/api/auth/password/reset/request", {}).status_code,
        "reset verify": api.post("/api/auth/password/reset/verify", {}).status_code,
        "reset complete": api.post("/api/auth/password/reset/complete", {}).status_code,
    }
    assert reached == {
        "me": 200,
        "change": 400,
        "reset request": 400,
        "reset verify": 400,
        "reset complete": 400,
    }
    refused(api.get("/api/admin/config"), 403, "PASSWORD_CHANGE_REQUIRED")
    assert api.post("/api/auth/logout").status_code == 200


@pytest.mark.srs("FR-RBAC-14s", "AT-ACC-51")
def test_AT_ACC_51_no_endpoint_clears_a_security_state_without_a_password_change():
    # The source-tree scan (test_password_writer) proves no other code assigns the state; here every real
    # route is called with every unsafe method by the restricted account itself, and the state survives.
    staff = account(role=Role.VOLUNTEER, security=SecurityState.FORCE_PASSWORD_RESET)
    for route in walk("config.urls"):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            api = _signed_in(staff)
            api.client.generic(
                method,
                route.url,
                json.dumps({"current": PASSWORD, "next": NEW, "state": "NONE", "security_state": "NONE"}),
                content_type="application/json",
                HTTP_X_CSRFTOKEN=api.token,
            )
            staff.refresh_from_db()
            assert staff.security_state == SecurityState.FORCE_PASSWORD_RESET, (method, route.url)


# --- Setup links (FR-RBAC-14a–14d) --------------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14a", "FR-RBAC-14d", "AT-ACC-36", scope="infrastructure")
def test_a_setup_link_is_emailed_and_admin_never_sees_a_password(sent):
    staff = account(role=Role.EVENT_COORDINATOR)
    signed_in = _signed_in(staff)
    response = sent(lambda: _issue(_admin(), staff, "SETUP_LINK"))
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    assert response.json() == {
        "ok": True,
        "mechanism": "SETUP_LINK",
        "expires_at": None,
        "validity_hours": 24,
    }
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.PENDING_PASSWORD_SETUP
    assert (
        mail.outbox[-1].to == [staff.email]
        and f"{settings.SETUP_LINK_BASE_URL}?token=" in mail.outbox[-1].body
    )
    refused(signed_in.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")  # sessions ended
    refused(Api().login(staff.email), 401, "PASSWORD_SETUP_PENDING")  # FR-RBAC-14d


@pytest.mark.srs("FR-RBAC-14b", "AT-ACC-38", "FR-RBAC-14s")
def test_AT_ACC_38_a_setup_link_sets_the_password_clears_the_state_and_is_consumed(sent):
    staff = account(role=Role.VOLUNTEER)
    sent(lambda: _issue(_admin(), staff, "SETUP_LINK"))
    response = _setup(_link_token())
    assert response.json() == {"ok": True, "message": "Password set. Sign in with the new password."}
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.NONE and staff.check_password(NEW)
    assert CredentialSetupToken.objects.get(account=staff, kind="SETUP_LINK").consumed_at is not None
    assert AuditLog.objects.filter(action=AuditAction.SETUP_LINK_CONSUMED, actor=staff).count() == 1
    assert _signed_in(staff, NEW)  # I-11: not signed in by the setup itself; signs in normally


@pytest.mark.srs("FR-RBAC-14b", "AT-ACC-39")
def test_AT_ACC_39_a_setup_link_reused_is_refused(sent):
    staff = account(role=Role.VOLUNTEER)
    sent(lambda: _issue(_admin(), staff, "SETUP_LINK"))
    token = _link_token()
    assert _setup(token).status_code == 200
    body = refused(_setup(token, "a different password"), 400, "SETUP_TOKEN_INVALID")
    assert body["field"] == "setup_token"


@pytest.mark.srs("FR-RBAC-14b", "AT-ACC-40")
def test_AT_ACC_40_a_setup_link_used_after_its_expiry_is_refused(sent):
    staff = account(role=Role.VOLUNTEER)
    sent(lambda: _issue(_admin(), staff, "SETUP_LINK"))
    CredentialSetupToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    refused(_setup(_link_token()), 400, "SETUP_TOKEN_EXPIRED")


@pytest.mark.srs("FR-RBAC-14c", "AT-ACC-41", "FR-DATA-30")
def test_AT_ACC_41_a_reissued_setup_link_makes_the_previous_one_stop_working(sent):
    staff, admin = account(role=Role.VOLUNTEER), _admin()
    sent(lambda: _issue(admin, staff, "SETUP_LINK"))
    first = _link_token()
    _issue(admin, staff, "SETUP_LINK")  # not yet sent: the old link already stops working (IMP-22)
    refused(_setup(first), 400, "SETUP_TOKEN_INVALID")


def test_a_setup_mismatch_consumes_nothing(sent):
    staff = account(role=Role.VOLUNTEER)
    sent(lambda: _issue(_admin(), staff, "SETUP_LINK"))
    token = _link_token()
    refused(_setup(token, NEW, "other"), 400, "PASSWORD_MISMATCH")
    assert _setup(token).status_code == 200


# --- Temporary passwords (FR-RBAC-14e–14i) ------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14e", "AT-ACC-42")
def test_AT_ACC_42_a_temporary_password_is_system_generated_and_cannot_be_chosen(monkeypatch):
    staff, admin = account(role=Role.VOLUNTEER), _admin()
    body = refused(
        _issue(admin, staff, "TEMPORARY_PASSWORD", temporary_password="Chosen123"), 400, "VALIDATION_FAILED"
    )
    assert "temporary_password" in body["errors"]
    drawn = []
    real_choice = credentials.secrets.choice
    monkeypatch.setattr(
        credentials.secrets, "choice", lambda alphabet: drawn.append(alphabet) or real_choice(alphabet)
    )
    issued = _issue(admin, staff, "TEMPORARY_PASSWORD").json()
    assert (
        drawn.count(credentials.TEMPORARY_PASSWORD_ALPHABET) == 16 and len(issued["temporary_password"]) == 16
    )


@pytest.mark.srs("FR-RBAC-14f", "AT-ACC-43")
def test_AT_ACC_43_four_temporary_passwords_issued_through_the_endpoint_all_differ():
    admin = _admin()
    first, second = account(role=Role.VOLUNTEER), account(role=Role.VOLUNTEER)
    values = [
        _issue(admin, target, "TEMPORARY_PASSWORD").json()["temporary_password"]
        for target in (first, second, first, second)
    ]
    assert len(set(values)) == 4
    for value in values:
        assert not any(part in value.casefold() for part in ["test", "person", "user", "example"])


@pytest.mark.srs("FR-RBAC-14h", "AT-ACC-44")
@pytest.mark.srs("FR-RBAC-14m", scope="infrastructure")  # account creation audit: Task 10
def test_AT_ACC_44_a_temporary_password_is_shown_once_and_appears_nowhere_afterwards(caplog):
    staff, admin = account(role=Role.VOLUNTEER), _admin()
    response = _issue(admin, staff, "TEMPORARY_PASSWORD")
    assert response["Cache-Control"] == "no-store"
    value = response.json()["temporary_password"]
    staff_api = _signed_in(staff, value)  # it works, once shown
    later = [
        staff_api.get("/api/auth/me").content,
        admin.get("/api/admin/config").content,
        admin.get("/api/admin/accounts/external").content,
        _issue(admin, staff, "TEMPORARY_PASSWORD").content,  # a reissue shows a new value, never the old
    ]
    for content in later:
        assert value.encode() not in content
    assert value not in json.dumps(list(AuditLog.objects.values()), default=str)
    assert value not in caplog.text
    assert value not in json.dumps(list(CredentialSetupToken.objects.values()), default=str)


@pytest.mark.srs("FR-RBAC-14i")
def test_a_temporary_password_restricts_the_account_until_it_is_changed():
    staff, admin = account(role=Role.VOLUNTEER), _admin()
    value = _issue(admin, staff, "TEMPORARY_PASSWORD").json()["temporary_password"]
    api = _signed_in(staff, value)
    refused(api.get("/api/admin/config"), 403, "PASSWORD_CHANGE_REQUIRED")
    assert api.post(CHANGE, {"current": value, "next": NEW}).status_code == 200
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.NONE
    assert (
        CredentialSetupToken.objects.get(kind="TEMPORARY_PASSWORD").superseded_at is not None
    )  # retired (IMP-11)


# --- Forced reset (FR-RBAC-14l, 14t; FR-DATA-28) ------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14l", "FR-RBAC-14t", "AT-ACC-52")
def test_AT_ACC_52_an_existing_session_is_rejected_on_its_next_request_after_a_forced_reset():
    staff = account(role=Role.SIDEQUEST_MANAGER)
    session = _signed_in(staff)
    assert session.get("/api/auth/me").status_code == 200
    response = _force(_admin(), staff)
    assert response.json() == {
        "ok": True,
        "account": {"id": staff.pk, "security_state": "FORCE_PASSWORD_RESET"},
    }
    refused(session.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
    assert not AccountSession.objects.filter(account=staff).exists()


@pytest.mark.srs("FR-DATA-28", "AT-ACC-53")
def test_AT_ACC_53_a_forced_reset_takes_effect_on_the_very_next_call_mid_session():
    staff = account(role=Role.VOLUNTEER)
    session = _signed_in(staff)
    assert session.get("/api/auth/me").json()["account"]["security_state"] == "NONE"
    _force(_admin(), staff)
    refused(session.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
    after = _signed_in(staff)  # signing in again is allowed, and the gate restricts it
    refused(after.get("/api/admin/config"), 403, "PASSWORD_CHANGE_REQUIRED")


@pytest.mark.srs("FR-RBAC-14m", scope="infrastructure")
def test_credential_issue_and_forced_reset_are_audited_with_actor_target_and_reason_but_no_credential(sent):
    staff, admin = account(role=Role.VOLUNTEER), _admin()
    value = _issue(admin, staff, "TEMPORARY_PASSWORD").json()["temporary_password"]
    sent(lambda: _issue(admin, staff, "SETUP_LINK"))
    assert _setup(_link_token()).status_code == 200  # F2: a forced reset needs a completed setup
    assert _force(admin, staff, reason="Departing volunteer").status_code == 200
    entries = {e.action: e for e in AuditLog.objects.filter(target_type="account", target_id=str(staff.pk))}
    assert {
        AuditAction.TEMPORARY_PASSWORD_ISSUED,
        AuditAction.SETUP_LINK_ISSUED,
        AuditAction.FORCED_RESET,
    } <= set(entries)
    assert entries[AuditAction.FORCED_RESET].reason == "Departing volunteer"
    issued = [entries[a] for a in (AuditAction.TEMPORARY_PASSWORD_ISSUED, AuditAction.SETUP_LINK_ISSUED)]
    assert all(e.actor.role == Role.ADMIN for e in [*issued, entries[AuditAction.FORCED_RESET]])
    assert entries[AuditAction.SETUP_LINK_CONSUMED].actor == staff  # the account itself completed the setup
    assert value not in json.dumps([e.metadata for e in entries.values()])


def test_the_last_active_admin_can_be_force_reset():
    admin = account(role=Role.ADMIN)
    api = _signed_in(admin)
    assert _force(api, admin, "Rotating credentials").status_code == 200  # TB-69 as amended
    admin.refresh_from_db()
    assert admin.security_state == SecurityState.FORCE_PASSWORD_RESET


def test_a_participant_gets_neither_credentials_nor_a_forced_reset_here():
    target, admin = account(), _admin()  # I-6: staff accounts only
    refused(_issue(admin, target, "SETUP_LINK"), 400, "VALIDATION_FAILED")
    refused(_force(admin, target), 400, "VALIDATION_FAILED")
    refused(admin.post("/api/admin/accounts/999999/force-password-reset", {"reason": "x"}), 404, "NOT_FOUND")


@pytest.mark.parametrize("mechanism", ["SETUP_LINK", "TEMPORARY_PASSWORD"])
def test_a_suspended_staff_account_is_not_issued_credentials(mechanism):
    # A forced reset is allowed on it (IMP-23 as amended); credentials are not.
    target = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED)
    refused(_issue(_admin(), target, mechanism), 400, "VALIDATION_FAILED")
    target.refresh_from_db()
    assert target.security_state == SecurityState.NONE


@pytest.mark.parametrize("role", [Role.VOLUNTEER, Role.EVENT_COORDINATOR, Role.PARTICIPANT])
def test_only_an_admin_issues_credentials_or_forces_a_reset(role):
    target = account(role=Role.VOLUNTEER)
    caller = _signed_in(account(role=role))
    refused(_issue(caller, target, "TEMPORARY_PASSWORD"), 403, "FORBIDDEN")
    refused(_force(caller, target), 403, "FORBIDDEN")
    refused(
        Api().post(f"/api/admin/accounts/{target.pk}/force-password-reset", {"reason": "x"}),
        401,
        "AUTHENTICATION_REQUIRED",
    )
    target.refresh_from_db()
    assert target.security_state == SecurityState.NONE


def test_a_forced_reset_needs_a_reason():
    refused(_force(_admin(), account(role=Role.VOLUNTEER), reason=" "), 400, "VALIDATION_FAILED")


# --- Concurrent consumption of one reset token (two connections) --------------------------------------------


INSERT_ACCOUNT = (
    "INSERT INTO accounts_account (password, role, participant_type, state, full_name, email, mobile,"
    " institution_name, city, programme, year_of_study, security_state, approval_reason, created_at,"
    " updated_at, consent_version, id_document_ref)"
    " VALUES ('!', 'VOLUNTEER', 'STAFF', 'ACTIVE', 'Race', %s, '', '', '', '', '', 'NONE', '', now(), now(),"
    " '', '') RETURNING id"
)


def _params() -> dict:
    db = connection.settings_dict
    return {
        key: db[name]
        for key, name in [
            ("host", "HOST"),
            ("port", "PORT"),
            ("dbname", "NAME"),
            ("user", "USER"),
            ("password", "PASSWORD"),
        ]
    }  # noqa: E501


def test_a_reset_token_consumed_concurrently_is_refused_to_the_second_caller_and_writes_nothing():
    token = "race-token-" + "x" * 40
    observer = connect_guarded(**_params(), autocommit=True)
    holder = connect_guarded(**_params())
    for conn in (observer, holder):
        conn.execute("SET lock_timeout = '10s'")
    holder.commit()
    account_id = observer.execute(INSERT_ACCOUNT, ["race-reset@example.com"]).fetchone()[0]
    try:
        observer.execute(
            "INSERT INTO accounts_passwordresettoken (account_id, token_hash, expires_at, created_at)"
            " VALUES (%s, %s, now() + interval '10 minutes', now())",
            [account_id, credentials.token_hash("reset", token)],
        )
        holder.execute(
            "SELECT id FROM accounts_passwordresettoken WHERE account_id = %s FOR UPDATE", [account_id]
        )
        outcome: dict = {}

        def worker():
            try:
                password_service.complete_reset(token, NEW, NEW, source_address=None)
                outcome["result"] = "completed"
            except CredentialError as exc:
                outcome["result"] = exc.code
            finally:
                connections.close_all()

        thread = threading.Thread(target=worker)
        thread.start()
        deadline, waiting = time.monotonic() + 10, 0
        while time.monotonic() < deadline and not waiting:
            waiting = observer.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = %s",
                [connection.settings_dict["NAME"]],
            ).fetchone()[0]
            time.sleep(0.05)
        assert waiting, "the completion did not wait for the token lock"
        holder.execute(
            "UPDATE accounts_passwordresettoken SET consumed_at = now() WHERE account_id = %s", [account_id]
        )
        holder.commit()  # the other completion won
        thread.join(15)
        assert outcome == {"result": "RESET_TOKEN_INVALID"}
        row = observer.execute("SELECT password FROM accounts_account WHERE id = %s", [account_id]).fetchone()
        audits = observer.execute(
            "SELECT count(*) FROM audit_auditlog WHERE target_type = 'account' AND target_id = %s",
            [str(account_id)],
        )
        assert row == ("!",) and audits.fetchone()[0] == 0  # nothing written by the refused completion
    finally:
        holder.rollback()
        observer.execute("DELETE FROM accounts_passwordresettoken WHERE account_id = %s", [account_id])
        observer.execute("DELETE FROM accounts_account WHERE id = %s", [account_id])
        holder.close()
        observer.close()


# --- F2: no forced reset while setup is pending (Milestone A) -----------------------------------------------

PENDING_MESSAGE = "This account has not set up its password yet. Reissue its setup link instead."


@pytest.mark.srs("FR-RBAC-14d", "FR-RBAC-14l", scope="infrastructure")
@pytest.mark.parametrize("state", [AccountState.ACTIVE, AccountState.SUSPENDED])
@pytest.mark.parametrize("role", [Role.VOLUNTEER, Role.ADMIN])
def test_a_forced_reset_of_an_account_pending_password_setup_is_refused_and_writes_nothing(role, state):
    admin = _admin()  # one other active Admin
    target = account(role=role, state=state, security=SecurityState.PENDING_PASSWORD_SETUP)
    active_admins = admin_set.count_active_admins()
    before = Account.objects.values().get(pk=target.pk)
    audits = AuditLog.objects.count()
    body = refused(_force(admin, target), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"account": PENDING_MESSAGE}
    assert Account.objects.values().get(pk=target.pk) == before  # nothing written, `updated_at` included
    assert AuditLog.objects.count() == audits  # nothing audited
    assert admin_set.count_active_admins() == active_admins  # the active-Admin set is untouched
    assert not AuditLog.objects.filter(action=AuditAction.FORCED_RESET).exists()


@pytest.mark.srs("FR-RBAC-14c", "FR-RBAC-14l", scope="infrastructure")
def test_after_the_refusal_the_setup_link_can_be_reissued_and_then_the_account_can_be_force_reset(sent):
    admin = _admin()
    target = account(role=Role.VOLUNTEER, security=SecurityState.PENDING_PASSWORD_SETUP)
    refused(_force(admin, target), 400, "VALIDATION_FAILED")
    sent(lambda: _issue(admin, target, "SETUP_LINK"))
    assert _setup(_link_token()).status_code == 200  # the link works
    assert _force(admin, target).status_code == 200


@pytest.mark.parametrize("security", [SecurityState.NONE, SecurityState.MUST_CHANGE_PASSWORD])
def test_a_forced_reset_still_applies_to_every_account_that_is_not_pending_setup(security):
    target = account(role=Role.VOLUNTEER, security=security)
    assert _force(_admin(), target).status_code == 200
    target.refresh_from_db()
    assert target.security_state == SecurityState.FORCE_PASSWORD_RESET


# --- change_password hardening (Milestone A, R5/R6) ---------------------------------------------------------


def _change(target: Account, current: str = PASSWORD, new: str = NEW):
    return password_service.change_password(target, current, new, source_address=None)


@pytest.mark.srs("FR-RBAC-14d", scope="infrastructure")
@pytest.mark.parametrize("current", [PASSWORD, "wrong"])
def test_a_password_cannot_be_changed_while_setup_is_pending(current):
    from apps.core.errors import ApiError

    target = account(role=Role.VOLUNTEER, security=SecurityState.PENDING_PASSWORD_SETUP)
    audits = AuditLog.objects.count()
    with pytest.raises(ApiError) as raised:
        _change(target, current)
    assert (raised.value.status, raised.value.code) == (401, "PASSWORD_SETUP_PENDING")
    target.refresh_from_db()
    assert target.security_state == SecurityState.PENDING_PASSWORD_SETUP and target.check_password(PASSWORD)
    assert target.password_changed_at is None and AuditLog.objects.count() == audits


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
@pytest.mark.parametrize("current", [PASSWORD, "wrong"])
def test_a_suspended_account_cannot_change_its_password_whatever_it_presents(current):
    from apps.core.errors import ApiError

    target = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED)
    audits = AuditLog.objects.count()
    with pytest.raises(ApiError) as raised:
        _change(target, current)
    assert (raised.value.status, raised.value.code) == (403, "ACCOUNT_NOT_ACTIVE")
    target.refresh_from_db()
    assert target.check_password(PASSWORD) and AuditLog.objects.count() == audits  # refused under the lock


@pytest.mark.parametrize(
    "state", [AccountState.PENDING_OTP, AccountState.PENDING_APPROVAL, AccountState.REJECTED]
)
def test_an_account_that_has_not_been_activated_may_still_change_its_password(state):
    target = account(state=state)  # OD-12: these accounts use the password endpoints
    _change(target)
    target.refresh_from_db()
    assert target.check_password(NEW)


@pytest.mark.srs("FR-RBAC-14i", scope="infrastructure")
def test_the_new_password_may_not_equal_the_temporary_one():
    staff, admin = account(role=Role.VOLUNTEER), _admin()
    value = _issue(admin, staff, "TEMPORARY_PASSWORD").json()["temporary_password"]
    api = _signed_in(staff, value)
    body = refused(api.post(CHANGE, {"current": value, "next": value}), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"next": "Choose a password different from your temporary password."}
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.MUST_CHANGE_PASSWORD and staff.check_password(value)
    assert staff.password_changed_at is None
    assert api.get("/api/auth/me").status_code == 200  # nothing was written, so the session survives
    assert api.post(CHANGE, {"current": value, "next": NEW}).status_code == 200


# --- complete_setup requires the account to be pending (Milestone A, FR-RBAC-14d) ---------------------------


@pytest.mark.srs("FR-RBAC-14d", scope="infrastructure")
@pytest.mark.parametrize(
    "security",
    [SecurityState.NONE, SecurityState.MUST_CHANGE_PASSWORD, SecurityState.FORCE_PASSWORD_RESET],
)
def test_a_live_setup_token_cannot_set_a_password_for_an_account_no_longer_pending_setup(security):
    staff = account(role=Role.VOLUNTEER, security=security)
    token, _ = credentials.issue_setup_token(staff)  # built directly: the business paths retire it
    audits = AuditLog.objects.count()
    refused(_setup(token), 400, "SETUP_TOKEN_INVALID")
    staff.refresh_from_db()
    assert staff.security_state == security and staff.check_password(PASSWORD)
    assert staff.password_changed_at is None
    record = CredentialSetupToken.objects.get(account=staff)
    assert record.consumed_at is None and record.superseded_at is None  # nothing was consumed
    assert AuditLog.objects.count() == audits and not mail.outbox
