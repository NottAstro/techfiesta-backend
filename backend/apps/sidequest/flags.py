"""Proctor flags, post-decided flag resolutions, notes and flag queues (4.8c C.3, FR-SQ-39 to 49).

Lock order (merged G0..G12):
- Flag: G0 day shared -> G1 lock_actor(actor, also=[participant]) -> G8g lock_gate_for_creation(event_id)
  -> G9 assignment row FOR SHARE (if EC) -> G12 session FOR SHARE, attempt FOR NO KEY UPDATE.
- Resolve: G0 day shared -> G1 lock_actor(actor, also=[participant]) -> G8 event KEY SHARE -> G12 attempt
  FOR NO KEY UPDATE FIRST, then flag FOR NO KEY UPDATE.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, Role
from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events import blockers as event_blockers
from apps.events import locks as event_locks
from apps.events.models import EventState, RegisterableEvent
from apps.events.scope import is_assigned_under_share_lock, lock_actor
from apps.ledger.models import LedgerEntry

from . import attempts, clock, errors, evidence, refs, scope
from . import locks as sq_locks
from . import validation as v
from .models import (
    Attempt,
    AttemptNote,
    AttemptState,
    BoardStanding,
    FlagObservation,
    FlagResolution,
    NoteKind,
    ProctorFlag,
    RecommendedOutcome,
    ResolutionKind,
    ReversalDue,
    SideQuestSettings,
)

DECIDED_STATES = frozenset(
    {
        AttemptState.APPROVED,
        AttemptState.REWARDED,
        AttemptState.REJECTED,
        AttemptState.DISQUALIFIED,
    }
)
FLAGGABLE_UNDECIDED = frozenset(
    {
        AttemptState.STARTED,
        AttemptState.RESULT_PENDING,
        AttemptState.SUBMITTED,
        AttemptState.UNDER_REVIEW,
    }
)
MAX_FLAGS_LIST = 200


@dataclass(frozen=True)
class Flagged:
    flag: ProctorFlag
    notes: list[AttemptNote]
    attempt: Attempt


@dataclass(frozen=True)
class Resolved:
    resolution: FlagResolution
    attempt: Attempt
    reversals_due: list[ReversalDue]


def _next_flag_ref() -> str:
    return refs.new_ref(refs.PROCTOR_FLAG)


def _next_due_ref() -> str:
    return refs.new_ref(refs.REVERSAL_DUE)


def flag_attempt(
    *,
    actor_id: int,
    attempt_ref: str,
    observation: str,
    reason: str,
    recommended_outcome: str = "",
    uploaded_files: list | tuple = (),
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> Flagged:
    """Raise a ProctorFlag (FR-SQ-39, 40, 47). Append-only; moves undecided attempts to `FLAGGED`, leaves
    `FLAGGED` and already-decided attempts in their state."""
    v.attempt_ref_or_404(attempt_ref)
    obs = v.choice("observation", observation, tuple(FlagObservation.values))
    clean_reason = v.reason_text(reason, required=True)
    rec = ""
    if recommended_outcome:
        rec = v.choice("recommended_outcome", recommended_outcome, tuple(RecommendedOutcome.values))
    if len(uploaded_files) > evidence.MAX_EVIDENCE_FILES:
        raise errors.evidence_limit()

    head = (
        Attempt.objects.filter(ref=attempt_ref)
        .values("id", "participant_id", "festival_day", "event_id", "session_id")
        .first()
    )
    if head is None:
        raise errors.not_found("There is no such attempt.")

    stored_files = []
    try:
        with transaction.atomic():
            sq_locks.day_lock(head["festival_day"], shared=True)
            me = lock_actor(actor_id, roles=scope.FLAG_ROLES, also=[head["participant_id"]])
            event_state = event_blockers.lock_gate_for_creation(head["event_id"])
            if event_state == EventState.ADMIN_FINALIZED:
                raise errors.event_finalized()
            if event_state == EventState.SETTLED:
                raise errors.event_settled()
            event = RegisterableEvent.objects.get(pk=head["event_id"])
            assigned = (
                is_assigned_under_share_lock(me.pk, head["event_id"])
                if me.role == Role.EVENT_COORDINATOR
                else False
            )
            session = (
                sq_locks.lock_session(head["session_id"], sq_locks.SHARE) if head["session_id"] else None
            )
            attempt = (
                Attempt.objects.select_for_update(of=("self",), no_key=True)
                .select_related("terminal_assigned", "participant")
                .get(pk=head["id"])
            )
            now = clock.instant()
            settings_row = SideQuestSettings.objects.get(pk=1)
            perm = scope.require_flagger(
                me,
                attempt=attempt,
                session=session,
                event=event,
                assigned=assigned,
                window_minutes=settings_row.result_upload_window_minutes,
                now=now,
            )

            if uploaded_files:
                evidence.store_uploads(
                    uploaded_files, owner=me, max_bytes=settings_row.evidence_max_bytes, into=stored_files
                )
            is_post_reward = attempt.state in DECIDED_STATES

            flag = None
            for _ in range(refs.MAX_ATTEMPTS):
                try:
                    with transaction.atomic():
                        flag = ProctorFlag.objects.create(
                            ref=_next_flag_ref(),
                            attempt=attempt,
                            raised_by=me,
                            observation=obs,
                            reason=clean_reason,
                            recommended_outcome=rec,
                            terminal_code=attempt.terminal_assigned.code
                            if attempt.terminal_assigned_id
                            else "",
                            session=session,
                            is_post_reward=is_post_reward,
                            created_at=now,
                        )
                    break
                except IntegrityError as exc:
                    if constraint_name(exc) != "sidequest_proctorflag_ref_key":
                        raise
            if flag is None:
                raise RuntimeError("A flag reference could not be drawn.")

            notes: list[AttemptNote] = []
            for sf in stored_files:
                note = AttemptNote.objects.create(
                    attempt=attempt,
                    flag=flag,
                    author=me,
                    kind=NoteKind.EVIDENCE,
                    text="",
                    stored_file=sf,
                    created_at=now,
                )
                notes.append(note)
                audit.record(
                    AuditAction.SIDEQUEST_EVIDENCE_ADDED,
                    actor=me,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    participant=participant_of(attempt.participant),
                    event_ref=event.ref,
                    actor_permission=perm,
                    terminal_ref=attempt.terminal_assigned.code if attempt.terminal_assigned_id else "",
                    target=("stored_file", sf.ref),
                    metadata={
                        "stored_file_ref": sf.ref,
                        "attempt_ref": attempt.ref,
                        "flag_ref": flag.ref,
                        "note_id": note.pk,
                        "sha256": sf.sha256,
                    },
                )

            if attempt.state in FLAGGABLE_UNDECIDED:
                attempts.transition(
                    attempt,
                    AttemptState.FLAGGED,
                    completed_at=now if attempt.completed_at is None else None,
                )
            else:
                attempts.bump_version(attempt)

            audit.record(
                AuditAction.SIDEQUEST_POST_REWARD_FLAG_RAISED
                if is_post_reward
                else AuditAction.SIDEQUEST_FLAG_RAISED,
                actor=me,
                correlation_id=correlation_id,
                source_address=source_address,
                participant=participant_of(attempt.participant),
                event_ref=event.ref,
                actor_permission=perm,
                terminal_ref=attempt.terminal_assigned.code if attempt.terminal_assigned_id else "",
                target=("proctor_flag", flag.ref),
                reason=clean_reason,
                metadata={
                    "flag_ref": flag.ref,
                    "attempt_ref": attempt.ref,
                    "observation": obs,
                    "recommended_outcome": rec,
                    "is_post_reward": is_post_reward,
                    "evidence_count": len(notes),
                    "session_ref": session.ref if session else "",
                },
            )
    except BaseException:
        evidence.discard_stored(stored_files)
        raise
    return Flagged(flag=flag, notes=notes, attempt=attempt)


def resolve_flag(
    *,
    actor_id: int,
    flag_ref: str,
    resolution: str,
    reason: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> Resolved:
    """Resolve a post-decided `ProctorFlag` (`DISMISS` or `DISQUALIFY`). No ledger movement here: if
    disqualifying a `REWARDED` attempt, inserts one `ReversalDue` row per posted entry (SC-8)."""
    v.flag_ref_or_404(flag_ref)
    decision = v.choice("resolution", resolution, ("DISMISS", "DISQUALIFY"))
    clean_reason = v.reason_text(reason, required=True)

    head = (
        ProctorFlag.objects.filter(ref=flag_ref)
        .values(
            "id",
            "attempt_id",
            "attempt__participant_id",
            "attempt__festival_day",
            "attempt__event_id",
        )
        .first()
    )
    if head is None:
        raise errors.not_found("There is no such flag.")

    with transaction.atomic():
        sq_locks.day_lock(head["attempt__festival_day"], shared=True)
        me = lock_actor(actor_id, roles=scope.REVIEW_ROLES, also=[head["attempt__participant_id"]])
        event_locks.lock_rows(RegisterableEvent, [head["attempt__event_id"]], event_locks.KEY_SHARE)
        event = RegisterableEvent.objects.get(pk=head["attempt__event_id"])
        now = clock.instant()
        perm = scope.require_reviewer(me, event, now=now)

        # G12 order: always lock Attempt BEFORE ProctorFlag (matches review_attempt).
        attempt = (
            Attempt.objects.select_for_update(of=("self",), no_key=True)
            .select_related("participant")
            .get(pk=head["attempt_id"])
        )
        flag = sq_locks.lock_flag_share(head["id"])
        if FlagResolution.objects.filter(flag=flag).exists():
            raise errors.flag_already_resolved()
        if attempt.state not in DECIDED_STATES:
            raise errors.flag_not_decided()

        kind = ResolutionKind.DISMISSED if decision == "DISMISS" else ResolutionKind.DISQUALIFIED
        res = FlagResolution.objects.create(
            flag=flag,
            kind=kind,
            decision=decision,
            resolved_by=me,
            resolved_at=now,
            reason=clean_reason,
        )

        dues: list[ReversalDue] = []
        if decision == "DISQUALIFY" and attempt.state != AttemptState.DISQUALIFIED:
            entry_ids: list[int] = []
            if attempt.state in (AttemptState.APPROVED, AttemptState.REWARDED):
                if attempt.state == AttemptState.REWARDED:
                    entry_ids.extend(
                        eid
                        for eid in (attempt.reward_entry_id, attempt.first_completion_entry_id)
                        if eid is not None
                    )
                standing_entry_ids = list(
                    BoardStanding.objects.filter(attempt_id=attempt.pk, reward_entry_id__isnull=False)
                    .order_by("id")
                    .values_list("reward_entry_id", flat=True)
                )
                for eid in standing_entry_ids:
                    if eid not in entry_ids:
                        entry_ids.append(eid)
            if entry_ids:
                entry_refs = dict(LedgerEntry.objects.filter(pk__in=entry_ids).values_list("id", "ref"))
                for eid in entry_ids:
                    if ReversalDue.objects.filter(entry_id=eid).exists():
                        continue
                    due = None
                    for _ in range(refs.MAX_ATTEMPTS):
                        try:
                            with transaction.atomic():
                                due = ReversalDue.objects.create(
                                    ref=_next_due_ref(),
                                    attempt=attempt,
                                    flag=flag,
                                    entry_id=eid,
                                    raised_at=now,
                                    reason=f"Flag {flag.ref} disqualified {attempt.ref}",
                                )
                            break
                        except IntegrityError as exc:
                            if constraint_name(exc) != "sidequest_reversaldue_ref_key":
                                raise
                    if due is None:
                        raise RuntimeError("A reversal-due reference could not be drawn.")
                    dues.append(due)
                    audit.record(
                        AuditAction.SIDEQUEST_REVERSAL_DUE_RAISED,
                        actor=me,
                        correlation_id=correlation_id,
                        source_address=source_address,
                        participant=participant_of(attempt.participant),
                        event_ref=event.ref,
                        target=("reversal_due", due.ref),
                        metadata={
                            "reversal_due_ref": due.ref,
                            "attempt_ref": attempt.ref,
                            "flag_ref": flag.ref,
                            "transaction_id": entry_refs.get(eid, ""),
                        },
                    )
            attempts.transition(attempt, AttemptState.DISQUALIFIED)
        else:
            attempts.bump_version(attempt)

        audit.record(
            AuditAction.SIDEQUEST_FLAG_RESOLVED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            participant=participant_of(attempt.participant),
            event_ref=event.ref,
            actor_permission=perm,
            target=("proctor_flag", flag.ref),
            reason=clean_reason,
            metadata={
                "flag_ref": flag.ref,
                "attempt_ref": attempt.ref,
                "resolution": decision,
                "kind": kind,
                "reversals_due": [d.ref for d in dues],
            },
        )
    return Resolved(resolution=res, attempt=attempt, reversals_due=dues)


def add_note(
    *,
    actor_id: int,
    attempt_ref: str,
    kind: str,
    text: str = "",
    uploaded_files: list | tuple = (),
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> list[AttemptNote]:
    """Append note and/or 0..3 evidence files on an attempt (`FLAG_ATTEMPT` or `REVIEW_ATTEMPTS`)."""
    v.attempt_ref_or_404(attempt_ref)
    clean_kind = v.choice("kind", kind, tuple(NoteKind.values))
    clean_text = v.text("text", text, high=2000, required=False)
    if clean_kind == NoteKind.EVIDENCE and not uploaded_files:
        raise errors.evidence_refused("Attach at least one evidence file for an EVIDENCE note.")
    if not clean_text and not uploaded_files:
        raise errors.invalid("text", "Send note text or an evidence file.")
    if len(uploaded_files) > evidence.MAX_EVIDENCE_FILES:
        raise errors.evidence_limit()

    head = (
        Attempt.objects.filter(ref=attempt_ref)
        .values("id", "participant_id", "festival_day", "event_id", "session_id")
        .first()
    )
    if head is None:
        raise errors.not_found("There is no such attempt.")

    stored_files = []
    try:
        with transaction.atomic():
            sq_locks.day_lock(head["festival_day"], shared=True)
            me = lock_actor(actor_id, roles=scope.FLAG_ROLES, also=[head["participant_id"]])
            event_locks.lock_rows(RegisterableEvent, [head["event_id"]], event_locks.KEY_SHARE)
            event = RegisterableEvent.objects.get(pk=head["event_id"])
            assigned = (
                is_assigned_under_share_lock(me.pk, head["event_id"])
                if me.role == Role.EVENT_COORDINATOR
                else False
            )
            session = (
                sq_locks.lock_session(head["session_id"], sq_locks.SHARE) if head["session_id"] else None
            )
            attempt = (
                Attempt.objects.select_for_update(of=("self",), no_key=True)
                .select_related("participant")
                .get(pk=head["id"])
            )
            now = clock.instant()
            settings_row = SideQuestSettings.objects.get(pk=1)
            if scope.has_sidequest_review(me, event, now=now):
                perm = "DIRECT" if me.role in scope.DIRECT_ROLES else "SIDEQUEST_REVIEW"
            else:
                perm = scope.require_flagger(
                    me,
                    attempt=attempt,
                    session=session,
                    event=event,
                    assigned=assigned,
                    window_minutes=settings_row.result_upload_window_minutes,
                    now=now,
                )

            if uploaded_files:
                evidence.store_uploads(
                    uploaded_files, owner=me, max_bytes=settings_row.evidence_max_bytes, into=stored_files
                )
            created: list[AttemptNote] = []
            if stored_files:
                for idx, sf in enumerate(stored_files):
                    note = AttemptNote.objects.create(
                        attempt=attempt,
                        author=me,
                        kind=NoteKind.EVIDENCE,
                        text=clean_text if idx == 0 else "",
                        stored_file=sf,
                        created_at=now,
                    )
                    created.append(note)
                    audit.record(
                        AuditAction.SIDEQUEST_EVIDENCE_ADDED,
                        actor=me,
                        correlation_id=correlation_id,
                        source_address=source_address,
                        participant=participant_of(attempt.participant),
                        event_ref=event.ref,
                        actor_permission=perm,
                        target=("stored_file", sf.ref),
                        metadata={
                            "stored_file_ref": sf.ref,
                            "attempt_ref": attempt.ref,
                            "note_id": note.pk,
                            "sha256": sf.sha256,
                        },
                    )
            else:
                note = AttemptNote.objects.create(
                    attempt=attempt,
                    author=me,
                    kind=clean_kind,
                    text=clean_text,
                    created_at=now,
                )
                created.append(note)
                audit.record(
                    AuditAction.SIDEQUEST_NOTE_ADDED,
                    actor=me,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    participant=participant_of(attempt.participant),
                    event_ref=event.ref,
                    actor_permission=perm,
                    target=("attempt", attempt.ref),
                    metadata={"attempt_ref": attempt.ref, "note_id": note.pk, "kind": clean_kind},
                )
    except BaseException:
        evidence.discard_stored(stored_files)
        raise
    return created


def flag_payload(
    flag: ProctorFlag, *, evidence_refs: list[str] | None = None, include_evidence: bool = True
) -> dict:
    body = {
        "ref": flag.ref,
        "attempt_ref": flag.attempt.ref,
        "attempt_state": flag.attempt.state,
        "event_ref": flag.attempt.event.ref,
        "session_ref": flag.session.ref if flag.session_id else None,
        "day_number": flag.attempt.festival_day,
        "observation": flag.observation,
        "reason": flag.reason,
        "recommended_outcome": flag.recommended_outcome or None,
        "terminal_code": flag.terminal_code,
        "is_post_reward": flag.is_post_reward,
        "created_at": flag.created_at.isoformat() if flag.created_at else None,
        "resolved": hasattr(flag, "resolution") and flag.resolution is not None,
    }
    if include_evidence and evidence_refs is not None:
        body["evidence_refs"] = evidence_refs
    return body


def _visible_flags(actor: Account, qs):
    now = clock.instant()
    permitted = scope.reviewable_event_ids(actor, now=now)
    if permitted is not None:
        if not permitted:
            return []
        qs = qs.filter(attempt__event_id__in=permitted)
    rows = list(qs.select_related("attempt__event", "session", "resolution")[:MAX_FLAGS_LIST])
    if not rows:
        return []
    if actor.role not in scope.DIRECT_ROLES:
        rows = [r for r in rows if scope.has_sidequest_review(actor, r.attempt.event, now=now)]
    flag_ids = [r.pk for r in rows]
    ev_map: dict[int, list[str]] = {}
    for flag_id, sf_ref in AttemptNote.objects.filter(
        flag_id__in=flag_ids, stored_file__isnull=False
    ).values_list("flag_id", "stored_file__ref"):
        ev_map.setdefault(flag_id, []).append(sf_ref)
    return [flag_payload(r, evidence_refs=ev_map.get(r.pk, [])) for r in rows]


def unresolved_for_day(*, actor: Account, day: int | None = None) -> list[dict]:
    """FR-SQ-45: every unresolved flag of the day (or all days) regardless of attempt state (IC-9). No PII."""
    qs = ProctorFlag.objects.filter(resolution__isnull=True).order_by("-id")
    if day is not None:
        qs = qs.filter(attempt__festival_day=day)
    return _visible_flags(actor, qs)


def decided_flags(*, actor: Account) -> list[dict]:
    """Queue of unresolved flags on attempts that were already decided."""
    qs = ProctorFlag.objects.filter(resolution__isnull=True, attempt__state__in=DECIDED_STATES).order_by(
        "-id"
    )
    return _visible_flags(actor, qs)
