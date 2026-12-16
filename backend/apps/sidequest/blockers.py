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


def unsettled_days(event) -> list[Blocker]:
    """4.8d LB-12 (ED-11): block moving a SideQuest event to SETTLED while any day referenced by its
    attempts or lab sessions has not been settled."""
    from django.db.models import Exists, OuterRef

    from .models import Attempt, DaySettlement, LabSession

    settled = DaySettlement.objects.filter(day_id=OuterRef("day_id"))
    attempt_days = set(
        Attempt.objects.filter(event_id=event.pk)
        .filter(~Exists(DaySettlement.objects.filter(day_id=OuterRef("festival_day"))))
        .values_list("festival_day", flat=True)
        .distinct()
    )
    session_days = set(
        LabSession.objects.filter(activity__event_id=event.pk)
        .filter(~Exists(settled))
        .values_list("day_id", flat=True)
        .distinct()
    )
    unsettled = sorted(attempt_days | session_days)
    if not unsettled:
        return []
    refs = tuple(f"day-{d}" for d in unsettled)
    return [
        Blocker(
            kind="sidequest.unsettled_days",
            count=len(unsettled),
            message=f"{len(unsettled)} SideQuest day(s) are not settled yet: {', '.join(refs)}.",
            refs=refs[:50],
            link="/sidequest/leaderboards",
        )
    ]
