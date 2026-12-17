"""ED-C10 (owner decision of 17 December): a top-up captured in time that cannot be credited because of the
coin cut-off stays uncredited, stays listed for a refund outside the system, and the participant is emailed.
There is no refund code. The same email, once per top-up, covers every other way a paid top-up ends
uncredited: a late capture, a top-up resolved before its capture, and a capture only reconciliation finds."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.ledger.models import LedgerEntry
from apps.notifications import templates
from apps.notifications.models import EmailLog
from apps.payments import jobs, reconcile
from apps.payments.adapters import fake_simulator as sim
from apps.reconciliation import runs
from apps.topups import crediting, expiry, payable
from apps.topups.models import TopUp
from tests.festival.fest_helpers import make_account
from tests.payments.helpers import capture_event, deliver, receipts, refresh, webhook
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


# --- every other way a paid top-up ends uncredited ----------------------------------------------------


def _boom(*args, **kwargs):
    raise RuntimeError("the outbox is down")


def _assert_told_once(account, ref: str) -> None:
    row = EmailLog.objects.get(template=KEY)
    assert row.account_id == account.pk and row.trigger == KEY
    body = templates.render(row).body
    assert ref in body and "Rs 100" in body and "could not be credited" in body
    assert "had already closed" in body
    assert not LedgerEntry.objects.filter(type=crediting.CREDIT).exists()
    assert tw.topup(ref).state == "UNFULFILLED"


def _redeliver_late(payment) -> None:
    """The same event twice, then the same gateway payment under a new event id."""
    event = capture_event(payment, payment_id="pay_late", event_id="evt_late_1")
    assert webhook(event).status_code == 200 and webhook(event).status_code == 200
    assert deliver(payment, payment_id="pay_late", event_id="evt_late_2").status_code == 200
    assert [r.outcome for r in receipts(payment)][-2:] == ["LATE_CAPTURE", "LATE_CAPTURE"]


def _by_payments_job(payment) -> None:
    assert jobs.expire_due().done == 1


def _by_topups_job_at_the_cut_off(payment) -> None:
    _cut_off()
    assert expiry.expire_due().done == 1


def _by_the_capture_itself(payment) -> None:
    pass  # the deadline has passed and no job ran: Tx-P expires first


def _by_gateway_failure(payment) -> None:
    assert webhook(capture_event(payment, event="order.failed", payment_id=None)).status_code == 200


def _by_gateway_cancellation(payment) -> None:
    assert webhook(capture_event(payment, event="payment.cancelled", payment_id=None)).status_code == 200


@pytest.mark.srs("FR-TOP-12", scope="infrastructure")
@pytest.mark.parametrize(
    ("close", "lapse"),
    [
        (_by_payments_job, True),
        (_by_topups_job_at_the_cut_off, False),
        (_by_the_capture_itself, True),
        (_by_gateway_failure, False),
        (_by_gateway_cancellation, False),
    ],
)
def test_a_late_capture_emails_the_participant_once(advance, close, lapse):
    account, ref, payment = _paying()
    if lapse:
        advance(24 * 3600)
    close(payment)
    assert not EmailLog.objects.filter(template=KEY).exists()  # nothing was paid yet
    _redeliver_late(payment)
    _assert_told_once(account, ref)


@pytest.mark.srs("FR-TOP-12", scope="infrastructure")
def test_a_capture_for_a_top_up_already_closed_while_its_payment_is_open_emails_once():
    account, ref, payment = _paying()
    TopUp.objects.filter(ref=ref).update(
        state="UNFULFILLED", close_reason="EXPIRED", resolved_at=timezone.now()
    )
    assert deliver(payment, payment_id="pay_x").status_code == 200
    assert deliver(payment, payment_id="pay_x").status_code == 200
    assert refresh(payment).applied_reason == "TOPUP_NOT_AWAITING"
    _assert_told_once(account, ref)


@pytest.mark.srs("FR-TOP-12", scope="infrastructure")
def test_a_late_capture_with_another_amount_is_left_to_reconciliation(advance):
    """The email states the top-up's amount as received, so a mismatched capture does not send it."""
    _, _, payment = _paying()
    advance(24 * 3600)
    assert deliver(payment, amount=payment.amount_paise - 100).status_code == 200
    assert not EmailLog.objects.filter(template=KEY).exists()


def _run_reconciliation() -> None:
    admin = make_account(Role.ADMIN)
    run = runs.request_run(
        flow="TOPUP", scope="FULL", hours=None, actor_id=admin.pk, correlation_id=uuid.uuid4()
    )
    assert runs.execute(run.pk) == "DONE"


@pytest.mark.srs("FR-TOP-12", scope="infrastructure")
def test_a_reconciliation_run_that_finds_a_missed_capture_of_an_ended_payment_emails_once(advance):
    account, ref, payment = _paying()
    advance(24 * 3600)
    assert jobs.expire_due().done == 1
    sim.capture(gateway_order_id=payment.gateway_order_id, gateway_payment_id="pay_missed")  # no webhook
    _run_reconciliation()
    _run_reconciliation()
    _assert_told_once(account, ref)
    assert deliver(payment, payment_id="pay_missed").status_code == 200  # the webhook turns up later
    _assert_told_once(account, ref)


@pytest.mark.srs("FR-TOP-12", scope="infrastructure")
def test_a_reconciliation_run_sends_nothing_for_an_open_payment_an_admin_can_still_apply():
    _, _, payment = _paying()
    sim.capture(gateway_order_id=payment.gateway_order_id, gateway_payment_id="pay_missed")
    _run_reconciliation()
    assert not EmailLog.objects.filter(template=KEY).exists()


@pytest.mark.srs("FR-TOP-12", scope="infrastructure")
def test_an_admin_applying_a_capture_made_after_the_deadline_emails_once(advance):
    account, ref, payment = _paying()
    late = timezone.now() + timedelta(hours=2)
    sim.capture(gateway_order_id=payment.gateway_order_id, at=late, force=True)
    advance(3 * 3600)
    admin = make_account(Role.ADMIN)
    result = reconcile.apply_missed(
        payment_ref=payment.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="check"
    )
    assert result.outcome == "LATE_CAPTURE"
    _assert_told_once(account, ref)


@pytest.mark.srs("FR-TOP-12", scope="infrastructure")
def test_a_late_capture_left_received_is_emailed_by_the_reprocessing_job(advance, monkeypatch):
    account, ref, payment = _paying()
    advance(24 * 3600)
    monkeypatch.setattr(jobs, "REPROCESS_AFTER", timedelta(0))
    with monkeypatch.context() as broken:
        broken.setattr(payable, "queue_email", _boom)
        assert deliver(payment).status_code >= 500
    assert [r.outcome for r in receipts(payment)] == ["RECEIVED"]  # the email is part of the transaction
    assert refresh(payment).state == "PENDING" and not EmailLog.objects.filter(template=KEY).exists()
    assert jobs.reprocess_received().done == 1
    _assert_told_once(account, ref)
