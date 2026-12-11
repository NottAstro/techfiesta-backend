# ruff: noqa: E501  (long docstrings and fixed SQL text)
"""AT-TOP-13 (FR-TOP-23, FR-API-26): the participant acknowledges the terms, exactly as shown."""

from __future__ import annotations

import pytest

from apps.ledger.models import LedgerEntry
from apps.topups.models import TopUp
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _quiet() -> bool:
    return not TopUp.objects.exists() and not LedgerEntry.objects.exists()


@pytest.mark.srs("AT-TOP-13", "FR-TOP-23")
@pytest.mark.parametrize("value", ["missing", False, "true", 1, None, "yes", [], {}])
def test_AT_TOP_13_terms_accepted_must_be_exactly_true(value):
    """Mutation (expected, not yet run): removing the acknowledgement check lets every one of these through."""
    tw.open_topups(10)
    client = tw.signed_in()
    body = tw.body_for(client, 10000)
    if value == "missing":
        del body["terms_accepted"]
    else:
        body["terms_accepted"] = value
    response = tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=tw.new_key())
    assert tw.refused(response)["errors"]
    assert _quiet()


@pytest.mark.srs("AT-TOP-13", "FR-TOP-23")
def test_AT_TOP_13_a_stale_terms_version_is_a_409_with_nothing_written():
    tw.open_topups(10)
    client = tw.signed_in()
    body = tw.refused(tw.initiate(client, 10000, terms_version=2), 409)
    assert "terms_version" in body["errors"]
    assert _quiet()


@pytest.mark.srs("AT-TOP-13", "FR-TOP-23", "FR-TOP-22")
def test_AT_TOP_13_a_changed_coin_expiry_is_a_409_naming_the_field():
    tw.open_topups(10)
    client = tw.signed_in()
    tw.set_settings(coin_expiry_at=tw.in_minutes(60 * 24))
    assert "coin_expiry_at" in tw.refused(tw.initiate(client, 10000, coin_expiry_at=None), 409)["errors"]
    stale = "2031-01-01T00:00:00+05:30"
    assert "coin_expiry_at" in tw.refused(tw.initiate(client, 10000, coin_expiry_at=stale), 409)["errors"]
    assert _quiet()
    assert tw.initiate(client, 10000).status_code == 201  # as shown


@pytest.mark.srs("AT-TOP-13", "FR-API-26", "FR-TOP-23")
def test_AT_TOP_13_the_201_returns_the_terms_that_were_acknowledged():
    tw.open_topups(10)
    client = tw.signed_in()
    expiry = tw.in_minutes(60 * 48)
    tw.set_settings(coin_expiry_at=expiry)
    shown = tw.started(client, 10000)
    row = tw.topup(shown["id"])
    assert (row.terms_version, row.disclosed_expiry_at) == (1, expiry)
    assert shown["terms"]["version"] == 1 and len(shown["terms"]["statements"]) == 4
    assert shown["terms"]["statements"][0].startswith("Coins are valid until ")


@pytest.mark.srs("AT-TOP-13", "FR-TOP-6")
def test_AT_TOP_13_a_rate_change_since_shown_is_a_409_with_the_coins_to_show_again():
    tw.open_topups(10)
    client = tw.signed_in()
    body = tw.refused(tw.initiate(client, 10000, expected_coins=500), 409)
    assert "expected_coins" in body["errors"]
    assert _quiet()
