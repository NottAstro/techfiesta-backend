# ruff: noqa: E501  (long lines in test data and SQL text)
"""Lock order (plan section 6.2; C-2 shape for 4.6a1): captured SQL shows the order of the locks of a checkout,
the job and the recount pass; every lock the job takes is `SKIP LOCKED`; the events are read again in a new
statement after G8 (L3); the checkout never locks an order or a payment `FOR UPDATE`."""

from __future__ import annotations

import re
import uuid

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.registrations import expiry, tasks
from apps.registrations.models import RegistrationOrder
from tests.registrations.helpers import checkout, lapse, make_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]
LOCK = re.compile(
    r"FROM\s+\"?(\w+)\"?\s+WHERE\s+(?:\"?\w+\"?\.)?\"?id\"?\s*=\s*(\d+)\s+(FOR [A-Z ]+?)(?: SKIP LOCKED)?\s*$",
    re.I,
)


def locks_of(captured) -> list[tuple[str, str, str, bool]]:
    found = []
    for query in captured:
        sql = query["sql"]
        match = LOCK.search(sql)
        if match:
            found.append(
                (match.group(1), match.group(2), match.group(3).upper(), "SKIP LOCKED" in sql.upper())
            )
    return found


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", scope="infrastructure")
def test_a_checkout_locks_the_payer_then_the_events_ascending_then_reads_them_again(shopper):
    account, client = shopper
    third, first, second = make_event(), make_event(), make_event()
    ordered = sorted([first, second, third], key=lambda e: e.pk)
    with CaptureQueriesContext(connection) as captured:
        assert checkout(client, [third, first, second], 30000).status_code == 201
    taken = locks_of(captured.captured_queries)
    payer = [
        i for i, (t, pk, mode, _) in enumerate(taken) if t == "accounts_account" and pk == str(account.pk)
    ]
    events = [(i, pk, mode) for i, (t, pk, mode, _) in enumerate(taken) if t == "events_registerableevent"]
    assert payer and payer[-1] < events[0][0]  # G1 before G8
    assert all(mode == "FOR NO KEY UPDATE" for _, _, mode in events)
    assert [int(pk) for _, pk, _ in events] == [e.pk for e in ordered]  # ascending pk
    assert not any(mode == "FOR UPDATE" for _, _, mode, _ in taken)
    sqls = [q["sql"] for q in captured.captured_queries]
    last_lock = max(
        i for i, q in enumerate(sqls) if "events_registerableevent" in q and "FOR NO KEY UPDATE" in q
    )
    reread = [
        i
        for i, q in enumerate(sqls)
        if i > last_lock and 'FROM "events_registerableevent"' in q and "FOR " not in q
    ]
    assert reread, "L3: the events are read again in a new statement after G8"


def test_the_job_takes_every_lock_skip_locked_and_never_an_event(shopper):
    _, client = shopper
    event = make_event()
    assert checkout(client, [event], 10000).status_code == 201
    order = RegistrationOrder.objects.get()
    lapse(order)
    with CaptureQueriesContext(connection) as captured:
        assert expiry.expire_order(order_id=order.pk, correlation_id=uuid.uuid4()) is True
    taken = locks_of(captured.captured_queries)
    assert [t for t, *_ in taken] == ["accounts_account", "registrations_registrationorder"]
    assert all(skip for *_, skip in taken)
    assert [mode for _, _, mode, _ in taken] == ["FOR KEY SHARE", "FOR NO KEY UPDATE"]
    assert not any(
        "events_registerableevent" in q["sql"] and "FOR " in q["sql"] for q in captured.captured_queries
    )


def test_the_recount_pass_locks_an_event_skip_locked_only_for_a_stale_counter(shopper):
    _, client = shopper
    event = make_event(capacity=4)
    assert checkout(client, [event], 10000).status_code == 201
    lapse(RegistrationOrder.objects.get())
    with CaptureQueriesContext(connection) as captured:
        tasks.recount_pass()
    event_locks = [t for t in locks_of(captured.captured_queries) if t[0] == "events_registerableevent"]
    assert event_locks == [("events_registerableevent", str(event.pk), "FOR NO KEY UPDATE", True)]
