"""The JSON of the SideQuest routes. No payload carries medical, accessibility, gender or emergency-contact
data (ED-C16 item 8); a refusal carries no name or identifier (SQ-8)."""

from __future__ import annotations

from datetime import datetime

from . import validation as v
from .models import (
    Attempt,
    AttemptLimitRule,
    AttemptOverride,
    DifficultyTier,
    LabDayWindow,
    LabSession,
    QuestActivity,
    SideQuestSettings,
    Terminal,
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def settings_payload(row: SideQuestSettings, *, config_version: int) -> dict:
    return {
        "default_daily_limit": row.default_daily_limit,
        "festival_total_cap": row.festival_total_cap,
        "result_upload_window_minutes": row.result_upload_window_minutes,
        "lookup_limit_per_window": row.lookup_limit_per_window,
        "lookup_window_minutes": row.lookup_window_minutes,
        "result_file_max_bytes": row.result_file_max_bytes,
        "result_file_max_rows": row.result_file_max_rows,
        "evidence_max_bytes": row.evidence_max_bytes,
        "first_completion_reward_coins": row.first_completion_reward_coins,
        "version": row.version,
        "config_version": config_version,
    }


def activity_payload(a: QuestActivity, *, event_ref: str = "") -> dict:
    return {
        "id": a.pk,
        "quest_type": a.quest_type,
        "event_id": a.event_id,
        "event_ref": event_ref,
        "title": a.title,
        "active": a.active,
        "version": a.version,
    }


def tier_payload(t: DifficultyTier, *, with_rewards: bool = True) -> dict:
    body = {
        "id": t.pk,
        "activity_id": t.activity_id,
        "code": t.code,
        "label": t.label,
        "sort": t.sort,
        "daily_limit": t.daily_limit,
        "active": t.active,
        "version": t.version,
    }
    if with_rewards:  # a SideQuest Manager sees them too, read-only (SQB-3)
        body.update(
            reward_coins=t.reward_coins,
            min_score=None if t.min_score is None else str(t.min_score),
            min_speed=None if t.min_speed is None else str(t.min_speed),
            min_accuracy=None if t.min_accuracy is None else str(t.min_accuracy),
        )
    return body


def terminal_payload(t: Terminal, *, occupied: bool) -> dict:
    return {
        "id": t.pk,
        "code": t.code,
        "label": t.label,
        "status": t.status,
        "occupied": occupied,  # derived from a STARTED attempt, never stored (SQ-3)
        "version": t.version,
    }


def window_payload(w: LabDayWindow) -> dict:
    return {
        "day_number": w.day_id,
        "opens_local": v.clock_text(w.opens_local),
        "closes_local": v.clock_text(w.closes_local),
        "version": w.version,
    }


def session_payload(s: LabSession, *, activity: QuestActivity | None = None, event_ref: str = "") -> dict:
    return {
        "ref": s.ref,
        "activity_id": s.activity_id,
        "quest_type": activity.quest_type if activity else None,
        "event_ref": event_ref,
        "day_number": s.day_id,
        "label": s.label,
        "opened_at": _iso(s.opened_at),
        "closed_at": _iso(s.closed_at),
        "is_open": s.closed_at is None,
    }


def rule_payload(r: AttemptLimitRule) -> dict:
    return {
        "id": r.pk,
        "dimension": r.dimension,
        "activity_id": r.activity_id,
        "tier_id": r.tier_id,
        "day_number": r.day_id,
        "limit": r.limit,
        "state": r.state,
        "proposed_by": r.proposed_by_id,
        "proposed_at": _iso(r.proposed_at),
        "proposal_reason": r.proposal_reason,
        "decided_by": r.decided_by_id,
        "decided_at": _iso(r.decided_at),
        "decision_reason": r.decision_reason,
    }


def override_payload(o: AttemptOverride) -> dict:
    return {
        "id": o.pk,
        "participant_id": o.participant_id,
        "activity_id": o.activity_id,
        "day_number": o.day_id,
        "extra_attempts": o.extra_attempts,
        "reason": o.reason,
        "state": o.state,
        "requested_by": o.requested_by_id,
        "requested_at": _iso(o.requested_at),
        "decided_by": o.decided_by_id,
        "decided_at": _iso(o.decided_at),
        "decision_reason": o.decision_reason,
    }


def attempt_payload(a: Attempt, *, tier_code: str = "", terminal_code: str = "") -> dict:
    """An attempt as the lab desk sees it: references, state and times. No name, SAP ID or handle."""
    return {
        "ref": a.ref,
        "state": a.state,
        "tier": tier_code,
        "terminal": terminal_code,
        "festival_day": a.festival_day,
        "attempt_number_for_day": a.attempt_number_for_day,
        "started_at": _iso(a.started_at),
        "completed_at": _iso(a.completed_at),
        "config_version": a.config_version_id,
        "is_retrospective": a.is_retrospective,
        "session_ref": a.session.ref if a.session_id else None,
    }
