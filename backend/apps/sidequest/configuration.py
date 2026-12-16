"""SideQuest configuration writes (plan A.2, A.3; FR-SQ-4, 5, 8 to 10, 19, 24 to 27, 35c, 51b; FR-CFG-13, 15).

One transaction per operation. Lock order (SQ-L): G1 the actor (and the participant, where one is named),
G5 the festival day, G8 the event, then G12: the `ConfigCounter` row `FOR UPDATE`, then the catalogue rows.
A lab start holds the counter `FOR SHARE`, so a catalogue write and a start cannot interleave (SQ-2): each
write increments the counter and inserts one append-only `ConfigVersion` snapshot of the changed object.

Authority is judged on the actor as stored now (AUD-30) after the first lock. Reward values and thresholds are
Admin-only fields (SQB-3). Attempt-limit rules and overrides are proposed by a SideQuest Manager and take
effect when an Admin approves; an Admin's own proposal applies directly (SQB-5). Audit rows carry
before-and-after values of the changed fields and never a handle (FR-CFG-13).
"""

from __future__ import annotations

import uuid
from datetime import time
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts import purge_hooks
from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, AccountState, Role
from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events import locks as event_locks
from apps.events.models import RegisterableEvent
from apps.events.scope import lock_actor
from apps.festival.models import FestivalDay

from . import clock, errors, locks, refs, scope
from .models import (
    Attempt,
    AttemptLimitRule,
    AttemptOverride,
    ConfigCounter,
    ConfigVersion,
    DifficultyTier,
    ExternalHandle,
    LabDayWindow,
    LabSession,
    ProposalState,
    QuestActivity,
    QuestType,
    SideQuestSettings,
    Terminal,
    TerminalStatus,
)

ROLES = scope.CONFIGURE_ROLES
# SQB-3 (rewards, thresholds) and SQB-5 / SRS 2.4 "Configure attempt limits: Admin Y, SQ Mgr A" (a
# tier's own daily limit is a limit): a SideQuest Manager proposes, an Admin sets.
ADMIN_ONLY_TIER_FIELDS = ("reward_coins", "min_score", "min_speed", "min_accuracy", "daily_limit")
SETTINGS_BOUNDS: dict[str, tuple[int, int]] = {
    "default_daily_limit": (0, 100),
    "festival_total_cap": (0, 1000),
    "result_upload_window_minutes": (1, 1440),
    "lookup_limit_per_window": (1, 10000),
    "lookup_window_minutes": (1, 1440),
    "result_file_max_bytes": (1024, 50 * 1024 * 1024),
    "result_file_max_rows": (1, 100000),
    "evidence_max_bytes": (1024, 50 * 1024 * 1024),
    "first_completion_reward_coins": (0, 1_000_000),
}
SETTINGS_NULLABLE = frozenset({"festival_total_cap"})
# The limits (SQB-5), the PROCTOR upload window (ED-C17: modifying Proctor authority is Admin only),
# first-completion rewards (SQC-3) and the lookup rate limit (SQ-8) are the Admin's; a SideQuest Manager
# proposes limits through the approval queue.
ADMIN_ONLY_SETTINGS = frozenset(
    {
        "default_daily_limit",
        "festival_total_cap",
        "result_upload_window_minutes",
        "lookup_limit_per_window",
        "lookup_window_minutes",
        "first_completion_reward_coins",
    }
)
ADMIN_ONLY_REWARD = "Only an Admin sets reward values, thresholds and a tier's daily limit."
STALE = "This record changed since you loaded it. Reload and try again."


def _stale():
    return errors.conflict("version", STALE, reason="STALE_VERSION")


def _bump(actor: Account, area: str, snapshot: dict[str, Any]) -> int:
    """Increment the counter (already held `FOR UPDATE`) and write the snapshot, in the same transaction."""
    counter = ConfigCounter.objects.get(pk=1)
    counter.version += 1
    counter.save(update_fields=["version"])
    ConfigVersion.objects.create(version=counter.version, changed_by=actor, area=area, snapshot=snapshot)
    return counter.version


def _record(action, actor, correlation_id, *, source_address, target, metadata, reason="", **kw):
    return audit.record(
        action,
        actor=actor,
        correlation_id=correlation_id,
        source_address=source_address,
        target=target,
        reason=reason,
        metadata=metadata,
        **kw,
    )


def _json(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, time):
        return value.strftime("%H:%M")
    return value


def _changes(obj, new: dict[str, Any]) -> tuple[dict, dict]:
    """(before, after) of the fields whose value changes."""
    before, after = {}, {}
    for name, value in new.items():
        old = getattr(obj, name)
        if old != value:
            before[name], after[name] = _json(old), _json(value)
    return before, after


def _begin(actor: Account, *, also=()) -> Account:
    """G1 and the authority check on the actor as stored now."""
    locked = lock_actor(actor.pk, roles=ROLES, also=also)
    scope.require_configurer(locked)
    return locked


# --- settings ---------------------------------------------------------------------------------------------


def update_settings(
    *, actor: Account, changes: dict, version: int, correlation_id: uuid.UUID, source_address=None
):
    if not changes:
        raise errors.invalid("body", "The request changes nothing.")
    with transaction.atomic():
        me = _begin(actor)
        if ADMIN_ONLY_SETTINGS & changes.keys() and me.role != Role.ADMIN:
            raise errors.forbidden(
                "Only an Admin changes attempt limits, the upload window and the lookup limit."
            )
        locks.lock_counter(locks.UPDATE)
        event_locks.lock_rows(SideQuestSettings, [1], locks.UPDATE)
        row = SideQuestSettings.objects.get(pk=1)
        if row.version != version:
            raise _stale()
        before, after = _changes(row, changes)
        if not after:
            raise errors.invalid("body", "The request changes nothing.")
        for name, value in changes.items():
            setattr(row, name, value)
        row.version += 1
        row.save()
        config_version = _bump(
            me, "SETTINGS", {"settings": {k: _json(getattr(row, k)) for k in SETTINGS_BOUNDS}}
        )
        _record(
            AuditAction.SIDEQUEST_SETTINGS_CHANGED,
            me,
            correlation_id,
            source_address=source_address,
            target=("sidequest_settings", "1"),
            metadata={"before": before, "after": after, "config_version": config_version},
        )
    return row, config_version


# --- activities -------------------------------------------------------------------------------------------


def _event_for_binding(event_id: int) -> RegisterableEvent:
    """G8, before the counter: the event the activity binds to must require SideQuest linkage."""
    event_locks.lock_rows(RegisterableEvent, [event_id], locks.KEY_SHARE)
    event = RegisterableEvent.objects.filter(pk=event_id).first()
    if event is None:
        raise errors.invalid("event_id", "There is no such event.")
    if event.archived_at is not None:
        raise errors.invalid("event_id", "This event is archived.")
    if not event.requires_sidequest_linkage:
        raise errors.invalid("event_id", "This event is not a SideQuest event.")
    return event


def create_activity(*, actor, quest_type, event_id, title, correlation_id, source_address=None):
    with transaction.atomic():
        me = _begin(actor)
        event = _event_for_binding(event_id)
        locks.lock_counter(locks.UPDATE)
        try:
            with transaction.atomic():
                activity = QuestActivity.objects.create(quest_type=quest_type, event=event, title=title)
        except IntegrityError as exc:
            if constraint_name(exc) == "sidequest_act_one_active":
                raise errors.conflict(
                    "quest_type", "An active activity of this type exists.", reason="ACTIVITY_EXISTS"
                ) from exc
            raise
        config_version = _bump(
            me,
            "ACTIVITY",
            {"activity": {"id": activity.pk, "quest_type": quest_type, "event_id": event_id, "title": title}},
        )
        _record(
            AuditAction.SIDEQUEST_ACTIVITY_SAVED,
            me,
            correlation_id,
            source_address=source_address,
            target=("sidequest_activity", str(activity.pk)),
            event_ref=event.ref,
            metadata={"created": True, "quest_type": quest_type, "config_version": config_version},
        )
    return activity, event.ref


def update_activity(*, actor, activity_id, changes, version, correlation_id, source_address=None):
    with transaction.atomic():
        me = _begin(actor)
        pre = QuestActivity.objects.filter(pk=activity_id).values_list("event_id", flat=True).first()
        if pre is None:
            raise errors.not_found("There is no such activity.")
        event_id = changes.get("event_id", pre)
        event = (
            _event_for_binding(event_id) if "event_id" in changes else RegisterableEvent.objects.get(pk=pre)
        )
        locks.lock_counter(locks.UPDATE)
        event_locks.lock_rows(QuestActivity, [activity_id], locks.NO_KEY_UPDATE)
        activity = QuestActivity.objects.get(pk=activity_id)
        if activity.version != version:
            raise _stale()
        new = {k: v for k, v in changes.items() if k in ("title", "active", "event_id")}
        before, after = _changes(activity, new)
        if not after:
            raise errors.invalid("body", "The request changes nothing.")
        if "event_id" in after and Attempt.objects.filter(activity_id=activity_id).exists():
            raise errors.conflict("event_id", "An activity with attempts cannot move to another event.")
        for name, value in new.items():
            setattr(activity, name, value)
        activity.version += 1
        try:
            with transaction.atomic():
                activity.save()
        except IntegrityError as exc:
            if constraint_name(exc) == "sidequest_act_one_active":
                raise errors.conflict(
                    "active", "An active activity of this type exists.", reason="ACTIVITY_EXISTS"
                ) from exc
            raise
        config_version = _bump(
            me, "ACTIVITY", {"activity": {"id": activity.pk, **{k: _json(v) for k, v in after.items()}}}
        )
        _record(
            AuditAction.SIDEQUEST_ACTIVITY_SAVED,
            me,
            correlation_id,
            source_address=source_address,
            target=("sidequest_activity", str(activity.pk)),
            event_ref=event.ref,
            metadata={"before": before, "after": after, "config_version": config_version},
        )
    return activity, event.ref


# --- tiers ------------------------------------------------------------------------------------------------


def _tier_snapshot(tier: DifficultyTier) -> dict:
    return {
        k: _json(getattr(tier, k))
        for k in (
            "id",
            "activity_id",
            "code",
            "label",
            "sort",
            "reward_coins",
            "daily_limit",
            "min_score",
            "min_speed",
            "min_accuracy",
            "active",
        )
    }


def create_tier(*, actor, activity_id, fields: dict, correlation_id, source_address=None):
    with transaction.atomic():
        me = _begin(actor)
        if me.role != Role.ADMIN and any(k in fields for k in ADMIN_ONLY_TIER_FIELDS):
            raise errors.forbidden(ADMIN_ONLY_REWARD)  # SQB-3: a Manager's tier starts at reward 0
        locks.lock_counter(locks.UPDATE)
        event_locks.lock_rows(QuestActivity, [activity_id], locks.KEY_SHARE)
        if not QuestActivity.objects.filter(pk=activity_id).exists():
            raise errors.not_found("There is no such activity.")
        try:
            with transaction.atomic():
                tier = DifficultyTier.objects.create(activity_id=activity_id, **fields)
        except IntegrityError as exc:
            if constraint_name(exc) == "sidequest_tier_code_key":
                raise errors.conflict("code", "This activity already has a tier with this code.") from exc
            raise
        config_version = _bump(me, "TIER", {"tier": _tier_snapshot(tier)})
        _record(
            AuditAction.SIDEQUEST_TIER_SAVED,
            me,
            correlation_id,
            source_address=source_address,
            target=("sidequest_tier", str(tier.pk)),
            metadata={
                "created": True,
                "activity_id": activity_id,
                "code": tier.code,
                "after": {k: _json(getattr(tier, k)) for k in fields},
                "config_version": config_version,
            },
        )
    return tier


def update_tier(*, actor, tier_id, changes: dict, version, correlation_id, source_address=None):
    with transaction.atomic():
        me = _begin(actor)
        locks.lock_counter(locks.UPDATE)
        event_locks.lock_rows(DifficultyTier, [tier_id], locks.NO_KEY_UPDATE)
        tier = DifficultyTier.objects.filter(pk=tier_id).first()
        if tier is None:
            raise errors.not_found("There is no such tier.")
        if tier.version != version:
            raise _stale()
        before, after = _changes(tier, changes)
        if not after:
            raise errors.invalid("body", "The request changes nothing.")
        if me.role != Role.ADMIN and any(k in after for k in ADMIN_ONLY_TIER_FIELDS):
            raise errors.forbidden(ADMIN_ONLY_REWARD)
        for name, value in changes.items():
            setattr(tier, name, value)
        tier.version += 1
        tier.save()
        config_version = _bump(me, "TIER", {"tier": _tier_snapshot(tier)})
        _record(
            AuditAction.SIDEQUEST_TIER_SAVED,
            me,
            correlation_id,
            source_address=source_address,
            target=("sidequest_tier", str(tier.pk)),
            metadata={"before": before, "after": after, "config_version": config_version},
        )
    return tier


# --- terminals --------------------------------------------------------------------------------------------


def create_terminal(*, actor, code, label, correlation_id, source_address=None):
    with transaction.atomic():
        me = _begin(actor)
        locks.lock_counter(locks.UPDATE)
        try:
            with transaction.atomic():
                terminal = Terminal.objects.create(code=code, label=label)
        except IntegrityError as exc:
            if constraint_name(exc) == "sidequest_terminal_code_key":
                raise errors.conflict("code", "A terminal with this code exists.") from exc
            raise
        config_version = _bump(
            me, "TERMINAL", {"terminal": {"id": terminal.pk, "code": code, "status": terminal.status}}
        )
        _record(
            AuditAction.SIDEQUEST_TERMINAL_SAVED,
            me,
            correlation_id,
            source_address=source_address,
            terminal_ref=terminal.code,
            target=("sidequest_terminal", str(terminal.pk)),
            metadata={"created": True, "config_version": config_version},
        )
    return terminal


def update_terminal(*, actor, terminal_id, changes: dict, version, correlation_id, source_address=None):
    with transaction.atomic():
        me = _begin(actor)
        locks.lock_counter(locks.UPDATE)
        terminal = locks.lock_terminal(terminal_id, locks.NO_KEY_UPDATE)
        if terminal is None:
            raise errors.not_found("There is no such terminal.")
        if terminal.version != version:
            raise _stale()
        before, after = _changes(terminal, changes)
        if not after:
            raise errors.invalid("body", "The request changes nothing.")
        if (
            changes.get("status") == TerminalStatus.OUT_OF_SERVICE
            and Attempt.objects.filter(terminal_assigned_id=terminal_id, state="STARTED").exists()
        ):
            raise errors.conflict(
                "status", "This terminal hosts an attempt in progress.", reason="TERMINAL_IN_USE"
            )
        for name, value in changes.items():
            setattr(terminal, name, value)
        terminal.version += 1
        try:
            with transaction.atomic():
                terminal.save()
        except IntegrityError as exc:
            if constraint_name(exc) == "sidequest_terminal_code_key":
                raise errors.conflict("code", "A terminal with this code exists.") from exc
            raise
        config_version = _bump(
            me,
            "TERMINAL",
            {"terminal": {"id": terminal.pk, "code": terminal.code, "status": terminal.status}},
        )
        _record(
            AuditAction.SIDEQUEST_TERMINAL_SAVED,
            me,
            correlation_id,
            source_address=source_address,
            terminal_ref=terminal.code,
            target=("sidequest_terminal", str(terminal.pk)),
            metadata={"before": before, "after": after, "config_version": config_version},
        )
    return terminal


# --- day windows ------------------------------------------------------------------------------------------


def set_window(*, actor, day_number, opens: time, closes: time, version, correlation_id, source_address=None):
    """`PUT /windows/:day`: creates the day's window, or (with its `version`) replaces it (FR-SQ-4, 5)."""
    if opens >= closes:
        raise errors.invalid("closes_local", "The lab must close after it opens.")
    with transaction.atomic():
        me = _begin(actor)
        if not event_locks.lock_days_key_share([day_number]):  # G5, before the counter
            raise errors.not_found("There is no such festival day.")
        locks.lock_counter(locks.UPDATE)
        event_locks.lock_rows(LabDayWindow, [day_number], locks.NO_KEY_UPDATE, column="day_number")
        window = LabDayWindow.objects.filter(day_id=day_number).first()
        if window is None:
            if version is not None:
                raise _stale()
            window = LabDayWindow.objects.create(day_id=day_number, opens_local=opens, closes_local=closes)
            before: dict = {}
        else:
            if version != window.version:
                raise _stale()
            before = {"opens_local": _json(window.opens_local), "closes_local": _json(window.closes_local)}
            window.opens_local, window.closes_local, window.version = opens, closes, window.version + 1
            window.save()
        after = {"opens_local": _json(opens), "closes_local": _json(closes)}
        config_version = _bump(me, "WINDOW", {"window": {"day_number": day_number, **after}})
        _record(
            AuditAction.SIDEQUEST_WINDOW_SET,
            me,
            correlation_id,
            source_address=source_address,
            target=("sidequest_window", str(day_number)),
            metadata={
                "day_number": day_number,
                "before": before,
                "after": after,
                "config_version": config_version,
            },
        )
    return window


# --- limit rules and overrides ----------------------------------------------------------------------------


def _apply_rule(rule: AttemptLimitRule, me: Account, now) -> int:
    """Supersede the rule the new one replaces, approve it, and bump the version. Counter held `FOR
    UPDATE`."""
    clash = (
        AttemptLimitRule.objects.select_for_update()
        .filter(
            state=ProposalState.APPROVED,
            dimension=rule.dimension,
            activity_id=rule.activity_id,
            tier_id=rule.tier_id,
            day_id=rule.day_id,
        )
        .exclude(pk=rule.pk)
    )
    for old in clash:
        old.state, old.decided_by, old.decided_at = ProposalState.SUPERSEDED, me, now
        old.decision_reason = old.decision_reason or "Superseded by a newer approved rule."
        old.save(update_fields=["state", "decided_by", "decided_at", "decision_reason"])
    rule.state, rule.decided_by, rule.decided_at = ProposalState.APPROVED, me, now
    rule.save(update_fields=["state", "decided_by", "decided_at", "decision_reason"])
    return _bump(
        me,
        "LIMIT",
        {
            "rule": {
                "id": rule.pk,
                "dimension": rule.dimension,
                "activity_id": rule.activity_id,
                "tier_id": rule.tier_id,
                "day_number": rule.day_id,
                "limit": rule.limit,
            }
        },
    )


def _require_rule_targets(activity_id, tier_id, day_number) -> None:
    if activity_id is not None and not QuestActivity.objects.filter(pk=activity_id).exists():
        raise errors.invalid("activity_id", "There is no such activity.")
    if tier_id is not None and not DifficultyTier.objects.filter(pk=tier_id).exists():
        raise errors.invalid("tier_id", "There is no such tier.")
    if day_number is not None and not FestivalDay.objects.filter(day_number=day_number).exists():
        raise errors.invalid("day_number", "There is no such festival day.")


def propose_limit(
    *, actor, dimension, activity_id, tier_id, day_number, limit, reason, correlation_id, source_address=None
):
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=ROLES)
        scope.require_configurer(me)
        scope.require_limit_proposer(me)
        direct = me.role == Role.ADMIN
        if direct:
            locks.lock_counter(locks.UPDATE)  # an Admin's rule applies at once
        _require_rule_targets(activity_id, tier_id, day_number)
        now = timezone.now()
        try:
            with transaction.atomic():
                rule = AttemptLimitRule.objects.create(
                    dimension=dimension,
                    activity_id=activity_id,
                    tier_id=tier_id,
                    day_id=day_number,
                    limit=limit,
                    state=ProposalState.PENDING_APPROVAL,
                    proposed_by=me,
                    proposal_reason=reason,
                )
        except IntegrityError as exc:
            raise errors.invalid("dimension", "This rule does not fit its dimension.") from exc
        meta = {
            "dimension": dimension,
            "limit": limit,
            "activity_id": activity_id,
            "tier_id": tier_id,
            "day_number": day_number,
        }
        _record(
            AuditAction.SIDEQUEST_LIMIT_PROPOSED,
            me,
            correlation_id,
            source_address=source_address,
            target=("sidequest_limit", str(rule.pk)),
            reason=reason,
            metadata=meta,
        )
        if direct:
            rule.decision_reason = reason
            config_version = _apply_rule(rule, me, now)
            _record(
                AuditAction.SIDEQUEST_LIMIT_DECIDED,
                me,
                correlation_id,
                source_address=source_address,
                target=("sidequest_limit", str(rule.pk)),
                reason=reason,
                previous_status=ProposalState.PENDING_APPROVAL,
                new_status=ProposalState.APPROVED,
                metadata={**meta, "applied_directly": True, "config_version": config_version},
            )
    return rule


def decide_limit(*, actor, rule_id, approve: bool, reason, correlation_id, source_address=None):
    """Approve or reject a proposed rule. `APPROVE_SIDEQUEST_LIMITS` admits Admin only; the service
    re-checks."""
    with transaction.atomic():
        me = lock_actor(actor.pk, roles={Role.ADMIN})
        if approve:
            locks.lock_counter(locks.UPDATE)
        event_locks.lock_rows(AttemptLimitRule, [rule_id], locks.UPDATE)
        rule = AttemptLimitRule.objects.filter(pk=rule_id).first()
        if rule is None:
            raise errors.not_found("There is no such limit.")
        if rule.state != ProposalState.PENDING_APPROVAL:
            raise errors.conflict("state", "This proposal was already decided.", reason="ALREADY_DECIDED")
        now = timezone.now()
        meta = {
            "dimension": rule.dimension,
            "limit": rule.limit,
            "activity_id": rule.activity_id,
            "tier_id": rule.tier_id,
            "day_number": rule.day_id,
        }
        rule.decision_reason = reason
        if approve:
            meta["config_version"] = _apply_rule(rule, me, now)
        else:
            rule.state, rule.decided_by, rule.decided_at = ProposalState.REJECTED, me, now
            rule.save(update_fields=["state", "decided_by", "decided_at", "decision_reason"])
        _record(
            AuditAction.SIDEQUEST_LIMIT_DECIDED,
            me,
            correlation_id,
            source_address=source_address,
            target=("sidequest_limit", str(rule.pk)),
            reason=reason,
            previous_status=ProposalState.PENDING_APPROVAL,
            new_status=rule.state,
            metadata=meta,
        )
    return rule


def request_override(
    *,
    actor,
    participant_key,
    activity_id,
    day_number,
    extra_attempts,
    reason,
    correlation_id,
    source_address=None,
):
    """FR-SQ-10: a participant override needs a reason and is audited with the granting staff member."""
    key_type, key_value = participant_key
    participant_id = (
        Account.objects.filter(**{key_type: key_value}, role=Role.PARTICIPANT)
        .values_list("pk", flat=True)
        .first()
    )
    if participant_id is None:
        raise errors.invalid(key_type, "There is no such participant.")
    purge_hooks.refuse_if_purged_id(participant_id)  # 4.15b D-11
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=ROLES, also=[participant_id])
        scope.require_configurer(me)
        scope.require_limit_proposer(me)
        direct = me.role == Role.ADMIN
        if direct:
            locks.lock_counter(locks.UPDATE)
        if not QuestActivity.objects.filter(pk=activity_id).exists():
            raise errors.invalid("activity_id", "There is no such activity.")
        if not FestivalDay.objects.filter(day_number=day_number).exists():
            raise errors.invalid("day_number", "There is no such festival day.")
        now = timezone.now()
        override = AttemptOverride.objects.create(
            participant_id=participant_id,
            activity_id=activity_id,
            day_id=day_number,
            extra_attempts=extra_attempts,
            reason=reason,
            state=ProposalState.PENDING_APPROVAL,
            requested_by=me,
        )
        meta = {"activity_id": activity_id, "day_number": day_number, "extra_attempts": extra_attempts}
        participant = Account.objects.get(pk=participant_id)
        _record(
            AuditAction.SIDEQUEST_OVERRIDE_REQUESTED,
            me,
            correlation_id,
            source_address=source_address,
            participant=participant_of(participant),
            target=("sidequest_override", str(override.pk)),
            reason=reason,
            metadata=meta,
        )
        if direct:
            override.state, override.decided_by, override.decided_at = ProposalState.APPROVED, me, now
            override.decision_reason = reason
            override.save(update_fields=["state", "decided_by", "decided_at", "decision_reason"])
            config_version = _bump(me, "OVERRIDE", {"override": {"id": override.pk, **meta}})
            _record(
                AuditAction.SIDEQUEST_OVERRIDE_DECIDED,
                me,
                correlation_id,
                source_address=source_address,
                participant=participant_of(participant),
                target=("sidequest_override", str(override.pk)),
                reason=reason,
                previous_status=ProposalState.PENDING_APPROVAL,
                new_status=ProposalState.APPROVED,
                metadata={**meta, "applied_directly": True, "config_version": config_version},
            )
    return override


def decide_override(*, actor, override_id, approve: bool, reason, correlation_id, source_address=None):
    pre = AttemptOverride.objects.filter(pk=override_id).values_list("participant_id", flat=True).first()
    if pre is None:
        raise errors.not_found("There is no such override.")
    with transaction.atomic():
        me = lock_actor(actor.pk, roles={Role.ADMIN}, also=[pre])
        if approve:
            locks.lock_counter(locks.UPDATE)
        event_locks.lock_rows(AttemptOverride, [override_id], locks.UPDATE)
        override = AttemptOverride.objects.get(pk=override_id)
        if override.state != ProposalState.PENDING_APPROVAL:
            raise errors.conflict("state", "This request was already decided.", reason="ALREADY_DECIDED")
        now = timezone.now()
        override.state = ProposalState.APPROVED if approve else ProposalState.REJECTED
        override.decided_by, override.decided_at, override.decision_reason = me, now, reason
        override.save(update_fields=["state", "decided_by", "decided_at", "decision_reason"])
        meta = {
            "activity_id": override.activity_id,
            "day_number": override.day_id,
            "extra_attempts": override.extra_attempts,
        }
        if approve:
            meta["config_version"] = _bump(me, "OVERRIDE", {"override": {"id": override.pk, **meta}})
        participant = Account.objects.get(pk=override.participant_id)
        _record(
            AuditAction.SIDEQUEST_OVERRIDE_DECIDED,
            me,
            correlation_id,
            source_address=source_address,
            participant=participant_of(participant),
            target=("sidequest_override", str(override.pk)),
            reason=reason,
            previous_status=ProposalState.PENDING_APPROVAL,
            new_status=override.state,
            metadata=meta,
        )
    return override


# --- the external handle (FR-SQ-35c, ED-16) ---------------------------------------------------------------


def set_handle(*, actor, unique_user_id, handle, correlation_id, source_address=None):
    participant_id = (
        Account.objects.filter(unique_user_id=unique_user_id, role=Role.PARTICIPANT)
        .values_list("pk", flat=True)
        .first()
    )
    if participant_id is None:
        raise errors.not_found("There is no such participant.")
    purge_hooks.refuse_if_purged_id(participant_id)  # 4.15b D-11
    with transaction.atomic():
        me = _begin(actor, also=[participant_id])
        participant = Account.objects.get(pk=participant_id)
        if participant.state != AccountState.ACTIVE:
            raise errors.not_active()
        existing = ExternalHandle.objects.select_for_update().filter(participant_id=participant_id).first()
        try:
            with transaction.atomic():
                if existing is None:
                    ExternalHandle.objects.create(participant_id=participant_id, handle=handle, set_by=me)
                else:
                    existing.handle, existing.set_by, existing.version = handle, me, existing.version + 1
                    existing.set_at = timezone.now()
                    existing.save()
        except IntegrityError as exc:
            if constraint_name(exc) == "sidequest_handle_unique_ci":
                raise errors.conflict(
                    "external_handle",
                    "This handle is already used by another participant.",
                    reason="HANDLE_TAKEN",
                ) from exc
            raise
        # Never the handle itself (SD-88): only whether one was set or replaced.
        _record(
            AuditAction.SIDEQUEST_HANDLE_SET,
            me,
            correlation_id,
            source_address=source_address,
            participant=participant_of(participant),
            target=("sidequest_handle", str(participant_id)),
            metadata={"replaced": existing is not None},
        )
    return handle


# --- lab sessions -----------------------------------------------------------------------------------------


def open_session(*, actor, activity_id, day_number, label, correlation_id, source_address=None):
    with transaction.atomic():
        me = _begin(actor)
        if not event_locks.lock_days_key_share([day_number]):
            raise errors.invalid("day_number", "There is no such festival day.")
        activity = QuestActivity.objects.select_related("event").filter(pk=activity_id).first()
        if activity is None or not activity.active:
            raise errors.invalid("activity_id", "There is no such active activity.")
        if activity.quest_type == QuestType.MYSTERY:  # its one session is made by the quest's own import
            raise errors.invalid("activity_id", "A lab session is not opened for the Mystery Quest.")
        for _ in range(refs.MAX_ATTEMPTS):
            ref = refs.new_ref(refs.SESSION)
            try:
                with transaction.atomic():
                    session = LabSession.objects.create(
                        ref=ref, activity=activity, day_id=day_number, label=label, opened_by=me
                    )
                break
            except IntegrityError as exc:
                if constraint_name(exc) != "sidequest_session_ref_key":
                    raise
        else:  # pragma: no cover
            raise errors.InvariantBreach("A session reference could not be drawn.")
        _record(
            AuditAction.SIDEQUEST_SESSION_OPENED,
            me,
            correlation_id,
            source_address=source_address,
            event_ref=activity.event.ref,
            target=("lab_session", session.ref),
            metadata={"session_ref": session.ref, "event_ref": activity.event.ref, "day_number": day_number},
        )
    return session, activity


def close_session(*, actor, ref, correlation_id, source_address=None):
    pre = LabSession.objects.filter(ref=ref).values_list("pk", flat=True).first()
    if pre is None:
        raise errors.not_found("There is no such lab session.")
    with transaction.atomic():
        me = _begin(actor)
        session = locks.lock_session(pre, locks.NO_KEY_UPDATE)
        if session.closed_at is not None:
            raise errors.conflict("session", "This lab session is already closed.", reason="SESSION_CLOSED")
        if Attempt.objects.filter(session_id=session.pk, state="STARTED").exists():
            raise errors.conflict(
                "session", "Attempts are still in progress in this session.", reason="ATTEMPTS_IN_PROGRESS"
            )
        session.closed_by, session.closed_at = me, clock.instant()
        session.save(update_fields=["closed_by", "closed_at"])
        event_ref = session.activity.event.ref
        _record(
            AuditAction.SIDEQUEST_SESSION_CLOSED,
            me,
            correlation_id,
            source_address=source_address,
            event_ref=event_ref,
            target=("lab_session", session.ref),
            metadata={"session_ref": session.ref, "event_ref": event_ref},
        )
    return session
