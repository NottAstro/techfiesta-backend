"""FR-API-11: authentication endpoints preserve Team A's `{ ok, error, field }` response shape.

Read with docs/api/CONVENTIONS.md section 3: on `/api/auth/*` every error is the envelope
`{ok: false, message, code, errors}` plus `error` (the first field's message, else `message`) and `field` (the
first key of `errors`, else null); every success carries `ok: true`; no other route (admin, audit, health)
carries `error` or `field`. Every `/api/auth/*` route in the real registry is walked: each has a row below
(a new route fails `test_every_auth_route_has_a_row` until it is added), each row provokes a failure and
a success through the real endpoint with CSRF enforced, and the same shape check runs on both.
"""

from __future__ import annotations

import re

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import resolve

from apps.accounts.models import Account, Role, SecurityState
from apps.accounts.services import password as password_service
from tests.accounts.auth_api import PASSWORD, Api, account, campus, last_code, nmims_body
from tests.accounts.profile_api import patch, student
from tests.security.routes import ALL_METHODS, walk

pytestmark = pytest.mark.django_db
URLCONF = "config.urls"
NEW = "a brand new password"
ENVELOPE = {"ok", "message", "code", "errors"}
AUTH_EXTRA = {"error", "field"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture(autouse=True)
def _setup(monkeypatch, settings, tmp_path):
    monkeypatch.setattr(password_service, "RESET_REQUEST_MIN_SECONDS", 0)
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")
    campus()


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def auth_error(response) -> dict:
    """Assert the whole auth error union on one response and return its body."""
    body = response.json()
    assert 400 <= response.status_code < 600, (response.status_code, body)
    assert set(body) == ENVELOPE | AUTH_EXTRA, body
    assert body["ok"] is False
    assert isinstance(body["message"], str) and body["message"]
    assert isinstance(body["code"], str) and isinstance(body["errors"], dict)
    first = next(iter(body["errors"]), None)
    assert body["field"] == first, body  # the first key of `errors` (or null)
    assert body["error"] == (body["errors"][first] if first else body["message"]), body
    return body


def auth_success(response) -> dict:
    body = response.json()
    assert 200 <= response.status_code < 300, (response.status_code, body)
    assert body["ok"] is True
    assert not {"code", "field", "error", "errors"} & set(body)  # a success never wears the error shape
    return body


def _signed_in(person: Account | None = None, password: str = PASSWORD) -> Api:
    person = person or account()
    api = Api()
    assert api.login(person.email, password).status_code == 200
    return api


def _external_form(email: str = "ravi@college.test", **extra) -> dict:
    return {
        "name": "Ravi Kumar", "email": email, "phone": "9123456780", "institution": "City College",
        "city": "Pune", "year": "3", "program": "", "password": PASSWORD, "consent": "true",
        "id_document": SimpleUploadedFile("card.png", PNG, content_type="image/png"), **extra,
    }  # fmt: skip


def _multipart(api: Api, url: str, form: dict):
    return api.client.post(url, form, HTTP_X_CSRFTOKEN=api.token)


# --- One row per /api/auth/* route: (a failure the route can give, a success it can give) ------------


def row_auth_me(sent):
    return [Api().get("/api/auth/me")], [_signed_in().get("/api/auth/me")]


def row_auth_login(sent):
    person = account()
    return [
        Api().post("/api/auth/login", {}),
        Api().login(person.email, "wrong password"),
        Api().login("nobody@example.com"),
    ], [Api().login(person.email)]


def row_auth_logout(sent):
    return [Api().post("/api/auth/logout")], [_signed_in().post("/api/auth/logout")]


def row_auth_profile(sent):
    person = student()
    return [patch(_signed_in(person), {"phone": "12"}), patch(Api(), {"program": "x"})], [
        patch(_signed_in(person), {"program": "M.Tech"})
    ]


def row_auth_signup_nmims(sent):
    taken = account(sap="70099999999")
    return [
        Api().post("/api/auth/signup/nmims", {}),
        Api().post("/api/auth/signup/nmims", nmims_body(email=taken.email)),
        Api().post("/api/auth/signup/nmims", nmims_body(sap="70099999999")),
    ], [sent(lambda: Api().post("/api/auth/signup/nmims", nmims_body()))]


def row_auth_signup_external(sent):
    api = Api()
    return [
        _multipart(api, "/api/auth/signup/external", {}),
        api.post("/api/auth/signup/external", {}),  # JSON where multipart is required (415)
    ], [sent(lambda: _multipart(Api(), "/api/auth/signup/external", _external_form()))]


def row_auth_otp_verify(sent):
    body = nmims_body()
    assert sent(lambda: Api().post("/api/auth/signup/nmims", body)).status_code == 201
    code = last_code()
    wrong = "000000" if code != "000000" else "111111"
    return [
        Api().post("/api/auth/otp/verify", {}),
        Api().post("/api/auth/otp/verify", {"email": body["email"], "otp": wrong}),
    ], [Api().post("/api/auth/otp/verify", {"email": body["email"], "otp": code})]


def row_auth_otp_resend(sent):
    return [Api().post("/api/auth/otp/resend", {})], [
        sent(lambda: Api().post("/api/auth/otp/resend", {"email": "anyone@example.com"}))
    ]


def row_auth_password_change(sent):
    person = account()
    return [
        Api().post("/api/auth/password/change", {"current": PASSWORD, "next": NEW}),  # not signed in
        _signed_in(person).post("/api/auth/password/change", {}),
        _signed_in(person).post("/api/auth/password/change", {"current": "wrong", "next": NEW}),
    ], [_signed_in(person).post("/api/auth/password/change", {"current": PASSWORD, "next": NEW})]


def _reset_to_token(sent, person: Account) -> str:
    assert (
        sent(lambda: Api().post("/api/auth/password/reset/request", {"id": person.email})).status_code == 200
    )
    return last_code()


def row_auth_password_reset_request(sent):
    person = account()
    return [Api().post("/api/auth/password/reset/request", {})], [
        sent(lambda: Api().post("/api/auth/password/reset/request", {"id": person.email}))
    ]


def row_auth_password_reset_verify(sent):
    person = account()
    code = _reset_to_token(sent, person)
    wrong = "000000" if code != "000000" else "111111"
    return [
        Api().post("/api/auth/password/reset/verify", {}),
        Api().post("/api/auth/password/reset/verify", {"id": person.email, "otp": wrong}),
    ], [Api().post("/api/auth/password/reset/verify", {"id": person.email, "otp": code})]


def row_auth_password_reset_complete(sent):
    person = account()
    code = _reset_to_token(sent, person)
    token = (
        Api().post("/api/auth/password/reset/verify", {"id": person.email, "otp": code}).json()["reset_token"]
    )
    complete = "/api/auth/password/reset/complete"
    return [
        Api().post(complete, {}),
        Api().post(
            complete, {"reset_token": token, "new_password": NEW, "new_password_confirm": "different one"}
        ),
        Api().post(
            complete, {"reset_token": "not-a-token", "new_password": NEW, "new_password_confirm": NEW}
        ),
    ], [Api().post(complete, {"reset_token": token, "new_password": NEW, "new_password_confirm": NEW})]


def row_auth_password_setup(sent):
    staff = account(role=Role.COIN_MANAGER)
    admin = _signed_in(account(role=Role.ADMIN))
    issued = sent(
        lambda: admin.post(f"/api/admin/accounts/{staff.pk}/credential-setup", {"mechanism": "SETUP_LINK"})
    )
    assert issued.status_code == 200
    token = re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)
    setup = "/api/auth/password/setup"
    return [
        Api().post(setup, {}),
        Api().post(setup, {"setup_token": "not-a-token", "new_password": NEW, "new_password_confirm": NEW}),
    ], [Api().post(setup, {"setup_token": token, "new_password": NEW, "new_password_confirm": NEW})]


ROWS = {
    name.removeprefix("row_").replace("_", "-"): fn
    for name, fn in globals().items()
    if name.startswith("row_")
}


def _auth_route_names() -> set[str]:
    return {
        resolve(r.url, urlconf=URLCONF).view_name for r in walk(URLCONF) if r.url.startswith("/api/auth/")
    }


def test_every_auth_route_has_a_row():
    assert _auth_route_names() == set(ROWS)  # a route added to /api/auth/ fails here until it has a row


@pytest.mark.srs("FR-API-11")
@pytest.mark.parametrize("name", sorted(ROWS))
def test_each_auth_route_gives_the_error_union_on_failure_and_ok_true_on_success(name, sent):
    failures, successes = ROWS[name](sent)
    for response in failures:
        auth_error(response)
    for response in successes:
        auth_success(response)


@pytest.mark.srs("FR-API-11")
def test_field_is_the_first_of_several_errors_and_error_is_its_message():
    body = auth_error(Api().post("/api/auth/signup/nmims", {}))
    assert len(body["errors"]) > 3
    assert body["field"] == list(body["errors"])[0] and body["error"] == body["errors"][body["field"]]
    assert Account.objects.count() == 0


@pytest.mark.srs("FR-API-11")
def test_a_refusal_without_a_field_gives_field_null_and_error_equal_to_message():
    body = auth_error(Api().post("/api/auth/logout"))  # 401, nothing at fault in the payload
    assert body["errors"] == {} and body["field"] is None and body["error"] == body["message"]


@pytest.mark.srs("FR-API-11")
@pytest.mark.parametrize("name", sorted(ROWS))
def test_every_auth_route_gives_the_union_for_a_wrong_method_and_a_missing_csrf_token(name):
    route = next(
        r
        for r in walk(URLCONF)
        if r.url.startswith("/api/auth/") and resolve(r.url, urlconf=URLCONF).view_name == name
    )
    api = Api()
    wrong = next(m for m in ("PUT", "DELETE") if not route.accepts(m))
    assert auth_error(api.client.generic(wrong, route.url, HTTP_X_CSRFTOKEN=api.token)).get("code") in {
        "METHOD_NOT_ALLOWED",
        "AUTHENTICATION_REQUIRED",
    }
    unsafe = next((m for m in ("POST", "PATCH") if route.accepts(m)), None)
    if unsafe:  # (`me` is GET-only)
        assert (
            auth_error(Api().client.generic(unsafe, route.url)).get("code") == "FORBIDDEN"
        )  # no CSRF header


@pytest.mark.srs("FR-API-11")
@pytest.mark.parametrize("security", [SecurityState.MUST_CHANGE_PASSWORD, SecurityState.FORCE_PASSWORD_RESET])
def test_the_gates_refusal_of_an_auth_route_also_carries_error_and_field(security):
    api = _signed_in(account(role=Role.VOLUNTEER, security=security))
    body = auth_error(api.post("/api/auth/signup/nmims", nmims_body()))
    assert body["code"] == "PASSWORD_CHANGE_REQUIRED"


@pytest.mark.srs("FR-API-11")
def test_no_route_outside_api_auth_carries_error_or_field_on_any_error():
    admin_api, volunteer = _signed_in(account(role=Role.ADMIN)), _signed_in(account(role=Role.VOLUNTEER))
    seen = 0
    for route in walk(URLCONF):
        if route.url.startswith("/api/auth/"):
            continue
        for api in (Api(), volunteer, admin_api):
            for method in ALL_METHODS:
                if method == "HEAD":
                    continue
                response = api.client.generic(method, route.url, HTTP_X_CSRFTOKEN=api.token)
                if response["Content-Type"] != "application/json":
                    continue  # the audit CSV export: a file, not an envelope
                body = response.json()
                if body.get("ok") is False:
                    seen += 1
                    assert ENVELOPE <= set(body) and not AUTH_EXTRA & set(body), (method, route.url, body)
    assert seen > 100


@pytest.mark.srs("FR-API-11")
def test_admin_validation_failures_carry_errors_but_not_error_or_field():
    admin_api = _signed_in(account(role=Role.ADMIN))
    response = admin_api.post("/api/admin/accounts", {})
    body = response.json()
    assert response.status_code == 400 and body["code"] == "VALIDATION_FAILED" and body["errors"]
    assert "error" not in body and "field" not in body


@pytest.mark.srs("FR-API-11")
def test_an_unrouted_path_under_api_auth_also_carries_error_and_field():
    auth_error(Api().get("/api/auth/nothing-here"))
