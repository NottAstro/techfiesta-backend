# ruff: noqa: E501  (long docstrings and fixed SQL text)
"""AT-TOP-12 and AT-TOP-18 (FR-TOP-22, FR-TOP-12): the four disclosure statements, in the terms and in the email.

AT-TOP-12 is held at Partial: "the top-up screen must state" is Team A's screen (Phase 5); the API terms and the
email are proven here."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.notifications import templates
from apps.notifications.models import EmailLog
from tests.payments.helpers import deliver
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

STATEMENTS = (
    "Top-ups are non-refundable.",
    "Coins cannot be converted back into money.",
    "Redemption is subject to availability: items may run out of stock.",
)


@pytest.mark.srs("AT-TOP-12", "AT-TOP-18", "FR-TOP-22")
def test_AT_TOP_18_the_terms_carry_the_four_statements_with_the_expiry_date_when_set():
    tw.open_topups(10)
    client = tw.signed_in()
    expiry = timezone.now() + timedelta(days=30)
    tw.set_settings(coin_expiry_at=expiry)
    statements = tw.terms_of(client)["terms"]["statements"]
    assert len(statements) == 4
    stamp = timezone.localtime(expiry).strftime("%d %b %Y, %H:%M %Z")
    assert statements[0] == f"Coins are valid until {stamp} and have no value after that."
    assert tuple(statements[1:]) == STATEMENTS


@pytest.mark.srs("AT-TOP-12", "AT-TOP-18", "FR-TOP-22")
def test_AT_TOP_18_with_no_expiry_set_the_statement_says_the_organisers_may_set_one():
    tw.open_topups(10)
    statements = tw.terms_of(tw.signed_in())["terms"]["statements"]
    assert statements[0] == (
        "No expiry has been set yet. The organisers may set one, and coins have no value after it."
    )
    assert "may set one" in statements[0]


@pytest.mark.srs("AT-TOP-12", "AT-TOP-18", "FR-TOP-22", "FR-TOP-12")
def test_AT_TOP_12_the_email_carries_the_statements_the_expiry_at_send_time_and_the_four_facts():
    tw.open_topups(10)
    client = tw.signed_in()
    shown = tw.started(client, 50000)
    payment = tw.paying(client, shown["id"])
    expiry = timezone.now() + timedelta(days=10)
    tw.set_settings(coin_expiry_at=expiry)  # set after initiation: the email shows the setting at send time
    assert deliver(payment).status_code == 200
    text = templates.render(EmailLog.objects.get(template="topup_confirmed")).body
    for statement in STATEMENTS:
        assert statement in text
    assert "Coins are valid until " in text and "have no value after that." in text
    assert "subject to availability" in text
    for fact in ("Amount paid: Rs 500", "Coins credited: 5000", "Rate applied: 1 rupee = 10 coins", "TX-"):
        assert fact in text
