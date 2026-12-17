"""What keeps a team from confirming (TM-13; ED-C19 (c)).

`evaluate` is the one evaluator, used under the locks by confirmation (payment, the last acceptance, the job).
A team is READY (None) when all hold, and otherwise the FIRST that does not, in the order of `PRECEDENCE`, is
its `held_reason`: the instant is before the roster lock; the event is open (not cancelled, not past LIVE); no
slot is INVITED; `min <= leader + accepted <= max`; every recipient (the leader and the accepted
members) is an
ACTIVE account, eligible for the event (their confirmed prerequisites held `FOR SHARE`, ED-20) and in the
ledger session that will post their share. `cheap_reason` is the lock-free part every roster operation uses so
that pending rows always say why they wait; `refresh_held` rewrites it and returns None when the team is
ready.
SLOT_OPEN no longer exists: under ED-C19 (c) a ready team confirms at payment.

After the roster lock the team must also have been complete AT the lock (`reason_at_lock`; owner decisions 7
and 8 cover only such teams), so nothing that changes afterwards can complete it.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from typing import Any

from apps.accounts.models import Account, AccountState
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.events.models import EventConfigVersion, RegisterableEvent

from .models import Registration, Team, TeamMembership
from .types import CONFIRMED_STATES, ExpireReason, HeldReason, RegistrationState, SlotState

PENDING = RegistrationState.PENDING_TEAM_CONFIRMATION.value
PRECEDENCE = (
    "ROSTER_LOCKED",
    "EVENT_CLOSED",
    "OUTSTANDING_INVITATIONS",
    "TEAM_SIZE",
    "ACCOUNT_NOT_ACTIVE",
    "INELIGIBLE",
    "LOCK_SET_STALE",
)  # TM-13 (+ review M-4): the first that fails is the held reason

MESSAGES = {
    HeldReason.OUTSTANDING_INVITATIONS: "Waiting for an invited member to accept.",
    HeldReason.TEAM_SIZE: "The team is outside the event's team size.",
    HeldReason.ACCOUNT_NOT_ACTIVE: "A member's account is not active.",
}


def blocking(team: Team, event: RegisterableEvent) -> list[dict[str, Any]]:
    """Every cheap reason with its member (the leader's read, TM-13 `blocking`): refs and codes only."""
    slots = list(TeamMembership.objects.filter(team_id=team.pk).order_by("id"))
    found: list[dict[str, Any]] = []
    for slot in slots:
        if slot.state == SlotState.INVITED.value:
            found.append(_item(slot, HeldReason.OUTSTANDING_INVITATIONS))
    accepted = [s for s in slots if s.state == SlotState.ACCEPTED.value]
    if not event.min_team_size <= len(accepted) <= event.max_team_size:
        found.append(
            {
                "member_id": None,
                "code": HeldReason.TEAM_SIZE.value,
                "field": None,
                "message": MESSAGES[HeldReason.TEAM_SIZE],
            }
        )
    inactive = set(
        Account.objects.filter(pk__in=[s.account_id for s in accepted])
        .exclude(state=AccountState.ACTIVE)
        .values_list("pk", flat=True)
    )
    for slot in accepted:
        if slot.account_id in inactive:
            found.append(_item(slot, HeldReason.ACCOUNT_NOT_ACTIVE))
    return found


def _item(slot: TeamMembership, reason: HeldReason) -> dict[str, Any]:
    return {"member_id": slot.ref, "code": reason.value, "field": None, "message": MESSAGES[reason]}


def cheap_reason(team: Team, event: RegisterableEvent) -> HeldReason | None:
    """The first applicable cheap reason, or None when none applies."""
    slots = list(
        TeamMembership.objects.filter(team_id=team.pk).values_list(
            "state", "account_id", "expire_reason", "responded_at"
        )
    )
    if any(
        state == SlotState.INVITED.value
        # an invitation the roster lock expired unanswered was outstanding at lock (owner decisions 7, 8)
        or (expired == ExpireReason.ROSTER_LOCK.value and responded is None)
        for state, _, expired, responded in slots
    ):
        return HeldReason.OUTSTANDING_INVITATIONS
    accepted = [account for state, account, _, _ in slots if state == SlotState.ACCEPTED.value]
    if not event.min_team_size <= len(accepted) <= event.max_team_size:
        return HeldReason.TEAM_SIZE
    if Account.objects.filter(pk__in=accepted).exclude(state=AccountState.ACTIVE).exists():
        return HeldReason.ACCOUNT_NOT_ACTIVE
    return None


def lock_instant(event: RegisterableEvent) -> datetime:
    """When the roster froze: `roster_lock_at`, or, when an Admin set that time in the past, the edit that set
    it (the roster was open until then)."""
    froze = event.roster_lock_at
    set_at = None
    versions = EventConfigVersion.objects.filter(event_id=event.pk).order_by("-version")
    for created_at, snapshot in versions.values_list("created_at", "snapshot"):
        value = snapshot.get("roster_lock_at")
        if value is None or datetime.fromisoformat(value) != froze:
            break
        set_at = created_at
    return froze if set_at is None else max(froze, set_at)


def reason_at_lock(team: Team, event: RegisterableEvent) -> HeldReason | None:
    """Why the team was not complete when the roster froze, or None when it was. Read from what outlasts later
    changes: each slot's set-once timestamps (slots are never deleted), the event's configuration versions
    (the team size limits then in force) and the audit trail of suspensions. `>= at` is after the lock (N-7).
    Eligibility values have no history, so eligibility is only judged as it is now (`evaluate`)."""
    at = lock_instant(event)
    accepted: list[int] = []
    slots = TeamMembership.objects.filter(team_id=team.pk, invited_at__lt=at)
    for account_id, state, responded, removed, expired in slots.values_list(
        "account_id", "state", "responded_at", "removed_at", "expired_at"
    ):
        if (removed is not None and removed < at) or (expired is not None and expired < at):
            continue  # the slot had already ended
        if responded is None or responded >= at:
            return HeldReason.OUTSTANDING_INVITATIONS
        if state != SlotState.DECLINED.value:
            accepted.append(account_id)
    then = (
        EventConfigVersion.objects.filter(event_id=event.pk, created_at__lte=at)
        .order_by("-version")
        .values_list("snapshot", flat=True)
        .first()
    ) or {"min_team_size": event.min_team_size, "max_team_size": event.max_team_size}
    if not then["min_team_size"] <= len(accepted) <= then["max_team_size"]:
        return HeldReason.TEAM_SIZE
    if _suspended_at(accepted, at):
        return HeldReason.ACCOUNT_NOT_ACTIVE
    return None


def _suspended_at(account_ids: list[int], at: datetime) -> bool:
    """Whether any of the accounts was suspended at `at`: its last suspension or reinstatement before then."""
    changes = (
        AuditLog.objects.filter(
            target_type="account",
            target_id__in=[str(pk) for pk in account_ids],
            action__in=(AuditAction.ACCOUNT_SUSPENDED, AuditAction.ACCOUNT_REINSTATED),
            created_at__lt=at,
        )
        .order_by("created_at", "id")
        .values_list("target_id", "action")
    )
    return AuditAction.ACCOUNT_SUSPENDED in dict(changes).values()


class Busy(Exception):  # noqa: N818  (a control-flow signal: the job skips what it cannot lock)
    """A lock the job takes `SKIP LOCKED` was busy."""


def evaluate(
    *,
    team: Team,
    event: RegisterableEvent,
    order,
    instant: datetime,
    session_accounts: Collection[int] | None,
    skip_locked: bool = False,
    bypass_roster_lock: bool = False,
) -> HeldReason | None:
    """The full readiness of `team` (see the module text). The caller holds G1/G3, G8 and the order; the
    recipients' confirmed prerequisites are locked `FOR SHARE` here (ED-20). A business condition is a reason,
    never an exception (the webhook path repeats an exception on every gateway retry); `Busy` only for the
    job's `skip_locked`."""
    from apps.events.models import EventState

    from . import judge, locks

    if not bypass_roster_lock and event.roster_lock_at is not None and instant >= event.roster_lock_at:
        return HeldReason.ROSTER_LOCKED
    if getattr(event, "cancelled_at", None) is not None or event.archived_at is not None:
        return HeldReason.EVENT_CLOSED
    if event.state not in (EventState.REGISTRATION_OPEN, EventState.REGISTRATION_CLOSED, EventState.LIVE):
        return HeldReason.EVENT_CLOSED
    if event.roster_lock_at is not None and instant >= event.roster_lock_at:
        reason = reason_at_lock(team, event)
        if reason is not None:
            return reason
    reason = cheap_reason(team, event)
    if reason is not None:
        return reason
    accepted = list(
        TeamMembership.objects.filter(team_id=team.pk, state=SlotState.ACCEPTED.value)
        .order_by("account_id")
        .values_list("account_id", flat=True)
    )
    prerequisites = judge.prerequisite_ids(event)
    if prerequisites:
        rows = list(
            Registration.objects.filter(
                participant_id__in=accepted, event_id__in=prerequisites, state__in=CONFIRMED_STATES
            )
            .order_by("id")
            .values_list("id", flat=True)
        )
        if skip_locked:
            for pk in rows:
                if not locks.lock_registration_share_skip(pk):
                    raise Busy
        else:
            locks.lock_registrations_share(rows)
    for account in Account.objects.filter(pk__in=accepted).order_by("pk"):
        if judge.eligibility_problem(account, event) is not None:
            return HeldReason.INELIGIBLE
    if session_accounts is not None and not set(accepted) <= set(session_accounts):
        return HeldReason.LOCK_SET_STALE
    return None


def refresh_held(team: Team, event: RegisterableEvent, *, instant: datetime) -> HeldReason | None:
    """Rewrite `held_reason` on the team's PENDING_TEAM_CONFIRMATION rows to the applicable cheap reason.
    Returns that reason, or None when the team is ready. A READY team whose order is PAID is not
    confirmed here
    (a decline, a withdrawn invitation or a removal holds no ledger session): its waiting rows are stamped
    LOCK_SET_STALE, which the 60 s job `reevaluate_held` finishes under a ledger session (ED-C19 (c), TM-13:
    a ready team confirms; review M-2). The caller holds the order lock."""
    reason = cheap_reason(team, event)
    if reason is None:
        from .models import RegistrationOrder

        if RegistrationOrder.objects.filter(pk=team.order_id, state="PAID").exists():
            Registration.objects.filter(team_id=team.pk, state=PENDING).exclude(
                held_reason=HeldReason.LOCK_SET_STALE.value
            ).update(held_reason=HeldReason.LOCK_SET_STALE.value, held_at=instant, updated_at=instant)
        return None
    Registration.objects.filter(team_id=team.pk, state=PENDING).exclude(held_reason=reason.value).update(
        held_reason=reason.value, held_at=instant, updated_at=instant
    )
    return reason
