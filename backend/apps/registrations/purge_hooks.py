"""The registrations side of the purge: participant-chosen team names (owner decision 32) and SAP IDs held by
unbound invitations (review finding L-2).

A name is replaced once the team's leader is purged, with a neutral one made from the team reference; the
database permits only that change, only inside a purge transaction (privacy.0003). A held SAP ID belongs to a
person with no bound account, so it cannot be reached through the account after the purge: the live slot is
expired, as the roster lock does, when that person is purged, and every remaining one at FINALISE."""

from __future__ import annotations

from datetime import datetime

from django.db.models import CharField, F, Value
from django.db.models.functions import Concat

from .models import Team, TeamMembership
from .types import ExpireReason, SlotState


def _chosen_names():
    return Team.objects.exclude(name=Concat(Value("Team "), F("ref"), output_field=CharField()))


def _replace(teams) -> int:
    return teams.update(name=Concat(Value("Team "), F("ref"), output_field=CharField()))


def replace_names(account_id: int) -> int:
    """After the account is marked purged."""
    return _replace(_chosen_names().filter(leader_id=account_id))


def replace_remaining_names() -> int:
    """FINALISE: every team whose leader is purged."""
    return _replace(_chosen_names().filter(leader__personal_data_purged_at__isnull=False))


def _expire(slots, *, now: datetime) -> int:
    return slots.filter(state=SlotState.INVITED.value, held_sap_id__isnull=False).update(
        state=SlotState.EXPIRED.value,
        expired_at=now,
        expire_reason=ExpireReason.ROSTER_LOCK.value,
        held_sap_id=None,
    )


def expire_held(sap_id: str | None, *, now: datetime) -> int:
    """`sap_id` is read before the account is pseudonymised."""
    return _expire(TeamMembership.objects.filter(held_sap_id=sap_id), now=now) if sap_id else 0


def expire_all_held(*, now: datetime) -> int:
    """FINALISE: the retention period after the festival has passed; no held key has a purpose left."""
    return _expire(TeamMembership.objects.all(), now=now)


def has_residue(account_id: int) -> bool:
    return _chosen_names().filter(leader_id=account_id).exists()


def count(account_ids) -> dict[str, int]:
    return {"team_name": _chosen_names().filter(leader_id__in=account_ids).count()}
