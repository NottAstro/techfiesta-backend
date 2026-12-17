"""Reconciliation (plan section 6.4; FR-PAY-10, FR-ANL-16, FR-ANL-17; owner decisions SD-120 OQ-P1 (a)):
`compare()` classifies each discrepancy against the fake gateway, and `apply_missed()` is an Admin-applied,
audited service (no route) that never applies a capture the gateway made late."""

from __future__ import annotations

import io
from datetime import timedelta

import pytest
from django.core.management import call_command

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.payments import clock, jobs, reconcile
from apps.payments.adapters import fake
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from tests.festival.fest_helpers import make_account
from tests.payments import stub
from tests.payments.helpers import deliver, history, payer, receipts, refresh, signed_in, started

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
FLOW = "ACCOMMODATION"


def compare() -> set[tuple[str, str | None]]:
    items = reconcile.compare(
        flow=FLOW, since=clock.now() - timedelta(days=1), until=clock.now() + timedelta(days=1)
    )
    return {(item.klass, item.payment_ref) for item in items}


def another_payment() -> Payment:
    account = payer()
    return started(signed_in(account), stub.make_target(account.pk))


@pytest.fixture
def pending(probe):
    account = payer()
    return started(signed_in(account), stub.make_target(account.pk))


@pytest.mark.srs("FR-PAY-10", "infrastructure", scope="infrastructure")
def test_a_capture_whose_webhook_never_came_is_gateway_only_and_a_success_the_gateway_lacks_is_system_only(
    pending,
):
    sim.capture(gateway_order_id=pending.gateway_order_id)  # the payer paid; no webhook arrived
    assert compare() == {("GATEWAY_ONLY", pending.ref)}
    other = another_payment()
    assert deliver(other).status_code == 200  # SUCCESS by webhook ...
    assert ("SYSTEM_ONLY", other.ref) in compare()  # ... that the gateway never captured


@pytest.mark.srs("FR-PAY-10", "infrastructure", scope="infrastructure")
def test_a_confirmed_payment_that_both_sides_agree_on_is_not_an_item(pending):
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_agree")
    assert deliver(pending, payment_id="pay_agree").status_code == 200
    assert compare() == set()


@pytest.mark.srs("FR-PAY-10", "infrastructure", scope="infrastructure")
def test_amount_mismatches_duplicate_captures_and_stuck_pending_are_listed(pending, advance):
    sim.capture(
        gateway_order_id=pending.gateway_order_id,
        gateway_payment_id="pay_a",
        amount_paise=pending.amount_paise,
    )
    assert deliver(pending, payment_id="pay_a").status_code == 200
    assert deliver(pending, payment_id="pay_b").status_code == 200  # DUPLICATE_CAPTURE receipt
    assert ("DUPLICATE_CAPTURE", pending.ref) in compare()
    second = another_payment()
    assert deliver(second, amount=second.amount_paise - 1).status_code == 200
    assert ("AMOUNT_MISMATCH", second.ref) in compare()
    third = another_payment()
    advance(31 * 60)  # past its timeout, before the job ran
    assert ("STUCK_PENDING", third.ref) in compare()


@pytest.mark.srs("FR-PAY-10", "infrastructure", scope="infrastructure")
def test_refunds_disputes_order_mismatches_and_unprocessed_receipts_are_listed(pending, advance):
    for event in ("payment.refunded", "payment.disputed"):
        body = sim.event_body(
            event=event,
            order_id=pending.gateway_order_id,
            payment_id="pay_r",
            receipt=pending.ref,
            amount=pending.amount_paise,
        )
        from tests.payments.helpers import webhook

        webhook(body)
    deliver(pending, order_id="order_other")
    found = compare()
    assert {("REFUNDED", pending.ref), ("DISPUTED", pending.ref), ("ORDER_MISMATCH", pending.ref)} <= found
    from apps.payments import registry

    waiting = another_payment()
    with registry.override({stub.TARGET_TYPE: stub.StubPayable(not_ready=frozenset({"success"}))}):
        deliver(waiting)
    advance(11 * 60)
    assert ("UNPROCESSED_RECEIPT", waiting.ref) in compare()


@pytest.mark.srs("FR-PAY-10", "infrastructure", scope="infrastructure")
def test_a_webhook_that_commits_between_the_fetch_and_the_snapshot_never_makes_a_false_item(
    pending, monkeypatch
):
    """Race 5, deterministically: the gateway list is read first; the webhook lands before the snapshot."""
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_race")
    real = fake.FakeAdapter.list_payments

    def list_then_webhook(self, **kwargs):
        listed = real(self, **kwargs)
        deliver(pending, payment_id="pay_race")  # commits after the gateway was read, before the snapshot
        return listed

    monkeypatch.setattr(fake.FakeAdapter, "list_payments", list_then_webhook)
    assert compare() == set()  # no false GATEWAY_ONLY


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_apply_missed_is_admin_only_audited_and_applies_through_the_normal_path(pending):
    admin = make_account(Role.ADMIN)
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_missed")
    import uuid

    result = reconcile.apply_missed(
        payment_ref=pending.ref,
        actor_id=admin.pk,
        correlation_id=uuid.uuid4(),
        reason="The webhook was missed",
    )
    assert result.outcome == "APPLIED"
    payment = refresh(pending)
    assert (
        payment.state == "SUCCESS"
        and payment.gateway_payment_id == "pay_missed"
        and payment.applied_outcome == "APPLIED"
    )
    [receipt] = receipts(payment)
    assert (
        receipt.source == "RECONCILIATION"
        and receipt.signature is None
        and receipt.event_key == "recon:pay_missed"
    )
    assert history(payment) == ["INITIATED", "PENDING", "SUCCESS"] and len(stub.callbacks("success")) == 1
    applied = AuditLog.objects.get(action="payments.reconciliation_applied")
    assert applied.actor_id == admin.pk and applied.reason == "The webhook was missed"
    changed = AuditLog.objects.filter(action="payments.state_changed", new_status="SUCCESS").get()
    assert changed.actor_id == admin.pk  # the Admin, not SYSTEM
    # a second apply finds the payment no longer open: refused, never a second callback
    with pytest.raises(ApiError) as again:
        reconcile.apply_missed(
            payment_ref=pending.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="again"
        )
    assert again.value.status == 409 and len(stub.callbacks("success")) == 1


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_apply_missed_refuses_a_non_admin_a_missing_reason_a_closed_payment_and_no_capture(pending, advance):
    import uuid

    admin, coin_manager = make_account(Role.ADMIN), make_account(Role.COIN_MANAGER)
    with pytest.raises(ApiError) as refused:
        reconcile.apply_missed(
            payment_ref=pending.ref, actor_id=coin_manager.pk, correlation_id=uuid.uuid4(), reason="x"
        )
    assert refused.value.status == 403
    with pytest.raises(ApiError) as refused:
        reconcile.apply_missed(
            payment_ref=pending.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="  "
        )
    assert refused.value.status == 400
    with pytest.raises(ApiError) as refused:  # the gateway reports no capture
        reconcile.apply_missed(
            payment_ref=pending.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="x"
        )
    assert refused.value.status == 409 and refresh(pending).state == "PENDING"
    sim.capture(gateway_order_id=pending.gateway_order_id)
    advance(31 * 60)
    jobs.expire_due()
    with pytest.raises(ApiError) as refused:  # OQ-P2 (a): an ended payment is never applied
        reconcile.apply_missed(
            payment_ref=pending.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="x"
        )
    assert refused.value.status == 409 and refresh(pending).state == "EXPIRED"


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_an_admin_applying_a_capture_made_after_the_deadline_records_a_late_capture_and_applies_nothing(
    pending, advance
):
    import uuid
    from datetime import UTC

    admin = make_account(Role.ADMIN)
    late = clock.now() + timedelta(hours=2)
    sim.capture(gateway_order_id=pending.gateway_order_id, at=late.astimezone(UTC), force=True)
    advance(3 * 3600)
    result = reconcile.apply_missed(
        payment_ref=pending.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="check"
    )
    assert (
        result.outcome == "LATE_CAPTURE"
        and refresh(pending).state == "EXPIRED"
        and stub.callbacks("success") == []
    )


@pytest.mark.srs("FR-PAY-10", "infrastructure", scope="infrastructure")
def test_the_command_prints_counts_and_refs_only_and_audits_the_run(pending):
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_secretish_99")
    out = io.StringIO()
    call_command("payments_reconcile", flow=FLOW, hours=24, stdout=out)
    text = out.getvalue()
    assert "GATEWAY_ONLY: 1" in text and pending.ref in text
    assert "pay_secretish_99" not in text and pending.gateway_order_id not in text  # no gateway id is printed
    row = AuditLog.objects.get(action="payments.reconciliation_run")
    assert row.metadata["counts"]["GATEWAY_ONLY"] == 1 and row.metadata["flow"] == FLOW
    assert Payment.objects.count() == 1


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_apply_missed_that_cannot_record_the_admins_reason_applies_nothing(pending, monkeypatch):
    """Security review L-1: the capture and the audit row with the reason commit together."""
    import uuid

    from apps.audit import service as audit
    from apps.audit.actions import AuditAction

    admin = make_account(Role.ADMIN)
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_atomic")
    real = audit.record

    def failing(action, **kwargs):
        if action == AuditAction.PAYMENT_RECONCILIATION_APPLIED:
            raise RuntimeError("the audit write failed")
        return real(action, **kwargs)

    monkeypatch.setattr(audit, "record", failing)
    with pytest.raises(RuntimeError):
        reconcile.apply_missed(
            payment_ref=pending.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="missed"
        )
    payment = refresh(pending)
    assert payment.state == "PENDING" and history(payment) == ["INITIATED", "PENDING"]
    assert receipts(payment) == []
    monkeypatch.setattr(audit, "record", real)
    result = reconcile.apply_missed(
        payment_ref=pending.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="missed"
    )
    assert result.outcome == "APPLIED" and refresh(pending).state == "SUCCESS"


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_apply_missed_refuses_a_payment_made_through_another_gateway(pending):
    """Order binding holds across a change of provider: only the gateway that took the order is asked."""
    import uuid

    from apps.payments.adapters import registry as adapters

    class Other(fake.FakeAdapter):
        name = "otherpay"

    admin = make_account(Role.ADMIN)
    sim.capture(gateway_order_id=pending.gateway_order_id)
    with adapters.override(Other()), pytest.raises(ApiError) as refused_:
        reconcile.apply_missed(
            payment_ref=pending.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="missed"
        )
    assert refused_.value.status == 409 and refresh(pending).state == "PENDING" and receipts(pending) == []


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_apply_missed_and_compare_fail_closed_with_no_adapter(pending, settings):
    import uuid

    from apps.payments.adapters.registry import AdapterUnavailable

    admin = make_account(Role.ADMIN)
    settings.PAYMENT_PROVIDER = "none"
    with pytest.raises(AdapterUnavailable):
        reconcile.apply_missed(
            payment_ref=pending.ref, actor_id=admin.pk, correlation_id=uuid.uuid4(), reason="missed"
        )
    with pytest.raises(AdapterUnavailable):
        compare()
    assert refresh(pending).state == "PENDING" and receipts(pending) == []
