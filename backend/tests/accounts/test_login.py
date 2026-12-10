"""Login, logout and `/me` (Phase 2 Task 7), through the real endpoints with CSRF and cookies.

FR-RBAC-14, 14d, 14g, 15; FR-TEAM-16; FR-API-11, 12; OD-12; TB-38, TB-67; SD-31; AT-RBAC-17, AT-ACC-37, 45.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.conf import settings
from django.test import Client
from django.utils import timezone

from apps.access.models import PermissionGrant
from apps.accounts import passwords
from apps.accounts.models import AccountSession, AccountState, CredentialSetupToken, Role, SecurityState
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings
from tests.accounts.auth_api import PASSWORD, Api, account, refused

pytestmark = pytest.mark.django_db
INVALID = "That email, SAP ID, Unique User ID or password isn't right."


# --- Signing in by any of the three identifiers (FR-RBAC-14, FR-TEAM-16) ------------------------------------


@pytest.mark.srs("FR-RBAC-14")
@pytest.mark.srs("FR-TEAM-16", scope="infrastructure")  # invitations and staff lookups come later
@pytest.mark.parametrize("which", ["email", "EMAIL", "sap", "uid", "uid-lower"])
def test_a_participant_signs_in_with_email_sap_id_or_unique_user_id(which):
    person = account(sap="70012345678")
    identifier = {
        "email": person.email,
        "EMAIL": f"  {person.email.upper()} ",
        "sap": person.sap_id,
        "uid": person.unique_user_id,
        "uid-lower": person.unique_user_id.lower(),
    }[which]
    api = Api()
    response = api.login(identifier)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True and body["account"]["unique_user_id"] == person.unique_user_id
    assert api.get("/api/auth/me").status_code == 200
    assert AuditLog.objects.filter(action=AuditAction.LOGIN, actor=person).count() == 1


def test_the_session_cookie_is_http_only_and_server_side():
    api = Api()
    person = account()
    api.login(person.email)
    cookie = api.client.cookies[settings.SESSION_COOKIE_NAME]
    assert cookie["httponly"] and cookie["samesite"] == "Lax"
    assert AccountSession.objects.get(session_key=cookie.value).account_id == person.pk


# --- One answer for every failed sign-in (TB-67, FR-API-11) -------------------------------------------------


@pytest.mark.srs("FR-API-11", "FR-API-5", scope="infrastructure")
def test_a_wrong_password_and_an_unknown_identifier_get_the_same_answer():
    person = account()
    wrong = refused(Api().login(person.email, "wrong password"), 401, "INVALID_CREDENTIALS")
    unknown = refused(Api().login("nobody@example.com", "wrong password"), 401, "INVALID_CREDENTIALS")
    assert (
        wrong
        == unknown
        == {
            "ok": False,
            "message": INVALID,
            "code": "INVALID_CREDENTIALS",
            "errors": {"password": INVALID},
            "error": INVALID,
            "field": "password",
        }
    )


def test_a_401_from_login_names_the_authentication_scheme():
    response = Api().login("nobody@example.com", "x")
    assert response.status_code == 401 and response["WWW-Authenticate"] == "Session"


def test_login_needs_the_csrf_token():
    person = account()
    refused(Api().login(person.email, csrf=False), 403, "FORBIDDEN")
    assert not AccountSession.objects.exists()


def test_errors_outside_the_auth_endpoints_keep_the_plain_envelope():
    body = Client().get("/api/admin/config").json()
    assert "error" not in body and "field" not in body


# --- Rate limiting and audit of failures (FR-RBAC-15, AT-RBAC-17) -------------------------------------------


@pytest.mark.srs("FR-RBAC-15", "AT-RBAC-17")
@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")  # QR, redemption, top-up, uploads: later
def test_AT_RBAC_17_repeated_failed_logins_are_rate_limited_per_account_and_audited():
    person = account()
    api = Api()
    for _ in range(5):  # TB-54: 5 per account per 15 minutes
        refused(api.login(person.email, "wrong password"), 401, "INVALID_CREDENTIALS")
    response = api.login(person.email)  # even the right password, until the window ends
    refused(response, 429, "RATE_LIMITED")
    assert int(response["Retry-After"]) > 0
    failures = AuditLog.objects.filter(action=AuditAction.LOGIN_FAILED)
    assert failures.count() == 5
    assert set(failures.values_list("target_id", flat=True)) == {str(person.pk)}
    assert all(entry.source_address == "127.0.0.1" for entry in failures)
    assert not AccountSession.objects.exists()


@pytest.mark.srs("FR-RBAC-15", "AT-RBAC-17")
def test_failed_logins_are_also_limited_per_source_address():
    PlatformSettings.objects.filter(pk=1).update(login_failures_per_ip=3)
    api = Api()
    for n in range(3):
        refused(api.login(f"nobody{n}@example.com", "x"), 401, "INVALID_CREDENTIALS")
    refused(api.login(account().email), 429, "RATE_LIMITED")  # another account, the same address


def test_the_account_limit_covers_every_identifier_of_the_account():
    person = account(sap="70099999999")
    api = Api()
    for identifier in [person.email, person.sap_id, person.unique_user_id, person.email, person.sap_id]:
        refused(api.login(identifier, "wrong password"), 401, "INVALID_CREDENTIALS")
    refused(api.login(person.unique_user_id), 429, "RATE_LIMITED")


def test_failed_login_audit_records_hold_no_identifier_or_password():
    person = account()
    Api().login(person.email, "Wrong-Password-123")
    entry = AuditLog.objects.get(action=AuditAction.LOGIN_FAILED)
    assert entry.metadata == {"identifier_kind": "email", "outcome": "invalid_credentials"}
    assert person.email not in str(entry.metadata) and "Wrong-Password-123" not in str(entry.metadata)


# --- Account and security states (OD-12, FR-RBAC-14d, 14g) --------------------------------------------------


@pytest.mark.srs("FR-RBAC-14d", "AT-ACC-37")
@pytest.mark.parametrize("password", [PASSWORD, "wrong password"])
def test_AT_ACC_37_an_account_pending_password_setup_cannot_authenticate_at_all(password):
    staff = account(role=Role.VOLUNTEER, security=SecurityState.PENDING_PASSWORD_SETUP)
    body = refused(Api().login(staff.email, password), 401, "PASSWORD_SETUP_PENDING")
    assert body["field"] is None
    assert not AccountSession.objects.exists()


@pytest.mark.srs("FR-RBAC-14g", "AT-ACC-45")
def test_AT_ACC_45_an_unused_temporary_password_is_refused_after_its_window():
    admin, staff = account(role=Role.ADMIN), account(role=Role.VOLUNTEER)
    temporary, record = passwords.issue_temporary_password(
        staff, issued_by=admin, correlation_id=uuid.uuid4()
    )
    assert Api().login(staff.email, temporary).status_code == 200  # within the window
    CredentialSetupToken.objects.filter(pk=record.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    refused(Api().login(staff.email, temporary), 401, "TEMPORARY_PASSWORD_EXPIRED")


def test_a_suspended_account_is_refused_at_login():
    person = account(state=AccountState.SUSPENDED)
    refused(Api().login(person.email), 403, "ACCOUNT_NOT_ACTIVE")
    assert not AccountSession.objects.exists()


@pytest.mark.parametrize(
    ("state", "code"),
    [
        (AccountState.PENDING_OTP, "ACCOUNT_NOT_ACTIVE"),
        (AccountState.PENDING_APPROVAL, "APPROVAL_PENDING"),
        (AccountState.REJECTED, "APPROVAL_REJECTED"),
    ],
)
def test_pending_and_rejected_accounts_sign_in_but_reach_only_their_allowlist(state, code):
    person = account(state=state)
    api = Api()
    assert api.login(person.email).status_code == 200  # OD-12
    assert api.get("/api/auth/me").json()["account"]["state"] == state  # FR-API-12
    body = refused(api.post("/api/auth/signup/nmims", {}), 403, code)  # gate refusal, in the auth shape
    assert body["field"] is None and body["error"] == body["message"]


def test_a_restricted_account_signs_in_and_reaches_only_the_six_routes():
    person = account(role=Role.COIN_MANAGER, security=SecurityState.MUST_CHANGE_PASSWORD)
    api = Api()
    assert api.login(person.email).status_code == 200
    assert api.get("/api/auth/me").status_code == 200
    refused(api.get("/api/admin/config"), 403, "PASSWORD_CHANGE_REQUIRED")


# --- Session rotation (SD-31) -------------------------------------------------------------------------------


@pytest.mark.srs("NFR-SEC-2a", scope="infrastructure")
def test_every_login_starts_a_new_session_key_even_for_the_same_account():
    person = account()
    api = Api()
    api.login(person.email)
    first = api.session_key
    api.login(person.email)  # the same account again, from the signed-in session
    second = api.session_key
    assert first and second and first != second
    assert not AccountSession.objects.filter(session_key=first).exists()
    stale = Client()
    stale.cookies[settings.SESSION_COOKIE_NAME] = first
    refused(stale.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")


def test_another_account_signing_in_from_the_same_browser_replaces_the_session():
    first, second = account(), account()
    api = Api()
    api.login(first.email)
    key = api.session_key
    api.login(second.email)
    assert api.session_key != key and api.get("/api/auth/me").json()["account"]["email"] == second.email


# --- Logout -------------------------------------------------------------------------------------------------


def test_logout_ends_only_the_current_session_and_is_audited():
    person = account()
    laptop, phone = Api(), Api()
    laptop.login(person.email)
    phone.login(person.email)
    assert laptop.post("/api/auth/logout").json() == {"ok": True}
    refused(laptop.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
    assert phone.get("/api/auth/me").status_code == 200
    assert AuditLog.objects.filter(action=AuditAction.LOGOUT, actor=person).count() == 1


def test_logout_needs_a_session_and_the_csrf_token():
    refused(Api().post("/api/auth/logout"), 401, "AUTHENTICATION_REQUIRED")
    api = Api()
    api.login(account().email)
    refused(api.post("/api/auth/logout", csrf=False), 403, "FORBIDDEN")


# --- /me (FR-API-12, I-3) -----------------------------------------------------------------------------------


@pytest.mark.srs("FR-API-12", "NFR-SEC-7", scope="infrastructure")
def test_me_answers_401_to_an_anonymous_caller_and_issues_the_csrf_cookie():
    client = Client(enforce_csrf_checks=True)
    response = client.get("/api/auth/me")
    body = refused(response, 401, "AUTHENTICATION_REQUIRED")
    assert body["field"] is None and body["error"] == body["message"]
    assert client.cookies[settings.CSRF_COOKIE_NAME].value


@pytest.mark.srs("FR-API-12")
def test_me_returns_the_account_its_state_and_live_permissions_only():
    person = account(role=Role.VOLUNTEER)
    granter = account(role=Role.ADMIN)
    PermissionGrant.objects.create(account=person, permission="PROCTOR", granted_by=granter)
    revoked_now = timezone.now()
    PermissionGrant.objects.create(
        account=person,
        permission="PROCTOR",
        granted_by=granter,
        granted_at=revoked_now,  # plan 4.3 E-30: a revoked grant's live period must not overlap the live one
        revoked_by=granter,
        revoked_at=revoked_now,
    )
    api = Api()
    api.login(person.email)
    me = api.get("/api/auth/me").json()["account"]
    # campusOther: OD-14, the typed campus name when campus is "Other".
    assert set(me) == {
        "unique_user_id", "role", "permissions", "state", "security_state", "participant_type", "name",
        "email", "sap", "phone", "campus", "campusOther", "institution", "city", "program", "year",
    }  # fmt: skip
    assert (me["role"], me["state"], me["security_state"]) == ("VOLUNTEER", "ACTIVE", "NONE")
    # Plan 4.3 section 12.1 (H M-1): `/me` permission entries gain `scope` (null for an unscoped grant).
    assert me["permissions"] == [{"permission": "PROCTOR", "expires_at": None, "scope": None}]
    assert "password" not in str(me)


# --- F3: an issued temporary password stops working after its window whatever the security state ------------

RESTRICTED_OR_NOT = [
    SecurityState.NONE,
    SecurityState.MUST_CHANGE_PASSWORD,
    SecurityState.FORCE_PASSWORD_RESET,
]


def _temporary(staff) -> tuple[str, CredentialSetupToken]:
    return passwords.issue_temporary_password(
        staff, issued_by=account(role=Role.ADMIN), correlation_id=uuid.uuid4()
    )


def _expire(record: CredentialSetupToken) -> None:
    CredentialSetupToken.objects.filter(pk=record.pk).update(expires_at=timezone.now() - timedelta(seconds=1))


@pytest.mark.srs("FR-RBAC-14g", "AT-ACC-45", scope="infrastructure")
@pytest.mark.parametrize("security", RESTRICTED_OR_NOT)
def test_an_expired_temporary_password_is_refused_under_every_security_state(security):
    staff = account(role=Role.VOLUNTEER)
    value, record = _temporary(staff)
    type(staff).objects.filter(pk=staff.pk).update(security_state=security)  # the state the account is in now
    _expire(record)
    body = refused(Api().login(staff.email, value), 401, "TEMPORARY_PASSWORD_EXPIRED")
    assert "expired" in body["message"] and not AccountSession.objects.exists()
    entry = AuditLog.objects.filter(action=AuditAction.LOGIN_FAILED, target_id=str(staff.pk)).latest("pk")
    assert entry.metadata["outcome"] == "temporary_password_expired" and value not in str(entry.metadata)


@pytest.mark.srs("FR-RBAC-14g", "FR-RBAC-14l", scope="infrastructure")
def test_a_forced_reset_after_a_temporary_password_does_not_extend_its_window():
    staff, admin = account(role=Role.VOLUNTEER), Api()
    value, record = _temporary(staff)
    assert admin.login(account(role=Role.ADMIN).email).status_code == 200
    assert (
        admin.post(f"/api/admin/accounts/{staff.pk}/force-password-reset", {"reason": "x"}).status_code == 200
    )
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.FORCE_PASSWORD_RESET
    assert Api().login(staff.email, value).status_code == 200  # still inside its window: allowed (and gated)
    _expire(record)
    refused(Api().login(staff.email, value), 401, "TEMPORARY_PASSWORD_EXPIRED")


@pytest.mark.srs("FR-RBAC-14g", scope="infrastructure")
@pytest.mark.parametrize("security", RESTRICTED_OR_NOT)
def test_a_temporary_password_inside_its_window_still_signs_in_under_every_security_state(security):
    staff = account(role=Role.VOLUNTEER)
    value, _ = _temporary(staff)
    type(staff).objects.filter(pk=staff.pk).update(security_state=security)
    assert Api().login(staff.email, value).status_code == 200


@pytest.mark.srs("FR-RBAC-14c", "FR-RBAC-14g", scope="infrastructure")
@pytest.mark.parametrize("security", RESTRICTED_OR_NOT)
def test_a_superseded_temporary_password_whose_hash_remains_is_refused_even_before_its_window_ends(security):
    staff = account(role=Role.VOLUNTEER)
    value, record = _temporary(staff)
    type(staff).objects.filter(pk=staff.pk).update(security_state=security)
    CredentialSetupToken.objects.filter(pk=record.pk).update(superseded_at=timezone.now())
    refused(Api().login(staff.email, value), 401, "TEMPORARY_PASSWORD_EXPIRED")


@pytest.mark.srs("FR-RBAC-14g", scope="infrastructure")
def test_a_wrong_password_never_reveals_that_a_temporary_password_expired():
    staff = account(role=Role.VOLUNTEER)
    _, record = _temporary(staff)
    _expire(record)
    refused(Api().login(staff.email, "some other password"), 401, "INVALID_CREDENTIALS")


@pytest.mark.srs("FR-RBAC-14g", scope="infrastructure")
def test_a_consumed_temporary_password_record_does_not_block_sign_in():
    staff = account(role=Role.VOLUNTEER)
    value, record = _temporary(staff)
    CredentialSetupToken.objects.filter(pk=record.pk).update(
        consumed_at=timezone.now(), expires_at=timezone.now() - timedelta(hours=1)
    )
    assert Api().login(staff.email, value).status_code == 200


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_a_suspended_account_is_refused_as_suspended_not_as_an_expired_temporary_password():
    staff = account(role=Role.VOLUNTEER)
    value, record = _temporary(staff)
    _expire(record)
    type(staff).objects.filter(pk=staff.pk).update(state=AccountState.SUSPENDED)
    refused(Api().login(staff.email, value), 403, "ACCOUNT_NOT_ACTIVE")


@pytest.mark.srs("FR-RBAC-14g", "FR-RBAC-14s", scope="infrastructure")
@pytest.mark.parametrize("fate", ["expired", "superseded"])
def test_a_password_the_user_chose_later_that_equals_an_old_temporary_value_signs_in(fate):
    """A1: the refusal applies only while the account's password is still the issued one."""
    staff = account(role=Role.VOLUNTEER)
    value, record = _temporary(staff)
    CredentialSetupToken.objects.filter(pk=record.pk).update(created_at=timezone.now() - timedelta(hours=2))
    # The user first replaces the temporary password with one of their own (clearing MUST_CHANGE_PASSWORD;
    # keeping the temporary value itself is refused since AUD-29, FR-RBAC-14i), and later, as their own
    # choice, picks a value equal to the old temporary one.
    passwords.write_password(
        staff,
        "an interim own password",
        mechanism=passwords.Mechanism.CHANGE,
        actor=staff,
        correlation_id=uuid.uuid4(),
    )
    passwords.write_password(
        staff, value, mechanism=passwords.Mechanism.CHANGE, actor=staff, correlation_id=uuid.uuid4()
    )  # the user's own, later choice
    if fate == "expired":
        _expire(record)
    else:
        CredentialSetupToken.objects.filter(pk=record.pk).update(superseded_at=timezone.now())
    staff.refresh_from_db()
    assert staff.password_changed_at is not None and staff.security_state == SecurityState.NONE
    assert Api().login(staff.email, value).status_code == 200


@pytest.mark.srs("FR-RBAC-14g", scope="infrastructure")
def test_a_password_written_before_the_record_existed_does_not_excuse_an_expired_temporary_password():
    staff = account(role=Role.VOLUNTEER)
    passwords.write_password(
        staff,
        "an earlier own password",
        mechanism=passwords.Mechanism.CHANGE,
        actor=staff,
        correlation_id=uuid.uuid4(),
    )
    type(staff).objects.filter(pk=staff.pk).update(password_changed_at=timezone.now() - timedelta(hours=3))
    value, record = _temporary(staff)  # issued later: the account's password is now the temporary one
    _expire(record)
    refused(Api().login(staff.email, value), 401, "TEMPORARY_PASSWORD_EXPIRED")


@pytest.mark.srs("FR-RBAC-14g", scope="infrastructure")
def test_the_refusal_looks_only_at_this_accounts_records_and_the_exact_value():
    one, two = account(role=Role.VOLUNTEER), account(role=Role.VOLUNTEER)
    value, record = _temporary(one)
    _expire(record)
    from apps.accounts import credentials

    assert credentials.temporary_password_refused(one, value) is True
    assert credentials.temporary_password_refused(one, value + "x") is False
    assert credentials.temporary_password_refused(two, value) is False  # another account's value
    assert (
        credentials.temporary_password_refused(one, value, now=timezone.now() - timedelta(days=30)) is False
    )
