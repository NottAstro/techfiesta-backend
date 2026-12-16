"""Staff reads of registrations (slice 4.6a2; plan section 22; ED-35, ED-C16; FR-RBAC-6).

Read only, no audit. The capability (`VIEW_EVENTS`: Admin and Event Coordinator, no other role) is checked by
the view before anything here runs; scope is judged here, on the account as stored now, through the events
scope helpers. An Admin sees every event; a Coordinator only its effectively assigned events: a foreign
event is 403 (as AT-RBAC-02), and a foreign registration reference is 404, exactly as an unknown one, so
a reference cannot be probed. The participant is shown by name and Unique User ID only (NFR-PRIV-1): no
email, mobile, SAP ID, gender, welfare or any other profile field is read.
"""

from __future__ import annotations

import unicodedata

from django.db.models import Q, QuerySet

from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.core.errors import ApiError, ErrorCode
from apps.events import scope, validation
from apps.events.models import RegisterableEvent

from .models import Registration
from .types import RegistrationState

NOT_FOUND = "There is no such record."
MAX_SEARCH = 100
STATES = frozenset(s.value for s in RegistrationState)


def event_for(actor: Account, event_id: int) -> RegisterableEvent:
    """The event, if `actor` may see it: 404 unknown, 403 for a Coordinator not assigned to it."""
    event = RegisterableEvent.objects.filter(pk=event_id).first()
    if event is None:
        raise validation.not_found("There is no such event.")
    scope.require_view(actor, event)
    return event


def parse_state(raw: str | None) -> str | None:
    if raw is None or raw == "":
        return None
    if raw not in STATES:
        raise validation.field_error("state", "Must be a registration state.")
    return raw


def parse_search(raw: str | None) -> str:
    """The `q` filter: trimmed, at most 100 characters, no control character (a NUL would be a 500)."""
    value = (raw or "").strip()
    if len(value) > MAX_SEARCH:
        raise validation.field_error("q", f"At most {MAX_SEARCH} characters.")
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        raise validation.field_error("q", "Must not contain control characters.")
    return value


def registrations_of_event(event: RegisterableEvent, *, state: str | None, term: str) -> QuerySet:
    rows = Registration.objects.filter(event_id=event.pk)
    if state is not None:
        rows = rows.filter(state=state)
    if term:
        rows = rows.filter(
            Q(participant__full_name__icontains=term) | Q(participant__unique_user_id__icontains=term)
        )
    # Only the two participant columns shown are read (minimisation).
    return (
        rows.select_related("order", "option", "participant")
        .only(
            "ref",
            "state",
            "is_paid",
            "void_reason",
            "created_at",
            "order__ref",
            "option__title",
            "participant__full_name",
            "participant__unique_user_id",
        )
        .order_by("-created_at", "-id")
    )


def registration_for(actor: Account, ref: str) -> Registration:
    """One registration by reference, looked up once with the actor's scope inside the query: a Coordinator's
    foreign reference and an unknown one take the same path and answer the same 404."""
    stored = current_actor(actor.pk, roles=scope.STAFF_ROLES)
    rows = Registration.objects.filter(ref=ref)
    if stored.role != Role.ADMIN:
        rows = rows.filter(event_id__in=scope.assigned_event_ids(stored.pk))
    registration = rows.select_related("event", "order", "option", "participant").first()
    if registration is None:
        raise ApiError(ErrorCode.NOT_FOUND, NOT_FOUND, status=404)
    return registration


# --- 4.6c2: Staff team roster reads & at-risk report (ED-08, FR-TEAM-45, FR-TEAM-52) --------------------

TEAM_STATE_TO_ROW_STATES: dict[str, tuple[str, ...]] = {
    "AWAITING_PAYMENT": (RegistrationState.PENDING_PAYMENT.value,),
    "PENDING_CONFIRMATION": (RegistrationState.PENDING_TEAM_CONFIRMATION.value,),
    "CONFIRMED": (RegistrationState.CONFIRMED.value, RegistrationState.CHECKED_IN.value),
    "ENDED": (RegistrationState.CANCELLED.value, RegistrationState.VOID.value),
}


def parse_team_state(raw: str | None) -> str | None:
    if raw is None or raw == "":
        return None
    if "\x00" in raw or raw not in TEAM_STATE_TO_ROW_STATES:
        raise validation.field_error("state", "Must be a valid team state.")
    return raw


def parse_held_reason(raw: str | None) -> str | None:
    from .types import HeldReason

    if raw is None or raw == "":
        return None
    if "\x00" in raw or raw not in {r.value for r in HeldReason}:
        raise validation.field_error("held_reason", "Must be a valid held reason.")
    return raw


def teams_of_event(event: RegisterableEvent, *, state: str | None = None, held_reason: str | None = None):
    from .models import OrderLineItem, Team

    lines = OrderLineItem.objects.filter(event_id=event.pk, team_id__isnull=False)
    if state is not None:
        lines = lines.filter(registration__state__in=TEAM_STATE_TO_ROW_STATES[state])
    if held_reason is not None:
        lines = lines.filter(registration__held_reason=held_reason)
    return (
        Team.objects.filter(event_id=event.pk, pk__in=lines.values("team_id"))
        .select_related("event", "order")
        .order_by("-created_at", "-id")
    )


def team_for(actor: Account, ref: str):
    """Lookup one team `ref`, scoped by `events.scope.visible_events` (foreign team -> 404, like
    `registration_for`, plus `require_view` active-actor check)."""
    from .models import Team

    if not actor.is_authenticated:
        raise ApiError(ErrorCode.FORBIDDEN, "Only an Admin or an Event Coordinator may do this.", status=403)
    stored = current_actor(actor.pk, roles=scope.STAFF_ROLES)
    team = (
        Team.objects.filter(ref=ref, event__in=scope.visible_events(stored))
        .select_related("event", "order")
        .first()
    )
    if team is None:
        raise ApiError(ErrorCode.NOT_FOUND, NOT_FOUND, status=404)
    return team


def at_risk_of_event(event: RegisterableEvent, *, now) -> list[dict]:
    """FR-TEAM-45 / AT-TEAM-19: every pending team of `event` before its roster lock, with all live
    reasons from `eligibility.evaluate` and team readiness rules."""
    from apps.accounts.models import AccountState, SecurityState
    from apps.events import eligibility

    from . import evaluate, judge, teams
    from .models import Team, TeamMembership
    from .types import CONFIRMED_STATES, SlotState

    if teams.roster_locked(event, now):
        return []

    pending_teams = list(
        Team.objects.filter(event_id=event.pk, locked_at__isnull=True)
        .select_related("event", "order")
        .order_by("created_at", "id")
    )
    # Filter to pending teams (PENDING_PAYMENT or PENDING_TEAM_CONFIRMATION) via leader registration.
    from .models import OrderLineItem

    leader_regs = {
        item.team_id: item.registration
        for item in OrderLineItem.objects.filter(
            event_id=event.pk,
            team_id__in=[t.pk for t in pending_teams],
            registration__state__in=(
                RegistrationState.PENDING_PAYMENT.value,
                RegistrationState.PENDING_TEAM_CONFIRMATION.value,
            ),
        ).select_related("registration")
    }
    pending_teams = [t for t in pending_teams if t.pk in leader_regs]
    if not pending_teams:
        return []

    slots_by_team: dict[int, list[TeamMembership]] = {t.pk: [] for t in pending_teams}
    bound_ids: set[int] = set()
    for slot in (
        TeamMembership.objects.filter(team_id__in=slots_by_team)
        .select_related("account", "account__campus")
        .order_by("id")
    ):
        slots_by_team[slot.team_id].append(slot)
        if slot.account_id is not None and slot.state in teams.LIVE_SLOT_STATES:
            bound_ids.add(slot.account_id)

    prereqs = judge.prerequisite_ids(event)
    elig_config = eligibility.load(event)
    confirmed_by_account: dict[int, set[int]] = {aid: set() for aid in bound_ids}
    if prereqs and bound_ids:
        for pid, eid in Registration.objects.filter(
            participant_id__in=bound_ids,
            event_id__in=prereqs,
            state__in=CONFIRMED_STATES,
        ).values_list("participant_id", "event_id"):
            confirmed_by_account[pid].add(eid)

    items: list[dict] = []
    for team in pending_teams:
        leader_row = leader_regs[team.pk]
        slots = slots_by_team[team.pk]
        live_slots = [s for s in slots if s.state in teams.LIVE_SLOT_STATES]
        invited_count = sum(1 for s in live_slots if s.state == SlotState.INVITED.value)
        accepted_count = sum(1 for s in live_slots if s.state == SlotState.ACCEPTED.value)

        reasons: list[dict] = []
        if invited_count > 0:
            plural = "s are" if invited_count != 1 else " is"
            reasons.append(
                {
                    "code": "OUTSTANDING_INVITATIONS",
                    "count": invited_count,
                    "message": f"{invited_count} invitation{plural} still pending.",
                }
            )

        inactive_members = []
        ineligible_members = []
        for slot in live_slots:
            acc = slot.account
            if acc is None:
                continue
            if acc.state != AccountState.ACTIVE or acc.security_state != SecurityState.NONE:
                inactive_members.append(
                    {
                        "member_id": slot.ref,
                        "name": acc.full_name,
                        "unique_user_id": acc.unique_user_id,
                        "account_state": acc.state,
                    }
                )
                continue
            member_messages: list[str] = []
            if acc.participant_type != team.participant_type:
                member_messages.append(judge.TYPE_MESSAGE)
            failures = eligibility.evaluate(
                event,
                acc,
                confirmed_event_ids=confirmed_by_account.get(acc.pk, ()),
                config=elig_config,
                describe_prior=evaluate.visible_only,
            )
            member_messages.extend(f.message for f in failures)
            if member_messages:
                ineligible_members.append(
                    {
                        "member_id": slot.ref,
                        "name": acc.full_name,
                        "unique_user_id": acc.unique_user_id,
                        "messages": member_messages,
                    }
                )

        if inactive_members:
            n_inact = len(inactive_members)
            plural = "s are" if n_inact != 1 else " is"
            reasons.append(
                {
                    "code": "ACCOUNT_NOT_ACTIVE",
                    "count": n_inact,
                    "members": inactive_members,
                    "message": f"{n_inact} team member account{plural} not active.",
                }
            )
        if accepted_count < event.min_team_size:
            shortfall = event.min_team_size - accepted_count
            reasons.append(
                {
                    "code": "TEAM_SIZE",
                    "current": accepted_count,
                    "min": event.min_team_size,
                    "shortfall": shortfall,
                    "message": f"Below minimum size ({accepted_count} of {event.min_team_size}).",
                }
            )
        if ineligible_members:
            n_inelig = len(ineligible_members)
            plural = "s are" if n_inelig != 1 else " is"
            reasons.append(
                {
                    "code": "INELIGIBLE",
                    "count": n_inelig,
                    "members": ineligible_members,
                    "message": f"{n_inelig} member{plural} currently ineligible.",
                }
            )

        ready_to_confirm = (
            not reasons and leader_row.state == RegistrationState.PENDING_TEAM_CONFIRMATION.value
        )
        if ready_to_confirm:
            reasons.append(
                {
                    "code": "READY_CONFIRMS_AT_LOCK",
                    "message": "Ready, confirms at lock.",
                }
            )

        primary = reasons[0]["code"] if reasons else "AWAITING_PAYMENT"
        items.append(
            {
                "_sort": (
                    event.roster_lock_at is None,
                    event.roster_lock_at,
                    1 if ready_to_confirm else 0,
                    primary,
                    team.created_at,
                    team.pk,
                ),
                "team_id": team.ref,
                "name": team.name,
                "state": teams.state_of(leader_row),
                "held_reason": leader_row.held_reason,
                "ready_to_confirm": ready_to_confirm,
                "size": {
                    "accepted": accepted_count,
                    "current": len(live_slots),
                    "min": event.min_team_size,
                    "max": event.max_team_size,
                },
                "reasons": reasons,
            }
        )

    items.sort(key=lambda row: row["_sort"])
    for row in items:
        row.pop("_sort", None)
    return items
