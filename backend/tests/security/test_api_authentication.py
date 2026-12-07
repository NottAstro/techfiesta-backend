"""API authentication and CSRF (Phase 2 Task 3, checkpoint T3-C).

NFR-SEC-7 (CSRF on every state-changing request, anonymous included: I-3), NFR-SEC-2a / AT-ACC-54 (a replayed
cookie is rejected by a protected endpoint, SD-33), TB-41 (401 AUTHENTICATION_REQUIRED), TB-51 (database
sessions behind an HttpOnly cookie with CSRF). Requests go through the real middleware, the real DRF settings
and real cookies (`tests.security.probe_urls`).
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.conf import settings
from django.test import Client
from django.utils import timezone

from apps.accounts.authentication import CsrfEnforcingSessionAuthentication
from apps.accounts.models import Account, AccountSession, AccountState, ParticipantType, Role, SessionKind
from apps.accounts.session_store import inactivity_timeout
from apps.accounts.sessions import invalidate_account_sessions
from tests.security.routes import UNSAFE_METHODS, walk

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

SESSION_COOKIE = settings.SESSION_COOKIE_NAME
CSRF_COOKIE = settings.CSRF_COOKIE_NAME
# Routes deliberately exempt from CSRF: the /api catch-all changes nothing and answers 404 (Phase 1).
CSRF_EXEMPT_ROUTES = {"api-not-found"}


def _staff() -> Account:
    return Account.objects.create_account(
        "admin@example.com",
        password="correct horse battery staple",
        full_name="Test Staff",
        role=Role.ADMIN,
        participant_type=ParticipantType.STAFF,
        state=AccountState.ACTIVE,
    )


def _client() -> Client:
    return Client(enforce_csrf_checks=True)


def _signed_in(account: Account) -> Client:
    client = _client()
    assert client.post("/probe/sign-in", {"account": account.pk}).status_code == 200  # CSRF-exempt probe
    return client


def _token(client: Client) -> str:
    client.get("/probe/csrf")
    return client.cookies[CSRF_COOKIE].value


def _replay(cookie: str) -> Client:
    client = _client()
    client.cookies[SESSION_COOKIE] = cookie
    return client


def _assert_envelope(response, status: int, code: str) -> dict:
    assert response.status_code == status
    body = response.json()
    assert body["ok"] is False and body["code"] == code
    return body


# --- Wiring ----------------------------------------------------------------------------------------------


def test_the_api_authenticates_only_through_the_csrf_enforcing_session_class():
    rest = settings.REST_FRAMEWORK
    assert rest["DEFAULT_AUTHENTICATION_CLASSES"] == [
        "apps.accounts.authentication.CsrfEnforcingSessionAuthentication"
    ]
    assert rest["DEFAULT_PERMISSION_CLASSES"] == ["rest_framework.permissions.IsAuthenticated"]  # unchanged


# --- 401 for an unauthenticated caller (TB-41) and AT-ACC-54 ------------------------------------------------


@pytest.mark.srs("FR-API-5")
def test_an_anonymous_caller_gets_401_authentication_required_from_a_protected_endpoint():
    response = _client().get("/probe/protected")
    _assert_envelope(response, 401, "AUTHENTICATION_REQUIRED")
    assert response["WWW-Authenticate"] == "Session"


def test_a_signed_in_caller_reaches_the_protected_endpoint_as_its_account():
    account = _staff()
    response = _signed_in(account).get("/probe/protected")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "account": account.pk}


@pytest.mark.srs("NFR-SEC-2a", "AT-ACC-54")
def test_AT_ACC_54_a_replayed_cookie_of_an_invalidated_session_gets_401_from_a_protected_endpoint():
    account = _staff()
    browser = _signed_in(account)
    saved_cookie = browser.cookies[SESSION_COOKIE].value
    assert _replay(saved_cookie).get("/probe/protected").status_code == 200  # the saved request works

    invalidate_account_sessions(account)  # server-side invalidation through the real service

    replayed = _replay(saved_cookie).get("/probe/protected")  # replayed verbatim from the saved request
    _assert_envelope(replayed, 401, "AUTHENTICATION_REQUIRED")
    _assert_envelope(browser.get("/probe/protected"), 401, "AUTHENTICATION_REQUIRED")
    assert not AccountSession.objects.filter(session_key=saved_cookie).exists()  # deleted, never re-created


@pytest.mark.srs("NFR-SEC-2", scope="infrastructure")
def test_an_expired_session_gets_401_from_a_protected_endpoint_and_is_deleted():
    browser = _signed_in(_staff())
    timeout = inactivity_timeout(SessionKind.STAFF)
    last = timezone.now() - timeout - timedelta(seconds=1)
    AccountSession.objects.update(last_activity_at=last, expire_date=last + timeout)
    _assert_envelope(browser.get("/probe/protected"), 401, "AUTHENTICATION_REQUIRED")
    assert not AccountSession.objects.exists()


def test_the_public_health_check_needs_no_session_and_creates_none():
    response = _client().get("/api/health")
    assert response.status_code in (200, 503)  # 503 only if a dependency is down; never 401
    assert not AccountSession.objects.exists()
    assert SESSION_COOKIE not in response.cookies


# --- CSRF on every state-changing request, anonymous included (NFR-SEC-7, I-3) -----------------------------


@pytest.mark.srs("NFR-SEC-7", "AT-SEC-05", scope="infrastructure")
@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_an_anonymous_unsafe_request_without_a_csrf_token_is_refused_before_anything_else(method):
    # Refused with 403 even though the caller is anonymous: CSRF is checked before authentication (I-3).
    response = _client().generic(method, "/probe/protected")
    body = _assert_envelope(response, 403, "FORBIDDEN")
    assert body["message"] == "CSRF verification failed."


@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_an_anonymous_unsafe_request_with_a_valid_token_passes_csrf_and_then_needs_authentication(method):
    client = _client()
    response = client.generic(method, "/probe/protected", HTTP_X_CSRFTOKEN=_token(client))
    _assert_envelope(response, 401, "AUTHENTICATION_REQUIRED")


@pytest.mark.srs("NFR-SEC-7", "AT-SEC-05", scope="infrastructure")
@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_a_signed_in_unsafe_request_without_a_csrf_token_is_refused(method):
    response = _signed_in(_staff()).generic(method, "/probe/protected")
    _assert_envelope(response, 403, "FORBIDDEN")


@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_a_signed_in_unsafe_request_with_a_valid_token_is_accepted(method):
    client = _signed_in(_staff())
    response = client.generic(method, "/probe/protected", HTTP_X_CSRFTOKEN=_token(client))
    assert response.status_code == 200


def _post_json(client: Client, token: str | None = None):
    headers = {"HTTP_X_CSRFTOKEN": token} if token is not None else {}
    return client.post("/probe/protected", data="{}", content_type="application/json", **headers)


def test_a_wrong_csrf_token_is_refused():
    client = _signed_in(_staff())
    _token(client)
    _assert_envelope(_post_json(client, "x" * 32), 403, "FORBIDDEN")


def test_the_csrf_token_rotates_at_sign_in_so_a_token_from_before_sign_in_is_refused():
    # Login CSRF and token fixation: Django rotates the CSRF secret at login (rotate_token).
    client = _client()
    before = _token(client)
    client.post("/probe/sign-in", {"account": _staff().pk})
    assert client.cookies[CSRF_COOKIE].value != before
    _assert_envelope(_post_json(client, before), 403, "FORBIDDEN")
    assert _post_json(client, client.cookies[CSRF_COOKIE].value).status_code == 200


def test_a_cross_site_form_post_is_refused_even_before_the_csrf_verdict():
    # The API accepts JSON only: a form-encoded or multipart body (what a cross-site HTML form sends) is
    # refused as an unsupported media type while the CSRF check reads the body. Nothing changes either way.
    client = _signed_in(_staff())
    assert client.post("/probe/protected", {"field": "value"}).status_code == 415
    assert _post_json(client).status_code == 403  # the JSON equivalent without a token: CSRF refusal


def test_safe_methods_need_no_csrf_token():
    client = _signed_in(_staff())
    assert client.get("/probe/protected").status_code == 200
    assert client.head("/probe/protected").status_code == 200
    assert client.options("/probe/protected").status_code == 200


# --- The CSRF walk over every real route (AT-SEC-05, infrastructure until real unsafe routes exist) --------


@pytest.mark.srs("NFR-SEC-7", "AT-SEC-05", scope="infrastructure")
def test_every_real_route_is_csrf_protected_or_cannot_change_state():
    # Static guard: a route is protected by the authentication class (DRF), by Django's CSRF middleware
    # (plain views), or it has no unsafe handler at all; the only deliberate exemption is the catch-all.
    for route in walk("config.urls"):
        view = route.drf_view
        if view is not None:
            protected = any(
                issubclass(cls, CsrfEnforcingSessionAuthentication) for cls in view.authentication_classes
            )
            unsafe_handlers = [m for m in UNSAFE_METHODS if route.accepts(m)]
            assert protected or not unsafe_handlers, f"{route.url} accepts {unsafe_handlers} without CSRF"
        elif getattr(route.callback, "csrf_exempt", False):
            assert route.name in CSRF_EXEMPT_ROUTES, f"{route.url} is exempt from CSRF without approval"


@pytest.mark.srs("NFR-SEC-7", "AT-SEC-05", scope="infrastructure")
@pytest.mark.parametrize("signed_in", [False, True])
def test_every_real_route_refuses_or_cannot_perform_an_unsafe_request_without_a_csrf_token(signed_in):
    client = _signed_in(_staff()) if signed_in else _client()
    for route in walk("config.urls"):
        for method in UNSAFE_METHODS:
            response = client.generic(method, route.url)
            if route.name in CSRF_EXEMPT_ROUTES:
                assert response.status_code == 404, f"{method} {route.url}"
            elif route.accepts(method):
                _assert_envelope(response, 403, "FORBIDDEN")
            else:
                assert response.status_code in (403, 405), f"{method} {route.url}"


def test_the_csrf_exemption_list_is_exactly_the_approved_set():
    exempt = {
        route.name
        for route in walk("config.urls")
        if route.drf_view is None and getattr(route.callback, "csrf_exempt", False)
    }
    assert exempt == CSRF_EXEMPT_ROUTES
