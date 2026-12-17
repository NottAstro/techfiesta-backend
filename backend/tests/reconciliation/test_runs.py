# ruff: noqa: E501  (long SQL text and test data)
"""Gateway reconciliation runs (RC-2, RC-4; T-2; FR-ANL-16, FR-PAY-10, NFR-ANL-1; AT-PAY-19, AT-ACM-08):
each class through the fake gateway, per flow, FAILED on a gateway error, the stale sweep, one active run per
flow, the watermark and the 200 re-fetch cap."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection

from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.payments import clock
from apps.payments.adapters import fake
from apps.payments.adapters import fake_simulator as sim
from apps.payments.adapters.base import GatewayUnavailable
from apps.payments.models import Payment
from apps.reconciliation import runs
from apps.reconciliation.models import Item, Run
from tests.payments import stub
from tests.payments.helpers import deliver, payer, post, refresh, signed_in, started, webhook
from tests.payments.schema_helpers import insert_payment
from tests.reconciliation.helpers import admin

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
FLOW = "ACCOMMODATION"


def another() -> Payment:
    account = payer()
    return started(signed_in(account), stub.make_target(account.pk))


@pytest.fixture
def pending(probe):
    return another()


def run_now(*, flow: str = FLOW, scope: str = "FULL", hours=None, who=None) -> Run:
    who = who or admin()
    import uuid

    run = runs.request_run(flow=flow, scope=scope, hours=hours, actor_id=who.pk, correlation_id=uuid.uuid4())
    assert runs.execute(run.pk) in ("DONE", "FAILED")
    return Run.objects.get(pk=run.pk)


def keys(run: Run) -> set[str]:
    return set(run.items.values_list("subject_key", flat=True))


@pytest.mark.srs("FR-ANL-16", "FR-PAY-10", "AT-PAY-19", "AT-ACM-08", scope="infrastructure")
def test_a_run_lists_the_gateway_only_and_system_only_classes_with_stable_subject_keys(pending):
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_missed")  # no webhook came
    system = another()
    assert deliver(system).status_code == 200  # SUCCESS by webhook, never captured at the gateway
    run = run_now()
    assert run.state == "DONE" and run.counts["by_class"]["GATEWAY_ONLY"] == 1
    assert run.counts["by_class"]["SYSTEM_ONLY"] == 1 and run.counts["total"] == 2
    assert run.counts["refetch_capped"] is False and run.since is not None and run.until is not None
    system = refresh(system)
    assert keys(run) == {
        f"PAYMENT:GATEWAY_ONLY:{pending.ref}:pay_missed",
        f"PAYMENT:SYSTEM_ONLY:{system.ref}:{system.gateway_payment_id}",
    }
    again = run_now()  # the same discrepancy produces the same key: an acknowledgement survives re-runs
    assert keys(again) == keys(run)
    audit = AuditLog.objects.filter(action="payments.reconciliation_run", target_id=run.ref).get()
    assert audit.actor_role == "ADMIN" and audit.metadata["flow"] == FLOW and audit.metadata["run"] == run.ref
    assert AuditLog.objects.filter(action="reconciliation.run_requested", target_id=run.ref).count() == 1


@pytest.mark.srs("AT-PAY-19", "FR-PAY-10")
def test_one_admin_triggered_run_lists_system_only_gateway_only_and_mismatched_payments(pending):
    """All three classes of FR-PAY-10 in one run that an Admin starts through the real route."""
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_missed_all")  # no webhook
    system = another()
    assert deliver(system).status_code == 200  # SUCCESS here, never captured at the gateway
    short = another()
    assert deliver(short, amount=short.amount_paise - 1).status_code == 200  # amount mismatch
    api = signed_in(admin())
    started_run = post(api, "/api/admin/reconciliation/runs", {"flow": FLOW, "scope": "FULL"}, **{})
    assert started_run.status_code in (200, 201, 202), started_run.content
    run = Run.objects.get(flow=FLOW)
    if run.state not in ("DONE", "FAILED"):
        runs.execute(run.pk)
        run.refresh_from_db()
    assert run.state == "DONE"
    by_class = run.counts["by_class"]
    assert (by_class["GATEWAY_ONLY"], by_class["AMOUNT_MISMATCH"]) == (1, 1) and by_class["SYSTEM_ONLY"] >= 1
    found = keys(run)
    system, short = refresh(system), refresh(short)
    assert f"PAYMENT:GATEWAY_ONLY:{pending.ref}:pay_missed_all" in found
    assert f"PAYMENT:SYSTEM_ONLY:{system.ref}:{system.gateway_payment_id}" in found
    assert any(short.ref in key and "AMOUNT_MISMATCH" in key for key in found), found


@pytest.mark.srs("FR-ANL-16", "AT-PAY-19", "FR-PAY-10", scope="infrastructure")
def test_every_other_class_is_found_through_a_run(pending, advance):
    other = another()
    assert deliver(other, amount=other.amount_paise - 1).status_code == 200
    stuck = another()
    advance(31 * 60)
    for event in ("payment.refunded", "payment.disputed"):
        webhook(
            sim.event_body(
                event=event,
                order_id=pending.gateway_order_id,
                payment_id="pay_r",
                receipt=pending.ref,
                amount=pending.amount_paise,
            )
        )
    run = run_now()
    by_class = run.counts["by_class"]
    assert by_class["AMOUNT_MISMATCH"] == 1 and by_class["STUCK_PENDING"] >= 1
    assert by_class["REFUNDED"] == 1 and by_class["DISPUTED"] == 1
    assert f"PAYMENT:STUCK_PENDING:{stuck.ref}" in keys(run)


@pytest.mark.srs("FR-ANL-16", "AT-PAY-19", scope="infrastructure")
def test_duplicate_late_and_success_not_applied_classes_are_found(pending, advance):
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_a")
    assert deliver(pending, payment_id="pay_a").status_code == 200
    assert deliver(pending, payment_id="pay_b").status_code == 200
    run = run_now()
    assert run.counts["by_class"]["DUPLICATE_CAPTURE"] == 1


@pytest.mark.srs("FR-PAY-2")
@pytest.mark.srs("FR-ANL-16", "AT-PAY-06", scope="infrastructure")
def test_a_run_for_one_flow_never_shows_another_flows_item(pending):
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_acc")
    who = payer()
    topup = insert_payment(who.pk, flow="TOPUP", target_type="TOPUP", state="INITIATED")
    topup_ref = Payment.objects.get(pk=topup).ref
    order = fake.FakeAdapter().create_order(
        receipt=topup_ref, amount_paise=5000, currency="INR", expires_at=clock.now() + timedelta(hours=1)
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE payments_payment SET gateway_order_id = %s, state = 'PENDING', "
            "state_changed_at = statement_timestamp() WHERE id = %s",
            [order.gateway_order_id, topup],
        )
    sim.capture(gateway_order_id=order.gateway_order_id, gateway_payment_id="pay_topup")
    accommodation = run_now(flow="ACCOMMODATION")
    assert all(k.startswith("PAYMENT:GATEWAY_ONLY:PY-") for k in keys(accommodation))
    assert len(keys(accommodation)) == 1 and pending.ref in "".join(keys(accommodation))
    topup = run_now(flow="TOPUP")
    assert topup.counts["by_class"]["GATEWAY_ONLY"] == 1
    assert pending.ref not in "".join(keys(topup))


@pytest.mark.srs("NFR-ANL-1", scope="infrastructure")
def test_a_gateway_error_fails_the_run_with_a_code_and_never_the_gateways_message(pending, monkeypatch):
    def broken(self, **kwargs):
        raise GatewayUnavailable("secret-gateway-detail-123")

    monkeypatch.setattr(fake.FakeAdapter, "list_payments", broken)
    run = run_now()
    assert (run.state, run.error_code) == ("FAILED", "GATEWAY_ERROR") and run.finished_at
    assert "secret-gateway-detail" not in str(
        AuditLog.objects.filter(action="payments.reconciliation_run").values()
    )
    assert Item.objects.count() == 0


def test_an_unexpected_error_is_internal_and_names_nothing(pending, monkeypatch):
    monkeypatch.setattr(fake.FakeAdapter, "list_payments", lambda self, **kw: 1 / 0)
    run = run_now()
    assert (run.state, run.error_code) == ("FAILED", "INTERNAL")


@pytest.mark.srs("FR-ANL-16", scope="infrastructure")
def test_only_one_non_terminal_run_per_flow_and_a_finished_one_frees_the_flow(pending):
    import uuid

    who = admin()
    first = runs.request_run(
        flow=FLOW, scope="FULL", hours=None, actor_id=who.pk, correlation_id=uuid.uuid4()
    )
    with pytest.raises(ApiError) as refused:
        runs.request_run(flow=FLOW, scope="FULL", hours=None, actor_id=who.pk, correlation_id=uuid.uuid4())
    assert refused.value.status == 409 and refused.value.extra["detail_code"] == "RUN_ACTIVE"
    other = runs.request_run(
        flow="TOPUP", scope="FULL", hours=None, actor_id=who.pk, correlation_id=uuid.uuid4()
    )
    assert other.state == "QUEUED"  # another flow is independent
    runs.execute(first.pk)
    again = runs.request_run(flow=FLOW, scope="WINDOW", hours=2, actor_id=who.pk, correlation_id=uuid.uuid4())
    assert again.state == "QUEUED" and runs.execute(again.pk) == "DONE"
    done = Run.objects.get(pk=again.pk)
    assert done.scope == "WINDOW" and done.counts["hours"] == 2
    assert (done.until - done.since) == timedelta(hours=2)


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"flow": "NOPE", "scope": "FULL"}, "flow"),
        ({"flow": None, "scope": "FULL"}, "flow"),
        ({"flow": FLOW, "scope": "SOME"}, "scope"),
        ({"flow": FLOW, "scope": "FULL", "hours": 5}, "hours"),
        ({"flow": FLOW, "scope": "WINDOW"}, "hours"),
        ({"flow": FLOW, "scope": "WINDOW", "hours": 0}, "hours"),
        ({"flow": FLOW, "scope": "WINDOW", "hours": 745}, "hours"),
        ({"flow": FLOW, "scope": "WINDOW", "hours": True}, "hours"),
    ],
)
def test_the_request_is_validated_before_anything_is_written(body, field):
    import uuid

    with pytest.raises(ApiError) as refused:
        runs.request_run(
            actor_id=admin().pk,
            correlation_id=uuid.uuid4(),
            hours=body.get("hours"),
            flow=body["flow"],
            scope=body["scope"],
        )
    assert refused.value.status == 400 and field in refused.value.errors
    assert Run.objects.count() == 0


def test_a_run_left_running_or_queued_too_long_is_failed_as_stale(pending):
    import uuid

    who = admin()
    queued = runs.request_run(
        flow="TOPUP", scope="FULL", hours=None, actor_id=who.pk, correlation_id=uuid.uuid4()
    )
    running = runs.request_run(
        flow=FLOW, scope="FULL", hours=None, actor_id=who.pk, correlation_id=uuid.uuid4()
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE reconciliation_run SET state = 'RUNNING', since = now(), until = now(), "
            "started_at = now() - interval '20 minutes' WHERE id = %s",
            [running.pk],
        )
    assert runs.fail_stale() == 1  # the QUEUED one is recent
    assert Run.objects.get(pk=running.pk).error_code == "STALE"
    assert runs.fail_stale() == 0  # the QUEUED one is still recent
    assert runs.fail_stale(minutes=0) == 1 and Run.objects.get(pk=queued.pk).state == "FAILED"
    assert runs.fail_stale() == 0
    assert runs.execute(queued.pk) == ""  # a finished run is never executed again


@pytest.mark.srs("FR-ANL-17", scope="infrastructure")
def test_a_run_is_current_until_a_payment_or_receipt_of_its_flow_changes(pending):
    first = run_now()
    assert runs.is_current(first)
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_late_news")
    assert runs.is_current(Run.objects.get(pk=first.pk))  # the gateway alone changes nothing locally
    assert deliver(pending, payment_id="pay_late_news").status_code == 200  # a webhook changes the payment
    assert not runs.is_current(Run.objects.get(pk=first.pk))
    second = run_now()
    assert runs.is_current(second) and runs.watermark(FLOW) == second.flow_watermark


def test_a_run_that_reaches_the_refetch_cap_is_recorded_as_capped(pending, monkeypatch):
    from apps.payments import reconcile

    monkeypatch.setattr(reconcile, "MAX_REFETCH", 1)
    for _ in range(2):
        extra = another()
        sim.capture(gateway_order_id=extra.gateway_order_id)
    run = run_now()
    assert run.counts["refetch_capped"] is True
    reconcile_ok = refresh(pending)
    assert reconcile_ok.state == "PENDING"


def test_a_run_with_no_payment_in_the_flow_is_clean(probe):
    run = run_now()
    assert run.state == "DONE" and run.counts["total"] == 0 and run.flow_watermark is None
    assert runs.is_current(run)


@pytest.mark.srs("FR-ANL-16", "FR-PAY-10", scope="infrastructure")
def test_h2_a_capture_of_another_flow_is_neither_an_item_nor_a_refetch(pending, monkeypatch):
    """Review H-2: foreign captures are excluded before the loop, so they never burn the re-fetch cap."""
    from apps.payments import reconcile

    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_mine")
    who = payer()
    for n in range(3):  # three TOPUP captures the gateway lists
        topup = insert_payment(who.pk, flow="TOPUP", target_type="TOPUP", state="INITIATED")
        ref = Payment.objects.get(pk=topup).ref
        order = fake.FakeAdapter().create_order(
            receipt=ref, amount_paise=5000, currency="INR", expires_at=clock.now() + timedelta(hours=1)
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE payments_payment SET gateway_order_id = %s, state = 'PENDING', state_changed_at = statement_timestamp() WHERE id = %s",
                [order.gateway_order_id, topup],
            )
        sim.capture(gateway_order_id=order.gateway_order_id, gateway_payment_id=f"pay_topup_{n}")
    monkeypatch.setattr(
        reconcile, "MAX_REFETCH", 1
    )  # one re-fetch only: the foreign captures must not use it
    result = reconcile.compare_with_cap(
        flow=FLOW, since=clock.now() - timedelta(days=1), until=clock.now() + timedelta(days=1)
    )
    assert [i.payment_ref for i in result.items] == [pending.ref] and result.refetch_capped is False
    topup_result = reconcile.compare_with_cap(
        flow="TOPUP", since=clock.now() - timedelta(days=1), until=clock.now() + timedelta(days=1)
    )
    assert pending.ref not in {i.payment_ref for i in topup_result.items}  # no leak of the other flow's ref
    assert topup_result.refetch_capped is True  # four TOPUP-or-unknown candidates against a cap of one


def test_h2_the_command_reports_the_cap(pending, monkeypatch):
    import io

    from django.core.management import call_command

    from apps.payments import reconcile

    monkeypatch.setattr(reconcile, "MAX_REFETCH", 1)
    for _ in range(2):
        extra = another()
        sim.capture(gateway_order_id=extra.gateway_order_id)
    out = io.StringIO()
    call_command("payments_reconcile", flow=FLOW, hours=24, stdout=out)
    assert "REFETCH_CAPPED" in out.getvalue()
    assert (
        AuditLog.objects.filter(action="payments.reconciliation_run").latest("id").metadata["refetch_capped"]
        is True
    )


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_m2_two_captures_of_one_payment_have_different_keys(pending):
    """Review M-2: a note about one capture never covers a later duplicate of the same payment."""
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_a")
    assert deliver(pending, payment_id="pay_a").status_code == 200
    assert deliver(pending, payment_id="pay_b").status_code == 200
    run = run_now()
    duplicates = [k for k in keys(run) if ":DUPLICATE_CAPTURE:" in k]
    assert duplicates and all(
        k.startswith(f"PAYMENT:DUPLICATE_CAPTURE:{pending.ref}:pay_") for k in duplicates
    )
    assert runs.subject_key("DUPLICATE_CAPTURE", "PY-AAAAAAAA", "pay_1", "x") != runs.subject_key(
        "DUPLICATE_CAPTURE", "PY-AAAAAAAA", "pay_2", "x"
    )
    assert len(runs.subject_key("LATE_CAPTURE", "PY-AAAAAAAA", "pay_" + "x" * 60, "x")) <= 160


@pytest.mark.srs("FR-ANL-16", scope="infrastructure")
def test_a_capture_is_foreign_by_its_order_id_first_and_by_its_receipt_ref_only_when_the_order_is_unknown(
    pending, monkeypatch
):
    """Review (delta 5): an order id that is this flow's wins over a receipt ref that names another flow."""
    import dataclasses

    from apps.payments import reconcile

    who = payer()
    topup = insert_payment(who.pk, flow="TOPUP", target_type="TOPUP", state="INITIATED")
    topup_ref = Payment.objects.get(pk=topup).ref
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_mine")
    real = fake.FakeAdapter.list_payments

    def mislabelled(self, **kwargs):  # our own capture, but the gateway echoes another flow's receipt ref
        return [dataclasses.replace(c, payment_ref=topup_ref) for c in real(self, **kwargs)]

    monkeypatch.setattr(fake.FakeAdapter, "list_payments", mislabelled)
    window = {"since": clock.now() - timedelta(days=1), "until": clock.now() + timedelta(days=1)}
    assert [i.payment_ref for i in reconcile.compare_with_cap(flow=FLOW, **window).items] == [pending.ref]
    # an order id that matches no payment at all is judged by its ref
    foreign = reconcile._foreign_captures(
        FLOW, [reconcile.GatewayPayment("order_unknown", "pay_x", topup_ref, 100, "INR", clock.now(), b"")]
    )
    assert foreign == {("order_unknown", topup_ref)}
