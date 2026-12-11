"""The "Top-up confirmed, with terms" email (TU-17; FR-TOP-12, 22; FR-CNT-13, 14, 15; ET-1, 6, 17)."""

from __future__ import annotations

import pytest

from apps.notifications import rendering, templates
from apps.notifications.models import EmailLog
from apps.topups import payable
from tests.festival.fest_helpers import admin_client
from tests.payments.helpers import deliver
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _credited(coin_expiry=None):
    tw.open_topups(10)
    if coin_expiry is not None:
        tw.set_settings(coin_expiry_at=coin_expiry)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 50000)
    payment = tw.paying(client, shown["id"])
    assert deliver(payment).status_code == 200
    return account, shown


@pytest.mark.srs("FR-TOP-12", "FR-CNT-14")
def test_the_email_is_queued_in_the_credit_transaction_and_names_the_four_facts():
    account, shown = _credited()
    row = EmailLog.objects.get(template="topup_confirmed")
    assert row.account_id == account.pk and row.recipient == account.email and row.trigger == "topup_credited"
    assert tw.topup(shown["id"]).confirmation_email_id == row.pk
    text = templates.render(row)
    assert "Amount paid: Rs 500" in text.body and "Coins credited: 5000" in text.body
    assert "Rate applied: 1 rupee = 10 coins" in text.body
    assert f"Your top-up {shown['id']} is confirmed." in text.body
    transaction_id = tw.topup(shown["id"]).credit_entry_id
    from apps.topups.selectors import entry_ref

    assert f"Transaction ID: {entry_ref(transaction_id)}" in text.body
    assert text.subject == "Techfiesta '26: your coin top-up is confirmed"


@pytest.mark.srs("FR-TOP-12")
def test_a_rolled_back_credit_leaves_no_email(monkeypatch):
    """Mutation (expected, not yet run): queueing the email with `on_commit` instead of in the transaction
    would leave an email behind a credit that never happened."""
    tw.open_topups(10)
    client = tw.signed_in()
    shown = tw.started(client, 10000)
    payment = tw.paying(client, shown["id"])

    def boom(*args, **kwargs):
        raise RuntimeError("planted after the email was queued")

    monkeypatch.setattr(payable.audit, "record", boom)
    refused = deliver(payment)  # the webhook answers an error, the gateway retries, nothing was committed
    assert refused.status_code >= 500
    assert not EmailLog.objects.filter(template="topup_confirmed").exists()
    assert tw.topup(shown["id"]).state == "AWAITING_PAYMENT"


@pytest.mark.srs("FR-CNT-13", scope="infrastructure")
def test_the_trigger_row_names_the_template_and_the_editor_lists_it():
    names = dict(templates.FR_CNT_13_TRIGGERS)
    assert names["Top-up confirmed, with terms"] == ("topup_confirmed",)
    assert "topup_confirmed" in templates.REGISTRY
    listing = admin_client().get("/api/admin/email-templates")
    assert listing.status_code == 200
    assert "topup_confirmed" in [row["key"] for row in listing.json()["results"]]


@pytest.mark.srs("FR-CNT-15", "FR-TOP-22")
def test_admin_text_that_drops_a_required_placeholder_is_refused_and_the_preview_uses_samples_only():
    spec = templates.REGISTRY["topup_confirmed"]
    required = set(spec.required_names)
    assert {"topup_id", "amount_paid", "coins_credited", "rate", "transaction_id"} <= required
    assert {"expiry_terms", "refund_terms", "conversion_terms", "availability_terms"} <= required
    problems = rendering.validate(spec, "Top-up", "Thanks {{ greeting }}.")
    assert problems  # every required placeholder is missing
    assert rendering.validate(spec, spec.subject, spec.body) == {}
    assert all(sample for sample in spec.sample_values().values())
