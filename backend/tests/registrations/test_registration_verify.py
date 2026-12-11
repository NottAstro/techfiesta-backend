# ruff: noqa: E501  (long lines in test data and SQL text)
"""`registrations_verify` (plan section 7.3; AT-PAY-23, AT-PAY-25 at infrastructure scope; FR-DATA-2b; ED-05):
each planted disagreement is found (owner role, user triggers disabled inside the test's own transaction)."""

from __future__ import annotations

import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.events.models import RegisterableEvent
from apps.registrations import tasks, verify
from apps.registrations.models import RegistrationOrder
from tests.registrations.helpers import checkout, client_for, lapse, make_event, make_participant, planted

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


def _order(shopper, **event_columns):
    account, client = shopper
    event = make_event(**event_columns)
    assert checkout(client, [event], event.fee_amount).status_code == 201
    return RegistrationOrder.objects.get(payer=account), event


@pytest.mark.srs("FR-DATA-2b", "AT-PAY-23", scope="infrastructure")
def test_a_clean_world_has_no_problem(shopper):
    _order(shopper)
    assert verify.problems() == []
    out = io.StringIO()
    call_command("registrations_verify", stdout=out)
    assert "registrations_verify: OK" in out.getvalue() and "orders checked: 1" in out.getvalue()


@pytest.mark.srs("FR-DATA-2b", "AT-PAY-23", scope="infrastructure")
def test_a_total_mismatch_is_found(shopper):
    order, _ = _order(shopper)
    planted([("UPDATE registrations_registrationorder SET total_amount = 1 WHERE id = %s", [order.pk])])
    assert any("total differs" in p and order.ref in p for p in verify.problems())
    with pytest.raises(CommandError):
        call_command("registrations_verify", stdout=io.StringIO())


@pytest.mark.srs("FR-DATA-2b", scope="infrastructure")
def test_an_under_counted_counter_is_found(shopper):
    _, event = _order(shopper, capacity=5)
    RegisterableEvent.objects.filter(pk=event.pk).update(places_reserved=0)
    assert any(event.ref in p and "below its 1 live" in p for p in verify.problems())
    RegisterableEvent.objects.filter(pk=event.pk).update(
        places_reserved=1
    )  # the deferred bound fires at the end


@pytest.mark.srs("FR-DATA-2b", scope="infrastructure")
def test_an_orphaned_registration_is_found(shopper):
    order, _ = _order(shopper)
    planted([("DELETE FROM registrations_orderlineitem WHERE order_id = %s", [order.pk])])
    assert any("one to one" in p for p in verify.problems())


@pytest.mark.srs("AT-PAY-25", scope="infrastructure")
def test_an_active_reservation_on_an_expired_order_is_found(shopper):
    order, _ = _order(shopper)
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET state = 'EXPIRED', expired_at = statement_timestamp() "
                "WHERE id = %s",
                [order.pk],
            )
        ]
    )
    found = verify.problems()
    assert any("ACTIVE reservation on an order" in p for p in found)
    assert any("EXPIRED but a reservation" in p for p in found)


@pytest.mark.srs("FR-DATA-2b", scope="infrastructure")
def test_a_foreign_payer_and_a_wrong_fee_are_found(shopper):
    order, event = _order(shopper)
    stranger = make_participant()
    planted(
        [
            (
                "UPDATE registrations_registration SET participant_id = %s WHERE order_id = %s",
                [stranger.pk, order.pk],
            ),
            (
                "UPDATE registrations_orderlineitem SET fee_amount = 999, event_config_version = event_config_version "
                "WHERE order_id = %s",
                [order.pk],
            ),
        ]
    )
    found = verify.problems()
    assert any("not the payer's" in p for p in found) and any("config snapshot" in p for p in found)
    assert event is not None


def test_a_stuck_job_and_a_missing_history_row_are_found(shopper):
    order, _ = _order(shopper)
    lapse(order, "3 hours")
    assert any("expiry job is stuck" in p for p in verify.problems())
    planted([("DELETE FROM registrations_orderstatechange WHERE order_id = %s", [order.pk])])
    assert any("no history row" in p for p in verify.problems())


@pytest.mark.srs("FR-REG-13", scope="infrastructure")
def test_repeated_unpaid_expiries_by_one_payer_are_a_notice_not_a_problem(shopper):
    account, client = shopper
    for _ in range(3):
        event = make_event()
        assert checkout(client, [event], event.fee_amount).status_code == 201
        lapse(RegistrationOrder.objects.filter(payer=account, state="AWAITING_PAYMENT").get())
        tasks.expire_orders.apply().get()
    assert verify.problems() == []
    assert verify.notices() == [f"payer #{account.pk}: 3 unpaid expiries"]
    out = io.StringIO()
    call_command("registrations_verify", stdout=out)
    assert "notice: payer" in out.getvalue() and client_for is not None
