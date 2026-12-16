# ruff: noqa: S101
"""NFR-SEC-8, one route-level assertion per family the requirement names: authentication, OTP requests and
verification, QR scanning, redemption initiation, top-up initiation and public content. Result upload is in
`tests/sidequest/test_import_upload.py`; the staff Mystery Quest scan is in `tests/sidequest/mystery/`."""

from __future__ import annotations

from dataclasses import replace

import pytest
from django.core.cache import cache

from apps.accounts import throttles
from apps.festival.models import PlatformSettings
from tests.accounts.auth_api import Api, account
from tests.attendance.helpers import Desk, live_event, staff_member
from tests.redemption.world import http, make_scene, send, start_via_api
from tests.security.routes import walk
from tests.security.test_route_registry import PUBLIC_VIEWS
from tests.topups import world as tw

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def mid_window(monkeypatch):
    """No test sits on a window boundary."""
    monkeypatch.setattr(throttles, "_now", lambda: 1_800_000_001.0)


def limits(**values) -> None:
    PlatformSettings.objects.filter(pk=1).update(**values)


def assert_limited(response) -> None:
    assert response.status_code == 429, response.content
    assert response.json()["code"] == "RATE_LIMITED" and int(response["Retry-After"]) > 0


@pytest.mark.srs("NFR-SEC-8")
def test_authentication_is_limited():
    limits(login_failures_per_account=2)
    person, api = account(), Api()
    for _ in range(2):
        assert api.login(person.email, "wrong password").status_code == 401
    assert_limited(api.login(person.email, "wrong password"))


@pytest.mark.srs("NFR-SEC-8")
def test_otp_requests_are_limited():
    limits(otp_requests_per_window=2)
    api, body = Api(), {"email": "nobody@example.com"}
    for _ in range(2):
        assert api.post("/api/auth/otp/resend", body).status_code == 200
    assert_limited(api.post("/api/auth/otp/resend", body))


@pytest.mark.srs("NFR-SEC-8")
def test_otp_verification_is_limited():
    limits(login_failures_per_ip=2)  # OTP verification failures share the per-address allowance (SD-62)
    api, body = Api(), {"email": "nobody@example.com", "otp": "000000"}
    for _ in range(2):
        assert api.post("/api/auth/otp/verify", body).status_code == 400
    assert_limited(api.post("/api/auth/otp/verify", body))


@pytest.mark.srs("NFR-SEC-8")
def test_the_redemption_qr_scan_and_redemption_initiation_are_limited():
    scene = make_scene()
    limits(redemption_scans_per_participant=2, redemption_starts_per_participant=1)
    client = http(scene.participant)
    scan = {"token": scene.payload}
    for _ in range(2):
        assert send(client, "POST", "/api/redemptions/scan", scan).status_code == 200
    assert_limited(send(client, "POST", "/api/redemptions/scan", scan))
    assert start_via_api(client, scene).status_code == 201
    assert_limited(start_via_api(client, scene))


@pytest.mark.srs("NFR-SEC-8")
@pytest.mark.urls("tests.security.probe_urls")
def test_the_check_in_qr_scan_is_limited(monkeypatch):
    from apps.attendance import service

    monkeypatch.setattr(service, "CHECKIN_SCANS", replace(throttles.CHECKIN_SCANS, limit=2))
    event = live_event()
    desk = Desk(staff_member("EVENT_COORDINATOR", event), event)
    for _ in range(2):
        assert desk.scan(payload="x").status_code == 200
    assert_limited(desk.scan(payload="x"))


@pytest.mark.srs("NFR-SEC-8")
@pytest.mark.urls("tests.security.probe_urls")
def test_top_up_initiation_is_limited():
    tw.open_topups(10, topup_initiations_per_participant=1)
    client = tw.signed_in()
    assert tw.initiate(client, 10000).status_code == 201
    assert_limited(tw.initiate(client, 20000))


@pytest.mark.srs("NFR-SEC-8")
def test_every_public_content_route_is_limited(client):
    limits(public_reads_per_ip=1, public_image_reads_per_ip=1)
    routes = [r for r in walk("config.urls") if (r.name or "").startswith("public-")]
    # every anonymous content route of the route registry, so a new one is covered or fails here
    assert {r.name for r in routes} == {name for name in PUBLIC_VIEWS if name.startswith("public-")}
    assert len(routes) >= 9
    for route in routes:
        cache.clear()
        assert client.get(route.url).status_code in (200, 404), route.url
        assert_limited(client.get(route.url))
