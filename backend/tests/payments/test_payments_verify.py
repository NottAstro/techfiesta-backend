"""`payments_verify` (plan PY-12): what the database cannot prove about payments, found by a planted
mismatch."""

from __future__ import annotations

import io

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from apps.payments import verify
from tests.payments import stub
from tests.payments.helpers import deliver, payer, signed_in, started
from tests.payments.schema_helpers import insert_history, insert_payment, insert_receipt, plant_success

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-PAY-7", "FR-PAY-9", "infrastructure", scope="infrastructure")
def test_a_consistent_set_of_payments_verifies_clean(probe):
    account = payer()
    done = started(signed_in(account), stub.make_target(account.pk))
    deliver(done)
    started(signed_in(account), stub.make_target(account.pk))
    plant_success(account.pk)
    out = io.StringIO()
    call_command("payments_verify", stdout=out)
    assert verify.problems() == [] and "payments_verify: OK" in out.getvalue()


@pytest.mark.srs("FR-PAY-8", "infrastructure", scope="infrastructure")
def test_a_state_that_is_not_the_last_history_row_is_found():
    owner = payer()
    pid = insert_payment(owner.pk)  # no history row at all
    problems = verify.problems()
    assert any("state INITIATED" in line for line in problems)
    insert_history(pid, 1, None, "INITIATED")
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE payments_payment SET state = 'PENDING', gateway_order_id = 'order_v' WHERE id = %s", [pid]
        )
    assert any(
        "last history row says INITIATED" in line for line in verify.problems()
    )  # the history lags the state


@pytest.mark.srs("FR-PAY-9", "infrastructure", scope="infrastructure")
def test_a_success_without_its_applied_capture_receipt_is_found_and_the_command_exits_1():
    owner = payer()
    plant_success(owner.pk)
    assert verify.problems() == []
    plant_success(
        owner.pk, receipt_amount=1
    )  # a planted discrepancy: the receipt's amount is not the payment's
    assert any("SUCCESS without a matching APPLIED capture receipt" in line for line in verify.problems())
    out = io.StringIO()
    with pytest.raises(CommandError):
        call_command("payments_verify", stdout=out)
    assert "SUCCESS without a matching APPLIED capture receipt" in out.getvalue()


@pytest.mark.srs("FR-PAY-9", "infrastructure", scope="infrastructure")
def test_an_applied_capture_receipt_whose_payment_it_did_not_decide_is_found():
    owner = payer()
    pid = insert_payment(owner.pk)
    insert_history(pid, 1, None, "INITIATED")
    insert_receipt(pid, outcome="APPLIED")  # APPLIED, yet the payment is not SUCCESS by it
    assert any("APPLIED capture but payment" in line for line in verify.problems())
