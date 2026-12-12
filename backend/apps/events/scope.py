"""Who may see and change which event (FR-RBAC-3, FR-RBAC-6; plan §3.7, §7; E-9, E-10, E-11, E-32).

An Admin sees and changes every event. An Event Coordinator sees only the events they are *effectively*
assigned to (E-10: the assignment is live, the account's role equals the assignment's kind, the account is
ACTIVE and its security state is NONE). Any other event is 403 `FORBIDDEN`; an unknown id is 404 (E-11). Scope
is judged on the account **as stored now** (AUD-30), never on the instance a request started with.
"""

from __future__ import annotations

from collections.abc import Iterable

from django.db.models import F, Q, QuerySet

from apps.access.selectors import EventContext
from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.accounts.services.actors import current_actor

from . import locks, validation
from .models import EventStaffAssignment, EventState, RegisterableEvent, StaffKind

STAFF_ROLES = frozenset({Role.ADMIN, Role.EVENT_COORDINATOR})
# SD-106 (4): a Coordinator's slot and venue edits end when the event goes LIVE.
COORDINATOR_SCHEDULE_STATES = frozenset(
    {EventState.DRAFT, EventState.PUBLISHED, EventState.REGISTRATION_OPEN, EventState.REGISTRATION_CLOSED}
)
OWN_EVENTS_ONLY = "You may use only the events you are assigned to."
SCHEDULE_ADMIN_ONLY = "Only an Admin can change the schedule once the event is live."


def grant_context(event: RegisterableEvent) -> EventContext:
    """The only constructor of the `EventContext` that `access.selectors.has_permission` takes (plan E-29,
    3.9). `event` must be a row the calling service has read **under its own lock**: `event_id` and `archived`
    come from that row. Never call it with a row looked up from a request field (URL, body or query)."""
    return EventContext(event_id=event.pk, archived=event.archived_at is not None)


def lock_actor(actor_id: int, *, roles: Iterable[str] = STAFF_ROLES, also: Iterable[int] = ()) -> Account:
    """G1 (E-32): lock the acting account `FOR SHARE`, with any account the operation will reference (an
    assignment target), ascending pk; then re-read the actor and refuse unless it is ACTIVE, has security
    state NONE and holds one of `roles` (403, AUD-30). After this a 4.3 transaction references no other
    account, so it never waits on G1 again (R3)."""
    locks.lock_rows(Account, {actor_id, *also}, locks.SHARE)
    return current_actor(actor_id, roles=set(roles))


def effective_assignment_q() -> Q:
    """E-10, as a filter on `EventStaffAssignment`."""
    return Q(
        removed_at__isnull=True,
        account__state=AccountState.ACTIVE,
        account__security_state=SecurityState.NONE,
        account__role=F("kind"),
    )


def effective_assignments() -> QuerySet[EventStaffAssignment]:
    return EventStaffAssignment.objects.filter(effective_assignment_q())


def is_assigned(account_id: int, event_id: int) -> bool:
    """Whether the account is effectively assigned to the event as its Coordinator."""
    return (
        effective_assignments()
        .filter(account_id=account_id, event_id=event_id, kind=StaffKind.EVENT_COORDINATOR)
        .exists()
    )


def visible_events(actor: Account) -> QuerySet[RegisterableEvent]:
    """The events `actor` may see: all for an Admin, the effectively assigned ones for a Coordinator."""
    if actor.role == Role.ADMIN:
        return RegisterableEvent.objects.all()
    if actor.role == Role.EVENT_COORDINATOR:
        return RegisterableEvent.objects.filter(
            pk__in=effective_assignments()
            .filter(account_id=actor.pk, kind=StaffKind.EVENT_COORDINATOR)
            .values("event_id")
        )
    return RegisterableEvent.objects.none()


def require_view(actor: Account, event: RegisterableEvent) -> Account:
    """The actor as stored now, if it may see `event` (403 otherwise)."""
    stored = current_actor(actor.pk, roles=STAFF_ROLES)
    if stored.role != Role.ADMIN and not is_assigned(stored.pk, event.pk):
        raise validation.forbidden(OWN_EVENTS_ONLY)
    return stored


def require_schedule_edit(actor: Account, event: RegisterableEvent) -> Account:
    """The actor as stored now, if it may change `event`'s schedule: an Admin always; a Coordinator only on an
    effectively assigned event, and only before LIVE (O-2, SD-106 (4)). Scope is checked first, so a
    Coordinator who is not assigned learns nothing else about the event."""
    stored = require_view(actor, event)
    if stored.role != Role.ADMIN and event.state not in COORDINATOR_SCHEDULE_STATES:
        raise validation.field_error("slots", SCHEDULE_ADMIN_ONLY)
    return stored


def assigned_event_ids(account_id: int) -> QuerySet:
    """The ids of the events the account is effectively assigned to as Coordinator (for filters)."""
    return (
        effective_assignments()
        .filter(account_id=account_id, kind=StaffKind.EVENT_COORDINATOR)
        .values("event_id")
    )


def is_assigned_as(account_id: int, event_id: int, kind: str) -> bool:
    """Whether the account is effectively assigned to the event with assignment `kind` (E-10: the account's
    role equals the kind). `is_assigned` is this for the Coordinator kind. 4.6e CI-3 asks it for the Volunteer
    kind too, so a Volunteer's check-in scope is judged by the same rule."""
    return effective_assignments().filter(account_id=account_id, event_id=event_id, kind=kind).exists()


def checkin_events(actor: Account) -> QuerySet[RegisterableEvent]:
    """The events `actor` may check participants in at (4.6e CI-3): all for an Admin; for a Coordinator or a
    Volunteer, the events they are effectively assigned to *as that kind*. `visible_events` is unchanged, so a
    Volunteer still sees no Admin event page."""
    if actor.role == Role.ADMIN:
        return RegisterableEvent.objects.all()
    if actor.role in (Role.EVENT_COORDINATOR, Role.VOLUNTEER):
        return RegisterableEvent.objects.filter(
            pk__in=effective_assignments().filter(account_id=actor.pk, kind=actor.role).values("event_id")
        )
    return RegisterableEvent.objects.none()


def is_assigned_under_share_lock(
    account_id: int, event_id: int, kind: str = StaffKind.EVENT_COORDINATOR
) -> bool:
    """`is_assigned_as`, judged after the live assignment row is locked `FOR SHARE` (G9, after G1 and G8; plan
    3.9, 10.1). A concurrent unassignment holds the row `FOR NO KEY UPDATE`, so this waits for it and then
    sees its outcome. Used by a Coordinator's scoped grant and revoke, inside their transaction, and (with the
    Volunteer kind) by 4.6e's check-in."""
    row_ids = list(
        EventStaffAssignment.objects.filter(
            account_id=account_id,
            event_id=event_id,
            kind=kind,
            removed_at__isnull=True,
        ).values_list("pk", flat=True)
    )
    locks.lock_rows(EventStaffAssignment, row_ids, locks.SHARE)
    return is_assigned_as(account_id, event_id, kind)
