"""Admin roster interventions and whole-team cancellation (slice 4.6d2; plan §5.7, RL-12 to RL-15;
ED-09, ED-35, ED-C16; FR-TEAM-38, 42; FR-REG-36 (7)).

Three Admin-only operations (`MANAGE_TEAM_ROSTERS` for removal and leadership transfer, `CANCEL_REGISTRATIONS`
for whole-team cancellation), all refused from `RESULTS_PENDING` onward (ED-09, review M2) and all
requiring a non-empty `reason` (1..500 chars).

Lock order (plan §6.2):
  G1 + G3: `ledger.lock()` (Admin `FOR SHARE` + all team bound accounts & leader `FOR KEY SHARE`, ascending)
  G8:      event (`FOR NO KEY UPDATE` on team cancel; `FOR SHARE` on remove / transfer)
  G12:     order (`FOR NO KEY UPDATE`), then re-read with R-g restart (at most 3 attempts).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.db import transaction

from apps.accounts.models import Account, AccountState, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.db.retry import retry_on_conflict
from apps.core.errors import ApiError
from apps.events import locks as event_locks
from apps.events import validation
from apps.events.models import EventState, RegisterableEvent
from apps.ledger import engine
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from . import cancellation, clock, locks, readiness, team_end, teams
from .models import Registration, RegistrationOrder, Team, TeamMembership
from .types import ExpireReason, OrderState, RegistrationState, SlotState, TeamRole

ATTEMPTS = 3
MAX_REASON = 500
MEMBER_ID_PATTERN = re.compile(r"^IV-[0-9A-HJKMNP-TV-Z]{8}$", re.ASCII)
NOT_FOUND = "There is no such record."
RESULTS_BLOCKED_STATES = frozenset(
    {EventState.RESULTS_PENDING.value, EventState.ADMIN_FINALIZED.value, EventState.SETTLED.value}
)
RESULTS_BLOCKED_MESSAGE = "Team interventions are refused once event results are pending."
CANCELLED_EVENT_MESSAGE = "This event has been cancelled."
BELOW_MIN_MESSAGE = (
    "Removing this member would leave the team below the minimum size; cancel the team instead."
)
TRANSFER_FIRST_MESSAGE = "Transfer leadership first."
FOUNDING_PAYER_MESSAGE = "The paying member holds the team's place; cancel the team instead."
NOT_ACCEPTED_MESSAGE = "Only an accepted member can become the team leader."


@dataclass(frozen=True)
class TeamOutcome:
    team: Team
    replayed: bool
    reversal: Any = None
    place_returned: bool = False


def _conflict(field: str, message: str) -> ApiError:
    return validation.field_error(field, message, status=409)


def _reason_only(data: Any) -> str:
    if not isinstance(data, dict):
        raise validation.invalid({}, "The request body must be a JSON object.")
    validation.reject_unknown(data, frozenset({"reason"}))
    if "reason" not in data:
        raise validation.field_error("reason", "This field is required.")
    return validation.text("reason", data["reason"], max_length=MAX_REASON)


def _leader_body(data: Any) -> tuple[str, str]:
    if not isinstance(data, dict):
        raise validation.invalid({}, "The request body must be a JSON object.")
    validation.reject_unknown(data, frozenset({"member_id", "reason"}))
    problems = validation.Problems()
    member_id: str | None = None
    reason: str | None = None
    raw_member = data.get("member_id")
    if not isinstance(raw_member, str) or not MEMBER_ID_PATTERN.fullmatch(raw_member):
        problems.add("member_id", "A valid member reference (IV-...) is required.")
    else:
        member_id = raw_member
    if "reason" not in data:
        problems.add("reason", "This field is required.")
    else:
        reason = problems.run(validation.text, "reason", data["reason"], max_length=MAX_REASON)
    problems.check()
    assert member_id is not None and reason is not None  # noqa: S101
    return member_id, reason


def _team_accounts(team_id: int) -> set[int]:
    accounts = set(
        TeamMembership.objects.filter(team_id=team_id, account_id__isnull=False).values_list(
            "account_id", flat=True
        )
    )
    accounts.update(Registration.objects.filter(team_id=team_id).values_list("participant_id", flat=True))
    row = Team.objects.filter(pk=team_id).values_list("leader_id", "order__payer_id").first()
    if row is not None:
        accounts.update(pk for pk in row if pk is not None)
    return accounts


def _bound_accounts_of(team_id: int) -> list[Account]:
    ids = sorted(
        {
            *(
                TeamMembership.objects.filter(
                    team_id=team_id, state__in=teams.LIVE_SLOT_STATES, account_id__isnull=False
                ).values_list("account_id", flat=True)
            ),
            Team.objects.get(pk=team_id).leader_id,
        }
    )
    return list(Account.objects.filter(pk__in=ids).order_by("id"))


def _notify_team_change(*, team: Team, accounts: list[Account], correlation_id: uuid.UUID) -> None:
    for account in accounts:
        if account.state != AccountState.ACTIVE:
            continue
        queue_email(
            Template.TEAM_CHANGED_BY_ADMIN,
            account=account,
            trigger="team_changed_by_admin",
            correlation_id=correlation_id,
            purpose=team.ref,
        )


def cancel_team_locked(
    *,
    team: Team,
    session: engine.Session,
    admin: Account,
    event: RegisterableEvent,
    order: RegistrationOrder,
    reason: str,
    instant: datetime,
    correlation_id: uuid.UUID,
    cause: str,
    source_address: str | None = None,
) -> tuple[Any, bool]:
    """Cancel every live registration of `team` (`PENDING_TEAM_CONFIRMATION`, `CONFIRMED`, `CHECKED_IN`),
    return the anchor place once, and expire all remaining slots `TEAM_CANCELLED` (`RL-12`, `FR-REG-36 (7)`).
    """
    rows = list(
        Registration.objects.filter(team_id=team.pk, state__in=cancellation.CANCELLABLE)
        .select_related("event")
        .order_by("id")
    )
    first_reversal = None
    place_returned = False
    reversed_coins = 0
    for row in rows:
        is_anchor = row.capacity_reservation_id is not None
        done = cancellation.cancel_locked(
            row=row,
            session=session,
            admin=admin,
            reason=reason,
            correlation_id=correlation_id,
            cause=cause,
            release_place=is_anchor,
            source_address=source_address,
        )
        if first_reversal is None and done.reversal is not None:
            first_reversal = done.reversal
        if done.reversal is not None:
            reversed_coins += done.reversal.recovered
        if done.place_returned:
            place_returned = True
    leader_account = session.accounts.get(team.leader_id) or Account.objects.get(pk=team.leader_id)
    team_end.end_team(
        team=team,
        order=order,
        reason=ExpireReason.TEAM_CANCELLED,
        instant=instant,
        correlation_id=correlation_id,
        leader=leader_account,
    )
    audit.record(
        AuditAction.REGISTRATION_TEAM_CANCELLED,
        actor=admin,
        correlation_id=correlation_id,
        participant=leader_account,
        target=("team", team.ref),
        event_ref=event.ref,
        reason=reason,
        source_address=source_address,
        metadata={
            "team": team.ref,
            "order": order.ref,
            "rows_cancelled": len(rows),
            "coins_reversed": reversed_coins,
            "cause": cause,
            "place_returned": place_returned,
        },
    )
    return first_reversal, place_returned


def _run_team_tx(pre: Team, actor: Account, *, event_write: bool, work) -> Any:
    for _attempt in range(ATTEMPTS):
        accounts = sorted(_team_accounts(pre.pk))
        try:
            with transaction.atomic():
                session = engine.lock(
                    participants=accounts, actor=engine.Actor.staff(actor.pk, roles={Role.ADMIN})
                )
                admin = session.actor_account
                assert admin is not None  # noqa: S101
                event = (
                    event_locks.lock_event(pre.event_id)
                    if event_write
                    else RegisterableEvent.objects.get(pk=pre.event_id)
                    if locks.lock_event_share(pre.event_id, skip_locked=False)
                    else None
                )
                assert event is not None  # noqa: S101
                locks.lock_order(pre.order_id, skip_locked=False)
                if _team_accounts(pre.pk) - set(accounts):
                    raise locks.StaleLockSet
                team = Team.objects.get(pk=pre.pk)
                order = RegistrationOrder.objects.get(pk=pre.order_id)
                return work(session=session, admin=admin, event=event, order=order, team=team)
        except locks.StaleLockSet:
            continue
    raise _conflict("team", "The team changed while the request was running. Try again.")


def cancel_team(
    ref: str,
    data: Any,
    *,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> TeamOutcome:
    """`POST /api/admin/teams/<TM-ref>/cancel` (RL-12, FR-REG-36 (7); CANCEL_REGISTRATIONS, Admin only)."""
    reason = _reason_only(data)
    pre = Team.objects.filter(ref=ref).first()
    if pre is None:
        raise validation.not_found(NOT_FOUND)

    def _work(*, session, admin, event, order, team) -> TeamOutcome:
        from .event_cancellation import blocked_reason

        rows = list(Registration.objects.filter(team_id=team.pk).order_by("id"))
        if order.state == OrderState.AWAITING_PAYMENT.value:
            raise _conflict("team", cancellation.AWAITING_MESSAGE)
        if not any(r.state in cancellation.CANCELLABLE for r in rows):
            prior = (
                AuditLog.objects.filter(
                    action=AuditAction.REGISTRATION_TEAM_CANCELLED,
                    target_type="team",
                    target_id=team.ref,
                )
                .order_by("-created_at", "-id")
                .first()
            )
            if prior is not None:
                if prior.reason == reason:
                    return TeamOutcome(team, True, None, False)
                raise _conflict("team", "This team was already cancelled.")
            raise _conflict("team", cancellation.ENDED_MESSAGE)
        if event.state in RESULTS_BLOCKED_STATES:
            raise _conflict("team", RESULTS_BLOCKED_MESSAGE)
        if event.cancelled_at is not None and not any(
            blocked_reason(r, event) is not None for r in rows if r.state in cancellation.CANCELLABLE
        ):
            raise _conflict("team", cancellation.CASCADE_MESSAGE)
        try:
            reversal, returned = cancel_team_locked(
                team=team,
                session=session,
                admin=admin,
                event=event,
                order=order,
                reason=reason,
                instant=clock.checkout_instant(),
                correlation_id=correlation_id,
                cause=cancellation.CAUSE_DIRECT,
                source_address=source_address,
            )
        except cancellation.ReversalBlocked as pending:
            raise _conflict("team", cancellation.PENDING_MESSAGE) from pending
        except cancellation.NotCancellable as refused:
            raise _conflict("team", refused.message) from refused
        return TeamOutcome(Team.objects.get(pk=team.pk), False, reversal, returned)

    return retry_on_conflict(lambda: _run_team_tx(pre, actor, event_write=True, work=_work))


def remove_member(
    team_ref: str,
    member_ref: str,
    data: Any,
    *,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> TeamOutcome:
    """`POST /api/admin/teams/<TM-ref>/members/<IV-ref>/remove` (ED-09, RL-13, RL-15; Admin only)."""
    reason = _reason_only(data)
    pre = Team.objects.filter(ref=team_ref).first()
    if pre is None:
        raise validation.not_found(NOT_FOUND)
    if not TeamMembership.objects.filter(team_id=pre.pk, ref=member_ref).exists():
        raise validation.not_found(NOT_FOUND)

    def _work(*, session, admin, event, order, team) -> TeamOutcome:
        slot = TeamMembership.objects.get(team_id=team.pk, ref=member_ref)
        if slot.state == SlotState.REMOVED.value:
            return TeamOutcome(team, True)
        if event.cancelled_at is not None:
            raise _conflict("event", CANCELLED_EVENT_MESSAGE)
        if event.state in RESULTS_BLOCKED_STATES:
            raise _conflict("team", RESULTS_BLOCKED_MESSAGE)
        if order.state == OrderState.AWAITING_PAYMENT.value:
            raise _conflict("team", cancellation.AWAITING_MESSAGE)
        if slot.account_id is not None and slot.account_id == team.leader_id:
            raise _conflict("member", TRANSFER_FIRST_MESSAGE)
        if slot.role == TeamRole.LEADER.value or (
            slot.account_id is not None and slot.account_id == order.payer_id
        ):
            raise _conflict("member", FOUNDING_PAYER_MESSAGE)
        if slot.state not in teams.LIVE_SLOT_STATES:
            raise _conflict("member", "This membership slot is no longer active.")

        accepted_count = TeamMembership.objects.filter(
            team_id=team.pk, state=SlotState.ACCEPTED.value
        ).count()
        leader_row = teams.leader_registration(team)
        confirmed_like = leader_row.state in (
            RegistrationState.CONFIRMED.value,
            RegistrationState.CHECKED_IN.value,
        )
        if (
            slot.state == SlotState.ACCEPTED.value
            and confirmed_like
            and accepted_count - 1 < event.min_team_size
        ):
            raise _conflict("team", BELOW_MIN_MESSAGE)

        instant = clock.checkout_instant()
        reversal = None
        if slot.registration_id is not None:
            row = Registration.objects.select_related("event").get(pk=slot.registration_id)
            if row.state in cancellation.CANCELLABLE:
                try:
                    done = cancellation.cancel_locked(
                        row=row,
                        session=session,
                        admin=admin,
                        reason=reason,
                        correlation_id=correlation_id,
                        cause="MEMBER_REMOVED_BY_ADMIN",
                        release_place=False,
                        source_address=source_address,
                    )
                    reversal = done.reversal
                except cancellation.ReversalBlocked as pending:
                    raise _conflict("team", cancellation.PENDING_MESSAGE) from pending

        TeamMembership.objects.filter(pk=slot.pk).update(
            state=SlotState.REMOVED.value,
            removed_at=instant,
            removed_by_id=admin.pk,
            held_sap_id=None,
        )
        if (event.roster_lock_at is None or instant < event.roster_lock_at) and Registration.objects.filter(
            team_id=team.pk, state=RegistrationState.PENDING_TEAM_CONFIRMATION.value
        ).exists():
            readiness.refresh_held(team, event, instant=instant)
        affected_account = session.accounts.get(slot.account_id) if slot.account_id is not None else None
        recipients = _bound_accounts_of(team.pk)
        if affected_account is not None and all(a.pk != affected_account.pk for a in recipients):
            recipients.append(affected_account)
        audit.record(
            AuditAction.REGISTRATION_TEAM_MEMBER_REMOVED,
            actor=admin,
            correlation_id=correlation_id,
            participant=affected_account,
            target=("team_invitation", slot.ref),
            event_ref=event.ref,
            reason=reason,
            previous_status=slot.state,
            new_status=SlotState.REMOVED.value,
            source_address=source_address,
            metadata={"team": team.ref, "by_admin": True},
        )
        _notify_team_change(team=team, accounts=recipients, correlation_id=correlation_id)
        return TeamOutcome(Team.objects.get(pk=team.pk), False, reversal=reversal)

    return retry_on_conflict(lambda: _run_team_tx(pre, actor, event_write=False, work=_work))


def transfer_leader(
    team_ref: str,
    data: Any,
    *,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> TeamOutcome:
    """`POST /api/admin/teams/<TM-ref>/leader` (ED-09, RL-14, FR-TEAM-38; Admin only)."""
    member_ref, reason = _leader_body(data)
    pre = Team.objects.filter(ref=team_ref).first()
    if pre is None:
        raise validation.not_found(NOT_FOUND)

    def _work(*, session, admin, event, order, team) -> TeamOutcome:
        if event.cancelled_at is not None:
            raise _conflict("event", CANCELLED_EVENT_MESSAGE)
        if event.state in RESULTS_BLOCKED_STATES:
            raise _conflict("team", RESULTS_BLOCKED_MESSAGE)
        slot = TeamMembership.objects.filter(team_id=team.pk, ref=member_ref).first()
        if slot is None:
            raise validation.not_found(NOT_FOUND)
        if slot.state != SlotState.ACCEPTED.value or slot.account_id is None:
            raise _conflict("member_id", NOT_ACCEPTED_MESSAGE)
        if slot.account_id == team.leader_id:
            return TeamOutcome(team, True)
        if order.state == OrderState.AWAITING_PAYMENT.value:
            raise _conflict("team", cancellation.AWAITING_MESSAGE)
        leader_row = teams.leader_registration(team)
        if leader_row.state in (RegistrationState.VOID.value, RegistrationState.CANCELLED.value):
            raise _conflict("team", cancellation.ENDED_MESSAGE)

        instant = clock.checkout_instant()
        if team.leader_changed_at is not None and instant <= team.leader_changed_at:
            instant = team.leader_changed_at + timedelta(microseconds=1)
        old_slot = TeamMembership.objects.filter(
            team_id=team.pk, account_id=team.leader_id, state=SlotState.ACCEPTED.value
        ).first()
        Team.objects.filter(pk=team.pk).update(leader_id=slot.account_id, leader_changed_at=instant)
        new_leader = session.accounts.get(slot.account_id) or Account.objects.get(pk=slot.account_id)
        audit.record(
            AuditAction.REGISTRATION_TEAM_LEADER_TRANSFERRED,
            actor=admin,
            correlation_id=correlation_id,
            participant=new_leader,
            target=("team", team.ref),
            event_ref=event.ref,
            reason=reason,
            source_address=source_address,
            metadata={
                "team": team.ref,
                "from_member": old_slot.ref if old_slot else None,
                "to_member": slot.ref,
            },
        )
        _notify_team_change(team=team, accounts=_bound_accounts_of(team.pk), correlation_id=correlation_id)
        return TeamOutcome(Team.objects.get(pk=team.pk), False)

    return retry_on_conflict(lambda: _run_team_tx(pre, actor, event_write=False, work=_work))
