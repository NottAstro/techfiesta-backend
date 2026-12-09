# ruff: noqa: S101  (test assertions)
"""Event staff assignments (SRS FR-CFG-5, FR-RBAC-6, FR-REG-25; TB-07; plan §3.7, §6.3; E-9, E-10, E-11)."""

from __future__ import annotations

import pytest

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.audit.actions import AuditAction
from apps.events.models import EventStaffAssignment, EventState, RegisterableEvent
from tests.events.helpers import (
    audit_rows,
    client_for,
    coordinator_on,
    create_event,
    event_url,
    make_account,
    make_category,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture
def admin():
    return client_for(make_account(Role.ADMIN))


def staff_url(event: dict, suffix: str = "") -> str:
    return event_url(event["id"], "/staff" + suffix)


def assign(client, event: dict, account: Account, **extra):
    return send(client, "POST", staff_url(event), {"account_id": account.pk, **extra})


def listed(client, event: dict, **params) -> list[dict]:
    response = client.get(staff_url(event), params)
    assert response.status_code == 200, response.content
    return response.json()["staff"]


@pytest.mark.srs("FR-CFG-5", "FR-RBAC-6")
def test_an_admin_assigns_a_coordinator_and_a_volunteer_and_it_is_audited_without_a_participant(admin):
    """E-9, E-20. Mutation caught: name the staff account as the audit participant (N-9)."""
    event = create_event(admin)
    coordinator, volunteer = make_account(Role.EVENT_COORDINATOR), make_account(Role.VOLUNTEER)
    first = assign(admin, event, coordinator, reason="Lead for the day")
    second = assign(admin, event, volunteer)
    assert (first.status_code, second.status_code) == (201, 201)
    body = first.json()["assignment"]
    assert set(body) == {"assignment_id", "account_id", "name", "kind", "assigned_at", "effective", "email"}
    assert (body["kind"], body["effective"], body["account_id"]) == (
        "EVENT_COORDINATOR",
        True,
        coordinator.pk,
    )
    assert second.json()["assignment"]["kind"] == "VOLUNTEER"
    assert [(s["kind"], s["account_id"]) for s in listed(admin, event)] == [
        ("EVENT_COORDINATOR", coordinator.pk),
        ("VOLUNTEER", volunteer.pk),
    ]
    row = audit_rows(AuditAction.EVENT_ASSIGNED, event).first()
    assert (row.target_type, row.target_id, row.reason) == (
        "event_staff_assignment",
        str(body["assignment_id"]),
        "Lead for the day",
    )
    assert row.metadata == {"account_id": coordinator.pk, "kind": "EVENT_COORDINATOR"}
    assert row.participant is None and row.event_ref == event["ref"]
    assert send(admin, "GET", event_url(event["id"])).json()["event"]["version"] == 3  # children bump version


def test_the_same_account_cannot_be_assigned_twice_and_a_concurrent_duplicate_is_a_field_error(admin):
    event = create_event(admin)
    volunteer = make_account(Role.VOLUNTEER)
    assert assign(admin, event, volunteer).status_code == 201
    errors = refused(assign(admin, event, volunteer))["errors"]
    assert errors == {"account_id": "This account is already assigned to the event."}
    assert EventStaffAssignment.objects.filter(event_id=event["id"]).count() == 1


def test_removal_is_soft_audited_and_the_account_can_be_assigned_again(admin):
    event = create_event(admin)
    volunteer = make_account(Role.VOLUNTEER)
    made = assign(admin, event, volunteer).json()["assignment"]
    url = staff_url(event, f"/{made['assignment_id']}/remove")
    removed = send(admin, "POST", url, {"reason": "Swapped"})
    assert removed.status_code == 200 and removed.json()["assignment"]["removed_at"] is not None
    row = EventStaffAssignment.objects.get(pk=made["assignment_id"])
    assert row.removed_at is not None and row.removed_by is not None and row.account_id == volunteer.pk
    assert listed(admin, event) == []
    assert [s["assignment_id"] for s in listed(admin, event, include_removed="true")] == [
        made["assignment_id"]
    ]
    meta = audit_rows(AuditAction.EVENT_UNASSIGNED, event).get().metadata
    assert meta == {"account_id": volunteer.pk, "kind": "VOLUNTEER", "assigned_by": row.assigned_by_id}
    assert refused(send(admin, "POST", url, {}))["errors"] == {
        "assignment_id": "This assignment was already removed."
    }
    again = assign(admin, event, volunteer)
    assert again.status_code == 201 and again.json()["assignment"]["assignment_id"] != made["assignment_id"]


@pytest.mark.parametrize(
    "change",
    [
        {"state": AccountState.SUSPENDED},
        {"security_state": SecurityState.PENDING_PASSWORD_SETUP},
        {"security_state": SecurityState.MUST_CHANGE_PASSWORD},
    ],
)
def test_only_an_active_unrestricted_coordinator_or_volunteer_can_be_assigned(admin, change):
    event = create_event(admin)
    target = make_account(Role.VOLUNTEER)
    Account.objects.filter(pk=target.pk).update(**change)
    assert "account_id" in refused(assign(admin, event, target))["errors"]
    assert not EventStaffAssignment.objects.exists()


def test_an_admin_and_other_staff_roles_cannot_be_assigned_and_unknown_ids_are_404_or_400(admin):
    event = create_event(admin)
    for role in (Role.ADMIN, Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.VENDOR, Role.PARTICIPANT):
        refusal = refused(assign(admin, event, make_account(role)))
        assert refusal["errors"] == {"account_id": "Only Event Coordinators and Volunteers can be assigned."}
    refused(send(admin, "POST", staff_url(event), {"account_id": 999_999}), status=404, code="NOT_FOUND")
    refused(send(admin, "POST", staff_url({"id": 999_999}), {"account_id": 1}), status=404, code="NOT_FOUND")
    for bad in ("1", 0, True, None, 1.5):
        assert "account_id" in refused(send(admin, "POST", staff_url(event), {"account_id": bad}))["errors"]
    assert refused(send(admin, "POST", staff_url(event), {}))["errors"] == {
        "account_id": "This field is required."
    }


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_a_coordinator_assigns_and_removes_volunteers_on_their_own_events_only(admin):
    """FR-REG-25, E-9. Mutation caught: let a Coordinator assign a Coordinator or work on another event."""
    own, other = create_event(admin), create_event(admin)
    _, coordinator = coordinator_on(admin, own)
    volunteer = make_account(Role.VOLUNTEER)
    made = assign(coordinator, own, volunteer)
    assert made.status_code == 201 and "email" not in made.json()["assignment"]
    rival = make_account(Role.EVENT_COORDINATOR)
    assert refused(assign(coordinator, own, rival), status=403, code="FORBIDDEN")["message"] == (
        "An Event Coordinator may assign and remove Volunteers only."
    )
    removal = staff_url(own, f"/{made.json()['assignment']['assignment_id']}/remove")
    assert send(coordinator, "POST", removal, {}).status_code == 200
    foreign = assign(coordinator, other, volunteer)  # not their event
    unknown_account = send(coordinator, "POST", staff_url(other), {"account_id": 999_999})
    assert foreign.status_code == unknown_account.status_code == 403
    assert foreign.json() == unknown_account.json()  # nothing about the target is revealed before the scope
    refused(
        send(coordinator, "POST", staff_url({"id": 999_999}), {"account_id": 1}), status=404, code="NOT_FOUND"
    )


def test_a_coordinator_cannot_remove_a_coordinator_assignment_or_one_on_another_event(admin):
    own, other = create_event(admin), create_event(admin)
    account, coordinator = coordinator_on(admin, own)
    peer = make_account(Role.EVENT_COORDINATOR)
    peer_row = assign(admin, own, peer).json()["assignment"]
    assert (
        send(coordinator, "POST", staff_url(own, f"/{peer_row['assignment_id']}/remove"), {}).status_code
        == 403
    )
    mine = EventStaffAssignment.objects.get(event_id=own["id"], account_id=account.pk)
    assert send(coordinator, "POST", staff_url(other, f"/{mine.pk}/remove"), {}).status_code == 403
    refused(
        send(admin, "POST", staff_url(other, f"/{mine.pk}/remove"), {}), status=404, code="NOT_FOUND"
    )  # not theirs


def test_the_staff_list_hides_emails_from_a_coordinator_and_removed_rows_from_everyone_but_an_admin(admin):
    """TD-40 (4.3 review L-3, plan 6.2): a Coordinator sees Volunteers in full (no email) and every other
    assigned staff member by name and kind only. Mutation caught: give a Coordinator the co-Coordinator's
    `effective` flag (it reveals a suspension or demotion)."""
    event = create_event(admin)
    _, coordinator = coordinator_on(admin, event)
    _, peer = coordinator_on(admin, event)
    volunteer = make_account(Role.VOLUNTEER)
    assert assign(admin, event, volunteer).status_code == 201
    rows = listed(coordinator, event)
    full = {"assignment_id", "account_id", "name", "kind", "assigned_at", "effective", "removed_at"}
    for row in rows:
        assert set(row) == (full if row["kind"] == "VOLUNTEER" else {"name", "kind"}), row
    assert sorted(row["kind"] for row in rows) == ["EVENT_COORDINATOR", "EVENT_COORDINATOR", "VOLUNTEER"]
    assert all("email" in row and "effective" in row for row in listed(admin, event))
    detail = peer.get(event_url(event["id"])).json()["event"]["staff"]
    assert all(set(row) == {"name", "kind"} for row in detail if row["kind"] != "VOLUNTEER")
    assert coordinator.get(staff_url(event), {"include_removed": "true"}).status_code == 403
    refused(admin.get(staff_url(event), {"include_removed": "maybe"}))


@pytest.mark.parametrize("state", [EventState.ADMIN_FINALIZED, EventState.SETTLED])
def test_a_finalised_event_refuses_assignment_changes(admin, state):
    event = create_event(admin, category_id=make_category().pk)
    volunteer = make_account(Role.VOLUNTEER)
    made = assign(admin, event, volunteer).json()["assignment"]
    RegisterableEvent.objects.filter(pk=event["id"]).update(
        state=state, first_published_at="2027-01-01T00:00:00Z"
    )
    frozen = {"event": "This event is finalised and can no longer be changed."}
    assert refused(assign(admin, event, make_account(Role.VOLUNTEER)))["errors"] == frozen
    assert (
        refused(send(admin, "POST", staff_url(event, f"/{made['assignment_id']}/remove"), {}))["errors"]
        == frozen
    )


def test_an_archived_event_refuses_assignment_changes(admin):
    event = create_event(admin)
    send(admin, "POST", event_url(event["id"], "/archive"), {"version": 1, "reason": "Old"})
    errors = refused(assign(admin, event, make_account(Role.VOLUNTEER)))["errors"]
    assert errors == {"event": "This event is archived. Restore it first."}


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
@pytest.mark.parametrize(
    "change",
    [
        {"role": Role.VOLUNTEER},
        {"state": AccountState.SUSPENDED},
        {"security_state": SecurityState.MUST_CHANGE_PASSWORD},
    ],
)
def test_an_assignment_stops_being_effective_when_the_account_no_longer_qualifies(admin, change):
    """E-10: the row stays live; whether it counts is decided on the account as stored now."""
    event = create_event(admin)
    account, _ = coordinator_on(admin, event)
    assert listed(admin, event)[0]["effective"] is True
    Account.objects.filter(pk=account.pk).update(**change)
    assert listed(admin, event)[0]["effective"] is False
    assert EventStaffAssignment.objects.get(account_id=account.pk).removed_at is None
