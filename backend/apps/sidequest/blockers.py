"""FR-CFG-17 blocker provider for SideQuest (4.8c SC-6, AT-CFG-11).

Registered on `EventState.ADMIN_FINALIZED` from `SidequestConfig.ready()`. Read-only, bounded (<= 50
`PF-` refs, zero PII), and fails closed if any exception escapes.
"""

from __future__ import annotations

from apps.events.blockers import MAX_REFS, Blocker
from apps.events.models import RegisterableEvent

from .models import ProctorFlag


def unresolved_flags(event: RegisterableEvent) -> list[Blocker]:
    if not event.requires_sidequest_linkage:
        return []
    qs = ProctorFlag.objects.filter(attempt__event_id=event.pk, resolution__isnull=True).order_by("id")
    count = qs.count()
    if count == 0:
        return []
    refs = tuple(qs.values_list("ref", flat=True)[:MAX_REFS])
    return [
        Blocker(
            kind="sidequest.unresolved_flags",
            count=count,
            message=f"{count} unresolved SideQuest flag(s) must be resolved before finalisation.",
            refs=refs,
            link="/sidequest/flags/unresolved",
        )
    ]
