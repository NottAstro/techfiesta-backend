"""Mystery Quest configuration, Admin approval workflow, versioning, and participant zero-oracle card
(slice 4.8e; SRS §7.10, §15.4a, §16.2; FR-SQ-54..58, FR-DATA-11a..11c; MQ-01..MQ-07).

Lock order (merged SideQuest lock hierarchy):
  G1 actor (+ target participant where relevant) -> G5 FestivalDay -> G8 RegisterableEvent -> G12
  ConfigCounter / MysteryQuestConfig -> QuestActivity / DifficultyTier.
Authoritative timestamp `clock.instant()` is always read AFTER locks are acquired.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import unicodedata
import uuid
from datetime import time
from typing import Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events import locks as event_locks
from apps.events.models import RegisterableEvent
from apps.events.scope import lock_actor
from apps.festival.models import FestivalDay
from apps.registrations.models import Registration

from . import clock, eligibility, errors, limits, locks, refs
from . import validation as v
from .models import (
    KIND_TO_METHOD,
    Attempt,
    AttemptState,
    DifficultyTier,
    MysteryActivityKind,
    MysteryConfigState,
    MysteryQuestConfig,
    MysteryQuestConfigVersion,
    QuestActivity,
    QuestType,
    SideQuestSettings,
)

AUTHOR_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.COIN_MANAGER})
APPROVE_ROLES = frozenset({Role.ADMIN})
ACTIVATE_ROLES = frozenset({Role.ADMIN, Role.SIDEQUEST_MANAGER})
_WS_RE = re.compile(r"\s+")
MAX_EVIDENCE_CAP_BYTES = 5 * 1024 * 1024


def normalize_answer(raw: str) -> str:
    """NFKC + casefold + collapse whitespace (trimmed)."""
    return _WS_RE.sub(" ", unicodedata.normalize("NFKC", raw).strip()).casefold()


MAX_ANSWER_CHARS = 200
COMPLETION_BLOCKING_EXCLUDES = (AttemptState.REJECTED,)


def _hmac_hex(normalized: str) -> str:
    key = settings.CREDENTIAL_HMAC_KEY
    if not key:
        raise ImproperlyConfigured("TF_CREDENTIAL_HMAC_KEY is not set: Mystery answers cannot be checked.")
    message = b"mystery-answer:" + normalized.encode("utf-8")
    return hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _checked_answer(field: str, raw: Any) -> str:
    """The normalised answer. The length is bounded before normalising (NFKC can expand text)."""
    if not isinstance(raw, str) or len(raw) > MAX_ANSWER_CHARS:
        raise errors.invalid(field, f"Send an answer of at most {MAX_ANSWER_CHARS} characters.")
    normalized = normalize_answer(raw)
    if not normalized:
        raise errors.invalid(field, "The answer must not be blank.")
    return normalized


def digest_answer(raw: str, *, field: str = "expected_answer") -> str:
    """Keyed HMAC-SHA-256 hex digest of the normalised answer; never reversible or logged."""
    return _hmac_hex(_checked_answer(field, raw))


def verify_answer_digest(submitted: str, expected_digest: str) -> tuple[bool, str]:
    sub_digest = digest_answer(submitted, field="answer")
    return hmac.compare_digest(sub_digest, expected_digest), sub_digest


def has_submission(participant_id: int, config_id: int) -> bool:
    """True when the participant already holds an attempt on this quest that was not rejected: a quest pays
    at most once, and one pending review is enough (ED-41)."""
    return (
        Attempt.objects.filter(participant_id=participant_id, mystery_config_id=config_id)
        .exclude(state__in=COMPLETION_BLOCKING_EXCLUDES)
        .exists()
    )


def _snapshot(cfg: MysteryQuestConfig) -> dict[str, Any]:
    """Immutable non-secret snapshot recorded into `MysteryQuestConfigVersion` (FR-SQ-56b)."""
    return {
        "ref": cfg.ref,
        "festival_day": cfg.festival_day,
        "title": cfg.title,
        "description": cfg.description,
        "level_id": cfg.level_id,
        "level_code": cfg.level.code,
        "opens_local": cfg.opens_local.strftime("%H:%M"),
        "closes_local": cfg.closes_local.strftime("%H:%M"),
        "attempt_limit": cfg.attempt_limit,
        "eligibility_rules": dict(cfg.eligibility_rules or {}),
        "completion_rules": dict(cfg.completion_rules or {}),
        "evidence_required": cfg.evidence_required,
        "evidence_constraints": dict(cfg.evidence_constraints or {}),
        "activity_kind": cfg.activity_kind,
        "verification_method": cfg.verification_method,
        "target_event_id": cfg.target_event_id,
        "coin_reward": cfg.coin_reward,
        "expected_answer_digest": cfg.expected_answer_digest,  # never served; FR-SQ-56b history
        "version": cfg.version,
    }


def config_payload(cfg: MysteryQuestConfig) -> dict[str, Any]:
    """Admin/staff serialization. Never leaks `expected_answer` or its digest."""
    return {
        "ref": cfg.ref,
        "activity_id": cfg.activity_id,
        "event_ref": cfg.activity.event.ref,
        "festival_day": cfg.festival_day,
        "title": cfg.title,
        "description": cfg.description,
        "level": {
            "id": cfg.level_id,
            "code": cfg.level.code,
            "label": cfg.level.label,
            "reward_coins": cfg.level.reward_coins,
        },
        "opens_local": cfg.opens_local.strftime("%H:%M"),
        "closes_local": cfg.closes_local.strftime("%H:%M"),
        "attempt_limit": cfg.attempt_limit,
        "eligibility_rules": dict(cfg.eligibility_rules or {}),
        "completion_rules": dict(cfg.completion_rules or {}),
        "evidence_required": cfg.evidence_required,
        "evidence_constraints": dict(cfg.evidence_constraints or {}),
        "activity_kind": cfg.activity_kind,
        "verification_method": cfg.verification_method,
        "has_expected_answer": bool(cfg.expected_answer_digest),
        "target_event_id": cfg.target_event_id,
        "target_event_ref": cfg.target_event.ref if cfg.target_event_id else None,
        "coin_reward": cfg.coin_reward,
        "version": cfg.version,
        "state": cfg.state,
        "created_by_id": cfg.created_by_id,
        "created_by_uid": cfg.created_by.unique_user_id,
        "created_at": cfg.created_at.isoformat() if cfg.created_at else None,
        "submitted_at": cfg.submitted_at.isoformat() if cfg.submitted_at else None,
        "approved_by_id": cfg.approved_by_id,
        "approved_at": cfg.approved_at.isoformat() if cfg.approved_at else None,
        "rejected_at": cfg.rejected_at.isoformat() if cfg.rejected_at else None,
        "rejection_reason": cfg.rejection_reason,
        "activated_at": cfg.activated_at.isoformat() if cfg.activated_at else None,
        "retired_at": cfg.retired_at.isoformat() if cfg.retired_at else None,
    }


def level_payload(tier: DifficultyTier) -> dict[str, Any]:
    return {
        "id": tier.pk,
        "activity_id": tier.activity_id,
        "event_ref": tier.activity.event.ref,
        "code": tier.code,
        "label": tier.label,
        "sort": tier.sort,
        "reward_coins": tier.reward_coins,
        "daily_limit": tier.daily_limit,
        "active": tier.active,
        "version": tier.version,
    }


def _next_ref() -> str:
    return refs.new_ref(refs.MYSTERY_CONFIG)


def _validate_window(opens_raw: Any, closes_raw: Any) -> tuple[time, time]:
    opens = v.clock_time("opens_local", opens_raw)
    closes = v.clock_time("closes_local", closes_raw)
    if opens >= closes:
        raise errors.invalid("closes_local", "Closing time must be after opening time.")
    return opens, closes


def _validate_dict_field(name: str, raw: Any, *, allowed: frozenset[str]) -> dict[str, Any]:
    """A JSON object holding only keys the platform enforces: a rule nothing checks is refused, never
    stored as if it applied."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise errors.invalid(name, f"{name} must be a JSON object.")
    if set(raw) - allowed:
        raise errors.invalid(name, f"{name} holds a rule that is not supported.")
    return dict(raw)


def _validate_evidence_constraints(raw: Any) -> dict[str, Any]:
    obj = _validate_dict_field("evidence_constraints", raw, allowed=frozenset({"max_bytes"}))
    if "max_bytes" in obj:
        mb = obj["max_bytes"]
        if isinstance(mb, bool) or not isinstance(mb, int) or not 1024 <= mb <= MAX_EVIDENCE_CAP_BYTES:
            raise errors.invalid(
                "evidence_constraints",
                f"evidence_constraints.max_bytes must be between 1024 and {MAX_EVIDENCE_CAP_BYTES}.",
            )
    return obj


def _validate_eligibility_rules(raw: Any) -> dict[str, Any]:
    obj = _validate_dict_field(
        "eligibility_rules", raw, allowed=frozenset({"require_event_checkin", "required_event_ids"})
    )
    if "require_event_checkin" in obj and not isinstance(obj["require_event_checkin"], bool):
        raise errors.invalid("eligibility_rules", "require_event_checkin must be a boolean.")
    if "required_event_ids" in obj:
        ids = obj["required_event_ids"]
        if not isinstance(ids, list) or any(
            isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in ids
        ):
            raise errors.invalid(
                "eligibility_rules", "required_event_ids must be a list of positive event IDs."
            )
        if len(ids) > 10:
            raise errors.invalid("eligibility_rules", "At most 10 required_event_ids may be set.")
    return obj


def _validate_evidence_required(raw: Any, kind: str) -> bool:
    if not isinstance(raw, bool):
        raise errors.invalid("evidence_required", "evidence_required must be a boolean.")
    if raw and kind != MysteryActivityKind.PHOTO:
        raise errors.invalid("evidence_required", "Only a PHOTO quest collects evidence.")
    return raw


def _resolve_mystery_activity(*, event_id: int | None) -> QuestActivity:
    act = (
        QuestActivity.objects.select_related("event")
        .filter(quest_type=QuestType.MYSTERY, active=True)
        .first()
    )
    if act is not None:
        if event_id is not None and act.event_id != event_id:
            raise errors.conflict(
                "event_id",
                "An active Mystery Quest activity is already bound to another event.",
                reason="ACTIVITY_EXISTS",
            )
        return act
    if event_id is not None:
        ev = RegisterableEvent.objects.filter(pk=event_id).first()
        if ev is None:
            raise errors.invalid("event_id", "There is no such event.")
    else:
        typing = (
            QuestActivity.objects.select_related("event")
            .filter(quest_type=QuestType.TYPING, active=True)
            .first()
        )
        if typing is None:
            raise errors.invalid("event_id", "Provide event_id to bind the Mystery Quest activity.")
        ev = typing.event
    return QuestActivity.objects.create(quest_type=QuestType.MYSTERY, event=ev, title="Mystery Quest")


def list_levels() -> list[dict[str, Any]]:
    qs = (
        DifficultyTier.objects.select_related("activity__event")
        .filter(activity__quest_type=QuestType.MYSTERY)
        .order_by("sort", "id")
    )
    return [level_payload(t) for t in qs]


def create_level(
    *,
    actor: Account,
    event_id: int | None,
    code: str,
    label: str,
    sort: int = 0,
    reward_coins: int = 0,
    daily_limit: int | None = None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> DifficultyTier:
    clean_code = v.code("code", code)
    clean_label = v.text("label", label, high=60)
    clean_sort = v.whole("sort", sort, low=-1000, high=1000)
    clean_reward = v.whole("reward_coins", reward_coins, low=0, high=1_000_000)
    clean_limit = None if daily_limit is None else v.whole("daily_limit", daily_limit, low=0, high=100)
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=ACTIVATE_ROLES)
        if me.role != Role.ADMIN and (clean_reward != 0 or clean_limit is not None):
            raise errors.forbidden("Only an Admin sets level coin rewards and daily limits.")
        locks.lock_counter(locks.UPDATE)
        act = _resolve_mystery_activity(event_id=event_id)
        try:
            with transaction.atomic():
                tier = DifficultyTier.objects.create(
                    activity=act,
                    code=clean_code,
                    label=clean_label,
                    sort=clean_sort,
                    reward_coins=clean_reward,
                    daily_limit=clean_limit,
                )
        except IntegrityError as exc:
            if constraint_name(exc) == "sidequest_tier_code_key":
                raise errors.conflict("code", "A Mystery level with this code already exists.") from exc
            raise
        tier = DifficultyTier.objects.select_related("activity__event").get(pk=tier.pk)
        audit.record(
            AuditAction.MYSTERY_CONFIG_CREATED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            event_ref=act.event.ref,
            target=("mystery_level", clean_code),
            metadata={"level_id": tier.pk, "code": clean_code, "reward_coins": clean_reward},
        )
        return tier


def update_level(
    *,
    actor: Account,
    level_id: int,
    changes: dict[str, Any],
    version: int,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> DifficultyTier:
    if not changes:
        raise errors.invalid("body", "The request changes nothing.")
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=ACTIVATE_ROLES)
        if me.role != Role.ADMIN and ("reward_coins" in changes or "daily_limit" in changes):
            raise errors.forbidden("Only an Admin sets level coin rewards and daily limits.")
        locks.lock_counter(locks.UPDATE)
        tier = (
            DifficultyTier.objects.select_for_update()
            .select_related("activity__event")
            .filter(pk=level_id, activity__quest_type=QuestType.MYSTERY)
            .first()
        )
        if tier is None:
            raise errors.not_found("There is no such Mystery level.")
        if tier.version != version:
            raise errors.stale_mystery_config()
        if "label" in changes:
            tier.label = v.text("label", changes["label"], high=60)
        if "sort" in changes:
            tier.sort = v.whole("sort", changes["sort"], low=-1000, high=1000)
        if "reward_coins" in changes:
            tier.reward_coins = v.whole("reward_coins", changes["reward_coins"], low=0, high=1_000_000)
        if "daily_limit" in changes:
            tier.daily_limit = (
                None
                if changes["daily_limit"] is None
                else v.whole("daily_limit", changes["daily_limit"], low=0, high=100)
            )
        if "active" in changes:
            if not isinstance(changes["active"], bool):
                raise errors.invalid("active", "active must be a boolean.")
            tier.active = changes["active"]
        tier.version += 1
        tier.save()
        audit.record(
            AuditAction.MYSTERY_CONFIG_EDITED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            event_ref=tier.activity.event.ref,
            target=("mystery_level", tier.code),
            metadata={"level_id": tier.pk, "version": tier.version},
        )
        return tier


def create_config(
    *,
    actor: Account,
    festival_day: int,
    title: str,
    description: str,
    level_id: int,
    opens_local: str,
    closes_local: str,
    activity_kind: str,
    coin_reward: int | None = None,
    attempt_limit: int | None = None,
    eligibility_rules: dict | None = None,
    completion_rules: dict | None = None,
    evidence_required: bool = False,
    evidence_constraints: dict | None = None,
    expected_answer: str | None = None,
    target_event_id: int | None = None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> MysteryQuestConfig:
    clean_day = v.whole("festival_day", festival_day, low=1, high=1000)
    clean_title = v.text("title", title, high=120)
    clean_desc = v.text("description", description, high=4000)
    opens, closes = _validate_window(opens_local, closes_local)
    kind = v.choice("activity_kind", activity_kind, tuple(MysteryActivityKind.values))
    method = KIND_TO_METHOD[kind].value
    clean_limit = None if attempt_limit is None else v.whole("attempt_limit", attempt_limit, low=1, high=100)
    clean_elig = _validate_eligibility_rules(eligibility_rules)
    clean_comp = _validate_dict_field("completion_rules", completion_rules, allowed=frozenset())
    evidence_required = _validate_evidence_required(evidence_required, kind)
    clean_econs = _validate_evidence_constraints(evidence_constraints)

    answer_digest = ""
    if kind == MysteryActivityKind.CLUE:
        if not isinstance(expected_answer, str) or not expected_answer.strip():
            raise errors.invalid("expected_answer", "A clue-solving Mystery Quest requires expected_answer.")
        if clean_limit is None:  # MQ-08: the attempt limit is what bounds guessing
            raise errors.invalid("attempt_limit", "A clue-solving Mystery Quest requires attempt_limit.")
        answer_digest = digest_answer(expected_answer)
    elif expected_answer not in (None, ""):
        raise errors.invalid("expected_answer", "Only CLUE Mystery Quests accept expected_answer.")

    if kind == MysteryActivityKind.SESSION_ATTENDANCE:
        if isinstance(target_event_id, bool) or not isinstance(target_event_id, int) or target_event_id < 1:
            raise errors.invalid(
                "target_event_id", "A session-attendance Mystery Quest requires target_event_id."
            )
    elif target_event_id is not None:
        raise errors.invalid(
            "target_event_id", "Only SESSION_ATTENDANCE Mystery Quests accept target_event_id."
        )

    with transaction.atomic():
        me = lock_actor(actor.pk, roles=AUTHOR_ROLES)
        if not FestivalDay.objects.filter(day_number=clean_day).exists():
            raise errors.invalid("festival_day", "There is no such festival day.")
        target_ev = None
        if target_event_id is not None:
            event_locks.lock_rows(RegisterableEvent, [target_event_id], locks.KEY_SHARE)
            target_ev = RegisterableEvent.objects.filter(pk=target_event_id).first()
            if target_ev is None:
                raise errors.invalid("target_event_id", "There is no such target event.")
        locks.lock_counter(locks.SHARE)
        level = (
            DifficultyTier.objects.select_related("activity__event")
            .filter(pk=level_id, activity__quest_type=QuestType.MYSTERY, active=True)
            .first()
        )
        if level is None:
            raise errors.invalid("level_id", "Select an active Mystery difficulty level.")
        resolved_reward = (
            level.reward_coins
            if coin_reward is None
            else v.whole("coin_reward", coin_reward, low=1, high=1_000_000)
        )
        if resolved_reward < 1:
            raise errors.invalid("coin_reward", "Set a coin reward of at least 1.")
        now = clock.instant()
        cfg = None
        for _ in range(refs.MAX_ATTEMPTS):
            try:
                with transaction.atomic():
                    cfg = MysteryQuestConfig.objects.create(
                        ref=_next_ref(),
                        activity=level.activity,
                        festival_day=clean_day,
                        title=clean_title,
                        description=clean_desc,
                        level=level,
                        opens_local=opens,
                        closes_local=closes,
                        attempt_limit=clean_limit,
                        eligibility_rules=clean_elig,
                        completion_rules=clean_comp,
                        evidence_required=evidence_required,
                        evidence_constraints=clean_econs,
                        activity_kind=kind,
                        verification_method=method,
                        expected_answer_digest=answer_digest,
                        target_event=target_ev,
                        coin_reward=resolved_reward,
                        version=1,
                        state=MysteryConfigState.DRAFT,
                        created_by=me,
                        created_at=now,
                    )
                break
            except IntegrityError as exc:
                if constraint_name(exc) != "sidequest_mq_ref_key":
                    raise
        if cfg is None:
            raise RuntimeError("A Mystery Quest reference could not be drawn.")
        audit.record(
            AuditAction.MYSTERY_CONFIG_CREATED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            event_ref=level.activity.event.ref,
            target=("mystery_config", cfg.ref),
            metadata={
                "quest_ref": cfg.ref,
                "festival_day": clean_day,
                "activity_kind": kind,
                "verification_method": method,
                "coin_reward": resolved_reward,
                "version": 1,
            },
        )
        return cfg


def update_config(
    *,
    actor: Account,
    quest_ref: str,
    changes: dict[str, Any],
    version: int,
    reason: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> MysteryQuestConfig:
    if not refs.MYSTERY_CONFIG_PATTERN.fullmatch(quest_ref):
        raise errors.not_found("There is no such Mystery Quest configuration.")
    if not changes:
        raise errors.invalid("body", "The request changes nothing.")
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=AUTHOR_ROLES)
        cfg = (
            MysteryQuestConfig.objects.select_for_update(of=("self",), no_key=True)
            .select_related("activity__event", "level", "target_event")
            .filter(ref=quest_ref)
            .first()
        )
        if cfg is None:
            raise errors.not_found("There is no such Mystery Quest configuration.")
        if me.role == Role.COIN_MANAGER and cfg.created_by_id != me.pk:
            raise errors.forbidden("A Coin Manager may only edit their own Mystery Quest drafts.")
        if cfg.state in (MysteryConfigState.PENDING_APPROVAL, MysteryConfigState.RETIRED):
            raise errors.conflict(
                "state",
                "Cannot edit a configuration that is pending approval or retired.",
                reason="STATE_CHANGED",
            )
        if me.role == Role.COIN_MANAGER and cfg.state != MysteryConfigState.DRAFT:
            raise errors.forbidden("A Coin Manager may only edit their own Mystery Quest drafts.")
        # MQ-03: an edit after approval needs a reason and returns the quest to PENDING_APPROVAL.
        live_edit = cfg.state in (MysteryConfigState.APPROVED, MysteryConfigState.ACTIVE)
        previous_state = cfg.state
        clean_reason = v.reason_text(reason, required=live_edit) if (live_edit or reason) else ""
        if cfg.version != version:
            raise errors.stale_mystery_config()

        updated_fields: list[str] = []
        if "festival_day" in changes:
            d = v.whole("festival_day", changes["festival_day"], low=1, high=1000)
            if not FestivalDay.objects.filter(day_number=d).exists():
                raise errors.invalid("festival_day", "There is no such festival day.")
            cfg.festival_day = d
            updated_fields.append("festival_day")
        if "title" in changes:
            cfg.title = v.text("title", changes["title"], high=120)
            updated_fields.append("title")
        if "description" in changes:
            cfg.description = v.text("description", changes["description"], high=4000)
            updated_fields.append("description")
        if "level_id" in changes:
            level_id = v.whole("level_id", changes["level_id"], low=1, high=2**63 - 1)
            lvl = DifficultyTier.objects.filter(pk=level_id, activity_id=cfg.activity_id, active=True).first()
            if lvl is None:
                raise errors.invalid("level_id", "Select an active Mystery difficulty level.")
            cfg.level = lvl
            updated_fields.append("level_id")
        if "opens_local" in changes or "closes_local" in changes:
            o = changes.get("opens_local", cfg.opens_local.strftime("%H:%M"))
            c = changes.get("closes_local", cfg.closes_local.strftime("%H:%M"))
            cfg.opens_local, cfg.closes_local = _validate_window(o, c)
            updated_fields.append("window")
        if "attempt_limit" in changes:
            raw_lim = changes["attempt_limit"]
            if raw_lim is None and cfg.activity_kind == MysteryActivityKind.CLUE:
                raise errors.invalid("attempt_limit", "A clue-solving Mystery Quest requires attempt_limit.")
            cfg.attempt_limit = (
                None if raw_lim is None else v.whole("attempt_limit", raw_lim, low=1, high=100)
            )
            updated_fields.append("attempt_limit")
        if "eligibility_rules" in changes:
            cfg.eligibility_rules = _validate_eligibility_rules(changes["eligibility_rules"])
            updated_fields.append("eligibility_rules")
        if "completion_rules" in changes:
            cfg.completion_rules = _validate_dict_field(
                "completion_rules", changes["completion_rules"], allowed=frozenset()
            )
            updated_fields.append("completion_rules")
        if "evidence_required" in changes:
            cfg.evidence_required = _validate_evidence_required(
                changes["evidence_required"], cfg.activity_kind
            )
            updated_fields.append("evidence_required")
        if "evidence_constraints" in changes:
            cfg.evidence_constraints = _validate_evidence_constraints(changes["evidence_constraints"])
            updated_fields.append("evidence_constraints")
        if "coin_reward" in changes:
            cfg.coin_reward = v.whole("coin_reward", changes["coin_reward"], low=1, high=1_000_000)
            updated_fields.append("coin_reward")
        if "expected_answer" in changes:
            if cfg.activity_kind != MysteryActivityKind.CLUE:
                raise errors.invalid("expected_answer", "Only CLUE Mystery Quests accept expected_answer.")
            raw_ans = changes["expected_answer"]
            if not isinstance(raw_ans, str) or not raw_ans.strip():
                raise errors.invalid("expected_answer", "Expected answer must not be blank.")
            cfg.expected_answer_digest = digest_answer(raw_ans)
            updated_fields.append("expected_answer")
        if "target_event_id" in changes:
            if cfg.activity_kind != MysteryActivityKind.SESSION_ATTENDANCE:
                raise errors.invalid(
                    "target_event_id", "Only SESSION_ATTENDANCE Mystery Quests accept target_event_id."
                )
            teid = changes["target_event_id"]
            if isinstance(teid, bool) or not isinstance(teid, int) or teid < 1:
                raise errors.invalid("target_event_id", "target_event_id must be a positive integer.")
            tev = RegisterableEvent.objects.filter(pk=teid).first()
            if tev is None:
                raise errors.invalid("target_event_id", "There is no such target event.")
            cfg.target_event = tev
            updated_fields.append("target_event_id")

        cfg.version += 1
        if live_edit:
            cfg.state = MysteryConfigState.PENDING_APPROVAL
            cfg.submitted_by = me
            cfg.submitted_at = clock.instant()
            cfg.approved_by = cfg.approved_at = None
            cfg.activated_by = cfg.activated_at = None
        cfg.save()
        audit.record(
            AuditAction.MYSTERY_CONFIG_EDITED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            event_ref=cfg.activity.event.ref,
            target=("mystery_config", cfg.ref),
            previous_status=previous_state,
            new_status=cfg.state,
            reason=clean_reason,
            metadata={"quest_ref": cfg.ref, "version": cfg.version, "fields": updated_fields},
        )
        return cfg


def submit_config(
    *,
    actor: Account,
    quest_ref: str,
    version: int | None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> MysteryQuestConfig:
    if not refs.MYSTERY_CONFIG_PATTERN.fullmatch(quest_ref):
        raise errors.not_found("There is no such Mystery Quest configuration.")
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=AUTHOR_ROLES)
        cfg = (
            MysteryQuestConfig.objects.select_for_update(of=("self",), no_key=True)
            .select_related("activity__event", "level", "target_event")
            .filter(ref=quest_ref)
            .first()
        )
        if cfg is None:
            raise errors.not_found("There is no such Mystery Quest configuration.")
        if me.role == Role.COIN_MANAGER and cfg.created_by_id != me.pk:
            raise errors.forbidden("A Coin Manager may only submit their own Mystery Quest drafts.")
        if version is not None and cfg.version != version:
            raise errors.stale_mystery_config()
        if cfg.state != MysteryConfigState.DRAFT:
            raise errors.conflict(
                "state", "Only DRAFT configurations can be submitted.", reason="STATE_CHANGED"
            )
        now = clock.instant()
        cfg.state = MysteryConfigState.PENDING_APPROVAL
        cfg.submitted_by = me
        cfg.submitted_at = now
        cfg.rejected_by = None
        cfg.rejected_at = None
        cfg.rejection_reason = ""
        cfg.save(
            update_fields=[
                "state",
                "submitted_by",
                "submitted_at",
                "rejected_by",
                "rejected_at",
                "rejection_reason",
            ]
        )
        audit.record(
            AuditAction.MYSTERY_CONFIG_SUBMITTED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            event_ref=cfg.activity.event.ref,
            target=("mystery_config", cfg.ref),
            previous_status=MysteryConfigState.DRAFT,
            new_status=MysteryConfigState.PENDING_APPROVAL,
            metadata={"quest_ref": cfg.ref, "version": cfg.version},
        )
        return cfg


def approve_config(
    *,
    actor: Account,
    quest_ref: str,
    version: int | None = None,
    activate: bool = False,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> MysteryQuestConfig:
    if not refs.MYSTERY_CONFIG_PATTERN.fullmatch(quest_ref):
        raise errors.not_found("There is no such Mystery Quest configuration.")
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=APPROVE_ROLES)
        cfg = (
            MysteryQuestConfig.objects.select_for_update(of=("self",), no_key=True)
            .select_related("activity__event", "level", "target_event")
            .filter(ref=quest_ref)
            .first()
        )
        if cfg is None:
            raise errors.not_found("There is no such Mystery Quest configuration.")
        if version is not None and cfg.version != version:
            raise errors.stale_mystery_config()
        if cfg.state != MysteryConfigState.PENDING_APPROVAL:
            raise errors.conflict(
                "state", "Only PENDING_APPROVAL configurations can be approved.", reason="STATE_CHANGED"
            )
        now = clock.instant()
        cfg.approved_by = me
        cfg.approved_at = now
        cfg.state = MysteryConfigState.ACTIVE if activate else MysteryConfigState.APPROVED
        if activate:
            cfg.activated_by = me
            cfg.activated_at = now
        try:
            with transaction.atomic():
                cfg.save(
                    update_fields=[
                        "state",
                        "approved_by",
                        "approved_at",
                        "activated_by",
                        "activated_at",
                    ]
                )
        except IntegrityError as exc:
            if constraint_name(exc) == "sidequest_mq_one_active":
                raise errors.conflict(
                    "festival_day",
                    "An ACTIVE Mystery Quest already exists for this day; retire it first.",
                    reason="MYSTERY_ACTIVE_EXISTS",
                ) from exc
            raise
        MysteryQuestConfigVersion.objects.create(
            config=cfg, version=cfg.version, snapshot=_snapshot(cfg), changed_by=me, changed_at=now
        )
        audit.record(
            AuditAction.MYSTERY_CONFIG_APPROVED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            event_ref=cfg.activity.event.ref,
            target=("mystery_config", cfg.ref),
            previous_status=MysteryConfigState.PENDING_APPROVAL,
            new_status=cfg.state,
            metadata={"quest_ref": cfg.ref, "version": cfg.version, "activated": activate},
        )
        return cfg


def reject_config(
    *,
    actor: Account,
    quest_ref: str,
    reason: str,
    version: int | None = None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> MysteryQuestConfig:
    if not refs.MYSTERY_CONFIG_PATTERN.fullmatch(quest_ref):
        raise errors.not_found("There is no such Mystery Quest configuration.")
    clean_reason = v.reason_text(reason, required=True)
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=APPROVE_ROLES)
        cfg = (
            MysteryQuestConfig.objects.select_for_update(of=("self",), no_key=True)
            .select_related("activity__event", "level", "target_event")
            .filter(ref=quest_ref)
            .first()
        )
        if cfg is None:
            raise errors.not_found("There is no such Mystery Quest configuration.")
        if version is not None and cfg.version != version:
            raise errors.stale_mystery_config()
        if cfg.state != MysteryConfigState.PENDING_APPROVAL:
            raise errors.conflict(
                "state", "Only PENDING_APPROVAL configurations can be rejected.", reason="STATE_CHANGED"
            )
        now = clock.instant()
        cfg.state = MysteryConfigState.DRAFT
        cfg.rejected_by = me
        cfg.rejected_at = now
        cfg.rejection_reason = clean_reason
        cfg.save(update_fields=["state", "rejected_by", "rejected_at", "rejection_reason"])
        audit.record(
            AuditAction.MYSTERY_CONFIG_REJECTED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            event_ref=cfg.activity.event.ref,
            target=("mystery_config", cfg.ref),
            previous_status=MysteryConfigState.PENDING_APPROVAL,
            new_status=MysteryConfigState.DRAFT,
            reason=clean_reason,
            metadata={"quest_ref": cfg.ref, "version": cfg.version},
        )
        return cfg


def activate_config(
    *,
    actor: Account,
    quest_ref: str,
    version: int | None = None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> MysteryQuestConfig:
    if not refs.MYSTERY_CONFIG_PATTERN.fullmatch(quest_ref):
        raise errors.not_found("There is no such Mystery Quest configuration.")
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=ACTIVATE_ROLES)
        cfg = (
            MysteryQuestConfig.objects.select_for_update(of=("self",), no_key=True)
            .select_related("activity__event", "level", "target_event")
            .filter(ref=quest_ref)
            .first()
        )
        if cfg is None:
            raise errors.not_found("There is no such Mystery Quest configuration.")
        if version is not None and cfg.version != version:
            raise errors.stale_mystery_config()
        if cfg.state != MysteryConfigState.APPROVED or cfg.approved_by_id is None:
            raise errors.conflict(
                "state",
                "Only an Admin-approved configuration can be activated (FR-SQ-56a).",
                reason="STATE_CHANGED",
            )
        now = clock.instant()
        cfg.state = MysteryConfigState.ACTIVE
        cfg.activated_by = me
        cfg.activated_at = now
        try:
            with transaction.atomic():
                cfg.save(update_fields=["state", "activated_by", "activated_at"])
        except IntegrityError as exc:
            if constraint_name(exc) == "sidequest_mq_one_active":
                raise errors.conflict(
                    "festival_day",
                    "An ACTIVE Mystery Quest already exists for this day; retire it first.",
                    reason="MYSTERY_ACTIVE_EXISTS",
                ) from exc
            raise
        audit.record(
            AuditAction.MYSTERY_CONFIG_ACTIVATED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            event_ref=cfg.activity.event.ref,
            target=("mystery_config", cfg.ref),
            previous_status=MysteryConfigState.APPROVED,
            new_status=MysteryConfigState.ACTIVE,
            metadata={"quest_ref": cfg.ref, "festival_day": cfg.festival_day, "version": cfg.version},
        )
        return cfg


def retire_config(
    *,
    actor: Account,
    quest_ref: str,
    version: int | None = None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> MysteryQuestConfig:
    if not refs.MYSTERY_CONFIG_PATTERN.fullmatch(quest_ref):
        raise errors.not_found("There is no such Mystery Quest configuration.")
    with transaction.atomic():
        me = lock_actor(actor.pk, roles=ACTIVATE_ROLES)
        cfg = (
            MysteryQuestConfig.objects.select_for_update(of=("self",), no_key=True)
            .select_related("activity__event", "level", "target_event")
            .filter(ref=quest_ref)
            .first()
        )
        if cfg is None:
            raise errors.not_found("There is no such Mystery Quest configuration.")
        if version is not None and cfg.version != version:
            raise errors.stale_mystery_config()
        if cfg.state not in (MysteryConfigState.APPROVED, MysteryConfigState.ACTIVE):
            raise errors.conflict(
                "state",
                "Only APPROVED or ACTIVE configurations can be retired.",
                reason="STATE_CHANGED",
            )
        previous = cfg.state
        now = clock.instant()
        cfg.state = MysteryConfigState.RETIRED
        cfg.retired_by = me
        cfg.retired_at = now
        cfg.save(update_fields=["state", "retired_by", "retired_at"])
        audit.record(
            AuditAction.MYSTERY_CONFIG_RETIRED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            event_ref=cfg.activity.event.ref,
            target=("mystery_config", cfg.ref),
            previous_status=previous,
            new_status=MysteryConfigState.RETIRED,
            metadata={"quest_ref": cfg.ref, "festival_day": cfg.festival_day, "version": cfg.version},
        )
        return cfg


def _cfg_qs():
    return MysteryQuestConfig.objects.select_related("activity__event", "level", "target_event", "created_by")


def _readable_by(actor: Account):
    """A Coin Manager reads only their own proposals (owner decision of 17 December 2026, ED-C16 item 7)."""
    qs = _cfg_qs()
    return qs.filter(created_by_id=actor.pk) if actor.role == Role.COIN_MANAGER else qs


def list_configs(*, actor: Account, day: int | None = None, state: str | None = None) -> list[dict[str, Any]]:
    qs = _readable_by(actor).order_by("festival_day", "-id")
    if day is not None:
        qs = qs.filter(festival_day=day)
    if state is not None:
        qs = qs.filter(state=state)
    return [config_payload(c) for c in qs]


def get_config(*, actor: Account, quest_ref: str) -> dict[str, Any]:
    if not refs.MYSTERY_CONFIG_PATTERN.fullmatch(quest_ref):
        raise errors.not_found("There is no such Mystery Quest configuration.")
    cfg = _readable_by(actor).filter(ref=quest_ref).first()  # another's proposal is 404, as an unknown one
    if cfg is None:
        raise errors.not_found("There is no such Mystery Quest configuration.")
    return config_payload(cfg)


def is_window_open(cfg: MysteryQuestConfig, now) -> bool:
    local = now.astimezone(clock.IST).time()
    return cfg.opens_local <= local < cfg.closes_local


def participant_is_eligible(cfg: MysteryQuestConfig, participant: Account) -> bool:
    if participant.role != Role.PARTICIPANT:
        return False
    if participant.state != AccountState.ACTIVE or participant.security_state != SecurityState.NONE:
        return False
    reg = eligibility.registration_for(cfg.activity.event_id, participant.pk)
    if reg is None:
        return False
    rules = cfg.eligibility_rules or {}
    if rules.get("require_event_checkin") and reg.state != "CHECKED_IN":
        return False
    req_events = rules.get("required_event_ids") or []
    if req_events:
        matched = set(
            Registration.objects.filter(
                participant_id=participant.pk,
                event_id__in=req_events,
                state__in=eligibility.CONFIRMED_STATES,
            ).values_list("event_id", flat=True)
        )
        if not set(req_events).issubset(matched):
            return False
    return True


def active_mystery_for_now(now) -> MysteryQuestConfig | None:
    """Authoritative check: active, Admin-approved, today's IST day, inside opens_local..closes_local."""
    day = clock.festival_day_of(now)
    if day is None:
        return None
    cfg = (
        MysteryQuestConfig.objects.select_related("activity__event", "level", "target_event")
        .filter(
            festival_day=day,
            state=MysteryConfigState.ACTIVE,
            approved_by__isnull=False,
        )
        .first()
    )
    if cfg is None or not is_window_open(cfg, now):
        return None
    return cfg


def max_photo_bytes(cfg: MysteryQuestConfig) -> int:
    settings_max = SideQuestSettings.objects.get(pk=1).evidence_max_bytes
    raw_cfg_max = (cfg.evidence_constraints or {}).get("max_bytes")
    cap = settings_max
    if isinstance(raw_cfg_max, int) and raw_cfg_max >= 1024:
        cap = min(cap, raw_cfg_max)
    return min(cap, MAX_EVIDENCE_CAP_BYTES)


def today_for_participant(*, participant: Account) -> dict[str, Any]:
    """Participant GET /api/sidequest/mystery/today (FR-SQ-56a, 58; FR-DATA-11a, 11c; AT-SQ-53).

    Strictly zero-oracle: returns `{"available": False}` identically whether absent, draft/pending,
    retired, not yet open, closed, or participant unregistered/ineligible. Never exposes expected_answer.
    """
    now = clock.instant()
    cfg = active_mystery_for_now(now)
    if cfg is None or not participant_is_eligible(cfg, participant):
        return {"available": False}

    ctx = limits.build_context(
        participant_id=participant.pk,
        activity=cfg.activity,
        tier=cfg.level,
        day=cfg.festival_day,
        mystery_limit=cfg.attempt_limit,
    )
    ev = limits.evaluate(ctx)
    past = [
        {
            "ref": a.ref,
            "state": a.state,
            "activity_kind": a.activity_kind,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "completed_at": a.completed_at.isoformat() if a.completed_at else None,
            "rewarded": a.state == AttemptState.REWARDED,
        }
        for a in Attempt.objects.filter(
            participant_id=participant.pk,
            mystery_config_id=cfg.pk,
        ).order_by("-id")[:20]
    ]
    return {
        "available": True,
        "quest": {
            "ref": cfg.ref,
            "festival_day": cfg.festival_day,
            "title": cfg.title,
            "description": cfg.description,
            "level": {"code": cfg.level.code, "label": cfg.level.label},
            "opens_local": cfg.opens_local.strftime("%H:%M"),
            "closes_local": cfg.closes_local.strftime("%H:%M"),
            "activity_kind": cfg.activity_kind,
            "verification_method": cfg.verification_method,
            "coin_reward": cfg.coin_reward,
            "evidence_required": cfg.evidence_required,
            "max_photo_bytes": max_photo_bytes(cfg)
            if cfg.activity_kind == MysteryActivityKind.PHOTO
            else None,
            "completion_rules": dict(cfg.completion_rules or {}),
            "target_event_ref": cfg.target_event.ref if cfg.target_event_id else None,
            "attempts_used_today": ev.used_today,
            "attempts_remaining": ev.remaining,
            "attempts": past,
        },
    }
