"""ED-C10 (owner decision of 17 December): a top-up captured in time that cannot be credited because of the
coin cut-off stays uncredited, stays listed for a refund outside the system, and the participant is emailed.
There is no refund code."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.ledger.models import LedgerEntry
from apps.notifications import templates
from apps.notifications.models import EmailLog
from apps.payments import reconcile
from apps.topups import crediting, expiry
from tests.payments.helpers import deliver, refresh
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

KEY = "topup_not_credited"


def _paying(account=None, amount: int = 10000):
    tw.open_topups(10)
    account = account or tw.participant()
    client = tw.signed_in(account)
    ref = tw.started(client, amount)["id"]
    return account, ref, tw.paying(client, ref)


def _cut_off() -> None:
    tw.set_settings(coin_expiry_at=timezone.now() - timedelta(seconds=1))


@pytest.mark.srs("FR-TOP-12", "FR-TOP-19c", scope="infrastructure")
def test_the_participant_is_emailed_once_and_nothing_is_credited_or_refunded():
    account, ref, payment = _paying()
    _cut_off()
    assert deliver(payment).status_code == 200
    assert deliver(payment).status_code == 200  # a redelivery adds nothing
    row = EmailLog.objects.get(template=KEY)
    assert row.account_id == account.pk
    body = templates.render(row).body
    assert ref in body and "Rs 100" in body and "could not be credited" in body
    assert "refund" in body
    assert not EmailLog.objects.filter(template="topup_confirmed").exists()
    assert not LedgerEntry.objects.filter(type=crediting.CREDIT).exists()
    assert tw.topup(ref).state == "UNFULFILLED"
    payment = refresh(payment)
    assert (payment.state, payment.applied_outcome) == ("SUCCESS", "NOT_APPLIED")
    items = reconcile.compare(
        flow="TOPUP", since=timezone.now() - timedelta(hours=1), until=timezone.now() + timedelta(hours=1)
    )
    assert [i.payment_ref for i in items if i.klass == "SUCCESS_NOT_APPLIED"] == [payment.ref]


@pytest.mark.srs("FR-TOP-12", scope="infrastructure")
def test_each_email_names_its_own_top_up():
    account, first_ref, first = _paying(amount=10000)
    _, second_ref, second = _paying(account, amount=20000)
    _cut_off()
    assert deliver(first).status_code == 200 and deliver(second).status_code == 200
    bodies = [templates.render(row).body for row in EmailLog.objects.filter(template=KEY).order_by("id")]
    assert [(first_ref in b, second_ref in b) for b in bodies] == [(True, False), (False, True)]


@pytest.mark.srs("FR-TOP-12", scope="infrastructure")
def test_a_credit_in_time_and_an_unpaid_top_up_closed_at_the_cut_off_send_no_such_email():
    _, _, paid = _paying()
    assert deliver(paid).status_code == 200
    _paying()
    _cut_off()
    assert expiry.expire_due().done == 1
    assert not EmailLog.objects.filter(template=KEY).exists()
