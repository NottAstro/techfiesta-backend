"""At most two Admin accounts (SD-121, owner policy 2026-12-11: President and Vice President only).

Counted: role ADMIN, any state but SUSPENDED (a pending-setup Admin counts). Refused 409 on `errors.role`,
before any write, email, session change or audit record, on create, promotion and reinstatement. The
two-connection race is in `backend/tests_committed/test_admin_cap_races.py`.
"""

from __future__ import annotations

import re

import pytest
from django.core import mail

from apps.accounts import admin_set
from apps.accounts.models import Account, AccountSession, AccountState, Role, SecurityState
from apps.accounts.services import staff_accounts
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, account, refused

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-RBAC-2", scope="infrastructure")]
MESSAGE = "At most two Admin accounts may exist (owner policy: President and Vice President only)."


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _signed_in(person: Account) -> Api:
    api = Api()
    assert api.login(person.email, PASSWORD).status_code == 200
    return api


def _two_admins() -> tuple[Account, Account, Api]:
    president, vice = account(role=Role.ADMIN), account(role=Role.ADMIN)
    return president, vice, _signed_in(president)


def _create(api: Api, role: str = "ADMIN", email: str = "third@nmims.in"):
    return api.post("/api/admin/accounts", {"name": "Third Admin", "email": email, "role": role})


def _refused_on_role(response) -> None:
    body = refused(response, 409, "VALIDATION_FAILED")
    assert body["errors"] == {"role": MESSAGE} and body["message"] == MESSAGE


def test_the_cap_is_a_code_constant_of_two():
    assert staff_accounts.MAX_ADMIN_ACCOUNTS == 2


def test_a_third_admin_cannot_be_created_and_nothing_is_written():
    _, _, api = _two_admins()
    audits, accounts = AuditLog.objects.count(), Account.objects.count()
    _refused_on_role(_create(api))
    assert Account.objects.count() == accounts and AuditLog.objects.count() == audits
    assert mail.outbox == []


def test_a_second_admin_can_be_created_and_other_roles_are_unaffected():
    president = account(role=Role.ADMIN)
    api = _signed_in(president)
    assert _create(api, "ADMIN", "second@nmims.in").status_code == 201
    assert _create(api, "COIN_MANAGER", "coin@nmims.in").status_code == 201  # a non-Admin role: no cap


def test_a_pending_setup_admin_counts_toward_the_cap():
    president = account(role=Role.ADMIN)
    account(role=Role.ADMIN, security=SecurityState.PENDING_PASSWORD_SETUP)
    _refused_on_role(_create(_signed_in(president)))


def _with_college_email(person: Account) -> Account:
    """D2 (17 December 2026): only an account on the college domain can be promoted to Admin."""
    Account.objects.filter(pk=person.pk).update(email=f"promoted{person.pk}@nmims.in")
    return person


def test_a_third_admin_cannot_be_promoted_and_the_target_is_unchanged():
    _, _, api = _two_admins()
    target = _with_college_email(account(role=Role.COIN_MANAGER))
    session = AccountSession.objects.filter(account=target).count()
    _refused_on_role(
        api.post(f"/api/admin/accounts/{target.pk}/role", {"role": "ADMIN", "reason": "Promote"})
    )
    target.refresh_from_db()
    assert target.role == Role.COIN_MANAGER
    assert AccountSession.objects.filter(account=target).count() == session
    assert not AuditLog.objects.filter(target_type="account", target_id=str(target.pk)).exists()


def test_a_suspended_admin_cannot_be_reinstated_over_the_cap():
    _, _, api = _two_admins()
    old = account(role=Role.ADMIN, state=AccountState.SUSPENDED)
    _refused_on_role(api.post(f"/api/admin/accounts/{old.pk}/reinstate", {"reason": "Back"}))
    old.refresh_from_db()
    assert old.state == AccountState.SUSPENDED


def test_a_suspended_admin_does_not_count_so_a_replacement_is_allowed_then_reinstatement_is_refused():
    president, vice, api = _two_admins()
    assert api.post(f"/api/admin/accounts/{vice.pk}/suspend", {"reason": "Stepped down"}).status_code == 200
    third = _with_college_email(account(role=Role.COIN_MANAGER))
    assert (
        api.post(f"/api/admin/accounts/{third.pk}/role", {"role": "ADMIN", "reason": "Vice"}).status_code
        == 200
    )
    _refused_on_role(api.post(f"/api/admin/accounts/{vice.pk}/reinstate", {"reason": "Back"}))
    assert Account.objects.get(pk=president.pk).state == AccountState.ACTIVE


def test_creation_is_allowed_again_after_one_admin_is_suspended():
    president, vice, api = _two_admins()
    assert api.post(f"/api/admin/accounts/{vice.pk}/suspend", {"reason": "Stepped down"}).status_code == 200
    assert _create(api).status_code == 201


def test_a_non_admin_reinstatement_is_not_capped():
    _, _, api = _two_admins()
    coordinator = account(role=Role.EVENT_COORDINATOR, state=AccountState.SUSPENDED)
    assert api.post(f"/api/admin/accounts/{coordinator.pk}/reinstate", {"reason": "Back"}).status_code == 200


def test_completing_setup_cannot_exceed_the_cap_because_a_pending_admin_already_counts(sent):
    president = account(role=Role.ADMIN)
    api = _signed_in(president)
    assert sent(lambda: _create(api, "ADMIN", "second@nmims.in")).status_code == 201
    assert staff_accounts.count_admin_accounts() == 2  # the pending newcomer is counted from creation
    token = re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)
    new = "a brand new password"
    done = Api().post(
        "/api/auth/password/setup", {"setup_token": token, "new_password": new, "new_password_confirm": new}
    )
    assert done.status_code == 200
    assert staff_accounts.count_admin_accounts() == 2 and admin_set.count_active_admins() == 2
