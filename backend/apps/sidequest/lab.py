"""The lab desk's writes: check-in, attempt start, finish and retrospective entry (plan A.3; FR-SQ-11, 13
to 23,
35a, FR-SYS-9 to 11; IC-4, IC-5, IC-8; SQ-5, SQ-6, SQ-9, SQ-10, SQ-11, SQ-12).

One transaction per attempt. A refusal is AUDITED AND COMMITTED, then answered: the services catch `Refuse`
inside the block, record `checkin_refused` and raise the error after the block commits (a raise inside it
would roll the audit row back).

Start lock order (SQ-L), every step in the merged G0 to G12 order:
  G0 the shared day lock (the IST day is re-derived after it) | G1 the operator and the participant together,
  ascending (`lock_actor(..., also=[participant])`; `engine.lock` is not used: no coin moves) | G8g the
  SideQuest event's gate `FOR SHARE` (IC-8: refused `EVENT_SETTLED`; the lab is NOT gated on LIVE, SD-103 O-3)
  | G12 in this order: `ConfigCounter` `FOR SHARE`, the session `FOR SHARE`, the registration `FOR SHARE`, the
  participant's limit lock `FOR UPDATE`, the terminal `FOR NO KEY UPDATE`.
Then the window is judged on `statement_timestamp()` in Asia/Kolkata, never application time, every limit
dimension is evaluated over rows read under the participant lock, and the attempt is inserted. The partial
unique indexes are the final guarantee.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account
from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.events import blockers
from apps.events.models import EventState
from apps.events.scope import lock_actor
from apps.idempotency import records

from . import attempts as attempt_service
from . import clock, desk, eligibility, errors, limits, refs, scope, settlement_guard
from . import locks as sq_locks
from .eligibility import Refuse
from .models import (
    Attempt,
    AttemptState,
    DifficultyTier,
    ExternalHandle,
    LabCheckIn,
    LabSession,
    QuestActivity,
    QuestType,
    Terminal,
    TerminalStatus,
)

IDEMPOTENCY_SCOPE = "sidequest-attempt-start"


@dataclass
class CheckedIn:
    checkin: LabCheckIn
    card: dict
    created: bool


@dataclass
class Started:
    attempt: Attempt
    replayed: bool = False
    body: dict | None = None


def _refused_audit(
    d: desk.Desk, stage: str, refused: Refuse, participant, correlation_id, source_address, **meta
):
    audit.record(
        AuditAction.SIDEQUEST_CHECKIN_REFUSED,
        actor=d.me,
        correlation_id=correlation_id,
        source_address=source_address,
        participant=participant_of(participant) if participant is not None else None,
        event_ref=d.event.ref,
        actor_permission=d.permission,
        terminal_ref=meta.get("terminal_code", ""),
        target=("lab_session", d.session_ref) if d.session_ref else None,
        metadata={
            "stage": stage,
            "session_ref": d.session_ref,
            "event_ref": d.event.ref,
            "refusal": refused.code,
            "participant_id": participant.pk if participant is not None else None,
            **meta,
        },
    )


# --- check-in (FR-SQ-13 to 17) ----------------------------------------------------------------------------


def check_in(
    *,
    operator_id: int,
    session_ref: str,
    key_type: str,
    key_value: str,
    correlation_id: uuid.UUID,
    source_address=None,
) -> CheckedIn:
    """Check a participant into a session by SAP ID or Unique User ID. Natural-key idempotent on (session,
    participant). Refused with the reason (FR-SQ-16), the limit reached (FR-SQ-15, FR-SQ-11), a closed
    session."""
    session_id = LabSession.objects.filter(ref=session_ref).values_list("pk", flat=True).first()
    if session_id is None:
        raise errors.not_found("There is no such lab session.")
    from .ratelimit import enforce_lookup

    enforce_lookup(operator_id)  # a typed identifier is a lookup (SD-40)
    participant_id = eligibility.participant_id_by_key(key_type, key_value)
    refusal: Refuse | None = None
    out: CheckedIn | None = None
    with transaction.atomic():
        # The context is only a claim of the session id; the desk rebuilds it from the locked row (E-29).
        d = desk.begin(
            operator_id,
            scope.session_claim(session_id),
            also=[participant_id] if participant_id else None,
        )
        participant = Account.objects.filter(pk=participant_id).first() if participant_id else None
        try:
            d.require_open()
            registration = eligibility.registration_for(d.event.pk, participant.pk) if participant else None
            eligibility.judge(participant, registration)
            sq_locks.lock_registration(registration.pk, sq_locks.SHARE)  # G12, after the session
            # SQ-6: created at the first check-in. The row lock also serialises two check-ins of one
            # participant, so the unique (session, participant) key can never be hit by a race.
            sq_locks.lock_participant_limit(participant.pk)
            registration = eligibility.registration_for(d.event.pk, participant.pk)  # judged under the lock
            eligibility.judge(participant, registration)
            day = clock.festival_day_of(d.now)
            card = eligibility.card(
                participant,
                registration,
                d.activity,
                day=day,
                lab_open=desk.window_open(day, d.now),
                now=d.now,
            )
            if card["attempts"]["limit_reached"]:  # FR-SQ-11: checked here, and again inside the start
                raise Refuse(errors.limit_reached(card["attempts"]["limit"] or "DAY"))
            existing = LabCheckIn.objects.filter(session_id=session_id, participant_id=participant.pk).first()
            created = existing is None
            if created:
                existing = _insert_checkin(d, participant, registration)
                audit.record(
                    AuditAction.SIDEQUEST_CHECKIN,
                    actor=d.me,
                    correlation_id=correlation_id,
                    source_address=source_address,
                    participant=participant_of(participant),
                    event_ref=d.event.ref,
                    actor_permission=d.permission,
                    target=("lab_checkin", existing.ref),
                    metadata={
                        "session_ref": d.session_ref,
                        "event_ref": d.event.ref,
                        "checkin_ref": existing.ref,
                        "participant_id": participant.pk,
                        "key_type": key_type,
                    },
                )
            out = CheckedIn(existing, card, created)
        except Refuse as refused:
            refusal = refused
            _refused_audit(
                d, "checkin", refused, participant, correlation_id, source_address, key_type=key_type
            )
    if refusal is not None:
        raise refusal.error
    return out


def _insert_checkin(d: desk.Desk, participant: Account, registration) -> LabCheckIn:
    for _ in range(refs.MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                return LabCheckIn.objects.create(
                    ref=refs.new_ref(refs.CHECKIN),
                    session=d.session,
                    participant=participant,
                    registration=registration,
                    operator=d.me,
                )
        except IntegrityError as exc:
            if constraint_name(exc) != "sidequest_checkin_ref_key":
                raise
    raise errors.InvariantBreach("A check-in reference could not be drawn.")  # pragma: no cover


# --- the shared part of an attempt creator ----------------------------------------------------------------


def _lock_creator(
    *,
    operator_id: int,
    participant_id: int,
    event_id: int,
    day: int | None,
    session_id: int | None,
    registration_id: int,
    terminal_id: int | None,
):
    """G0 to G12 in the fixed order. Returns (operator, event state, counter, session, now)."""
    if day is not None:
        sq_locks.day_lock(day, shared=True)  # G0
    me = lock_actor(operator_id, roles=scope.OPERATOR_ROLES, also=[participant_id])  # G1
    state = blockers.lock_gate_for_creation(event_id)  # G8g
    counter = sq_locks.lock_counter(sq_locks.SHARE)  # G12 in the order below
    session = sq_locks.lock_session(session_id, sq_locks.SHARE) if session_id else None
    sq_locks.lock_registration(registration_id, sq_locks.SHARE)
    sq_locks.lock_participant_limit(participant_id)
    terminal = sq_locks.lock_terminal(terminal_id, sq_locks.NO_KEY_UPDATE) if terminal_id else None
    now = clock.instant()  # read after every lock, so the window and the day are judged at the decision
    if clock.festival_day_of(now) != day:  # the day changed while we waited: retry (IC-4)
        raise errors.conflict("day", "The festival day changed. Try again.", reason="DAY_CHANGED")
    return me, state, counter, session, terminal, now


def _insert_attempt(**fields) -> Attempt:
    for _ in range(refs.MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                return Attempt.objects.create(ref=refs.new_ref(refs.ATTEMPT), **fields)
        except IntegrityError as exc:
            name = constraint_name(exc)
            if name == "sidequest_attempt_ref_key":
                continue
            if name == "sidequest_attempt_terminal_live":
                raise Refuse(errors.terminal_in_use()) from exc
            if name == "sidequest_attempt_participant_live":
                raise Refuse(errors.attempt_in_progress()) from exc
            raise
    raise errors.InvariantBreach("An attempt reference could not be drawn.")  # pragma: no cover


def _handle_for(participant_id: int, typed: str | None, operator: Account) -> str:
    """FR-SQ-35a, 35c: the handle typed at the desk, else the participant's mapping (pre-fill). A typed handle
    with no mapping on file becomes the mapping (ED-16: case-insensitively unique). One that differs from the
    mapping is refused (`HANDLE_MISMATCH`): only an Admin or a SideQuest Manager changes a mapping
    (`PUT /handles`), so a desk typing can never take over another participant's handle."""
    mapping = ExternalHandle.objects.select_for_update().filter(participant_id=participant_id).first()
    if typed is None:
        if mapping is None:
            raise errors.invalid("external_handle", "Enter the participant's external platform handle.")
        return mapping.handle
    if mapping is not None:
        if typed.lower() != mapping.handle.lower():
            raise Refuse(
                errors.conflict(
                    "external_handle",
                    "This is not the handle on file for this participant. A Manager changes it.",
                    reason="HANDLE_MISMATCH",
                )
            )
        return mapping.handle
    if mapping is None:
        try:
            with transaction.atomic():
                ExternalHandle.objects.create(participant_id=participant_id, handle=typed, set_by=operator)
        except IntegrityError as exc:
            if constraint_name(exc) == "sidequest_handle_unique_ci":
                raise Refuse(
                    errors.conflict(
                        "external_handle",
                        "This handle is used by another participant.",
                        reason="HANDLE_TAKEN",
                    )
                ) from exc
            raise
    return typed


# --- start (FR-SQ-18 to 22) -------------------------------------------------------------------------------


def start_attempt(
    *,
    operator_id: int,
    checkin_ref: str,
    terminal_code: str,
    tier_code: str,
    external_handle: str | None,
    idempotency_key: str,
    request_digest: str,
    correlation_id: uuid.UUID,
    source_address=None,
) -> Started:
    checkin = LabCheckIn.objects.select_related("session__activity__event").filter(ref=checkin_ref).first()
    if checkin is None:
        raise errors.not_found("There is no such check-in.")
    session = checkin.session
    activity = session.activity
    event = activity.event
    participant_id = checkin.participant_id
    terminal_id = Terminal.objects.filter(code=terminal_code).values_list("pk", flat=True).first()
    if terminal_id is None:
        raise errors.invalid("terminal", "There is no such terminal.")
    tier_id = (
        DifficultyTier.objects.filter(activity_id=activity.pk, code=tier_code, active=True)
        .values_list("pk", flat=True)
        .first()
    )
    if tier_id is None:
        raise errors.invalid("tier", "There is no such active tier.")
    day = clock.festival_day_of(clock.instant())
    refusal: Refuse | None = None
    result: Started | None = None
    with transaction.atomic():
        me, gate_state, counter, locked_session, terminal, now = _lock_creator(
            operator_id=operator_id,
            participant_id=participant_id,
            event_id=event.pk,
            day=day,
            session_id=session.pk,
            registration_id=checkin.registration_id,
            terminal_id=terminal_id,
        )
        d = desk.Desk(me, event, activity, locked_session, now, 0)
        scope.require_operator(me, locked_session, event=event, now=now)  # 403 before anything is judged
        earlier = records.lookup(account_id=me.pk, scope=IDEMPOTENCY_SCOPE, key=idempotency_key)
        if earlier is not None:
            if earlier.request_hash != request_digest:
                raise errors.conflict(
                    "idempotency_key", "This Idempotency-Key was already used for a different request."
                )
            body = earlier.response
            return Started(Attempt.objects.get(ref=body["ref"]), replayed=True, body=body)
        participant = Account.objects.get(pk=participant_id)
        try:
            if gate_state is None:
                raise Refuse(_gate_missing())
            if gate_state == EventState.SETTLED:
                raise Refuse(errors.event_settled())
            if day is None:
                raise Refuse(errors.outside_window())
            try:
                settlement_guard.refuse_if_settled(day)
            except errors.ApiError as settled:
                raise Refuse(settled) from settled
            d.require_open()
            if activity.quest_type != QuestType.TYPING:
                raise Refuse(errors.invalid("tier", "Only a Typing activity is started at the lab."))
            registration = eligibility.locked_registration(checkin.registration_id)  # the row locked above
            eligibility.judge(participant, registration)
            fresh = QuestActivity.objects.get(
                pk=activity.pk
            )  # configuration is stable under the counter lock
            if not fresh.active or not DifficultyTier.objects.filter(pk=tier_id, active=True).exists():
                raise Refuse(errors.invalid("tier", "This activity or tier is no longer active."))
            if terminal.status != TerminalStatus.AVAILABLE:
                raise Refuse(errors.terminal_out_of_service())
            if Attempt.objects.filter(terminal_assigned_id=terminal.pk, state=AttemptState.STARTED).exists():
                raise Refuse(errors.terminal_in_use())
            if session.day_id != day or not _window_open(day, now):
                raise Refuse(errors.outside_window())
            if Attempt.objects.filter(participant_id=participant_id, state=AttemptState.STARTED).exists():
                raise Refuse(errors.attempt_in_progress())
            tier = DifficultyTier.objects.get(pk=tier_id)
            context = limits.build_context(
                participant_id=participant_id, activity=activity, tier=tier, day=day
            )
            evaluation = limits.evaluate(context)
            if evaluation.blocked:
                raise Refuse(errors.limit_reached(evaluation.binding or "DAY"))
            handle = _handle_for(participant_id, external_handle, me)
            number = context.used_on_day() + 1
            attempt = _insert_attempt(
                participant_id=participant_id,
                activity=activity,
                event=event,
                session=locked_session,
                checkin=checkin,
                tier=tier,
                terminal_assigned=terminal,
                external_handle=handle,
                operator=me,
                attempt_number_for_day=number,
                festival_day=day,
                state=AttemptState.STARTED,
                started_at=now,
                config_version_id=counter.version,
            )
            body = {"ref": attempt.ref}
            audit.record(
                AuditAction.SIDEQUEST_ATTEMPT_STARTED,
                actor=me,
                correlation_id=correlation_id,
                source_address=source_address,
                participant=participant_of(participant),
                event_ref=event.ref,
                actor_permission=d.permission,
                terminal_ref=terminal.code,
                target=("sidequest_attempt", attempt.ref),
                metadata={
                    "session_ref": session.ref,
                    "event_ref": event.ref,
                    "terminal_code": terminal.code,
                    "attempt_ref": attempt.ref,
                    "participant_id": participant_id,
                    "tier_code": tier.code,
                    "attempt_number_for_day": number,
                    "config_version": counter.version,
                },
            )
            try:
                record = records.claim(
                    account_id=me.pk,
                    scope=IDEMPOTENCY_SCOPE,
                    key=idempotency_key,
                    request_hash=request_digest,
                    resource_ref=attempt.ref,
                )
            except records.KeyConflict as clash:  # a concurrent request of this operator took the key
                raise errors.conflict(
                    "idempotency_key", "This Idempotency-Key is being used by another request."
                ) from clash
            records.complete(record, status_code=201, response=body)
            result = Started(attempt, body=body)
        except Refuse as refused:
            refusal = refused
            _refused_audit(
                d, "start", refused, participant, correlation_id, source_address, terminal_code=terminal_code
            )
    if refusal is not None:
        raise refusal.error
    return result


def _gate_missing():
    return errors.conflict("event", "The SideQuest event is unavailable.", reason="EVENT_UNAVAILABLE")


def _window_open(day: int, now: datetime) -> bool:
    return desk.window_open(day, now)


# --- finish (FR-SQ-23) ------------------------------------------------------------------------------------


def finish_attempt(
    *, operator_id: int, attempt_ref: str, correlation_id: uuid.UUID, source_address=None
) -> Attempt:
    """`STARTED` -> `RESULT_PENDING`, and free the terminal. `completed_at` is the staff-recorded finish
    instant, set once (IC-2)."""
    pre = Attempt.objects.select_related("session__activity__event").filter(ref=attempt_ref).first()
    if pre is None:
        raise errors.not_found("There is no such attempt.")
    with transaction.atomic():
        sq_locks.day_lock(pre.festival_day, shared=True)  # G0
        me = lock_actor(operator_id, roles=scope.OPERATOR_ROLES, also=[pre.participant_id])  # G1
        session = sq_locks.lock_session(pre.session_id, sq_locks.SHARE) if pre.session_id else None
        from apps.events import locks as event_locks

        event_locks.lock_rows(Attempt, [pre.pk], sq_locks.NO_KEY_UPDATE)
        attempt = Attempt.objects.get(pk=pre.pk)
        if session is not None:
            scope.require_operator(me, session, event=pre.session.activity.event)
        elif me.role not in scope.DIRECT_ROLES:
            raise errors.forbidden(scope.NOT_OPERATOR)
        if attempt.state != AttemptState.STARTED:
            raise errors.conflict("state", "This attempt is not in progress.", reason="ATTEMPT_NOT_STARTED")
        now = clock.instant()
        attempt_service.transition(attempt, AttemptState.RESULT_PENDING, completed_at=now)
        participant = Account.objects.get(pk=attempt.participant_id)
        audit.record(
            AuditAction.SIDEQUEST_ATTEMPT_FINISHED,
            actor=me,
            correlation_id=correlation_id,
            source_address=source_address,
            participant=participant_of(participant),
            event_ref=pre.event.ref,
            terminal_ref=attempt.terminal_assigned.code,
            target=("sidequest_attempt", attempt.ref),
            previous_status=AttemptState.STARTED,
            new_status=AttemptState.RESULT_PENDING,
            metadata={
                "session_ref": session.ref if session else "",
                "event_ref": pre.event.ref,
                "terminal_code": attempt.terminal_assigned.code,
                "attempt_ref": attempt.ref,
                "participant_id": attempt.participant_id,
            },
        )
    return attempt


# --- retrospective entry (FR-SYS-9 to 11) -----------------------------------------------------------------


def record_retrospective(
    *,
    operator_id: int,
    participant_key: tuple[str, str],
    tier_id: int,
    terminal_code: str,
    external_handle: str | None,
    started_at: datetime,
    completed_at: datetime,
    reason: str,
    session_ref: str | None,
    correlation_id: uuid.UUID,
    source_address=None,
) -> Attempt:
    """A SideQuest Manager (or Admin) enters a paper record after the fact (FR-SYS-11): marked retrospective,
    born `RESULT_PENDING` with the paper-recorded finish time, review-required before any reward (4.8c).
    There is no offline queue and no deferred write (FR-SYS-9): this is a plain online entry. [A] SQ-13:
    the window and the terminal's occupancy are not judged (it happened earlier), but the participant's
    eligibility and every attempt limit are."""
    tier = DifficultyTier.objects.select_related("activity__event").filter(pk=tier_id).first()
    if tier is None:
        raise errors.invalid("tier_id", "There is no such tier.")
    activity, event = tier.activity, tier.activity.event
    terminal_id = Terminal.objects.filter(code=terminal_code).values_list("pk", flat=True).first()
    if terminal_id is None:
        raise errors.invalid("terminal", "There is no such terminal.")
    participant_id = eligibility.participant_id_by_key(*participant_key)
    if participant_id is None:
        raise errors.invalid(participant_key[0], "There is no such participant.")
    day = clock.festival_day_of(started_at)
    if day is None:
        raise errors.invalid("started_at", "This is not a festival day.")
    session_id = None
    if session_ref is not None:
        session_id = (
            LabSession.objects.filter(ref=session_ref, activity_id=activity.pk, day_id=day)
            .values_list("pk", flat=True)
            .first()
        )
        if session_id is None:
            raise errors.invalid("session", "There is no such lab session for this activity and day.")
    refusal: Refuse | None = None
    out: Attempt | None = None
    with transaction.atomic():
        sq_locks.day_lock(day, shared=True)  # G0
        now = clock.instant()
        me = lock_actor(operator_id, roles=scope.OPERATOR_ROLES, also=[participant_id])  # G1
        if me.role not in {"ADMIN", "SIDEQUEST_MANAGER"}:
            raise errors.forbidden("Only a SideQuest Manager or an Admin records a retrospective attempt.")
        gate_state = blockers.lock_gate_for_creation(event.pk)  # G8g
        counter = sq_locks.lock_counter(sq_locks.SHARE)
        if session_id:
            sq_locks.lock_session(session_id, sq_locks.SHARE)
        reg = eligibility.registration_for(event.pk, participant_id)
        if reg is not None:
            sq_locks.lock_registration(reg.pk, sq_locks.SHARE)
        sq_locks.lock_participant_limit(participant_id)
        d = desk.Desk(me, event, activity, None, now, 0)
        participant = Account.objects.get(pk=participant_id)
        try:
            if started_at >= completed_at or completed_at > now:
                raise errors.invalid(
                    "completed_at", "The finish must be after the start and not in the future."
                )
            if gate_state is None:
                raise Refuse(_gate_missing())
            if gate_state == EventState.SETTLED:
                raise Refuse(errors.event_settled())
            if activity.quest_type != QuestType.TYPING:
                raise Refuse(errors.invalid("tier_id", "Only a Typing activity is recorded at the lab."))
            if not tier.active or not QuestActivity.objects.filter(pk=activity.pk, active=True).exists():
                raise Refuse(errors.invalid("tier_id", "This activity or tier is no longer active."))
            try:
                settlement_guard.refuse_if_settled(day)
            except errors.ApiError as settled:
                raise Refuse(settled) from settled
            registration = eligibility.registration_for(event.pk, participant_id)
            eligibility.judge(participant, registration)
            context = limits.build_context(
                participant_id=participant_id, activity=activity, tier=tier, day=day
            )
            evaluation = limits.evaluate(context)
            if evaluation.blocked:
                raise Refuse(errors.limit_reached(evaluation.binding or "DAY"))
            handle = _handle_for(participant_id, external_handle, me)
            out = _insert_attempt(
                participant_id=participant_id,
                activity=activity,
                event=event,
                session_id=session_id,
                checkin=None,
                tier=tier,
                terminal_assigned_id=terminal_id,
                external_handle=handle,
                operator=me,
                attempt_number_for_day=context.used_on_day() + 1,
                festival_day=day,
                state=AttemptState.RESULT_PENDING,
                started_at=started_at,
                completed_at=completed_at,
                config_version_id=counter.version,
                is_retrospective=True,
                retro_reason=reason,
                retro_recorded_at=now,
            )
            audit.record(
                AuditAction.SIDEQUEST_ATTEMPT_RETROSPECTIVE,
                actor=me,
                correlation_id=correlation_id,
                source_address=source_address,
                participant=participant_of(participant),
                event_ref=event.ref,
                terminal_ref=terminal_code,
                reason=reason,
                target=("sidequest_attempt", out.ref),
                new_status=AttemptState.RESULT_PENDING,
                metadata={
                    "session_ref": session_ref or "",
                    "event_ref": event.ref,
                    "terminal_code": terminal_code,
                    "attempt_ref": out.ref,
                    "participant_id": participant_id,
                    "config_version": counter.version,
                },
            )
        except Refuse as refused:
            refusal = refused
            _refused_audit(d, "retrospective", refused, participant, correlation_id, source_address)
    if refusal is not None:
        raise refusal.error
    return out
