"""Hostile and malformed input never reaches a 500 (4.4a plan section 10; 4.3 L-1, 4.2a M1): a NUL and other
control characters, a naive time, out-of-range years, wrong JSON types, and the paginator's own parameters."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.festival.models import PlatformSettings
from tests.festival.fest_helpers import CONFIG, admin_client, client_for, configure, make_account, refused

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

BAD_EXPIRIES = [
    "2030-01-01T10:00:00",  # naive: no offset
    "2030-01-01",  # a date, not an instant
    "1999-12-31T23:59:59+00:00",
    "2100-01-01T00:00:00+00:00",
    "0001-01-01T00:00:00+00:00",
    "9999-12-31T23:59:59+00:00",
    "2030-01-01T10:00:00+05:30\x00",
    "\x002030-01-01T10:00:00+05:30",
    "2030-01-01T10:00:00+05:30\n",
    "2030-13-01T10:00:00+05:30",
    "2030-01-01T25:00:00+05:30",
    "not a time",
    "",
    "2030-01-01T10:00:00+99:99",
    5,
    True,
    ["2030-01-01T10:00:00+05:30"],
    {"at": "2030-01-01T10:00:00+05:30"},
]
BAD_MINUTES = [0, -1, 525_601, True, False, "5", 1.5, 5.0, None, [5], {"n": 5}]


@pytest.mark.srs("FR-TOP-20", "FR-API-5", scope="infrastructure")
@pytest.mark.parametrize("value", BAD_EXPIRIES, ids=repr)
def test_a_bad_coin_expiry_is_a_field_error_never_a_500(value):
    client = admin_client()
    response = configure(client, {"coin_expiry_at": value}, reason="Bad value")
    assert "coin_expiry_at" in refused(response)["errors"]
    assert (
        PlatformSettings.objects.get().coin_expiry_at is None and PlatformSettings.objects.get().version == 1
    )


@pytest.mark.srs("FR-TOP-20", "FR-API-5", scope="infrastructure")
@pytest.mark.parametrize("value", BAD_MINUTES, ids=repr)
def test_a_bad_hold_expiry_is_a_field_error_never_a_500(value):
    client = admin_client()
    response = configure(client, {"redemption_hold_expiry_minutes": value}, reason="Bad value")
    assert "redemption_hold_expiry_minutes" in refused(response)["errors"]
    assert PlatformSettings.objects.get().redemption_hold_expiry_minutes == 10


@pytest.mark.srs("FR-API-7", scope="infrastructure")
def test_the_paginator_parameters_never_give_a_500():
    client = client_for(make_account(Role.PARTICIPANT))
    assert client.get("/api/coins/history?page=%00").status_code == 404  # not a page number
    assert client.get("/api/coins/history?page=abc").status_code == 404
    assert client.get("/api/coins/history?page=99").status_code == 404
    assert client.get("/api/coins/history?page_size=%00").status_code == 200  # falls back to the default
    assert client.get("/api/coins/history?page_size=abc").status_code == 200
    assert client.get("/api/coins/history?page_size=999999").status_code == 200  # capped at 200
    assert CONFIG == "/api/admin/config"
