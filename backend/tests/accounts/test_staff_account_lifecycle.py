"""Suspension, reinstatement, role change and the last-Admin guard (Phase 2 Task 10, checkpoint T10-B).

Through the real endpoints. NFR-SEC-2 (role change, suspension), FR-RBAC-16 (role half), AT-ACC-17 (login
half), TB-69, OD-29; Task 10 plan D-1, D-2, D-3, D-7, D-8, D-11 and the §9.3 Task 9 dependencies. The
two-connection races are in `backend/tests_committed/` (separate session and database, plan §9.4).
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.db import connection
from django.utils import timezone

from apps.accounts import admin_set, credentials, passwords
from apps.accounts.models import (
    Account,
    AccountSession,
    AccountState,
    CredentialKind,
    CredentialSetupToken,
    EmailOtp,
    OtpPurpose,
    PasswordResetToken,
    Role,
    SecurityState,
)
from apps.accounts.services import password as password_service
from apps.accounts.services import staff_accounts
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, account, refused

pytestmark = pytest.mark.django_db
NEW = "a brand new password"
CID = uuid.UUID(int=10)


@pytest.fixture(autouse=True)
def no_floor(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


@pytest.fixture
def lock_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(admin_set, "after_lock", lambda: calls.append(1))
    return calls


def _signed_in(person: Account, password: str = PASSWORD) -> Api:
    api = Api()
    assert api.login(person.email, password).status_code == 200
    return api


def _admin() -> tuple[Account, Api]:
    admin = account(role=Role.ADMIN)
    return admin, _signed_in(admin)


def _suspend(api: Api, target: Account, reason: str = "Policy breach"):
    return api.post(f"/api/admin/accounts/{target.pk}/suspend", {"reason": reason})


def _reinstate(api: Api, target: Account, reason: str = "Cleared"):
    return api.post(f"/api/admin/accounts/{target.pk}/reinstate", {"reason": reason})


def _role(api: Api, target: Account, role: str, reason: str = "Reassigned"):
    return api.post(f"/api/admin/accounts/{target.pk}/role", {"role": role, "reason": reason})


def _audits(target: Account, action: str):
    return AuditLog.objects.filter(target_type="account", target_id=str(target.pk), action=action)


# --- The lock and the active-Admin definition (D-1, D-2) ----------------------------------------------------


def test_the_lock_key_is_stable_and_namespaced():
    assert admin_set.ADMIN_SET_LOCK_NAME == "techfiesta.accounts.admin_set"
    assert admin_set.ADMIN_SET_LOCK_KEY == 2549968863215652569  # never change: every caller must share it


def test_the_lock_is_a_transaction_scoped_advisory_lock_and_refuses_outside_a_transaction(monkeypatch):
    admin_set.lock_admin_set()  # the test runs inside a transaction
    key = admin_set.ADMIN_SET_LOCK_KEY & 0xFFFFFFFFFFFFFFFF
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid() AND granted"
            " AND classid::bigint = %s AND objid::bigint = %s AND objsubid = 1",
            [key >> 32, key & 0xFFFFFFFF],
        )
        assert cursor.fetchone()[0] == 1
    from types import SimpleNamespace

    monkeypatch.setattr(admin_set, "connection", SimpleNamespace(in_atomic_block=False))
    with pytest.raises(RuntimeError):
        admin_set.lock_admin_set()


@pytest.mark.parametrize(
    ("fields", "counts"),
    [
        ({}, True),
        ({"security": SecurityState.MUST_CHANGE_PASSWORD}, True),
        ({"security": SecurityState.FORCE_PASSWORD_RESET}, True),
        ({"security": SecurityState.PENDING_PASSWORD_SETUP}, False),
        ({"state": AccountState.SUSPENDED}, False),
    ],
)
def test_who_counts_as_an_active_admin(fields, counts):
    candidate = account(role=Role.ADMIN, **fields)
    assert admin_set.is_active_admin(candidate) is counts
    assert admin_set.count_active_admins() == (1 if counts else 0)


def test_every_membership_changing_operation_takes_the_lock_and_the_others_do_not(lock_calls, sent):
    admin, api = _admin()
    volunteer = account(role=Role.VOLUNTEER)
    expected = []

    before = len(lock_calls)
    sent(
        lambda: api.post(
            "/api/admin/accounts", {"name": "New Admin", "email": "new.admin@nmims.in", "role": "ADMIN"}
        )
    )
    expected.append(("create Admin", True, len(lock_calls) > before))
    before = len(lock_calls)
    sent(
        lambda: api.post(
            "/api/admin/accounts", {"name": "New Vol", "email": "new.vol@x.test", "role": "VOLUNTEER"}
        )
    )
    expected.append(("create Volunteer", False, len(lock_calls) > before))
    for label, call in [
        ("suspend", lambda: _suspend(api, volunteer)),
        ("reinstate", lambda: _reinstate(api, volunteer)),
        ("role change", lambda: _role(api, volunteer, Role.COIN_MANAGER)),
        (
            "temporary password",
            lambda: api.post(
                f"/api/admin/accounts/{volunteer.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
            ),
        ),  # noqa: E501
        (
            "setup link",
            lambda: sent(
                lambda: api.post(
                    f"/api/admin/accounts/{volunteer.pk}/credential-setup", {"mechanism": "SETUP_LINK"}
                )
            ),
        ),  # noqa: E501
    ]:
        before = len(lock_calls)
        assert call().status_code == 200, label
        expected.append((label, True, len(lock_calls) > before))
    token = re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)
    before = len(lock_calls)
    setup = {"setup_token": token, "new_password": NEW, "new_password_confirm": NEW}
    assert Api().post("/api/auth/password/setup", setup).status_code == 200
    expected.append(("setup completion", True, len(lock_calls) > before))
    before = len(lock_calls)
    assert (
        api.post(f"/api/admin/accounts/{volunteer.pk}/force-password-reset", {"reason": "x"}).status_code
        == 200
    )
    # AUD-32: a forced reset changes no membership but takes the lock first (deadlock avoidance and the AUD-30
    # actor re-read; see the operations table in apps/accounts/admin_set.py).
    expected.append(("forced reset", True, len(lock_calls) > before))
    other = account()
    before = len(lock_calls)
    assert (
        _signed_in(other).post("/api/auth/password/change", {"current": PASSWORD, "next": NEW}).status_code
        == 200
    )
    expected.append(("password change", False, len(lock_calls) > before))
    assert [(label, took) for label, _, took in expected] == [(label, takes) for label, takes, _ in expected]


# --- Suspension (D-3, NFR-SEC-2, AT-ACC-17 login half) ------------------------------------------------------


@pytest.mark.srs("NFR-SEC-2", "AT-ACC-17", scope="infrastructure")
@pytest.mark.parametrize("kind", ["volunteer", "admin", "participant"])
def test_an_admin_suspends_any_account_and_every_session_ends_at_once(kind):
    _, api = _admin()
    target = {
        "volunteer": lambda: account(role=Role.VOLUNTEER),
        "admin": lambda: account(role=Role.ADMIN),
        "participant": lambda: account(sap="70033334444"),
    }[kind]()
    session = _signed_in(target)
    response = _suspend(api, target, "Repeated misuse")
    assert response.status_code == 200 and response.json()["account"]["state"] == "SUSPENDED"
    refused(session.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
    assert not AccountSession.objects.filter(account=target).exists()
    refused(Api().login(target.email), 403, "ACCOUNT_NOT_ACTIVE")
    entry = _audits(target, AuditAction.ACCOUNT_SUSPENDED).get()
    assert (entry.reason, entry.previous_status, entry.new_status) == (
        "Repeated misuse",
        "ACTIVE",
        "SUSPENDED",
    )
    assert entry.participant == (target if kind == "participant" else None)


def test_suspension_needs_a_reason_and_an_active_account():
    _, api = _admin()
    target = account(role=Role.VOLUNTEER)
    refused(api.post(f"/api/admin/accounts/{target.pk}/suspend", {"reason": " "}), 400, "VALIDATION_FAILED")
    pending = account(state=AccountState.PENDING_OTP)
    body = refused(_suspend(api, pending), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"account": "Only an active account can be suspended."}
    refused(api.post("/api/admin/accounts/999999/suspend", {"reason": "x"}), 404, "NOT_FOUND")
    assert not AuditLog.objects.filter(action=AuditAction.ACCOUNT_SUSPENDED).exists()


def test_delete_is_not_a_method_suspension_is():
    _, api = _admin()
    target = account(role=Role.VOLUNTEER)
    for url in [
        f"/api/admin/accounts/{target.pk}/suspend",
        "/api/admin/accounts",
        f"/api/admin/accounts/{target.pk}/role",
    ]:
        refused(api.client.delete(url, HTTP_X_CSRFTOKEN=api.token), 405, "METHOD_NOT_ALLOWED")
    assert Account.objects.filter(pk=target.pk).exists()  # never hard-deleted (OD-29)


# --- D-11: credentials issued before a suspension never come back -------------------------------------------


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_a_temporary_password_is_unusable_after_suspension_and_reinstatement_and_reset_recovers(sent):
    admin, api = _admin()
    staff = account(role=Role.VOLUNTEER)
    temporary = api.post(
        f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
    ).json()["temporary_password"]  # noqa: E501
    _suspend(api, staff)
    _reinstate(api, staff)
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.MUST_CHANGE_PASSWORD  # unchanged (D-11)
    assert not staff.has_usable_password()
    refused(Api().login(staff.email, temporary), 401, "INVALID_CREDENTIALS")  # no expiry bypass either
    record = CredentialSetupToken.objects.get(account=staff, kind=CredentialKind.TEMPORARY_PASSWORD)
    assert record.superseded_at is not None
    entry = _audits(staff, AuditAction.ACCOUNT_SUSPENDED).get()
    assert entry.metadata == {"revoked": ["temporary_password"]} and temporary not in json.dumps(
        entry.metadata
    )
    # Recovery: the emailed reset (MUST_CHANGE_PASSWORD is reset-eligible, SD-66).
    sent(lambda: Api().post("/api/auth/password/reset/request", {"id": staff.email}))
    code = re.search(r"code is: (\d{6})", mail.outbox[-1].body).group(1)
    token = (
        Api().post("/api/auth/password/reset/verify", {"id": staff.email, "otp": code}).json()["reset_token"]
    )
    body = {"reset_token": token, "new_password": NEW, "new_password_confirm": NEW}
    assert Api().post("/api/auth/password/reset/complete", body).status_code == 200
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.NONE and Api().login(staff.email, NEW).status_code == 200


def test_a_setup_link_reset_token_and_otp_issued_before_suspension_never_work_again(sent):
    _, api = _admin()
    staff = account(role=Role.VOLUNTEER)
    code, _ = credentials.issue_otp(staff, OtpPurpose.PASSWORD_RESET)
    reset_token, _ = credentials.issue_reset_token(staff)
    sent(lambda: api.post(f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "SETUP_LINK"}))
    link = re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)
    _suspend(api, staff)
    _reinstate(api, staff)
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.PENDING_PASSWORD_SETUP  # still needs a link (§10a)
    revoked = _audits(staff, AuditAction.ACCOUNT_SUSPENDED).get().metadata["revoked"]
    assert set(revoked) == {"setup_link", "reset_token", "otp"}
    setup = {"setup_token": link, "new_password": NEW, "new_password_confirm": NEW}
    refused(Api().post("/api/auth/password/setup", setup), 400, "SETUP_TOKEN_INVALID")
    complete = {"reset_token": reset_token, "new_password": NEW, "new_password_confirm": NEW}
    refused(Api().post("/api/auth/password/reset/complete", complete), 400, "RESET_TOKEN_INVALID")
    assert not EmailOtp.objects.filter(account=staff, consumed_at__isnull=True).exists()
    assert not PasswordResetToken.objects.filter(account=staff, consumed_at__isnull=True).exists()
    sent(
        lambda: api.post(f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "SETUP_LINK"})
    )  # reissue
    fresh = re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)
    assert Api().post("/api/auth/password/setup", {**setup, "setup_token": fresh}).status_code == 200


def test_a_password_the_user_chose_survives_suspension():
    _, api = _admin()
    person = account(role=Role.COIN_MANAGER)
    _suspend(api, person)
    _reinstate(api, person)
    assert _signed_in(person).get("/api/auth/me").status_code == 200
    assert _audits(person, AuditAction.ACCOUNT_SUSPENDED).get().metadata == {"revoked": []}


def test_a_failure_during_suspension_rolls_back_revocation_state_and_sessions(monkeypatch):
    admin, api = _admin()
    staff = account(role=Role.VOLUNTEER)
    temporary = api.post(
        f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
    ).json()["temporary_password"]  # noqa: E501
    session = _signed_in(staff, temporary)

    def broken(*args, **kwargs):
        raise RuntimeError("audit store down")

    monkeypatch.setattr(staff_accounts.audit, "record", broken)
    refused(_suspend(api, staff), 500, "SERVER_ERROR")
    staff.refresh_from_db()
    assert staff.state == AccountState.ACTIVE and staff.check_password(temporary)
    assert (
        CredentialSetupToken.objects.get(account=staff, kind=CredentialKind.TEMPORARY_PASSWORD).superseded_at
        is None
    )
    assert session.get("/api/auth/me").status_code == 200


# --- Reinstatement (§10a) -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("security", "login"),
    [
        (SecurityState.NONE, 200),
        (SecurityState.PENDING_PASSWORD_SETUP, 401),
        (SecurityState.MUST_CHANGE_PASSWORD, 200),
        (SecurityState.FORCE_PASSWORD_RESET, 200),
    ],
)
def test_reinstatement_changes_only_the_account_state(security, login):
    _, api = _admin()
    staff = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED, security=security)
    response = _reinstate(api, staff, "Investigation closed")
    assert response.status_code == 200
    staff.refresh_from_db()
    assert (staff.state, staff.security_state) == (AccountState.ACTIVE, security)
    assert Api().login(staff.email).status_code == login
    entry = _audits(staff, AuditAction.ACCOUNT_REINSTATED).get()
    assert (entry.reason, entry.previous_status, entry.new_status) == (
        "Investigation closed",
        "SUSPENDED",
        "ACTIVE",
    )


def test_a_restricted_account_stays_restricted_after_reinstatement():
    _, api = _admin()
    staff = account(
        role=Role.VOLUNTEER, state=AccountState.SUSPENDED, security=SecurityState.FORCE_PASSWORD_RESET
    )
    _reinstate(api, staff)
    refused(_signed_in(staff).get("/api/admin/accounts"), 403, "PASSWORD_CHANGE_REQUIRED")


def test_reinstatement_needs_a_reason_and_a_suspended_account():
    _, api = _admin()
    refused(api.post(f"/api/admin/accounts/{account().pk}/reinstate", {}), 400, "VALIDATION_FAILED")
    body = refused(_reinstate(api, account()), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"account": "Only a suspended account can be reinstated."}


# --- Event Coordinator scope (OD-11, D-3) -------------------------------------------------------------------


def test_an_event_coordinator_can_no_longer_suspend_reinstate_or_change_any_account():
    # Deliberate change, ED-C16 (SD-122, supersedes OD-11): was "suspends and reinstates Volunteers only".
    coordinator = _signed_in(account(role=Role.EVENT_COORDINATOR))
    volunteer = account(role=Role.VOLUNTEER)
    suspended = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED)
    refused(_suspend(coordinator, volunteer), 403, "FORBIDDEN")
    refused(_reinstate(coordinator, suspended), 403, "FORBIDDEN")
    for target in [
        volunteer,
        account(role=Role.COIN_MANAGER),
        account(role=Role.ADMIN),
        account(),
        account(role=Role.EVENT_COORDINATOR),
    ]:
        refused(_suspend(coordinator, target), 403, "FORBIDDEN")
        target.refresh_from_db()
        assert target.state == AccountState.ACTIVE
    refused(_role(coordinator, volunteer, Role.COIN_MANAGER), 403, "FORBIDDEN")
    suspended.refresh_from_db()
    assert suspended.state == AccountState.SUSPENDED
    assert not AuditLog.objects.filter(
        action__in=[AuditAction.ACCOUNT_SUSPENDED, AuditAction.ACCOUNT_REINSTATED]
    ).exists()


@pytest.mark.parametrize(
    "role", [Role.VOLUNTEER, Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.VENDOR, Role.PARTICIPANT]
)
def test_other_roles_cannot_suspend_reinstate_or_change_roles(role):
    caller = _signed_in(account(role=role))
    target = account(role=Role.VOLUNTEER)
    refused(_suspend(caller, target), 403, "FORBIDDEN")
    refused(_reinstate(caller, target), 403, "FORBIDDEN")
    refused(_role(caller, target, Role.VENDOR), 403, "FORBIDDEN")
    refused(_suspend(Api(), target), 401, "AUTHENTICATION_REQUIRED")
    assert not AuditLog.objects.filter(target_type="account", target_id=str(target.pk)).exists()


# --- Role change (FR-RBAC-16 role half, NFR-SEC-2, D-8) -----------------------------------------------------


@pytest.mark.srs("FR-RBAC-1", scope="infrastructure")  # a role change replaces the one role; grants: Task 11
@pytest.mark.srs("FR-RBAC-16", "NFR-SEC-2", scope="infrastructure")  # AT-RBAC-10 (revocation) is Task 11
def test_a_role_change_ends_every_session_and_the_new_role_applies_on_the_next_sign_in():
    _, api = _admin()
    staff = account(role=Role.VOLUNTEER)
    session = _signed_in(staff)
    refused(session.get("/api/admin/events"), 403, "FORBIDDEN")
    response = _role(api, staff, Role.EVENT_COORDINATOR, "Promoted for the festival")
    assert response.status_code == 200 and response.json()["account"]["role"] == Role.EVENT_COORDINATOR
    refused(session.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")  # the old session is gone
    # ED-C16 (SD-122): the probe is the events list (a Coordinator capability), not the accounts list.
    assert _signed_in(staff).get("/api/admin/events").status_code == 200  # the new role, fresh per request
    entry = _audits(staff, AuditAction.ROLE_ASSIGNED).get()
    assert (entry.previous_status, entry.new_status, entry.reason) == (
        "VOLUNTEER",
        "EVENT_COORDINATOR",
        "Promoted for the festival",
    )


@pytest.mark.srs("FR-RBAC-3a", "FR-RBAC-16", "FR-AUD-1", scope="infrastructure")  # Task 11, C-3
def test_a_role_change_revokes_every_live_grant_the_new_role_may_not_hold_under_one_correlation_id():
    from apps.access.models import PermissionGrant

    admin, api = _admin()
    staff = account(role=Role.EVENT_COORDINATOR)
    proctor = PermissionGrant.objects.create(account=staff, permission="PROCTOR", granted_by=admin)
    manage = PermissionGrant.objects.create(account=staff, permission="SIDEQUEST_MANAGE", granted_by=admin)
    review = PermissionGrant.objects.create(account=staff, permission="SIDEQUEST_REVIEW", granted_by=admin)
    revoked_now = timezone.now()
    done = PermissionGrant.objects.create(
        account=staff,
        permission="SIDEQUEST_REVIEW",
        granted_by=admin,
        granted_at=revoked_now,  # plan 4.3 E-30: no overlap with the live SIDEQUEST_REVIEW grant above
        revoked_by=admin,
        revoked_at=revoked_now,
    )
    lapsed = PermissionGrant.objects.create(
        account=staff,
        permission="SIDEQUEST_MANAGE",
        granted_by=admin,
        granted_at=timezone.now() - timedelta(hours=2),
        expires_at=timezone.now() - timedelta(hours=1),
    )
    assert _role(api, staff, Role.VOLUNTEER, "Moved to the floor").status_code == 200
    for grant in (manage, review):  # a Volunteer may hold Proctor only
        grant.refresh_from_db()
        assert (grant.revoked_by_id, grant.revoked_at is not None) == (admin.pk, True)
    proctor.refresh_from_db()
    assert proctor.revoked_at is None  # still holdable by a Volunteer
    for untouched in (done, lapsed):
        before = untouched.revoked_at
        untouched.refresh_from_db()
        assert untouched.revoked_at == before
    assert lapsed.revoked_at is None
    role_row = _audits(staff, AuditAction.ROLE_ASSIGNED).get()
    revoked = AuditLog.objects.filter(
        action=AuditAction.PERMISSION_REVOKED,
        target_type="permission_grant",
        target_id__in=[str(manage.pk), str(review.pk)],
    )
    assert revoked.count() == 2
    for row in revoked:
        assert row.correlation_id == role_row.correlation_id
        # N-9: staff holder is not the audit participant
        assert (row.actor_id, row.participant_id, row.reason) == (admin.pk, None, "Moved to the floor")
        assert row.metadata["holder_account_id"] == staff.pk
        assert row.metadata["cause"] == "role_change"
    assert not AuditLog.objects.filter(
        action=AuditAction.PERMISSION_REVOKED, target_type="permission_grant", target_id=str(proctor.pk)
    ).exists()
    assert not AccountSession.objects.filter(account=staff).exists()  # sessions end with the role (Task 10)


@pytest.mark.srs("FR-RBAC-16", scope="infrastructure")  # Task 11, C-3
def test_a_role_change_to_a_role_holding_no_grant_revokes_them_all_and_a_refused_change_revokes_none():
    from apps.access.models import PermissionGrant

    admin, api = _admin()
    staff = account(role=Role.VOLUNTEER)
    grant = PermissionGrant.objects.create(account=staff, permission="PROCTOR", granted_by=admin)
    refused(_role(api, staff, Role.VOLUNTEER), 400, "VALIDATION_FAILED")  # the same role: nothing written
    grant.refresh_from_db()
    assert grant.revoked_at is None
    assert _role(api, staff, Role.VENDOR).status_code == 200
    grant.refresh_from_db()
    assert grant.revoked_at is not None


def test_the_same_role_is_refused_with_nothing_written_and_sessions_kept():
    _, api = _admin()
    staff = account(role=Role.VOLUNTEER)
    session = _signed_in(staff)
    body = refused(_role(api, staff, Role.VOLUNTEER), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"role": "The account already has this role."}
    assert session.get("/api/auth/me").status_code == 200
    assert not _audits(staff, AuditAction.ROLE_ASSIGNED).exists()


def test_role_changes_are_for_staff_roles_and_staff_accounts_only():
    _, api = _admin()
    staff, participant = account(role=Role.VOLUNTEER), account()
    assert "role" in refused(_role(api, staff, Role.PARTICIPANT), 400, "VALIDATION_FAILED")["errors"]
    assert "role" in refused(_role(api, staff, "SUPERUSER"), 400, "VALIDATION_FAILED")["errors"]
    body = refused(_role(api, participant, Role.VENDOR), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"account": "Only staff accounts have staff roles."}
    refused(api.post(f"/api/admin/accounts/{staff.pk}/role", {"role": Role.VENDOR}), 400, "VALIDATION_FAILED")
    assert Account.objects.get(pk=staff.pk).role == Role.VOLUNTEER


# --- The last active Admin (TB-69, D-1, D-7) ----------------------------------------------------------------


def _unchanged(target: Account, before: dict) -> None:
    target.refresh_from_db()
    assert {k: getattr(target, k) for k in before} == before
    assert (
        not AuditLog.objects.filter(target_type="account", target_id=str(target.pk))
        .exclude(action=AuditAction.LOGIN)
        .exists()
    )  # noqa: E501


def test_the_last_active_admin_cannot_be_suspended_demoted_or_moved_to_setup():
    admin, api = _admin()
    before = {
        "state": admin.state,
        "role": admin.role,
        "security_state": admin.security_state,
        "password": admin.password,
    }
    # AUD-24 (owner ruling 2026-12-09): self-suspension and self-demotion are refused 403 before the guard.
    refused(_suspend(api, admin), 403, "FORBIDDEN")
    refused(_role(api, admin, Role.VOLUNTEER), 403, "FORBIDDEN")
    body = refused(
        api.post(f"/api/admin/accounts/{admin.pk}/credential-setup", {"mechanism": "SETUP_LINK"}),
        409,
        "VALIDATION_FAILED",
    )
    assert body["errors"] == {"account": "This is the last active Admin."}
    _unchanged(admin, before)
    assert api.get("/api/auth/me").status_code == 200  # the session survives a refusal


def test_a_forced_reset_of_the_last_active_admin_is_still_allowed_and_audited():
    admin, api = _admin()
    response = api.post(f"/api/admin/accounts/{admin.pk}/force-password-reset", {"reason": "Rotation"})
    assert response.status_code == 200  # TB-69 as amended
    assert _audits(admin, AuditAction.FORCED_RESET).get().reason == "Rotation"


@pytest.mark.parametrize(
    ("other", "allowed"),
    [
        ({}, True),
        ({"security": SecurityState.MUST_CHANGE_PASSWORD}, True),
        ({"security": SecurityState.FORCE_PASSWORD_RESET}, True),
        ({"security": SecurityState.PENDING_PASSWORD_SETUP}, False),
        ({"state": AccountState.SUSPENDED}, False),
    ],
)
def test_another_admin_permits_the_change_only_if_it_counts_as_active(other, allowed):
    # AUD-24: an Admin may no longer demote themselves through the API, so the counting rule is checked on the
    # guard itself, which is what every membership-changing operation calls.
    admin = account(role=Role.ADMIN)
    account(role=Role.ADMIN, **other)
    if allowed:
        admin_set.guard_last_active_admin(admin)
    else:
        with pytest.raises(admin_set.LastActiveAdmin):
            admin_set.guard_last_active_admin(admin)


def test_a_temporary_password_for_another_admin_keeps_it_counted():
    # R-7 / SD-97: nobody may issue themselves a temporary password, so the target is another Admin.
    _, api = _admin()
    other = account(role=Role.ADMIN)
    response = api.post(
        f"/api/admin/accounts/{other.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
    )
    assert response.status_code == 200  # MUST_CHANGE_PASSWORD still counts (D-1)
    other.refresh_from_db()
    assert admin_set.is_active_admin(other) and admin_set.count_active_admins() == 2


def test_an_admin_completing_setup_joins_the_active_set_and_then_another_may_be_suspended(sent):
    admin, api = _admin()
    newcomer = sent(
        lambda: api.post(
            "/api/admin/accounts", {"name": "Second Admin", "email": "second@nmims.in", "role": "ADMIN"}
        )
    ).json()["account"]  # noqa: E501
    assert admin_set.count_active_admins() == 1  # the newcomer is still pending setup: not counted yet
    token = re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)
    assert (
        Api()
        .post(
            "/api/auth/password/setup",
            {"setup_token": token, "new_password": NEW, "new_password_confirm": NEW},
        )
        .status_code
        == 200
    )  # noqa: E501
    assert admin_set.count_active_admins() == 2
    # AUD-24: no self-suspension, so the newcomer (now an active Admin) suspends the first Admin.
    newcomer_api = _signed_in(Account.objects.get(pk=newcomer["id"]), NEW)
    assert _suspend(newcomer_api, admin, "Leaving the team").status_code == 200
    assert Account.objects.get(pk=newcomer["id"]).role == Role.ADMIN


def test_suspending_one_of_two_admins_is_allowed_then_the_other_is_protected():
    admin, api = _admin()
    second = account(role=Role.ADMIN)
    assert _suspend(api, second).status_code == 200
    with pytest.raises(admin_set.LastActiveAdmin):  # AUD-24: the API refuses self-suspension, so the guard
        admin_set.guard_last_active_admin(admin)


def test_the_revocation_helper_reports_kinds_and_never_values():
    staff = account(role=Role.VOLUNTEER)
    credentials.issue_otp(staff, OtpPurpose.PASSWORD_RESET)
    credentials.issue_setup_token(staff)
    revoked = passwords.revoke_issued_credentials(staff, now=timezone.now() + timedelta(seconds=1))
    assert set(revoked) == {"setup_link", "otp"}
    assert passwords.revoke_issued_credentials(staff) == []  # nothing left
