"""The invitee's side: accept and decline (4.6c1 TM-10, TM-15, TM-20; FR-TEAM-26 to 29, 31, 32, 34; B-3).

Idempotent by state: accepting an ACCEPTED invitation or declining a DECLINED one replays (200); any other
conflicting state is 409. Nothing is ever auto-accepted (FR-TEAM-24): an invitation bound at activation stays
INVITED until its owner accepts.

ACCEPT (TM-15) creates the member's own registration on the LEADER'S order (no reservation: the place is the
team's, FR-REG-9): PENDING_PAYMENT while the order is unpaid; on a PAID order the row is paid at once
(`paid_at`
= the order's) and waits in PENDING_TEAM_CONFIRMATION with its reason. The acceptance is judged under the
locks: the roster lock (B-3 (ii) is the eligibility refusal, so the invitation stays outstanding and the
leader sees why), the order and its hold, the person's other registrations (FR-TEAM-32), the team type
(FR-TEAM-33) and eligibility with the prerequisites held `FOR SHARE` (ED-20).

On a PAID order the acceptance takes `ledger.lock()` over every recipient (R-b) and confirms the team when it
is ready (AT-REG-05), or holds it with the reason; while the order is unpaid the plain G1 pass is enough
(review L-5). A newcomer to an already-confirmed team confirms at once with the team's share.

Lock order: G1 the caller and the leader, `FOR KEY SHARE`, ascending -> G8 the event `FOR SHARE` -> G12 the
order `FOR NO KEY UPDATE`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.errors import ApiError, ErrorCode
from apps.ledger import engine

from . import clock, confirmation, emails, judge, locks, readiness, refs, teams
from .models import Registration, RegistrationOrder, Team, TeamMembership
from .roster import (
    ATTEMPTS,
    _busy,
    active_participant,
    lock_event_for_roster,
    lock_order_for_roster,
    not_found,
)
from .types import CONFIRMED_STATES, HeldReason, OrderState, RegistrationState, SlotState

_ONE_ACTIVE = "registrations_registration_one_active"
_ONE_PER_EVENT = "registrations_membership_one_per_event"
CLOSED_MESSAGE = "This invitation is no longer open."


@dataclass(frozen=True)
class RespondOutcome:
    slot: TeamMembership
    team: Team
    replayed: bool
    registration: Registration | None = None


def _own_slot(account_id: int, ref: str) -> TeamMembership | None:
    """The invitation `ref` if it is the caller's own (any state), else None: another person's invitation
    answers exactly like an unknown one (404)."""
    return TeamMembership.objects.filter(ref=ref, account_id=account_id, role="MEMBER").first()


def _invitation_error(message: str) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={"invitation": message})


def _roster_locked() -> ApiError:
    message = teams.ROSTER_LOCKED_MESSAGE
    return ApiError(ErrorCode.ROSTER_LOCKED, message, status=409, errors={"invitation": message})


# --- Decline ----------------------------------------------------------------------------------------------


def decline(
    *, account_id: int, ref: str, correlation_id: uuid.UUID, source_address: str | None = None
) -> RespondOutcome:
    plain = _own_slot(account_id, ref)
    if plain is None:
        raise not_found()
    return retry_on_conflict(
        lambda: _decline(
            account_id=account_id,
            plain=plain,
            correlation_id=correlation_id,
            source_address=source_address,
        )
    )


def _decline(*, account_id: int, plain: TeamMembership, correlation_id, source_address) -> RespondOutcome:
    team = Team.objects.get(pk=plain.team_id)
    with transaction.atomic():
        locks.lock_accounts({account_id})  # G1
        member = active_participant(account_id)
        event = lock_event_for_roster(team.event_id)  # G8
        instant = clock.checkout_instant()
        order = lock_order_for_roster(team.order_id)  # G12
        team = Team.objects.get(pk=plain.team_id)
        slot = TeamMembership.objects.get(pk=plain.pk)
        if teams.roster_locked(event, instant):
            raise _roster_locked()
        if slot.state == SlotState.DECLINED.value:
            return RespondOutcome(slot, team, True)
        if slot.state != SlotState.INVITED.value:
            raise _invitation_error(CLOSED_MESSAGE)
        TeamMembership.objects.filter(pk=slot.pk).update(state=SlotState.DECLINED.value, responded_at=instant)
        readiness.refresh_held(team, event, instant=instant)  # never confirms (a freed slot stays fillable)
        audit.record(
            AuditAction.REGISTRATION_INVITATION_DECLINED,
            actor=member,
            correlation_id=correlation_id,
            participant=member,
            target=("team_invitation", slot.ref),
            event_ref=event.ref,
            previous_status=SlotState.INVITED.value,
            new_status=SlotState.DECLINED.value,
            source_address=source_address,
            metadata={"team": team.ref, "order": order.ref},
        )
        updated = TeamMembership.objects.get(pk=slot.pk)
        emails.queue_team_responded(
            team.leader_id, updated, response_state=SlotState.DECLINED.value, correlation_id=correlation_id
        )
        return RespondOutcome(updated, team, False)


# --- Accept -----------------------------------------------------------------------------------------------


def accept(
    *, account_id: int, ref: str, correlation_id: uuid.UUID, source_address: str | None = None
) -> RespondOutcome:
    plain = _own_slot(account_id, ref)
    if plain is None:
        raise not_found()
    for attempt in range(ATTEMPTS):
        try:
            return retry_on_conflict(
                lambda final=attempt == ATTEMPTS - 1: _accept(
                    account_id=account_id,
                    plain=plain,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    final=final,
                )
            )
        except locks.StaleLockSet:
            continue
    raise _busy()


def _accept(
    *, account_id: int, plain: TeamMembership, correlation_id, source_address, final: bool
) -> RespondOutcome:
    team = Team.objects.get(pk=plain.team_id)
    with transaction.atomic():
        # G1. While the order is unpaid no coin can move, so a plain `FOR KEY SHARE` pass of the caller
        # and the
        # leader is enough (review L-5). Once it is PAID an acceptance may confirm the team and post every
        # member's share, so G1 and G3 are `ledger.lock()` over every recipient (R-b); a recipient set or an
        # order state that changed under the lock restarts the transaction (R-g), and the last attempt defers
        # the confirmation to the job with LOCK_SET_STALE.
        paid = (
            RegistrationOrder.objects.filter(pk=team.order_id).values_list("state", flat=True).get() == "PAID"
        )
        session = None
        if paid:
            recipients = {account_id, team.leader_id, *locks.accepted_member_ids(team.order_id)}
            session = engine.lock(participants=sorted(recipients), actor=engine.Actor.system())
            locks.after_payer_locked()
        else:
            locks.lock_accounts({account_id, team.leader_id})
        member = active_participant(account_id)
        event = lock_event_for_roster(team.event_id)  # G8
        instant = clock.checkout_instant()
        order = lock_order_for_roster(team.order_id)  # G12
        if (order.state == "PAID") != paid:
            raise locks.StaleLockSet
        current_team = Team.objects.get(pk=plain.team_id)
        if current_team.leader_id != team.leader_id:
            raise locks.StaleLockSet
        team = current_team
        slot = TeamMembership.objects.get(pk=plain.pk)
        if slot.account_id != account_id:  # cannot change for a bound slot; the guard of a restart
            raise locks.StaleLockSet
        if teams.roster_locked(event, instant):
            raise _roster_locked()
        if slot.state == SlotState.ACCEPTED.value:
            return RespondOutcome(slot, team, True, Registration.objects.get(pk=slot.registration_id))
        if slot.state != SlotState.INVITED.value:
            raise _invitation_error(CLOSED_MESSAGE)
        leader_row = teams.leader_registration(team)
        teams.require_roster_open(
            event=event, order=order, leader_row=leader_row, instant=instant, check_hold=True
        )
        _judge_acceptance(member, team, event)
        row = _create_member_row(team, member, event, order, leader_row, instant)
        _mark_accepted(slot, row, event, instant)
        reason = _after_acceptance(
            team=team,
            event=event,
            order=order,
            member=member,
            session=session,
            instant=instant,
            correlation_id=correlation_id,
            final=final,
        )
        audit.record(
            AuditAction.REGISTRATION_INVITATION_ACCEPTED,
            actor=member,
            correlation_id=correlation_id,
            participant=member,
            target=("team_invitation", slot.ref),
            event_ref=event.ref,
            previous_status=SlotState.INVITED.value,
            new_status=SlotState.ACCEPTED.value,
            source_address=source_address,
            metadata={
                "team": team.ref,
                "registration": row.ref,
                "registration_state": row.state,
                "held_reason": reason.value if reason is not None else None,
            },
        )
        audit.record(
            AuditAction.REGISTRATION_CREATED,
            actor=member,
            correlation_id=correlation_id,
            participant=member,
            target=("registration", row.ref),
            event_ref=event.ref,
            new_status=row.state,
            source_address=source_address,
            metadata={
                "order": order.ref,
                "team": team.ref,
                "role": "MEMBER",
                "fee_amount": 0,  # members never pay (FR-TEAM-46)
                "event_config_version": row.event_config_version,
            },
        )
        updated = TeamMembership.objects.get(pk=slot.pk)
        emails.queue_team_responded(
            team.leader_id, updated, response_state=SlotState.ACCEPTED.value, correlation_id=correlation_id
        )
        return RespondOutcome(updated, team, False, row)


def _after_acceptance(
    *, team, event, order, member, session, instant, correlation_id, final
) -> HeldReason | None:
    """AT-REG-05, TM-12: the last acceptance of a paid team confirms it, in this transaction. Before payment
    nothing waits on the roster: the rows just keep their reasons. Returns the reason the team still
    waits for."""
    if session is None:
        return readiness.refresh_held(team, event, instant=instant)
    base = {"order": order.ref, "payment": None}
    stale = not set(locks.accepted_member_ids(order.pk)) <= set(session.participants)
    if stale and not final:  # R-g: a recipient joined between the plain read and the lock: restart
        raise locks.StaleLockSet
    reason = (
        HeldReason.LOCK_SET_STALE
        if stale
        else readiness.evaluate(
            team=team, event=event, order=order, instant=instant, session_accounts=session.participants
        )
    )
    if reason is None:
        confirmation.confirm_team_locked(
            team=team,
            event=event,
            session=session,
            instant=instant,
            cause="ACCEPTANCE",
            audit_actor=member,
            correlation_id=correlation_id,
            base=base,
        )
        return None
    confirmation.hold_team_locked(
        team=team,
        event=event,
        reason=reason,
        instant=instant,
        audit_actor=member,
        correlation_id=correlation_id,
        base=base,
    )
    return reason


def _judge_acceptance(member, team: Team, event) -> None:
    """FR-TEAM-32, 33, FR-CFG-11 under the locks (B-3 (ii): ineligible, so refused and still outstanding). The
    caller's confirmed prerequisites are locked `FOR SHARE` first (ED-20)."""
    prerequisites = judge.prerequisite_ids(event)
    if prerequisites:
        from .models import Registration as Row

        locks.lock_registrations_share(
            list(
                Row.objects.filter(
                    participant_id=member.pk, event_id__in=prerequisites, state__in=CONFIRMED_STATES
                ).values_list("id", flat=True)
            )
        )
    problem = judge.judge_account(member, event=event, team_type=team.participant_type)
    if problem is not None:
        raise ApiError(problem.code, problem.message, status=409, errors={"invitation": problem.message})


def _create_member_row(team: Team, member, event, order, leader_row: Registration, instant) -> Registration:
    """TM-15: the member's registration on the leader's order, no reservation."""
    line = teams.line_item_of(team)
    paid = order.state == OrderState.PAID.value
    state = (
        RegistrationState.PENDING_TEAM_CONFIRMATION.value if paid else RegistrationState.PENDING_PAYMENT.value
    )
    # A paid row starts with its leader's reason (or the outstanding one) and is refreshed right after
    # the slot
    # moves; CP-3's confirmation replaces a reason when the team is ready.
    reason = (leader_row.held_reason or HeldReason.OUTSTANDING_INVITATIONS.value) if paid else None
    try:
        with transaction.atomic():
            for _ in range(refs.MAX_ATTEMPTS):
                try:
                    with transaction.atomic():
                        return Registration.objects.create(
                            ref=refs.new_registration_ref(),
                            event_id=event.pk,
                            participant_id=member.pk,
                            order_id=order.pk,
                            capacity_reservation_id=None,
                            option_id=leader_row.option_id,
                            state=state,
                            is_paid=paid,
                            paid_at=order.paid_at if paid else None,
                            held_reason=reason,
                            held_at=instant if paid else None,
                            event_config_version=line.event_config_version,
                            team_id=team.pk,
                            created_at=instant,
                            updated_at=instant,
                        )
                except IntegrityError as exc:
                    if constraint_name(exc) != "registrations_registration_ref_key":
                        raise
            raise RuntimeError("A registration reference could not be drawn.")
    except IntegrityError as exc:
        if constraint_name(exc) == _ONE_ACTIVE:
            raise _already_on_team(event) from exc
        raise


def _already_on_team(event) -> ApiError:
    message = judge.committed_message(event)
    return ApiError(ErrorCode.MEMBER_ALREADY_ON_TEAM, message, status=409, errors={"invitation": message})


def _mark_accepted(slot: TeamMembership, row: Registration, event, instant) -> None:
    try:
        with transaction.atomic():
            TeamMembership.objects.filter(pk=slot.pk).update(
                state=SlotState.ACCEPTED.value, responded_at=instant, registration_id=row.pk
            )
    except IntegrityError as exc:
        if constraint_name(exc) == _ONE_PER_EVENT:  # FR-DATA-3: the index is the guarantee
            raise _already_on_team(event) from exc
        raise
