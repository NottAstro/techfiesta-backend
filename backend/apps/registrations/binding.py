"""Binding held slots (4.6c1 TM-17, ED-07, B-4; FR-TEAM-24; plan section 5.8).

A held slot waits for a SAP ID that no ACTIVE account owns yet. It is bound, never accepted:

* INSIDE the activation transaction (`accounts.hooks`, called by `verify_signup_otp` after the account is
  ACTIVE) and inside `confirm_change` when an ACTIVE account acquires the SAP ID by a confirmed change
  (B-4: the
  same event for that key, with the same OTP-verified owner);
* by `sweep`, the backstop for any slot a race left behind (`registrations_verify` reports one too).

Binding sets `account_id`, clears the key and stamps `bound_at`; the state stays INVITED. The caller of the
hook holds the account `FOR UPDATE`, so each team's order is locked next, ascending (G12 after G1; R3 of
4.3 section 10.2): the order's other lock holders never wait on this account (R-f), so there is no cycle. A
hook fault fails the activation closed. The sweep takes everything `SKIP LOCKED` and never waits.

Nothing here records a SAP ID: the audit row names the invitation, the team and the cause.
"""

from __future__ import annotations

import logging
import uuid

from django.db import connection, transaction

from apps.accounts import hooks
from apps.accounts.models import Account, AccountState, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction

from . import clock, emails, locks, readiness
from .models import Team, TeamMembership
from .types import SlotState

logger = logging.getLogger(__name__)

SWEEP_BATCH = 200
SWEEP = "SWEEP"


def on_sap_acquired(*, account: Account, correlation_id: uuid.UUID, cause: str) -> None:
    """The `accounts.hooks` function: bind every held slot of the account's SAP ID (fail closed)."""
    bind_for_account(account=account, correlation_id=correlation_id, cause=cause, skip_locked=False)


def register() -> None:
    hooks.register_on_sap_acquired(on_sap_acquired)


def bind_for_account(
    *, account: Account, correlation_id: uuid.UUID, cause: str, skip_locked: bool = False
) -> int:
    """Bind the held INVITED slots naming `account.sap_id`. The caller holds the account (`FOR UPDATE`, or
    `FOR KEY SHARE` for the sweep); returns how many slots were bound."""
    if not account.sap_id or account.role != Role.PARTICIPANT or account.state != AccountState.ACTIVE:
        return 0
    planned = list(
        TeamMembership.objects.filter(state=SlotState.INVITED.value, held_sap_id=account.sap_id)
        .order_by("order_id", "id")
        .values_list("pk", "order_id")
    )
    bound = 0
    for order_id in sorted({order for _, order in planned}):
        if not locks.lock_order(order_id, skip_locked=skip_locked):
            continue  # busy: the sweep binds it on a later run
        locks.after_order_locked()
        # Re-read under the order lock: a leader may have removed the slot, or it may be bound already.
        for slot in TeamMembership.objects.filter(
            order_id=order_id,
            state=SlotState.INVITED.value,
            held_sap_id=account.sap_id,
        ).order_by("id"):
            did_bind = _bind_locked(slot, account, correlation_id=correlation_id, cause=cause)
            if did_bind:
                emails.queue_team_invited(account, slot, correlation_id=correlation_id)
            bound += did_bind
    return bound


def _bind_locked(slot: TeamMembership, account: Account, *, correlation_id: uuid.UUID, cause: str) -> int:
    team = Team.objects.select_related("event").get(pk=slot.team_id)
    instant = clock.checkout_instant()
    if TeamMembership.objects.filter(
        team_id=team.pk, account_id=account.pk, state__in=(SlotState.INVITED.value, SlotState.ACCEPTED.value)
    ).exists():
        # The same person is already on this team (for example invited by Unique User ID as well): the
        # held duplicate is removed by the leader's own authority, with its key purged.
        TeamMembership.objects.filter(pk=slot.pk).update(
            state=SlotState.REMOVED.value, removed_at=instant, removed_by_id=team.leader_id, held_sap_id=None
        )
        readiness.refresh_held(team, team.event, instant=instant)
        # `removed_by` is the leader because the schema needs a person; no person acted, so the audit says so.
        _audit(
            slot,
            team,
            account,
            correlation_id,
            cause,
            extra={"duplicate": True, "removed_by_system": True},
            new_status=SlotState.REMOVED.value,
        )
        return 0
    TeamMembership.objects.filter(pk=slot.pk).update(
        account_id=account.pk, held_sap_id=None, bound_at=instant
    )
    _audit(slot, team, account, correlation_id, cause)
    return 1


def _audit(
    slot, team, account, correlation_id, cause, extra=None, new_status=SlotState.INVITED.value
) -> None:
    audit.record(
        AuditAction.REGISTRATION_INVITATION_BOUND,
        actor=account,
        correlation_id=correlation_id,
        participant=account,
        target=("team_invitation", slot.ref),
        event_ref=team.event.ref,
        previous_status=SlotState.INVITED.value,
        new_status=new_status,
        metadata={"team": team.ref, "cause": cause, **(extra or {})},
    )


def sweep_candidates(limit: int = SWEEP_BATCH) -> list[tuple[int, int]]:
    """(account id, slot id) for INVITED held slots whose SAP ID now belongs to an ACTIVE participant."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT a.id, m.id FROM registrations_teammembership m "
            "JOIN accounts_account a ON a.sap_id = m.held_sap_id "
            "WHERE m.state = 'INVITED' AND a.state = 'ACTIVE' AND a.role = 'PARTICIPANT' "
            "ORDER BY m.id LIMIT %s",
            [limit],
        )
        return [(row[0], row[1]) for row in cursor.fetchall()]


def sweep(limit: int = SWEEP_BATCH) -> dict[str, int]:
    """The backstop (TM-17): bind what a race left. One transaction per account, `SKIP LOCKED` throughout; an
    error on one is logged by its slot count and the run goes on (the 4.15a pattern)."""
    bound = skipped = errors = 0
    for account_id in sorted({account for account, _ in sweep_candidates(limit)}):
        try:
            with transaction.atomic():
                got = locks.lock_accounts({account_id}, skip_locked=True)
                if not got:
                    skipped += 1
                    continue
                account = Account.objects.get(pk=account_id)
                bound += bind_for_account(
                    account=account, correlation_id=uuid.uuid4(), cause=SWEEP, skip_locked=True
                )
        except Exception:
            logger.exception(
                "Binding the held slots of account #%s failed; the next run tries again.", account_id
            )
            errors += 1
    return {"bound": bound, "skipped": skipped, "errors": errors}
