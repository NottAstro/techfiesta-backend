"""The account-bound session engine (Phase 2 Task 3, checkpoint T3-A).

NFR-SEC-2 / NFR-SEC-2a / NFR-SEC-3; TB-10, TB-51; SD-16, SD-23 (sliding expiry), SD-24 (no anonymous session),
SD-28 (400 envelope). Sign-in goes through a real request (`tests.accounts.session_probe_urls`), so the real
middleware and cookies are exercised. The invalidation service and the inactivity middleware are checkpoint
T3-B; the gate is T3-D; until then these tests prove the engine itself.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.backends.base import CreateError, UpdateError
from django.test import Client, RequestFactory
from django.utils import timezone

from apps.accounts.models import Account, AccountSession, AccountState, ParticipantType, Role, SessionKind
from apps.accounts.session_store import AnonymousSessionError, SessionStore, inactivity_timeout
from apps.core import views as core_views
from apps.festival.models import PlatformSettings
from config import urls as root_urls

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.accounts.session_probe_urls")]

COOKIE = settings.SESSION_COOKIE_NAME


def _participant(email: str = "participant@example.com", uid: str = "TF26-00000001") -> Account:
    return Account.objects.create_account(
        email,
        password="correct horse battery staple",
        full_name="Test Participant",
        role=Role.PARTICIPANT,
        participant_type=ParticipantType.NMIMS,
        state=AccountState.ACTIVE,
        unique_user_id=uid,
    )


def _staff(email: str = "admin@example.com", role: str = Role.ADMIN) -> Account:
    return Account.objects.create_account(
        email,
        password="correct horse battery staple",
        full_name="Test Staff",
        role=role,
        participant_type=ParticipantType.STAFF,
        state=AccountState.ACTIVE,
    )


def _sign_in(client: Client, account: Account) -> str:
    response = client.post("/probe/sign-in", {"account": account.pk})
    assert response.status_code == 200
    return client.cookies[COOKIE].value


def _whoami(client: Client):
    return client.get("/probe/whoami").json()["account"]


# --- Account binding (SD-16) and sliding expiry (SD-23) ----------------------------------------------------


@pytest.mark.srs("NFR-SEC-2", "NFR-SEC-3", scope="infrastructure")
@pytest.mark.parametrize(
    ("make", "kind"),
    [(_participant, SessionKind.PARTICIPANT), (_staff, SessionKind.STAFF)],
)
def test_signing_in_creates_exactly_one_row_bound_to_the_account_with_its_kind(make, kind):
    account = make()
    client = Client()
    key = _sign_in(client, account)
    row = AccountSession.objects.get()
    assert (row.session_key, row.account_id, row.kind) == (key, account.pk, kind)
    assert _whoami(client) == account.pk


@pytest.mark.parametrize("role", [Role.COIN_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER, Role.VENDOR])
def test_every_non_participant_role_gets_a_staff_session(role):
    _sign_in(Client(), _staff(role=role))
    assert AccountSession.objects.get().kind == SessionKind.STAFF


@pytest.mark.srs("NFR-SEC-2", "NFR-SEC-3", scope="infrastructure")
@pytest.mark.parametrize(
    ("make", "kind", "minutes_field"),
    [
        (_participant, SessionKind.PARTICIPANT, "session_inactivity_participant_minutes"),
        (_staff, SessionKind.STAFF, "session_inactivity_staff_minutes"),
    ],
)
def test_expiry_slides_from_the_same_instant_as_the_recorded_activity(make, kind, minutes_field):
    timeout = inactivity_timeout(kind)
    assert timeout.total_seconds() == 60 * getattr(PlatformSettings.objects.get(), minutes_field)
    client = Client()
    _sign_in(client, make())
    first = AccountSession.objects.get()
    assert first.expire_date - first.last_activity_at == timeout  # SD-23: one instant, one statement

    # A second of earlier activity, so the next request's instant is strictly later whatever the clock's
    # resolution (Windows ticks in ~15.6 ms steps), keeping SD-23 consistency.
    AccountSession.objects.update(
        last_activity_at=first.last_activity_at - timedelta(seconds=1),
        expire_date=first.expire_date - timedelta(seconds=1),
    )
    first = AccountSession.objects.get()
    client.get("/probe/touch")
    second = AccountSession.objects.get()
    assert second.last_activity_at > first.last_activity_at
    assert second.expire_date - second.last_activity_at == timeout
    assert second.created_at == first.created_at  # an update never rewrites created_at
    assert second.kind == first.kind and second.account_id == first.account_id


def test_the_session_holds_only_the_authentication_keys_never_role_or_state():
    # FR-DATA-28 / FR-RBAC-16: role, permissions and security state are read per request, never cached here.
    _sign_in(Client(), _staff())
    stored = SessionStore().decode(AccountSession.objects.get().session_data)
    assert set(stored) == {SESSION_KEY, BACKEND_SESSION_KEY, HASH_SESSION_KEY}


# --- No anonymous session (SD-24) and fixation (T1) --------------------------------------------------------


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_an_anonymous_request_never_creates_a_session_row_or_cookie():
    client = Client()
    assert _whoami(client) is None
    client.get("/api/health")
    assert not AccountSession.objects.exists()
    assert COOKIE not in client.cookies


def test_persisting_an_anonymous_session_is_refused_loudly():
    with pytest.raises(AnonymousSessionError):
        Client().get("/probe/write-anonymous")
    store = SessionStore()
    store["anonymous_value"] = 1
    with pytest.raises(AnonymousSessionError):
        store.save()
    assert not AccountSession.objects.exists()


def test_a_planted_session_cookie_is_ignored_and_a_fresh_key_is_issued_at_sign_in():
    planted = "a" * 32
    client = Client()
    client.cookies[COOKIE] = planted
    assert _whoami(client) is None
    key = _sign_in(client, _staff())
    assert key != planted
    assert list(AccountSession.objects.values_list("session_key", flat=True)) == [key]


def test_signing_in_again_as_the_same_account_keeps_a_single_row():
    # Django rotates the key on the anonymous -> signed-in transition (above). Re-signing-in the same account
    # on an already signed-in session keeps its key (django.contrib.auth.login); it must not add a row.
    account = _staff()
    client = Client()
    first = _sign_in(client, account)
    second = _sign_in(client, account)
    assert list(AccountSession.objects.values_list("session_key", flat=True)) == [second]
    assert second == first


def test_signing_in_as_another_account_replaces_the_previous_session():
    client = Client()
    _sign_in(client, _staff())
    other = _participant()
    key = _sign_in(client, other)
    assert list(AccountSession.objects.values_list("session_key", "account_id")) == [(key, other.pk)]


# --- Destructive invalidation (NFR-SEC-2a, T2, T4) and the 400 envelope (SD-28) -----------------------------


@pytest.mark.srs("NFR-SEC-2a", "AT-ACC-54", scope="infrastructure")
def test_a_deleted_session_is_rejected_when_its_cookie_is_replayed_verbatim():
    # Infrastructure scope: the row is deleted directly. The full AT-ACC-54 test is in
    # tests/security/test_api_authentication.py (T3-C): the real service, then a 401 from a protected view.
    account = _staff()
    saved_cookie = _sign_in(Client(), account)
    replay = Client()
    replay.cookies[COOKIE] = saved_cookie
    assert _whoami(replay) == account.pk  # the saved cookie works while its row exists

    AccountSession.objects.filter(account=account).delete()  # server-side invalidation (service: T3-B)

    replay = Client()
    replay.cookies[COOKIE] = saved_cookie  # replayed verbatim from the saved request
    assert _whoami(replay) is None
    assert not AccountSession.objects.exists()


def test_a_loaded_session_is_never_recreated_after_its_row_is_deleted():
    key = _sign_in(Client(), _staff())
    store = SessionStore(key)
    assert store[SESSION_KEY]  # loaded: this store now holds the session's data
    AccountSession.objects.filter(session_key=key).delete()  # invalidated while this store holds it
    store["touches"] = 1
    with pytest.raises(UpdateError):
        store.save()
    assert not AccountSession.objects.exists()


@pytest.mark.srs("FR-API-4", "FR-API-5", scope="infrastructure")
def test_a_session_deleted_mid_request_ends_in_the_400_envelope_and_stays_deleted():
    client = Client()
    _sign_in(client, _staff())
    response = client.get("/probe/delete-own-session-then-touch")
    assert response.status_code == 400
    assert response.json() == {
        "ok": False,
        "message": "The request is invalid.",
        "code": "VALIDATION_FAILED",
        "errors": {},
    }
    assert not AccountSession.objects.exists()


def test_handler400_is_the_json_envelope():
    assert root_urls.handler400 == "apps.core.views.bad_request"
    response = core_views.bad_request(RequestFactory().get("/api/anything"))
    assert response.status_code == 400
    assert response["Content-Type"] == "application/json"


# --- Robustness (T3) and the runtime role -------------------------------------------------------------------


def test_creating_a_session_gives_up_after_bounded_attempts(monkeypatch):
    taken = _sign_in(Client(), _staff())
    store = SessionStore()
    store[SESSION_KEY] = str(Account.objects.get().pk)
    monkeypatch.setattr(store, "_get_new_session_key", lambda: taken)  # every candidate key collides
    with pytest.raises(CreateError):
        store.create()
    assert AccountSession.objects.count() == 1


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_the_engine_works_as_the_restricted_runtime_role(as_runtime_role):
    account = _staff()
    with as_runtime_role():
        store = SessionStore()
        store[SESSION_KEY] = str(account.pk)
        store.save()
        loaded = SessionStore(store.session_key)
        assert loaded[SESSION_KEY] == str(account.pk)
        loaded["touches"] = 1
        loaded.save()
        loaded.delete()
        assert not AccountSession.objects.exists()


def test_the_async_session_api_is_refused():
    # The project is synchronous; the async variants would bypass the account binding, so they refuse loudly.
    store = SessionStore()
    for call in (store.asave, store.acreate):
        with pytest.raises(NotImplementedError):
            asyncio.run(call())


def test_expired_rows_are_cleared_and_live_ones_kept():
    _sign_in(Client(), _staff())
    _sign_in(Client(), _participant())
    # One second in the past: on Windows (Python 3.12) the wall clock ticks in ~15.6 ms steps, so an expiry
    # set to "now" can equal clear_expired()'s own "now" and correctly survive its strict `<` comparison.
    past = timezone.now() - timedelta(seconds=1)
    AccountSession.objects.filter(kind=SessionKind.STAFF).update(expire_date=past)
    SessionStore.clear_expired()
    assert list(AccountSession.objects.values_list("kind", flat=True)) == [SessionKind.PARTICIPANT]


# --- Wiring (R-3, settings) ---------------------------------------------------------------------------------


def test_the_session_model_names_its_engine():
    assert AccountSession.get_session_store_class() is SessionStore


def test_session_settings_and_middleware_wiring():
    assert settings.SESSION_ENGINE == "apps.accounts.session_store"
    assert settings.SESSION_COOKIE_HTTPONLY is True
    assert settings.SESSION_COOKIE_SAMESITE == "Lax"
    assert settings.CSRF_USE_SESSIONS is False  # SD-24: the CSRF token never needs a stored session
    middleware = settings.MIDDLEWARE
    session = middleware.index("django.contrib.sessions.middleware.SessionMiddleware")
    authentication = middleware.index("django.contrib.auth.middleware.AuthenticationMiddleware")
    assert session < authentication
