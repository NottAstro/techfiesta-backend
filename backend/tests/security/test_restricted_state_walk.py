"""FR-RBAC-14j: a staff member must set or change their password before any other action is possible.
Both restricted security states are reached through their real triggers (an Admin issuing a temporary
password, an Admin forcing a reset, through the real endpoints with CSRF enforced), never by writing the
column. Then every route of the real URLconf outside the FR-RBAC-14p allowlist is sent every method as
that session and must be refused PASSWORD_CHANGE_REQUIRED (the one place an action is possible is the
unblocking set). The state is cleared through the real flow (change for MUST_CHANGE_PASSWORD, the
emailed reset for FORCE_PASSWORD_RESET) and the same routes then reach normal authorization (anything
but PASSWORD_CHANGE_REQUIRED). The "set" half of the text (a setup link) is shown by an account that
cannot authenticate until the password is set.

Scope of the claim: FR-RBAC-14j as written ("required ... before any other action is possible"). The
deny-by-default mechanism itself (FR-RBAC-14o to 14q) is evidenced by test_security_gate.py.
"""

from __future__ import annotations

import re

import pytest
from django.core import mail
from django.urls import resolve

from apps.accounts.middleware import SECURITY_STATE_ALLOWED_VIEWS
from apps.accounts.models import Account, Role, SecurityState
from apps.accounts.services import password as password_service
from tests.accounts.auth_api import PASSWORD, Api, account
from tests.security.routes import ALL_METHODS, walk

pytestmark = pytest.mark.django_db
URLCONF = "config.urls"
NEW = "a brand new password"
RESET = {step: f"/api/auth/password/reset/{step}" for step in ("request", "verify", "complete")}
STAFF_ROLES = [Role.VOLUNTEER, Role.COIN_MANAGER]


@pytest.fixture(autouse=True)
def _no_reset_floor(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _signed_in(email: str, password: str = PASSWORD) -> Api:
    api = Api()
    response = api.login(email, password)
    assert response.status_code == 200, response.content
    return api


def _admin() -> Api:
    return _signed_in(account(role=Role.ADMIN).email)


def _sweep(api: Api) -> list[tuple[str, str, int, str | None]]:
    """(method, url, status, code) for every non-allowlisted route and method, with the CSRF header sent."""
    results = []
    for route in walk(URLCONF):
        if resolve(route.url, urlconf=URLCONF).view_name in SECURITY_STATE_ALLOWED_VIEWS:
            continue
        for method in ALL_METHODS:
            response = api.client.generic(method, route.url, HTTP_X_CSRFTOKEN=api.token)
            code = None if method == "HEAD" else response.json().get("code")
            results.append((method, route.url, response.status_code, code))
    return results


def _every_route_refused(api: Api, code: str = "PASSWORD_CHANGE_REQUIRED") -> int:
    results = _sweep(api)
    assert len(results) > 100  # the real registry (31 routes x 7 methods, less the six allowlisted names)
    assert [r for r in results if (r[2], r[3]) != (403, code) and not (r[0] == "HEAD" and r[2] == 403)] == []
    return len(results)


def _none_refused_for_the_state(api: Api) -> None:
    results = _sweep(api)
    assert [r for r in results if r[3] == "PASSWORD_CHANGE_REQUIRED"] == []
    assert any(
        r[2] == 403 and r[3] == "FORBIDDEN" for r in results
    )  # real authorization answered (a role check)
    assert any(r[2] == 405 for r in results) or any(r[2] == 400 for r in results)  # views were reached


def _me(api: Api) -> dict:
    response = api.get("/api/auth/me")
    assert response.status_code == 200
    return response.json()["account"]


@pytest.mark.srs("FR-RBAC-14j")
@pytest.mark.parametrize("role", STAFF_ROLES)
def test_a_staff_member_holding_a_temporary_password_can_do_nothing_else_until_it_is_changed(role):
    staff = account(role=role)
    issued = _admin().post(
        f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
    )
    assert issued.status_code == 200, issued.content
    temporary = issued.json()["temporary_password"]
    assert Account.objects.get(pk=staff.pk).security_state == SecurityState.MUST_CHANGE_PASSWORD

    api = _signed_in(staff.email, temporary)
    assert _me(api)["security_state"] == "MUST_CHANGE_PASSWORD"
    _every_route_refused(api)

    cleared = api.post("/api/auth/password/change", {"current": temporary, "next": NEW})
    assert cleared.status_code == 200, cleared.content
    assert Account.objects.get(pk=staff.pk).security_state == SecurityState.NONE
    assert api.get("/api/auth/me").status_code == 401  # TB-45: that session ended with the change

    after = _signed_in(staff.email, NEW)
    assert _me(after)["security_state"] == "NONE"
    _none_refused_for_the_state(after)


@pytest.mark.srs("FR-RBAC-14j")
@pytest.mark.parametrize("role", STAFF_ROLES)
def test_a_staff_member_whose_reset_was_forced_can_do_nothing_else_until_the_reset_is_completed(role, sent):
    staff = account(role=role)
    before = _signed_in(staff.email)  # a live session, which the force ends (FR-RBAC-14l)
    forced = _admin().post(
        f"/api/admin/accounts/{staff.pk}/force-password-reset", {"reason": "Suspected compromise"}
    )
    assert forced.status_code == 200, forced.content
    assert before.get("/api/auth/me").status_code == 401
    assert Account.objects.get(pk=staff.pk).security_state == SecurityState.FORCE_PASSWORD_RESET

    api = _signed_in(staff.email)  # the old password still signs in; the gate restricts the session
    assert _me(api)["security_state"] == "FORCE_PASSWORD_RESET"
    _every_route_refused(api)

    # The alternative route to clearing it (FR-RBAC-14p) is reachable from the restricted session itself.
    assert sent(lambda: api.post(RESET["request"], {"id": staff.email})).status_code == 200
    code = re.search(r"code is: (\d{6})", mail.outbox[-1].body).group(1)
    token = api.post(RESET["verify"], {"id": staff.email, "otp": code}).json()["reset_token"]
    done = api.post(
        RESET["complete"], {"reset_token": token, "new_password": NEW, "new_password_confirm": NEW}
    )
    assert done.status_code == 200, done.content
    assert Account.objects.get(pk=staff.pk).security_state == SecurityState.NONE

    after = _signed_in(staff.email, NEW)
    assert _me(after)["security_state"] == "NONE"
    _none_refused_for_the_state(after)


@pytest.mark.srs("FR-RBAC-14j")
def test_a_staff_member_with_a_setup_link_has_no_session_to_act_with_until_the_password_is_set(sent):
    staff = account(role=Role.COIN_MANAGER)
    issued = sent(
        lambda: _admin().post(f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "SETUP_LINK"})
    )
    assert issued.status_code == 200, issued.content
    token = re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)

    refused = Api().login(staff.email)
    assert (refused.status_code, refused.json()["code"]) == (401, "PASSWORD_SETUP_PENDING")
    done = Api().post(
        "/api/auth/password/setup", {"setup_token": token, "new_password": NEW, "new_password_confirm": NEW}
    )
    assert done.status_code == 200, done.content
    assert _me(_signed_in(staff.email, NEW))["security_state"] == "NONE"


@pytest.mark.srs("FR-RBAC-14j", scope="infrastructure")
def test_the_walk_sees_the_real_routes_and_the_allowlist_is_the_only_exemption():
    names = {resolve(r.url, urlconf=URLCONF).view_name for r in walk(URLCONF)}
    assert SECURITY_STATE_ALLOWED_VIEWS <= names  # the exempt names are real routes, not dead entries
    assert {
        "admin-config",
        "admin-accounts",
        "auth-login",
        "auth-signup-nmims",
        "audit-mine",
    } <= names - SECURITY_STATE_ALLOWED_VIEWS
