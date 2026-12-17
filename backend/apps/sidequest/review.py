"""SideQuest attempt review, bulk approve, force-settle, queue and detail selectors (4.8c C.3, ED-15 to 18).

Lock order (merged G0..G12, §C.3):
  0. Plain read of `participant_id`, `festival_day`, `event_id` (immutable).
  1. G0 day lock shared (`sq_locks.day_lock(day, shared=True)`).
  2. G1 + G3 (`engine.lock` when coins may move; else `events.scope.lock_actor(..., also=[participant_id])`).
  3. G8 / G9 event KEY SHARE & `SIDEQUEST_REVIEW` grant / assignment re-read.
  4. G12 `Attempt` `FOR NO KEY UPDATE`, then open `ProctorFlag`s `FOR NO KEY UPDATE`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import transaction

from apps.accounts.models import Account, Role
from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError
from apps.events import locks as event_locks
from apps.events.models import RegisterableEvent
from apps.events.scope import is_assigned_under_share_lock, lock_actor
from apps.ledger import engine
from apps.ledger.engine import Actor

from . import attempts, clock, errors, rewards, routing, scope
from . import locks as sq_locks
from . import validation as v
from .models import (
    Attempt,
    AttemptState,
    FlagResolution,
    ProctorFlag,
    ResolutionKind,
    ReviewDecision,
    ReviewDecisionKind,
    SideQuestSettings,
)
from .tier_terms import tier_as_attempted

REVIEWABLE_STATES = frozenset({AttemptState.SUBMITTED, AttemptState.UNDER_REVIEW, AttemptState.FLAGGED})
MAX_BULK = 50
MAX_QUEUE = 200


@dataclass(frozen=True)
class ReviewOutcome:
    attempt: Attempt
    decision: ReviewDecision
    flags_resolved: int
    reward_entry_ref: str | None
    first_completion_entry_ref: str | None


def _resolve_open_flags(
    open_flags: list[ProctorFlag], *, kind: str, decision: str, actor: Account, now, reason: str
) -> int:
    for flag in open_flags:
        FlagResolution.objects.create(
            flag=flag,
            kind=kind,
            decision=decision,
            resolved_by=actor,
            resolved_at=now,
            reason=reason,
        )
    return len(open_flags)


def _apply_rejection(
    *,
    attempt: Attempt,
    actor: Account,
    event_ref: str,
    perm: str,
    open_flags: list[ProctorFlag],
    now,
    decision: str,
    resolution_kind: str,
    reason_code: str,
    notes: str,
    reason: str,
    threshold_unmet: str = "",
    forced: bool = False,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> ReviewOutcome:
    n_flags = _resolve_open_flags(
        open_flags, kind=resolution_kind, decision=decision, actor=actor, now=now, reason=reason
    )
    target_state = (
        AttemptState.DISQUALIFIED if decision == ReviewDecisionKind.DISQUALIFY else AttemptState.REJECTED
    )
    dec = ReviewDecision.objects.create(
        attempt=attempt,
        decision=decision,
        reviewer=actor,
        reason_code=reason_code,
        notes=notes,
        decided_at=now,
        forced=forced,
        threshold_unmet=threshold_unmet,
    )
    attempt.reviewed_by = actor
    attempt.reviewed_at = now
    attempt.review_decision = decision
    attempt.review_notes = notes
    attempts.transition(attempt, target_state)
    attempt.save(update_fields=["reviewed_by", "reviewed_at", "review_decision", "review_notes"])

    if forced:
        action = AuditAction.SIDEQUEST_ATTEMPT_FORCE_SETTLED
    elif target_state == AttemptState.DISQUALIFIED:
        action = AuditAction.SIDEQUEST_ATTEMPT_DISQUALIFIED
    else:
        action = AuditAction.SIDEQUEST_ATTEMPT_REJECTED
    audit.record(
        action,
        actor=actor,
        correlation_id=correlation_id,
        source_address=source_address,
        participant=participant_of(attempt.participant),
        event_ref=event_ref,
        actor_permission=perm,
        target=("attempt", attempt.ref),
        reason=reason,
        metadata={
            "attempt_ref": attempt.ref,
            "decision": decision,
            "reason_code": reason_code,
            "threshold_unmet": threshold_unmet or None,
            "flags_resolved": n_flags,
            "forced": forced,
        },
    )
    return ReviewOutcome(
        attempt=attempt,
        decision=dec,
        flags_resolved=n_flags,
        reward_entry_ref=None,
        first_completion_entry_ref=None,
    )


def _apply_approval(
    *,
    session: engine.Session,
    attempt: Attempt,
    actor: Account,
    event: RegisterableEvent,
    perm: str,
    open_flags: list[ProctorFlag],
    now,
    resolution_kind: str,
    reason_code: str,
    notes: str,
    forced: bool,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> ReviewOutcome:
    mystery_manual = attempt.mystery_config_id is not None and attempt.verification_method != "FILE_IMPORT"
    if not mystery_manual:
        if attempt.result_row_id is None:
            raise errors.no_result()
        unmet, uncheckable = routing.evaluate_thresholds(
            tier_as_attempted(attempt, attempt.tier),
            accuracy=attempt.accuracy,
            score=attempt.score,
            speed=attempt.speed,
        )
        if uncheckable:
            raise errors.threshold_uncheckable(uncheckable[0])
    else:
        unmet = None
    if unmet is not None:
        fail_code = f"{routing.THRESHOLD_NOT_MET}:{unmet}"
        return _apply_rejection(
            attempt=attempt,
            actor=actor,
            event_ref=event.ref,
            perm=perm,
            open_flags=open_flags,
            now=now,
            decision=ReviewDecisionKind.REJECT,
            resolution_kind=resolution_kind,
            reason_code=reason_code or fail_code,
            notes=notes,
            reason=notes or f"Threshold not met: {unmet}",
            threshold_unmet=fail_code,
            forced=forced,
            correlation_id=correlation_id,
            source_address=source_address,
        )

    flag_reason = notes or "Approved on review"
    n_flags = _resolve_open_flags(
        open_flags, kind=resolution_kind, decision="APPROVE", actor=actor, now=now, reason=flag_reason
    )
    file_ref = attempt.result_file.ref if attempt.result_file_id else ""
    rewarded = rewards.issue_for_approved(
        session=session,
        attempt=attempt,
        reviewer=actor,
        now=now,
        correlation_id=correlation_id,
        event_ref=event.ref,
        file_ref=file_ref,
        notes=notes,
        by_human=True,
    )
    dec = ReviewDecision.objects.create(
        attempt=attempt,
        decision=ReviewDecisionKind.APPROVE,
        reviewer=actor,
        reason_code=reason_code,
        notes=notes,
        decided_at=now,
        forced=forced,
    )
    r_ref = rewarded.reward_entry.ref if rewarded.reward_entry is not None else None
    f_ref = rewarded.first_completion_entry.ref if rewarded.first_completion_entry is not None else None
    audit.record(
        AuditAction.SIDEQUEST_ATTEMPT_FORCE_SETTLED if forced else AuditAction.SIDEQUEST_ATTEMPT_APPROVED,
        actor=actor,
        correlation_id=correlation_id,
        source_address=source_address,
        participant=participant_of(attempt.participant),
        event_ref=event.ref,
        actor_permission=perm,
        target=("attempt", attempt.ref),
        reason=notes if forced else "",
        metadata={
            "attempt_ref": attempt.ref,
            "event_ref": event.ref,
            "file_ref": file_ref or None,
            "reviewer_id": actor.pk,
            "reward_entry_ref": r_ref,
            "first_completion_entry_ref": f_ref,
            "is_first_completion": rewarded.is_first_completion,
            "flags_resolved": n_flags,
            "forced": forced,
        },
    )
    return ReviewOutcome(
        attempt=rewarded.attempt,
        decision=dec,
        flags_resolved=n_flags,
        reward_entry_ref=r_ref,
        first_completion_entry_ref=f_ref,
    )


def review_attempt(
    *,
    actor_id: int,
    attempt_ref: str,
    decision: str,
    reason_code: str = "",
    notes: str = "",
    expected_version: int | None = None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> ReviewOutcome:
    """Human review decision (`APPROVE` | `REJECT` | `DISQUALIFY` | `ESCALATE`)."""
    v.attempt_ref_or_404(attempt_ref)
    dec_kind = v.choice("decision", decision, tuple(ReviewDecisionKind.values))
    clean_code = v.text("reason_code", reason_code, high=64, required=False)
    clean_notes = v.text("notes", notes, high=2000, required=False)
    # codes the service writes itself (force settlement, direct verification): a reviewer may not claim one
    if clean_code.upper() == "MYSTERY_VERIFIED" or clean_code.upper().startswith("FORCE_SETTLE"):
        raise errors.invalid("reason_code", "This reason code is reserved.")
    action_reason = clean_notes or clean_code
    if dec_kind in (ReviewDecisionKind.REJECT, ReviewDecisionKind.DISQUALIFY) and not action_reason:
        raise errors.invalid("notes", "Provide notes or a reason code for rejection or disqualification.")

    head = (
        Attempt.objects.filter(ref=attempt_ref)
        .values("id", "participant_id", "festival_day", "event_id")
        .first()
    )
    if head is None:
        raise errors.not_found("There is no such attempt.")

    def run_approve() -> ReviewOutcome:
        with transaction.atomic():
            sq_locks.day_lock(head["festival_day"], shared=True)
            session = engine.lock(
                participants=[head["participant_id"]],
                actor=Actor.staff(actor_id, roles=scope.REVIEW_ROLES),
            )
            me = session.actor_account
            event_locks.lock_rows(RegisterableEvent, [head["event_id"]], event_locks.KEY_SHARE)
            event = RegisterableEvent.objects.get(pk=head["event_id"])
            now = clock.instant()
            perm = scope.require_reviewer(me, event, now=now)
            attempt = (
                Attempt.objects.select_for_update(of=("self",), no_key=True)
                .select_related("tier", "result_file", "participant")
                .get(pk=head["id"])
            )
            open_flags = sq_locks.lock_open_flags_share(attempt.pk)
            if attempt.state not in REVIEWABLE_STATES:
                raise errors.state_changed()
            if expected_version is not None and attempt.version != expected_version:
                raise errors.stale_attempt()
            if attempt.escalated_at is not None and me.role != Role.ADMIN:
                raise errors.escalation_required()
            return _apply_approval(
                session=session,
                attempt=attempt,
                actor=me,
                event=event,
                perm=perm,
                open_flags=open_flags,
                now=now,
                resolution_kind=ResolutionKind.REVIEWED,
                reason_code=clean_code,
                notes=clean_notes,
                forced=False,
                correlation_id=correlation_id,
                source_address=source_address,
            )

    def run_non_coin() -> ReviewOutcome:
        with transaction.atomic():
            sq_locks.day_lock(head["festival_day"], shared=True)
            me = lock_actor(actor_id, roles=scope.REVIEW_ROLES, also=[head["participant_id"]])
            event_locks.lock_rows(RegisterableEvent, [head["event_id"]], event_locks.KEY_SHARE)
            event = RegisterableEvent.objects.get(pk=head["event_id"])
            now = clock.instant()
            perm = scope.require_reviewer(me, event, now=now)
            attempt = (
                Attempt.objects.select_for_update(of=("self",), no_key=True)
                .select_related("participant")
                .get(pk=head["id"])
            )
            open_flags = sq_locks.lock_open_flags_share(attempt.pk)
            if attempt.state not in REVIEWABLE_STATES:
                raise errors.state_changed()
            if expected_version is not None and attempt.version != expected_version:
                raise errors.stale_attempt()
            if attempt.escalated_at is not None and me.role != Role.ADMIN:
                raise errors.escalation_required()

            if dec_kind == ReviewDecisionKind.ESCALATE:
                dec = ReviewDecision.objects.create(
                    attempt=attempt,
                    decision=ReviewDecisionKind.ESCALATE,
                    reviewer=me,
                    reason_code=clean_code,
                    notes=clean_notes,
                    decided_at=now,
                )
                extra: dict[str, object] = {
                    "reviewed_by": me,
                    "reviewed_at": now,
                    "review_decision": ReviewDecisionKind.ESCALATE,
                    "review_notes": clean_notes,
                }
                if attempt.escalated_at is None:
                    extra["escalated_at"] = now
                if attempt.state == AttemptState.SUBMITTED:
                    attempts.transition(attempt, AttemptState.UNDER_REVIEW, extra_fields=extra)
                else:
                    # Keep FLAGGED as FLAGGED (SQB-11/12) and UNDER_REVIEW as UNDER_REVIEW.
                    attempts.bump_version(attempt, extra)
                audit.record(
                    AuditAction.SIDEQUEST_ATTEMPT_ESCALATED,
                    actor=me,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    participant=participant_of(attempt.participant),
                    event_ref=event.ref,
                    actor_permission=perm,
                    target=("attempt", attempt.ref),
                    metadata={
                        "attempt_ref": attempt.ref,
                        "reason_code": clean_code,
                        "escalated_at": attempt.escalated_at.isoformat() if attempt.escalated_at else None,
                    },
                )
                return ReviewOutcome(
                    attempt=attempt,
                    decision=dec,
                    flags_resolved=0,
                    reward_entry_ref=None,
                    first_completion_entry_ref=None,
                )

            return _apply_rejection(
                attempt=attempt,
                actor=me,
                event_ref=event.ref,
                perm=perm,
                open_flags=open_flags,
                now=now,
                decision=dec_kind,
                resolution_kind=ResolutionKind.REVIEWED,
                reason_code=clean_code,
                notes=clean_notes,
                reason=action_reason,
                forced=False,
                correlation_id=correlation_id,
                source_address=source_address,
            )

    if dec_kind == ReviewDecisionKind.APPROVE:
        return engine.run(run_approve)
    return run_non_coin()


def force_settle(
    *,
    actor_id: int,
    attempt_ref: str,
    outcome: str,
    reason: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> ReviewOutcome:
    """FR-SQ-46 / SQB-12: Admin force-settle on a `FLAGGED` attempt (`APPROVE` or `DENY`), reason required."""
    v.attempt_ref_or_404(attempt_ref)
    choice = v.choice("outcome", outcome, ("APPROVE", "DENY"))
    clean_reason = v.reason_text(reason, required=True)

    head = (
        Attempt.objects.filter(ref=attempt_ref)
        .values("id", "participant_id", "festival_day", "event_id")
        .first()
    )
    if head is None:
        raise errors.not_found("There is no such attempt.")

    def run_approve() -> ReviewOutcome:
        with transaction.atomic():
            sq_locks.day_lock(head["festival_day"], shared=True)
            session = engine.lock(
                participants=[head["participant_id"]],
                actor=Actor.staff(actor_id, roles=scope.FORCE_SETTLE_ROLES),
            )
            me = session.actor_account
            event_locks.lock_rows(RegisterableEvent, [head["event_id"]], event_locks.KEY_SHARE)
            event = RegisterableEvent.objects.get(pk=head["event_id"])
            attempt = (
                Attempt.objects.select_for_update(of=("self",), no_key=True)
                .select_related("tier", "result_file", "participant")
                .get(pk=head["id"])
            )
            open_flags = sq_locks.lock_open_flags_share(attempt.pk)
            if attempt.state != AttemptState.FLAGGED:
                raise errors.state_changed("Only FLAGGED attempts can be force-settled.")
            return _apply_approval(
                session=session,
                attempt=attempt,
                actor=me,
                event=event,
                perm="DIRECT",
                open_flags=open_flags,
                now=clock.instant(),
                resolution_kind=ResolutionKind.FORCE_SETTLED,
                reason_code="FORCE_SETTLE",
                notes=clean_reason,
                forced=True,
                correlation_id=correlation_id,
                source_address=source_address,
            )

    def run_deny() -> ReviewOutcome:
        with transaction.atomic():
            sq_locks.day_lock(head["festival_day"], shared=True)
            me = lock_actor(actor_id, roles=scope.FORCE_SETTLE_ROLES, also=[head["participant_id"]])
            event_locks.lock_rows(RegisterableEvent, [head["event_id"]], event_locks.KEY_SHARE)
            event = RegisterableEvent.objects.get(pk=head["event_id"])
            attempt = (
                Attempt.objects.select_for_update(of=("self",), no_key=True)
                .select_related("participant")
                .get(pk=head["id"])
            )
            open_flags = sq_locks.lock_open_flags_share(attempt.pk)
            if attempt.state != AttemptState.FLAGGED:
                raise errors.state_changed("Only FLAGGED attempts can be force-settled.")
            return _apply_rejection(
                attempt=attempt,
                actor=me,
                event_ref=event.ref,
                perm="DIRECT",
                open_flags=open_flags,
                now=clock.instant(),
                decision=ReviewDecisionKind.REJECT,
                resolution_kind=ResolutionKind.FORCE_SETTLED,
                reason_code="FORCE_SETTLE_DENY",
                notes=clean_reason,
                reason=clean_reason,
                forced=True,
                correlation_id=correlation_id,
                source_address=source_address,
            )

    if choice == "APPROVE":
        return engine.run(run_approve)
    return run_deny()


def bulk_approve(
    *,
    actor_id: int,
    attempt_refs: list[str],
    notes: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> list[dict]:
    """SC-7: Approve <= 50 clean `SUBMITTED` attempts, ONE TRANSACTION PER ATTEMPT so one slow/refused
    attempt never rolls back or locks the others."""
    if not isinstance(attempt_refs, list) or not 1 <= len(attempt_refs) <= MAX_BULK:
        raise errors.bulk_limit()
    seen: set[str] = set()
    cleaned_refs: list[str] = []
    for raw in attempt_refs:
        if not isinstance(raw, str):
            raise errors.invalid("attempts", "Each entry must be an attempt reference.")
        ref = v.attempt_ref_or_404(raw) if raw.startswith("AT-") else None
        if ref is None:
            raise errors.invalid("attempts", f"Invalid attempt reference: {raw}")
        if ref not in seen:
            seen.add(ref)
            cleaned_refs.append(ref)
    clean_notes = v.text("notes", notes, high=2000, required=False)

    # Verify actor role/state up front before running per-attempt loop.
    from apps.accounts.services.actors import current_actor

    current_actor(actor_id, roles=scope.REVIEW_ROLES)

    results: list[dict] = []
    for ref in cleaned_refs:
        per_cid = audit.new_correlation_id() if len(cleaned_refs) > 1 else correlation_id
        head = (
            Attempt.objects.filter(ref=ref).values("id", "participant_id", "festival_day", "event_id").first()
        )
        if head is None:
            results.append({"ref": ref, "status": "skipped", "reason": "NOT_FOUND"})
            continue
        try:
            outcome = _bulk_approve_one(
                actor_id=actor_id,
                head=head,
                notes=clean_notes,
                correlation_id=per_cid,
                source_address=source_address,
            )
        except ApiError as exc:
            results.append(
                {
                    "ref": ref,
                    "status": "forbidden" if exc.status == 403 else "refused",
                    "reason": (exc.extra or {}).get("reason") or exc.code,
                    "message": exc.message,
                }
            )
            continue
        results.append(outcome)
    return results


def _bulk_approve_one(
    *,
    actor_id: int,
    head: dict,
    notes: str,
    correlation_id: uuid.UUID,
    source_address: str | None,
) -> dict:
    def tx() -> dict:
        with transaction.atomic():
            sq_locks.day_lock(head["festival_day"], shared=True)
            session = engine.lock(
                participants=[head["participant_id"]],
                actor=Actor.staff(actor_id, roles=scope.REVIEW_ROLES),
            )
            me = session.actor_account
            event_locks.lock_rows(RegisterableEvent, [head["event_id"]], event_locks.KEY_SHARE)
            event = RegisterableEvent.objects.get(pk=head["event_id"])
            now = clock.instant()
            perm = scope.require_reviewer(me, event, now=now)
            attempt = (
                Attempt.objects.select_for_update(of=("self",), no_key=True)
                .select_related("tier", "result_file", "participant")
                .get(pk=head["id"])
            )
            has_open_flag = ProctorFlag.objects.filter(
                attempt_id=attempt.pk, resolution__isnull=True
            ).exists()
            if attempt.state != AttemptState.SUBMITTED or attempt.review_reason or has_open_flag:
                return {"ref": attempt.ref, "status": "skipped", "reason": "NOT_ELIGIBLE"}
            if attempt.escalated_at is not None and me.role != Role.ADMIN:
                raise errors.escalation_required()
            res = _apply_approval(
                session=session,
                attempt=attempt,
                actor=me,
                event=event,
                perm=perm,
                open_flags=[],
                now=now,
                resolution_kind=ResolutionKind.REVIEWED,
                reason_code="",
                notes=notes,
                forced=False,
                correlation_id=correlation_id,
                source_address=source_address,
            )
            return {
                "ref": res.attempt.ref,
                "status": "approved"
                if res.attempt.state in (AttemptState.APPROVED, AttemptState.REWARDED)
                else "rejected",
                "state": res.attempt.state,
                "reward_entry_ref": res.reward_entry_ref,
                "first_completion_entry_ref": res.first_completion_entry_ref,
            }

    return engine.run(tx)


def review_queue(
    actor: Account,
    *,
    state: str | None = None,
    review_reason: str | None = None,
    day: int | None = None,
    session_ref: str | None = None,
    flagged: bool | None = None,
    quest_type: str | None = None,
) -> list[dict]:
    """Queue items for `REVIEW_ATTEMPTS` callers. Never returns participant names/UUIDs/SAP/handles."""
    qs = Attempt.objects.select_related(
        "activity",
        "tier",
        "event",
        "session",
        "terminal_assigned",
        "mystery_config",
        "mystery_config_version",
        "mystery_photo",
    ).order_by("-id")
    if state is not None:
        qs = qs.filter(state=state)
    else:
        qs = qs.filter(state__in=[AttemptState.SUBMITTED, AttemptState.UNDER_REVIEW, AttemptState.FLAGGED])
    if review_reason is not None:
        if review_reason == "":
            qs = qs.filter(review_reason="")
        else:
            qs = qs.filter(review_reason=review_reason)
    if day is not None:
        qs = qs.filter(festival_day=day)
    if session_ref is not None:
        qs = qs.filter(session__ref=session_ref)
    if quest_type is not None:
        qs = qs.filter(activity__quest_type=quest_type)

    now = clock.instant()
    permitted = scope.reviewable_event_ids(actor, now=now)
    if permitted is not None:
        if not permitted:
            return []
        qs = qs.filter(event_id__in=permitted)
    rows = list(qs[:MAX_QUEUE])
    if actor.role not in scope.DIRECT_ROLES:
        rows = [r for r in rows if scope.has_sidequest_review(actor, r.event, now=now)]
    attempt_ids = [r.pk for r in rows]
    open_flag_counts: dict[int, int] = {}
    for aid in ProctorFlag.objects.filter(attempt_id__in=attempt_ids, resolution__isnull=True).values_list(
        "attempt_id", flat=True
    ):
        open_flag_counts[aid] = open_flag_counts.get(aid, 0) + 1

    out: list[dict] = []
    for a in rows:
        flag_count = open_flag_counts.get(a.pk, 0)
        if flagged is True and flag_count == 0 and a.state != AttemptState.FLAGGED:
            continue
        if flagged is False and (flag_count > 0 or a.state == AttemptState.FLAGGED):
            continue
        out.append(
            {
                "ref": a.ref,
                "state": a.state,
                "version": a.version,
                "event_ref": a.event.ref,
                "session_ref": a.session.ref if a.session_id else None,
                "festival_day": a.festival_day,
                "attempt_number_for_day": a.attempt_number_for_day,
                "quest_type": a.activity.quest_type,
                "activity_kind": a.activity_kind or None,
                "mystery_ref": a.mystery_config.ref if a.mystery_config_id else None,
                "mystery_title": (
                    a.mystery_config_version.snapshot.get("title") if a.mystery_config_version_id else None
                ),
                "mystery_photo_ref": a.mystery_photo.ref if a.mystery_photo_id else None,
                "tier": a.tier.code,
                "tier_label": a.tier.label,
                "terminal": a.terminal_assigned.code if a.terminal_assigned_id else None,
                "terminal_reported": a.terminal_reported or None,
                "review_reason": a.review_reason or None,
                "review_reasons": list(a.review_reasons or []),
                "open_flags": flag_count,
                "escalated": a.escalated_at is not None,
                "is_retrospective": a.is_retrospective,
                "accuracy": str(a.accuracy) if a.accuracy is not None else None,
                "time_taken_ms": a.time_taken_ms,
                "score": str(a.score) if a.score is not None else None,
                "speed": str(a.speed) if a.speed is not None else None,
                "started_at": a.started_at.isoformat(),
                "completed_at": a.completed_at.isoformat() if a.completed_at else None,
                "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None,
            }
        )
    return out


def attempt_detail(*, actor_id: int, attempt_ref: str) -> dict:
    """`GET /api/staff/sidequest/attempts/:ref` (`VIEW_ATTEMPTS`). Depth is FULL (Admin, SQM,
    SIDEQUEST_REVIEW EC) or LIMITED (Proctor/assigned EC: refs/timings + own flags/notes only, no PII)."""
    v.attempt_ref_or_404(attempt_ref)
    head = Attempt.objects.filter(ref=attempt_ref).values("id", "event_id", "session_id").first()
    if head is None:
        raise errors.not_found("There is no such attempt.")

    with transaction.atomic():
        me = lock_actor(actor_id, roles=scope.VIEW_ATTEMPT_ROLES)
        event = RegisterableEvent.objects.get(pk=head["event_id"])
        assigned = (
            is_assigned_under_share_lock(me.pk, head["event_id"])
            if me.role == Role.EVENT_COORDINATOR
            else False
        )
        attempt = (
            Attempt.objects.select_related(
                "participant",
                "activity",
                "event",
                "activity",
                "session",
                "tier",
                "terminal_assigned",
                "result_file",
                "reward_entry",
                "first_completion_entry",
                "reviewed_by",
                "mystery_config",
                "mystery_config_version",
                "mystery_photo",
            )
            .filter(pk=head["id"])
            .first()
        )
        now = clock.instant()
        settings_row = SideQuestSettings.objects.get(pk=1)
        visibility = scope.attempt_visibility(
            me,
            attempt=attempt,
            session=attempt.session,
            event=event,
            assigned=assigned,
            window_minutes=settings_row.result_upload_window_minutes,
            now=now,
        )

    flags_qs = attempt.flags.select_related("resolution", "session").order_by("created_at", "id")
    notes_qs = attempt.notes.select_related("stored_file", "flag").order_by("created_at", "id")
    if visibility == "LIMITED":
        flags_qs = flags_qs.filter(raised_by_id=me.pk)
        notes_qs = notes_qs.filter(author_id=me.pk)

    flag_list = []
    for f in flags_qs:
        res = getattr(f, "resolution", None)
        flag_list.append(
            {
                "ref": f.ref,
                "observation": f.observation,
                "reason": f.reason,
                "recommended_outcome": f.recommended_outcome or None,
                "terminal_code": f.terminal_code,
                "is_post_reward": f.is_post_reward,
                "created_at": f.created_at.isoformat() if f.created_at else None,
                "own": f.raised_by_id == me.pk,
                "resolution": (
                    {
                        "kind": res.kind,
                        "decision": res.decision,
                        "resolved_at": res.resolved_at.isoformat(),
                        "reason": res.reason,
                    }
                    if res is not None
                    else None
                ),
            }
        )

    note_list = []
    for n in notes_qs:
        item = {
            "id": n.pk,
            "kind": n.kind,
            "text": n.text,
            "flag_ref": n.flag.ref if n.flag_id else None,
            "created_at": n.created_at.isoformat() if n.created_at else None,
            "own": n.author_id == me.pk,
        }
        if visibility == "FULL" and n.stored_file_id:
            item["evidence_ref"] = n.stored_file.ref
        note_list.append(item)

    payload: dict = {
        "visibility": visibility,
        "ref": attempt.ref,
        "state": attempt.state,
        "version": attempt.version,
        "event_ref": attempt.event.ref,
        "session_ref": attempt.session.ref if attempt.session_id else None,
        "festival_day": attempt.festival_day,
        "attempt_number_for_day": attempt.attempt_number_for_day,
        "quest_type": attempt.activity.quest_type,
        "activity_kind": attempt.activity_kind or None,
        "mystery_ref": attempt.mystery_config.ref if attempt.mystery_config_id else None,
        "mystery_version": (
            attempt.mystery_config_version.version if attempt.mystery_config_version_id else None
        ),
        "mystery_title": (
            attempt.mystery_config_version.snapshot.get("title")
            if attempt.mystery_config_version_id
            else None
        ),
        "tier": {
            "code": attempt.tier.code,
            "label": attempt.tier.label,
        },
        "terminal_assigned": attempt.terminal_assigned.code if attempt.terminal_assigned_id else None,
        "started_at": attempt.started_at.isoformat(),
        "completed_at": attempt.completed_at.isoformat() if attempt.completed_at else None,
        "is_retrospective": attempt.is_retrospective,
        "flags": flag_list,
        "notes": note_list,
    }
    if visibility == "FULL":
        can_decide = attempt.state in REVIEWABLE_STATES and (
            attempt.escalated_at is None or me.role == Role.ADMIN
        )
        allowed = ["APPROVE", "REJECT", "DISQUALIFY", "ESCALATE"] if can_decide else []
        payload["participant"] = {
            "full_name": attempt.participant.full_name,
            "unique_user_id": attempt.participant.unique_user_id,
        }
        then = tier_as_attempted(attempt, attempt.tier)
        payload["tier"].update(
            {
                "reward_coins": (
                    int(attempt.mystery_config_version.snapshot["coin_reward"])
                    if attempt.mystery_config_version_id
                    else then.reward_coins
                ),
                "min_score": str(then.min_score) if then.min_score is not None else None,
                "min_speed": str(then.min_speed) if then.min_speed is not None else None,
                "min_accuracy": (str(then.min_accuracy) if then.min_accuracy is not None else None),
            }
        )
        payload["result"] = (
            {
                "result_file_ref": attempt.result_file.ref if attempt.result_file_id else None,
                "terminal_reported": attempt.terminal_reported or None,
                "accuracy": str(attempt.accuracy) if attempt.accuracy is not None else None,
                "time_taken_ms": attempt.time_taken_ms,
                "score": str(attempt.score) if attempt.score is not None else None,
                "speed": str(attempt.speed) if attempt.speed is not None else None,
                "error_count": attempt.error_count,
                "external_result_id": attempt.external_result_id or None,
                "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
            }
            if attempt.result_row_id is not None
            else None
        )
        payload["review_reason"] = attempt.review_reason or None
        payload["review_reasons"] = list(attempt.review_reasons or [])
        payload["escalated_at"] = attempt.escalated_at.isoformat() if attempt.escalated_at else None
        payload["review_decision"] = attempt.review_decision or None
        payload["review_notes"] = attempt.review_notes
        payload["reviewed_at"] = attempt.reviewed_at.isoformat() if attempt.reviewed_at else None
        payload["reward_entry_ref"] = attempt.reward_entry.ref if attempt.reward_entry_id else None
        payload["first_completion_entry_ref"] = (
            attempt.first_completion_entry.ref if attempt.first_completion_entry_id else None
        )
        payload["is_first_completion"] = attempt.is_first_completion
        payload["mystery_photo_ref"] = attempt.mystery_photo.ref if attempt.mystery_photo_id else None
        payload["decisions"] = [
            {
                "decision": d.decision,
                "reason_code": d.reason_code or None,
                "notes": d.notes,
                "decided_at": d.decided_at.isoformat(),
                "forced": d.forced,
                "threshold_unmet": d.threshold_unmet or None,
            }
            for d in attempt.decisions.order_by("decided_at", "id")
        ]
        payload["allowed_decisions"] = allowed
        payload["can_force_settle"] = me.role == Role.ADMIN and attempt.state == AttemptState.FLAGGED
    return payload
