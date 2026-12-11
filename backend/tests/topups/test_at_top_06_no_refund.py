"""AT-TOP-06 (FR-TOP-13) and AT-TOP-07 (FR-TOP-14): there is no refund and no conversion route, and nothing a
participant sends can move coins out."""

from __future__ import annotations

import re

import pytest
from django.urls import get_resolver

from apps.ledger.models import LedgerEntry
from apps.topups.models import TopUp
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

FORBIDDEN = re.compile(r"refund|payout|withdraw|cashout|cash-out|convert", re.IGNORECASE)


def _patterns(patterns, prefix=""):
    for entry in patterns:
        text = prefix + str(entry.pattern)
        if hasattr(entry, "url_patterns"):
            yield from _patterns(entry.url_patterns, text)
        else:
            yield text, getattr(entry, "name", None) or ""


@pytest.mark.srs("AT-TOP-06", "FR-TOP-13", "FR-API-24")
def test_AT_TOP_06_no_route_name_or_path_is_a_refund_payout_withdrawal_or_cash_out():
    for path, name in _patterns(get_resolver("config.urls").url_patterns):
        assert not FORBIDDEN.search(path), path
        assert not FORBIDDEN.search(name), name


@pytest.mark.srs("AT-TOP-06", "FR-TOP-13")
def test_AT_TOP_06_a_refund_shaped_body_to_every_participant_route_changes_nothing():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 10000)
    before = (TopUp.objects.count(), LedgerEntry.objects.count())
    shapes = ({"refund": True}, {"amount_paise": -10000}, {"action": "refund", "topup": shown["id"]})
    for url in (tw.INITIATE, tw.TERMS, f"/api/topups/{shown['id']}", f"/api/topups/{shown['id']}/refund"):
        for body in shapes:
            response = tw.post(client, url, body, HTTP_IDEMPOTENCY_KEY=tw.new_key())
            assert response.status_code in (400, 404, 405), (url, response.status_code)
    assert client.get(f"/api/topups/{shown['id']}/refund").status_code == 404
    assert (TopUp.objects.count(), LedgerEntry.objects.count()) == before
    assert tw.balance_of(account) == 0


@pytest.mark.srs("AT-TOP-07", "FR-TOP-14")
def test_AT_TOP_07_coins_or_a_negative_amount_to_initiation_is_a_400_without_an_echo():
    tw.open_topups(10)
    client = tw.signed_in()
    for extra in ({"coins": 500}, {"coins": -500}, {"amount_paise": -5000}):
        response = tw.post(
            client, tw.INITIATE, {**tw.body_for(client, 10000), **extra}, HTTP_IDEMPOTENCY_KEY=tw.new_key()
        )
        body = tw.refused(response)
        assert "500" not in response.content.decode() or "amount_paise" in body["errors"]
        assert "coins" not in body["errors"] or body["errors"]["coins"] == "Not a field of this request."
    assert not TopUp.objects.exists() and not LedgerEntry.objects.exists()
