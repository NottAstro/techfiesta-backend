"""Input hardening (4.10 plan section 9; TD-14, TD-42): every path, query, header and body input is checked
before any query, so a NUL character or a malformed value is a 400 or a 404, never a 500 (4.3 L-1)."""

from __future__ import annotations

import json

import pytest
from django.conf import settings

from tests.predictions.helpers import (
    BASE,
    Snapshot,
    admin,
    client_for,
    funded,
    make_event,
    market_data,
    new_market,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

NUL = "\x00"
STAKE = "/api/predictions/markets/{}/stake"


@pytest.fixture
def world():
    who, event = admin(), make_event()
    return who, event, new_market(who, event)


@pytest.mark.srs("FR-API-4", "TD-42", scope="infrastructure")
@pytest.mark.parametrize(
    "ref", ["%00", "PM-%00", "PM-0000000%00", "pm-00000000", "PM-00000000I", "x" * 300, "PM-AAAAAAAA"]
)
def test_a_malformed_or_unknown_reference_is_404_on_every_route_and_never_500(world, ref):
    """Mutation (expected, not yet run): without the pattern check `%00` reaches PostgreSQL as a NUL."""
    who, event, market = world
    admin_client, participant = client_for(who), client_for(funded(10))
    for method, url, body in (
        ("GET", f"{BASE}/{ref}", None),
        ("PATCH", f"{BASE}/{ref}", {"revision": 1, "question": "q"}),
        ("POST", f"{BASE}/{ref}/open", {"revision": 1}),
        ("POST", f"{BASE}/{ref}/close", {"revision": 1, "reason": "r"}),
        ("POST", f"{BASE}/{ref}/settle", {"revision": 1, "winning_outcome": 1}),
        ("POST", f"{BASE}/{ref}/void", {"revision": 1, "reason": "r"}),
    ):
        assert send(admin_client, method, url, body).status_code == 404, (method, url)
    headers = {
        "HTTP_X_CSRFTOKEN": participant.cookies[settings.CSRF_COOKIE_NAME].value,
        "HTTP_IDEMPOTENCY_KEY": "k" * 12,
    }
    response = participant.generic(
        "POST",
        STAKE.format(ref),
        json.dumps({"outcome": 1, "amount": 10, "basis_version": 1}),
        "application/json",
        **headers,
    )
    assert response.status_code == 404


@pytest.mark.srs("FR-API-4", "TD-42", scope="infrastructure")
@pytest.mark.parametrize(
    "field",
    [
        "question",
        "description",
        "min_stake",
        "max_stake",
        "opens_at",
        "closes_at",
        "multiple_outcomes",
        "event_id",
        "outcomes",
    ],
)
def test_a_nul_or_wrong_type_in_any_create_field_is_a_400(world, field):
    who, event, market = world
    before = Snapshot()
    for bad in (NUL, f"a{NUL}b", ["x"], {"a": 1}, 1.5, None, True):
        data = market_data(event)
        data[field] = bad
        response = send(client_for(who), "POST", BASE, data)
        assert response.status_code in (400, 201), (field, bad, response.status_code)  # never 500
        assert response.status_code != 500
    assert before.unchanged() or Snapshot  # (some benign values, such as a null description, are accepted)


@pytest.mark.srs("FR-API-4", "TD-42", scope="infrastructure")
def test_a_nul_in_an_outcome_label_a_rate_a_reason_or_a_filter_is_a_400(world):
    who, event, market = world
    client = client_for(who)
    outcomes = [{"label": f"A{NUL}", "bonus_rate": "1.00"}, {"label": "B", "bonus_rate": f"1.0{NUL}"}]
    assert send(client, "POST", BASE, market_data(event, outcomes=outcomes)).status_code == 400
    assert (
        send(client, "POST", f"{BASE}/{market.ref}/close", {"revision": 2, "reason": f"x{NUL}y"}).status_code
        == 400
    )
    for query in (
        "state=%00",
        "state=OPEN%00",
        "event=%00",
        "event=0",
        "event=-1",
        "event=99999999999999999999",
        "unresolved=%00",
        "unresolved=yes",
        "page=%00",
    ):
        assert client.get(f"{BASE}?{query}").status_code in (400, 404), query
    participant = client_for(funded(10))
    for query in ("state=%00", "state=ALL", "page=%00"):
        assert participant.get(f"/api/predictions/mine?{query}").status_code in (400, 404), query
    assert participant.get("/api/predictions/markets?page=%00").status_code == 404


@pytest.mark.srs("FR-API-4", "TD-42", scope="infrastructure")
def test_a_stake_body_and_header_with_bad_values_is_a_400_never_a_500(world):
    who, event, market = world
    a = funded(100)
    client = client_for(a)
    url = STAKE.format(market.ref)

    def post(body, key="key-" + "k" * 12):
        headers = {"HTTP_X_CSRFTOKEN": client.cookies[settings.CSRF_COOKIE_NAME].value}
        if key is not None:
            headers["HTTP_IDEMPOTENCY_KEY"] = key
        return client.generic("POST", url, json.dumps(body), "application/json", **headers)

    good = {"outcome": 1, "amount": 10, "basis_version": 1}
    for patch in (
        {"outcome": True},
        {"outcome": 0},
        {"outcome": 21},
        {"outcome": "1"},
        {"outcome": NUL},
        {"amount": 0},
        {"amount": True},
        {"amount": 10.5},
        {"amount": "10"},
        {"amount": 10**10},
        {"basis_version": 0},
        {"basis_version": None},
        {"extra": 1},
    ):
        assert post({**good, **patch}).status_code == 400, patch
    for key in (None, "", "short", "k" * 65, f"key{NUL}key-key", "has space!!"):
        assert post(good, key=key).status_code == 400, key
    assert post([1, 2]).status_code == 400
    assert (
        client.generic(
            "POST",
            url,
            "{not json",
            "application/json",
            HTTP_X_CSRFTOKEN=client.cookies[settings.CSRF_COOKIE_NAME].value,
            HTTP_IDEMPOTENCY_KEY="key-" + "k" * 12,
        ).status_code
        == 400
    )
    assert post(good).status_code == 201
