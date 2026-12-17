"""A verified capture notice that can never be processed stops holding its payment open after a bound, and
stays visible to an Admin in reconciliation (owner decision 16 defers for a notice; not for ever)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import transaction

from apps.payments import api, clock, jobs, notices, reconcile, registry
from apps.payments.payables import PayableMisuse, Purpose
from tests.payments import stub
from tests.payments.helpers import deliver, payer, receipts, refresh, signed_in, started

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.srs("FR-PAY-11", "FR-PAY-7", "FR-PAY-10", scope="infrastructure"),
]
HOUR = 3600
EXPIRES_IN = 600


@pytest.fixture
def pending(probe):
    account = payer()
    target = stub.make_target(account.pk, expires_in_seconds=EXPIRES_IN)
    return account, target, started(signed_in(account), target)


def stuck(payment):
    """The notice is stored; Tx-P cannot run (503), so the receipt stays RECEIVED."""
    with registry.override({stub.TARGET_TYPE: stub.StubPayable(not_ready=frozenset({"success"}))}):
        assert deliver(payment).status_code == 503


class Broken(stub.StubPayable):
    """A payable whose confirmation raises every time (a missing ledger session, say)."""

    def acquire(self, **kwargs):
        if kwargs["purpose"] is Purpose.CONFIRM:
            raise PayableMisuse("The ledger session of this confirmation is missing or no longer live.")
        return super().acquire(**kwargs)


def compare(*, hours: int) -> set[tuple[str, str | None]]:
    items = reconcile.compare(
        flow="ACCOMMODATION",
        since=clock.now() - timedelta(hours=hours),
        until=clock.now() + timedelta(hours=1),
    )
    return {(item.klass, item.payment_ref) for item in items}


def limit() -> int:
    return EXPIRES_IN + int(notices.GIVE_UP_AFTER.total_seconds())


def test_the_notice_still_holds_the_payment_open_just_inside_the_bound(pending, advance):
    account, target, payment = pending
    stuck(payment)
    advance(limit() - HOUR)
    assert jobs.expire_due().done == 0 and refresh(payment).state == "PENDING"


def test_a_notice_that_always_fails_stops_holding_its_payment_and_is_listed(pending, advance, caplog):
    account, target, payment = pending
    stuck(payment)
    advance(limit() + HOUR)
    with registry.override({stub.TARGET_TYPE: Broken()}):
        assert jobs.reprocess_received().errors == 1
        assert jobs.expire_due().done == 1
    assert refresh(payment).state == "EXPIRED"
    assert [r.outcome for r in receipts(payment)] == ["RECEIVED"]  # the money trail is kept undecided
    assert len(stub.callbacks("expired")) == 1 and stub.callbacks("success") == []
    assert any(payment.ref in r.getMessage() and r.levelname == "ERROR" for r in caplog.records)
    # listed even by a run whose window starts after the notice arrived
    assert ("UNPROCESSED_RECEIPT", payment.ref) in compare(hours=1)


def test_a_notice_decided_after_the_bound_is_a_listed_late_capture_and_confirms_nothing(pending, advance):
    account, target, payment = pending
    stuck(payment)
    advance(limit() + HOUR)
    assert jobs.expire_due().done == 1
    assert jobs.reprocess_received().done == 1
    assert [r.outcome for r in receipts(payment)] == ["LATE_CAPTURE"]
    assert refresh(payment).state == "EXPIRED" and stub.callbacks("success") == []
    assert ("LATE_CAPTURE", payment.ref) in compare(hours=48)


def test_the_targets_own_expiry_is_not_held_for_ever_either(pending, advance, probe):
    account, target, payment = pending
    stuck(payment)
    advance(limit() + HOUR)
    with transaction.atomic():
        lock = probe.acquire(target_id=target, purpose=Purpose.CLOSE, actor_id=None, skip_locked=True)
        api.close_open(
            lock=lock,
            to_state="EXPIRED",
            reason="TARGET_EXPIRED",
            actor_id=None,
            correlation_id=payment.correlation_id,
            skip_locked=True,
        )
    assert refresh(payment).state == "EXPIRED"
