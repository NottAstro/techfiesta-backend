"""T-14 (FR-SEC-2 indicators 2, 3, 4; FR-SEC-3; B-3, B-4)."""

from __future__ import annotations

import pytest
from django.apps import apps as django_apps

from apps.analytics.reports import indicators
from apps.audit.models import AuditLog
from apps.ledger.models import LedgerEntry
from tests.analytics.world import admin_api, confirmed_redemption, fetch
from tests.ledger.helpers import make_participant
from tests.redemption.world import http, make_scene, start_via_api

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def result(body, kind):
    return next(r for r in body["results"] if r["kind"] == kind)


@pytest.mark.srs("FR-SEC-2", "FR-SEC-3", "AT-SEC-09")
def test_refused_redemptions_and_stall_concentration_respect_the_threshold_and_write_nothing():
    scene = make_scene(price=70, funds=1000, stock=20)
    for _ in range(5):
        confirmed_redemption(scene)
    poor = make_scene(price=900, funds=10, stock=5)
    for _ in range(3):
        assert start_via_api(http(poor.participant), poor).status_code == 409
    api = admin_api()
    before = (AuditLog.objects.count(), LedgerEntry.objects.count())
    body = fetch(api, "indicators")
    refused = result(body, "refused_redemptions")["rows"]
    assert [r["unique_user_id"] for r in refused] == [poor.participant.unique_user_id]
    assert refused[0]["count"] == 3
    stall = result(body, "stall_concentration")["rows"]
    assert [(r["unique_user_id"], r["stall"], r["count"]) for r in stall] == [
        (scene.participant.unique_user_id, scene.vendor.ref, 5)
    ]
    assert fetch(api, "indicators", kind="refused_redemptions", threshold=4)["results"][0]["rows"] == []
    assert fetch(api, "indicators", kind="stall_concentration", threshold=6)["results"][0]["rows"] == []
    assert (AuditLog.objects.count(), LedgerEntry.objects.count()) == before  # nothing flagged or written
    assert api.client.get("/api/admin/analytics/indicators", {"threshold": "3"}).status_code == 400
    assert set(body["defaults"]) == set(indicators.KINDS)


def test_topup_velocity_counts_per_hour_and_is_not_available_without_the_app(monkeypatch):
    from tests.topups.world import raw_topup

    payer = make_participant()
    for _ in range(3):
        assert raw_topup(payer)[0] is None
    body = fetch(admin_api(), "indicators")
    rows = result(body, "topup_velocity")["rows"]
    assert len(rows) == 1 and rows[0]["count"] == 3 and rows[0]["unique_user_id"] == payer.unique_user_id
    monkeypatch.setattr(django_apps, "is_installed", lambda name: False if name == "apps.topups" else True)
    gone = result(fetch(admin_api(), "indicators"), "topup_velocity")
    assert gone["status"] == "NOT_AVAILABLE" and gone["rows"] == []


def test_a_threshold_below_two_is_refused_and_two_is_accepted():
    api = admin_api()
    url = "/api/admin/analytics/indicators"
    assert api.client.get(url, {"kind": "refused_redemptions", "threshold": "1"}).status_code == 400
    assert api.client.get(url, {"kind": "refused_redemptions", "threshold": "2"}).status_code == 200
