"""API conventions every endpoint inherits: envelope, codes, pagination, timestamps, money (SRS §15.1)."""

from __future__ import annotations

import json
import logging
from decimal import Decimal

import pytest
from django.test import Client, RequestFactory
from rest_framework.exceptions import ValidationError

from apps.core.errors import TB37_CODES, TB67_CODES, ErrorCode
from apps.core.fields import CoinField, PaiseField
from apps.core.middleware import RejectInsecureRequestMiddleware

pytestmark = pytest.mark.urls("tests.core.urls_for_tests")

ENVELOPE_KEYS = {"ok", "message", "code", "errors"}


def assert_error_envelope(response, status: int, code: str) -> dict:
    """FR-API-4 / FR-API-5: one shape for every error; `code` from the catalogue."""
    assert response.status_code == status
    assert response["Content-Type"].startswith("application/json")
    body = response.json()
    assert set(body) >= ENVELOPE_KEYS
    assert body["ok"] is False
    assert body["code"] == code
    assert body["code"] in ErrorCode.values()
    assert isinstance(body["message"], str) and body["message"]
    assert isinstance(body["errors"], dict)
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in body["errors"].items())
    return body


# --- FR-API-28 / FR-API-5: the catalogue -----------------------------------------------------------------


# TD-24: the catalogue equals SRS §15.5, but most codes are not yet emitted by any endpoint (Phase 4).
@pytest.mark.srs("FR-API-28", "FR-API-5", scope="infrastructure")
def test_error_catalogue_is_exactly_srs_15_5_plus_the_approved_tb37_codes(srs_doc):
    srs_codes = {entry["code"] for entry in srs_doc.error_codes}
    assert len(srs_codes) == 47
    assert set(ErrorCode.values()) == srs_codes | TB37_CODES | TB67_CODES  # TB-67 approved 2026-12-06
    assert TB67_CODES == {"INVALID_CREDENTIALS"}
    assert TB37_CODES == {"NOT_FOUND", "METHOD_NOT_ALLOWED", "AUTHENTICATION_REQUIRED", "SERVER_ERROR"}


# --- FR-API-4 / FR-API-5: the envelope for each failure kind ------------------------------------------------


@pytest.mark.srs("FR-API-4", "FR-API-5")
def test_validation_errors_are_keyed_to_payload_field_paths(client):
    payload = {"events": [], "members": [{"sap": "70123456"}, {"sap": "abc"}], "fee": 12.5, "coins": "10"}
    body = assert_error_envelope(
        client.post("/api/_test/validate", payload, content_type="application/json"), 400, "VALIDATION_FAILED"
    )
    assert set(body["errors"]) == {"events", "members[1].sap", "fee", "coins"}


@pytest.mark.srs("FR-API-4")
def test_errors_not_tied_to_a_field_become_the_general_message(client):
    payload = {"events": ["quiz"], "members": [{"sap": "70123456"}], "fee": 100, "coins": 5000}
    body = assert_error_envelope(
        client.post("/api/_test/validate", payload, content_type="application/json"), 400, "VALIDATION_FAILED"
    )
    assert body["message"] == "Coin amount exceeds the allowed maximum."
    assert body["errors"] == {}


@pytest.mark.srs("FR-API-4", "FR-API-5")
def test_application_errors_carry_their_code_message_status_and_fields(client):
    body = assert_error_envelope(client.get("/api/_test/api-error"), 409, "EVENT_FULL")
    assert body["message"] == "Code Vyuh 26 has reached capacity."
    assert body["errors"] == {"events": "Full."}


@pytest.mark.srs("FR-API-5")
@pytest.mark.parametrize("debug", [False, True])
def test_unknown_api_path_returns_the_not_found_envelope(client, settings, debug):
    # Django skips handler404 when DEBUG is on, so the envelope must not depend on it.
    settings.DEBUG = debug
    assert_error_envelope(client.get("/api/does-not-exist"), 404, "NOT_FOUND")


@pytest.mark.srs("FR-API-5")
@pytest.mark.parametrize("method", ["post", "put", "patch", "delete", "head", "options", "trace"])
def test_unknown_api_path_is_not_found_for_every_method_even_without_a_csrf_token(settings, method):
    # 404, not 403: an unrouted path has nothing to protect, matching handler404 in production.
    settings.DEBUG = True
    response = getattr(Client(enforce_csrf_checks=True), method)("/api/does-not-exist")
    if method == "head":
        assert response.status_code == 404
    else:
        assert_error_envelope(response, 404, "NOT_FOUND")


def test_the_api_catch_all_is_the_last_root_route():
    # A route added after it would be unreachable.
    from config import urls as real_urls

    assert real_urls.urlpatterns[-1].name == "api-not-found"


@pytest.mark.srs("FR-API-5")
def test_wrong_http_method_returns_method_not_allowed(client):
    assert_error_envelope(client.post("/api/health"), 405, "METHOD_NOT_ALLOWED")


@pytest.mark.srs("FR-API-5", "FR-RBAC-3", scope="infrastructure")
def test_protected_view_refuses_an_anonymous_caller_with_authentication_required(client):
    # Since Phase 2 Task 3 the API has an authentication class, so an anonymous caller is refused with 401
    # AUTHENTICATION_REQUIRED (TB-41; SD-33). In Phase 1, with no authentication class, this was 403.
    response = client.get("/api/_test/protected")
    assert_error_envelope(response, 401, "AUTHENTICATION_REQUIRED")
    assert response["WWW-Authenticate"] == "Session"


@pytest.mark.srs("FR-API-5")
def test_not_authenticated_maps_to_authentication_required(client):
    response = client.get("/api/_test/not-authenticated")
    assert response.json()["code"] == "AUTHENTICATION_REQUIRED"
    assert response.status_code in (401, 403)


@pytest.mark.srs("FR-API-5")
def test_throttled_maps_to_rate_limited(client):
    response = client.get("/api/_test/throttled")
    assert_error_envelope(response, 429, "RATE_LIMITED")
    assert response["Retry-After"] == "30"


@pytest.mark.srs("FR-API-5")
def test_unhandled_error_in_an_api_view_returns_server_error_without_internals(client, caplog):
    with caplog.at_level(logging.ERROR):
        response = client.get("/api/_test/unhandled")
    body = assert_error_envelope(response, 500, "SERVER_ERROR")
    assert "internal detail" not in response.content.decode()
    assert "RuntimeError" not in body["message"]
    # Logged for operators (with the traceback), never shown to the client. Since B-02 the redaction filter
    # may have replaced `exc_info` by its redacted rendering in `exc_text`, depending on handler order.
    assert any(
        r.levelno == logging.ERROR
        and ((r.exc_info and r.exc_info[0] is RuntimeError) or "RuntimeError" in (r.exc_text or ""))
        for r in caplog.records
    )


@pytest.mark.srs("FR-API-5")
def test_unhandled_error_outside_drf_also_returns_the_json_envelope():
    response = Client(raise_request_exception=False).get("/api/_test/plain-crash")
    assert_error_envelope(response, 500, "SERVER_ERROR")
    assert "internal detail" not in response.content.decode()


@pytest.mark.srs("NFR-SEC-7", scope="infrastructure")
def test_state_changing_request_without_csrf_token_is_rejected_with_the_envelope():
    response = Client(enforce_csrf_checks=True).post("/api/_test/plain-post", {})
    assert_error_envelope(response, 403, "FORBIDDEN")


# --- FR-API-7: pagination ----------------------------------------------------------------------------------


@pytest.mark.srs("FR-API-7")
def test_lists_are_paginated_with_a_stable_total_count(client):
    first = client.get("/api/_test/numbers", {"page_size": 3}).json()
    assert first["ok"] is True
    assert first["count"] == 7
    assert [row["n"] for row in first["results"]] == [1, 2, 3]
    assert first["previous"] is None and first["next"]
    last = client.get("/api/_test/numbers", {"page_size": 3, "page": 3}).json()
    assert last["count"] == 7
    assert [row["n"] for row in last["results"]] == [7]
    assert last["next"] is None


@pytest.mark.srs("FR-API-7", "FR-API-5")
def test_a_page_past_the_end_returns_not_found(client):
    assert_error_envelope(client.get("/api/_test/numbers", {"page_size": 3, "page": 9}), 404, "NOT_FOUND")


# --- FR-API-8: timestamps --------------------------------------------------------------------------------


@pytest.mark.srs("FR-API-8")
def test_timestamps_are_iso_8601_with_the_ist_offset(client):
    # 13:15 UTC is 18:45 in Asia/Kolkata.
    assert client.get("/api/_test/timestamp").json()["at"] == "2027-02-10T18:45:00+05:30"


# --- FR-API-9 / FR-DATA-19: money and coins are integers --------------------------------------------------


# TD-24: the field classes are proven, but no money or coin endpoint exists until Phase 4.4 / 4.5.
@pytest.mark.srs("FR-API-9", scope="infrastructure")
@pytest.mark.srs("FR-DATA-19", scope="infrastructure")
@pytest.mark.parametrize("field_class", [PaiseField, CoinField])
@pytest.mark.parametrize("bad", [12.5, 12.0, "12", Decimal("12"), True, None, -1])
def test_money_and_coin_fields_accept_only_non_negative_integers(field_class, bad):
    with pytest.raises(ValidationError):
        field_class().run_validation(bad)


@pytest.mark.parametrize("field_class", [PaiseField, CoinField])
def test_money_and_coin_fields_accept_integers(field_class):
    assert field_class().run_validation(60000) == 60000
    assert field_class().run_validation(0) == 0


# --- NFR-SEC-5 / AT-SEC-01: plaintext HTTP is rejected, not redirected ------------------------------------


@pytest.mark.srs("NFR-SEC-5", scope="infrastructure")
def test_plain_http_request_is_rejected():
    middleware = RejectInsecureRequestMiddleware(lambda request: pytest.fail("must not reach the view"))
    response = middleware(RequestFactory().post("/api/anything", {"password": "x"}))
    assert response.status_code == 403
    body = json.loads(response.content)
    assert body["ok"] is False
    assert body["code"] == "FORBIDDEN"
    assert "Location" not in response  # rejected, never redirected (a redirect would follow a plaintext body)


def test_https_request_passes_the_rejection_middleware():
    sentinel = object()
    middleware = RejectInsecureRequestMiddleware(lambda request: sentinel)
    assert middleware(RequestFactory().get("/api/health", secure=True)) is sentinel


def test_production_settings_install_the_rejection_middleware_first():
    from config.settings import prod

    assert prod.MIDDLEWARE[0] == "apps.core.middleware.RejectInsecureRequestMiddleware"
