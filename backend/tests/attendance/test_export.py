"""4.14b2: the `attendance` export (FR-ANL-21, 22; plan B-6)."""

from __future__ import annotations

import pytest

from apps.accounts.models import Account, Role
from apps.audit.models import AuditLog
from apps.registrations.models import Registration
from tests.attendance.conftest import *  # noqa: F403
from tests.attendance.helpers import Desk, confirmed_in, live_event, make_account, staff_member
from tests.festival.fest_helpers import client_for
from tests.reconciliation.test_exports import parse

pytestmark = pytest.mark.django_db
URL = "/api/admin/exports/attendance"


@pytest.mark.srs("FR-ANL-21", "FR-ANL-22", "NFR-PRIV-1", scope="infrastructure")
def test_the_attendance_export_lists_one_events_check_ins_with_the_minimum_columns(settled):
    event, other = live_event(), live_event()
    desk = Desk(staff_member(Role.VOLUNTEER, event), event)
    participant, registration = confirmed_in(event, sap_id="70012345678")
    Account.objects.filter(pk=participant.pk).update(full_name="=cmd|calc", mobile="9876543210")
    confirmed_in(event)  # not checked in: not listed
    assert desk.scan(Registration.objects.get(pk=registration.pk)).status_code == 200
    client = client_for(make_account(Role.ADMIN))

    response = client.get(f"{URL}?event={event.ref}")
    assert response.status_code == 200 and response["Cache-Control"] == "no-store", response.content
    header, row = parse(response)
    assert header == [
        "Registration ref",
        "Participant Unique User ID",
        "Participant name",
        "Checked in at",
        "Method",
    ]
    assert row[:3] == [registration.ref, participant.unique_user_id, "'=cmd|calc"] and row[4] == "QR"
    assert b"9876543210" not in response.content and b"70012345678" not in response.content
    audit = AuditLog.objects.get(action="reconciliation.exported")
    assert audit.metadata["kind"] == "attendance" and audit.metadata["row_count"] == 1
    assert len(parse(client.get(f"{URL}?event={other.ref}"))) == 1
    for bad in ("", "?event=nope", f"?event={event.ref}&method=QR"):
        assert client.get(URL + bad).status_code == 400, bad
    assert client_for(desk.account).get(f"{URL}?event={event.ref}").status_code == 403


@pytest.mark.srs("FR-ANL-21", scope="infrastructure")
def test_the_attendance_export_refuses_more_than_the_cap(settled, settings):
    event = live_event()
    desk = Desk(staff_member(Role.VOLUNTEER, event), event)
    for _ in range(2):
        assert desk.scan(confirmed_in(event)[1]).status_code == 200
    settings.RECONCILIATION_EXPORT_MAX_ROWS = 1
    response = client_for(make_account(Role.ADMIN)).get(f"{URL}?event={event.ref}")
    assert response.status_code == 400 and response.json()["detail_code"] == "TOO_MANY_ROWS"
