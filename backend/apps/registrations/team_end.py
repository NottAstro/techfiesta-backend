"""The end of a team with its order (4.6c1 TM-19, ED-07 "purged at VOID"; SD-120 B6).

`end_for_order` runs inside `expiry.expire_locked` (and, from 4.6b1's integration,
`failure.fail_locked`), under
the order lock and after the registrations are VOID: every live slot (INVITED or ACCEPTED, the leader's
included) of the order's teams becomes EXPIRED with the reason, any held SAP ID is purged (a CHECK), and one
`registration.team_ended` audit row is written per team. The guard allows INVITED -> EXPIRED and ACCEPTED ->
EXPIRED, and nothing else leaves a live state. Nothing here locks anything: the order's members were locked at
G1 by the caller (review M-2), so the job still never waits.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.service import SYSTEM

from .models import Team, TeamMembership
from .teams import LIVE_SLOT_STATES
from .types import ExpireReason


def end_team(
    *, team: Team, order, reason: ExpireReason, instant: datetime, correlation_id: uuid.UUID, leader
) -> int:
    """Expire every live slot of one team and record `registration.team_ended`."""
    expired = TeamMembership.objects.filter(team_id=team.pk, state__in=LIVE_SLOT_STATES).update(
        state="EXPIRED",
        expired_at=instant,
        expire_reason=reason.value,
        held_sap_id=None,
    )
    audit.record(
        AuditAction.REGISTRATION_TEAM_ENDED,
        actor=SYSTEM,
        correlation_id=correlation_id,
        participant=leader,
        target=("team", team.ref),
        event_ref=team.event.ref,
        metadata={"team": team.ref, "order": order.ref, "cause": reason.value, "expired_slots": expired},
    )
    return expired


def end_for_order(
    *, order, reason: ExpireReason, instant: datetime, correlation_id: uuid.UUID, leader
) -> int:
    """Returns how many slots were expired."""
    return sum(
        end_team(
            team=team,
            order=order,
            reason=reason,
            instant=instant,
            correlation_id=correlation_id,
            leader=leader,
        )
        for team in Team.objects.filter(order_id=order.pk).select_related("event").order_by("id")
    )
