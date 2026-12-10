"""Event Coordinator setup-link reissue for Volunteers (Phase 2 Task 10, checkpoint T10-C; D-10, OD-11).

Through the real `credential-setup` endpoint. A Coordinator may issue `SETUP_LINK` to Volunteer accounts only;
temporary passwords, other roles and forced resets stay with the Admin. The shared advisory lock, lock order,
setup-link invalidation (FR-RBAC-14c), email queue and audit conventions are those of Task 9 and T10-B.
"""

from __future__ import annotations

import json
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


@pytest.mark.srs("FR-RBAC-14c", scope="infrastructure")
def test_a_coordinator_reissues_a_volunteer_setup_link(sent):
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    volunteer = account(role=Role.VOLUNTEER)
    session = Api()
    session.login(volunteer.email)
    response = sent(lambda: _issue(coordinator, volunteer))
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    assert response.json() == {
        "ok": True,
        "mechanism": "SETUP_LINK",
        "expires_at": None,
        "validity_hours": 24,
    }
    volunteer.refresh_from_db()
    assert volunteer.security_state == SecurityState.PENDING_PASSWORD_SETUP
    refused(session.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")  # sessions ended (FR-RBAC-14t)
    assert mail.outbox[-1].to == [volunteer.email]
    token = _link()
    assert token not in response.content.decode()
    entry = AuditLog.objects.get(
        action=AuditAction.SETUP_LINK_ISSUED, target_type="account", target_id=str(volunteer.pk)
    )
    assert (
        entry.actor_role == Role.EVENT_COORDINATOR
        and entry.new_status == SecurityState.PENDING_PASSWORD_SETUP
    )
    assert token not in json.dumps(list(AuditLog.objects.values()), default=str)
    email = EmailLog.objects.get(account=volunteer)
    assert (email.template, email.correlation_id) == ("staff_setup_link", entry.correlation_id)
    assert _setup(token).status_code == 200  # the reissued link works


@pytest.mark.srs("FR-RBAC-14c", scope="infrastructure")
def test_a_coordinator_reissue_makes_the_previous_link_stop_working(sent):
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    volunteer = sent(
        lambda: coordinator.post(
            "/api/admin/accounts", {"name": "New Volunteer", "email": "vol@x.test", "role": "VOLUNTEER"}
        )
    ).json()["account"]  # noqa: E501
    target = Account.objects.get(pk=volunteer["id"])
    first = _link()
    sent(lambda: _issue(coordinator, target))
    refused(_setup(first), 400, "SETUP_TOKEN_INVALID")
    assert _setup(_link()).status_code == 200
    assert (
        CredentialSetupToken.objects.filter(
            account=target, consumed_at__isnull=True, superseded_at__isnull=True
        ).count()
        == 0
    )  # noqa: E501


# --- What a Coordinator may not do --------------------------------------------------------------------------


def test_a_coordinator_cannot_issue_a_temporary_password():
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    volunteer = account(role=Role.VOLUNTEER)
    body = refused(_issue(coordinator, volunteer, "TEMPORARY_PASSWORD"), 403, "FORBIDDEN")
    assert body["message"] == "An Event Coordinator may issue setup links only."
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


def test_a_suspended_or_missing_volunteer_gets_no_link():
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    suspended = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED)
    body = refused(_issue(coordinator, suspended), 400, "VALIDATION_FAILED")
    assert body["message"] == "This account is not active."
    _untouched(suspended)
    refused(
        coordinator.post("/api/admin/accounts/999999/credential-setup", {"mechanism": "SETUP_LINK"}),
        404,
        "NOT_FOUND",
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
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    volunteer = account(role=Role.VOLUNTEER)
    body = {"mechanism": "TEMPORARY_PASSWORD", "actor": "ADMIN", "role": "ADMIN"}
    response = coordinator.post(f"/api/admin/accounts/{volunteer.pk}/credential-setup", body)
    refused(response, 400, "VALIDATION_FAILED")  # unknown fields are refused outright (IMP-24)
    _untouched(volunteer)


# --- Transactions, lock order, Admin behaviour unchanged ----------------------------------------------------


def test_a_failure_rolls_back_the_state_the_email_and_the_old_link(monkeypatch, sent):
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    volunteer = account(role=Role.VOLUNTEER, security=SecurityState.PENDING_PASSWORD_SETUP)
    sent(lambda: _issue(coordinator, volunteer))
    old = _link()
    emails = EmailLog.objects.filter(account=volunteer).count()

    def broken(*args, **kwargs):
        raise RuntimeError("audit store down")

    monkeypatch.setattr("apps.accounts.passwords.audit.record", broken)
    refused(_issue(coordinator, volunteer), 500, "SERVER_ERROR")
    assert EmailLog.objects.filter(account=volunteer).count() == emails  # no new email queued
    monkeypatch.undo()
    assert _setup(old).status_code == 200  # the earlier link was not superseded


def test_the_shared_lock_is_taken_before_the_target_row(monkeypatch, sent):
    order = []
    monkeypatch.setattr(admin_set, "after_lock", lambda: order.append("advisory lock"))
    real_target = staff_credentials._staff_target

    def recording_target(*args, **kwargs):
        order.append("account row")
        return real_target(*args, **kwargs)

    monkeypatch.setattr(staff_credentials, "_staff_target", recording_target)
    coordinator = _signed_in(Role.EVENT_COORDINATOR)
    assert sent(lambda: _issue(coordinator, account(role=Role.VOLUNTEER))).status_code == 200
    assert order == ["advisory lock", "account row"]
    order.clear()
    refused(_issue(coordinator, account(role=Role.VOLUNTEER), "TEMPORARY_PASSWORD"), 403, "FORBIDDEN")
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
