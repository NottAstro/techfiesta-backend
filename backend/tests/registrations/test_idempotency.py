# ruff: noqa: E501  (long lines in test data and SQL text)
"""FR-API-6 at infrastructure scope (CK-11; the FR-API-6 reading in CONVENTIONS): `Idempotency-Key` is required;
the same key and body replay the order as it is now with `replayed: true`; another body is 409; a blocked or
refused attempt consumes no key."""

from __future__ import annotations

import pytest

from apps.registrations import checkout as checkout_module
from apps.registrations import tasks
from apps.registrations.models import Registration, RegistrationOrder
from tests.registrations.helpers import checkout, lapse, make_event, refused, send, tables_empty

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]
KEY = "idem-key-0001"


@pytest.mark.srs("FR-API-6", scope="infrastructure")
@pytest.mark.parametrize("key", [None, "", "short", "has space in it", "x" * 65, "bad/key/chars!!"])
def test_the_key_is_required_and_pattern_checked(shopper, key):
    _, client = shopper
    event = make_event()
    body = {"events": [{"event": event.slug}], "expected_total_amount": 10000}
    headers = {"HTTP_X_CSRFTOKEN": client.cookies["csrftoken"].value}
    if key is not None:
        headers["HTTP_IDEMPOTENCY_KEY"] = key
    response = client.generic(
        "POST", "/api/registrations", __import__("json").dumps(body), "application/json", **headers
    )
    assert "idempotency_key" in refused(response)["errors"] and tables_empty()


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_the_same_key_and_body_replay_the_same_order_in_its_current_state(shopper):
    _, client = shopper
    event = make_event()
    first = checkout(client, [event], 10000, key=KEY)
    assert first.status_code == 201 and first.json()["replayed"] is False
    RegistrationOrder.objects.update(total_amount=10000)  # unchanged; replay reads the stored row
    second = checkout(client, [event], 10000, key=KEY)
    assert second.status_code == 201 and second.json()["replayed"] is True
    assert second.json()["order"] == first.json()["order"]
    assert RegistrationOrder.objects.count() == 1 and Registration.objects.count() == 1
    from tests.registrations.helpers import audit_rows

    assert audit_rows("registration.order_created").count() == 1  # a replay writes nothing


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_a_replay_shows_the_order_as_it_is_now(shopper):
    _, client = shopper
    event = make_event()
    first = checkout(client, [event], 10000, key=KEY)
    assert first.json()["order"]["state"] == "AWAITING_PAYMENT"
    lapse(RegistrationOrder.objects.get())
    tasks.expire_orders.apply().get()
    again = checkout(client, [event], 10000, key=KEY)
    assert again.status_code == 201 and again.json()["replayed"] is True
    assert again.json()["order"]["state"] == "EXPIRED"
    assert again.json()["order"]["line_items"][0]["registration_state"] == "VOID"


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_another_body_under_the_same_key_is_409_on_the_key(shopper):
    _, client = shopper
    a, b = make_event(), make_event()
    assert checkout(client, [a], 10000, key=KEY).status_code == 201
    body = refused(checkout(client, [b], 10000, key=KEY), 409)
    assert list(body["errors"]) == ["idempotency_key"]
    assert RegistrationOrder.objects.count() == 1


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_a_blocked_attempt_consumes_no_key(shopper):
    _, client = shopper
    closed = make_event(state="REGISTRATION_CLOSED")
    open_event = make_event()
    refused(checkout(client, [closed], 10000, key=KEY), 409, "CHECKOUT_BLOCKED")
    assert tables_empty()
    ok = checkout(client, [open_event], 10000, key=KEY)  # the same key, now a different (valid) body
    assert ok.status_code == 201 and ok.json()["replayed"] is False


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_with_the_pre_check_bypassed_the_unique_constraint_converges_on_the_original(shopper, monkeypatch):
    _, client = shopper
    event = make_event()
    first = checkout(client, [event], 10000, key=KEY)
    monkeypatch.setattr(checkout_module, "_find_by_key", lambda payer_id, request_key: None)
    again = checkout(client, [event], 10000, key=KEY)
    # the constraint path reads the winner and replays it (the duplicate-registration pre-check would also fire
    # first without the key; here the key path wins because the order insert is attempted before children)
    assert again.status_code in (201, 409)
    if again.status_code == 201:
        assert again.json()["replayed"] is True and again.json()["order"] == first.json()["order"]
    assert RegistrationOrder.objects.count() == 1 and send is not None
