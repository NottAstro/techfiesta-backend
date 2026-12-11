"""The single security-state and account-state gate, and the URL walk (Phase 2 Task 3, checkpoint T3-D).

FR-RBAC-14n–14r, 14t; FR-DATA-28; OD-12; SD-25 (security state first), SD-26 (exact allowlists); I-4 (public
routes are refused too). Requests go through the real middleware and real cookies; the allowlisted endpoints
are probes under their exact names until Tasks 7 and 9 build them (`tests.security.gate_probe_urls`).
The default test client skips CSRF so that the gate's own verdict is observed; CSRF is covered in T3-C.
"""

from __future__ import annotations

import itertools
import json

import pytest
from django.conf import settings
from django.test import Client

from apps.accounts.middleware import (
    ACCOUNT_STATE_ALLOWED_VIEWS,
    ACCOUNT_STATE_EXTRA_VIEWS,
    PUBLIC_CONTENT_VIEWS,
    SECURITY_STATE_ALLOWED_VIEWS,
)
from apps.accounts.models import (
    Account,
    AccountSession,
    AccountState,
    ParticipantType,
    Role,
    SecurityState,
)
from apps.accounts.sessions import invalidate_account_sessions
from tests.accounts import auth_api
from tests.security.routes import gate_violations

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.gate_probe_urls")]

COOKIE = settings.SESSION_COOKIE_NAME
GATE_URLS = "tests.security.gate_probe_urls"
_uids = itertools.count(1)

SECURITY_ALLOWED = {
    "auth-me",
    "auth-password-change",
    "auth-password-reset-request",
    "auth-password-reset-verify",
    "auth-password-reset-complete",
    "auth-logout",
}
ACCOUNT_ALLOWED = SECURITY_ALLOWED | {"auth-password-setup", "auth-profile"}
RESTRICTED = [SecurityState.MUST_CHANGE_PASSWORD, SecurityState.FORCE_PASSWORD_RESET]
PENDING = {
    AccountState.PENDING_OTP: "ACCOUNT_NOT_ACTIVE",
    AccountState.PENDING_APPROVAL: "APPROVAL_PENDING",
    AccountState.REJECTED: "APPROVAL_REJECTED",
}
# Every route class outside the allowlists (FR-RBAC-14o), including annotated public routes (I-4).
PROTECTED_ROUTES = {
    "participant endpoint": "/probe/participant/team",
    "staff endpoint": "/probe/staff/checkin",
    "admin endpoint": "/probe/admin/config",
    "read-only account-scoped endpoint": "/probe/me/history",
    "unannotated endpoint": "/probe/unannotated",
    "annotated public endpoint": "/probe/public",
    "plain Django view": "/probe/plain",
    "real health check": "/api/health",
    "real /api catch-all": "/api/anything",
}
ALTERNATE_ROUTES = {
    "alias under another name": "/probe/alias-of-me",
    "prefix-alike name": "/probe/auth-me/extra",
    "same name in a namespace": "/probe/ns/me",
}
STAFF_ROLES = [
    Role.ADMIN,
    Role.COIN_MANAGER,
    Role.SIDEQUEST_MANAGER,
    Role.EVENT_COORDINATOR,
    Role.VOLUNTEER,
    Role.VENDOR,
]


def _account(role: str = Role.ADMIN, *, state: str = AccountState.ACTIVE, security: str = SecurityState.NONE):
    participant = role == Role.PARTICIPANT
    needs_uid = participant and state in (AccountState.ACTIVE, AccountState.SUSPENDED)
    return Account.objects.create_account(
        f"user{next(_uids)}@example.com",
        password="correct horse battery staple",
        full_name="Test Person",
        role=role,
        participant_type=ParticipantType.EXTERNAL if participant else ParticipantType.STAFF,
        state=state,
        security_state=security,
        unique_user_id=f"TF26-{next(_uids):08d}" if needs_uid else None,
    )


def _signed_in(account: Account) -> Client:
    client = Client()
    assert client.post("/probe/sign-in", {"account": account.pk}).status_code == 200
    return client


def _set(account: Account, **fields) -> None:
    """Change the account directly in the database, as an Admin action would (its service is Task 6/9)."""
    Account.objects.filter(pk=account.pk).update(**fields)


def _code(response) -> str | None:
    return response.json().get("code")


def _assert_refused(response, status: int, code: str, label: str = "") -> None:
    assert response.status_code == status, (label, response.content)
    body = response.json()
    assert body["ok"] is False and body["code"] == code, (label, body)


# --- Wiring (T7 of the threat model) ----------------------------------------------------------------------


def test_the_middleware_order_is_exactly_the_approved_one():
    assert settings.MIDDLEWARE == [
        "django.middleware.security.SecurityMiddleware",
        # Deliberate change (4.2a plan, review M-2): the cookie-cache middleware sits above the session
        # middleware, so it sees the final response (an idle-session flush, a re-minted CSRF token).
        "apps.core.middleware.PrivateCookieResponseMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.middleware.common.CommonMiddleware",
        "django.middleware.csrf.CsrfViewMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "apps.accounts.middleware.SessionActivityMiddleware",
        "apps.accounts.middleware.SecurityStateGateMiddleware",
        "django.middleware.clickjacking.XFrameOptionsMiddleware",
    ]


def test_production_puts_only_the_plaintext_rejection_in_front():
    from config.settings import base, prod

    assert prod.MIDDLEWARE == ["apps.core.middleware.RejectInsecureRequestMiddleware", *base.MIDDLEWARE]


@pytest.mark.srs("FR-RBAC-14p", scope="infrastructure")
def test_the_allowlists_are_exactly_the_approved_names():
    assert SECURITY_STATE_ALLOWED_VIEWS == SECURITY_ALLOWED  # FR-RBAC-14p's four rows = six URL names (I-4)
    assert ACCOUNT_STATE_ALLOWED_VIEWS == ACCOUNT_ALLOWED  # SD-26's eight names
    # Deliberate addition (OD-37 / ED-01 review L-2c): the URL walk derives its allowed set from the code, so
    # the extras are pinned here by literal route names; an added name must fail this test.
    assert dict(ACCOUNT_STATE_EXTRA_VIEWS) == {
        AccountState.PENDING_OTP: frozenset({"auth-otp-verify", "auth-otp-resend"}),
        AccountState.REJECTED: frozenset({"auth-signup-external"}),
    }
    assert SECURITY_STATE_ALLOWED_VIEWS < ACCOUNT_STATE_ALLOWED_VIEWS


# --- Restricted security states (FR-RBAC-14n–14r) ----------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14o", "FR-RBAC-14r", "AT-ACC-46", "AT-ACC-47", "AT-ACC-50", scope="infrastructure")
@pytest.mark.parametrize("security", RESTRICTED)
@pytest.mark.parametrize("role", [Role.PARTICIPANT, *STAFF_ROLES])
def test_a_restricted_security_state_is_refused_on_every_protected_route_class(security, role):
    # The API is called directly, as by a client that ignores any frontend redirect (AT-ACC-50).
    client = _signed_in(_account(role, security=security))
    for label, url in PROTECTED_ROUTES.items():
        _assert_refused(client.get(url), 403, "PASSWORD_CHANGE_REQUIRED", label)


@pytest.mark.srs("FR-RBAC-14p", "AT-ACC-48", scope="infrastructure")
@pytest.mark.parametrize("security", RESTRICTED)
def test_a_restricted_security_state_reaches_exactly_the_six_allowlisted_routes(security):
    client = _signed_in(_account(security=security))
    for name in SECURITY_ALLOWED:
        assert client.get(f"/probe/{name}").status_code == 200, name
    for name in ACCOUNT_ALLOWED - SECURITY_ALLOWED:  # setup and profile are not in FR-RBAC-14p's list
        _assert_refused(client.get(f"/probe/{name}"), 403, "PASSWORD_CHANGE_REQUIRED")


@pytest.mark.parametrize("security", RESTRICTED)
@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"])
def test_every_http_method_is_gated_the_same_way(security, method):
    client = _signed_in(_account(security=security))
    refused = client.generic(method, "/probe/admin/config")
    assert refused.status_code == 403
    if method != "HEAD":
        assert _code(refused) == "PASSWORD_CHANGE_REQUIRED"
    assert client.generic(method, "/probe/auth-me").status_code == 200


@pytest.mark.srs("FR-RBAC-14d", "FR-RBAC-14n", scope="infrastructure")
@pytest.mark.parametrize("url", ["/probe/auth-me", "/probe/admin/config", "/api/health"])
def test_pending_password_setup_cannot_hold_a_session_on_any_route(url):
    account = _account(security=SecurityState.PENDING_PASSWORD_SETUP)
    client = _signed_in(account)
    cookie = client.cookies[COOKIE].value
    _assert_refused(client.get(url), 401, "PASSWORD_SETUP_PENDING")
    assert not AccountSession.objects.filter(account=account).exists()  # deleted
    replay = Client()
    replay.cookies[COOKIE] = cookie
    _assert_refused(replay.get("/probe/admin/config"), 401, "AUTHENTICATION_REQUIRED")


# --- Fresh state on every request (FR-DATA-28) and invalidation (FR-RBAC-14t) -------------------------------


@pytest.mark.srs("FR-DATA-28", "FR-RBAC-14l", "AT-ACC-53", scope="infrastructure")
def test_a_security_state_change_applies_to_the_very_next_request_in_both_directions():
    account = _account()
    client = _signed_in(account)
    assert client.get("/probe/admin/config").status_code == 200
    _set(account, security_state=SecurityState.FORCE_PASSWORD_RESET)  # mid-session, nothing invalidated
    _assert_refused(client.get("/probe/admin/config"), 403, "PASSWORD_CHANGE_REQUIRED")
    _set(account, security_state=SecurityState.NONE)
    assert client.get("/probe/admin/config").status_code == 200  # nothing was cached either way


def test_an_account_state_change_applies_to_the_very_next_request():
    account = _account(Role.PARTICIPANT)
    client = _signed_in(account)
    assert client.get("/probe/participant/team").status_code == 200
    _set(account, state=AccountState.REJECTED, unique_user_id=None)
    _assert_refused(client.get("/probe/participant/team"), 403, "APPROVAL_REJECTED")


@pytest.mark.srs("FR-RBAC-14t", "FR-RBAC-14l", "AT-ACC-52", scope="infrastructure")
def test_setting_a_security_state_with_invalidation_ends_the_existing_session():
    # What the Task 6/9 service does (FR-RBAC-14t): set the state and invalidate the account's sessions.
    account = _account()
    client = _signed_in(account)
    cookie = client.cookies[COOKIE].value
    _set(account, security_state=SecurityState.FORCE_PASSWORD_RESET)
    invalidate_account_sessions(account)
    _assert_refused(client.get("/probe/auth-me"), 401, "AUTHENTICATION_REQUIRED")  # even an allowlisted route
    replay = Client()
    replay.cookies[COOKIE] = cookie
    _assert_refused(replay.get("/probe/auth-me"), 401, "AUTHENTICATION_REQUIRED")


@pytest.mark.srs("FR-RBAC-14t", scope="infrastructure")
def test_clearing_a_security_state_with_invalidation_ends_the_restricted_session_too():
    account = _account(security=SecurityState.MUST_CHANGE_PASSWORD)
    client = _signed_in(account)
    assert client.get("/probe/auth-me").status_code == 200
    _set(account, security_state=SecurityState.NONE)  # the password writer clears it (Task 6) ...
    invalidate_account_sessions(account)  # ... and ends the sessions established before
    _assert_refused(client.get("/probe/auth-me"), 401, "AUTHENTICATION_REQUIRED")
    assert _signed_in(account).get("/probe/admin/config").status_code == 200  # a new session is unrestricted


# --- Account states (OD-12, SD-26) --------------------------------------------------------------------------


@pytest.mark.parametrize(("state", "code"), PENDING.items())
def test_a_pending_or_rejected_account_reaches_exactly_the_eight_allowlisted_routes(state, code):
    client = _signed_in(_account(Role.PARTICIPANT, state=state))
    for name in ACCOUNT_ALLOWED:
        assert client.get(f"/probe/{name}").status_code == 200, name
    for label, url in PROTECTED_ROUTES.items():
        _assert_refused(client.get(url), 403, code, label)


@pytest.mark.parametrize("role", [Role.PARTICIPANT, Role.ADMIN, Role.VOLUNTEER])
@pytest.mark.parametrize("url", ["/probe/auth-me", "/probe/participant/team", "/api/health"])
def test_a_suspended_account_cannot_hold_a_session_on_any_route(role, url):
    account = _account(role, state=AccountState.SUSPENDED)
    client = _signed_in(account)
    _assert_refused(client.get(url), 403, "ACCOUNT_NOT_ACTIVE")
    assert not AccountSession.objects.filter(account=account).exists()  # deleted, not merely refused
    _assert_refused(client.get("/probe/participant/team"), 401, "AUTHENTICATION_REQUIRED")


@pytest.mark.parametrize("role", [Role.PARTICIPANT, *STAFF_ROLES])
def test_an_active_account_with_no_restriction_reaches_every_route(role):
    client = _signed_in(_account(role))
    for url in [*PROTECTED_ROUTES.values(), *ALTERNATE_ROUTES.values()]:
        assert client.get(url).status_code in (200, 404, 503), url  # 404: the catch-all; 503: no broker


# --- Precedence (SD-25) -----------------------------------------------------------------------------------


@pytest.mark.parametrize("state", list(PENDING))
def test_the_security_state_is_enforced_before_the_account_state(state):
    client = _signed_in(_account(Role.PARTICIPANT, state=state, security=SecurityState.MUST_CHANGE_PASSWORD))
    _assert_refused(client.get("/probe/admin/config"), 403, "PASSWORD_CHANGE_REQUIRED")
    _assert_refused(client.get("/probe/auth-profile"), 403, "PASSWORD_CHANGE_REQUIRED")  # in 8, not in 6
    assert client.get("/probe/auth-me").status_code == 200  # in both allowlists


def test_a_suspended_account_with_a_restricted_security_state_loses_its_session_and_gets_that_code():
    account = _account(state=AccountState.SUSPENDED, security=SecurityState.FORCE_PASSWORD_RESET)
    client = _signed_in(account)
    _assert_refused(client.get("/probe/admin/config"), 403, "PASSWORD_CHANGE_REQUIRED")  # SD-25
    assert not AccountSession.objects.filter(account=account).exists()


def test_pending_password_setup_takes_precedence_over_every_account_state():
    for state in [*PENDING, AccountState.SUSPENDED]:
        role = Role.PARTICIPANT if state in PENDING else Role.ADMIN
        client = _signed_in(_account(role, state=state, security=SecurityState.PENDING_PASSWORD_SETUP))
        _assert_refused(client.get("/probe/auth-me"), 401, "PASSWORD_SETUP_PENDING")


# --- No alternate route in (exact names only) --------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14p", "FR-RBAC-14q", scope="infrastructure")
@pytest.mark.parametrize("security", RESTRICTED)
def test_an_allowlisted_view_cannot_be_reached_through_any_other_route(security):
    client = _signed_in(_account(security=security))
    assert client.get("/probe/auth-me").status_code == 200
    for label, url in ALTERNATE_ROUTES.items():
        _assert_refused(client.get(url), 403, "PASSWORD_CHANGE_REQUIRED", label)


# --- The URL walk over the real resolver (AT-ACC-49) --------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14q", "FR-RBAC-14o", "AT-ACC-49")
def test_AT_ACC_49_every_route_including_an_unannotated_one_is_blocked_by_default_for_a_restricted_account():
    # Walks every route of the resolver (the real URLconf plus the probes, among them an endpoint added with
    # no annotation and no name) with every method, as an account that must change its password.
    client = _signed_in(_account(security=SecurityState.MUST_CHANGE_PASSWORD))
    violations = gate_violations(
        GATE_URLS,
        client,
        allowed=SECURITY_STATE_ALLOWED_VIEWS,
        refusal_code="PASSWORD_CHANGE_REQUIRED",
        status=403,
    )
    assert violations == []


@pytest.mark.urls("tests.security.probe_urls")  # every real route, plus only the sign-in probe
def test_the_url_walk_covers_the_real_routes_on_their_own():
    account = _account(security=SecurityState.FORCE_PASSWORD_RESET)
    violations = gate_violations(
        "config.urls",
        lambda: _signed_in(account),  # a fresh session per request: the real logout route ends one
        allowed=SECURITY_STATE_ALLOWED_VIEWS,
        refusal_code="PASSWORD_CHANGE_REQUIRED",
        status=403,
    )
    assert violations == []


@pytest.mark.parametrize(("state", "code"), PENDING.items())
def test_the_url_walk_holds_for_every_restricted_account_state(state, code):
    # 4.1 deliberate change (TD-38, plan 10.2 amendment): `GET`/`HEAD /api/fest` are answered for pending
    # states (SD-103 O-1); every other method on it is still refused with the state's code.
    # 4.x deliberate change (OD-37 / ED-01, TD-38 pattern): the per-state extras (PENDING_OTP: verify and
    # resend; REJECTED: external signup) are allowed in addition to the SD-26 names, per state only.
    client = _signed_in(_account(Role.PARTICIPANT, state=state))
    violations = gate_violations(
        GATE_URLS,
        client,
        allowed=ACCOUNT_STATE_ALLOWED_VIEWS | ACCOUNT_STATE_EXTRA_VIEWS.get(state, frozenset()),
        refusal_code=code,
        status=403,
        open_reads=PUBLIC_CONTENT_VIEWS,
    )
    assert violations == []


@pytest.mark.urls("tests.security.violating_gate_urls")
def test_the_url_walk_fails_when_a_new_endpoint_breaks_the_policy():
    client = _signed_in(_account(security=SecurityState.MUST_CHANGE_PASSWORD))
    violations = gate_violations(
        "tests.security.violating_gate_urls",
        client,
        allowed=SECURITY_STATE_ALLOWED_VIEWS,
        refusal_code="PASSWORD_CHANGE_REQUIRED",
        status=403,
    )
    assert violations == ["allowlisted name 'auth-me' is used by 2 routes"]


# --- T3-C behaviour is preserved ---------------------------------------------------------------------------


def test_anonymous_callers_still_get_401_and_the_gate_ignores_them():
    _assert_refused(Client().get("/probe/admin/config"), 401, "AUTHENTICATION_REQUIRED")
    assert Client().get("/probe/public").status_code == 200  # public views stay public for anonymous callers


# --- AT-ACC-46 / 47 / 50 against the REAL routes (Task 14, committee ruling C-21) ---------------------------
#
# The probes above stand in for route classes; these tests call the routes that exist: the participant
# endpoint `PATCH /api/auth/profile`, the staff endpoint `POST /api/admin/permissions/grant` (SideQuest
# Manager and Event Coordinator), the admin endpoint `PATCH /api/admin/config` and the read-only
# account-scoped `GET /api/audit/mine`. Real sign-in, real cookies, CSRF enforced, the real URLconf. Each
# refusal also proves that nothing was written: no audit row, no grant, no setting, no account change.

REAL_URLS = "config.urls"
CONFIG_BODY = {"version": 1, "reason": "AT-ACC-47", "signups_per_ip": 77}


def _real_sign_in(person: Account) -> auth_api.Api:
    api = auth_api.Api()
    # A restricted account may sign in: the gate restricts what its session can reach (FR-RBAC-14n).
    assert api.login(person.email).status_code == 200
    return api


def _patch_json(api: auth_api.Api, url: str, body: dict):
    return api.client.patch(
        url, json.dumps(body), content_type="application/json", HTTP_X_CSRFTOKEN=api.token
    )


def _real_call(api: auth_api.Api, category: str, volunteer: Account):
    return {
        "participant": lambda: _patch_json(api, "/api/auth/profile", {"name": "Renamed Person"}),
        "staff": lambda: api.post(
            "/api/admin/permissions/grant",
            {"account_id": volunteer.pk, "permission": "PROCTOR", "reason": "Gate probe"},  # ED-C17: a reason
        ),
        "admin": lambda: _patch_json(api, "/api/admin/config", CONFIG_BODY),
        "read-only": lambda: api.get("/api/audit/mine"),
    }[category]()


def _written() -> tuple:
    """Everything the four real calls could write, for a before/after comparison."""
    from apps.access.models import PermissionGrant
    from apps.audit.models import AuditLog
    from apps.festival.models import PlatformSettings

    return (
        AuditLog.objects.count(),
        PermissionGrant.objects.count(),
        list(PlatformSettings.objects.values()),
        list(Account.objects.order_by("pk").values()),
    )


def _refused_and_nothing_written(api, category, volunteer, security):
    before = _written()
    response = _real_call(api, category, volunteer)
    _assert_refused(response, 403, "PASSWORD_CHANGE_REQUIRED", f"{category} / {security}")
    assert _written() == before, f"{category}: a refused request wrote something"


@pytest.mark.urls(REAL_URLS)
@pytest.mark.parametrize("security", RESTRICTED)
def test_AT_ACC_46_a_restricted_participant_calling_the_participant_endpoint_directly_is_refused(security):
    person = auth_api.account(security=security)  # a participant
    api = _real_sign_in(person)
    _refused_and_nothing_written(api, "participant", person, security)
    person.refresh_from_db()
    assert person.full_name == "Test Person"  # the profile was not edited
    # Control: without the restriction the same call reaches the view and edits the profile.
    Account.objects.filter(pk=person.pk).update(security_state=SecurityState.NONE)
    assert _real_call(api, "participant", person).status_code == 200
    person.refresh_from_db()
    assert person.full_name == "Renamed Person"


@pytest.mark.urls(REAL_URLS)
@pytest.mark.parametrize("security", RESTRICTED)
@pytest.mark.parametrize("role", [Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR])
def test_AT_ACC_47_a_restricted_account_calling_a_staff_an_admin_and_a_read_only_endpoint_is_refused(
    security, role
):
    # Whatever the role would otherwise allow, the gate refuses first: all three are PASSWORD_CHANGE_REQUIRED.
    volunteer = auth_api.account(role=Role.VOLUNTEER)
    person = auth_api.account(role=role, security=security)
    api = _real_sign_in(person)
    for category in ("staff", "admin", "read-only"):
        _refused_and_nothing_written(api, category, volunteer, security)
    # Control: lifted, each call reaches its own view (the verdict is the endpoint's, not the gate's).
    Account.objects.filter(pk=person.pk).update(security_state=SecurityState.NONE)
    assert _real_call(api, "read-only", volunteer).status_code == 200
    # Deliberate change, ED-C17 (SD-123): only an Admin grants Proctor; the SideQuest Manager and the Event
    # Coordinator now get the endpoint's 403 (was 201 and 400); the gate still let the request through.
    wanted = 201 if role == Role.ADMIN else 403
    assert _real_call(api, "staff", volunteer).status_code == wanted
    assert _real_call(api, "admin", volunteer).status_code == (200 if role == Role.ADMIN else 403)


@pytest.mark.urls(REAL_URLS)
@pytest.mark.parametrize("security", RESTRICTED)
def test_AT_ACC_50_ignoring_the_frontend_redirect_and_calling_the_api_directly_is_still_refused(security):
    # The client reads /api/auth/me (which tells the frontend to redirect), ignores it, and calls the API with
    # the session cookie it holds, as a script would, on every route class, with every unsafe method too.
    volunteer = auth_api.account(role=Role.VOLUNTEER)
    person = auth_api.account(role=Role.ADMIN, security=security)
    api = _real_sign_in(person)
    assert api.get("/api/auth/me").json()["account"]["security_state"] == security  # the redirect signal
    for category in ("participant", "staff", "admin", "read-only"):
        _refused_and_nothing_written(api, category, volunteer, security)
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for url in (
            "/api/admin/config",
            "/api/admin/permissions/grant",
            f"/api/admin/accounts/{volunteer.pk}/suspend",
        ):
            response = api.client.generic(
                method, url, "{}", content_type="application/json", HTTP_X_CSRFTOKEN=api.token
            )
            _assert_refused(response, 403, "PASSWORD_CHANGE_REQUIRED", f"{method} {url}")
    assert Account.objects.get(pk=volunteer.pk).state == AccountState.ACTIVE
    # The enforcement is the server's: only the password change lifts it, and then a new session is free.
    assert api.client.get("/api/auth/me").status_code == 200  # an allowlisted route still answers
