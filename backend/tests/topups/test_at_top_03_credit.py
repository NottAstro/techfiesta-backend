"""AT-TOP-03 (FR-TOP-5, 7, 9): coins are credited by a verified payment, and only by one."""

from __future__ import annotations

import pytest

from apps.accounts.models import AccountState
from apps.audit.models import AuditLog
from apps.ledger.models import LedgerEntry
from apps.notifications.models import EmailLog
from apps.payments.models import Payment
from apps.topups import crediting
from apps.topups.models import TopUp
from tests.payments.helpers import refresh
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("AT-TOP-03", "FR-TOP-7", "FR-TOP-9", "FR-TOP-5")
def test_AT_TOP_03_a_captured_payment_credits_the_stored_coins_once_with_an_email():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 50000)
    payment = tw.paying(client, shown["id"])
    assert tw.capture(payment).status_code == 200
    assert refresh(payment).state == "SUCCESS" and refresh(payment).applied_outcome == "APPLIED"
    row = TopUp.objects.get(ref=shown["id"])
    assert row.state == "CREDITED" and row.credit_entry_id is not None and row.resolved_at is not None
    credit = LedgerEntry.objects.get(pk=row.credit_entry_id)
    assert credit.type == crediting.CREDIT and credit.amount == 5000 and credit.balance_effect == 5000
    assert tw.balance_of(account) == 5000
    detail = client.get(f"/api/topups/{shown['id']}").json()["topup"]
    assert detail["state"] == "CREDITED" and detail["transaction_id"] == credit.ref
    assert detail["payment"] == {"id": payment.ref, "state": "SUCCESS", "confirmed": True}
    assert EmailLog.objects.filter(template="topup_confirmed", account=account).count() == 1
    assert row.confirmation_email_id == EmailLog.objects.get(template="topup_confirmed").pk
    assert AuditLog.objects.filter(action="topups.credited", target_id=shown["id"]).count() == 1


@pytest.mark.srs("AT-TOP-03", "FR-TOP-5")
def test_AT_TOP_03_a_suspended_payer_is_still_credited_because_money_was_received():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 10000)
    payment = tw.paying(client, shown["id"])
    type(account).objects.filter(pk=account.pk).update(state=AccountState.SUSPENDED)  # TU-7: SD-115
    assert tw.capture(payment).status_code == 200
    assert TopUp.objects.get(ref=shown["id"]).state == "CREDITED"
    assert tw.balance_of(account) == 1000


@pytest.mark.srs("AT-TOP-03", "FR-TOP-5")
def test_AT_TOP_03_an_account_that_is_not_active_cannot_start_a_top_up():
    from apps.core.errors import ApiError
    from apps.topups import initiation

    tw.open_topups(10)
    account = tw.participant()
    type(account).objects.filter(pk=account.pk).update(state=AccountState.SUSPENDED)
    request = initiation.parse_request(
        {
            "amount_paise": 10000,
            "expected_coins": 1000,
            "terms_version": 1,
            "terms_accepted": True,
            "coin_expiry_at": None,
        }
    )
    import uuid

    with pytest.raises(ApiError) as refused:
        initiation.initiate(
            payer_id=account.pk, request=request, idempotency_key=tw.new_key(), correlation_id=uuid.uuid4()
        )
    assert refused.value.status == 403 and str(refused.value.code) == "ACCOUNT_NOT_ACTIVE"
    assert not TopUp.objects.exists() and not LedgerEntry.objects.exists()


@pytest.mark.srs("AT-TOP-03", "FR-TOP-9")
def test_AT_TOP_03_no_participant_input_credits_anything_there_is_no_success_parameter():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 10000)
    before = (LedgerEntry.objects.count(), Payment.objects.count())
    for body in ({"status": "SUCCESS"}, {"paid": True}, {"coins": 99999}, {"transaction_id": "TX-ABCDEFGH"}):
        response = tw.post(
            client, tw.INITIATE, {**tw.body_for(client, 10000), **body}, HTTP_IDEMPOTENCY_KEY=tw.new_key()
        )
        assert response.status_code == 400
    for method in ("put", "patch", "delete"):
        response = getattr(client, method)(f"/api/topups/{shown['id']}")
        assert response.status_code in (403, 405), (method, response.status_code)
    assert client.get("/api/topups/terms?paid=true&status=SUCCESS").status_code == 200
    assert TopUp.objects.get(ref=shown["id"]).state == "AWAITING_PAYMENT"
    assert (LedgerEntry.objects.count(), Payment.objects.count()) == before
    assert tw.balance_of(account) == 0
