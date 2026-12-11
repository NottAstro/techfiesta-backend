"""The payable contract suite C-1 to C-7 against the test-only stub payable (`tests/payments/stub.py`)."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.db import connection

from apps.payments import registry
from tests.ledger.helpers import sqlstate
from tests.payments import stub
from tests.payments.helpers import payer
from tests.payments.payable_contract import PayableContract
from tests.payments.schema_helpers import insert_payment

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


class StubWorld:
    target_table = "payments_probe_target"
    handler_module = Path(stub.__file__)

    def __init__(self, handler: stub.StubPayable) -> None:
        self.handler = handler
        self._payer = payer()

    def payer(self):
        return self._payer

    def target(self, *, amount_paise: int = 60000, deadline_in_seconds: float | None = None):
        target_id = stub.make_target(
            self._payer.pk, amount_paise=amount_paise, expires_in_seconds=deadline_in_seconds
        )
        return target_id, f"TP-{target_id}"

    def lapse(self, target_id: int) -> None:
        stub.set_deadline(target_id, seconds_from_now=-5)

    def mark_paid(self, target_id: int) -> None:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE payments_probe_target SET state = 'PAID' WHERE id = %s", [target_id])

    def state_of(self, target_id: int) -> str:
        return stub.target_state(target_id)

    def callbacks(self, event: str | None = None):
        return stub.callbacks(event)

    def link_count(self, target_id: int) -> int:
        return stub.links(target_id)

    def foreign_ref(self) -> str:
        other = payer()
        return f"TP-{stub.make_target(other.pk)}"  # another payer's target

    def assert_link_constraints(self) -> None:
        owner = self._payer
        first, second = stub.make_target(owner.pk), stub.make_target(owner.pk)
        mine = insert_payment(owner.pk, target_type=stub.TARGET_TYPE, flow="ACCOMMODATION", target_id=first)
        insert = "INSERT INTO payments_probe_link (target_id, payment_id, target_type) VALUES (%s, %s, %s)"
        assert sqlstate(insert, [second, mine, stub.TARGET_TYPE]) == "23503"  # a cross-order link
        assert sqlstate(insert, [first, mine, "TOPUP"]) in ("23503", "23514")  # a cross-type link
        assert sqlstate(insert, [first, mine, stub.TARGET_TYPE]) is None
        assert sqlstate(insert, [first, mine, stub.TARGET_TYPE]) == "23505"  # a second link to one payment


class TestStubPayable(PayableContract):
    @pytest.fixture
    def world(self, probe):
        return StubWorld(probe)

    @pytest.fixture
    def world_not_ready(self, probe):
        handler = stub.StubPayable(not_ready=frozenset({"success"}))
        with registry.override({stub.TARGET_TYPE: handler}):
            yield StubWorld(handler)

    def test_C3_the_runtime_role_cannot_update_or_delete_a_link(self, world, as_runtime_role):
        first = stub.make_target(world.payer().pk)
        pid = insert_payment(
            world.payer().pk, target_type=stub.TARGET_TYPE, flow="ACCOMMODATION", target_id=first
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO payments_probe_link (target_id, payment_id, target_type) VALUES (%s, %s, %s)",
                [first, pid, stub.TARGET_TYPE],
            )
        with as_runtime_role():
            assert sqlstate("UPDATE payments_probe_link SET target_id = target_id") == "42501"
            assert sqlstate("DELETE FROM payments_probe_link") == "42501"
