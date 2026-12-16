"""Roster operations of the leader: invite and remove (4.6c1 TM-10, TM-11, TM-12; FR-TEAM-23 to 29, 35 to
39, 41).

Every operation is idempotent by state (no `Idempotency-Key`; FR-API-6 names other routes): inviting a key
already live on the team, or removing a REMOVED slot, replays; any other conflicting state is 409. Only the
leader writes the roster (403 `NOT_TEAM_LEADER` for a member or an invitee, 404 for anyone else, FR-TEAM-35).
There is no leave route (FR-TEAM-36), and the leader's own slot cannot be removed (FR-TEAM-38).

ED-C19 (c), ED-37: until the roster lock the leader may add, remove and replace members, paid or not.
Removing a
member who holds coins (CONFIRMED, or demoted and keeping their reward) reverses that reward (`reversals.py`;
refused 409 while the reversal is unavailable), and a removal that takes a CONFIRMED team below its minimum
returns it to PENDING_TEAM_CONFIRMATION; the remaining members keep their coins.

Lock order (plan 6.2, R-f, R-g, R-h): G1 the leader and the bound invitee, `FOR KEY SHARE`, ascending ->
G8 the
event `FOR SHARE` -> G12 the order `FOR NO KEY UPDATE` -> the slot and team rows, written by the order's lock
holder alone. The account set comes from a plain read and is verified again after the order lock; a changed
set restarts the transaction (at most three times).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.errors import ApiError, ErrorCode
from apps.events.models import RegisterableEvent
from apps.ledger import engine

from . import clock, confirmation, judge, keys, locks, lookup, readiness, reversals, teams
from .models import Registration, Team, TeamMembership
from .types import HeldReason, RegistrationState, SlotState, TeamRole, VoidReason

ATTEMPTS = 3
NOT_FOUND = "There is no such record."
NOT_ACTIVE_MESSAGE = "Your account may not register right now."
LEADER_SLOT_MESSAGE = "The leader cannot be removed from the team."
REMOVED_REASON = "The leader removed this member."
BUSY_MESSAGE = "This is taking longer than expected. Try again."
_ONCE_PER_TEAM = "registrations_membership_once_per_team"
_HELD_ONCE = "registrations_membership_held_once"


@dataclass(frozen=True)
class InviteOutcome:
    slot: TeamMembership
    team: Team
    replayed: bool
    resolution: keys.Resolution


@dataclass(frozen=True)
class RemoveOutcome:
    slot: TeamMembership
    team: Team
    replayed: bool


def not_found() -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, NOT_FOUND, status=404)


def not_leader() -> ApiError:
    return ApiError(ErrorCode.NOT_TEAM_LEADER, "Only the team leader can change the team.", status=403)


def authorise_leader(team: Team | None, caller_id: int) -> Team:
    """404 for a team the caller has no slot on (or that does not exist); 403 `NOT_TEAM_LEADER` for a
    member or
    a current invitee; the team for its leader (FR-TEAM-35)."""
    if team is None:
        raise not_found()
    if team.leader_id == caller_id:
        return team
    if TeamMembership.objects.filter(
        team_id=team.pk, account_id=caller_id, state__in=teams.LIVE_SLOT_STATES
    ).exists():
        raise not_leader()
    raise not_found()


def active_participant(account_id: int) -> Account:
    """The caller as stored now, under the G1 lock (FR-TEAM-1)."""
    account = Account.objects.filter(pk=account_id).first()
    if (
        account is None
        or account.role != Role.PARTICIPANT
        or account.state != AccountState.ACTIVE
        or account.security_state != SecurityState.NONE
    ):
        raise ApiError(ErrorCode.ACCOUNT_NOT_ACTIVE, NOT_ACTIVE_MESSAGE, status=403)
    return account


def lock_event_for_roster(event_id: int) -> RegisterableEvent:
    """G8, R-h: the event `FOR SHARE`, then read in a new statement (L3)."""
    if not locks.lock_event_share(event_id):
        raise not_found()
    return RegisterableEvent.objects.get(pk=event_id)


def lock_order_for_roster(order_id: int):
    """G12: the order `FOR NO KEY UPDATE`, read after the lock."""
    from .models import RegistrationOrder

    locks.lock_order(order_id)
    locks.after_order_locked()
    return RegistrationOrder.objects.get(pk=order_id)


def holds_coins(row: Registration | None) -> bool:
    """A live row that was paid its share: CONFIRMED, or demoted back to PENDING_TEAM_CONFIRMATION (ED-37: a
    demoted row keeps its reward). Removing such a row needs the reversal; a VOID or CANCELLED row does
    not."""
    return (
        row is not None
        and row.state
        in (RegistrationState.CONFIRMED.value, RegistrationState.PENDING_TEAM_CONFIRMATION.value)
        and bool(row.base_coins_awarded)
    )


def _busy() -> ApiError:
    return ApiError(ErrorCode.SERVER_ERROR, BUSY_MESSAGE, status=503)


# --- Invite -----------------------------------------------------------------------------------------------


def invite(
    *,
    leader_id: int,
    team_ref: str,
    raw_key: object,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> InviteOutcome:
    """Add one member by key (FR-TEAM-23, 24, 26): 201 for a new slot, a replay for a key already live on the
    team. The key is charged to the lookup budget first (TM-9)."""
    key = lookup.parse_or_400(raw_key)
    team = authorise_leader(teams.by_ref(team_ref), leader_id)
    lookup.charge(leader_id, [key])
    for _ in range(ATTEMPTS):
        resolution = keys.resolve(key)
        try:
            return retry_on_conflict(
                lambda resolution=resolution: _invite(
                    leader_id=leader_id,
                    team=team,
                    resolution=resolution,
                    correlation_id=correlation_id,
                    source_address=source_address,
                )
            )
        except locks.StaleLockSet:
            continue
    raise _busy()


def _existing_slot(team: Team, resolution: keys.Resolution) -> TeamMembership | None:
    """A live slot of this team for the same person (bound) or the same held key."""
    live = TeamMembership.objects.filter(team_id=team.pk, state__in=teams.LIVE_SLOT_STATES)
    if resolution.outcome == keys.Outcome.BOUND and resolution.account is not None:
        slot = live.filter(account_id=resolution.account.pk).first()
        if slot is not None:
            return slot
    if resolution.key.kind == keys.KeyType.SAP:
        return live.filter(held_sap_id=resolution.key.value).first()
    return None


def _invite(
    *,
    leader_id: int,
    team: Team,
    resolution: keys.Resolution,
    correlation_id: uuid.UUID,
    source_address: str | None,
) -> InviteOutcome:
    with transaction.atomic():
        wanted = {leader_id}
        if resolution.lock_account_id is not None:
            wanted.add(resolution.lock_account_id)
        locks.lock_accounts(wanted)  # G1
        leader = active_participant(leader_id)
        event = lock_event_for_roster(team.event_id)  # G8
        instant = clock.checkout_instant()
        order = lock_order_for_roster(team.order_id)  # G12
        team = Team.objects.get(pk=team.pk)
        if team.leader_id != leader_id:
            raise not_leader()
        fresh = keys.resolve(resolution.key)  # R-g
        if fresh.signature() != resolution.signature():
            raise locks.StaleLockSet
        leader_row = teams.leader_registration(team)
        teams.require_roster_open(
            event=event, order=order, leader_row=leader_row, instant=instant, check_hold=True
        )
        if fresh.account is not None and fresh.account.pk == team.leader_id:
            message = judge.SELF_MESSAGE
            raise ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={"member": message})
        existing = _existing_slot(team, fresh)
        if existing is not None:
            return InviteOutcome(existing, team, True, fresh)
        if teams.live_size(team.pk) + 1 > event.max_team_size:
            message = judge.size_message(event)
            raise ApiError(ErrorCode.TEAM_SIZE_INVALID, message, status=409, errors={"key": message})
        problem = judge.judge(fresh, event=event, team_type=team.participant_type, leader_id=team.leader_id)
        if problem is not None:
            raise ApiError(
                problem.code, problem.message, status=problem.status, errors={"key": problem.message}
            )
        slot = _insert(team, fresh, leader, instant)
        if slot[1]:
            return InviteOutcome(slot[0], team, True, fresh)
        readiness.refresh_held(team, event, instant=instant)
        audit.record(
            AuditAction.REGISTRATION_TEAM_MEMBER_INVITED,
            actor=leader,
            correlation_id=correlation_id,
            participant=fresh.account if fresh.outcome == keys.Outcome.BOUND else None,
            target=("team_invitation", slot[0].ref),
            event_ref=event.ref,
            new_status=SlotState.INVITED.value,
            source_address=source_address,
            metadata={
                "team": team.ref,
                "order": order.ref,
                "key_type": fresh.key.kind.value,
                "held": fresh.outcome == keys.Outcome.HELD,
            },
        )
        if fresh.outcome == keys.Outcome.BOUND:
            from . import emails

            emails.queue_team_invited(fresh.account, slot[0], correlation_id=correlation_id)
        return InviteOutcome(slot[0], team, False, fresh)


def _insert(team: Team, resolution: keys.Resolution, leader: Account, instant) -> tuple[TeamMembership, bool]:
    """The slot, and whether a concurrent twin already made it (then it is the replay)."""
    bound = resolution.outcome == keys.Outcome.BOUND
    try:
        with transaction.atomic():
            slot = teams.insert_slot(
                team=team,
                role=TeamRole.MEMBER.value,
                invited_by_id=leader.pk,
                instant=instant,
                account_id=resolution.account.pk if bound and resolution.account is not None else None,
                held_sap_id=None if bound else resolution.key.value,
            )
        return slot, False
    except IntegrityError as exc:
        if constraint_name(exc) in (_ONCE_PER_TEAM, _HELD_ONCE):
            existing = _existing_slot(team, resolution)
            if existing is not None:
                return existing, True
        raise


# --- Remove -----------------------------------------------------------------------------------------------


def remove(
    *,
    leader_id: int,
    team_ref: str,
    member_ref: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> RemoveOutcome:
    """Remove a slot (FR-TEAM-28, 37, 38): an INVITED or ACCEPTED member. The removed member's
    registration, if
    any, becomes VOID `MEMBER_REMOVED` (no refund path exists, FR-TEAM-49)."""
    team = authorise_leader(teams.by_ref(team_ref), leader_id)
    for _ in range(ATTEMPTS):
        slot = TeamMembership.objects.filter(ref=member_ref, team_id=team.pk).first()
        if slot is None:
            raise not_found()
        try:
            return retry_on_conflict(
                lambda slot=slot: _remove(
                    leader_id=leader_id,
                    team=team,
                    plain=slot,
                    correlation_id=correlation_id,
                    source_address=source_address,
                )
            )
        except locks.StaleLockSet:
            continue
    raise _busy()


def _remove(
    *,
    leader_id: int,
    team: Team,
    plain: TeamMembership,
    correlation_id: uuid.UUID,
    source_address: str | None,
) -> RemoveOutcome:
    with transaction.atomic():
        wanted = {leader_id}
        if plain.account_id is not None:
            wanted.add(plain.account_id)
        # ED-C19 (c), ED-37: a row that holds coins (CONFIRMED, or demoted back to PENDING_TEAM_CONFIRMATION,
        # which keeps its reward) is removed only with its reward reversed, inside a ledger session over the
        # leader and the member (R-b); and a CONFIRMED team may drop below its minimum, which takes it back to
        # PENDING_TEAM_CONFIRMATION and touches every accepted member's row, so their accounts join the same
        # ascending G1 pass (R-f).
        plain_row = (
            Registration.objects.filter(pk=plain.registration_id).first() if plain.registration_id else None
        )
        coins_plain = holds_coins(plain_row)
        confirmed_team_plain = teams.leader_registration(team).state == RegistrationState.CONFIRMED.value
        session = None
        if confirmed_team_plain or coins_plain:
            wanted.update(locks.accepted_member_ids(team.order_id))
        if coins_plain:
            session = engine.lock(participants=sorted(wanted), actor=engine.Actor.system())
            locks.after_payer_locked()
        else:
            locks.lock_accounts(wanted)  # G1
        leader = active_participant(leader_id)
        event = lock_event_for_roster(team.event_id)  # G8
        instant = clock.checkout_instant()
        order = lock_order_for_roster(team.order_id)  # G12
        team = Team.objects.get(pk=team.pk)
        if team.leader_id != leader_id:
            raise not_leader()
        slot = TeamMembership.objects.get(pk=plain.pk)
        if slot.account_id != plain.account_id:  # R-g: a binding committed since the plain read
            raise locks.StaleLockSet
        current_row = Registration.objects.get(pk=slot.registration_id) if slot.registration_id else None
        if holds_coins(current_row) != coins_plain:
            raise locks.StaleLockSet  # the member's row was paid or reversed since the plain read
        if slot.account_id is not None and slot.account_id == team.leader_id:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                LEADER_SLOT_MESSAGE,
                status=409,
                errors={"member": LEADER_SLOT_MESSAGE},
            )
        if slot.role == TeamRole.LEADER.value:
            payer_msg = "The paying member holds the team's place; the leader cannot remove them."
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                payer_msg,
                status=409,
                errors={"member": payer_msg},
            )
        leader_row = teams.leader_registration(team)
        if (leader_row.state == RegistrationState.CONFIRMED.value) != confirmed_team_plain:
            raise locks.StaleLockSet  # the team was confirmed or taken back since the plain read
        if (confirmed_team_plain or coins_plain) and not set(locks.accepted_member_ids(order.pk)) <= wanted:
            raise locks.StaleLockSet  # R-g: a member accepted since the plain read, not locked at G1
        teams.require_roster_open(
            event=event, order=order, leader_row=leader_row, instant=instant, check_hold=False
        )
        if slot.state == SlotState.REMOVED.value:
            return RemoveOutcome(slot, team, True)
        if slot.state not in teams.LIVE_SLOT_STATES:
            message = "This invitation is no longer open."
            raise ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={"invitation": message})
        row = Registration.objects.get(pk=slot.registration_id) if slot.registration_id is not None else None
        if row is not None and row.state == RegistrationState.CHECKED_IN.value:
            raise teams.closed_error("A checked-in member can no longer be removed.")
        reversed_reward = False
        if holds_coins(row):
            entry = reversals.reward_entry(row)
            if entry is None:  # coins recorded but no entry to reverse: fail closed, never skip silently
                raise teams.closed_error(teams.REVERSAL_PENDING_MESSAGE)
            if session is None or not reversals.available():
                raise teams.closed_error(teams.REVERSAL_PENDING_MESSAGE)
            reversals.reverse_reward(
                session=session,
                entry=entry,
                reason=REMOVED_REASON,
                request_key=f"reg-remove-{row.ref}",
                correlation_id=correlation_id,
            )
            reversed_reward = True
        TeamMembership.objects.filter(pk=slot.pk).update(
            state=SlotState.REMOVED.value,
            removed_at=instant,
            removed_by_id=leader.pk,
            held_sap_id=None,
        )
        voided = False
        if row is not None:
            Registration.objects.filter(pk=row.pk).update(
                state=RegistrationState.VOID.value,
                voided_at=instant,
                void_reason=VoidReason.MEMBER_REMOVED.value,
                qr_invalidated_at=instant if row.qr_token else None,
                held_reason=None,
                held_at=None,
                updated_at=instant,
            )
            voided = True
            member = Account.objects.get(pk=row.participant_id)
            audit.record(
                AuditAction.REGISTRATION_VOIDED,
                actor=leader,
                correlation_id=correlation_id,
                participant=member,
                target=("registration", row.ref),
                event_ref=event.ref,
                reason=REMOVED_REASON,
                previous_status=row.state,
                new_status=RegistrationState.VOID.value,
                source_address=source_address,
                metadata={
                    "order": order.ref,
                    "team": team.ref,
                    "void_reason": VoidReason.MEMBER_REMOVED.value,
                },
            )
        if row is not None:  # an ACCEPTED member left: only this can take a confirmed team below its minimum
            demoted = _after_removal(
                team=team,
                event=event,
                order=order,
                leader=leader,
                instant=instant,
                correlation_id=correlation_id,
            )
        else:  # an invitation was withdrawn: no accepted member changed, so the team's state does not
            readiness.refresh_held(team, event, instant=instant)
            demoted = False
        removed = TeamMembership.objects.get(pk=slot.pk)
        audit.record(
            AuditAction.REGISTRATION_TEAM_MEMBER_REMOVED,
            actor=leader,
            correlation_id=correlation_id,
            participant=Account.objects.get(pk=slot.account_id) if slot.account_id is not None else None,
            target=("team_invitation", slot.ref),
            event_ref=event.ref,
            previous_status=slot.state,
            new_status=SlotState.REMOVED.value,
            source_address=source_address,
            metadata={
                "team": team.ref,
                "registration_voided": voided,
                "reward_reversed": reversed_reward,
                "team_demoted": demoted,
            },
        )
        if slot.account_id is not None:
            from . import emails

            emails.queue_team_removed(slot.account_id, removed, correlation_id=correlation_id)
        return RemoveOutcome(removed, team, False)


def _after_removal(*, team, event, order, leader, instant, correlation_id) -> bool:
    """ED-C19 (c): a CONFIRMED team that drops below its minimum returns to PENDING_TEAM_CONFIRMATION (reason
    TEAM_SIZE) and is confirmed again when it is back at the minimum (the next acceptance). Anything else only
    refreshes the pending rows' reasons. Remaining members keep their coins (ED-37). Decision (review L2): an
    Admin raising `min_team_size` above a confirmed team's size does not take the team back by itself;
    only the
    removal of an accepted member does."""
    accepted = TeamMembership.objects.filter(team_id=team.pk, state=SlotState.ACCEPTED.value).count()
    leader_row = teams.leader_registration(team)
    if leader_row.state == RegistrationState.CONFIRMED.value and accepted < event.min_team_size:
        confirmation.hold_team_locked(
            team=team,
            event=event,
            reason=HeldReason.TEAM_SIZE,
            instant=instant,
            audit_actor=leader,
            correlation_id=correlation_id,
            base={"order": order.ref, "payment": None},
            demote=True,
        )
        return True
    readiness.refresh_held(team, event, instant=instant)
    return False
