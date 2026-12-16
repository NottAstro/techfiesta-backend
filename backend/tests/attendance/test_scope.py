# ruff: noqa: E501
"""Scope and capability (plan 4.6e T-5; CI-3, CI-4; FR-REG-25, FR-RBAC-6, AT-RBAC-02; ED-C16)."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.attendance.models import AttendanceRecord
from apps.events.models import EventStaffAssignment
from tests.attendance.conftest import *  # noqa: F403
from tests.attendance.helpers import (
    EVENTS,
    Desk,
    attendance_url,
    client_for,
    confirmed_in,
    live_event,
    make_account,
    post,
    staff_member,
)

pytestmark = pytest.mark.django_db


@pytest.mark.srs("FR-REG-25")
@pytest.mark.srs("FR-REG-25", "FR-RBAC-6", "AT-RBAC-02", scope="infrastructure")
def test_an_admin_checks_in_at_any_event_a_coordinator_and_a_volunteer_only_at_their_own(settled):
    own, other = live_event(), live_event()
    admin = Desk(make_account(Role.ADMIN), other)
    assert admin.scan(confirmed_in(other)[1]).json()["outcome"] == "CHECKED_IN"
    for role in (Role.EVENT_COORDINATOR, Role.VOLUNTEER):
        member = staff_member(role, own)
        at_own = Desk(member, own)
        assert at_own.scan(confirmed_in(own)[1]).json()["outcome"] == "CHECKED_IN"
        _, theirs = confirmed_in(other)
        at_other = Desk(member, other)
        for response in (
            at_other.scan(theirs),
            at_other.key_in(theirs),
            at_other.lookup("70011122233"),
        ):
            assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN"
            assert theirs.ref not in str(response.json())
    assert AttendanceRecord.objects.filter(event_id=other.pk).count() == 1  # the Admin's only


def test_a_volunteers_assignment_does_not_make_a_coordinator_and_the_reverse():
    event = live_event()
    volunteer = staff_member(Role.VOLUNTEER, event)
    # a Volunteer assigned as a Coordinator-kind row is not effective (E-10: the role must equal the kind)
    stray = make_account(Role.EVENT_COORDINATOR)
    EventStaffAssignment.objects.create(event=event, account=stray, kind="VOLUNTEER", assigned_by=volunteer)
    assert Desk(stray, event).scan(confirmed_in(event)[1]).status_code == 403


def test_a_volunteer_cannot_enter_a_manual_check_in_or_read_attendance(settled):
    event = live_event()
    volunteer = Desk(staff_member(Role.VOLUNTEER, event), event)
    _, registration = confirmed_in(event)
    assert volunteer.manual(registration).status_code == 403
    assert volunteer.client.get(attendance_url(event)).status_code == 403
    assert AttendanceRecord.objects.count() == 0


def test_the_assignment_is_judged_as_stored_now(settled):
    event = live_event()
    member = staff_member(Role.VOLUNTEER, event)
    desk = Desk(member, event)
    assert desk.scan(confirmed_in(event)[1]).status_code == 200
    EventStaffAssignment.objects.filter(account=member).update(removed_at=timezone.now(), removed_by=member)
    assert desk.scan(confirmed_in(event)[1]).status_code == 403
    assert client_for(member).get(EVENTS).json()["results"] == []


@pytest.mark.parametrize(
    "change",
    [{"state": AccountState.SUSPENDED}, {"security_state": SecurityState.FORCE_PASSWORD_RESET}],
)
def test_a_suspended_or_restricted_staff_account_is_403(change):
    event = live_event()
    member = staff_member(Role.VOLUNTEER, event)
    desk = Desk(member, event)
    _, registration = confirmed_in(event)
    Account.objects.filter(pk=member.pk).update(**change)
    assert desk.scan(registration).status_code in (401, 403)
    assert AttendanceRecord.objects.count() == 0


@pytest.mark.parametrize("role", [Role.PARTICIPANT, Role.VENDOR, Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER])
def test_other_roles_are_403_on_every_route(role):
    event = live_event()
    client = client_for(make_account(role))
    _, registration = confirmed_in(event)
    body = {"event_id": event.pk, "registration": registration.ref}
    assert client.get(EVENTS).status_code == 403
    assert client.get(attendance_url(event)).status_code == 403
    for path, extra in (
        ("/api/staff/checkin/scan", {"key_reason": "QR_UNREADABLE"}),
        ("/api/staff/checkin/lookup", {"key": "70011122233"}),
        ("/api/staff/checkin/manual", {"reason": "x"}),
    ):
        assert post(client, path, {**body, **extra}).status_code == 403


def test_checkin_events_lists_only_the_callers_own_live_events():
    mine, other = live_event("Mine"), live_event("Other")
    closed = live_event("Closed")
    from apps.events.models import RegisterableEvent

    RegisterableEvent.objects.filter(pk=closed.pk).update(state="REGISTRATION_CLOSED")
    volunteer = staff_member(Role.VOLUNTEER, mine, closed)
    rows = client_for(volunteer).get(EVENTS).json()["results"]
    assert [r["ref"] for r in rows] == [mine.ref]
    assert set(rows[0]) == {"event_id", "ref", "title", "state"}
    assert other.ref not in str(rows)
    admin_rows = client_for(make_account(Role.ADMIN)).get(EVENTS).json()["results"]
    assert {mine.ref, other.ref} <= {r["ref"] for r in admin_rows} and closed.ref not in str(admin_rows)


def test_a_coordinator_reads_attendance_of_their_own_event_only():
    own, other = live_event(), live_event()
    client = client_for(staff_member(Role.EVENT_COORDINATOR, own))
    assert client.get(attendance_url(own)).status_code == 200
    assert client.get(attendance_url(other)).status_code == 403
    assert client.get("/api/admin/events/999999/attendance").status_code == 404


def test_lookup_and_manual_after_de_assignment_are_403_too(settled):
    event = live_event()
    coordinator = staff_member(Role.EVENT_COORDINATOR, event)
    desk = Desk(coordinator, event)
    _, registration = confirmed_in(event)
    assert desk.lookup("70011122233").status_code == 200
    EventStaffAssignment.objects.filter(account=coordinator).update(
        removed_at=timezone.now(), removed_by=coordinator
    )
    for response in (desk.lookup("70011122233"), desk.manual(registration), desk.scan(registration)):
        assert response.status_code == 403
    assert AttendanceRecord.objects.count() == 0


def test_a_coordinator_demoted_to_volunteer_while_still_assigned_as_coordinator_has_no_scope():
    event = live_event()
    member = staff_member(Role.EVENT_COORDINATOR, event)
    desk = Desk(member, event)
    _, registration = confirmed_in(event)
    Account.objects.filter(pk=member.pk).update(
        role=Role.VOLUNTEER
    )  # the assignment row still says COORDINATOR
    for response in (desk.scan(registration), desk.key_in(registration), desk.lookup("70011122233")):
        assert response.status_code == 403, response.content
    assert desk.manual(registration).status_code == 403
    assert client_for(member).get(EVENTS).json()["results"] == []
    assert AttendanceRecord.objects.count() == 0
