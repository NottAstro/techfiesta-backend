# ruff: noqa: E501  (long lines in test data)
"""T-13 (AN-7, AN-7a): a blocked checkout leaves one de-duplicated, capped audit row, written after the
rollback, naming event refs and blocking codes only. FR-ANL-2 "blocked checkouts with the events that
caused them"."""

from __future__ import annotations

import pytest
from django.core.cache import cache

from apps.audit.models import AuditLog
from apps.registrations import blocked_audit
from tests.analytics.world import admin_api, group, value
from tests.registrations.helpers import (
    all_immediate,
    checkout,
    client_for,
    make_event,
    make_participant,
    refused,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
ACTION = "registration.checkout_blocked"


@pytest.fixture(autouse=True)
def _clean_limiter_store():
    cache.clear()
    yield
    cache.clear()
    all_immediate()


def rows():
    return AuditLog.objects.filter(action=ACTION).order_by("id")


def blocked(client, event, total=0):
    return refused(checkout(client, [event], total), 409, "CHECKOUT_BLOCKED")


@pytest.mark.srs("FR-ANL-2")
def test_a_blocked_checkout_writes_one_row_after_the_rollback_with_refs_and_codes_only():
    shopper = make_participant()
    event = make_event(state="REGISTRATION_CLOSED")
    body = blocked(client_for(shopper), event)
    assert body["blocking"][0]["code"] == "REGISTRATION_CLOSED"
    from apps.registrations.models import RegistrationOrder

    assert RegistrationOrder.objects.count() == 0
    (row,) = rows()
    assert row.actor_id == shopper.pk and row.participant_id == shopper.pk
    assert row.metadata == {"events": [event.ref], "codes": ["REGISTRATION_CLOSED"]}


def test_an_unknown_slug_records_its_code_and_no_event_ref():
    client = client_for(make_participant())
    blocked(client, "no-such-event")
    (row,) = rows()
    assert row.metadata == {"events": [], "codes": ["NOT_FOUND"]}


def test_a_successful_checkout_and_its_replay_write_no_blocked_row():
    shopper = make_participant()
    client = client_for(shopper)
    event = make_event()
    assert checkout(client, [event], 10000, key="the-same-key-0001").status_code == 201
    assert checkout(client, [event], 10000, key="the-same-key-0001").status_code in (200, 201)
    assert rows().count() == 0


def test_the_same_participant_events_and_codes_within_ten_minutes_write_one_row():
    shopper = make_participant()
    client = client_for(shopper)
    event = make_event(state="REGISTRATION_CLOSED")
    for _ in range(3):
        blocked(client, event)
    assert rows().count() == 1
    # another participant blocked by the same event is a different row
    blocked(client_for(make_participant()), event)
    assert rows().count() == 2


def test_the_twenty_first_distinct_attempt_in_an_hour_writes_none():
    shopper = make_participant()
    client = client_for(shopper)
    for _ in range(blocked_audit.HOURLY_LIMIT):
        blocked(client, make_event(state="REGISTRATION_CLOSED"))
    assert rows().count() == blocked_audit.HOURLY_LIMIT
    body = blocked(client, make_event(state="REGISTRATION_CLOSED"))  # the answer is unchanged
    assert body["code"] == "CHECKOUT_BLOCKED"
    assert rows().count() == blocked_audit.HOURLY_LIMIT


def test_the_limiter_raising_leaves_the_answer_unchanged_and_writes_no_row(monkeypatch):
    client = client_for(make_participant())
    event = make_event(state="REGISTRATION_CLOSED")

    real_add = cache.add

    def broken(key, *args, **kwargs):
        if str(key).startswith("rl:checkout-blocked"):  # only this limiter's store is down: the
            raise ConnectionError("the store is down")  # checkout's own limiter (ED-05) still works
        return real_add(key, *args, **kwargs)

    monkeypatch.setattr(cache, "add", broken)
    body = blocked(client, event)
    assert body["blocking"][0]["code"] == "REGISTRATION_CLOSED"
    assert rows().count() == 0


def test_the_audit_insert_failing_leaves_the_answer_unchanged(monkeypatch):
    client = client_for(make_participant())
    event = make_event(state="REGISTRATION_CLOSED")

    def broken(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(blocked_audit.audit, "record", broken)
    assert blocked(client, event)["code"] == "CHECKOUT_BLOCKED"


def test_the_limiter_keys_hold_no_personal_value_and_the_row_no_other_key():
    shopper = make_participant()
    event = make_event(state="REGISTRATION_CLOSED")
    blocked(client_for(shopper), event)
    (row,) = rows()
    assert set(row.metadata) == {"events", "codes"}
    keys = [k for k in getattr(cache, "_cache", {})]
    assert all(shopper.unique_user_id not in str(k) and shopper.email not in str(k) for k in keys)


@pytest.mark.srs("FR-ANL-2", "FR-ANL-3")
def test_the_dashboard_counts_blocked_checkouts_per_event_and_code_de_duplicated():
    event = make_event(state="REGISTRATION_CLOSED")
    shopper_client = client_for(make_participant())
    for _ in range(4):
        blocked(shopper_client, event)  # one row
    blocked(client_for(make_participant()), event)  # a second row
    api = admin_api()
    body = group(api, "orders")
    assert value(body, "orders.blocked_checkouts") == 2
    assert value(body, f"orders.blocked_by_event.{event.ref}") == 2
    assert value(body, "orders.blocked_by_code.REGISTRATION_CLOSED") == 2
    drill = next(f for f in body["figures"] if f["key"] == "orders.blocked_checkouts")["drill"]
    assert drill == {"route": "/reports/records/blocked-checkouts", "params": {}}


def test_a_global_hourly_ceiling_caps_the_rows_over_every_participant(monkeypatch):
    monkeypatch.setattr(blocked_audit, "GLOBAL_HOURLY_LIMIT", 2)
    event = make_event(state="REGISTRATION_CLOSED")
    for _ in range(4):
        blocked(client_for(make_participant()), event)  # four different participants, one shape each
    assert rows().count() == 2
