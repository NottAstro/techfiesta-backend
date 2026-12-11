"""AT-PAY-04 / FR-PAY-7 (infrastructure scope: "no duplicate coins, confirmations or registrations" are
consumer
effects that 4.6b and 4.11a re-prove): the same webhook delivered three times is processed once (plan
PY-7)."""

from __future__ import annotations

import pytest

from apps.audit.models import AuditLog
from apps.payments.models import WebhookReceipt
from tests.payments import stub
from tests.payments.helpers import (
    capture_event,
    history,
    payer,
    receipts,
    refresh,
    signed_in,
    started,
    webhook,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("AT-PAY-04", "FR-PAY-7", scope="infrastructure")
def test_the_same_webhook_three_times_is_processed_once_and_each_delivery_gets_a_200(probe):
    """Mutation (expected, not yet run): without the unique event key a second receipt would be stored;
    without
    the state re-check under the payment lock the second delivery would meet the guard trigger (a 500)."""
    account = payer()
    payment = started(signed_in(account), stub.make_target(account.pk))
    body = capture_event(payment, event_id="evt_three_times")
    assert [webhook(body).status_code for _ in range(3)] == [200, 200, 200]
    payment = refresh(payment)
    assert payment.state == "SUCCESS" and history(payment) == ["INITIATED", "PENDING", "SUCCESS"]
    assert [r.outcome for r in receipts(payment)] == ["APPLIED"] and WebhookReceipt.objects.count() == 1
    assert stub.callbacks("success") == [("success", payment.ref)]  # one confirmation
    assert AuditLog.objects.filter(action="payments.state_changed", new_status="SUCCESS").count() == 1
    assert AuditLog.objects.filter(action="payments.webhook_received").count() == 1  # a replay writes no row


@pytest.mark.srs("AT-PAY-04", "FR-PAY-7", scope="infrastructure")
def test_two_event_ids_for_one_capture_have_one_effect(probe):
    account = payer()
    payment = started(signed_in(account), stub.make_target(account.pk))
    for event_id in ("evt_capture_a", "evt_capture_b"):
        assert webhook(capture_event(payment, event_id=event_id, payment_id="pay_one")).status_code == 200
    assert [r.outcome for r in receipts(refresh(payment))] == ["APPLIED", "DUPLICATE"]
    assert len(stub.callbacks("success")) == 1
