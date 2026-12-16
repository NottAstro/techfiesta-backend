# ruff: noqa: S101
"""AT-RDM-01, FR-RDM-8: the participant scans the stall's QR, and no route lets a stall scan a participant.

The route lists are pinned: a new stall route, or a new redemption route that takes a body, fails here and has
to be reviewed against FR-RDM-8 before it is added."""

from __future__ import annotations

import pytest

from apps.redemption import urls
from apps.redemption.models import Redemption, StockMovement
from tests.ledger.helpers import make_participant
from tests.redemption.world import http, make_scene, new_key, send, start_body
from tests.security.routes import UNSAFE_METHODS, walk

pytestmark = pytest.mark.django_db

STALL_ROUTES = {
    "vendor-stall",
    "vendor-stall-qr",
    "vendor-holds",
    "vendor-redemption-lookup",
    "vendor-redemption-confirm",
    "vendor-redemptions",
    "vendor-inventory",
    "vendor-settlement",
}
# Every redemption route outside the Admin's that accepts an unsafe method.
WRITING_ROUTES = {
    "redemptions/scan",  # participant: the stall's token
    "redemptions",  # participant: the stall's token and an item
    "redemptions/<str:ref>",  # participant: cancel
    "vendor/redemptions/lookup",  # stall: the six-character code the participant reads out
    "vendor/redemptions/confirm",  # stall: the redemption reference and that code
}


@pytest.mark.srs("AT-RDM-01", "FR-RDM-8")
def test_the_participant_scans_the_stall_and_no_route_lets_a_stall_scan_a_participant():
    routes = walk("config.urls")
    assert {r.name for r in routes if r.url.startswith("/api/vendor/")} == STALL_ROUTES
    writing = {
        str(pattern.pattern)
        for pattern in urls.urlpatterns
        if not str(pattern.pattern).startswith("admin/")
        and any(hasattr(pattern.callback.cls, method.lower()) for method in UNSAFE_METHODS)
    }
    assert writing == WRITING_ROUTES

    scene = make_scene()
    other = make_participant()
    stall, participant = http(scene.vendor.account), http(scene.participant)

    # The stall cannot use the scanning routes, whatever it presents.
    for url in ("/api/redemptions/scan", "/api/redemptions"):
        response = send(stall, "POST", url, start_body(scene), key=new_key())
        assert response.status_code == 403, (url, response.content)
    # The stall's two writing routes accept no participant identity or QR payload.
    for url in ("/api/vendor/redemptions/lookup", "/api/vendor/redemptions/confirm"):
        for body in (
            {"token": other.unique_user_id},
            {"participant": other.unique_user_id},
            {"unique_user_id": other.unique_user_id},
            {"qr": scene.payload},
        ):
            response = send(stall, "POST", url, body, key=new_key())
            assert response.status_code == 400, (url, body, response.content)
    assert Redemption.objects.filter(participant__in=[other, scene.participant]).count() == 0
    assert StockMovement.objects.filter(item=scene.item, kind="RESERVE").count() == 0

    # The permitted direction: the participant presents the stall's token.
    scanned = send(participant, "POST", "/api/redemptions/scan", {"token": scene.payload})
    assert scanned.status_code == 200, scanned.content
