"""A cancelled event takes no check-in (plan 4.6e T-13, CI-17, ED-10).

The `cancelled_at` column is slice 4.6d1's. These tests set the real marker through the `plant_cancelled`
fixture (no cascade runs); the helper reads the column directly, so a drifted name raises (review H1)."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.attendance import cancellation
from apps.audit.models import AuditLog
from apps.events.models import RegisterableEvent
from tests.attendance.conftest import *  # noqa: F403
from tests.attendance.helpers import (
    EVENTS,
    Desk,
    attendance_url,
    client_for,
    confirmed_in,
    live_event,
    staff_member,
)
from tests.festival.fest_helpers import make_account

pytestmark = pytest.mark.django_db


def test_scan_lookup_and_manual_refuse_a_cancelled_live_event_and_a_sibling_still_works(
    plant_cancelled, settled
):
    event, sibling = live_event(), live_event()
    coordinator = staff_member(Role.EVENT_COORDINATOR, event, sibling)
    cancelled_desk, open_desk = Desk(coordinator, event), Desk(coordinator, sibling)
    _, early = confirmed_in(event)
    cancelled_desk.scan(early)  # checked in before the cancellation
    _, registration = confirmed_in(event)
    _, other = confirmed_in(sibling)
    plant_cancelled(event.pk)
    audits = AuditLog.objects.count()
    for response in (
        cancelled_desk.scan(registration),
        cancelled_desk.key_in(registration),
        cancelled_desk.lookup("70011122233"),
        cancelled_desk.manual(registration),
    ):
        assert response.status_code == 409
        assert response.json()["errors"]["event"] == "This event has been cancelled."
    assert AuditLog.objects.count() == audits
    assert [r["ref"] for r in client_for(coordinator).get(EVENTS).json()["results"]] == [sibling.ref]
    assert client_for(coordinator).get(attendance_url(event)).json()["counts"]["checked_in"] == 1
    assert open_desk.scan(other).json()["outcome"] == "CHECKED_IN"


def test_the_helper_reads_the_real_column_and_a_missing_attribute_raises_instead_of_failing_open():
    event = live_event()
    assert cancellation.is_cancelled(event) is False
    plant = RegisterableEvent.objects.filter(pk=event.pk)
    plant.update(cancelled_at=timezone.now(), cancelled_by=make_account(Role.ADMIN), cancel_reason="Test")
    assert cancellation.is_cancelled(RegisterableEvent.objects.get(pk=event.pk)) is True
    assert event.pk not in [e.pk for e in cancellation.exclude_cancelled(RegisterableEvent.objects.all())]

    class Drifted:  # an object without the column: the read raises, the check-in is refused
        pass

    with pytest.raises(AttributeError):
        cancellation.is_cancelled(Drifted())  # type: ignore[arg-type]


def test_a_registration_cancelled_by_an_admin_is_refused_at_the_desk_and_a_kept_record_survives(settled):
    """R-6 in the main suite (the committed race is in `test_registration_races_checkin.py`): a CANCELLED row
    is
    refused as cancelled; a row checked in BEFORE its cancellation keeps its attendance record."""
    import uuid

    from apps.registrations import cancellation as registration_cancellation
    from tests.registrations.cancel_world import REASON, admin

    event = live_event()
    coordinator = staff_member(Role.EVENT_COORDINATOR, event)
    desk = Desk(coordinator, event)
    _, before = confirmed_in(event)
    _, after = confirmed_in(event)
    assert desk.scan(before).json()["outcome"] == "CHECKED_IN"
    RegisterableEvent.objects.filter(pk=event.pk).update(
        places_taken=2
    )  # the seeded rows stand for paid ones
    for registration in (before, after):
        registration_cancellation.cancel_registration(
            registration.ref, {"reason": REASON}, actor=admin(), correlation_id=uuid.uuid4()
        )
    refused = desk.scan(after).json()
    assert refused["outcome"] == "REFUSED" and refused["reason"] == "CANCELLED"
    assert client_for(coordinator).get(attendance_url(event)).json()["counts"]["checked_in"] == 1  # kept
