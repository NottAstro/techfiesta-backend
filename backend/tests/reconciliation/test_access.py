# ruff: noqa: E501
"""Access and privacy (RC-5, ED-35; T-1, T-12): every route answers 401 to nobody and 403 to every non-Admin role,
the two capabilities are Admin only, and no response carries a name, gateway signature or raw body."""

from __future__ import annotations

import pytest
from django.test import Client

from apps.access.capabilities import CAPABILITY_ROLES, Capability
from apps.accounts.models import Role
from tests.festival.fest_helpers import make_account
from tests.reconciliation.helpers import BASE, admin, post, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
GETS = ["summary", "runs", "runs/RR-AAAAAAAA", "orders", "shortfalls", "closeout", "vendors"]
POSTS = [
    "runs",
    "payments/PY-AAAAAAAA/apply",
    "acknowledgements",
    "closeout/preview",
    "closeout/close",
    "closeout/reopen",
]
OTHERS = [
    Role.COIN_MANAGER,
    Role.SIDEQUEST_MANAGER,
    Role.EVENT_COORDINATOR,
    Role.VOLUNTEER,
    Role.VENDOR,
    Role.PARTICIPANT,
]


@pytest.mark.srs("ED-35", scope="infrastructure")
def test_the_two_capabilities_belong_to_the_admin_alone():
    for capability in (Capability.MANAGE_RECONCILIATION, Capability.EXPORT_FESTIVAL_DATA):
        assert CAPABILITY_ROLES[capability] == frozenset({Role.ADMIN})


@pytest.mark.srs("ED-35", scope="infrastructure")
@pytest.mark.parametrize("path", GETS)
def test_every_read_is_401_anonymous_and_403_to_every_other_role_and_no_store_for_the_admin(path):
    assert Client().get(f"{BASE}/{path}").status_code in (401, 403)
    for role in OTHERS:
        assert signed_in(make_account(role)).get(f"{BASE}/{path}").status_code == 403, (path, role)
    response = signed_in(admin()).get(f"{BASE}/{path}")
    assert response.status_code in (200, 404) and response["Cache-Control"] == "no-store"


@pytest.mark.srs("ED-35", scope="infrastructure")
@pytest.mark.parametrize("path", POSTS)
def test_every_write_is_refused_to_every_other_role_before_the_body_is_read(path):
    for role in OTHERS:
        assert (
            post(signed_in(make_account(role)), f"{BASE}/{path}", {"reason": "bad body"}).status_code == 403
        ), (path, role)
    anonymous = Client(enforce_csrf_checks=True).post(f"{BASE}/{path}", "{}", content_type="application/json")
    assert anonymous.status_code in (401, 403)


def test_a_write_without_the_csrf_token_is_refused():
    client = signed_in(admin())
    response = client.post(f"{BASE}/closeout/preview", "{}", content_type="application/json")
    assert response.status_code == 403


@pytest.mark.srs("NFR-PRIV-1", scope="infrastructure")
def test_no_response_carries_a_gateway_signature_or_a_raw_body(probe):
    from apps.payments.adapters import fake_simulator as sim
    from tests.payments import stub
    from tests.payments.helpers import deliver, payer, started
    from tests.payments.helpers import signed_in as payer_client

    account = payer()
    payment = started(payer_client(account), stub.make_target(account.pk))
    deliver(payment)
    sim.capture(gateway_order_id=payment.gateway_order_id)
    client = signed_in(admin())
    post(client, f"{BASE}/runs", {"flow": "ACCOMMODATION", "scope": "FULL"})
    for path in GETS[:5]:
        body = client.get(f"{BASE}/{path}").content.lower()
        assert b"signature" not in body and b"raw_body" not in body and account.email.encode() not in body
    preview = post(client, f"{BASE}/closeout/preview").content
    assert account.email.encode() not in preview and account.unique_user_id.encode() not in preview


def test_the_app_never_reads_a_welfare_table():
    from pathlib import Path

    forbidden = (
        "accommodation.welfare",
        "OccupantWelfare",
        "WelfareAccessNote",
        "accommodation_occupantwelfare",
        "accommodation_welfareaccessnote",
        "accommodation_participantgender",
    )
    root = Path(__file__).resolve().parents[2] / "apps" / "reconciliation"
    for source in root.rglob("*.py"):
        if "migrations" in source.parts:
            continue
        text = source.read_text(encoding="utf-8")
        assert not [word for word in forbidden if word in text], source


def test_post_runs_returns_202_with_the_queued_run():
    response = post(signed_in(admin()), f"{BASE}/runs", {"flow": "TOPUP", "scope": "FULL"})
    assert response.status_code == 202 and response.json()["run"]["state"] == "QUEUED"
    assert (
        post(signed_in(admin()), f"{BASE}/runs", {"flow": "TOPUP", "scope": "FULL"}).json()["detail_code"]
        == "RUN_ACTIVE"
    )
