# ruff: noqa: S101  (test assertions)
"""E-10 at the service level, with no session involved (plan §12 "E-10"; H M-3; AUD-30, TD-10).

An actor whose stored role, state or security state changed after the instance was loaded is refused
`FORBIDDEN` by `require_schedule_edit` and `replace_schedule`, and nothing is written, although the assignment
row is still live. This proves E-10 independently of Phase 2's session invalidation."""

from __future__ import annotations

import uuid

import pytest

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.core.errors import ApiError
from apps.events import schedule, scope
from apps.events.models import EventStaffAssignment, RegisterableEvent, ScheduleSlot
from tests.events.helpers import client_for, coordinator_on, create_event, make_account, set_festival

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

STORED_CHANGES = [
    pytest.param({"role": Role.VOLUNTEER}, id="demoted"),
    pytest.param({"state": AccountState.SUSPENDED}, id="suspended"),
    pytest.param({"security_state": SecurityState.MUST_CHANGE_PASSWORD}, id="restricted"),
]
SLOTS = [{"day": 1, "start": "10:00", "end": "11:00", "venue": "Room 1", "note": None}]


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
@pytest.mark.parametrize("change", STORED_CHANGES)
def test_a_stale_actor_instance_is_judged_on_the_stored_account(change):
    """Mutation caught: judge `actor.role` / `actor.state` of the in-memory instance instead of re-reading."""
    admin = client_for(make_account(Role.ADMIN))
    set_festival(admin)
    event = create_event(admin)
    account, _ = coordinator_on(admin, event)
    stale = Account.objects.get(pk=account.pk)  # the request-start copy: still a live Event Coordinator
    event_row = RegisterableEvent.objects.get(pk=event["id"])
    assert scope.require_schedule_edit(stale, event_row).pk == account.pk  # before the change: allowed
    Account.objects.filter(pk=account.pk).update(**change)
    assert stale.role == Role.EVENT_COORDINATOR  # the instance still says so
    with pytest.raises(ApiError) as refused:
        scope.require_schedule_edit(stale, event_row)
    assert (refused.value.status, str(refused.value.code)) == (403, "FORBIDDEN")
    version = RegisterableEvent.objects.get(pk=event["id"]).version
    with pytest.raises(ApiError) as written:
        schedule.replace_schedule(
            event["id"], SLOTS, version=version, actor=stale, correlation_id=uuid.uuid4()
        )
    assert written.value.status == 403
    assert not ScheduleSlot.objects.filter(event_id=event["id"]).exists()
    assert RegisterableEvent.objects.get(pk=event["id"]).version == version
    assignment = EventStaffAssignment.objects.get(account_id=account.pk)
    assert assignment.removed_at is None  # the row is still live; it simply no longer counts
    assert scope.is_assigned(account.pk, event["id"]) is False
    assert not scope.visible_events(stale).exists()


def test_an_effective_assignment_lets_the_service_write():
    admin = client_for(make_account(Role.ADMIN))
    set_festival(admin)
    event = create_event(admin)
    account, _ = coordinator_on(admin, event)
    version = RegisterableEvent.objects.get(pk=event["id"]).version
    schedule.replace_schedule(
        event["id"],
        SLOTS,
        version=version,
        actor=Account.objects.get(pk=account.pk),
        correlation_id=uuid.uuid4(),
    )
    assert ScheduleSlot.objects.filter(event_id=event["id"]).count() == 1
