"""AT-PAY-05 / FR-PAY-11 (infrastructure scope: the held requirement's "entity stays unconfirmed" is each
payable's callback, proven per payable by the contract suite) and the jobs (plan section 6.4, PY-11; review
M-4):
the expiry job never waits, isolates errors and handles the late capture the same way the webhook does."""

from __future__ import annotations

import pytest
from django.conf import settings

from apps.audit.models import AuditLog
from apps.payments import jobs, registry, tasks
from apps.payments.models import Payment, WebhookReceipt
from tests.payments import stub
from tests.payments.helpers import (
    deliver,
    history,
    payer,
    receipts,
    refresh,
    signed_in,
    started,
)
from tests.payments.payable_contract import captured

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def make(handler_target=None, *, deadline: float | None = None):
    account = payer()
    target = stub.make_target(account.pk, expires_in_seconds=deadline)
    return account, target, started(signed_in(account), target)


@pytest.mark.srs("AT-PAY-05", "FR-PAY-11")
@pytest.mark.srs("AT-PAY-05", "FR-PAY-11", "infrastructure", scope="infrastructure")
def test_a_payment_past_its_timeout_expires_once_and_the_target_stays_unconfirmed(probe, advance):
    _, target, payment = make()
    assert jobs.expire_due().done == 0  # not due yet
    advance(31 * 60)
    report = jobs.expire_due()
    assert (report.done, report.errors) == (1, 0)
    payment = refresh(payment)
    assert (payment.state, payment.terminal_reason) == ("EXPIRED", "TIMEOUT") and history(payment)[
        -1
    ] == "EXPIRED"
    assert stub.callbacks("expired") == [("expired", payment.ref)] and stub.target_state(target) == "AWAITING"
    assert jobs.expire_due().done == 0 and len(stub.callbacks("expired")) == 1  # the second run does nothing
    [row] = AuditLog.objects.filter(action="payments.state_changed", new_status="EXPIRED")
    assert row.metadata["source"] == "EXPIRY_JOB" and row.actor_role == "SYSTEM"


@pytest.mark.srs("AT-PAY-05", "FR-PAY-11", "infrastructure", scope="infrastructure")
def test_an_initiated_payment_with_no_gateway_order_expires_too(probe, advance):
    from apps.payments.adapters import fake

    account = payer()
    target = stub.make_target(account.pk)
    fake.FAILURES["create_order"] = 1
    from tests.payments.helpers import initiate

    assert initiate(signed_in(account), target).status_code == 503
    advance(31 * 60)
    assert jobs.expire_due().done == 1
    assert Payment.objects.get().state == "EXPIRED"  # OQ-P3 (a): INITIATED may expire


@pytest.mark.srs("AT-PAY-05", "infrastructure", scope="infrastructure")
def test_both_deadline_sources_expire_with_their_own_reason_and_the_target_expires_only_on_its_own(
    probe, advance
):
    account = payer()
    client = signed_in(account)
    own = stub.make_target(account.pk, expires_in_seconds=300)
    plain = stub.make_target(account.pk)
    a, b = started(client, own), started(client, plain)
    advance(10 * 60)
    assert jobs.expire_due().done == 1  # only the target-deadline payment is due after ten minutes
    assert (refresh(a).terminal_reason, refresh(b).state) == ("TARGET_DEADLINE", "PENDING")
    assert stub.target_state(own) == "EXPIRED" and stub.target_state(plain) == "AWAITING"
    advance(40 * 60)
    assert jobs.expire_due().done == 1 and refresh(b).terminal_reason == "TIMEOUT"


@pytest.mark.srs("AT-PAY-05", "infrastructure", scope="infrastructure")
def test_an_unexpired_payment_is_untouched_and_the_timeout_setting_applies_to_the_next_payment(
    probe, advance
):
    from apps.festival.models import PlatformSettings

    PlatformSettings.objects.filter(pk=1).update(payment_pending_timeout_minutes=5)
    _, _, payment = make()
    advance(4 * 60)
    assert jobs.expire_due().done == 0 and refresh(payment).state == "PENDING"
    advance(6 * 60)
    assert jobs.expire_due().done == 1


@pytest.mark.srs("AT-PAY-05", "infrastructure", scope="infrastructure")
def test_a_failing_payment_does_not_stop_the_rest_and_is_counted_by_ref(probe, advance, caplog):
    _, _, bad = make()
    _, _, good = make()
    advance(40 * 60)

    class Broken(stub.StubPayable):
        def on_expired(self, *, lock, payment):
            if payment.ref == bad.ref:
                raise RuntimeError("boom")
            return super().on_expired(lock=lock, payment=payment)

    with registry.override({stub.TARGET_TYPE: Broken()}):
        report = jobs.expire_due()
    assert (report.done, report.errors, report.refs) == (1, 1, [bad.ref])
    assert (
        refresh(bad).state == "PENDING" and refresh(good).state == "EXPIRED"
    )  # the failed one rolled back whole
    assert bad.ref in caplog.text and "boom" not in caplog.text  # logged by ref, never the error's text


@pytest.mark.srs("AT-PAY-05", "infrastructure", scope="infrastructure")
def test_a_payable_that_is_not_ready_to_expire_is_skipped_and_a_missing_one_is_skipped_too(probe, advance):
    _, _, payment = make()
    advance(40 * 60)
    with registry.override({stub.TARGET_TYPE: stub.StubPayable(not_ready=frozenset({"expired"}))}):
        report = jobs.expire_due()
    assert (report.done, report.skipped, report.errors) == (0, 1, 0) and refresh(payment).state == "PENDING"
    with registry.override({}):
        assert jobs.expire_due().done == 0  # no payable registered: not even a candidate (fail closed)
    assert refresh(payment).state == "PENDING"


@pytest.mark.srs("AT-PAY-05", "infrastructure", scope="infrastructure")
def test_the_job_never_waits_on_a_busy_target(probe, advance):
    """A target another transaction holds is skipped (SKIP LOCKED); it is covered by the contract suite's
    captured SQL here and by race 3 against a real second connection."""
    _, _, payment = make()
    advance(40 * 60)
    sink, _ = captured(lambda: jobs.expire_due())
    assert any("SKIP LOCKED" in statement for statement in sink.statements)


@pytest.mark.srs("AT-PAY-05", "infrastructure", scope="infrastructure")
def test_the_beat_schedule_and_the_tasks_exist():
    schedule = {entry["task"]: entry["schedule"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
    assert schedule["payments.expire_due"] == 60.0 and schedule["payments.reprocess_received"] == 60.0
    assert tasks.expire_due() == 0 and tasks.reprocess_received() == 0


@pytest.mark.srs("FR-PAY-7", "infrastructure", scope="infrastructure")
def test_reprocess_received_decides_a_receipt_the_webhook_left_waiting(probe, advance):
    _, _, payment = make()
    with registry.override({stub.TARGET_TYPE: stub.StubPayable(not_ready=frozenset({"success"}))}):
        assert deliver(payment).status_code == 503  # RECEIVED, waiting
        advance(120)
        assert jobs.reprocess_received().skipped == 1  # still not ready: skipped, not an error
    assert receipts(payment)[0].outcome == "RECEIVED"
    advance(240)
    report = jobs.reprocess_received()
    assert (report.done, report.errors) == (1, 0)
    assert refresh(payment).state == "SUCCESS" and receipts(payment)[0].outcome == "APPLIED"
    assert jobs.reprocess_received().done == 0 and len(stub.callbacks("success")) == 1


def test_reprocess_ignores_a_receipt_that_is_still_young(probe):
    _, _, payment = make()
    with registry.override({stub.TARGET_TYPE: stub.StubPayable(not_ready=frozenset({"success"}))}):
        deliver(payment)
    assert (
        jobs.reprocess_received().done == 0 and WebhookReceipt.objects.filter(outcome="RECEIVED").count() == 1
    )
