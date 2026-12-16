"""AT-TOP-01 (FR-TOP-3): while the conversion rate is unset, top-ups are refused and the terms say so."""

from __future__ import annotations

import pytest

from apps.ledger.models import LedgerEntry
from apps.topups.models import TopUp
from tests.festival.fest_helpers import admin_client, configured, refused
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _nothing_written() -> bool:
    return not TopUp.objects.exists() and not LedgerEntry.objects.exists()


@pytest.mark.srs("AT-TOP-01", "FR-TOP-3")
def test_AT_TOP_01_with_no_rate_the_terms_are_closed_and_initiation_is_refused():
    client = tw.signed_in()
    shown = tw.terms_of(client)
    assert shown["open"] is False and shown["closed_reason"] == "RATE_UNSET" and shown["rate"] is None
    response = tw.post(
        client,
        tw.INITIATE,
        {
            "amount_paise": 10000,
            "expected_coins": 100,
            "terms_version": shown["terms"]["version"],
            "terms_accepted": True,
            "coin_expiry_at": None,
        },
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    body = refused(response, 409)
    assert "topups" in body["errors"]
    assert _nothing_written()


@pytest.mark.srs("FR-TOP-2")
@pytest.mark.srs("AT-TOP-01", "FR-TOP-3")
def test_AT_TOP_01_setting_the_rate_opens_and_clearing_it_closes_again():
    admin, client = admin_client(), tw.signed_in()
    configured(admin, {"topup_coins_per_rupee": 10})
    shown = tw.terms_of(client)
    assert (
        shown["open"] is True
        and shown["closed_reason"] is None
        and shown["rate"] == {"rupees": 1, "coins": 10}
    )
    assert tw.initiate(client, 10000).status_code == 201
    configured(admin, {"topup_coins_per_rupee": None})
    shown = tw.terms_of(client)
    assert shown["open"] is False and shown["closed_reason"] == "RATE_UNSET"
    before = (TopUp.objects.count(), LedgerEntry.objects.count())
    refused(tw.initiate(client, 10000, expected_coins=100), 409)
    assert (TopUp.objects.count(), LedgerEntry.objects.count()) == before
