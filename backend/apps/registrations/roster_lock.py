"""Roster lock job and literal VOID at lock (slice 4.6d2; plan RL-11; ED-C19 (c), B-2, B-7; FR-TEAM-42..44).

Candidates: teams of TEAM events where `cancelled_at IS NULL` and `roster_lock_at <= statement_timestamp()`,
either still unlocked (`locked_at IS NULL`) or holding a row in `PENDING_TEAM_CONFIRMATION` (the sweep
re-sweeps any team left pending after its first pass). Each unit runs in its own transaction with
`SKIP LOCKED` at every lock (G1/G3 -> G8 -> G12):

* every INVITED slot -> EXPIRED `ROSTER_LOCK`, held SAP key purged (ED-07);
* a team with waiting rows that is complete (every readiness rule but the lock holds on the frozen roster) is
  CONFIRMED with its QR tokens and ED-C26 coins (owner decision 7, ED-C20);
* otherwise, if any live row is PENDING_TEAM_CONFIRMATION (ED-C19 (c) VOID):
  - reverse any kept reward (`B-7` / `ED-37`) via `corrections.reverse_linked(authority=Authority.system())`,
    failing closed (`ReversalPending` rolls back the team unit and records it blocked);
  - transition waiting rows to VOID `ROSTER_LOCK`, clear `held_reason`/`held_at`, stamp
    `qr_invalidated_at` when a token exists;
  - return the event place once if the anchor row's reservation is CONVERTED (`capacity.release`);
  - expire ACCEPTED and LEADER slots `ROSTER_LOCK` (`team_end.end_team`);
  - audit `registration.voided` per row and queue `registration_voided` email for the leader and every bound
    member;
* if the team is CONFIRMED: leave rows untouched (frozen);
* PENDING_PAYMENT rows (unpaid orders) are untouched here (`H-b` voids them at post-lock capture);
* set `Team.locked_at` once and audit `registration.team_locked`.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from django.db import connection, transaction

from apps.accounts.models import Account, AccountState
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.events.models import ParticipationMode, RegisterableEvent
from apps.ledger import corrections, engine
from apps.ledger.models import Balance
from apps.ledger.types import RequestState
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from . import capacity, clock, locks, readiness, reversals, team_end
from .models import CapacityReservation, Registration, RegistrationOrder, Team, TeamMembership
from .types import (
    ExpireReason,
    HeldReason,
    OrderState,
    RegistrationState,
    ReservationState,
    SlotState,
    VoidReason,
)

logger = logging.getLogger(__name__)

LIMIT = 200
EVENTS_PER_RUN = 50
VOID_REVERSAL_REASON = "Team registration voided at roster lock."
WAIT_STATES = (RegistrationState.PENDING_PAYMENT.value, RegistrationState.PENDING_TEAM_CONFIRMATION.value)


def after_team_locked() -> None:
    """After `roster_lock` acquires its locks and re-reads. A no-op; race tests replace it (R9/R10)."""


def void_request_key(registration_ref: str) -> str:
    return f"roster-lock-{registration_ref}"


def pending_reversal_ref(registration: Registration) -> str | None:
    if not registration.base_coins_awarded:
        return None
    entry = reversals.reward_entry(registration)
    if entry is None:
        return None
    from apps.ledger.models import ReversalRequest

    waiting = ReversalRequest.objects.filter(
        target_entry_id=entry.pk, state=RequestState.PENDING_APPROVAL.value
    ).first()
    return None if waiting is None else waiting.ref


def _all_accounts_for_team(team_id: int) -> set[int]:
    accounts = set(
        TeamMembership.objects.filter(team_id=team_id, account_id__isnull=False).values_list(
            "account_id", flat=True
        )
    )
    leader_id = Team.objects.filter(pk=team_id).values_list("leader_id", flat=True).first()
    if leader_id is not None:
        accounts.add(leader_id)
    order_payer = Team.objects.filter(pk=team_id).values_list("order__payer_id", flat=True).first()
    if order_payer is not None:
        accounts.add(order_payer)
    return accounts


def _lock_ledger_for_system(accounts: list[int]) -> engine.Session | None:
    """Non-blocking G1 + G3 ledger session for SYSTEM; waits once only if an account lacks a balance row."""
    if not accounts:
        return engine.lock(participants=[], actor=engine.Actor.system())
    existing = set(
        Balance.objects.filter(participant_id__in=accounts).values_list("participant_id", flat=True)
    )
    modes = {pid: (locks.KEY_SHARE if pid in existing else "FOR UPDATE") for pid in accounts}
    if not locks.lock_account_modes(modes, skip_locked=True):
        return None
    held = tuple(sorted(accounts))
    session = engine.lock(
        participants=accounts,
        actor=engine.Actor.system(),
        skip_locked=True,
        held_for_update=held,
    )
    if session is not None:
        return session
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM ledger_balance WHERE participant_id = ANY(%s)",
            [accounts],
        )
        total = cursor.fetchone()[0]
        cursor.execute(
            "SELECT count(*) FROM (SELECT 1 FROM ledger_balance WHERE participant_id = ANY(%s) "
            "FOR NO KEY UPDATE SKIP LOCKED) locked",
            [accounts],
        )
        lockable = cursor.fetchone()[0]
    if lockable < total:  # an existing balance row is held elsewhere
        return None
    # Still re-check accounts that have no committed balance row (`FOR UPDATE SKIP LOCKED`) so we never
    # block on an uncommitted INSERT INTO ledger_balance from a concurrent capture.
    missing_now = set(accounts) - set(
        Balance.objects.filter(participant_id__in=accounts).values_list("participant_id", flat=True)
    )
    if missing_now and not locks.lock_account_modes(
        {pid: "FOR UPDATE" for pid in sorted(missing_now)}, skip_locked=True
    ):
        return None
    return engine.lock(
        participants=accounts,
        actor=engine.Actor.system(),
        skip_locked=False,
        held_for_update=held,
    )


def void_team_locked(
    *,
    team: Team,
    event: RegisterableEvent,
    order: RegistrationOrder,
    session: engine.Session,
    instant: datetime,
    held_reason: HeldReason | str | None,
    audit_actor: Any,
    correlation_id: uuid.UUID,
    include_pending_payment: bool = False,
) -> dict[str, int | str | None]:
    """Void every waiting registration of `team` with `ROSTER_LOCK` (ED-C19 (c), B-2/H-b, B-7).

    Caller holds G1/G3 (all team accounts locked in `session`), G8 (`FOR NO KEY UPDATE`), and G12 (order).
    """
    states = WAIT_STATES if include_pending_payment else (RegistrationState.PENDING_TEAM_CONFIRMATION.value,)
    rows = list(Registration.objects.filter(team_id=team.pk, state__in=states).order_by("id"))
    reason_label = (
        held_reason.value
        if isinstance(held_reason, HeldReason)
        else (
            held_reason
            or next((r.held_reason for r in rows if r.held_reason), HeldReason.ROSTER_LOCKED.value)
        )
    )
    voided_rows = 0
    for row in rows:
        if row.base_coins_awarded:
            entry = reversals.reward_entry(row)
            if entry is None:
                raise RuntimeError(f"pending registration {row.ref} carries coins with no reward entry")
            corrections.reverse_linked(
                session=session,
                target_entry_id=entry.pk,
                authority=corrections.Authority.system(),
                reason=VOID_REVERSAL_REASON,
                request_key=void_request_key(row.ref),
                correlation_id=correlation_id,
            )
        changed = Registration.objects.filter(pk=row.pk, state=row.state).update(
            state=RegistrationState.VOID.value,
            held_reason=None,
            held_at=None,
            voided_at=instant,
            void_reason=VoidReason.ROSTER_LOCK.value,
            qr_invalidated_at=instant if row.qr_token else None,
            updated_at=instant,
        )
        if changed != 1:
            raise RuntimeError(f"registration {row.ref} changed under its order lock")
        voided_rows += 1
        place_returned = (
            row.capacity_reservation_id is not None
            and CapacityReservation.objects.filter(
                pk=row.capacity_reservation_id, state=ReservationState.CONVERTED.value
            ).exists()
        )
        if place_returned:
            capacity.release(event_id=event.pk)
        participant = session.accounts.get(row.participant_id) or Account.objects.get(pk=row.participant_id)
        audit.record(
            AuditAction.REGISTRATION_VOIDED,
            actor=audit_actor,
            correlation_id=correlation_id,
            participant=participant,
            target=("registration", row.ref),
            event_ref=event.ref,
            reason=VOID_REVERSAL_REASON,
            previous_status=row.state,
            new_status=RegistrationState.VOID.value,
            metadata={
                "order": order.ref,
                "team": team.ref,
                "void_reason": VoidReason.ROSTER_LOCK.value,
                "held_reason": reason_label,
                "place_returned": place_returned,
            },
        )
        if participant.state == AccountState.ACTIVE:
            queue_email(
                Template.REGISTRATION_VOIDED,
                account=participant,
                trigger="registration_voided",
                correlation_id=correlation_id,
                purpose=row.ref,
            )
    purged_keys = TeamMembership.objects.filter(
        team_id=team.pk, held_sap_id__isnull=False, state=SlotState.INVITED.value
    ).count()
    expired_slots = team_end.end_team(
        team=team,
        order=order,
        reason=ExpireReason.ROSTER_LOCK,
        instant=instant,
        correlation_id=correlation_id,
        leader=session.accounts.get(team.leader_id) or Account.objects.get(pk=team.leader_id),
    )
    if team.locked_at is None:
        Team.objects.filter(pk=team.pk, locked_at__isnull=True).update(locked_at=instant)
    return {
        "voided_rows": voided_rows,
        "expired_slots": expired_slots,
        "purged_keys": purged_keys,
        "held_reason": reason_label,
    }


def _expire_invited_slots(*, team: Team, instant: datetime) -> tuple[int, int]:
    invited = TeamMembership.objects.filter(team_id=team.pk, state=SlotState.INVITED.value)
    purged = invited.filter(held_sap_id__isnull=False).count()
    expired = invited.update(
        state=SlotState.EXPIRED.value,
        expired_at=instant,
        expire_reason=ExpireReason.ROSTER_LOCK.value,
        held_sap_id=None,
    )
    return expired, purged


def _lock_team_unit(team_id: int, correlation_id: uuid.UUID) -> dict[str, Any]:
    """One team in its own transaction (`SKIP LOCKED` everywhere)."""
    accounts_plain = sorted(_all_accounts_for_team(team_id))
    if not accounts_plain:
        return {"status": "skipped"}
    with transaction.atomic():
        session = _lock_ledger_for_system(accounts_plain)
        if session is None:
            transaction.set_rollback(True)
            return {"status": "skipped"}
        team = Team.objects.filter(pk=team_id).first()
        if team is None:
            transaction.set_rollback(True)
            return {"status": "skipped"}
        if not locks.lock_event_skip_locked(team.event_id):
            transaction.set_rollback(True)
            return {"status": "skipped"}
        locks.after_events_locked()
        if not locks.lock_order(team.order_id, skip_locked=True):
            transaction.set_rollback(True)
            return {"status": "skipped"}
        locks.after_order_locked()
        after_team_locked()

        # Re-read under G8 and G12; skip if accounts changed (R-g) or Admin moved lock / cancelled event.
        if _all_accounts_for_team(team_id) - set(accounts_plain):
            transaction.set_rollback(True)
            return {"status": "skipped"}
        team = Team.objects.get(pk=team_id)
        event = RegisterableEvent.objects.get(pk=team.event_id)
        order = RegistrationOrder.objects.get(pk=team.order_id)
        instant = clock.checkout_instant()
        if (
            event.cancelled_at is not None
            or event.participation_mode != ParticipationMode.TEAM
            or event.roster_lock_at is None
            or instant < event.roster_lock_at
        ):
            transaction.set_rollback(True)
            return {"status": "skipped"}

        has_pending = Registration.objects.filter(
            team_id=team.pk, state=RegistrationState.PENDING_TEAM_CONFIRMATION.value
        ).exists()
        if team.locked_at is not None and not has_pending:
            transaction.set_rollback(True)
            return {"status": "skipped"}

        held_reason: str | None = None
        confirmed_rows = 0
        if has_pending and order.state == OrderState.PAID.value:
            try:
                confirmed_rows = _confirm_if_complete(team, event, order, session, instant, correlation_id)
            except readiness.Busy:
                transaction.set_rollback(True)
                return {"status": "skipped"}
        if has_pending and not confirmed_rows:
            try:
                counts = void_team_locked(
                    team=team,
                    event=event,
                    order=order,
                    session=session,
                    instant=instant,
                    held_reason=None,
                    audit_actor=audit.SYSTEM,
                    correlation_id=correlation_id,
                )
            except corrections.ReversalPending as pending:
                logger.error(
                    "Roster lock blocked for team %s by pending reversal %s.",
                    team.ref,
                    pending.request_ref,
                )
                transaction.set_rollback(True)
                return {"status": "blocked"}
            voided_teams = 1
            voided_rows = counts["voided_rows"]
            expired_slots = counts["expired_slots"]
            purged_keys = counts["purged_keys"]
            held_reason = str(counts["held_reason"])
        else:
            expired_slots, purged_keys = _expire_invited_slots(team=team, instant=instant)
            voided_teams = 0
            voided_rows = 0
            if team.locked_at is None:
                Team.objects.filter(pk=team.pk, locked_at__isnull=True).update(locked_at=instant)

        leader_account = session.accounts.get(team.leader_id) or Account.objects.get(pk=team.leader_id)
        audit.record(
            AuditAction.REGISTRATION_TEAM_LOCKED,
            actor=audit.SYSTEM,
            correlation_id=correlation_id,
            participant=leader_account,
            target=("team", team.ref),
            event_ref=event.ref,
            metadata={
                "team": team.ref,
                "order": order.ref,
                "expired_slots": expired_slots,
                "voided_rows": voided_rows,
                "purged_keys": purged_keys,
                "held_reason": held_reason,
            },
        )
        return {
            "status": "locked",
            "confirmed_teams": 1 if confirmed_rows else 0,
            "voided_teams": voided_teams,
            "voided_rows": voided_rows,
            "expired_slots": expired_slots,
            "purged_keys": purged_keys,
        }


def _confirm_if_complete(team, event, order, session, instant, correlation_id) -> int:
    """Owner decision 7 (ED-C20): the roster is frozen at lock, so a team that passes every other readiness
    rule was complete then and the system had only not finished. Returns the rows confirmed, 0 when it is not
    complete (the caller voids). Raises `readiness.Busy`."""
    from . import confirmation  # deferred: `confirmation` imports this module

    reason = readiness.evaluate(
        team=team,
        event=event,
        order=order,
        instant=instant,
        session_accounts=session.participants,
        skip_locked=True,
        bypass_roster_lock=True,
    )
    if reason is not None:
        return 0
    confirmed = confirmation.confirm_team_locked(
        team=team,
        event=event,
        session=session,
        instant=instant,
        cause="ROSTER_LOCK",
        audit_actor=audit.SYSTEM,
        correlation_id=correlation_id,
        base={"order": order.ref, "payment": None},
    )
    if team.locked_at is None:
        Team.objects.filter(pk=team.pk, locked_at__isnull=True).update(locked_at=instant)
    return confirmed


def candidate_event_ids(limit: int = EVENTS_PER_RUN) -> list[int]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM events_registerableevent "
            "WHERE participation_mode = 'TEAM' AND cancelled_at IS NULL "
            "  AND roster_lock_at IS NOT NULL AND roster_lock_at <= statement_timestamp() "
            "ORDER BY roster_lock_at, id LIMIT %s",
            [limit],
        )
        return [row[0] for row in cursor.fetchall()]


def candidate_team_ids(event_ids: list[int], limit: int = LIMIT) -> list[int]:
    if not event_ids:
        return []
    unlocked = set(
        Team.objects.filter(event_id__in=event_ids, locked_at__isnull=True).values_list("pk", flat=True)
    )
    still_pending = set(
        Registration.objects.filter(
            event_id__in=event_ids,
            team_id__isnull=False,
            state=RegistrationState.PENDING_TEAM_CONFIRMATION.value,
        ).values_list("team_id", flat=True)
    )
    return sorted(unlocked | still_pending)[:limit]


def run(limit: int = LIMIT) -> dict[str, int]:
    """One roster-lock sweep (ED-C19 VOID; ED-C20 confirm when complete; B-7 kept-reward reversal)."""
    event_ids = candidate_event_ids()
    tally = {
        "locked": 0,
        "confirmed_teams": 0,
        "voided_teams": 0,
        "voided_rows": 0,
        "expired_slots": 0,
        "purged_keys": 0,
        "skipped": 0,
        "blocked": 0,
        "errors": 0,
    }
    for team_id in candidate_team_ids(event_ids, limit=limit):
        try:
            outcome = retry_on_conflict(lambda tid=team_id: _lock_team_unit(tid, uuid.uuid4()))
        except Exception:
            ref = Team.objects.filter(pk=team_id).values_list("ref", flat=True).first() or str(team_id)
            logger.exception("Roster lock failed for team %s.", ref)
            tally["errors"] += 1
            continue
        status = outcome["status"]
        if status == "locked":
            tally["locked"] += 1
            tally["confirmed_teams"] += outcome["confirmed_teams"]
            tally["voided_teams"] += outcome["voided_teams"]
            tally["voided_rows"] += outcome["voided_rows"]
            tally["expired_slots"] += outcome["expired_slots"]
            tally["purged_keys"] += outcome["purged_keys"]
        else:
            tally[status] += 1
    return tally
