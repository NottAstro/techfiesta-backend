# ruff: noqa: E501
"""The payable contract suite C-1 to C-7 against the REAL `REGISTRATION_ORDER` handler (adoption sections 2 and 4;
4.5's `tests/payments/payable_contract.py`), with probe transitions standing in for slice 4.6b. C-8 (exactly one
outcome callback per payment across the races) is in `tests_committed/test_registration_races.py`."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.payments import registry
from tests.ledger.helpers import sqlstate
from tests.payments.helpers import payer as _unused  # noqa: F401
from tests.payments.payable_contract import PayableContract
from tests.payments.schema_helpers import insert_payment
from tests.registrations import payable_world as pw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture
def handler():
    pw.LOG.clear()
    # Deliberate change (4.6b1a): the contract runs against the REAL confirmation callbacks, no probes.
    pw.remove_probes()
    instance = pw.LoggingPayable()
    with registry.override({instance.target_type: instance}):
        yield instance
    pw.remove_probes()


class TestRegistrationOrderPayable(PayableContract):
    @pytest.fixture
    def world(self, handler):
        return pw.OrderWorld(handler)

    # Not applicable once 4.6b1a registers the callbacks (the not-ready case is gone); C-6 is the positive case.
    test_C6_before_the_payable_is_ready_a_capture_in_time_answers_503_and_commits_nothing = None

    def test_C6_a_capture_in_time_confirms_the_order_and_answers_200(self, world, advance):
        """Deliberate change (4.6b1a, plan 13.3): C-6 is now the positive case (it was 503 before 4.6b)."""
        from tests.payments.helpers import deliver, refresh, signed_in
        from tests.payments.payable_contract import started_ref

        client = signed_in(world.payer())
        order_id, ref = world.target()
        payment = started_ref(client, world, ref)
        assert deliver(payment).status_code == 200
        assert refresh(payment).state == "SUCCESS" and world.state_of(order_id) == "PAID"
        assert [r.outcome for r in payment.receipts.all()] == ["APPLIED"]
        assert len(world.callbacks("success")) == 1

    def test_C3_the_runtime_role_cannot_update_or_delete_a_link(self, world, as_runtime_role):
        order_id, _ = world.target()
        pid = insert_payment(
            world.payer().pk, target_type=world.handler.target_type, flow="REGISTRATION", target_id=order_id
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO registrations_orderpayment (order_id, payment_id, target_type) VALUES (%s, %s, %s)",
                [order_id, pid, world.handler.target_type],
            )
        with as_runtime_role():
            assert sqlstate("UPDATE registrations_orderpayment SET order_id = order_id") == "42501"
            assert sqlstate("DELETE FROM registrations_orderpayment") == "42501"
            assert sqlstate("TRUNCATE registrations_orderpayment") == "42501"

    def test_the_real_callbacks_are_registered_and_nothing_is_left_not_ready(self, world):
        from apps.registrations import payable

        assert set(payable.DEFAULTS) == set(payable.TRANSITION_KINDS)
        for kind in payable.TRANSITION_KINDS:
            payable.register_transition(kind, None)
            assert payable.TRANSITIONS[kind] is payable.DEFAULTS[kind]
