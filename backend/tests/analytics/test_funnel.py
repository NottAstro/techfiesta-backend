"""T-8 (FR-ANL-5, 6; AN-9; AT-ANL-01 Partial): stages and drop-off on seeded states."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.attendance.models import AttendanceRecord
from apps.registrations.models import (
    CapacityReservation,
    OrderLineItem,
    OrderStateChange,
    Registration,
    RegistrationOrder,
)
from tests.analytics.world import admin_api, fetch
from tests.registrations.helpers import (
    _ids,
    make_event,
    make_participant,
    refs_new_registration,
    set_confirmed,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _voided(participant, event) -> Registration:
    """A VOID, unpaid registration (an order that expired), on an order built like `set_confirmed`'s."""
    now = timezone.now()
    order = RegistrationOrder.objects.create(
        ref=f"OR-{next(_ids):08d}".replace("0", "A")[:11],
        payer=participant,
        state="PAID",
        total_amount=event.fee_amount,
        reservation_expires_at=now + timedelta(hours=1),
        created_at=now - timedelta(minutes=5),
        paid_at=now - timedelta(minutes=1),
        settings_version_id=1,
        request_key=f"seed-{uuid.uuid4().hex[:16]}",
        request_hash="0" * 64,
        correlation_id=uuid.uuid4(),
    )
    reservation = CapacityReservation.objects.create(
        event=event, order=order, state="CONVERTED", places=1,
        expires_at=order.reservation_expires_at, created_at=order.created_at, resolved_at=now,
    )  # fmt: skip
    registration = Registration.objects.create(
        ref=refs_new_registration(), event=event, participant=participant, order=order,
        capacity_reservation=reservation, state="VOID", is_paid=False, voided_at=now,
        void_reason="ORDER_EXPIRED", event_config_version=event.config_version,
    )  # fmt: skip
    OrderLineItem.objects.create(
        order=order, event=event, registration=registration, position=0,
        fee_amount=event.fee_amount, participation_mode=event.participation_mode,
        event_config_version=event.config_version,
    )  # fmt: skip
    OrderStateChange.objects.create(
        order=order, from_state=None, to_state="PAID", cause="PAYMENT_SUCCEEDED",
        actor_type="SYSTEM", correlation_id=uuid.uuid4(),
    )  # fmt: skip
    return registration


def stage(body, key):
    return next(s for s in body["events"][0]["stages"] if s["key"] == key)["count"]


@pytest.mark.srs("FR-ANL-5", "FR-ANL-6", "AT-ANL-01")
def test_stage_counts_and_drop_off_with_void_counted_as_registered():
    event = make_event()
    for _ in range(4):
        set_confirmed(make_participant(), event)
    Registration.objects.filter(event=event).order_by("id")[:1]
    first = Registration.objects.filter(event=event).order_by("id").first()
    Registration.objects.filter(pk=first.pk).update(state="CHECKED_IN")
    # Merge fix (4.6e): a CHECKED_IN registration needs its attendance record at commit.
    AttendanceRecord.objects.create(
        ref="CI-ZZZZZZZZ", registration=first, event=event, participant=first.participant,
        staff=first.participant, method="MANUAL", reason="test", attended_at=timezone.now(),
        correlation_id=uuid.uuid4(),
    )  # fmt: skip
    # Merge fix (4.6b1 guard: CONFIRMED may not move to VOID): the voided row starts unconfirmed.
    _voided(make_participant(), event)
    body = fetch(admin_api(), "funnel", event=event.ref)
    assert [stage(body, k) for k in ("registered", "paid", "confirmed", "checked_in")] == [5, 4, 4, 1]
    drops = {d["from"]: d for d in body["events"][0]["drop_off"]}
    assert (drops["registered"]["count"], drops["registered"]["percent"]) == (1, 20.0)
    assert (drops["confirmed"]["count"], drops["confirmed"]["percent"]) == (3, 75.0)
    flags = {s["key"]: s["available"] for s in body["events"][0]["stages"]}
    # Merge fix: 4.6e installs the attendance module, so the checked-in stage is available.
    assert flags["registered"] is True and flags["checked_in"] is True


def test_a_zero_denominator_gives_null_never_an_error_and_unknown_events_are_404():
    event = make_event()
    body = fetch(admin_api(), "funnel", event=event.ref)
    assert all(d["percent"] is None and d["count"] == 0 for d in body["events"][0]["drop_off"])
    api = admin_api()
    assert api.client.get("/api/admin/analytics/funnel", {"event": "EV-ZZZZZZZZ"}).status_code == 404
    assert api.client.get("/api/admin/analytics/funnel", {"event": "bad"}).status_code == 400
    assert len(fetch(api, "funnel")["events"]) >= 1
