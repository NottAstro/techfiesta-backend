"""Owner decisions at the Task 9 review (2026-12-08), through the real endpoints.

- IMP-20 (amended): a password reset is refused for an account still `PENDING_PASSWORD_SETUP` (FR-RBAC-14d).
  The response is the same as for any other identifier; no OTP or reset token is created; a reset OTP or token
  issued before the Admin issued the setup link no longer works. The Admin reissues the link.
- IMP-23 (amended): an Admin may force a password reset on any staff account, suspended ones included
  (FR-RBAC-14l). The suspension is unchanged, and the account still cannot sign in or recover access.
"""

from __future__ import annotations

import re

import pytest
from django.core import mail

from apps.accounts import credentials
from apps.accounts.models import (
    AccountSession,
    AccountState,
    EmailOtp,
    OtpPurpose,
    PasswordResetToken,
    Role,
    SecurityState,
)
from apps.accounts.services import password as password_service
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, account, refused

pytestmark = pytest.mark.django_db
REQUEST, VERIFY, COMPLETE = (f"/api/auth/password/reset/{step}" for step in ("request", "verify", "complete"))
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


def _answer(response) -> tuple:
    return response.status_code, response.json()


# --- IMP-20: no reset while PENDING_PASSWORD_SETUP ----------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14d", "FR-TEAM-15i", scope="infrastructure")
def test_a_reset_request_for_an_account_pending_setup_is_refused_with_the_common_response(sent):
    pending = account(role=Role.VOLUNTEER, security=SecurityState.PENDING_PASSWORD_SETUP)
    active = account(role=Role.VOLUNTEER)
    answers = {
        "pending setup": _answer(sent(lambda: Api().post(REQUEST, {"id": pending.email}))),
        "unknown": _answer(sent(lambda: Api().post(REQUEST, {"id": "nobody@example.com"}))),
        "active": _answer(sent(lambda: Api().post(REQUEST, {"id": active.email}))),
    }
    assert answers["pending setup"] == answers["unknown"] == answers["active"]
    assert [m.to for m in mail.outbox] == [[active.email]]  # only the eligible account got a code
    assert not EmailOtp.objects.filter(account=pending).exists()
    assert not PasswordResetToken.objects.filter(account=pending).exists()
    entry = AuditLog.objects.get(
        action=AuditAction.RESET_REQUESTED, target_id=str(pending.pk), target_type="account"
    )
    assert entry.metadata["outcome"] == "not_eligible"


@pytest.mark.srs("FR-RBAC-14d", scope="infrastructure")
def test_a_reset_otp_or_token_issued_before_the_setup_link_stops_working(sent):
    staff, admin = account(role=Role.VOLUNTEER), _admin()
    sent(lambda: Api().post(REQUEST, {"id": staff.email}))
    code = re.search(r"code is: (\d{6})", mail.outbox[-1].body).group(1)
    token = Api().post(VERIFY, {"id": staff.email, "otp": code}).json()["reset_token"]
    assert (
        sent(
            lambda: admin.post(
                f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "SETUP_LINK"}
            )
        ).status_code
        == 200
    )  # noqa: E501
    refused(Api().post(VERIFY, {"id": staff.email, "otp": code}), 400, "OTP_INVALID")
    complete = {"reset_token": token, "new_password": NEW, "new_password_confirm": NEW}
    refused(Api().post(COMPLETE, complete), 400, "RESET_TOKEN_INVALID")
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.PENDING_PASSWORD_SETUP and staff.check_password(PASSWORD)
    link = re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)  # the reissued link works
    setup = {"setup_token": link, "new_password": NEW, "new_password_confirm": NEW}
    assert Api().post("/api/auth/password/setup", setup).status_code == 200
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.NONE


def test_the_eligibility_rule_is_exactly_active_and_not_pending_setup():
    eligible = password_service.reset_eligible
    assert eligible(account())
    assert eligible(account(role=Role.VOLUNTEER, security=SecurityState.MUST_CHANGE_PASSWORD))
    assert eligible(account(role=Role.VOLUNTEER, security=SecurityState.FORCE_PASSWORD_RESET))  # OD-30 b
    assert not eligible(account(role=Role.VOLUNTEER, security=SecurityState.PENDING_PASSWORD_SETUP))
    for state in [
        AccountState.SUSPENDED,
        AccountState.PENDING_OTP,
        AccountState.PENDING_APPROVAL,
        AccountState.REJECTED,
    ]:
        assert not eligible(account(state=state))


# --- IMP-23: forced reset on a suspended staff account ------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14l")
def test_an_admin_force_resets_a_suspended_staff_account_and_it_stays_suspended():
    staff, admin = account(role=Role.COIN_MANAGER, state=AccountState.SUSPENDED), _admin()
    response = admin.post(
        f"/api/admin/accounts/{staff.pk}/force-password-reset", {"reason": "Credential leak"}
    )
    assert response.json() == {
        "ok": True,
        "account": {"id": staff.pk, "security_state": "FORCE_PASSWORD_RESET"},
    }
    staff.refresh_from_db()
    assert (staff.state, staff.security_state) == (AccountState.SUSPENDED, SecurityState.FORCE_PASSWORD_RESET)
    entry = AuditLog.objects.get(
        action=AuditAction.FORCED_RESET, target_type="account", target_id=str(staff.pk)
    )
    assert entry.reason == "Credential leak" and entry.new_status == SecurityState.FORCE_PASSWORD_RESET


@pytest.mark.srs("FR-TEAM-15n", scope="infrastructure")
def test_a_force_reset_suspended_account_still_cannot_sign_in_or_recover_access(sent):
    staff, admin = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED), _admin()
    admin.post(f"/api/admin/accounts/{staff.pk}/force-password-reset", {"reason": "Departing"})
    refused(Api().login(staff.email), 403, "ACCOUNT_NOT_ACTIVE")  # the right password is still refused
    assert not AccountSession.objects.filter(account=staff).exists()
    answer = _answer(sent(lambda: Api().post(REQUEST, {"id": staff.email})))
    assert answer == _answer(sent(lambda: Api().post(REQUEST, {"id": "nobody@example.com"})))
    assert (
        mail.outbox == []
        and not EmailOtp.objects.filter(account=staff, purpose=OtpPurpose.PASSWORD_RESET).exists()
    )
    code, _ = credentials.issue_otp(staff, OtpPurpose.PASSWORD_RESET)  # even a reset OTP that exists somehow
    refused(Api().post(VERIFY, {"id": staff.email, "otp": code}), 400, "OTP_INVALID")
    staff.refresh_from_db()
    assert (staff.state, staff.security_state) == (AccountState.SUSPENDED, SecurityState.FORCE_PASSWORD_RESET)
