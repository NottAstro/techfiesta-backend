"""Owner rulings of 2026-12-09 (SD-101) before CP-Z, through the real endpoints.

- FR-TEAM-11 freeze: an account `PENDING_APPROVAL` changes no profile field at all (owner ruling 2026-12-09,
  SD-101; amends OD-38 P-2 interim, which let pending accounts change direct fields).
- N-2: OD-30 as amended by the owner (SD-101 item 9): an Admin credential issue (temporary password or setup
  link) is a second legitimate way out of `FORCE_PASSWORD_RESET`, because the compromised password is
  replaced.
- AUD-24: nobody suspends their own account or changes their own role (403 `FORBIDDEN`); a self
  force-reset and a self setup link stay allowed.
"""

from __future__ import annotations

import pytest

from apps.accounts import admin_set
from apps.accounts.models import (
    Account,
    AccountSession,
    AccountState,
    PendingProfileChange,
    Role,
    SecurityState,
)
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import PASSWORD, Api, account, refused
from tests.accounts.profile_api import patch, signed_in, student

pytestmark = pytest.mark.django_db
NEW_EMAIL = "fresh@example.com"


# --- FR-TEAM-11: no profile change while the application is under review ---


def _writes() -> tuple[int, int, int]:
    return AuditLog.objects.count(), PendingProfileChange.objects.count(), EmailLog.objects.count()


@pytest.mark.srs("FR-TEAM-11", "FR-TEAM-50", scope="full")
def test_a_pending_approval_account_changes_nothing_through_the_profile_endpoint():
    person = student()
    api = signed_in(person)
    Account.objects.filter(pk=person.pk).update(state=AccountState.PENDING_APPROVAL)
    before = _writes()
    refused(patch(api, {"name": "Changed Under Review"}), 403, "APPROVAL_PENDING")  # a direct field
    refused(patch(api, {"email": NEW_EMAIL, "current": PASSWORD}), 403, "APPROVAL_PENDING")
    refused(patch(api, {"sap": "70099998888", "current": PASSWORD}), 403, "APPROVAL_PENDING")
    refused(
        patch(api, {"sap": "70099998888", "current": PASSWORD, "name": "Not Applied"}),
        403,
        "APPROVAL_PENDING",
    )
    stored = Account.objects.get(pk=person.pk)
    assert (stored.full_name, stored.email, stored.sap_id) == ("Asha Verma", person.email, "70011112222")
    assert _writes() == before  # no audit row, no pending change, no OTP email


@pytest.mark.srs("FR-TEAM-11", "FR-TEAM-50", scope="infrastructure")
def test_pending_otp_and_rejected_accounts_keep_the_p2_interim_rule():
    pending_otp, rejected = student(), student(sap="70011113333")
    for person, state, code in [
        (pending_otp, AccountState.PENDING_OTP, "ACCOUNT_NOT_ACTIVE"),
        (rejected, AccountState.REJECTED, "APPROVAL_REJECTED"),
    ]:
        api = signed_in(person)
        Account.objects.filter(pk=person.pk).update(state=state)
        assert patch(api, {"name": "Still Editable"}).status_code == 200  # direct fields unchanged
        refused(patch(api, {"email": NEW_EMAIL, "current": PASSWORD}), 403, code)


# --- N-2: a credential issue leaves FORCE_PASSWORD_RESET ---


def _admin_api() -> Api:
    admin = account(role=Role.ADMIN)
    api = Api()
    assert api.login(admin.email).status_code == 200
    return api


def _forced_staff() -> tuple[Account, Api]:
    staff = account(role=Role.VOLUNTEER, security=SecurityState.FORCE_PASSWORD_RESET)
    api = Api()
    assert api.login(staff.email).status_code == 200
    assert api.get("/api/auth/me").status_code == 200
    return staff, api


def test_a_temporary_password_replaces_the_forced_reset_password_and_ends_its_sessions():
    """OD-30 as amended by the owner (SD-101 item 9)."""
    staff, old_session = _forced_staff()
    admin = _admin_api()
    response = admin.post(
        f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
    )
    assert response.status_code == 200, response.content
    temporary = response.json()["temporary_password"]
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.MUST_CHANGE_PASSWORD
    assert not staff.check_password(PASSWORD)  # the old password is no longer valid
    assert old_session.get("/api/auth/me").status_code == 401  # its sessions ended
    assert not AccountSession.objects.filter(account=staff).exists()
    refused(Api().login(staff.email, PASSWORD), 401, "INVALID_CREDENTIALS")
    assert Api().login(staff.email, temporary).status_code == 200


def test_a_setup_link_replaces_the_forced_reset_password_and_blocks_the_old_one():
    """OD-30 as amended by the owner (SD-101 item 9)."""
    staff, old_session = _forced_staff()
    admin = _admin_api()
    response = admin.post(f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "SETUP_LINK"})
    assert response.status_code == 200, response.content
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.PENDING_PASSWORD_SETUP
    assert old_session.get("/api/auth/me").status_code == 401
    refused(Api().login(staff.email, PASSWORD), 401, "PASSWORD_SETUP_PENDING")  # the old password is unusable


# --- AUD-24: no self-suspension and no self role change ---


def _snapshot(person: Account) -> tuple:
    person.refresh_from_db()
    return (person.state, person.role, person.security_state, AuditLog.objects.count())


def test_an_admin_cannot_suspend_their_own_account_or_change_their_own_role():
    first = account(role=Role.ADMIN)
    account(role=Role.ADMIN)  # a second Admin, so the last-Admin guard is not what refuses
    api = Api()
    assert api.login(first.email).status_code == 200
    before = _snapshot(first)
    body = refused(api.post(f"/api/admin/accounts/{first.pk}/suspend", {"reason": "Self"}), 403, "FORBIDDEN")
    assert body["message"] == "You cannot suspend your own account."
    body = refused(
        api.post(f"/api/admin/accounts/{first.pk}/role", {"role": Role.VOLUNTEER, "reason": "Self"}),
        403,
        "FORBIDDEN",
    )
    assert body["message"] == "You cannot change your own role."
    assert _snapshot(first) == before  # nothing changed, no audit row
    assert api.get("/api/auth/me").status_code == 200  # the session survives


def test_an_admin_may_still_suspend_or_demote_another_admin_and_the_last_admin_guard_holds():
    first, second, third = (account(role=Role.ADMIN) for _ in range(3))
    api = Api()
    assert api.login(first.email).status_code == 200
    assert api.post(f"/api/admin/accounts/{second.pk}/suspend", {"reason": "Policy"}).status_code == 200
    response = api.post(f"/api/admin/accounts/{third.pk}/role", {"role": Role.COIN_MANAGER, "reason": "Rota"})
    assert response.status_code == 200, response.content
    assert Account.objects.get(pk=second.pk).state == AccountState.SUSPENDED
    assert Account.objects.get(pk=third.pk).role == Role.COIN_MANAGER
    assert Account.objects.get(pk=first.pk).state == AccountState.ACTIVE
    assert admin_set.count_active_admins() == 1
    assert AuditLog.objects.filter(action=AuditAction.ACCOUNT_SUSPENDED).count() == 1
    assert AuditLog.objects.filter(action=AuditAction.ROLE_ASSIGNED).count() == 1


def test_a_self_force_reset_and_a_self_setup_link_stay_allowed():
    first = account(role=Role.ADMIN)
    account(role=Role.ADMIN)
    api = Api()
    assert api.login(first.email).status_code == 200
    link = api.post(f"/api/admin/accounts/{first.pk}/credential-setup", {"mechanism": "SETUP_LINK"})
    assert link.status_code == 200, link.content  # a second Admin exists, so the guard allows it
    other = account(role=Role.ADMIN)
    api = Api()
    assert api.login(other.email).status_code == 200
    reset = api.post(f"/api/admin/accounts/{other.pk}/force-password-reset", {"reason": "Rotation"})
    assert reset.status_code == 200, reset.content
