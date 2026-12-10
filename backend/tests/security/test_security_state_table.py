"""FR-RBAC-14n: every account carries one of four security states (SRS section 2.5.2's table).

Each state is reached through its real trigger (not by writing the column) and read back through
`/api/auth/me` (or, for the one state that cannot hold a session, the sign-in answer):

- NONE: reached by a created account, setup completion, the change and the reset; `/me` says NONE and a
  protected route reaches normal authorization.
- PENDING_PASSWORD_SETUP: Admin issues a setup link; the account cannot authenticate at all and a session
  it held is ended.
- MUST_CHANGE_PASSWORD: Admin issues a temporary password; only the unblocking endpoints answer.
- FORCE_PASSWORD_RESET: Admin forces a reset; only the unblocking endpoints answer.

The table's wording "only the unblocking endpoints below" is FR-RBAC-14p's allowlist; the interim OD-30 b
rule that `password/change` itself is refused under FORCE_PASSWORD_RESET (use the emailed reset) is pinned
in test_password_change_and_staff_credentials.py and is not repeated here.
"""

from __future__ import annotations

import re

import pytest
from django.core import mail

from apps.accounts.models import Account, Role, SecurityState
from apps.accounts.services import password as password_service
from tests.accounts.auth_api import PASSWORD, Api, account, refused

pytestmark = pytest.mark.django_db
NEW = "a brand new password"
PROTECTED = (
    "/api/admin/config"  # answers an Admin 200 and anyone else 403 FORBIDDEN once the gate lets them in
)


@pytest.fixture(autouse=True)
def _no_reset_floor(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _in(email: str, password: str = PASSWORD) -> Api:
    api = Api()
    response = api.login(email, password)
    assert response.status_code == 200, response.content
    return api


def _state(person: Account) -> str:
    return Account.objects.get(pk=person.pk).security_state


def _me(api: Api) -> str:
    response = api.get("/api/auth/me")
    assert response.status_code == 200
    return response.json()["account"]["security_state"]


def _admin_api() -> Api:
    return _in(account(role=Role.ADMIN).email)


def _setup_token() -> str:
    return re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)


@pytest.mark.srs("FR-RBAC-14n")
def test_the_four_states_exist_exactly_as_the_table_names_them():
    assert [value for value, _ in SecurityState.choices] == [
        "NONE", "PENDING_PASSWORD_SETUP", "MUST_CHANGE_PASSWORD", "FORCE_PASSWORD_RESET",
    ]  # fmt: skip


@pytest.mark.srs("FR-RBAC-14n")
def test_none_is_normal_a_new_account_reports_it_and_reaches_normal_authorization():
    admin = account(role=Role.ADMIN)
    assert _state(admin) == SecurityState.NONE  # a created account starts in NONE
    api = _in(admin.email)
    assert _me(api) == "NONE"
    assert api.get(PROTECTED).status_code == 200  # everything the role allows
    other = _in(account(role=Role.VOLUNTEER).email)
    assert _me(other) == "NONE"
    refused(other.get(PROTECTED), 403, "FORBIDDEN")  # refused by the role, not by the state


@pytest.mark.srs("FR-RBAC-14n")
def test_pending_password_setup_cannot_authenticate_at_all_and_setup_completion_returns_to_none(sent):
    staff = account(role=Role.ADMIN)
    held = _in(staff.email)  # a live session from before the link was issued
    issued = sent(
        lambda: _admin_api().post(
            f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "SETUP_LINK"}
        )
    )
    assert issued.status_code == 200, issued.content
    assert _state(staff) == SecurityState.PENDING_PASSWORD_SETUP
    token = _setup_token()

    refused(Api().login(staff.email), 401, "PASSWORD_SETUP_PENDING")  # the right password, still no session
    refused(held.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")  # the earlier session ended (14t)
    refused(held.get(PROTECTED), 401, "AUTHENTICATION_REQUIRED")

    done = Api().post(
        "/api/auth/password/setup", {"setup_token": token, "new_password": NEW, "new_password_confirm": NEW}
    )
    assert done.status_code == 200, done.content
    assert _state(staff) == SecurityState.NONE  # setup completion -> NONE
    api = _in(staff.email, NEW)
    assert _me(api) == "NONE" and api.get(PROTECTED).status_code == 200


@pytest.mark.srs("FR-RBAC-14n")
def test_must_change_password_reaches_only_the_unblocking_endpoints_and_the_change_returns_to_none():
    staff = account(role=Role.ADMIN)
    temporary = _admin_api().post(
        f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
    ).json()["temporary_password"]  # fmt: skip
    assert _state(staff) == SecurityState.MUST_CHANGE_PASSWORD
    api = _in(staff.email, temporary)
    assert _me(api) == "MUST_CHANGE_PASSWORD"  # the client can discover the state
    refused(api.get(PROTECTED), 403, "PASSWORD_CHANGE_REQUIRED")  # an Admin, yet nothing else is possible
    wrong = api.post("/api/auth/password/change", {"current": "not the password", "next": NEW})
    refused(
        wrong, 401, "INVALID_CREDENTIALS"
    )  # the unblocking endpoint is reached (and judged on its merits)
    assert api.post("/api/auth/password/change", {"current": temporary, "next": NEW}).status_code == 200
    assert _state(staff) == SecurityState.NONE
    after = _in(staff.email, NEW)
    assert _me(after) == "NONE" and after.get(PROTECTED).status_code == 200


@pytest.mark.srs("FR-RBAC-14n")
def test_force_password_reset_reaches_only_the_unblocking_endpoints_and_the_reset_returns_to_none(sent):
    staff = account(role=Role.ADMIN)
    forced = _admin_api().post(
        f"/api/admin/accounts/{staff.pk}/force-password-reset", {"reason": "Suspected compromise"}
    )
    assert forced.status_code == 200, forced.content
    assert _state(staff) == SecurityState.FORCE_PASSWORD_RESET
    api = _in(staff.email)
    assert _me(api) == "FORCE_PASSWORD_RESET"
    refused(api.get(PROTECTED), 403, "PASSWORD_CHANGE_REQUIRED")
    assert sent(lambda: api.post("/api/auth/password/reset/request", {"id": staff.email})).status_code == 200
    code = re.search(r"code is: (\d{6})", mail.outbox[-1].body).group(1)
    token = api.post("/api/auth/password/reset/verify", {"id": staff.email, "otp": code}).json()[
        "reset_token"
    ]
    reset = {"reset_token": token, "new_password": NEW, "new_password_confirm": NEW}
    assert api.post("/api/auth/password/reset/complete", reset).status_code == 200
    assert _state(staff) == SecurityState.NONE
    after = _in(staff.email, NEW)
    assert _me(after) == "NONE" and after.get(PROTECTED).status_code == 200


@pytest.mark.srs("FR-RBAC-14n")
@pytest.mark.parametrize("security", [SecurityState.MUST_CHANGE_PASSWORD, SecurityState.FORCE_PASSWORD_RESET])
def test_a_restricted_account_can_still_sign_out(security):
    staff = account(role=Role.ADMIN, security=security)
    api = _in(staff.email)
    assert api.post("/api/auth/logout").status_code == 200  # FR-RBAC-14p's fourth row
    refused(api.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")
