# ruff: noqa: E501  (long lines in test data and SQL text)
"""CK-21, SD-88 (plan section 11): the exact audit rows of a checkout, and no personal value anywhere (A-M5: a
planted `campus_other` appears in no audit row, log line or response)."""

from __future__ import annotations

import logging

import pytest

from apps.audit.models import AuditLog
from tests.registrations.helpers import audit_rows, checkout, client_for, make_event, make_participant, send

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]
PLANTED = "Zorgon Institute of Odd Studies"


@pytest.mark.srs("FR-AUD-1", "CK-21", scope="infrastructure")
def test_a_checkout_writes_one_order_row_and_one_row_per_registration(shopper):
    account, client = shopper
    a, b = make_event(), make_event(option_required=True, options=("Alpha",))
    response = checkout(client, [a, (b, "Alpha")], 20000)
    assert response.status_code == 201
    order = audit_rows("registration.order_created").get()
    assert (order.actor_id, order.participant_id, order.new_status, order.previous_status) == (
        account.pk,
        account.pk,
        "AWAITING_PAYMENT",
        "",
    )
    assert set(order.metadata) == {"order", "total_amount", "events", "settings_version"}
    assert order.metadata["events"] == [a.ref, b.ref] and order.target_type == "registration_order"
    rows = list(audit_rows("registration.created"))
    assert [r.event_ref for r in rows] == [a.ref, b.ref]
    assert all(set(r.metadata) == {"order", "fee_amount", "option", "event_config_version"} for r in rows)
    assert rows[1].metadata["option"] == "Alpha" and rows[0].metadata["option"] is None
    assert len({r.correlation_id for r in [order, *rows]}) == 1  # one correlation id per submission


@pytest.mark.srs("NFR-PRIV-1", "FR-AUD-1", scope="infrastructure")
def test_no_personal_value_reaches_audit_logs_or_responses(shopper, caplog):
    account = make_participant(campus=None, campus_other=PLANTED)
    client = client_for(account)
    event = make_event(title="Plain Event")
    caplog.set_level(logging.DEBUG)
    created = checkout(client, [event], 10000)
    blocked = checkout(client, [event], 10000)
    dry = send(client, "POST", "/api/registrations/validate", {"events": [{"event": event.slug}]})
    reads = [client.get(u) for u in ("/api/orders", "/api/registrations")]
    surfaces = [r.content.decode() for r in (created, blocked, dry, *reads)]
    surfaces += [str(row.metadata) + row.reason + row.target_id for row in AuditLog.objects.all()]
    surfaces += [record.getMessage() for record in caplog.records]
    forbidden = (PLANTED, account.email, account.full_name, str(account.mobile or "@@"))
    for text in surfaces:
        for value in forbidden:
            assert value not in text
    assert shopper is not None
