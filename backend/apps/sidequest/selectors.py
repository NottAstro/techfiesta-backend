"""Reads for the SideQuest routes. No participant names on the terminal grid (A.3)."""

from __future__ import annotations

from apps.accounts.models import Account

from . import clock, scope
from .models import (
    Attempt,
    AttemptLimitRule,
    AttemptOverride,
    AttemptState,
    ConfigCounter,
    DifficultyTier,
    LabDayWindow,
    LabSession,
    QuestActivity,
    QuestType,
    SideQuestSettings,
    Terminal,
)

MAX_SESSIONS = 50


def config_version() -> int:
    return ConfigCounter.objects.values_list("version", flat=True).get(pk=1)


def settings_row() -> SideQuestSettings:
    return SideQuestSettings.objects.get(pk=1)


def activities() -> list[QuestActivity]:
    return list(QuestActivity.objects.select_related("event").order_by("id"))


def tiers() -> list[DifficultyTier]:
    # Mystery levels are a separate family with their own listing (FR-SQ-54a).
    typing = DifficultyTier.objects.exclude(activity__quest_type=QuestType.MYSTERY)
    return list(typing.order_by("activity_id", "sort", "id"))


def terminals_with_occupancy() -> list[tuple[Terminal, Attempt | None]]:
    """ "Occupied" is derived from a `STARTED` attempt, never stored (SQ-3)."""
    live = {a.terminal_assigned_id: a for a in Attempt.objects.filter(state=AttemptState.STARTED)}
    return [(t, live.get(t.pk)) for t in Terminal.objects.order_by("code")]


def windows() -> list[LabDayWindow]:
    return list(LabDayWindow.objects.order_by("day_id"))


def rules(*, state: str | None = None) -> list[AttemptLimitRule]:
    qs = AttemptLimitRule.objects.order_by("-id")
    return list(qs.filter(state=state) if state else qs[:200])


def overrides(*, state: str | None = None) -> list[AttemptOverride]:
    qs = AttemptOverride.objects.order_by("-id")
    return list(qs.filter(state=state) if state else qs[:200])


def sessions_for(actor: Account) -> list[LabSession]:
    """The sessions `actor` may operate: all open and recently closed ones for an Admin or SideQuest Manager;
    for a Coordinator or Volunteer only those a live `PROCTOR` counts for (SQB-1, SQB-18)."""
    now = clock.instant()
    settings = settings_row()
    found = []
    for session in LabSession.objects.select_related("activity__event").order_by("-id")[:200]:
        context = scope.grant_context(
            session,
            event=session.activity.event,
            window_minutes=settings.result_upload_window_minutes,
            now=now,
        )
        if not context.session_open:
            continue
        if actor.role in scope.DIRECT_ROLES:
            found.append(session)
            continue
        from apps.access import selectors as access_selectors

        if access_selectors.has_permission(actor, "PROCTOR", context=context, now=now):
            found.append(session)
        if len(found) >= MAX_SESSIONS:
            break
    return found
