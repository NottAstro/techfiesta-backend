"""A cancelled event takes no check-in (plan 4.6e T-13, CI-17, ED-10).

DEPENDENCY: the `cancelled_at` column is slice 4.6d1's and is not on this branch. These tests plant the answer
through `cancellation.planted_cancellations`; the helper is also proven to read the column once it exists."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.attendance import cancellation
from apps.audit.models import AuditLog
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

pytestmark = pytest.mark.django_db


def test_scan_lookup_and_manual_refuse_a_cancelled_live_event_and_a_sibling_still_works(settled):
    event, sibling = live_event(), live_event()
    coordinator = staff_member(Role.EVENT_COORDINATOR, event, sibling)
    cancelled_desk, open_desk = Desk(coordinator, event), Desk(coordinator, sibling)
    _, early = confirmed_in(event)
    cancelled_desk.scan(early)  # checked in before the cancellation
    _, registration = confirmed_in(event)
    _, other = confirmed_in(sibling)
    cancellation.planted_cancellations.add(event.pk)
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


def test_the_helper_reads_the_column_when_the_model_has_it(monkeypatch):
    event = live_event()
    assert cancellation.column_present() is False or event.cancelled_at is None
    monkeypatch.setattr(cancellation, "column_present", lambda: True)
    event.cancelled_at = object()
    assert cancellation.is_cancelled(event) is True
