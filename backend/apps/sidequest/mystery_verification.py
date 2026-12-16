"""Mystery Quest submission, staff verification, attendance completion and FILE_RESULT import (slice 4.8e;
SRS §7.10, FR-SQ-55a..57, FR-SQ-43, FR-SQ-52; plan §2.3, MQ-05, MQ-06, MQ-08).

Lock order, as the rest of SideQuest (`locks.py`): G0 shared day lock -> G1 (+G3 through `engine.lock` when
coins may move) -> G8g event gate -> G12 ConfigCounter, session, participant limit, then the quest row
`FOR SHARE`. The authoritative instant is read after every lock.

A quest pays a participant at most once (ED-41): `mystery.has_submission` is judged under the participant's
limit lock. Photo and staff submissions carry a `review_reason`, so bulk approval never pays them unseen.
"""

from __future__ import annotations

import io
import uuid
from dataclasses import dataclass
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Max

from apps.access import selectors as access_selectors
from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, Role
from apps.accounts.passwords import participant_of
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.content import images as content_images
from apps.core.errors import ApiError
from apps.events import blockers as event_blockers
from apps.events import locks as event_locks
from apps.events.models import EventState, RegisterableEvent
from apps.events.scope import grant_context as event_grant_context
from apps.events.scope import is_assigned, lock_actor
from apps.files import service as files
from apps.files.models import FilePurpose, StoredFile
from apps.ledger import engine
from apps.ledger.engine import Actor
from apps.registrations import qr as reg_qr
from apps.registrations.models import Registration

from . import attempts as attempt_service
from . import (
    clock,
    eligibility,
    errors,
    importing,
    limits,
    mystery,
    ratelimit,
    refs,
    review,
    rewards,
    scope,
    settlement_guard,
)
from . import locks as sq_locks
from . import validation as v
from .models import (
    Attempt,
    AttemptNote,
    AttemptState,
    DaySettlement,
    LabSession,
    MysteryActivityKind,
    MysteryConfigState,
    MysteryQuestConfig,
    MysteryQuestConfigVersion,
    MysteryVerificationMethod,
    NoteKind,
    ProctorFlag,
    SideQuestSettings,
)
from .sources import ResultSource

REVIEW_PHOTO = "MYSTERY_PHOTO"
REVIEW_STAFF = "MYSTERY_STAFF_SUBMITTED"
NOT_VERIFIER = "You may not verify Mystery Quest completions for this event."
QR_MAX_CHARS = 512


@dataclass
class ClueSubmissionResult:
    attempt: Attempt
    matched: bool
    rewarded: bool
    reward_coins: int
    reward_entry_ref: str | None
    first_completion_entry_ref: str | None


@dataclass
class StaffVerifyResult:
    attempt: Attempt
    note: AttemptNote | None
    approved: bool
    reward_entry_ref: str | None
    first_completion_entry_ref: str | None


def already_submitted() -> ApiError:
    return errors.conflict(
        "mystery", "You have already submitted this Mystery Quest.", reason="MYSTERY_ALREADY_SUBMITTED"
    )


def _current_version_row(cfg: MysteryQuestConfig) -> MysteryQuestConfigVersion:
    return MysteryQuestConfigVersion.objects.get(config_id=cfg.pk, version=cfg.version)


def _evaluate_limits(participant_id: int, cfg: MysteryQuestConfig) -> limits.Evaluation:
    return limits.evaluate(
        limits.build_context(
            participant_id=participant_id,
            activity=cfg.activity,
            tier=cfg.level,
            day=cfg.festival_day,
            mystery_limit=cfg.attempt_limit,
        )
    )


def _enforce_attempt_rules(participant_id: int, cfg: MysteryQuestConfig) -> None:
    if mystery.has_submission(participant_id, cfg.pk):
        raise already_submitted()
    if _evaluate_limits(participant_id, cfg).blocked:
        raise errors.mystery_limit_reached()


def _lock_config_share(config_id: int) -> MysteryQuestConfig | None:
    if not event_locks.lock_rows(MysteryQuestConfig, [config_id], sq_locks.SHARE):
        return None
    return MysteryQuestConfig.objects.select_related("activity__event", "level", "target_event").get(
        pk=config_id
    )


def _is_live(cfg: MysteryQuestConfig | None) -> bool:
    return cfg is not None and cfg.state == MysteryConfigState.ACTIVE and cfg.approved_by_id is not None


def _was_live(cfg: MysteryQuestConfig | None, moment) -> bool:
    if cfg is None or cfg.approved_by_id is None or cfg.activated_at is None or moment < cfg.activated_at:
        return False
    if cfg.state == MysteryConfigState.ACTIVE:
        return True
    return cfg.state == MysteryConfigState.RETIRED and moment < cfg.retired_at


def _require_open_now(cfg: MysteryQuestConfig | None, now) -> None:
    if (
        not _is_live(cfg)
        or clock.festival_day_of(now) != cfg.festival_day
        or not mystery.is_window_open(cfg, now)
    ):
        raise errors.mystery_not_available()


def _require_gate(event_id: int) -> None:
    state = event_blockers.lock_gate_for_creation(event_id)  # G8g
    if state is None or state == EventState.SETTLED:
        raise errors.mystery_not_available()


def _create_attempt(
    *,
    participant: Account,
    operator: Account,
    cfg: MysteryQuestConfig,
    config_version: int,
    now,
    session: LabSession | None = None,
    external_handle: str = "",
    answer_digest: str = "",
    photo: StoredFile | None = None,
) -> Attempt:
    """A Mystery attempt is born `RESULT_PENDING`, pinned to the approved version (FR-SQ-57)."""
    version_row = _current_version_row(cfg)
    top = Attempt.objects.filter(
        participant_id=participant.pk, activity_id=cfg.activity_id, festival_day=cfg.festival_day
    ).aggregate(top=Max("attempt_number_for_day"))["top"]
    for _ in range(refs.MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                return Attempt.objects.create(
                    ref=refs.new_ref(refs.ATTEMPT),
                    participant=participant,
                    activity=cfg.activity,
                    event=cfg.activity.event,
                    session=session,
                    tier=cfg.level,
                    external_handle=external_handle,
                    operator=operator,
                    attempt_number_for_day=(top or 0) + 1,
                    festival_day=cfg.festival_day,
                    state=AttemptState.RESULT_PENDING,
                    started_at=now,
                    completed_at=now,
                    config_version_id=config_version,
                    mystery_config=cfg,
                    mystery_config_version=version_row,
                    activity_kind=cfg.activity_kind,
                    verification_method=cfg.verification_method,
                    answer_submitted=answer_digest,
                    mystery_photo=photo,
                )
        except IntegrityError as exc:
            if constraint_name(exc) != "sidequest_attempt_ref_key":
                raise
    raise errors.InvariantBreach("An attempt reference could not be drawn.")


def _quest_metadata(attempt: Attempt, cfg: MysteryQuestConfig) -> dict[str, Any]:
    return {
        "quest_ref": cfg.ref,
        "quest_version": attempt.mystery_config_version.version,
        "attempt_ref": attempt.ref,
    }


# --- CLUE (IN_SYSTEM) -------------------------------------------------------------------------------------


def submit_clue_answer(
    *, participant_id: int, answer: Any, correlation_id: uuid.UUID, source_address: str | None = None
) -> ClueSubmissionResult:
    if not isinstance(answer, str) or not answer.strip() or len(answer) > mystery.MAX_ANSWER_CHARS:
        raise errors.invalid("answer", f"Enter an answer of at most {mystery.MAX_ANSWER_CHARS} characters.")
    pre = mystery.active_mystery_for_now(clock.instant())
    if pre is None:
        raise errors.mystery_not_available()

    def tx() -> ClueSubmissionResult:
        with transaction.atomic():
            sq_locks.day_lock(pre.festival_day, shared=True)  # G0
            session = engine.lock(participants=[participant_id], actor=Actor.participant(participant_id))
            participant = Account.objects.get(pk=participant_id)  # locked by `engine.lock`
            _require_gate(pre.activity.event_id)
            counter = sq_locks.lock_counter(sq_locks.SHARE)  # G12
            sq_locks.lock_participant_limit(participant_id)
            cfg = _lock_config_share(pre.pk)
            now = clock.instant()
            _require_open_now(cfg, now)
            settlement_guard.refuse_if_settled(cfg.festival_day)
            if not mystery.participant_is_eligible(cfg, participant):
                raise errors.mystery_not_available()
            if cfg.activity_kind != MysteryActivityKind.CLUE:
                raise errors.mystery_wrong_kind("Today's Mystery Quest does not accept text answers.")
            _enforce_attempt_rules(participant_id, cfg)

            matched, digest = mystery.verify_answer_digest(answer, cfg.expected_answer_digest)
            attempt = _create_attempt(
                participant=participant,
                operator=participant,
                cfg=cfg,
                config_version=counter.version,
                now=now,
                answer_digest=digest,
            )
            coins, reward_ref, first_ref = 0, None, None
            if matched:  # ED-15 exception: an in-system approval has no human reviewer
                out = rewards.issue_for_approved(
                    session=session,
                    attempt=attempt,
                    reviewer=None,
                    now=now,
                    correlation_id=correlation_id,
                    event_ref=cfg.activity.event.ref,
                    by_human=False,
                )
                for entry in (out.reward_entry, out.first_completion_entry):
                    coins += entry.amount if entry is not None else 0
                reward_ref = out.reward_entry.ref if out.reward_entry is not None else None
                first_ref = out.first_completion_entry.ref if out.first_completion_entry is not None else None
            else:
                attempt_service.transition(
                    attempt,
                    AttemptState.REJECTED,
                    extra_fields={
                        "reviewed_at": now,
                        "review_decision": "REJECT",
                        "review_notes": "Incorrect clue answer.",
                    },
                )
            rewarded = attempt.state == AttemptState.REWARDED
            # The answer never reaches audit metadata or a log (plan §2.4; AT-SQ-53).
            audit.record(
                AuditAction.MYSTERY_ANSWER_SUBMITTED,
                actor=participant,
                correlation_id=correlation_id,
                source_address=source_address,
                participant=participant_of(participant),
                event_ref=cfg.activity.event.ref,
                target=("sidequest_attempt", attempt.ref),
                previous_status=AttemptState.RESULT_PENDING,
                new_status=attempt.state,
                metadata=_quest_metadata(attempt, cfg) | {"matched": matched, "rewarded": rewarded},
            )
            return ClueSubmissionResult(attempt, matched, rewarded, coins, reward_ref, first_ref)

    return engine.run(tx)


# --- PHOTO (STAFF_VERIFIED) -------------------------------------------------------------------------------


def upload_cap_bytes() -> int:
    """The cap before the caller's eligibility is known: it says nothing about today's quest."""
    configured = SideQuestSettings.objects.values_list("evidence_max_bytes", flat=True).get(pk=1)
    return min(configured, mystery.MAX_EVIDENCE_CAP_BYTES)


def submit_photo(
    *, participant_id: int, uploaded_file, correlation_id: uuid.UUID, source_address: str | None = None
) -> Attempt:
    ratelimit.enforce_participant_upload(participant_id)
    pre = mystery.active_mystery_for_now(clock.instant())
    if pre is None:
        raise errors.mystery_not_available()
    cap = upload_cap_bytes()
    uploaded_file.seek(0)
    raw = uploaded_file.read(cap + 1)
    if not raw:
        raise errors.mystery_photo_refused("The photo file is empty.")
    if len(raw) > cap:
        raise errors.mystery_photo_too_large(cap)
    try:
        checked = content_images.inspect(raw, max_bytes=cap)  # signature, structure, EXIF/GPS stripped
    except content_images.ImageRefused as exc:
        raise errors.mystery_photo_refused(exc.message) from exc

    stored: list[StoredFile] = []
    try:
        with transaction.atomic():
            sq_locks.day_lock(pre.festival_day, shared=True)  # G0
            participant = lock_actor(participant_id, roles=frozenset({Role.PARTICIPANT}))  # G1
            _require_gate(pre.activity.event_id)
            counter = sq_locks.lock_counter(sq_locks.SHARE)  # G12
            sq_locks.lock_participant_limit(participant_id)
            cfg = _lock_config_share(pre.pk)
            now = clock.instant()
            _require_open_now(cfg, now)
            settlement_guard.refuse_if_settled(cfg.festival_day)
            if not mystery.participant_is_eligible(cfg, participant):
                raise errors.mystery_not_available()
            if cfg.activity_kind != MysteryActivityKind.PHOTO:
                raise errors.mystery_wrong_kind("Today's Mystery Quest does not accept photo uploads.")
            if len(raw) > mystery.max_photo_bytes(cfg):
                raise errors.mystery_photo_too_large(mystery.max_photo_bytes(cfg))
            _enforce_attempt_rules(participant_id, cfg)
            photo = files.store(
                FilePurpose.MYSTERY_PHOTO,
                io.BytesIO(checked.data),
                detected_type=checked.ext,
                owner=participant,
            )
            stored.append(photo)
            attempt = _create_attempt(
                participant=participant,
                operator=participant,
                cfg=cfg,
                config_version=counter.version,
                now=now,
                photo=photo,
            )
            attempt_service.transition(
                attempt,
                AttemptState.SUBMITTED,
                extra_fields={"review_reason": REVIEW_PHOTO, "review_reasons": [REVIEW_PHOTO]},
            )
            audit.record(
                AuditAction.MYSTERY_PHOTO_SUBMITTED,
                actor=participant,
                correlation_id=correlation_id,
                source_address=source_address,
                participant=participant_of(participant),
                event_ref=cfg.activity.event.ref,
                target=("sidequest_attempt", attempt.ref),
                previous_status=AttemptState.RESULT_PENDING,
                new_status=attempt.state,
                metadata=_quest_metadata(attempt, cfg)
                | {"stored_file_ref": photo.ref, "sha256": photo.sha256},
            )
            return attempt
    except BaseException:
        for photo in stored:
            files.discard(photo.storage_name)  # no committed row owns these bytes
        raise


# --- STAFF_VERIFIED (SPONSOR_BOOTH, PHYSICAL, MANUAL) -----------------------------------------------------


def _verifier_authority(me: Account, event: RegisterableEvent, now) -> tuple[bool, str]:
    """(has review authority, the permission the audit names). 403 unless one applies (plan §2.3)."""
    if me.role in scope.DIRECT_ROLES:
        return True, "DIRECT"
    context = event_grant_context(event)
    if me.role == Role.EVENT_COORDINATOR and access_selectors.has_permission(
        me, "SIDEQUEST_REVIEW", context=context, now=now
    ):
        return True, "SIDEQUEST_REVIEW"
    if access_selectors.has_permission(me, "PROCTOR", context=context, now=now):
        return False, "PROCTOR"
    raise errors.forbidden(NOT_VERIFIER)


def _identifier(identifier_type: Any, identifier: Any) -> tuple[str, str]:
    key_type = v.choice("identifier_type", identifier_type, eligibility.KEY_TYPES)
    if key_type == "qr":
        if not isinstance(identifier, str) or not 0 < len(identifier) <= QR_MAX_CHARS:
            raise errors.invalid("identifier", "Send the scanned QR value.")
        return key_type, identifier
    return v.identity_key({key_type: identifier})


def _resolve_participant(key_type: str, value: str, event: RegisterableEvent) -> int | None:
    if key_type == "qr":
        token = reg_qr.verify(value, event_ref=event.ref)  # the signature; the token names a registration
        if isinstance(token, reg_qr.QrInvalid):
            return None
        return (
            Registration.objects.filter(qr_token=token, event_id=event.pk)
            .values_list("participant_id", flat=True)
            .first()
        )
    return eligibility.participant_id_by_key(key_type, value)


def verify_completion(
    *,
    actor_id: int,
    identifier_type: Any,
    identifier: Any,
    reason: Any,
    quest_ref: str | None = None,
    approve: Any = False,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> StaffVerifyResult:
    """FR-SQ-55a/d and FR-SQ-43: a Proctor's verification is only ever submitted for review; `approve=True`
    needs review authority. Authority is judged before the identifier is looked up (no enumeration)."""
    key_type, value = _identifier(identifier_type, identifier)
    clean_reason = v.reason_text(reason, required=True)
    if not isinstance(approve, bool):
        raise errors.invalid("approve", "approve must be a boolean.")
    if quest_ref is not None and (
        not isinstance(quest_ref, str) or not refs.MYSTERY_CONFIG_PATTERN.fullmatch(quest_ref)
    ):
        raise errors.not_found("There is no such Mystery Quest configuration.")

    pre_now = clock.instant()
    if quest_ref is None:
        pre = mystery.active_mystery_for_now(pre_now)
    else:
        pre = (
            MysteryQuestConfig.objects.select_related("activity__event", "level")
            .filter(ref=quest_ref, state=MysteryConfigState.ACTIVE, approved_by__isnull=False)
            .first()
        )
    if pre is None:
        raise errors.mystery_not_available()
    event = pre.activity.event
    can_review, _ = _verifier_authority(current_actor(actor_id, roles=scope.OPERATOR_ROLES), event, pre_now)
    if approve and not can_review:
        raise errors.forbidden(scope.NOT_REVIEWER)

    # NFR-SEC-8, SD-40: a scan or a typed identifier is a lookup (plan I-10); 429 past the operator's limit,
    # 503 without the store, before anyone is looked up.
    ratelimit.enforce_lookup(actor_id)
    participant_id = _resolve_participant(key_type, value, event)
    if participant_id is None:
        raise errors.not_registered()

    def tx() -> StaffVerifyResult:
        with transaction.atomic():
            sq_locks.day_lock(pre.festival_day, shared=True)  # G0
            session = None
            if approve:
                session = engine.lock(
                    participants=[participant_id],
                    actor=Actor.staff(actor_id, roles=scope.REVIEW_ROLES),
                )
                me = session.actor_account
            else:
                me = lock_actor(actor_id, roles=scope.OPERATOR_ROLES, also=[participant_id])
            _require_gate(event.pk)
            counter = sq_locks.lock_counter(sq_locks.SHARE)  # G12
            sq_locks.lock_participant_limit(participant_id)
            cfg = _lock_config_share(pre.pk)
            now = clock.instant()
            _, permission = _verifier_authority(me, event, now)  # re-judged under the locks
            if approve:
                permission = scope.require_reviewer(me, event, now=now)
            _require_open_now(cfg, now)
            settlement_guard.refuse_if_settled(cfg.festival_day)
            if cfg.verification_method != MysteryVerificationMethod.STAFF_VERIFIED:
                raise errors.mystery_wrong_kind("This quest is not verified by staff.")
            if cfg.activity_kind == MysteryActivityKind.PHOTO:
                raise errors.mystery_wrong_kind("A photo is uploaded by the participant and reviewed.")

            participant = Account.objects.get(pk=participant_id)
            try:
                eligibility.judge(participant, eligibility.registration_for(event.pk, participant_id))
            except eligibility.Refuse as refusal:
                raise refusal.error from refusal
            if not mystery.participant_is_eligible(cfg, participant):
                raise errors.mystery_not_available()
            _enforce_attempt_rules(participant_id, cfg)

            flagged = ProctorFlag.objects.filter(
                attempt__participant_id=participant_id,
                attempt__activity_id=cfg.activity_id,
                attempt__festival_day=cfg.festival_day,
                resolution__isnull=True,
            ).exists()
            direct = approve and not flagged  # MQ-05, AT-SQ-35c: a flag sends it to review
            attempt = _create_attempt(
                participant=participant,
                operator=me,
                cfg=cfg,
                config_version=counter.version,
                now=now,
            )
            attempt_service.transition(
                attempt,
                AttemptState.SUBMITTED,
                extra_fields={}
                if direct
                else {"review_reason": REVIEW_STAFF, "review_reasons": [REVIEW_STAFF]},
            )
            note = AttemptNote.objects.create(
                attempt=attempt, flag=None, author=me, kind=NoteKind.NOTE, text=clean_reason, created_at=now
            )
            audit.record(
                AuditAction.MYSTERY_COMPLETION_VERIFIED,
                actor=me,
                correlation_id=correlation_id,
                source_address=source_address,
                participant=participant_of(participant),
                event_ref=event.ref,
                actor_permission=permission,
                target=("sidequest_attempt", attempt.ref),
                previous_status=AttemptState.RESULT_PENDING,
                new_status=attempt.state,
                reason=clean_reason,
                metadata=_quest_metadata(attempt, cfg) | {"activity_kind": cfg.activity_kind},
            )
            if not direct:
                return StaffVerifyResult(attempt, note, False, None, None)
            outcome = review._apply_approval(  # noqa: SLF001
                session=session,
                attempt=attempt,
                actor=me,
                event=event,
                perm=permission,
                open_flags=[],
                now=now,
                resolution_kind="REVIEWED",
                reason_code="MYSTERY_VERIFIED",
                notes=clean_reason,
                forced=False,
                correlation_id=correlation_id,
                source_address=source_address,
            )
            return StaffVerifyResult(
                outcome.attempt,
                note,
                True,
                outcome.reward_entry_ref,
                outcome.first_completion_entry_ref,
            )

    return engine.run(tx) if approve else tx()


# --- SESSION_ATTENDANCE (IN_SYSTEM) -----------------------------------------------------------------------


def on_session_attended(
    *,
    registration_id: int,  # noqa: ARG001
    event_id: int,
    participant_id: int,
    staff_id: int,  # noqa: ARG001
    attended_at,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
    repair_quest_id: int | None = None,
) -> None:
    """Complete a `SESSION_ATTENDANCE` quest when attendance for its event is recorded (MQ-06). The day and
    the window are judged at `attended_at`. Idempotent, so it may be replayed to repair a missed hook.

    `repair_quest_id` (the reconcile command) names the quest, which may have been retired since: attendance
    recorded while it was live is still honoured. A settled day is never changed."""
    day = clock.festival_day_of(attended_at)
    if day is None:
        return
    quests = MysteryQuestConfig.objects.select_related("activity__event").filter(
        festival_day=day,
        approved_by__isnull=False,
        activity_kind=MysteryActivityKind.SESSION_ATTENDANCE,
        target_event_id=event_id,
    )
    if repair_quest_id is None:
        pre = quests.filter(state=MysteryConfigState.ACTIVE).first()
    else:
        pre = quests.filter(pk=repair_quest_id, activated_at__isnull=False).first()
    if pre is None:
        return

    def tx() -> None:
        with transaction.atomic():
            sq_locks.day_lock(day, shared=True)  # G0
            session = engine.lock(participants=[participant_id], actor=Actor.system())  # G1 + G3
            participant = Account.objects.get(pk=participant_id)
            state = event_blockers.lock_gate_for_creation(pre.activity.event_id)  # G8g
            if state is None or state == EventState.SETTLED:
                return
            counter = sq_locks.lock_counter(sq_locks.SHARE)  # G12
            sq_locks.lock_participant_limit(participant_id)
            cfg = _lock_config_share(pre.pk)
            offered = _is_live(cfg) if repair_quest_id is None else _was_live(cfg, attended_at)
            if (
                not offered
                or cfg.target_event_id != event_id
                or not mystery.is_window_open(cfg, attended_at)
                or DaySettlement.objects.filter(day_id=day).exists()
                or not mystery.participant_is_eligible(cfg, participant)
                or mystery.has_submission(participant_id, cfg.pk)
                or _evaluate_limits(participant_id, cfg).blocked
            ):
                return
            now = clock.instant()
            attempt = _create_attempt(
                participant=participant,
                operator=participant,
                cfg=cfg,
                config_version=counter.version,
                now=now,
            )
            rewards.issue_for_approved(
                session=session,
                attempt=attempt,
                reviewer=None,
                now=now,
                correlation_id=correlation_id,
                event_ref=cfg.activity.event.ref,
                by_human=False,
            )
            audit.record(
                AuditAction.MYSTERY_COMPLETION_VERIFIED,
                actor=audit.SYSTEM,
                correlation_id=correlation_id,
                source_address=source_address,
                participant=participant_of(participant),
                event_ref=cfg.activity.event.ref,
                target=("sidequest_attempt", attempt.ref),
                previous_status=AttemptState.RESULT_PENDING,
                new_status=attempt.state,
                reason="Session attendance verified in-system",
                metadata=_quest_metadata(attempt, cfg) | {"target_event_id": event_id},
            )

    engine.run(tx)


# --- FILE_RESULT (FILE_IMPORT), through the 4.8b importer -------------------------------------------------


def _require_import_authority(me: Account, event: RegisterableEvent, now) -> None:
    if me.role in scope.DIRECT_ROLES:
        return
    if access_selectors.has_permission(me, "PROCTOR", context=event_grant_context(event), now=now):
        return
    if me.role == Role.EVENT_COORDINATOR and is_assigned(me.pk, event.pk):
        return
    raise errors.forbidden(scope.NOT_UPLOADER)


def import_mystery_results(
    source: ResultSource,
    *,
    quest_ref: str,
    actor_id: int,
    idempotency_key: str,
    display_name: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> importing.ImportReport:
    """FR-SQ-55a: a `FILE_RESULT` quest's file goes through the 4.8b importer, so validation, review, flags
    and idempotency are the same as for Typing (IC-10)."""
    if not refs.MYSTERY_CONFIG_PATTERN.fullmatch(quest_ref):
        raise errors.not_found("There is no such Mystery Quest configuration.")
    cfg = MysteryQuestConfig.objects.select_related("activity__event").filter(ref=quest_ref).first()
    if cfg is None:
        raise errors.not_found("There is no such Mystery Quest configuration.")
    with transaction.atomic():
        me = lock_actor(actor_id, roles=scope.OPERATOR_ROLES)
        _require_import_authority(me, cfg.activity.event, clock.instant())
        event_locks.lock_rows(MysteryQuestConfig, [cfg.pk], sq_locks.NO_KEY_UPDATE)  # one session per quest
        cfg.refresh_from_db()
        if cfg.activity_kind != MysteryActivityKind.FILE_RESULT:
            raise errors.mystery_wrong_kind("File import only applies to FILE_RESULT Mystery Quests.")
        today = clock.festival_day_of(clock.instant())
        if not _is_live(cfg) or today is None or today < cfg.festival_day:
            raise errors.mystery_not_available()
        settlement_guard.refuse_if_settled(cfg.festival_day)
        label = session_label(cfg)
        session = LabSession.objects.filter(
            activity_id=cfg.activity_id, day_id=cfg.festival_day, label=label
        ).first() or LabSession.objects.create(
            ref=refs.new_ref(refs.SESSION),
            activity_id=cfg.activity_id,
            day_id=cfg.festival_day,
            label=label,
            opened_by=me,
        )
    return importing.run(
        source,
        session_ref=session.ref,
        actor_id=actor_id,
        idempotency_key=idempotency_key,
        display_name=display_name,
        correlation_id=correlation_id,
        source_address=source_address,
    )


def session_label(cfg: MysteryQuestConfig) -> str:
    return f"Mystery {cfg.ref}"


def ensure_import_attempt(session: LabSession, *, participant_id: int, handle: str, actor_id: int) -> None:
    """Called by the importer for a row of a Mystery session: there is no lab start, so the open attempt the
    row will fill is created here, under the same rules as any other submission. A row that may not create
    one is left to the importer, which records it as unmatched.

    Nothing is created for a handle the session already holds: the row then matches (or duplicates) that
    attempt, and a second open attempt under one handle would be ambiguous and leave both stranded."""
    pre = MysteryQuestConfig.objects.filter(
        festival_day=session.day_id,
        activity_id=session.activity_id,
        activity_kind=MysteryActivityKind.FILE_RESULT,
        state=MysteryConfigState.ACTIVE,
        approved_by__isnull=False,
    ).first()
    if pre is None or not handle or session.label != session_label(pre):
        return
    with transaction.atomic():
        sq_locks.day_lock(session.day_id, shared=True)  # G0
        me = lock_actor(actor_id, roles=scope.OPERATOR_ROLES, also=[participant_id])  # G1
        _require_import_authority(me, session.activity.event, clock.instant())
        counter = sq_locks.lock_counter(sq_locks.SHARE)  # G12
        sq_locks.lock_session(session.pk, sq_locks.NO_KEY_UPDATE)  # one creator per handle
        sq_locks.lock_participant_limit(participant_id)
        cfg = _lock_config_share(pre.pk)
        participant = Account.objects.get(pk=participant_id)
        if (
            not _is_live(cfg)
            or DaySettlement.objects.filter(day_id=cfg.festival_day).exists()
            or not mystery.participant_is_eligible(cfg, participant)
            or mystery.has_submission(participant_id, cfg.pk)
            or Attempt.objects.filter(session_id=session.pk, external_handle__iexact=handle).exists()
            or _evaluate_limits(participant_id, cfg).blocked
        ):
            return
        _create_attempt(
            participant=participant,
            operator=me,
            cfg=cfg,
            config_version=counter.version,
            now=clock.instant(),
            session=session,
            external_handle=handle,
        )
