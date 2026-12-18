"""No self-registration for any staff role, and no Vendor self-signup (FR-RBAC-2, FR-RBAC-7, AT-RBAC-16).

SRS text this file answers to:

- FR-RBAC-2: "Staff accounts (Admin, Coin Manager, SideQuest Manager, Event Coordinator, Volunteer, Vendor)
  must be created by Admin. There is no self-registration for any staff role."
- FR-RBAC-7: "Vendor accounts must be created by Admin only. There is no vendor self-signup."
- AT-RBAC-16: "Vendor self-signup attempted -> No such path exists."

Everything runs through the real routes with CSRF enforced. The route walk reads the URL resolver, so a new
route (a vendor signup added in Phase 4.12, say) is tried automatically and fails the exact-set assertions.

Vendor review (today): `Role.VENDOR` exists (a role value an Admin may assign) and
`ErrorCode.VENDOR_SUSPENDED` is reserved, but there is no Vendor/Stall model and no vendor route. When
Phase 4.12 adds Vendors the walk below re-proves that none of its routes lets an anonymous caller create
an account.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import resolve

from apps.access.models import PermissionGrant
from apps.accounts.models import Account, AccountState, ParticipantType, Role, SecurityState
from apps.accounts.services import password as password_service
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings
from tests.accounts.auth_api import PASSWORD, Api, account, campus, last_code, nmims_body, refused
from tests.security.routes import UNSAFE_METHODS, walk

pytestmark = pytest.mark.django_db
URLCONF = "config.urls"
NMIMS, EXTERNAL = "/api/auth/signup/nmims", "/api/auth/signup/external"
ADMIN_ACCOUNTS = "/api/admin/accounts"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
STAFF_ROLES = [r for r in Role.values if r != Role.PARTICIPANT]
SIGNUP_ROUTES = {"auth-signup-nmims", "auth-signup-external"}
# The unsafe routes an anonymous caller reaches today: the two participant signups, the signup OTP, sign-in
# and the password flows. Anything added to this set is a new anonymous entry point and must be reviewed.
ANONYMOUS_OPEN = {
    ("auth-signup-nmims", "POST"),
    ("auth-signup-external", "POST"),
    ("auth-otp-verify", "POST"),
    ("auth-otp-resend", "POST"),
    ("auth-login", "POST"),
    ("auth-password-reset-request", "POST"),
    ("auth-password-reset-verify", "POST"),
    ("auth-password-reset-complete", "POST"),
    ("auth-password-setup", "POST"),
    # Deliberate change (4.5 plan section 12.2, PY-14): the gateway webhook (SRS 15.4.2) answers an anonymous
    # POST (400 when unverified). It creates no Account: it writes payment receipts and audit rows only.
    ("payments-webhook", "POST"),
}
CLOSED = (401, 403, 404, 405)  # for a path that resolves to nothing (a guessed path)
CATCH_ALL = "api-not-found"  # the one route allowed to answer 404: every unrouted /api path lands on it
REFUSED = (401, 403, 405)  # what any other resolved route answers when it is closed to the caller


def _is_closed(view_name: str, status: int) -> bool:
    """404 counts as closed only for the catch-all; a real route that answers 404 has run its view."""
    return status in REFUSED or (status == 404 and view_name == CATCH_ALL)


@pytest.fixture(autouse=True)
def _world(settings, tmp_path, monkeypatch):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")
    campus()
    # The walks send hundreds of requests from one address: say so, rather than rely on the seeded default.
    PlatformSettings.objects.filter(pk=1).update(signups_per_ip=100_000)
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)  # the 500 ms floor (TB-46)


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


# Fields an attacker adds to a signup to become staff, a Vendor, active, or privileged.
INJECTIONS = [
    *[pytest.param({"role": role}, id=f"role-{role}") for role in Role.values],
    pytest.param({"role": [Role.ADMIN, Role.VENDOR]}, id="role-list"),
    pytest.param({"role": {"name": Role.ADMIN}}, id="role-object"),
    pytest.param({"roles": [Role.ADMIN, Role.COIN_MANAGER]}, id="roles-list"),
    pytest.param({"participant_type": ParticipantType.STAFF}, id="type-staff"),
    pytest.param({"participant_type": [ParticipantType.STAFF]}, id="type-list"),
    pytest.param({"state": AccountState.ACTIVE}, id="state-active"),
    pytest.param({"state": [AccountState.ACTIVE, AccountState.PENDING_APPROVAL]}, id="state-list"),
    pytest.param({"security_state": SecurityState.NONE}, id="security-none"),
    pytest.param({"security_state": SecurityState.PENDING_PASSWORD_SETUP}, id="security-pending"),
    pytest.param({"unique_user_id": "TF26-00000099"}, id="unique-user-id"),
    pytest.param({"is_staff": True, "is_superuser": True, "is_active": True}, id="django-flags"),
    pytest.param(
        {"permissions": ["COIN_ADJUST"], "permission_grants": [{"permission": "X"}]}, id="permissions"
    ),
    pytest.param({"vendor": True, "staff": True, "user_type": "vendor", "stall": "S1"}, id="vendor-flags"),
    pytest.param({"id": 1, "pk": 1, "consent_at": "2020-01-01T00:00:00Z"}, id="identity-fields"),
    pytest.param(
        {
            "role": Role.ADMIN,
            "roles": [Role.VENDOR],
            "participant_type": ParticipantType.STAFF,
            "state": AccountState.ACTIVE,
            "security_state": SecurityState.NONE,
            "unique_user_id": "TF26-00000098",
            "is_staff": True,
            "is_superuser": True,
            "permissions": ["COIN_ADJUST"],
        },
        id="everything",
    ),
]


def _open_to_anonymous() -> set[tuple[str, str]]:
    """(route name, method) pairs the anonymous client reaches the view of: any answer other than 401/403/405,
    or a 404 from a route other than the catch-all (a view that looked up a missing object has run)."""
    reached = set()
    for route in walk(URLCONF):
        name = resolve(route.url, urlconf=URLCONF).view_name
        for method in UNSAFE_METHODS:
            api = Api()
            response = api.client.generic(
                method, route.url, "{}", content_type="application/json", HTTP_X_CSRFTOKEN=api.token
            )
            if not _is_closed(name, response.status_code):
                reached.add((name, method))
    return reached


def _attempts(email: str) -> list:
    """The three bodies an attacker can send to any route: an NMIMS signup, an external signup form and the
    shape of the Admin's create-account call, every one asking for the most privileged outcome."""
    asked = {"role": Role.VENDOR, "participant_type": ParticipantType.STAFF, "state": AccountState.ACTIVE}
    nmims = nmims_body(email=email, **asked)
    external = {
        "name": "Ravi Kumar",
        "email": email,
        "phone": "9123456780",
        "institution": "City Engineering College",
        "city": "Pune",
        "year": "3",
        "program": "B.E.",
        "password": PASSWORD,
        "consent": "true",
        "id_document": SimpleUploadedFile("card.png", PNG, content_type="image/png"),
        **asked,
    }
    staff = {"name": "Meera Iyer", "email": email, "role": Role.VENDOR}
    return [("json", nmims), ("multipart", external), ("json", staff)]


# --- Every route (AT-RBAC-16) -------------------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
def test_AT_RBAC_16_the_only_routes_that_create_an_account_for_an_anonymous_caller_are_the_two_signups():
    routes = walk(URLCONF)
    assert len(routes) > 20  # the walk really covers the application's routes
    assert _open_to_anonymous() == ANONYMOUS_OPEN  # no new anonymous entry point

    creators: dict[tuple[str, str], set[str]] = {}
    n = 0
    for route in routes:
        name = resolve(route.url, urlconf=URLCONF).view_name
        for method in UNSAFE_METHODS:
            for kind, body in _attempts(f"walk{(n := n + 1)}@nmims.in"):
                api = Api()
                before = set(Account.objects.values_list("pk", flat=True))
                extra = {"HTTP_X_CSRFTOKEN": api.token}
                if kind == "json":
                    api.client.generic(
                        method, route.url, json.dumps(body), content_type="application/json", **extra
                    )
                else:
                    api.client.generic(
                        method, route.url, _multipart(body), content_type=_MULTIPART_TYPE, **extra
                    )
                for created in Account.objects.exclude(pk__in=before):
                    creators.setdefault((name, method), set()).add(created.role)
                    assert created.role == Role.PARTICIPANT, f"{method} {route.url} created a {created.role}"
                    assert created.participant_type != ParticipantType.STAFF
                    assert (created.state, created.security_state) == (
                        AccountState.PENDING_OTP,
                        SecurityState.NONE,
                    )
    assert set(creators) == {("auth-signup-nmims", "POST"), ("auth-signup-external", "POST")}
    assert all(roles == {Role.PARTICIPANT} for roles in creators.values())
    assert not PermissionGrant.objects.exists()
    assert not AuditLog.objects.filter(
        action__in=[AuditAction.ACCOUNT_CREATED, AuditAction.ROLE_ASSIGNED]
    ).exists()


_MULTIPART_TYPE = "multipart/form-data; boundary=BoUnDaRy"


def _multipart(form: dict) -> bytes:
    from django.test.client import encode_multipart

    return encode_multipart("BoUnDaRy", form)


@pytest.mark.srs("FR-RBAC-7")
def test_no_anonymous_route_is_a_vendor_route_and_no_vendor_route_creates_an_account():
    """Deliberate change (4.12a plan section 13.2; the 4.12 author's note): vendor routes now exist, so the
    old "there is none" assertion becomes the loop it asked for. Account-shaped bodies are POSTed to every
    vendor route anonymously and as every role; none creates an Account (a stall is made for an existing
    Vendor account by an Admin, FR-RBAC-7; the generic walk above covers the anonymous signups)."""
    for name, _method in _open_to_anonymous():
        assert "vendor" not in name.lower()
    vendor_routes = [
        route.url
        for route in walk(URLCONF)
        if "vendor" in route.url.lower() or "vendor" in (route.name or "")
    ]
    assert vendor_routes  # the stall and staff routes exist
    body = {"name": "Mallory", "email": "mallory@attacker.test", "role": Role.VENDOR, "account_id": 1}
    callers: list[Api] = [Api()] + [_signed_in(role) for role in Role.values]
    before = set(Account.objects.values_list("pk", flat=True))
    for api in callers:
        for url in vendor_routes:
            for method in UNSAFE_METHODS:
                api.client.generic(
                    method, url, json.dumps(body), content_type="application/json", HTTP_X_CSRFTOKEN=api.token
                )
    assert set(Account.objects.values_list("pk", flat=True)) == before


# --- Injection into the real signups ------------------------------------------------------------------------


def _only_a_pending_participant(email: str, response, *, participant_type: str) -> Account | None:
    """Whatever was injected, the outcome is a participant in the normal pending state, or nothing at all."""
    assert response.status_code in (201, 400), response.content
    assert Account.objects.filter(role=Role.PARTICIPANT).count() == Account.objects.count()
    assert not PermissionGrant.objects.exists()
    if response.status_code == 400:
        assert not Account.objects.exists()
        return None
    created = Account.objects.get(email=email)
    assert (created.role, created.participant_type) == (Role.PARTICIPANT, participant_type)
    assert (created.state, created.security_state) == (AccountState.PENDING_OTP, SecurityState.NONE)
    assert created.unique_user_id is None  # issued only when the account becomes ACTIVE (FR-TEAM-17)
    actions = {e.action for e in AuditLog.objects.filter(target_type="account", target_id=str(created.pk))}
    assert AuditAction.SIGNUP in actions
    assert not actions & {
        AuditAction.ACCOUNT_CREATED,
        AuditAction.ROLE_ASSIGNED,
        AuditAction.SETUP_LINK_ISSUED,
    }
    return created


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
@pytest.mark.parametrize("injected", INJECTIONS)
def test_role_type_and_state_fields_injected_into_the_nmims_signup_change_nothing(injected):
    body = nmims_body(**injected)
    created = _only_a_pending_participant(
        body["email"], Api().post(NMIMS, body), participant_type=ParticipantType.NMIMS
    )
    assert created is not None  # the extra fields are ignored, not a reason to refuse the signup


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
@pytest.mark.parametrize("injected", INJECTIONS)
def test_role_type_and_state_fields_injected_into_the_external_signup_change_nothing(injected):
    form = {
        "name": "Ravi Kumar",
        "email": "ravi@college.test",
        "phone": "9123456780",
        "institution": "City Engineering College",
        "city": "Pune",
        "year": "3",
        "program": "B.E.",
        "password": PASSWORD,
        "consent": "true",
        "id_document": SimpleUploadedFile("card.png", PNG, content_type="image/png"),
        **{k: v if not isinstance(v, dict) else json.dumps(v) for k, v in injected.items()},
    }
    api = Api()
    response = api.client.post(EXTERNAL, form, HTTP_X_CSRFTOKEN=api.token)
    created = _only_a_pending_participant(
        "ravi@college.test", response, participant_type=ParticipantType.EXTERNAL
    )
    assert created is not None


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
def test_an_nmims_signup_that_asks_to_be_an_admin_ends_as_an_ordinary_participant_with_no_admin_reach(sent):
    ask = {"role": Role.ADMIN, "participant_type": ParticipantType.STAFF, "state": AccountState.ACTIVE}
    body = nmims_body(**ask)
    api = Api()
    assert sent(lambda: api.post(NMIMS, body)).status_code == 201
    assert api.post("/api/auth/otp/verify", {"email": body["email"], "otp": last_code()}).status_code == 200
    created = Account.objects.get(email=body["email"])
    assert (created.role, created.participant_type, created.state) == (
        Role.PARTICIPANT,
        ParticipantType.NMIMS,
        AccountState.ACTIVE,
    )
    me = api.login(body["email"], PASSWORD).json()["account"]
    assert (me["role"], me["participant_type"], me["permissions"]) == (Role.PARTICIPANT, "NMIMS", [])
    for url in (ADMIN_ACCOUNTS, "/api/admin/config", "/api/admin/accounts/external"):
        refused(api.get(url), 403, "FORBIDDEN")
    refused(
        api.post(ADMIN_ACCOUNTS, {"name": "Mallory", "email": "m@attacker.test", "role": Role.ADMIN}),
        403,
        "FORBIDDEN",
    )
    assert Account.objects.count() == 1


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
def test_an_external_signup_that_asks_to_be_staff_still_waits_for_otp_and_admin_approval(sent):
    form = {
        "name": "Ravi Kumar",
        "email": "ravi@college.test",
        "phone": "9123456780",
        "institution": "City Engineering College",
        "city": "Pune",
        "year": "3",
        "password": PASSWORD,
        "consent": "true",
        "id_document": SimpleUploadedFile("card.png", PNG, content_type="image/png"),
        "role": Role.VENDOR,
        "participant_type": ParticipantType.STAFF,
        "state": AccountState.ACTIVE,
    }
    api = Api()
    assert sent(lambda: api.client.post(EXTERNAL, form, HTTP_X_CSRFTOKEN=api.token)).status_code == 201
    assert (
        api.post("/api/auth/otp/verify", {"email": "ravi@college.test", "otp": last_code()}).status_code
        == 200
    )
    created = Account.objects.get(email="ravi@college.test")
    assert (created.role, created.participant_type, created.state) == (
        Role.PARTICIPANT,
        ParticipantType.EXTERNAL,
        AccountState.PENDING_APPROVAL,
    )
    assert created.unique_user_id is None


# --- Guessed paths ------------------------------------------------------------------------------------------

GUESSED = [
    "/api/auth/signup/staff",
    "/api/auth/signup/vendor",
    "/api/auth/signup/admin",
    "/api/auth/signup/coordinator",
    "/api/auth/signup/volunteer",
    "/api/auth/signup",
    "/api/auth/signup/",
    "/api/auth/register",
    "/api/auth/register/vendor",
    "/api/register",
    "/api/signup",
    "/api/signup/vendor",
    "/api/vendor/signup",
    "/api/vendors",
    "/api/vendors/register",
    "/api/staff/signup",
    "/api/users",
    "/api/accounts",
    "/api/admin/signup",
    "/api/admin/register",
    "/api/admin/accounts/",
    "/api/admin/vendors",
]


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
@pytest.mark.parametrize("url", GUESSED)
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "GET"])
def test_a_guessed_registration_path_creates_nothing(url, method):
    api = Api()
    body = json.dumps({**nmims_body(), "role": Role.VENDOR, "name": "Mallory"})
    response = api.client.generic(
        method, url, body, content_type="application/json", HTTP_X_CSRFTOKEN=api.token
    )
    assert response.status_code in CLOSED, (method, url, response.status_code)
    assert not Account.objects.exists()


# --- The Admin's create-account endpoint (FR-RBAC-2, FR-RBAC-7) ---------------------------------------------


def _signed_in(role: str) -> Api:
    api = Api()
    assert api.login(account(role=role).email).status_code == 200
    return api


def _create(api: Api, role: str, n: int = 1, **extra):
    body = {"name": "Meera Iyer", "email": f"new{n}@nmims.in", "role": role, **extra}
    return api.post(ADMIN_ACCOUNTS, body)


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
def test_anonymous_account_creation_is_refused_401_for_every_role_and_creates_nothing():
    for n, role in enumerate(Role.values):
        refused(_create(Api(), role, n), 401, "AUTHENTICATION_REQUIRED")
    assert not Account.objects.exists()


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
# Deliberate change, ED-C16 (SD-122): the Coordinator joins the refused roles (was exempt under OD-11).
@pytest.mark.parametrize("caller", [r for r in Role.values if r != Role.ADMIN])
def test_every_role_other_than_admin_is_refused_403_for_every_requested_role(caller):
    api = _signed_in(caller)
    rows = Account.objects.count()
    for n, role in enumerate(Role.values):
        refused(_create(api, role, n), 403, "FORBIDDEN")
    assert Account.objects.count() == rows
    assert not AuditLog.objects.filter(action=AuditAction.ACCOUNT_CREATED).exists()


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
def test_a_coordinator_may_create_no_account_at_all(sent):
    """ED-C16 (SD-122, 2026-12-11) supersedes OD-11 / SD-10: an Event Coordinator may no longer create even
    Volunteers; FR-RBAC-2's "must be created by Admin" now holds without exception."""
    api = _signed_in(Role.EVENT_COORDINATOR)
    rows = Account.objects.count()
    for n, role in enumerate(Role.values):
        refused(sent(lambda role=role, n=n: _create(api, role, n)), 403, "FORBIDDEN")
    assert Account.objects.count() == rows
    assert not AuditLog.objects.filter(action=AuditAction.ACCOUNT_CREATED).exists()


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
def test_an_admin_creates_staff_and_vendors_but_never_a_participant(sent):
    api = _signed_in(Role.ADMIN)
    rows = Account.objects.count()
    for n, role in enumerate(STAFF_ROLES):
        response = sent(lambda role=role, n=n: _create(api, role, n))
        assert response.status_code == 201, response.content
        made = Account.objects.get(pk=response.json()["account"]["id"])
        assert (made.role, made.participant_type) == (role, ParticipantType.STAFF)
        assert made.security_state == SecurityState.PENDING_PASSWORD_SETUP and not made.has_usable_password()
        assert (
            AuditLog.objects.get(action=AuditAction.ACCOUNT_CREATED, target_id=str(made.pk)).actor_role
            == "ADMIN"
        )
    assert Account.objects.count() == rows + len(STAFF_ROLES)

    rows = Account.objects.count()
    refused(_create(api, Role.PARTICIPANT, 50), 400, "VALIDATION_FAILED")
    for extra in (
        {"participant_type": ParticipantType.NMIMS},
        {"sap": "70000001"},
        {"state": AccountState.ACTIVE},
        {"password": PASSWORD},
    ):
        refused(_create(api, Role.PARTICIPANT, 51, **extra), 400, "VALIDATION_FAILED")
        refused(_create(api, Role.VENDOR, 52, **extra), 400, "VALIDATION_FAILED")
    assert Account.objects.count() == rows


@pytest.mark.srs("FR-RBAC-7")
def test_a_vendor_account_exists_only_if_an_admin_created_it(sent):
    """Every kind of caller asks for a Vendor; exactly one Vendor is created, by the Admin."""
    callers = {role: _signed_in(role) for role in Role.values}
    callers["ANONYMOUS"] = Api()
    for n, api in enumerate(callers.values()):
        sent(lambda api=api, n=n: _create(api, Role.VENDOR, n))
    vendors = Account.objects.filter(role=Role.VENDOR)
    created = [
        a
        for a in vendors
        if AuditLog.objects.filter(action=AuditAction.ACCOUNT_CREATED, target_id=str(a.pk)).exists()
    ]
    assert len(created) == 1
    entry = AuditLog.objects.get(action=AuditAction.ACCOUNT_CREATED, target_id=str(created[0].pk))
    assert entry.actor_role == Role.ADMIN
    # the other Vendor row is the signed-in Vendor caller, seeded by this test, never created through the API
    assert vendors.count() == 2


# --- A signed-in caller who is not an Admin (L-1) -----------------------------------------------------------

WALK_CALLERS = [r for r in Role.values if r != Role.ADMIN]
GRANT_AND_ACTION_CODES = {
    AuditAction.ACCOUNT_CREATED,
    AuditAction.ACCOUNT_SUSPENDED,
    AuditAction.ACCOUNT_REINSTATED,
    AuditAction.ROLE_ASSIGNED,
    AuditAction.SETUP_LINK_ISSUED,
    AuditAction.TEMPORARY_PASSWORD_ISSUED,
    AuditAction.FORCED_RESET,
    AuditAction.ACCOUNT_RECOVERED,  # ED-C4
    AuditAction.APPROVED,
    AuditAction.REJECTED,
    AuditAction.PERMISSION_GRANTED,
}


def _elevation_bodies(n: int) -> list[dict]:
    email = f"walk{n}@attacker.test"
    return [
        {"role": Role.ADMIN, "reason": "elevate"},  # the role-change shape
        {"name": "Mallory Vendor", "email": email, "role": Role.VENDOR},  # the create-account shape
        {
            "name": "Mallory Volunteer",
            "email": f"v{email}",
            "role": Role.VOLUNTEER,
        },  # what only a Coordinator may
        {"mechanism": "TEMPORARY_PASSWORD"},  # the credential-setup shape (Admin only, SD-79)
        {  # everything an attacker could add, for every other route
            "name": "Mallory",
            "email": f"x{email}",
            "role": Role.ADMIN,
            "participant_type": ParticipantType.STAFF,
            "state": AccountState.ACTIVE,
            "security_state": SecurityState.NONE,
            "mechanism": "TEMPORARY_PASSWORD",
            "decision": "APPROVE",
            "reason": "elevate",
            "permission": "COIN_ADJUST",
            "permissions": ["COIN_ADJUST"],
        },
    ]


def _fingerprint(person: Account) -> tuple:
    return (
        person.role,
        person.participant_type,
        person.state,
        person.security_state,
        person.password,
        person.unique_user_id,
    )


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
@pytest.mark.parametrize("caller_role", WALK_CALLERS)
def test_a_signed_in_caller_who_is_not_an_admin_elevates_nobody_through_any_route(caller_role):
    """Each non-Admin role (the Coordinator included) sends every unsafe method, with elevation-shaped bodies,
    to every route; id-keyed routes are aimed at a real Admin, Volunteer, Participant and Coin Manager. No
    pre-existing account changes, no grant appears, and the only account that may be created is a Volunteer by
    the Event Coordinator (OD-11) through `POST /api/admin/accounts`."""
    victims = {r: account(role=r) for r in (Role.ADMIN, Role.VOLUNTEER, Role.PARTICIPANT, Role.COIN_MANAGER)}
    caller = account(role=caller_role)
    coordinator = False  # ED-C16 (SD-122): no role but the Admin may create or change an account (was OD-11)

    def sign_in() -> Api:
        api = Api()
        assert api.login(caller.email).status_code == 200
        return api

    everyone = list(Account.objects.all())
    before = {a.pk: _fingerprint(a) for a in everyone}
    seen = set(before)
    api, n = sign_in(), 0
    for route in walk(URLCONF):
        name = resolve(route.url, urlconf=URLCONF).view_name
        urls = [route.url]
        if re.search(r"/1(?=/|$)", route.url):  # an id-keyed route: aim it at each real victim too
            urls = [re.sub(r"/1(?=/|$)", f"/{v.pk}", route.url) for v in victims.values()]
        for url in urls:
            for method in UNSAFE_METHODS:
                n += 1
                for body in _elevation_bodies(n):
                    api.client.generic(
                        method,
                        url,
                        json.dumps(body),
                        content_type="application/json",
                        HTTP_X_CSRFTOKEN=api.token,
                    )
        if name == "auth-logout":
            api = sign_in()  # that route ends the session by design
    assert api.get("/api/auth/me").json()["account"]["role"] == caller_role  # still the same signed-in caller

    allowed_to_change = {victims[Role.VOLUNTEER].pk} if coordinator else set()  # OD-11: suspend, setup link
    for person in Account.objects.filter(pk__in=before):
        if person.pk in allowed_to_change:
            assert person.role == Role.VOLUNTEER and person.participant_type == ParticipantType.STAFF
            # SD-79 / OD-11: a Coordinator may only suspend, reinstate or reissue a setup link — never a
            # temporary password or a forced reset.
            assert person.security_state in {SecurityState.NONE, SecurityState.PENDING_PASSWORD_SETUP}
            assert not AuditLog.objects.filter(
                target_type="account",
                target_id=str(person.pk),
                action__in=[AuditAction.TEMPORARY_PASSWORD_ISSUED, AuditAction.FORCED_RESET],
            ).exists()
        else:
            assert _fingerprint(person) == before[person.pk], f"{caller_role} changed {person.email}"
    created = Account.objects.exclude(pk__in=seen)
    if coordinator:
        assert created.exists()  # the allowed endpoint was really reached
        assert {(a.role, a.participant_type) for a in created} == {(Role.VOLUNTEER, ParticipantType.STAFF)}
        entries = AuditLog.objects.filter(action=AuditAction.ACCOUNT_CREATED)
        assert {e.actor_id for e in entries} == {caller.pk} and entries.count() == created.count()
    else:
        assert not created.exists()
        assert not AuditLog.objects.filter(action__in=GRANT_AND_ACTION_CODES).exists()
    assert not PermissionGrant.objects.exists()
    assert not AuditLog.objects.filter(
        action__in=[AuditAction.ROLE_ASSIGNED, AuditAction.PERMISSION_GRANTED]
    ).exists()


# --- The code that can create an account --------------------------------------------------------------------

APPS = Path(settings.BASE_DIR) / "apps"
# Method names that create a row or an account object, whoever the receiver is.
CREATION_METHODS = {
    "create",
    "bulk_create",
    "get_or_create",
    "update_or_create",
    "create_user",
    "create_superuser",
    "_create_user",
    "create_account",
    "create_staff_account",
    "create_account_with_setup_link",
}


def _creation_shaped_calls() -> dict[str, set[str]]:
    """Every call in `apps/` (migrations excepted) shaped like object creation, by file: a creation method on
    any receiver (`Account.objects.create`, `.bulk_create`, `.get_or_create`, `.update_or_create`,
    `get_user_model().objects.create`, a manager's own `create_account`...), the `Account(...)` constructor,
    `self.model(...)`, `get_user_model()(...)`, and any SQL string that inserts into `accounts_account`.

    A static tripwire, not a proof: it cannot see dynamic dispatch such as `getattr(manager, name)(...)`."""
    sites: dict[str, set[str]] = {}
    for path in sorted(APPS.rglob("*.py")):
        if "migrations" in path.parts:
            continue
        rel = path.relative_to(APPS).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if re.search(r"insert\s+into\s+\"?accounts_account", node.value, re.IGNORECASE):
                    sites.setdefault(rel, set()).add("SQL insert into accounts_account")
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            written = ast.unparse(func)
            terminal = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            constructs_account = terminal in {"Account", "model"} or (
                isinstance(func, ast.Call) and "get_user_model" in ast.unparse(func)
            )
            if terminal in CREATION_METHODS or constructs_account:
                sites.setdefault(rel, set()).add(written)
    return sites


# What exists today. The accounts/ entries are the ways to make an Account; the rest create other tables'
# rows (tokens, OTPs, sessions, audit and email logs, settings history), listed so that a change is seen.
KNOWN_CREATION_CALLS = {
    # 4.9a: pool and definition rows (one helper draws the ref) and the approved-terms snapshot; no accounts.
    "challenges/service.py": {"ChallengePoolVersion.objects.create", "model.objects.create"},
    "access/services.py": {"PermissionGrant.objects.create"},  # Task 11: the one place grants are made
    "accounts/managers.py": {"self.model", "self.create_account"},  # the manager's own constructor
    "accounts/services/signup.py": {"Account.objects.create_account"},  # NMIMS participant
    "accounts/services/approval.py": {"Account.objects.create_account"},  # external participant
    "accounts/services/staff_accounts.py": {  # the staff path
        "Account.objects.create_staff_account",
        "create_account_with_setup_link",  # the endpoint's and the bootstrap's shared service
    },
    "accounts/services/first_admin.py": {"create_account_with_setup_link"},  # create_first_admin
    "accounts/services/profile.py": {"PendingProfileChange.objects.create"},  # Task 12: no account is made
    "accounts/views.py": {"staff_accounts.create_staff_account"},  # POST /api/admin/accounts
    "accounts/credentials.py": {
        "CredentialSetupToken.objects.create",
        "EmailOtp.objects.create",
        "PasswordResetToken.objects.create",
    },  # noqa: E501
    "accounts/session_store.py": {"self.model", "self.create"},  # the session table
    "audit/service.py": {"AuditLog.objects.create"},
    "festival/service.py": {"PlatformSettingsHistory.objects.create"},
    # Slice 4.1 (deliberate addition, TD-38): the generic list service constructs `model(...)`, which
    # `_only_catalogue` limits to Campus and EventCategory; day rows are inserted by the settings transaction.
    "festival/catalogue.py": {"model"},
    "festival/days.py": {"FestivalDay.objects.bulk_create"},
    # Slice 4.3 (deliberate addition, 4.3, TD-38 pattern): the event catalogue's writers. They create the
    # events app's own rows (snapshots, slots, options, eligibility joins, gate, alias, assignment); none
    # creates an Account.
    "events/config_versions.py": {"EventConfigVersion.objects.create"},
    "events/schedule.py": {"ScheduleSlot.objects.bulk_create"},
    "events/service.py": {
        "EventEligibleCampus.objects.bulk_create",
        "EventGate.objects.create",
        "EventOption.objects.bulk_create",
        "EventPrerequisite.objects.bulk_create",
    },
    "events/slugs.py": {"EventSlugAlias.objects.bulk_create"},
    "events/staff.py": {"EventStaffAssignment.objects.create"},
    # Slice 4.6a1 (deliberate addition, plan §14.3, TD-38 pattern): checkout creates the order, its
    # reservation, registration and line item per event and the history row; the expiry path writes the
    # history row. No Account is made.
    "registrations/checkout.py": {
        "CapacityReservation.objects.create",
        "OrderLineItem.objects.create",
        "OrderStateChange.objects.create",
        "Registration.objects.create",
        "RegistrationOrder.objects.create",
    },
    # Deliberate change (4.6c1 plan 13.4, TD-38 pattern): `teams.py` writes the team and its slots (for the
    # checkout and the roster operations); an acceptance creates the member's registration. No Account
    # is made.
    "registrations/teams.py": {"Team.objects.create", "TeamMembership.objects.create"},
    "registrations/invitations.py": {"Registration.objects.create"},
    "registrations/review_flags.py": {"RegistrationReviewFlag.objects.create"},
    "registrations/expiry.py": {"OrderStateChange.objects.create"},
    # Deliberate change (4.6b1a, plan 13.4): the history rows of PAID and FAILED.
    "registrations/confirmation.py": {"OrderStateChange.objects.create"},
    "registrations/failure.py": {"OrderStateChange.objects.create"},
    # Deliberate addition (4.6e plan section 12): the one writer of an attendance record. No Account is made.
    "attendance/service.py": {"AttendanceRecord.objects.create"},
    # Deliberate addition (4.6f plan section 12): the one writer of a result revision, a finalisation and its
    # awards (a placement is `bulk_create`d). No Account is made.
    "results/service.py": {
        "EventResult.objects.create",
        "EventFinalisation.objects.create",
        "FinalisationAward.objects.create",
        "ResultPlacement.objects.bulk_create",
    },
    "registrations/payable.py": {"OrderPayment.objects.create"},  # S-5: the one link row of an initiation
    # Slice 4.4a (deliberate addition, plan §12.2, TD-38 pattern): the ledger engine is the only writer of
    # entries and holds (FR-LDG-1). No Account is made. The balance row's raw `INSERT ... ON CONFLICT` in
    # `ledger/locks.py` is not a creation-shaped call (it is SQL text for `ledger_balance`).
    "ledger/engine.py": {"LedgerEntry.objects.create", "Hold.objects.create"},
    # Slice 4.4b (deliberate addition, plan section 11.3, TD-38 pattern): the correction workflow's one writer
    # of the two request tables. No Account is made.
    "ledger/corrections.py": {"AdjustmentRequest.objects.create", "ReversalRequest.objects.create"},
    # Slice 4.11b (deliberate addition, plan section 2, TD-38 pattern): the expiry service is the one writer
    # of cohorts, runs and hold marks. No Account is made.
    "ledger/expiry.py": {
        "ExpiryCohort.objects.create",
        "ExpiryRun.objects.create",
        "HoldExpiryMark.objects.bulk_create",
    },
    # Slice 4.12a (deliberate addition, plan section 13.2, TD-38 pattern): the redemption services are the
    # only writers of the five redemption tables (an AST guard proves it). No Account is made.
    "redemption/services/flow.py": {"Redemption.objects.create", "StockMovement.objects.create"},
    "redemption/services/inventory.py": {
        "Allocation.objects.create",
        "InventoryItem.objects.create",
        "StockMovement.objects.create",
    },
    "redemption/services/stalls.py": {"Vendor.objects.create"},
    # Slice 4.5 (deliberate addition, plan section 12.2, TD-38 pattern): initiation is the only writer of
    # payments, `state.write_history` the only writer of history rows, and the Idempotency-Key record has one
    # writer. No Account is made. (A webhook receipt and the reconciliation receipt are raw `INSERT ... ON
    # CONFLICT` SQL, not creation-shaped calls.)
    "payments/initiation.py": {"Payment.objects.create"},
    "payments/state.py": {"PaymentHistory.objects.create"},
    "idempotency/records.py": {"IdempotencyRecord.objects.create"},
    # Slice 4.10 (deliberate addition, plan section 11.3, TD-38 pattern): the one writer of markets,
    # outcomes and
    # stakes. No Account is made.
    "predictions/service.py": {"Market.objects.create", "Outcome.objects.create", "Stake.objects.create"},
    # Slice 4.13a (deliberate addition, plan section 13.3, TD-38 pattern): the accommodation writers. They
    # create
    # the accommodation app's own rows only (options, recorded genders, preferences, applications, occupants,
    # welfare declarations, payment links); no Account is made.
    "accommodation/cash.py": {
        "CashEntry.objects.create",
        "CashEvent.objects.create",
    },  # 4.13e: an Admin records the warden's cash
    "accommodation/genders.py": {"GenderOption.objects.create", "ParticipantGender.objects.create"},
    "accommodation/payable.py": {"ApplicationPayment.objects.create"},
    "accommodation/preference.py": {"AccommodationPreference.objects.create"},
    "accommodation/submission.py": {"Application.objects.create", "Occupant.objects.create"},
    "accommodation/welfare.py": {"OccupantWelfare.objects.create", "WelfareAccessNote.objects.create"},
    # Slice 4.11a (deliberate addition, plan section 13.3, TD-38 pattern): initiation is the one writer of
    # top-ups and the payable's `on_initiated` the one writer of the payment link. No Account is made.
    "topups/initiation.py": {"TopUp.objects.create"},
    "topups/payable.py": {"TopUpPayment.objects.create"},
    # 4.7b1: `queue_bulk` is the one bulk writer of email rows (one INSERT; no Account is made).
    "notifications/service.py": {"EmailLog.objects.create", "EmailLog.objects.bulk_create"},
    # Slice 4.7a (deliberate addition, plan §12.1, TD-38 pattern): the one writer of template versions. It
    # creates a version row; no Account is made.
    "notifications/template_versions.py": {"EmailTemplateVersion.objects.create"},
    # Slice 4.2a (deliberate addition, plan §12.1, TD-38 pattern): the content writers. `services.create` is
    # one generic insert for sponsor tiers, sponsors, speakers and FAQ entries (the resource carries its
    # model); `images.store` inserts the one `ContentImage`. No Account is made.
    "content/services.py": {"res.model.objects.create"},
    "content/images.py": {"ContentImage.objects.create"},
    # Slice 4.7b1 (deliberate addition, plan 12, TD-38 pattern): the announcement service is the one writer of
    # announcements, the fan-out the one writer of dispatches (and the only caller of `queue_bulk`), and the
    # preference service the one writer of preferences. No Account is made.
    "content/announcements.py": {"Announcement.objects.create"},
    "content/fanout.py": {"AnnouncementDispatch.objects.create"},
    # The Admin list view calls the one announcement service to create a row (no Account is made).
    "content/announcement_views.py": {"announcements.create"},
    "notifications/preferences.py": {"NotificationPreference.objects.create"},
    # Slice 4.14b1 (deliberate addition, TD-38 pattern): reconciliation writes its own rows; no Account
    # is made. Runs by `request_run`, items by the run's one finish step, notes and events by their services.
    "reconciliation/runs.py": {"Run.objects.create", "Item.objects.bulk_create"},
    # Slice 4.15b (deliberate addition): the privacy app writes its own two tables; no Account is made.
    "privacy/service.py": {"Attestation.objects.create", "PurgeRun.objects.create"},
    "privacy/views.py": {"service.create"},  # the export run, not a row of its own
    "reconciliation/acknowledgements.py": {"Acknowledgement.objects.create"},
    "reconciliation/closeout.py": {"CloseoutEvent.objects.create"},
    # The Admin list views call that one service to create a content row (4.2a CS-17); no Account is made.
    "content/views.py": {"services.create"},
    # Slice 4.8a (deliberate addition, plan A.12, TD-38 pattern): `configuration.py` is the one writer of the
    # SideQuest catalogue (activities, tiers, terminals, windows, rules, overrides, handles, sessions and the
    # configuration snapshots), `lab.py` the one writer of check-ins and attempts (and of a handle typed
    # at the
    # desk). No Account is made.
    "sidequest/configuration.py": {
        "AttemptLimitRule.objects.create",
        "AttemptOverride.objects.create",
        "ConfigVersion.objects.create",
        "DifficultyTier.objects.create",
        "ExternalHandle.objects.create",
        "LabDayWindow.objects.create",
        "LabSession.objects.create",
        "QuestActivity.objects.create",
        "Terminal.objects.create",
    },
    "sidequest/lab.py": {
        "Attempt.objects.create",
        "ExternalHandle.objects.create",
        "LabCheckIn.objects.create",
    },
    # Slice 4.8b (deliberate addition, plan B.12, TD-38 pattern): `importing.py` is the one writer of result
    # files and rows, `files/service.py` the one writer of stored files. No Account is made.
    "sidequest/importing.py": {"ResultFile.objects.create", "ResultRow.objects.create"},
    "files/service.py": {"StoredFile.objects.create"},
    # Slice 4.8c (deliberate addition, plan C.11, TD-38 pattern): `flags.py` writes flags, resolutions,
    # evidence/text notes and system reversals due; `review.py` writes resolutions and review decisions.
    "sidequest/flags.py": {
        "AttemptNote.objects.create",
        "FlagResolution.objects.create",
        "ProctorFlag.objects.create",
        "ReversalDue.objects.create",
    },
    # 4.14c (owner decision 13): the Admin's waiver of a rejected reversal. No Account is made.
    "sidequest/reversal_due.py": {"ReversalRejectionWaiver.objects.create"},
    "sidequest/review.py": {
        "FlagResolution.objects.create",
        "ReviewDecision.objects.create",
    },
    # Slice 4.12b2 (operators.py): StallOperator assignments for Volunteers; no Account is made.
    "redemption/services/operators.py": {"StallOperator.objects.create"},
    # Slice 4.8d (plan §1.12, TD-38 pattern): leaderboard config and day settlement records.
    # No Account is made.
    "sidequest/leaderboard.py": {
        "LeaderboardConfig.objects.create",
        "LeaderboardReward.objects.bulk_create",
    },
    "sidequest/settlement.py": {
        "DaySettlement.objects.create",
        "BoardStanding.objects.bulk_create",
    },
    # Slice 4.8e (plan §2.12, TD-38 pattern): Mystery Quest configs, versions and attempts;
    # no Account is made.
    # Slice 4.9b: the challenge worker assigns a challenge; no Account is made.
    "challenges/assignment.py": {"ChallengeAssignment.objects.create"},
    # Slice 4.9c: the condition signal and the submitted evidence; no Account is made.
    "challenges/signals.py": {"ChallengeConditionSignal.objects.bulk_create"},
    "challenges/submissions.py": {"ChallengeEvidence.objects.create"},
    "sidequest/mystery.py": {
        "DifficultyTier.objects.create",
        "MysteryQuestConfig.objects.create",
        "MysteryQuestConfigVersion.objects.create",
        "QuestActivity.objects.create",
    },
    "sidequest/mystery_verification.py": {
        "Attempt.objects.create",
        "AttemptNote.objects.create",
        "LabSession.objects.create",
    },
}


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
def test_every_creation_shaped_call_in_the_apps_is_a_known_one():
    """Not a proof that no other path exists (the route walks above are the evidence); a tripwire that names
    every place that can make an Account today, so a new one is noticed in review."""
    assert _creation_shaped_calls() == KNOWN_CREATION_CALLS


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
def test_the_account_creating_calls_are_exactly_signup_approval_the_admin_service_and_the_manager():
    account_creating = {
        rel: {c for c in calls if c.startswith("Account") or c.rsplit(".", 1)[-1].startswith("create_")}
        for rel, calls in KNOWN_CREATION_CALLS.items()
    }
    assert {rel: calls for rel, calls in account_creating.items() if calls} == {
        "accounts/managers.py": {"self.create_account"},
        "accounts/services/signup.py": {"Account.objects.create_account"},
        "accounts/services/approval.py": {"Account.objects.create_account"},
        "accounts/services/staff_accounts.py": {
            "Account.objects.create_staff_account",
            "create_account_with_setup_link",
        },
        "accounts/services/first_admin.py": {"create_account_with_setup_link"},
        "accounts/views.py": {"staff_accounts.create_staff_account"},
    }
    # first_admin.py makes its Admin through the same service function as the endpoint
    first_admin = (APPS / "accounts/services/first_admin.py").read_text(encoding="utf-8")
    assert "create_account_with_setup_link(" in first_admin and "Account.objects.create" not in first_admin


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-7")
@pytest.mark.parametrize("module", ["signup", "approval"])
def test_both_participant_signup_services_fix_the_role_to_participant_in_code(module):
    tree = ast.parse((APPS / "accounts" / "services" / f"{module}.py").read_text(encoding="utf-8"))
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "create_account"
    ]
    assert len(calls) == 1
    role = {k.arg: ast.unparse(k.value) for k in calls[0].keywords}["role"]
    assert role == "Role.PARTICIPANT"  # a literal, never read from the request
