# ruff: noqa: E501  (long lines in test data and SQL text)
"""Plan sections 10 and 12 cell by cell (AT-REG-01, FR-REG-1, 2; N-6): who may call which route, and every
malformed input is a 400 or 404, never a 500, with nothing written."""

from __future__ import annotations

import json

import pytest

from apps.accounts.models import AccountState, Role, SecurityState
from tests.registrations.helpers import (
    CHECKOUT,
    VALIDATE,
    checkout,
    client_for,
    make_account,
    make_event,
    make_participant,
    refused,
    send,
    tables_empty,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]
READS = ["/api/registrations", "/api/orders", "/api/registrations/RG-00000000", "/api/orders/OR-00000000"]


@pytest.mark.srs("AT-ACC-13", "FR-TEAM-15")
@pytest.mark.srs("AT-REG-01", "FR-REG-1", "FR-REG-2")
@pytest.mark.parametrize(
    ("state", "code"),
    [
        (AccountState.PENDING_OTP, "ACCOUNT_NOT_ACTIVE"),
        (AccountState.PENDING_APPROVAL, "APPROVAL_PENDING"),
        (AccountState.REJECTED, "APPROVAL_REJECTED"),
        (AccountState.SUSPENDED, "ACCOUNT_NOT_ACTIVE"),
    ],
)
def test_a_participant_who_is_not_active_is_refused_at_the_gate_and_nothing_is_written(state, code):
    account = make_participant()
    client = client_for(account)
    type(account).objects.filter(pk=account.pk).update(state=state)
    event = make_event()
    response = checkout(client, [event], 10000)
    assert response.status_code in (401, 403), response.content
    if response.status_code == 403:
        assert response.json()["code"] in (code, "ACCOUNT_NOT_ACTIVE")
    assert tables_empty()


@pytest.mark.srs("AT-REG-01", "FR-REG-1")
def test_a_state_flipped_after_the_gate_is_refused_under_the_payer_lock(monkeypatch):
    from apps.accounts.models import Account
    from apps.registrations import checkout as checkout_module
    from apps.registrations import locks

    account = make_participant()
    client = client_for(account)
    event = make_event()

    def flip():
        Account.objects.filter(pk=account.pk).update(state=AccountState.SUSPENDED)

    monkeypatch.setattr(locks, "after_payer_locked", flip)
    response = checkout(client, [event], 10000)
    body = refused(response, 403, "ACCOUNT_NOT_ACTIVE")
    assert body["ok"] is False and tables_empty() and checkout_module is not None


@pytest.mark.srs("AT-REG-01")
def test_a_participant_who_must_change_the_password_is_refused():
    account = make_participant()
    client = client_for(account)
    type(account).objects.filter(pk=account.pk).update(security_state=SecurityState.MUST_CHANGE_PASSWORD)
    response = checkout(client, [make_event()], 10000)
    assert response.status_code == 403 and response.json()["code"] == "PASSWORD_CHANGE_REQUIRED"


@pytest.mark.srs("FR-RBAC-1", scope="infrastructure")
@pytest.mark.parametrize("role", [Role.ADMIN, Role.COIN_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER])
def test_staff_are_forbidden_on_every_route_before_any_lookup(role):
    client = client_for(make_account(role))
    for url in READS:
        assert client.get(url).status_code == 403
    assert send(client, "POST", VALIDATE, {}).status_code == 403
    assert checkout(client, ["whatever"], 1).status_code == 403
    assert tables_empty()


@pytest.mark.parametrize("url", [*READS, VALIDATE, CHECKOUT])
def test_anonymous_is_401(url):
    client = client_for()
    response = client.get(url) if url in READS else send(client, "POST", url, {})
    assert response.status_code == 401


BAD_BODIES = [
    b"not json",
    b"[]",
    b"null",
    b'{"events": "x", "expected_total_amount": 1}',
    b'{"events": [], "expected_total_amount": 1}',
    b'{"events": [{"event": "a-b"}], "expected_total_amount": true}',
    b'{"events": [{"event": "a-b"}], "expected_total_amount": 1.5}',
    b'{"events": [{"event": "a-b"}], "expected_total_amount": -1}',
    b'{"events": [{"event": "a-b"}], "expected_total_amount": 99999999999999}',
    b'{"events": [{"event": "a-b"}]}',
    b'{"events": [{"event": "A_B"}], "expected_total_amount": 1}',
    b'{"events": [{"event": "a\\u0000b"}], "expected_total_amount": 1}',
    b'{"events": [{"event": "a-b", "option": "x\\u0000y"}], "expected_total_amount": 1}',
    b'{"events": [{"event": "a-b", "option": ""}], "expected_total_amount": 1}',
    b'{"events": [{"event": "a-b", "option": 5}], "expected_total_amount": 1}',
    b'{"events": [{"event": "a-b", "extra": 1}], "expected_total_amount": 1}',
    b'{"events": ["a-b"], "expected_total_amount": 1}',
    b'{"events": [{"event": "a-b"}], "expected_total_amount": 1, "extra": 1}',
]


@pytest.mark.srs("FR-API-4", scope="infrastructure")
@pytest.mark.parametrize("raw", BAD_BODIES)
def test_every_malformed_submit_body_is_a_400_with_nothing_written(shopper, raw):
    _, client = shopper
    response = send(client, "POST", CHECKOUT, raw=raw, key="idem-key-0002")
    assert response.status_code == 400, response.content
    assert response.json()["code"] == "VALIDATION_FAILED" and tables_empty()


@pytest.mark.parametrize("raw", [*BAD_BODIES[:4], b'{"events": [{"event": "a\\u0000b"}]}'])
def test_the_dry_run_refuses_malformed_bodies_too(shopper, raw):
    _, client = shopper
    assert send(client, "POST", VALIDATE, raw=raw).status_code == 400


def test_twenty_one_events_are_refused(shopper):
    _, client = shopper
    body = {"events": [{"event": f"e-{i}"} for i in range(21)], "expected_total_amount": 1}
    response = send(client, "POST", CHECKOUT, body, key="idem-key-0003")
    assert "events" in refused(response)["errors"]


@pytest.mark.parametrize(
    "path",
    [
        "/api/orders/OR-0000000",
        "/api/orders/or-00000000",
        "/api/orders/OR-0000000I",
        "/api/registrations/RG-%00",
        "/api/orders/OR-00000000/x",
    ],
)
def test_a_malformed_ref_reaches_the_catch_all_404(shopper, path):
    _, client = shopper
    response = client.get(path)
    assert response.status_code == 404 and response.json()["code"] == "NOT_FOUND"


@pytest.mark.srs("FR-API-20c", scope="infrastructure")
def test_another_participants_ref_answers_exactly_like_an_unknown_one(shopper):
    _, client = shopper
    other = make_participant()
    event = make_event()
    created = checkout(client_for(other), [event], 10000).json()["order"]
    registration = created["line_items"][0]["registration_id"]
    foreign_order = client.get(f"/api/orders/{created['order_id']}")
    unknown_order = client.get("/api/orders/OR-ZZZZZZZZ")
    assert (foreign_order.status_code, foreign_order.json()) == (
        unknown_order.status_code,
        unknown_order.json(),
    )
    foreign = client.get(f"/api/registrations/{registration}")
    unknown = client.get("/api/registrations/RG-ZZZZZZZZ")
    assert (foreign.status_code, foreign.json()) == (unknown.status_code, unknown.json())
    assert json.loads(client.get("/api/orders").content)["count"] == 0
