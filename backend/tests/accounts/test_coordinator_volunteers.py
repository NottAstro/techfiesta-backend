"""Event Coordinator setup-link reissue for Volunteers (Phase 2 Task 10, checkpoint T10-C; D-10, OD-11).

Through the real `credential-setup` endpoint. A Coordinator may issue `SETUP_LINK` to Volunteer accounts only;
temporary passwords, other roles and forced resets stay with the Admin. The shared advisory lock, lock order,
setup-link invalidation (FR-RBAC-14c), email queue and audit conventions are those of Task 9 and T10-B.
"""

from __future__ import annotations

import re

import pytest
from django.core import mail

from apps.accounts import admin_set
from apps.accounts.models import (
    Account,
    AccountSession,
    AccountState,
    CredentialKind,
    CredentialSetupToken,
    Role,
    SecurityState,
)
from apps.accounts.services import staff_credentials
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import PASSWORD, Api, account, refused

pytestmark = pytest.mark.django_db
NEW = "a brand new password"


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _signed_in(role: str) -> Api:
    api = Api()
    assert api.login(account(role=role).email).status_code == 200
    return api


def _issue(api: Api, target: Account, mechanism: str = "SETUP_LINK"):
    return api.post(f"/api/admin/accounts/{target.pk}/credential-setup", {"mechanism": mechanism})


def _link() -> str:
    return re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)


def _setup(token: str):
    return Api().post(
        "/api/auth/password/setup", {"setup_token": token, "new_password": NEW, "new_password_confirm": NEW}
    )


def _untouched(target: Account) -> None:
    before = (target.state, target.security_state, target.password)
    target.refresh_from_db()
    assert (target.state, target.security_state, target.password) == before
    assert (
        not AuditLog.objects.filter(target_type="account", target_id=str(target.pk))
        .exclude(action=AuditAction.LOGIN)
        .exists()
    )  # noqa: E501
    assert not EmailLog.objects.filter(account=target).exists()
    assert not CredentialSetupToken.objects.filter(account=target).exists()


# --- What a Coordinator may do ------------------------------------------------------------------------------


# Deliberate change, ED-C16 (SD-122, supersedes OD-11): the tests that proved a Coordinator could reissue a
# Volunteer's setup link are now refusal tests; nothing is written, emailed or ended.
@pytest.mark.srs("FR-RBAC-14c", scope="infrastructure")
def test_a_coordinator_can_no_longer_reissue_a_volunteer_setup_link(sent):
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    volunteer = account(role=Role.VOLUNTEER)
    session = Api()
    session.login(volunteer.email)
    body = refused(sent(lambda: _issue(coordinator, volunteer)), 403, "FORBIDDEN")
    assert body["message"] == "Only an Admin may do this."
    assert session.get("/api/auth/me").status_code == 200  # the Volunteer's session is untouched
    assert mail.outbox == []
    _untouched(volunteer)


# --- What a Coordinator may not do --------------------------------------------------------------------------


def test_a_coordinator_cannot_issue_a_temporary_password():  # ED-C16: message changed, still 403
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    volunteer = account(role=Role.VOLUNTEER)
    body = refused(_issue(coordinator, volunteer, "TEMPORARY_PASSWORD"), 403, "FORBIDDEN")
    assert body["message"] == "Only an Admin may do this."
    _untouched(volunteer)


@pytest.mark.parametrize(
    "make",
    [
        lambda: account(role=Role.ADMIN),
        lambda: account(role=Role.EVENT_COORDINATOR),
        lambda: account(role=Role.COIN_MANAGER),
        lambda: account(role=Role.SIDEQUEST_MANAGER),
        lambda: account(role=Role.VENDOR),
        lambda: account(),
    ],
    ids=["admin", "coordinator", "coin-manager", "sidequest-manager", "vendor", "participant"],
)
def test_a_coordinator_cannot_issue_anything_to_a_non_volunteer(make):
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    target = make()
    for mechanism in ("SETUP_LINK", "TEMPORARY_PASSWORD"):
        refused(_issue(coordinator, target, mechanism), 403, "FORBIDDEN")
    _untouched(target)


def test_a_coordinator_cannot_force_a_reset():
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    volunteer = account(role=Role.VOLUNTEER)
    refused(
        coordinator.post(f"/api/admin/accounts/{volunteer.pk}/force-password-reset", {"reason": "x"}),
        403,
        "FORBIDDEN",
    )
    _untouched(volunteer)


def test_a_coordinator_is_refused_before_any_lookup_of_a_suspended_or_missing_volunteer():
    # ED-C16: was "gets no link" (400 / 404); the route refuses the Coordinator first, so nothing is revealed.
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    suspended = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED)
    refused(_issue(coordinator, suspended), 403, "FORBIDDEN")
    _untouched(suspended)
    refused(
        coordinator.post("/api/admin/accounts/999999/credential-setup", {"mechanism": "SETUP_LINK"}),
        403,
        "FORBIDDEN",
    )


@pytest.mark.parametrize(
    "role", [Role.VOLUNTEER, Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.VENDOR, Role.PARTICIPANT]
)
def test_no_other_role_reaches_credential_setup(role):
    caller = _signed_in(role)
    volunteer = account(role=Role.VOLUNTEER)
    refused(_issue(caller, volunteer), 403, "FORBIDDEN")
    _untouched(volunteer)


def test_anonymous_callers_and_missing_csrf_are_refused():
    volunteer = account(role=Role.VOLUNTEER)
    refused(_issue(Api(), volunteer), 401, "AUTHENTICATION_REQUIRED")
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    response = coordinator.post(
        f"/api/admin/accounts/{volunteer.pk}/credential-setup", {"mechanism": "SETUP_LINK"}, csrf=False
    )
    refused(response, 403, "FORBIDDEN")
    _untouched(volunteer)


def test_a_coordinator_demoted_mid_session_loses_the_reissue_on_the_next_request():
    coordinator = account(role=Role.EVENT_COORDINATOR)
    api = Api()
    api.login(coordinator.email)
    volunteer = account(role=Role.VOLUNTEER)
    Account.objects.filter(pk=coordinator.pk).update(role=Role.VOLUNTEER)
    refused(_issue(api, volunteer), 403, "FORBIDDEN")
    _untouched(volunteer)


def test_the_request_cannot_name_the_actor_or_change_the_mechanism_rules():
    # ED-C16: a Coordinator is refused 403 before the body is read (was 400 for the unknown fields).
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    volunteer = account(role=Role.VOLUNTEER)
    body = {"mechanism": "TEMPORARY_PASSWORD", "actor": "ADMIN", "role": "ADMIN"}
    response = coordinator.post(f"/api/admin/accounts/{volunteer.pk}/credential-setup", body)
    refused(response, 403, "FORBIDDEN")
    _untouched(volunteer)


# --- Transactions, lock order, Admin behaviour unchanged ----------------------------------------------------


def test_a_coordinator_refusal_takes_no_lock_and_reads_no_row(monkeypatch, sent):
    # ED-C16: replaces the lock-order and rollback tests written for the Coordinator's reissue; the same two
    # properties stay proved for the Admin by test_staff_account_lifecycle.py.
    order = []
    monkeypatch.setattr(admin_set, "after_lock", lambda: order.append("advisory lock"))
    real_target = staff_credentials._staff_target

    def recording_target(*args, **kwargs):
        order.append("account row")
        return real_target(*args, **kwargs)

    monkeypatch.setattr(staff_credentials, "_staff_target", recording_target)
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    for mechanism in ("SETUP_LINK", "TEMPORARY_PASSWORD"):
        refused(_issue(coordinator, account(role=Role.VOLUNTEER), mechanism), 403, "FORBIDDEN")
    assert order == []  # refused before any lock or row read


def test_admin_credential_issue_is_unchanged(sent):
    admin = _signed_in(Role.ADMIN)
    for target in [
        account(role=Role.VOLUNTEER),
        account(role=Role.COIN_MANAGER),
        account(role=Role.EVENT_COORDINATOR),
    ]:
        issued = _issue(admin, target, "TEMPORARY_PASSWORD").json()
        assert issued["mechanism"] == "TEMPORARY_PASSWORD" and len(issued["temporary_password"]) == 16
        assert sent(lambda t=target: _issue(admin, t)).status_code == 200
        target.refresh_from_db()
        assert target.security_state == SecurityState.PENDING_PASSWORD_SETUP
        assert not CredentialSetupToken.objects.filter(
            account=target, kind=CredentialKind.TEMPORARY_PASSWORD, superseded_at__isnull=True
        ).exists()  # noqa: E501
    refused(_issue(admin, account()), 400, "VALIDATION_FAILED")  # participants are not staff (I-6)
    assert Api().login(target.email, PASSWORD).status_code == 401  # pending setup cannot sign in
    assert not AccountSession.objects.filter(account=target).exists()
