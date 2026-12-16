# ruff: noqa: E501, F811  (long test lines; the registration fixtures are imported by name)
"""4.9c groundwork: the condition signal the confirm hook inserts, and the payer and receipt-instant reads
(plan sections 4, 5.1 and 5.2; CL-13, CL-17, CL-21)."""

from __future__ import annotations

import importlib
import uuid

import pytest
from django.db import DatabaseError, connection, transaction

from apps.accounts.models import Role
from apps.challenges import facts
from apps.challenges.models import ChallengeConditionSignal
from apps.payments import reconcile
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment, WebhookReceipt
from apps.registrations import confirm_hooks, reevaluation
from apps.registrations.models import Registration
from tests.festival.fest_helpers import make_account
from tests.payments.helpers import deliver

# `_fake_gateway` comes with the registration fixtures.
from tests.registrations.conftest import _fake_gateway, settled, shopper, team_on  # noqa: F401
from tests.registrations.helpers import checkout, make_event
from tests.registrations.test_confirmation import start
from tests.registrations.test_team_confirmation import build, pay, rows_of_order

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


def signals():
    return list(ChallengeConditionSignal.objects.order_by("registration_id"))


def test_a_paid_confirmation_leaves_one_pending_signal_that_a_repeat_keeps(shopper):
    account, client = shopper
    event = make_event(fee=10000)
    payment, ref = start(client, [event], 10000)
    assert signals() == []
    assert deliver(payment).status_code == 200
    row = Registration.objects.get(order__ref=ref)
    [signal] = signals()
    assert (signal.registration_id, signal.participant_id, signal.event_id) == (row.pk, account.pk, event.pk)
    assert signal.registration_confirmed_at == row.confirmed_at
    assert (signal.cause, signal.state, signal.processed_at) == ("PAYMENT", "PENDING", None)
    confirm_hooks.fire([row.pk], instant=row.confirmed_at, cause=confirm_hooks.TEAM)
    assert [(s.pk, s.cause) for s in signals()] == [(signal.pk, "PAYMENT")]


def test_zero_total_and_team_confirmations_signal_every_row(shopper):
    _, client = shopper
    assert checkout(client, [make_event(fee=0)], 0).status_code == 201
    _, _, _, leader, order_ref, _ = build(2)
    pay(leader, order_ref)
    assert sorted(s.cause for s in signals()) == ["TEAM", "TEAM", "TEAM", "ZERO_TOTAL"]
    assert reevaluation.run()["confirmed"] == 0 and len(signals()) == 4


def test_the_migration_refuses_to_unapply_while_a_signal_exists(shopper):
    guard = importlib.import_module("apps.challenges.migrations.0005_condition_signal").REVERSE_GUARD
    _, client = shopper
    assert checkout(client, [make_event(fee=0)], 0).status_code == 201
    with pytest.raises(DatabaseError, match="refusing to unapply"), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(guard)


def paid(client, total=10000):
    payment, ref = start(client, [make_event(fee=total)], total)
    return payment, Registration.objects.get(order__ref=ref)


def fact(row):
    return facts.payment_fact(registration_id=row.pk, participant_id=row.participant_id)


def test_the_payment_fact_is_the_first_accepted_webhook_receipt(shopper):
    _, client = shopper
    payment, row = paid(client)
    assert fact(row) is None
    assert deliver(payment, payment_id="pay_first").status_code == 200
    assert deliver(payment, payment_id="pay_first").status_code == 200  # a later repeat
    first = WebhookReceipt.objects.filter(payment=payment, outcome="APPLIED").get()
    assert fact(row) == facts.PaymentFact(Payment.objects.get(pk=payment.pk).pk, first.received_at)
    # someone else's id never reads this registration's payment
    assert facts.payment_fact(registration_id=row.pk, participant_id=row.participant_id + 1) is None


def test_a_refused_webhook_capture_is_not_the_instant(shopper):
    _, client = shopper
    payment, row = paid(client)
    assert deliver(payment, amount=1).status_code == 200  # AMOUNT_MISMATCH: never applied
    refused = WebhookReceipt.objects.get(payment=payment)
    assert refused.outcome == "AMOUNT_MISMATCH"
    assert deliver(payment).status_code == 200
    applied = WebhookReceipt.objects.get(payment=payment, outcome="APPLIED")
    assert fact(row).confirmed_at == applied.received_at > refused.received_at


def test_an_admin_applied_missed_capture_has_a_payer_but_no_webhook_instant(shopper):
    _, client = shopper
    payment, row = paid(client)
    sim.capture(gateway_order_id=payment.gateway_order_id, gateway_payment_id="pay_missed_chl")
    admin = make_account(Role.ADMIN)
    result = reconcile.apply_missed(
        payment_ref=payment.ref,
        actor_id=admin.pk,
        correlation_id=uuid.uuid4(),
        reason="The webhook was missed",
    )
    assert result.outcome == "APPLIED"
    assert facts.payer_payment(registration_id=row.pk, participant_id=row.participant_id).id == payment.pk
    assert fact(row) is None


def test_a_team_member_whose_leader_paid_has_no_payment(shopper):
    leader, _, _, client, order_ref, _ = build(2)
    pay(client, order_ref)
    rows = {row.participant_id: row for row in rows_of_order(order_ref)}
    mine = rows.pop(leader.pk)
    assert fact(mine) is not None
    assert [fact(row) for row in rows.values()] == [None, None]


def test_a_zero_total_registration_has_no_payment(shopper):
    _, client = shopper
    assert checkout(client, [make_event(fee=0)], 0).status_code == 201
    assert fact(Registration.objects.get()) is None
