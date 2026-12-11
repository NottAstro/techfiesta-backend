# ruff: noqa: E501  (long docstrings and fixed SQL text)
"""AT-TOP-14 (FR-TOP-6; TU-6, adoption M-3): the per-participant maximum counts credited and awaiting top-ups,
by state and with no clock, and is judged under G3."""

from __future__ import annotations

import pytest

from apps.topups import expiry
from apps.topups.models import TopUp
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

MAX = 50000  # Rs 500


def _setup():
    tw.open_topups(10, topup_max_total_paise=MAX)
    account = tw.participant()
    return account, tw.signed_in(account)


@pytest.mark.srs("AT-TOP-14", "FR-TOP-6")
def test_AT_TOP_14_with_300_credited_a_further_300_is_refused_and_200_is_accepted():
    _, client = _setup()
    first = tw.started(client, 30000)
    tw.credit_now(first["id"])
    body = tw.refused(tw.initiate(client, 30000), 409)
    assert (
        "amount_paise" in body["errors"] and "200" in body["errors"]["amount_paise"]
    )  # the allowance is named
    assert TopUp.objects.count() == 1
    assert tw.initiate(client, 20000).status_code == 201
    assert tw.terms_of(client)["remaining_allowance_paise"] == 0


@pytest.mark.srs("AT-TOP-14", "FR-TOP-6")
def test_AT_TOP_14_an_open_unpaid_top_up_counts_against_the_maximum():
    """Mutation (expected, not yet run): dropping the awaiting count from the maximum lets the second one in."""
    _, client = _setup()
    tw.started(client, 30000)  # awaiting, never paid
    tw.started(client, 20000)
    assert "amount_paise" in tw.refused(tw.initiate(client, 10000), 409)["errors"]


@pytest.mark.srs("AT-TOP-14", "FR-TOP-6")
def test_AT_TOP_14_a_top_up_stops_counting_once_it_is_closed_unfulfilled(advance):
    _, client = _setup()
    old = tw.started(client, 50000)
    assert "amount_paise" in tw.refused(tw.initiate(client, 10000), 409)["errors"]  # by state, no clock
    advance(24 * 3600)
    assert expiry.expire_due().done == 1
    row = tw.topup(old["id"])
    assert (row.state, row.close_reason) == ("UNFULFILLED", "EXPIRED")
    advance(0)
    assert tw.initiate(client, 50000).status_code == 201


@pytest.mark.srs("AT-TOP-14", "FR-TOP-6")
def test_AT_TOP_14_with_no_maximum_there_is_no_bound_on_unpaid_top_ups():
    """ED-B6 dropped (adoption): an unlisted refusal. The limiter bounds growth, not a count of unpaid ones."""
    tw.open_topups(10)
    client = tw.signed_in()
    for _ in range(5):
        tw.started(client, 10000)
    assert TopUp.objects.count() == 5
