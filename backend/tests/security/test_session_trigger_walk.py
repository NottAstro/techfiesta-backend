"""Every NFR-SEC-2 / NFR-SEC-3 session-ending trigger, through its real endpoint (Task 14, ruling C-18).

SRS: NFR-SEC-2 ("must be invalidated server-side on password change, password reset, role change, permission
revocation, security-state change, account suspension and logout", and must expire after an Admin-configurable
period of inactivity); NFR-SEC-3 (explicit sign-out; the staff timeout is shorter); FR-RBAC-14t.

One case per trigger. Each runs the real endpoint with CSRF enforced and real cookies, and proves, for the
account whose session must end (the target):

- its live sessions answer 401 AUTHENTICATION_REQUIRED on their very next call (here and on an account-scoped
  read);
- the cookie, saved before the action and replayed verbatim from a fresh browser, is refused 401 too;
- its session rows are gone from the database (deleted, not hidden; for inactivity the row is deleted by the
  first refused request, I-14);
- the actor's sessions and a bystander's sessions survive (TB-45 is the one exception: on a password
  change the actor is the target, so the actor's own sessions end);
- the business action's own audit row exists (target_type / target_id scoped).

Dependence on committee decisions (S4). NFR-SEC-2 lists "permission revocation" among the session-ending
triggers, and the SRS leaves what a grant does to a session open. The walk therefore encodes two rulings: C-1
(a permission GRANT ends no session: the walk asserts the target's sessions are all still live after the grant
and before the revocation) and C-18 (a REVOCATION ends every session of the target; the walk is the NFR-SEC-2
evidence). Should either ruling change, the "permission revocation" case (and the grant assertion in it) must
be revisited together with NFR-SEC-2's status in the traceability matrix. NFR-SEC-3 (a staff timeout shorter
than the participant's, explicit sign-out) is proven at full scope by the dedicated test near the end of
this module.

Password setup cannot be shown ending a prior session through a real sign-in, because an account in
PENDING_PASSWORD_SETUP is refused every sign-in and the gate deletes any session it still holds (FR-RBAC-14d).
That case plants a session row for such an account directly and shows the setup completion deleting it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.core import mail
from django.test import Client
from django.utils import timezone

from apps.access.models import PermissionGrant
from apps.accounts.models import Account, AccountSession, AccountState, Role, SecurityState, SessionKind
from apps.accounts.services import password as password_service
from apps.accounts.session_store import SessionStore
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings
from tests.accounts.auth_api import PASSWORD, Api, account, refused

pytestmark = pytest.mark.django_db
NEW = "a brand new password"
ME, MINE = "/api/auth/me", "/api/audit/mine"
COOKIE = settings.SESSION_COOKIE_NAME
PLATFORM = ("platform_settings", "1")  # the audit target of a configuration change


@pytest.fixture(autouse=True)
def _no_reset_floor(monkeypatch):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)  # the 500 ms floor (TB-46)


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _sign_in(person: Account, password: str = PASSWORD) -> Api:
    api = Api()
    assert api.login(person.email, password).status_code == 200
    return api


def _sessions(person: Account) -> int:
    return AccountSession.objects.filter(account=person).count()


def _audit(action: str, target_type: str, target_id: str):
    return AuditLog.objects.filter(action=action, target_type=target_type, target_id=target_id)


@dataclass
class Scenario:
    target: Account
    target_apis: list[Api]  # every live session of the target; `ends` of them must end
    act: Callable[[], None]  # the real endpoint call(s) that trigger the invalidation
    audit: tuple[str, str, str]  # (action, target_type, target_id) of the business action's audit row
    bystanders: list[tuple[Account, Api]]  # accounts unrelated to the trigger: their sessions must survive
    actor: tuple[Account, Api] | None = None  # who performed it (None: anonymous, or the target itself)
    ends: list[Api] | None = None  # which target sessions must end (default: all)
    lazy: bool = False  # inactivity: the row is deleted by the first refused request, not by the trigger
    extra_rows: list[Callable[[], bool]] = field(default_factory=list)  # further truths after the action


def _bystanders() -> list[tuple[Account, Api]]:
    coin, participant = account(role=Role.COIN_MANAGER), account()
    return [(coin, _sign_in(coin)), (participant, _sign_in(participant))]


def _admin() -> tuple[Account, Api]:
    admin = account(role=Role.ADMIN)
    return admin, _sign_in(admin)


def _target(role: str = Role.VOLUNTEER, security: str = SecurityState.NONE, sessions: int = 2):
    person = account(role=role, security=security)
    return person, [_sign_in(person) for _ in range(sessions)]


def _patch(api: Api, url: str, body: dict):
    return api.client.patch(
        url, json.dumps(body), content_type="application/json", HTTP_X_CSRFTOKEN=api.token
    )


def _account_audit(action: str, person: Account) -> tuple[str, str, str]:
    return (action, "account", str(person.pk))


# --- The scenarios, one per trigger -----------------------------------------------------------------------


def password_change(sent) -> Scenario:
    target, apis = _target()
    return Scenario(
        target,
        apis,
        lambda: sent(lambda: apis[0].post("/api/auth/password/change", {"current": PASSWORD, "next": NEW})),
        _account_audit(AuditAction.PASSWORD_CHANGED, target),
        _bystanders(),
        actor=None,  # the actor is the target: TB-45 ends the acting session too
    )


def password_change_from_must_change_password(sent) -> Scenario:
    target, apis = _target(security=SecurityState.MUST_CHANGE_PASSWORD)

    def act() -> None:
        response = sent(lambda: apis[0].post("/api/auth/password/change", {"current": PASSWORD, "next": NEW}))
        assert response.status_code == 200, response.content
        target.refresh_from_db()
        assert target.security_state == SecurityState.NONE  # the restriction was lifted by that change

    return Scenario(
        target,
        apis,
        act,
        _account_audit(AuditAction.PASSWORD_CHANGED, target),
        _bystanders(),
        extra_rows=[lambda: _audit(AuditAction.SECURITY_STATE_CLEARED, "account", str(target.pk)).exists()],
    )


def _reset_through_email(sent, target: Account, runner: Api | None = None) -> None:
    """The emailed reset (request, verify, complete) through the real endpoints, anonymous by default."""
    api = runner or Api()
    sent(lambda: api.post("/api/auth/password/reset/request", {"id": target.email}))
    code = re.search(r"code is: (\d{6})", mail.outbox[-1].body).group(1)
    verified = api.post("/api/auth/password/reset/verify", {"id": target.email, "otp": code})
    assert verified.status_code == 200, verified.content
    done = api.post(
        "/api/auth/password/reset/complete",
        {"reset_token": verified.json()["reset_token"], "new_password": NEW, "new_password_confirm": NEW},
    )
    assert done.status_code == 200, done.content


def reset_complete(sent) -> Scenario:
    target, apis = _target()
    return Scenario(
        target,
        apis,
        lambda: _reset_through_email(sent, target),
        _account_audit(AuditAction.PASSWORD_CHANGED, target),
        _bystanders(),
        actor=None,
    )


def _restricted_sessions(target: Account, password: str, admin_api: Api, how: dict) -> list[Api]:
    """The Admin puts the target into a restricted security state through its real endpoint; the target then
    signs in twice (the gate lets the sign-in through and restricts the sessions: FR-RBAC-14j)."""
    state = how["state"]
    if state == SecurityState.FORCE_PASSWORD_RESET:
        response = admin_api.post(
            f"/api/admin/accounts/{target.pk}/force-password-reset", {"reason": "Suspected"}
        )
    else:
        response = admin_api.post(f"/api/admin/accounts/{target.pk}/credential-setup", how["body"])
        password = response.json()["temporary_password"]
    assert response.status_code == 200, response.content
    assert Account.objects.get(pk=target.pk).security_state == state
    apis = [_sign_in(target, password), _sign_in(target, password)]
    for api in apis:  # held, restricted sessions
        assert api.get(ME).json()["account"]["security_state"] == state
    assert _sessions(target) == 2
    return apis


def _reset_from_restricted_state(state: str, *, via_restricted_session: bool) -> Callable:
    how = {"state": state, "body": {"mechanism": "TEMPORARY_PASSWORD"}}

    def build(sent) -> Scenario:
        target = account(role=Role.VOLUNTEER)
        admin = _admin()
        apis = _restricted_sessions(target, PASSWORD, admin[1], how)
        runner = apis[0] if via_restricted_session else None
        return Scenario(
            target,
            apis,
            lambda: _reset_through_email(sent, target, runner),
            _account_audit(AuditAction.PASSWORD_CHANGED, target),
            _bystanders(),
            actor=admin,
            extra_rows=[
                lambda: Account.objects.get(pk=target.pk).security_state == SecurityState.NONE,
                lambda: _audit(AuditAction.SECURITY_STATE_CLEARED, "account", str(target.pk)).exists(),
            ],
        )

    return build


def forced_reset(sent) -> Scenario:
    target, apis = _target()
    admin = _admin()

    def act() -> None:
        response = admin[1].post(
            f"/api/admin/accounts/{target.pk}/force-password-reset", {"reason": "Suspected compromise"}
        )
        assert response.status_code == 200, response.content

    return Scenario(
        target, apis, act, _account_audit(AuditAction.FORCED_RESET, target), _bystanders(), actor=admin
    )


def temporary_password_issue(sent) -> Scenario:
    target, apis = _target()
    admin = _admin()

    def act() -> None:
        response = sent(
            lambda: admin[1].post(
                f"/api/admin/accounts/{target.pk}/credential-setup", {"mechanism": "TEMPORARY_PASSWORD"}
            )
        )
        assert response.status_code == 200, response.content

    return Scenario(
        target,
        apis,
        act,
        _account_audit(AuditAction.TEMPORARY_PASSWORD_ISSUED, target),
        _bystanders(),
        actor=admin,
    )


def setup_link_reissue(sent) -> Scenario:
    target, apis = _target()
    admin = _admin()

    def act() -> None:
        response = sent(
            lambda: admin[1].post(
                f"/api/admin/accounts/{target.pk}/credential-setup", {"mechanism": "SETUP_LINK"}
            )
        )
        assert response.status_code == 200, response.content

    return Scenario(
        target, apis, act, _account_audit(AuditAction.SETUP_LINK_ISSUED, target), _bystanders(), actor=admin
    )


def role_change(sent) -> Scenario:
    target, apis = _target(role=Role.SIDEQUEST_MANAGER)
    admin = _admin()

    def act() -> None:
        response = admin[1].post(
            f"/api/admin/accounts/{target.pk}/role", {"role": Role.EVENT_COORDINATOR, "reason": "Rota change"}
        )
        assert response.status_code == 200, response.content

    return Scenario(
        target, apis, act, _account_audit(AuditAction.ROLE_ASSIGNED, target), _bystanders(), actor=admin
    )


def _suspension(actor_role: str) -> Callable:
    def build(sent) -> Scenario:
        target, apis = _target()
        actor = account(role=actor_role)
        actor_pair = (actor, _sign_in(actor))

        def act() -> None:
            response = actor_pair[1].post(
                f"/api/admin/accounts/{target.pk}/suspend", {"reason": "Left early"}
            )
            assert response.status_code == 200, response.content

        return Scenario(
            target,
            apis,
            act,
            _account_audit(AuditAction.ACCOUNT_SUSPENDED, target),
            _bystanders(),
            actor=actor_pair,
            extra_rows=[lambda: Account.objects.get(pk=target.pk).state == AccountState.SUSPENDED],
        )

    return build


def permission_revocation(sent) -> Scenario:
    target, apis = _target()
    admin = _admin()
    granted = admin[1].post(
        "/api/admin/permissions/grant", {"account_id": target.pk, "permission": "PROCTOR", "reason": "Shift"}
    )
    assert granted.status_code == 201, granted.content
    grant_id = granted.json()["grant"]["id"]
    # C-1: a grant ends no session. Every live session of the target is still there before the revocation.
    assert _sessions(target) == len(apis)

    def act() -> None:
        response = admin[1].post(
            "/api/admin/permissions/revoke", {"grant_id": grant_id, "reason": "Shift over"}
        )
        assert response.status_code == 200, response.content

    return Scenario(
        target,
        apis,
        act,
        (AuditAction.PERMISSION_REVOKED, "permission_grant", str(grant_id)),
        _bystanders(),
        actor=admin,
        extra_rows=[lambda: PermissionGrant.objects.get(pk=grant_id).revoked_at is not None],
    )


def logout(sent) -> Scenario:
    target, apis = _target()
    return Scenario(
        target,
        apis,
        lambda: apis[0].post("/api/auth/logout"),
        _account_audit(AuditAction.LOGOUT, target),
        _bystanders(),
        ends=[apis[0]],  # the current session only: the same account's other session survives
    )


def inactivity_after_a_config_change(sent) -> Scenario:
    """The Admin lowers the staff timeout from 30 to 15 minutes. Controls prove that the CHANGE caused the
    expiry: a second staff session idle for the same 20 minutes is proven live (under the old timeout) before
    the change and expired after it; a staff session idle only 10 minutes survives it (the threshold moved to
    15, it did not expire all staff); a participant idle the same 20 minutes survives (its own timeout)."""
    target, apis = _target(role=Role.COIN_MANAGER)
    control, control_apis = _target(role=Role.VOLUNTEER, sessions=1)  # staff, idle as long as the target
    young, young_apis = _target(role=Role.VOLUNTEER, sessions=1)  # staff, idle only 10 minutes
    admin = _admin()
    bystanders = _bystanders() + [(young, young_apis[0])]  # a staff, a participant, the 10-minute staff
    quiet_participant = bystanders[1][0]
    control_cookie = control_apis[0].session_key

    def make_idle() -> None:
        now = timezone.now()
        for person, minutes in ((target, 20), (control, 20), (quiet_participant, 20), (young, 10)):
            AccountSession.objects.filter(account=person).update(
                last_activity_at=now - timedelta(minutes=minutes)
            )

    def act() -> None:
        make_idle()  # live under the 30-minute staff default ...
        for api in (*apis, *control_apis, *young_apis, bystanders[1][1]):
            _assert_alive(
                api, "an idle session before the change"
            )  # ... proven by a real call (which renews it)
        make_idle()  # idle again for exactly the same durations, now just before the change
        response = _patch(
            admin[1],
            "/api/admin/config",
            {"version": 1, "reason": "Shorter staff sessions", "session_inactivity_staff_minutes": 15},
        )
        assert response.status_code == 200, response.content

    return Scenario(
        target,
        apis,
        act,
        (AuditAction.CONFIG_CHANGED, *PLATFORM),
        bystanders,  # the 20-minute participant (own 1440-minute timeout) and the 10-minute staff survive
        actor=admin,
        lazy=True,
        extra_rows=[
            lambda: PlatformSettings.objects.get().session_inactivity_staff_minutes == 15,
            lambda: refused(_replayed(control_cookie).get(ME), 401, "AUTHENTICATION_REQUIRED") is not None,
            lambda: (
                not AccountSession.objects.filter(account=control).exists()
            ),  # deleted by that refusal (I-14)
        ],
    )


SCENARIOS = {
    "password change": password_change,
    "password change from MUST_CHANGE_PASSWORD": password_change_from_must_change_password,
    "password reset (complete)": reset_complete,
    "password reset (complete) from FORCE_PASSWORD_RESET": _reset_from_restricted_state(
        SecurityState.FORCE_PASSWORD_RESET, via_restricted_session=False
    ),
    "password reset (complete) from FORCE_PASSWORD_RESET, run by a restricted session": (
        _reset_from_restricted_state(SecurityState.FORCE_PASSWORD_RESET, via_restricted_session=True)
    ),
    "password reset (complete) from MUST_CHANGE_PASSWORD": _reset_from_restricted_state(
        SecurityState.MUST_CHANGE_PASSWORD, via_restricted_session=False
    ),
    "forced reset": forced_reset,
    "temporary password issue": temporary_password_issue,
    "setup link reissue": setup_link_reissue,
    "role change": role_change,
    "suspension by an Admin": _suspension(Role.ADMIN),
    # ED-C16 (SD-122), deliberate change: "suspension by an Event Coordinator" removed (refused now).
    "permission revocation": permission_revocation,
    "logout": logout,
    "inactivity after the staff timeout is lowered": inactivity_after_a_config_change,
}


# --- The walk ---------------------------------------------------------------------------------------------


def _replayed(cookie: str) -> Client:
    client = Client(enforce_csrf_checks=True)
    client.cookies[COOKIE] = cookie
    return client


def _assert_alive(api: Api, label: str) -> None:
    assert api.get(ME).status_code == 200, f"{label} was signed out"


@pytest.mark.srs("NFR-SEC-2", "FR-RBAC-14t")
@pytest.mark.parametrize("trigger", SCENARIOS)
def test_every_session_ending_trigger_ends_the_target_sessions_through_its_real_endpoint(trigger, sent):
    scenario = SCENARIOS[trigger](sent)
    target, apis = scenario.target, scenario.target_apis
    ending = apis if scenario.ends is None else scenario.ends
    surviving_own = [api for api in apis if api not in ending]
    saved = [api.session_key for api in ending]
    assert all(saved) and len(set(saved)) == len(saved)

    for api in apis:  # before: every session of the target is live
        _assert_alive(api, "a target session before the trigger")
    assert _sessions(target) == len(apis)
    for cookie in saved:  # ... and the saved request really works while the session lives
        assert _replayed(cookie).get(ME).status_code == 200
    action, target_type, target_id = scenario.audit
    audit_before = _audit(action, target_type, target_id).count()

    scenario.act()

    # The business action was audited, once.
    assert _audit(action, target_type, target_id).count() == audit_before + 1
    assert all(check() for check in scenario.extra_rows)
    # The session rows are gone at once (inactivity: only the surviving ones remain until the next request).
    if not scenario.lazy:
        assert not AccountSession.objects.filter(session_key__in=saved).exists()
        assert _sessions(target) == len(surviving_own)
    # The next call of each ended session is refused, and so is the verbatim replay of its saved cookie.
    for api in ending:
        refused(api.get(ME), 401, "AUTHENTICATION_REQUIRED")
        refused(api.get(MINE), 401, "AUTHENTICATION_REQUIRED")
    for cookie in saved:
        refused(_replayed(cookie).get(ME), 401, "AUTHENTICATION_REQUIRED")
        refused(_replayed(cookie).get(MINE), 401, "AUTHENTICATION_REQUIRED")
    assert not AccountSession.objects.filter(session_key__in=saved).exists()  # deleted, never re-created
    assert _sessions(target) == len(surviving_own)
    # The target's other sessions (logout only) and everybody else's are untouched.
    for api in surviving_own:
        _assert_alive(api, "the target's other session")
    if scenario.actor is not None:
        _assert_alive(scenario.actor[1], "the actor")
        assert _sessions(scenario.actor[0]) >= 1
    for person, api in scenario.bystanders:
        _assert_alive(api, f"the bystander {person.role}")
        assert _sessions(person) == 1


@pytest.mark.srs("NFR-SEC-2", "FR-RBAC-14t")
def test_a_new_sign_in_after_each_password_trigger_works_with_the_new_credential(sent):
    """The invalidation is not a lockout: the account signs in again with its new password (TB-45)."""
    target, apis = _target()
    sent(lambda: apis[0].post("/api/auth/password/change", {"current": PASSWORD, "next": NEW}))
    assert _sessions(target) == 0
    refused(Api().login(target.email, PASSWORD), 401, "INVALID_CREDENTIALS")
    again = Api()
    assert again.login(target.email, NEW).status_code == 200
    _assert_alive(again, "the new session")


@pytest.mark.srs("NFR-SEC-2", "FR-RBAC-14t")
def test_a_failed_trigger_ends_no_session(sent):
    """A refused password change (wrong current password) is not a trigger: nothing is invalidated."""
    target, apis = _target()
    refused(
        apis[0].post("/api/auth/password/change", {"current": "not the password", "next": NEW}),
        401,
        "INVALID_CREDENTIALS",
    )
    assert _sessions(target) == len(apis)
    for api in apis:
        _assert_alive(api, "a session after a refused change")


@pytest.mark.srs("NFR-SEC-2", "FR-RBAC-14t")
def test_a_refused_password_change_from_force_password_reset_ends_no_session(sent):
    """OD-30 b: a signed-in account in FORCE_PASSWORD_RESET may not change its password (only the emailed
    reset clears the state). The refused change is not a trigger: both restricted sessions stay live, the
    state stays, nothing is audited as a password change, and the old password still signs in."""
    target = account(role=Role.VOLUNTEER)
    admin = _admin()
    how = {"state": SecurityState.FORCE_PASSWORD_RESET}
    apis = _restricted_sessions(target, PASSWORD, admin[1], how)
    saved = [api.session_key for api in apis]
    changed_before = _audit(AuditAction.PASSWORD_CHANGED, "account", str(target.pk)).count()
    bystanders = _bystanders()

    for api in apis:
        body = refused(
            api.post("/api/auth/password/change", {"current": PASSWORD, "next": NEW}),
            403,
            "PASSWORD_CHANGE_REQUIRED",
        )
        assert "emailed reset" in body["message"]

    assert _sessions(target) == 2
    assert set(AccountSession.objects.filter(account=target).values_list("session_key", flat=True)) == set(
        saved
    )
    for api in apis:
        _assert_alive(api, "a restricted session after a refused change")
    for cookie in saved:
        assert _replayed(cookie).get(ME).status_code == 200
    assert Account.objects.get(pk=target.pk).security_state == SecurityState.FORCE_PASSWORD_RESET
    assert _audit(AuditAction.PASSWORD_CHANGED, "account", str(target.pk)).count() == changed_before
    assert Api().login(target.email, PASSWORD).status_code == 200  # the password is unchanged
    refused(Api().login(target.email, NEW), 401, "INVALID_CREDENTIALS")
    _assert_alive(admin[1], "the Admin")
    for _person, api in bystanders:
        _assert_alive(api, "a bystander")


@pytest.mark.srs("NFR-SEC-3")
def test_staff_sessions_time_out_sooner_than_participant_sessions_by_default_and_staff_can_sign_out():
    """NFR-SEC-3, full scope: (1) explicit sign-out is supported for a staff session (logout ends it and its
    saved cookie is refused); (2) the DEFAULT staff inactivity timeout is shorter than the participant's,
    shown at the schema default, on the stored settings row, in the engine's own timeout lookup, and in
    effect: with the settings untouched, a staff and a participant session idle for the same 40 minutes
    are treated differently (the staff one is refused, the participant one is live). The Admin-configurable
    half of the timeout (NFR-SEC-2) is the inactivity case of the walk above; a database CHECK keeps staff <
    participant whatever the Admin sets (festival_ps_staff_timeout_shorter)."""
    from apps.accounts.session_store import inactivity_timeout

    staff_default = PlatformSettings._meta.get_field("session_inactivity_staff_minutes").db_default
    participant_default = PlatformSettings._meta.get_field(
        "session_inactivity_participant_minutes"
    ).db_default
    assert (staff_default, participant_default) == (30, 1440)
    row = PlatformSettings.objects.get()
    assert (row.session_inactivity_staff_minutes, row.session_inactivity_participant_minutes) == (30, 1440)
    assert inactivity_timeout(SessionKind.STAFF) < inactivity_timeout(SessionKind.PARTICIPANT)

    staff, staff_apis = _target(role=Role.COIN_MANAGER, sessions=1)
    participant = account()
    participant_api = _sign_in(participant)
    idle = timezone.now() - timedelta(minutes=40)
    for person in (staff, participant):
        AccountSession.objects.filter(account=person).update(last_activity_at=idle)
    refused(staff_apis[0].get(ME), 401, "AUTHENTICATION_REQUIRED")  # 40 minutes idle: beyond 30
    _assert_alive(participant_api, "a participant idle for the same 40 minutes (1440-minute default)")

    signer, signer_apis = _target(role=Role.VOLUNTEER, sessions=1)  # explicit sign-out of a staff session
    cookie = signer_apis[0].session_key
    assert signer_apis[0].post("/api/auth/logout").status_code == 200
    assert _sessions(signer) == 0
    refused(_replayed(cookie).get(ME), 401, "AUTHENTICATION_REQUIRED")


# --- Password setup: a prior cookie cannot exist, so a planted session row is used ---------------------


@pytest.mark.srs("NFR-SEC-2", "FR-RBAC-14t")
def test_completing_a_password_setup_deletes_a_session_row_the_account_still_holds(sent):
    """An account in PENDING_PASSWORD_SETUP cannot hold a session through any real route: sign-in is refused
    (PASSWORD_SETUP_PENDING) and the gate deletes a session it finds (FR-RBAC-14d). So the prior session here
    is PLANTED: after the link is issued, the session engine is asked to write a row for the pending
    account. The real setup endpoint then runs; the planted row must be gone and its cookie refused."""
    target, apis = _target()
    admin = _admin()
    sent(
        lambda: admin[1].post(
            f"/api/admin/accounts/{target.pk}/credential-setup", {"mechanism": "SETUP_LINK"}
        )
    )
    assert _sessions(target) == 0  # the reissue ended them (covered by the walk above)
    token = re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)

    store = SessionStore()  # the session engine itself, given the account the way django's login() does
    store[SESSION_KEY] = str(target.pk)
    store[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
    store[HASH_SESSION_KEY] = target.get_session_auth_hash()
    store.create()
    cookie = store.session_key
    assert AccountSession.objects.filter(session_key=cookie, account=target).exists()
    bystanders = _bystanders()
    audit_before = _audit(AuditAction.SETUP_LINK_CONSUMED, "account", str(target.pk)).count()

    done = Api().post(
        "/api/auth/password/setup",
        {"setup_token": token, "new_password": NEW, "new_password_confirm": NEW},
    )

    assert done.status_code == 200, done.content
    assert _audit(AuditAction.SETUP_LINK_CONSUMED, "account", str(target.pk)).count() == audit_before + 1
    assert not AccountSession.objects.filter(account=target).exists()  # the planted row was deleted
    refused(_replayed(cookie).get(ME), 401, "AUTHENTICATION_REQUIRED")
    _assert_alive(admin[1], "the Admin who issued the link")
    for _person, api in bystanders:
        _assert_alive(api, "a bystander")
