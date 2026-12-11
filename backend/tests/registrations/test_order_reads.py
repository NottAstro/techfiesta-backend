# ruff: noqa: E501  (long lines in test data and SQL text)
"""FR-API-20c, FR-PAY-3c, 3d at infrastructure scope (plan section 9): own orders and registrations, newest
first, with the state history and each child's current state."""

from __future__ import annotations

import pytest

from apps.registrations import tasks
from apps.registrations.models import RegistrationOrder
from tests.registrations.helpers import checkout, lapse, make_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.mark.srs("FR-API-20c", "FR-PAY-3c", "FR-PAY-3d", scope="infrastructure")
def test_the_order_detail_has_the_history_and_each_childs_current_state(shopper):
    _, client = shopper
    event = make_event()
    created = checkout(client, [event], 10000).json()["order"]
    detail = client.get(f"/api/orders/{created['order_id']}").json()["order"]
    assert detail["state"] == "AWAITING_PAYMENT" and detail["payment"] is None
    assert [h["to"] for h in detail["state_history"]] == ["AWAITING_PAYMENT"] and detail["state_history"][0][
        "from"
    ] is None
    assert detail["created_at"] and detail["expired_at"] is None
    order = RegistrationOrder.objects.get()
    lapse(order)
    tasks.expire_orders.apply().get()
    after = client.get(f"/api/orders/{created['order_id']}").json()["order"]
    assert after["state"] == "EXPIRED" and after["line_items"][0]["registration_state"] == "VOID"
    assert [h["to"] for h in after["state_history"]] == ["AWAITING_PAYMENT", "EXPIRED"] and after[
        "expired_at"
    ]
    registration = client.get(f"/api/registrations/{created['line_items'][0]['registration_id']}").json()[
        "registration"
    ]
    assert registration["state"] == "VOID" and registration["void_reason"] == "ORDER_EXPIRED"
    assert registration["event"] == {"id": event.ref, "slug": event.slug, "title": event.title}
    assert registration["is_paid"] is False and registration["order_id"] == created["order_id"]


def test_lists_are_newest_first_and_paged(shopper):
    _, client = shopper
    first = checkout(client, [make_event()], 10000).json()["order"]["order_id"]
    second = checkout(client, [make_event()], 10000).json()["order"]["order_id"]
    body = client.get("/api/orders?page_size=1").json()
    assert body["ok"] and body["count"] == 2 and [o["order_id"] for o in body["results"]] == [second]
    assert body["next"] is not None
    page2 = client.get("/api/orders?page_size=1&page=2").json()
    assert [o["order_id"] for o in page2["results"]] == [first]
    assert client.get("/api/orders?page=9").status_code == 404
    registrations = client.get("/api/registrations").json()
    assert registrations["count"] == 2
