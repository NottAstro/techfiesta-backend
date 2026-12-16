"""Reads for checkout, the orders and the participant's registrations (plan sections 9, 11; CK-18).

Own data only: every lookup is filtered by the payer or participant, so another participant's ref answers
exactly as an unknown one (404)."""

from __future__ import annotations

from apps.events.models import RegisterableEvent

from .models import OrderLineItem, OrderStateChange, Registration, RegistrationOrder, Team, TeamMembership
from .types import INACTIVE_REGISTRATION_STATES, SlotState


def event_has_registrations(event: RegisterableEvent) -> bool:
    """CK-18 / E-14: an active registration exists (state not VOID or CANCELLED). The caller holds the event
    lock, so the answer cannot change under it."""
    return (
        Registration.objects.filter(event_id=event.pk)
        .exclude(state__in=INACTIVE_REGISTRATION_STATES)
        .exists()
    )


def largest_live_team(event: RegisterableEvent) -> int:
    """TM-11 (the Admin guard): the most live slots (leader, INVITED, ACCEPTED) any team of the event has."""
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COALESCE(max(n), 0) FROM (SELECT count(*) AS n FROM registrations_teammembership "
            "WHERE event_id = %s AND state IN ('INVITED', 'ACCEPTED') GROUP BY team_id) t",
            [event.pk],
        )
        return cursor.fetchone()[0]


def participant_is_registered(event_id: int, participant_id: int) -> bool:
    """FR-PRD-14: the participant holds a live registration (any state but CANCELLED or VOID) in the event."""
    return (
        Registration.objects.filter(event_id=event_id, participant_id=participant_id)
        .exclude(state__in=INACTIVE_REGISTRATION_STATES)
        .exists()
    )


def checkin_team_card(registration: Registration) -> dict | None:
    """FR-REG-29 (4.6e CI-8): the team name and the ACCEPTED members' names and Unique User IDs, leader
    first. Nothing else about a teammate (ED-C16 item 8); an invitation not yet accepted is not a member. None
    where no team applies: a solo registration, or a participant who is no longer on the team."""
    if registration.team_id is None:
        return None
    slots = list(
        TeamMembership.objects.filter(team_id=registration.team_id, state=SlotState.ACCEPTED)
        .select_related("account")
        .order_by("id")
    )
    # The slot names its registration: an earlier, cancelled one of a member who came back shows no roster.
    if not any(slot.registration_id == registration.pk for slot in slots):
        return None
    name, leader_id = Team.objects.values_list("name", "leader_id").get(pk=registration.team_id)
    slots.sort(key=lambda slot: slot.account_id != leader_id)  # stable: invitation order after the leader
    return {
        "name": name,
        "members": [
            {"name": slot.account.full_name, "unique_user_id": slot.account.unique_user_id} for slot in slots
        ],
    }


def orders_of(payer_id: int):
    return RegistrationOrder.objects.filter(payer_id=payer_id).order_by("-created_at", "-id")


def order_of(payer_id: int, ref: str) -> RegistrationOrder | None:
    return RegistrationOrder.objects.filter(payer_id=payer_id, ref=ref).first()


def line_items_of(order_ids: list[int]) -> dict[int, list[tuple]]:
    """{order id: [(line item, registration, event), ...]} in submission order, in one query."""
    rows = (
        OrderLineItem.objects.filter(order_id__in=order_ids)
        .select_related("event", "team")
        .order_by("order_id", "position")
    )
    registrations = {
        r.pk: r for r in Registration.objects.filter(order_id__in=order_ids).select_related("option")
    }
    found: dict[int, list[tuple]] = {pk: [] for pk in order_ids}
    for item in rows:
        found[item.order_id].append((item, registrations[item.registration_id], item.event))
    return found


def history_of(order_id: int) -> list[OrderStateChange]:
    return list(OrderStateChange.objects.filter(order_id=order_id).order_by("id"))


def registrations_of(participant_id: int):
    return (
        Registration.objects.filter(participant_id=participant_id)
        .select_related("event", "order", "option", "team")
        .order_by("-created_at", "-id")
    )


def registration_of(participant_id: int, ref: str) -> Registration | None:
    return registrations_of(participant_id).filter(ref=ref).first()


# --- Teams (4.6c1 TM-21) ----------------------------------------------------------------------------------


def team_for_viewer(account_id: int, ref: str) -> Team | None:
    """The team `ref` if the caller is its leader, an ACCEPTED member or a current invitee, else None."""
    team = Team.objects.filter(ref=ref).select_related("event").first()
    if team is None:
        return None
    if team.leader_id == account_id:
        return team
    seen = TeamMembership.objects.filter(
        team_id=team.pk,
        account_id=account_id,
        state__in=(SlotState.INVITED.value, SlotState.ACCEPTED.value),
    )
    return team if seen.exists() else None


def slots_of(team_id: int) -> list[TeamMembership]:
    return list(TeamMembership.objects.filter(team_id=team_id).select_related("account").order_by("id"))


def invitations_of(account_id: int, state: str | None = None):
    """The caller's own invitations, every state, newest first (a leader's own slot is no invitation)."""
    rows = TeamMembership.objects.filter(account_id=account_id, role="MEMBER")
    if state is not None:
        rows = rows.filter(state=state)
    return rows.select_related("team", "team__event", "team__leader").order_by("-invited_at", "-id")


def team_summaries(team_ids: list[int]) -> dict[int, dict]:
    """{team id: name, size (live slots), invited (bound, INVITED), held (INVITED with a held key)} in two
    queries, for the line items of an order."""
    summaries: dict[int, dict] = {}
    for team in Team.objects.filter(pk__in=team_ids):
        summaries[team.pk] = {"team": team, "size": 0, "invited": 0, "held": 0}
    for team_id, state, account_id in TeamMembership.objects.filter(team_id__in=team_ids).values_list(
        "team_id", "state", "account_id"
    ):
        entry = summaries[team_id]
        if state in (SlotState.INVITED.value, SlotState.ACCEPTED.value):
            entry["size"] += 1
        if state == SlotState.INVITED.value:
            entry["invited" if account_id is not None else "held"] += 1
    return summaries


def slots_of_one(slot_id: int) -> TeamMembership:
    return TeamMembership.objects.select_related("account").get(pk=slot_id)


def slot_for_invitation(slot_id: int) -> TeamMembership:
    return TeamMembership.objects.select_related("team", "team__event", "team__leader", "team__order").get(
        pk=slot_id
    )


def line_item_of_registration(registration_id: int) -> OrderLineItem:
    item = OrderLineItem.objects.filter(registration_id=registration_id).first()
    if item is not None:
        return item
    reg = Registration.objects.get(pk=registration_id)
    if reg.team_id is not None:
        return OrderLineItem.objects.get(order_id=reg.order_id, team_id=reg.team_id)
    raise OrderLineItem.DoesNotExist(f"OrderLineItem matching registration {registration_id} does not exist.")
