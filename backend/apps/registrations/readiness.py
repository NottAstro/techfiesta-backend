"""What keeps a team from confirming, in the part 4.6c1 CP-2 needs (TM-13; ED-C19 (c)).

CP-3 adds the full evaluator (`evaluate`: the order is PAID, every recipient ACTIVE and eligible, the instant
before the roster lock, the event open, the recipients in the ledger session) and the confirmation
itself. This
module holds the cheap, lock-free part that every roster operation needs, so that the pending rows of a team
always say why they wait (`held_reason`):

    OUTSTANDING_INVITATIONS -> TEAM_SIZE -> ACCOUNT_NOT_ACTIVE      (the plan's precedence, TM-13)

SLOT_OPEN no longer exists: under ED-C19 (c) a ready team confirms at payment, and a team that drops below its
minimum returns to PENDING_TEAM_CONFIRMATION with TEAM_SIZE. `refresh_held` only rewrites a reason that
applies; a pending team with none is ready, and CP-3's confirmation takes it from there.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from apps.accounts.models import Account, AccountState
from apps.events.models import RegisterableEvent

from .models import Registration, Team, TeamMembership
from .types import HeldReason, RegistrationState, SlotState

PENDING = RegistrationState.PENDING_TEAM_CONFIRMATION.value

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
    slots = list(TeamMembership.objects.filter(team_id=team.pk).values_list("state", "account_id"))
    if any(state == SlotState.INVITED.value for state, _ in slots):
        return HeldReason.OUTSTANDING_INVITATIONS
    accepted = [account for state, account in slots if state == SlotState.ACCEPTED.value]
    if not event.min_team_size <= len(accepted) <= event.max_team_size:
        return HeldReason.TEAM_SIZE
    if Account.objects.filter(pk__in=accepted).exclude(state=AccountState.ACTIVE).exists():
        return HeldReason.ACCOUNT_NOT_ACTIVE
    return None


def refresh_held(team: Team, event: RegisterableEvent, *, instant: datetime) -> HeldReason | None:
    """Rewrite `held_reason` on the team's PENDING_TEAM_CONFIRMATION rows to the applicable cheap reason.
    Returns that reason, or None when the team is ready (the rows are then left as they are for CP-3's
    confirmation). The caller holds the order lock."""
    reason = cheap_reason(team, event)
    if reason is None:
        return None
    Registration.objects.filter(team_id=team.pk, state=PENDING).exclude(held_reason=reason.value).update(
        held_reason=reason.value, held_at=instant, updated_at=instant
    )
    return reason
