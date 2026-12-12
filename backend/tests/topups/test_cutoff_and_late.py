# ruff: noqa: E501  (long docstrings and fixed SQL text)
"""The coin expiry and late captures (TU-11, TU-12, TU-13; B-3; adoption H-1 (ED-C10 interim) and M-4;
FR-TOP-19c, FR-TOP-22; SD-120 B3)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.ledger.models import LedgerEntry
from apps.notifications.models import EmailLog
from apps.payments import reconcile
from apps.payments.models import Payment
from apps.topups import crediting, expiry
from tests.payments.helpers import capture_event, deliver, receipts, refresh, webhook
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _credits() -> int:
    return LedgerEntry.objects.filter(type=crediting.CREDIT).count()


def _started(*, amount: int = 10000):
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    return account, client, tw.started(client, amount)


@pytest.mark.srs("FR-TOP-19c", "FR-TOP-22")
def test_initiation_after_the_coin_expiry_is_refused_with_coin_spending_closed():
    """B-3. Mutation (expected, not yet run): removing the cut-off check from `availability` sells coins that
    can never be spent."""
    tw.open_topups(10)
    client = tw.signed_in()
    tw.set_settings(coin_expiry_at=timezone.now() - timedelta(minutes=1))
    shown = tw.terms_of(client)
    assert shown["open"] is False and shown["closed_reason"] == "SPENDING_CLOSED"
    body = tw.refused(tw.initiate(client, 10000), 409, "COIN_SPENDING_CLOSED")
    assert body["ok"] is False
    assert _credits() == 0 and not LedgerEntry.objects.exists()


@pytest.mark.srs("FR-TOP-22", "FR-PAY-11")
def test_the_window_is_clamped_by_the_coin_expiry_and_the_database_proves_it():
    tw.open_topups(10)
    client = tw.signed_in()
    soon = timezone.now() + timedelta(minutes=10)  # the payment timeout is 30 minutes
    tw.set_settings(coin_expiry_at=soon)
    row = tw.topup(tw.started(client, 10000)["id"])
    assert row.expires_at == soon == row.disclosed_expiry_at
    tw.set_settings(coin_expiry_at=timezone.now() + timedelta(days=5))
    far = tw.topup(tw.started(client, 10000)["id"])
    assert far.expires_at - far.created_at == timedelta(minutes=30)
    # an unclamped row is refused by the database (topups_window)
    account = tw.participant()
    code, _ = tw.raw_topup(
        account,
        disclosed_expiry_at=timezone.now() + timedelta(minutes=10),
        expires_at=timezone.now() + timedelta(minutes=30),
    )
    assert code == "23514"


@pytest.mark.srs("FR-TOP-19c", "FR-PAY-3", scope="infrastructure")
def test_quote_refuses_when_the_expiry_moved_earlier_or_appeared_after_the_terms_were_shown():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    tw.set_settings(coin_expiry_at=timezone.now() + timedelta(days=2))
    earlier = tw.started(client, 10000)["id"]
    tw.set_settings(coin_expiry_at=timezone.now() + timedelta(days=1))  # moved earlier since shown
    assert tw.refused(tw.pay(client, earlier), 409, "RESERVATION_EXPIRED")
    tw.set_settings(coin_expiry_at=None)
    shown_none = tw.started(client, 10000)["id"]
    tw.set_settings(coin_expiry_at=timezone.now() + timedelta(days=3))  # none was shown, one is set now
    assert tw.refused(tw.pay(client, shown_none), 409, "RESERVATION_EXPIRED")
    assert Payment.objects.count() == 0


@pytest.mark.srs("FR-TOP-3", "FR-PAY-3", scope="infrastructure")
def test_quote_refuses_when_top_ups_closed_or_the_terms_were_re_versioned(monkeypatch):
    """Adoption M-4."""
    from apps.topups import payable

    _, client, shown = _started()
    tw.set_settings(topup_coins_per_rupee=None)  # the rate was cleared since: closed
    assert tw.refused(tw.pay(client, shown["id"]), 409, "RESERVATION_EXPIRED")
    tw.set_settings(topup_coins_per_rupee=10)
    assert tw.pay(client, shown["id"]).status_code == 201
    other = tw.started(client, 10000)
    monkeypatch.setattr(payable, "TERMS_VERSION", 2)
    assert tw.refused(tw.pay(client, other["id"]), 409, "RESERVATION_EXPIRED")


@pytest.mark.srs("FR-TOP-19c", "FR-TOP-9")
def test_a_capture_after_the_expiry_moved_earlier_is_not_credited_and_is_listed_for_follow_up():
    """ED-C10 (interim): never credit coins that can never be spent; the payment is SUCCESS and NOT_APPLIED."""
    account, client, shown = _started()
    payment = tw.paying(client, shown["id"])
    tw.set_settings(coin_expiry_at=timezone.now() - timedelta(seconds=1))
    assert deliver(payment).status_code == 200
    payment = refresh(payment)
    assert (payment.state, payment.applied_outcome, payment.applied_reason) == (
        "SUCCESS",
        "NOT_APPLIED",
        "COIN_SPENDING_CLOSED",
    )
    row = tw.topup(shown["id"])
    assert (row.state, row.close_reason, row.credit_entry_id) == ("UNFULFILLED", "SPENDING_CLOSED", None)
    assert _credits() == 0 and tw.balance_of(account) == 0
    assert not EmailLog.objects.filter(template="topup_confirmed").exists()
    items = reconcile.compare(
        flow="TOPUP", since=timezone.now() - timedelta(hours=1), until=timezone.now() + timedelta(hours=1)
    )
    assert [(i.klass, i.payment_ref) for i in items if i.klass == "SUCCESS_NOT_APPLIED"] == [
        ("SUCCESS_NOT_APPLIED", payment.ref)
    ]


@pytest.mark.srs("FR-PAY-11", "FR-TOP-19c")
def test_the_job_closes_every_awaiting_top_up_once_the_coin_expiry_has_passed():
    """Adoption H-1: later captures then fall under SD-120 B3 (LATE_CAPTURE), not the interim NOT_APPLIED."""
    account, client, shown = _started()
    payment = tw.paying(client, shown["id"])
    tw.set_settings(coin_expiry_at=timezone.now() - timedelta(seconds=1))
    assert expiry.expire_due().done == 1
    row = tw.topup(shown["id"])
    assert (row.state, row.close_reason) == ("UNFULFILLED", "SPENDING_CLOSED")
    assert refresh(payment).state == "EXPIRED"
    assert deliver(payment).status_code == 200
    assert [r.outcome for r in receipts(payment)] == ["LATE_CAPTURE"]
    assert _credits() == 0 and tw.balance_of(account) == 0


@pytest.mark.srs("FR-PAY-11", scope="infrastructure")
def test_a_capture_after_the_top_up_expired_is_a_late_capture_and_never_credited(advance):
    account, client, shown = _started()
    payment = tw.paying(client, shown["id"])
    advance(24 * 3600)
    assert deliver(payment).status_code == 200
    row = tw.topup(shown["id"])
    assert (row.state, row.close_reason) == ("UNFULFILLED", "EXPIRED")
    assert [r.outcome for r in receipts(payment)] == ["LATE_CAPTURE"]
    assert _credits() == 0 and tw.balance_of(account) == 0


@pytest.mark.srs("FR-PAY-11")
@pytest.mark.parametrize(
    ("event", "reason"), [("order.failed", "PAYMENT_FAILED"), ("payment.cancelled", "PAYMENT_CANCELLED")]
)
def test_a_failed_or_cancelled_payment_closes_the_top_up_and_a_new_payment_is_refused(event, reason):
    """TU-11: one gateway outcome closes the top-up; the participant starts a new one (SD-120 B6)."""
    _, client, shown = _started()
    payment = tw.paying(client, shown["id"])
    assert webhook(capture_event(payment, event=event, payment_id=None)).status_code == 200
    row = tw.topup(shown["id"])
    assert (row.state, row.close_reason) == ("UNFULFILLED", reason)
    assert tw.refused(tw.pay(client, shown["id"]), 409, "RESERVATION_EXPIRED")
    assert Payment.objects.count() == 1 and _credits() == 0
