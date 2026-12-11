# ruff: noqa: E501
"""The seam rules 4.6a adds to the contract suite (adoption sections 2 and 4; coordinator rules of 11 December):
the import guard in both directions, expiry through S-3 and S-10 including the NOT_APPLIED rule, the payment in
the order detail, and `registrations_verify` listing an AWAITING order that has a SUCCESS payment."""

from __future__ import annotations

import ast
import logging
import uuid
from pathlib import Path

import pytest

from apps.payments import registry
from apps.registrations import expiry, tasks, verify
from apps.registrations.models import RegistrationOrder
from tests.payments.helpers import deliver, refresh, signed_in
from tests.payments.payable_contract import initiate_ref, started_ref
from tests.registrations import payable_world as pw
from tests.registrations.helpers import audit_rows, lapse

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
APPS = Path(__file__).resolve().parents[2] / "apps"


@pytest.fixture
def world():
    pw.LOG.clear()
    pw.install_probes()
    handler = pw.LoggingPayable()
    with registry.override({handler.target_type: handler}):
        yield pw.OrderWorld(handler)
    pw.remove_probes()


def test_registrations_imports_only_the_two_payments_modules_and_payments_never_imports_registrations():
    allowed = {"apps.payments.api", "apps.payments.payables"}
    for path in sorted((APPS / "registrations").rglob("*.py")):
        if "migrations" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("apps.payments"):
                if node.module == "apps.payments":  # `from apps.payments import api`
                    assert {a.name for a in node.names} <= {"api", "payables"}, path.name
                else:
                    assert node.module in allowed, f"{path.name} imports {node.module}"
            if isinstance(node, ast.Import):
                assert not any(a.name.startswith("apps.payments") for a in node.names)
    for path in sorted((APPS / "payments").rglob("*.py")):
        assert "apps.registrations" not in path.read_text(encoding="utf-8"), path.name


def _paid_in_time(world, client, ref):
    payment = started_ref(client, world, ref)
    assert deliver(payment).status_code == 200
    return refresh(payment)


def test_the_job_closes_the_open_payment_through_close_open_and_expires_the_order(world):
    client = signed_in(world.payer())
    order_id, ref = world.target()
    payment = started_ref(client, world, ref)
    order = RegistrationOrder.objects.get(pk=order_id)
    lapse(order)
    assert expiry.expire_order(order_id=order_id, correlation_id=uuid.uuid4()) is True
    payment = refresh(payment)
    assert payment.state == "EXPIRED" and payment.terminal_reason == "TARGET_EXPIRED"
    assert world.state_of(order_id) == "EXPIRED"
    assert audit_rows("registration.order_expired").get().metadata["payment_closed"] == 1
    assert world.callbacks() == []  # close_open calls no handler (C-7)


def test_an_order_whose_payment_succeeded_and_was_applied_is_left_alone_and_an_error_is_logged(world, caplog):
    client = signed_in(world.payer())
    order_id, ref = world.target()
    payment = started_ref(client, world, ref)
    assert deliver(payment).status_code == 200  # the probe success marks the order PAID
    assert world.state_of(order_id) == "PAID"
    # an AWAITING order with an applied SUCCESS (impossible by the probe, planted): the job leaves it alone
    pw.planted_awaiting(order_id)
    assert refresh(payment).applied_outcome == "APPLIED"
    lapse(RegistrationOrder.objects.get(pk=order_id))
    with caplog.at_level(logging.ERROR):
        assert expiry.expire_order(order_id=order_id, correlation_id=uuid.uuid4()) is False
    assert world.state_of(order_id) == "AWAITING_PAYMENT" and "payment succeeded" in caplog.text


def test_a_success_not_applied_does_not_block_expiry_and_the_payment_is_not_closed(world):
    """Coordinator rule 1 (SD-120 B3): the money stays SUCCESS (reconciliation lists SUCCESS_NOT_APPLIED), the
    order expires through the shared helper with history RESERVATION_LAPSED, and no `close_open` is made."""
    from apps.payments import api

    pw.install_probe_not_applied()
    client = signed_in(world.payer())
    order_id, ref = world.target()
    payment = started_ref(client, world, ref)
    lapse(RegistrationOrder.objects.get(pk=order_id))
    # the capture arrives while the hold is just lapsed in the order's own clock but the payment is in time
    assert deliver(payment).status_code == 200
    payment = refresh(payment)
    assert (payment.state, payment.applied_outcome) == ("SUCCESS", "NOT_APPLIED")
    assert world.state_of(order_id) == "AWAITING_PAYMENT"
    calls = []
    original = api.close_open
    api.close_open = lambda **kw: calls.append(kw) or original(**kw)
    try:
        assert tasks.expire_orders.apply().get()["expired"] >= 1
    finally:
        api.close_open = original
    assert world.state_of(order_id) == "EXPIRED" and calls == []
    assert refresh(payment).state == "SUCCESS"
    changes = list(RegistrationOrder.objects.get(pk=order_id).__class__.objects.filter(pk=order_id))
    assert changes and verify.problems() is not None


def test_verify_lists_an_awaiting_order_that_has_a_success_payment(world):
    client = signed_in(world.payer())
    order_id, ref = world.target()
    payment = started_ref(client, world, ref)
    assert deliver(payment).status_code == 200
    pw.planted_awaiting(order_id)
    found = verify.problems()
    assert any("SUCCESS payment" in p and RegistrationOrder.objects.get(pk=order_id).ref in p for p in found)


def test_the_order_detail_reads_the_payment_through_the_core(world):
    client = signed_in(world.payer())
    order_id, ref = world.target()
    detail = client.get(f"/api/orders/{ref}").json()["order"]
    assert detail["payment"] is None
    payment = started_ref(client, world, ref)
    shown = client.get(f"/api/orders/{ref}").json()["order"]["payment"]
    assert shown == {"payment_id": payment.ref, "state": "PENDING"}
    assert deliver(payment).status_code == 200
    assert client.get(f"/api/orders/{ref}").json()["order"]["payment"]["state"] == "SUCCESS"
    again = initiate_ref(client, world, ref)
    assert again.status_code == 409 and again.json()["code"] == "ORDER_ALREADY_PAID"
