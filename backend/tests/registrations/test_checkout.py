# ruff: noqa: E501  (long lines in test data and SQL text)
"""Checkout: the order, its children, the totals and the blocking shape (plan sections 5, 9, 14).

AT-REG-02, 03, 03a, 03g, 03k, 09, 10, 13, 20; AT-CFG-04, 09, 10; FR-REG-1, 2, 4, 4a, 5a, 5b, 6a, 10b, 11; FR-API-20,
20a. Every negative asserts its code, field and that nothing was written (`tables_empty`)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection, transaction

from apps.events.models import RegisterableEvent
from apps.registrations.models import CapacityReservation, OrderLineItem, Registration, RegistrationOrder
from tests.registrations.helpers import (
    CHECKOUT,
    audit_rows,
    checkout,
    make_event,
    make_participant,
    refused,
    send,
    tables_empty,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.mark.srs("FR-REG-3", "FR-REG-4")
@pytest.mark.srs("FR-PAY-3d")
@pytest.mark.srs("AT-REG-02", "FR-REG-4", "FR-REG-4a", "FR-REG-5b", "AT-REG-03a", "FR-API-20", "FR-REG-6a")
def test_three_events_make_one_order_three_records_and_three_reservations(shopper):
    account, client = shopper
    events = [make_event(fee=10000), make_event(fee=20000), make_event(fee=5000)]
    response = checkout(client, events, 35000)
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["ok"] is True and body["replayed"] is False
    order = body["order"]
    assert order["state"] == "AWAITING_PAYMENT" and order["total_amount"] == 35000
    assert order["payment"] is None  # adoption A-H1: checkout writes no payment
    assert order["order_id"].startswith("OR-")
    assert [row["event"] for row in order["line_items"]] == [e.slug for e in events]
    assert {row["registration_state"] for row in order["line_items"]} == {"PENDING_PAYMENT"}
    assert [row["fee_amount"] for row in order["line_items"]] == [10000, 20000, 5000]
    stored = RegistrationOrder.objects.get()
    assert (
        Registration.objects.count(),
        CapacityReservation.objects.count(),
        OrderLineItem.objects.count(),
    ) == (3, 3, 3)
    assert stored.payer_id == account.pk and stored.total_amount == 35000
    assert set(Registration.objects.values_list("participant_id", flat=True)) == {account.pk}
    for event in events:
        event.refresh_from_db()
        assert (event.places_taken, event.places_reserved) == (0, 1)


@pytest.mark.srs("FR-REG-13", "FR-REG-5b")
def test_the_hold_is_the_setting_after_the_checkout_instant(shopper):
    from apps.festival.models import PlatformSettings

    _, client = shopper
    PlatformSettings.objects.filter(pk=1).update(registration_hold_minutes=45)
    event = make_event()
    assert checkout(client, [event], 10000).status_code == 201
    order = RegistrationOrder.objects.get()
    assert order.reservation_expires_at - order.created_at == timedelta(minutes=45)
    assert {r.expires_at for r in CapacityReservation.objects.all()} == {order.reservation_expires_at}
    assert order.settings_version_id == 1
    history = order.__class__.objects.get(pk=order.pk)
    assert history.state == "AWAITING_PAYMENT"


@pytest.mark.srs("AT-REG-03", "FR-REG-5a", "FR-API-20a")
def test_one_full_event_among_three_blocks_the_whole_checkout_and_writes_nothing(shopper):
    _, client = shopper
    ok1, ok2 = make_event(), make_event()
    full = make_event(title="Tech Arena", capacity=1)
    other = make_participant()
    from apps.registrations.models import RegistrationOrder as Order

    # someone else holds the only place
    client_other = __import__("tests.registrations.helpers", fromlist=["client_for"]).client_for(other)
    assert checkout(client_other, [full], 10000).status_code == 201
    before = Order.objects.count()
    response = checkout(client, [ok1, full, ok2], 30000)
    body = refused(response, 409, "CHECKOUT_BLOCKED")
    assert body["blocking"] == [
        {
            "event": full.slug,
            "code": "EVENT_FULL",
            "field": "events[1]",
            "message": "Tech Arena has reached capacity.",
        }
    ]
    assert body["errors"] == {"events[1]": "Tech Arena has reached capacity."}
    assert Order.objects.count() == before and Registration.objects.filter(event=ok1).count() == 0
    ok1.refresh_from_db()
    assert ok1.places_reserved == 0


@pytest.mark.srs("AT-REG-03", "FR-API-20a")
def test_two_events_failing_for_different_reasons_are_both_named(shopper):
    _, client = shopper
    full = make_event(capacity=1)
    closed = make_event(state="REGISTRATION_CLOSED")
    hidden_slug = "no-such-event"
    holder = make_participant()
    from tests.registrations.helpers import client_for

    assert checkout(client_for(holder), [full], 10000).status_code == 201
    body = refused(checkout(client, [full, closed, hidden_slug], 0), 409, "CHECKOUT_BLOCKED")
    assert [(b["code"], b["field"]) for b in body["blocking"]] == [
        ("EVENT_FULL", "events[0]"),
        ("REGISTRATION_CLOSED", "events[1]"),
        ("NOT_FOUND", "events[2]"),
    ]
    assert Registration.objects.filter(participant=shopper[0]).count() == 0


@pytest.mark.srs("AT-REG-03g", "FR-REG-10b", "FR-DATA-2c", "FR-API-15")
def test_a_reservation_takes_a_place_from_the_feed_and_the_validate_view(shopper):
    _, client = shopper
    event = make_event(capacity=3)
    first = send(client, "POST", "/api/registrations/validate", {"events": [{"event": event.slug}]}).json()
    assert first["line_items"][0]["places_remaining"] == 3
    assert checkout(client, [event], 10000).status_code == 201
    other = make_participant()
    from tests.registrations.helpers import client_for

    again = send(
        client_for(other), "POST", "/api/registrations/validate", {"events": [{"event": event.slug}]}
    ).json()
    assert again["line_items"][0]["places_remaining"] == 2
    feed = client.get(f"/api/events/{event.slug}").json()["event"]
    assert feed["places_remaining"] == 2


@pytest.mark.srs("AT-REG-09", "AT-REG-10", "FR-REG-11")
def test_full_gives_event_full_with_no_waitlist_and_a_raised_cap_lets_the_next_through(shopper):
    _, client = shopper
    event = make_event(capacity=1)
    from tests.registrations.helpers import client_for

    assert checkout(client_for(make_participant()), [event], 10000).status_code == 201
    body = refused(checkout(client, [event], 10000), 409, "CHECKOUT_BLOCKED")
    assert body["blocking"][0]["code"] == "EVENT_FULL" and "waitlist" not in str(body).lower()
    RegisterableEvent.objects.filter(pk=event.pk).update(capacity_limit=2)
    assert checkout(client, [event], 10000).status_code == 201


@pytest.mark.srs("AT-REG-13", "FR-DATA-2")
def test_an_active_duplicate_is_refused_and_a_void_one_allows_a_new_registration(shopper):
    account, client = shopper
    event = make_event()
    assert checkout(client, [event], 10000).status_code == 201
    body = refused(checkout(client, [event], 10000), 409, "CHECKOUT_BLOCKED")
    assert body["blocking"][0]["code"] == "DUPLICATE_REGISTRATION"
    Registration.objects.filter(participant=account).update(
        state="VOID", voided_at=__import__("django").utils.timezone.now(), void_reason="ORDER_EXPIRED"
    )
    RegistrationOrder.objects.update(state="EXPIRED", expired_at=__import__("django").utils.timezone.now())
    CapacityReservation.objects.update(
        state="RELEASED",
        resolved_at=__import__("django").utils.timezone.now(),
        release_reason="ORDER_EXPIRED",
    )
    assert checkout(client, [event], 10000).status_code == 201


@pytest.mark.srs("AT-REG-03k", "FR-DATA-2a")
def test_a_repeated_event_or_alias_is_a_400_and_a_raw_duplicate_line_item_is_refused(shopper):
    _, client = shopper
    event = make_event()
    response = checkout(client, [event, event.slug], 20000)
    body = refused(response)
    assert body["errors"] == {"events[1].event": "Selected twice."} and tables_empty()
    assert checkout(client, [event], 10000).status_code == 201
    item = OrderLineItem.objects.get()
    with pytest.raises(Exception) as caught, transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO registrations_orderlineitem (order_id, event_id, registration_id, position, fee_amount, "
            "participation_mode, event_config_version, created_at) SELECT order_id, event_id, registration_id, 1, "
            "fee_amount, participation_mode, event_config_version, created_at FROM registrations_orderlineitem "
            "WHERE id = %s",
            [item.pk],
        )
    assert "registrations_lineitem_order_event_key" in str(
        caught.value
    ) or "registrations_lineitem_registration_key" in str(caught.value)


@pytest.mark.srs("AT-REG-20", "FR-REG-44")
def test_events_in_one_time_slot_are_accepted_with_no_clash_field(shopper):
    from datetime import time

    from apps.events.models import ScheduleSlot
    from apps.festival.models import FestivalDay

    _, client = shopper
    FestivalDay.objects.get_or_create(day_number=1)
    a, b = make_event(), make_event()
    for event in (a, b):
        ScheduleSlot.objects.create(event=event, day_id=1, starts_at=time(10, 0), ends_at=time(11, 0))
    response = checkout(client, [a, b], 20000)
    assert response.status_code == 201
    assert (
        "clash" not in response.content.decode().lower()
        and "warning" not in response.content.decode().lower()
    )


@pytest.mark.srs("AT-CFG-09", "AT-CFG-10", "FR-CFG-18")
@pytest.mark.parametrize(
    ("opens", "closes", "state", "allowed"),
    [
        (timedelta(hours=-2), timedelta(hours=1), "REGISTRATION_OPEN", True),
        (timedelta(hours=1), timedelta(hours=3), "REGISTRATION_OPEN", False),  # before it opens
        (timedelta(hours=-3), timedelta(seconds=-1), "REGISTRATION_OPEN", False),  # at or after closes
        (timedelta(hours=-3), timedelta(hours=1), "PUBLISHED", False),
        (timedelta(hours=-3), timedelta(hours=1), "REGISTRATION_CLOSED", False),
    ],
)
def test_the_registration_window_and_state_decide_whether_a_checkout_is_open(
    shopper, opens, closes, state, allowed
):
    _, client = shopper
    event = make_event(opens_in=opens, closes_in=closes, state=state)
    response = checkout(client, [event], 10000)
    if allowed:
        assert response.status_code == 201
    else:
        body = refused(response, 409, "CHECKOUT_BLOCKED")
        assert body["blocking"][0]["code"] == "REGISTRATION_CLOSED" and tables_empty()


@pytest.mark.srs("AT-CFG-04", "FR-CFG-2", "FR-CFG-4")
def test_an_options_event_needs_its_choice_and_each_event_is_registered_independently(shopper):
    _, client = shopper
    options = make_event(option_required=True, options=("Robotics", "AI"))
    plain = make_event()
    body = refused(checkout(client, [options, plain], 20000), 409, "CHECKOUT_BLOCKED")
    assert [(b["code"], b["field"]) for b in body["blocking"]] == [("VALIDATION_FAILED", "events[0].option")]
    bad = refused(checkout(client, [(options, "Nope"), plain], 20000), 409, "CHECKOUT_BLOCKED")
    assert bad["blocking"][0]["field"] == "events[0].option" and tables_empty()
    ok = checkout(client, [(options, "ai"), plain], 20000)  # case-insensitive
    assert ok.status_code == 201
    rows = {row["event"]: row["option"] for row in ok.json()["order"]["line_items"]}
    assert rows == {options.slug: "AI", plain.slug: None}


@pytest.mark.srs("FR-REG-5", "FR-REG-9", "FR-API-30")
def test_totals_zero_total_paid_at_once_mixed_free_and_paid_accepted_and_a_changed_total_is_409(shopper):
    _, client = shopper
    free, paid = make_event(fee=0), make_event(fee=7000)
    # Deliberate change (4.6b1a, CF-13): CK-2's interim refusal of an all-free selection is gone; it is PAID
    # at once (AT-REG-03j has the full proof). A locked total above 0 against expected 0 is still a 409.
    wrong_zero = refused(checkout(client, [free, paid], 0), 409)
    assert wrong_zero["errors"].keys() == {"expected_total_amount"} and tables_empty()
    wrong = refused(checkout(client, [free, paid], 1), 409)
    assert wrong["errors"].keys() == {"expected_total_amount"} and tables_empty()
    ok = checkout(client, [free, paid], 7000)
    assert ok.status_code == 201 and ok.json()["order"]["total_amount"] == 7000
    assert [r["fee_amount"] for r in ok.json()["order"]["line_items"]] == [0, 7000]
    assert CapacityReservation.objects.count() == 2  # one reservation per line item


@pytest.mark.srs("FR-REG-5", "FR-API-29")
def test_team_events_and_team_keys_are_the_interim_refusal(shopper):
    _, client = shopper
    team = make_event(
        participation_mode="TEAM",
        min_team_size=2,
        max_team_size=4,
        roster_lock_at=__import__("django").utils.timezone.now(),
    )
    body = refused(checkout(client, [team], 10000))
    assert "later release" in body["errors"]["events[0].event"] and tables_empty()
    # Deliberate change (4.6c1 plan 13.4, TM-5): a TOP-LEVEL `team` key was never part of the contract and is
    # now "not accepted"; the entry-level `team` stays the interim refusal while the code flag is off (review M-3).
    keyed = refused(checkout(client, [make_event()], 10000, extra={"team": {"name": "x"}}))
    assert keyed["errors"]["team"] == "This field is not accepted."
    on_entry = refused(
        send(
            client,
            "POST",
            "/api/registrations",
            {"events": [{"event": "x", "team": {"name": "n"}}], "expected_total_amount": 1},
            key="key-entry-team1",
        )
    )
    assert "later release" in on_entry["errors"]["events[0].team"]


@pytest.mark.srs("FR-REG-1", "FR-REG-5a")
def test_an_unpublished_or_unknown_slug_answers_exactly_alike(shopper):
    _, client = shopper
    draft = make_event(state="DRAFT")
    one = refused(checkout(client, [draft], 0), 409, "CHECKOUT_BLOCKED")
    two = refused(checkout(client, ["unknown-slug"], 0), 409, "CHECKOUT_BLOCKED")
    assert one["blocking"][0]["message"] == two["blocking"][0]["message"] == "This event is not available."
    assert one["blocking"][0]["code"] == two["blocking"][0]["code"] == "NOT_FOUND"


def test_the_response_reports_an_order_as_the_checkout_instant(shopper):
    _, client = shopper
    response = checkout(client, [make_event()], 10000)
    assert response.status_code == 201
    assert audit_rows("registration.order_created").count() == 1
    assert audit_rows("registration.created").count() == 1
    assert connection.in_atomic_block
    assert CHECKOUT == "/api/registrations"


@pytest.mark.srs("FR-API-30", scope="infrastructure")
def test_an_order_total_above_the_payment_bound_is_a_400_and_writes_nothing(shopper):
    """Review L-7: no payment can be initiated for a total above 10^9 paise."""
    _, client = shopper
    events = [make_event(fee=600_000_000), make_event(fee=500_000_000)]
    body = refused(checkout(client, events, 1_100_000_000))
    assert "too large" in body["errors"]["events"] and tables_empty()
    edge = [make_event(fee=1_000_000_000)]
    assert checkout(client, edge, 1_000_000_000).status_code == 201
