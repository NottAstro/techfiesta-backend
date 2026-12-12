"""AT-TOP-05 (FR-TOP-11): the coins are the ones computed at initiation, whatever the rate becomes."""

from __future__ import annotations

import uuid

import pytest
from django.db import transaction

from apps.ledger import engine
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.topups.models import TopUp
from tests.festival.fest_helpers import admin_client, configured
from tests.ledger.helpers import sqlstate
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("AT-TOP-05", "FR-TOP-11")
def test_AT_TOP_05_a_rate_change_between_initiation_and_the_webhook_does_not_change_the_credit():
    """Mutation (expected, not yet run): `on_success` computing the coins from the current rate credits
    10,000, which fails this test (service layer); the composite key is the database layer (next test)."""
    admin = admin_client()
    configured(admin, {"topup_coins_per_rupee": 10})
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 50000)
    payment = tw.paying(client, shown["id"])
    configured(admin, {"topup_coins_per_rupee": 20})
    assert tw.capture(payment).status_code == 200
    row = TopUp.objects.get(ref=shown["id"])
    assert (row.coins, row.rate_coins_per_rupee) == (5000, 10)
    assert tw.balance_of(account) == 5000


@pytest.mark.srs("AT-TOP-05", "FR-TOP-11")
def test_AT_TOP_05_with_the_service_bypassed_a_credit_of_the_wrong_amount_is_refused_by_the_database():
    tw.open_topups(10)
    account = tw.participant()
    shown = tw.started(tw.signed_in(account), 50000)
    row = TopUp.objects.get(ref=shown["id"])
    with transaction.atomic():
        session = engine.lock(participants=[account.pk], actor=engine.Actor.system())
        wrong = session.credit(
            participant=account.pk,
            type=EntryType.TOPUP_CREDIT,
            amount=row.coins + 1,
            source=Source("topup", row.ref),
            correlation_id=uuid.uuid4(),
        )
    from apps.notifications.models import EmailLog

    mail = EmailLog.objects.create(
        recipient="x@example.com", template="topup_confirmed", trigger="test", correlation_id=uuid.uuid4()
    )
    state = sqlstate(
        "UPDATE topups_topup SET state = 'CREDITED', credit_entry_id = %s, confirmation_email_id = %s, "
        "resolved_at = statement_timestamp() WHERE id = %s",
        [wrong.id, mail.pk, row.pk],
    )
    assert state == "23503"  # topups_credit_entry_fk: (entry, payer, coins) must match
