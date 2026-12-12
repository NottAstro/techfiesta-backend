"""Team rows: creation, slot insertion and the small reads every roster operation shares (4.6c1 TM-3, TM-4).

Written only by a holder of the team's order lock (R-a, extended): the checkout holds it for the order it
creates, the roster operations take it at G12. No function here takes a lock.
"""

from __future__ import annotations

from datetime import datetime

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.core.errors import ApiError, ErrorCode

from . import refs
from .models import OrderLineItem, Registration, Team, TeamMembership
from .types import RegistrationState, SlotState, TeamRole

LIVE_SLOT_STATES = (SlotState.INVITED.value, SlotState.ACCEPTED.value)
# The leader registration states in which a team's roster may still change (ED-C19 (c): a CONFIRMED team may
# add, remove and replace until the roster lock too; CHECKED_IN, VOID and CANCELLED may not).
EDITABLE_ROW_STATES = (
    RegistrationState.PENDING_PAYMENT.value,
    RegistrationState.PENDING_TEAM_CONFIRMATION.value,
    RegistrationState.CONFIRMED.value,
)
ENDED_ROW_STATES = (RegistrationState.VOID.value, RegistrationState.CANCELLED.value)


def create_team(*, order, event, leader, name: str, instant: datetime) -> Team:
    for attempt in range(refs.MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                return Team.objects.create(
                    ref=refs.new_team_ref(),
                    event_id=event.pk,
                    order_id=order.pk,
                    leader_id=leader.pk,
                    name=name,
                    participant_type=leader.participant_type,
                    created_at=instant,
                )
        except IntegrityError as exc:
            if constraint_name(exc) == "registrations_team_ref_key" and attempt + 1 < refs.MAX_ATTEMPTS:
                continue
            raise
    raise AssertionError("unreachable")  # pragma: no cover


def insert_slot(
    *,
    team: Team,
    role: str,
    invited_by_id: int,
    instant: datetime,
    account_id: int | None = None,
    held_sap_id: str | None = None,
    registration_id: int | None = None,
    state: str = SlotState.INVITED.value,
) -> TeamMembership:
    """One slot. The caller wraps it in its own savepoint when a unique violation is an expected outcome."""
    for attempt in range(refs.MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                return TeamMembership.objects.create(
                    ref=refs.new_membership_ref(),
                    team_id=team.pk,
                    event_id=team.event_id,
                    order_id=team.order_id,
                    role=role,
                    state=state,
                    account_id=account_id,
                    held_sap_id=held_sap_id,
                    registration_id=registration_id,
                    invited_by_id=invited_by_id,
                    invited_at=instant,
                    responded_at=instant if state == SlotState.ACCEPTED.value else None,
                )
        except IntegrityError as exc:
            if constraint_name(exc) == "registrations_membership_ref_key" and attempt + 1 < refs.MAX_ATTEMPTS:
                continue
            raise
    raise AssertionError("unreachable")  # pragma: no cover


def insert_leader_slot(*, team: Team, leader_id: int, registration: Registration, instant: datetime):
    return insert_slot(
        team=team,
        role=TeamRole.LEADER.value,
        invited_by_id=leader_id,
        instant=instant,
        account_id=leader_id,
        registration_id=registration.pk,
        state=SlotState.ACCEPTED.value,
    )


def by_ref(ref: str) -> Team | None:
    return Team.objects.filter(ref=ref).first()


def leader_registration(team: Team) -> Registration:
    """The leader's registration: the one that carries the reservation and the TEAM line item."""
    item = OrderLineItem.objects.filter(team_id=team.pk).values_list("registration_id", flat=True).get()
    return Registration.objects.get(pk=item)


def line_item_of(team: Team) -> OrderLineItem:
    return OrderLineItem.objects.get(team_id=team.pk)


def slot_counts(team_id: int) -> dict[str, int]:
    """{state: count} for the team's slots (the leader's included)."""
    counts: dict[str, int] = {}
    for state in TeamMembership.objects.filter(team_id=team_id).values_list("state", flat=True):
        counts[state] = counts.get(state, 0) + 1
    return counts


def live_size(team_id: int) -> int:
    """The leader, every INVITED slot (bound or held) and every ACCEPTED slot (TM-11: the maximum is judged
    on this)."""
    return TeamMembership.objects.filter(team_id=team_id, state__in=LIVE_SLOT_STATES).count()


def state_of(row: Registration) -> str:
    """The derived team state (plan section 3): the leader row's."""
    state = row.state
    if state == RegistrationState.PENDING_PAYMENT.value:
        return "AWAITING_PAYMENT"
    if state == RegistrationState.PENDING_TEAM_CONFIRMATION.value:
        return "PENDING_CONFIRMATION"
    if state in (RegistrationState.CONFIRMED.value, RegistrationState.CHECKED_IN.value):
        return "CONFIRMED"
    return "ENDED"


def closed_error(message: str, *, status: int = 409) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=status, errors={"team": message})


ROSTER_LOCKED_MESSAGE = "The roster is locked. Team changes are closed."
ENDED_MESSAGE = "This team has ended."
LAPSED_MESSAGE = "The hold on this team's order has lapsed."
EVENT_CLOSED_MESSAGE = "Team changes are closed for this event."
CANCELLED_MESSAGE = "This event has been cancelled."
REVERSAL_PENDING_MESSAGE = (
    "This member already holds Base Coins, and reversing them arrives with the cancellation slice (4.6d). "
    "Ask an Admin."
)
CONFIRMED_PENDING_MESSAGE = (
    "This team is already confirmed. Changing a confirmed team arrives with team confirmation (slice 4.6c1, "
    "CP-3)."
)


def roster_locked(event, instant: datetime) -> bool:
    """TM-20: the roster lock is judged at the statement instant, under the event lock. `>=`: at the lock
    itself everything is already closed (N-7)."""
    return event.roster_lock_at is not None and instant >= event.roster_lock_at


def require_roster_open(
    *, event, order, leader_row: Registration, instant: datetime, check_hold: bool
) -> None:
    """The conditions every roster operation shares (TM-20, TM-12 under ED-C19 (c)), judged under the locks:
    the lock instant, the event, the order, and the leader's row. `check_hold` adds the lapsed-hold rule that
    adding a person needs. Raises the 409 of the first that fails."""
    from apps.events.models import EventState

    if roster_locked(event, instant):
        raise ApiError(
            ErrorCode.ROSTER_LOCKED, ROSTER_LOCKED_MESSAGE, status=409, errors={"team": ROSTER_LOCKED_MESSAGE}
        )
    if (
        getattr(event, "cancelled_at", None) is not None
    ):  # 4.6d H-f: a cancelled event (columns arrive with 4.6d)
        raise ApiError(
            ErrorCode.REGISTRATION_CLOSED, CANCELLED_MESSAGE, status=409, errors={"team": CANCELLED_MESSAGE}
        )
    if leader_row.state not in EDITABLE_ROW_STATES or order.state in ("EXPIRED", "FAILED"):
        raise closed_error(ENDED_MESSAGE)
    if event.archived_at is not None or event.state not in (
        EventState.REGISTRATION_OPEN,
        EventState.REGISTRATION_CLOSED,
    ):
        raise closed_error(EVENT_CLOSED_MESSAGE)
    if check_hold and order.state == "AWAITING_PAYMENT" and instant >= order.reservation_expires_at:
        raise closed_error(LAPSED_MESSAGE)
