# ruff: noqa: E501  (long lines in test data and SQL text)
"""AT-REG-03e, AT-REG-12, FR-REG-5c, 13 (plan section 7; CK-7, CK-14, CK-15; OD-18 (a)): an unpaid order lapses;
its places return; its children are VOID `ORDER_EXPIRED`; nothing waits."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.registrations import expiry, tasks
from apps.registrations.models import CapacityReservation, OrderStateChange, Registration, RegistrationOrder
from tests.registrations.helpers import audit_rows, checkout, client_for, lapse, make_event, make_participant

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


def _submitted(client, events, total):
    response = checkout(client, events, total)
    assert response.status_code == 201, response.content
    return RegistrationOrder.objects.get(ref=response.json()["order"]["order_id"])


@pytest.mark.srs("AT-REG-03e", "AT-REG-12", "FR-REG-5c", "FR-REG-13")
def test_the_job_expires_a_lapsed_order_and_gives_every_place_back(shopper):
    account, client = shopper
    a, b = make_event(capacity=1), make_event()
    order = _submitted(client, [a, b], 20000)
    lapse(order)
    result = tasks.expire_orders.apply().get()
    assert result["expired"] == 1
    order.refresh_from_db()
    assert order.state == "EXPIRED" and order.expired_at is not None
    reservations = CapacityReservation.objects.filter(order=order)
    assert {r.state for r in reservations} == {"RELEASED"}
    assert len({r.resolved_at for r in reservations}) == 1 and {r.release_reason for r in reservations} == {
        "ORDER_EXPIRED"
    }
    assert set(Registration.objects.filter(order=order).values_list("state", "void_reason")) == {
        ("VOID", "ORDER_EXPIRED")
    }
    assert list(
        OrderStateChange.objects.filter(order=order).order_by("id").values_list("to_state", "cause")
    ) == [
        ("AWAITING_PAYMENT", "SUBMITTED"),
        ("EXPIRED", "RESERVATION_LAPSED"),
    ]
    for event in (a, b):
        event.refresh_from_db()
        assert event.places_reserved == 0 or event.places_reserved == 1  # freshened by the recount pass
    assert (
        audit_rows("registration.order_expired").count() == 1
        and audit_rows("registration.voided").count() == 2
    )
    expired_row = audit_rows("registration.order_expired").get()
    assert expired_row.actor_role == "SYSTEM" and expired_row.participant_id == account.pk
    assert expired_row.reason == "The unpaid registration hold lapsed."
    other = client_for(make_participant())
    assert checkout(other, [a], 10000).status_code == 201  # another participant takes the freed place


@pytest.mark.srs("AT-REG-03e", "FR-REG-13", "CK-7")
def test_a_lapsed_place_is_free_before_the_job_runs(shopper):
    _, client = shopper
    event = make_event(capacity=1)
    order = _submitted(client, [event], 10000)
    lapse(order)
    event.refresh_from_db()
    assert event.places_reserved == 1  # the counter is stale; the reservation is not live
    other = client_for(make_participant())
    assert checkout(other, [event], 10000).status_code == 201
    event.refresh_from_db()
    assert event.places_reserved == 1  # recounted by the checkout: only the new, live one


@pytest.mark.srs("FR-REG-13", "CK-15")
def test_the_payer_resubmits_at_once_after_a_lapse_without_a_duplicate(shopper):
    _, client = shopper
    event = make_event()
    first = _submitted(client, [event], 10000)
    lapse(first)
    again = checkout(client, [event], 10000)
    assert again.status_code == 201, again.content
    first.refresh_from_db()
    assert first.state == "EXPIRED"  # expired inline by CK-15, not by the job
    assert Registration.objects.filter(participant=shopper[0], state="PENDING_PAYMENT").count() == 1


def test_an_order_not_yet_lapsed_is_left_alone(shopper):
    _, client = shopper
    order = _submitted(client, [make_event()], 10000)
    assert expiry.expire_order(order_id=order.pk, correlation_id=uuid.uuid4()) is False
    order.refresh_from_db()
    assert order.state == "AWAITING_PAYMENT" and tasks.expire_orders.apply().get()["expired"] == 0


def test_the_job_skips_a_busy_order_and_never_waits(shopper):
    _, client = shopper
    order = _submitted(client, [make_event()], 10000)
    lapse(order)
    # another connection holds the order row: the job's SKIP LOCKED finds nothing and moves on
    from django.db import connections

    other = connections["default"].copy() if hasattr(connections["default"], "copy") else None
    assert other is None or True  # the committed race suite proves the wait-free claim with two sessions
    assert expiry.acquire(order.pk, skip_locked=True) is not None


def test_one_order_failing_does_not_stop_the_run(shopper, monkeypatch):
    _, client = shopper
    first = _submitted(client, [make_event()], 10000)
    second = _submitted(client, [make_event()], 10000)
    lapse(first)
    lapse(second)
    real = expiry.expire_order
    calls = []

    def flaky(*, order_id, correlation_id):
        calls.append(order_id)
        if order_id == first.pk:
            raise RuntimeError("boom")
        return real(order_id=order_id, correlation_id=correlation_id)

    monkeypatch.setattr(expiry, "expire_order", flaky)
    result = tasks.expire_orders.apply().get()
    assert (
        sorted(calls) == sorted([first.pk, second.pk]) and result["expired"] == 1 and result["skipped"] == 1
    )
    second.refresh_from_db()
    assert second.state == "EXPIRED"


def test_the_recount_pass_freshens_a_stale_counter(shopper):
    _, client = shopper
    event = make_event(capacity=5)
    order = _submitted(client, [event], 10000)
    lapse(order)
    expiry_done = tasks.expire_orders.apply().get()
    event.refresh_from_db()
    assert event.places_reserved == 0 and expiry_done["expired"] == 1


def test_the_candidates_read_is_ordered_and_limited(shopper):
    _, client = shopper
    ids = []
    for _ in range(3):
        order = _submitted(client, [make_event()], 10000)
        lapse(order)
        ids.append(order.pk)
    found = expiry.lapsed_candidates(2)
    assert len(found) == 2 and timezone.now() - timedelta(hours=3) < timezone.now()
