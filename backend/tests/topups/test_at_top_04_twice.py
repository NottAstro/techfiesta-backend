"""AT-TOP-04 (FR-TOP-10): the same confirmation twice credits once."""

from __future__ import annotations

import uuid

import pytest
from django.db import transaction

from apps.audit.models import AuditLog
from apps.ledger.models import LedgerEntry
from apps.notifications.models import EmailLog
from apps.payments import api, registry
from apps.payments.payables import NotApplied, Purpose
from apps.topups import crediting
from tests.payments.helpers import capture_event, deliver, receipts, refresh, webhook
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _credits() -> int:
    return LedgerEntry.objects.filter(type=crediting.CREDIT).count()


@pytest.mark.srs("AT-TOP-04", "FR-TOP-10")
def test_AT_TOP_04_the_same_webhook_three_times_is_one_credit_one_email_one_audit_row():
    """Mutation (expected, not yet run): removing the handler's state re-check still leaves the core calling
    `on_success` once (DUPLICATE_CAPTURE is classified first), and the ledger key is the later layer."""
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 20000)
    payment = tw.paying(client, shown["id"])
    body = capture_event(payment, event_id="evt_same_one")
    assert [webhook(body).status_code for _ in range(3)] == [200, 200, 200]
    assert _credits() == 1 and tw.balance_of(account) == 2000
    assert EmailLog.objects.filter(template="topup_confirmed").count() == 1
    assert AuditLog.objects.filter(action="topups.credited").count() == 1
    assert refresh(payment).state == "SUCCESS"


@pytest.mark.srs("AT-TOP-04", "FR-TOP-10")
def test_AT_TOP_04_a_second_capture_event_is_a_duplicate_and_credits_nothing():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 20000)
    payment = tw.paying(client, shown["id"])
    assert deliver(payment).status_code == 200
    assert deliver(payment).status_code == 200  # another gateway payment id, another event id
    assert _credits() == 1 and tw.balance_of(account) == 2000
    assert sorted(r.outcome for r in receipts(payment)) == ["APPLIED", "DUPLICATE_CAPTURE"]


@pytest.mark.srs("AT-TOP-04", "FR-TOP-10")
def test_AT_TOP_04_a_direct_second_on_success_call_answers_not_applied_and_writes_nothing():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 20000)
    payment = tw.paying(client, shown["id"])
    assert deliver(payment).status_code == 200
    handler = registry.get("TOPUP")
    view = api.succeeded_payment(target_type="TOPUP", target_id=payment.target_id)
    before = (_credits(), EmailLog.objects.count(), AuditLog.objects.count())
    with transaction.atomic():
        lock = handler.acquire(
            target_id=payment.target_id, purpose=Purpose.CONFIRM, actor_id=None, skip_locked=False
        )
        result = handler.on_success(lock=lock, payment=view)
    assert result == NotApplied("TOPUP_NOT_AWAITING")
    assert (_credits(), EmailLog.objects.count(), AuditLog.objects.count()) == before
    assert uuid.UUID(str(view.correlation_id))
