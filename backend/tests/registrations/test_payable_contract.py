# ruff: noqa: E501
"""The payable contract suite C-1 to C-7 against the REAL `REGISTRATION_ORDER` handler (adoption sections 2 and 4;
4.5's `tests/payments/payable_contract.py`), with probe transitions standing in for slice 4.6b. C-8 (exactly one
outcome callback per payment across the races) is in `tests_committed/test_registration_races.py`."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.payments import registry
from apps.payments.payables import PayableNotReady, Purpose
from apps.registrations.models import RegistrationOrder
from tests.ledger.helpers import sqlstate
from tests.payments.helpers import payer as _unused  # noqa: F401
from tests.payments.payable_contract import PayableContract
from tests.payments.schema_helpers import insert_payment
from tests.registrations import payable_world as pw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture
def handler():
    pw.LOG.clear()
    pw.install_probes()
    instance = pw.LoggingPayable()
    with registry.override({instance.target_type: instance}):
        yield instance
    pw.remove_probes()


class TestRegistrationOrderPayable(PayableContract):
    @pytest.fixture
    def world(self, handler):
        return pw.OrderWorld(handler)

    @pytest.fixture
    def world_not_ready(self, handler):
        """4.6a before 4.6b: no success transition is registered, so a capture in time is 503."""
        from apps.registrations import payable

        payable.register_transition("success", None)
        return pw.OrderWorld(handler)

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

    def test_without_a_registered_transition_success_failure_and_the_setting_branch_are_not_ready(
        self, world
    ):
        from apps.registrations import payable

        for kind in payable.TRANSITION_KINDS:
            payable.register_transition(kind, None)
        order_id, _ = world.target()
        from django.db import transaction

        with transaction.atomic():
            lock = world.handler.acquire(
                target_id=order_id, purpose=Purpose.CONFIRM, actor_id=None, skip_locked=False
            )
            view = type("V", (), {"deadline_source": "SETTING", "correlation_id": None})()
            with pytest.raises(PayableNotReady):
                world.handler.on_success(lock=lock, payment=view)
            with pytest.raises(PayableNotReady):
                world.handler.on_failure(lock=lock, payment=view)
            with pytest.raises(PayableNotReady):
                world.handler.on_expired(lock=lock, payment=view)
        assert RegistrationOrder.objects.get(pk=order_id).state == "AWAITING_PAYMENT"
