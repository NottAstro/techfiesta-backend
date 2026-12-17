"""Check-in: the scan, the key lookup and the manual entry (plan 4.6e sections 5, 8; CI-3, CI-6 to CI-12,
CI-17).

The ONLY writer of a registration's `CHECKED_IN` state and of `AttendanceRecord` (an AST guard proves it). It
posts no ledger entry, takes no coin lock and imports nothing from `ledger` (FR-REG-27, A-26).

Lock order (4.3 plan 10.1; CI-9): G1 the acting staff account `FOR SHARE` and the participant `FOR KEY SHARE`,
one ascending-pk pass, the actor re-read as stored now (AUD-30) -> G8g the event's gate row `FOR SHARE`, then
the event re-read in a new statement (state and the cancellation marker) -> G9 the actor's live assignment row
`FOR SHARE` (Coordinator and Volunteer) -> G12 the registration `FOR NO KEY UPDATE`, re-read -> the record,
the registration UPDATE and the audit row. **The event row is never locked**, so a check-in never waits on the
capacity counter or on a checkout (NFR-SYS-4); the gate conflicts with a lifecycle transition's or the
cancellation marker's `FOR NO KEY UPDATE`, so no check-in commits after the event left LIVE or was cancelled.

A scan that reaches a registration answers with an outcome (CI-6), not an HTTP error: a refusal at the door is
a normal result. Transport, scope and state-of-the-event failures are HTTP errors (400, 403, 404, 409, 429).
Nothing here logs or audits a payload, a token, a typed key or a name (CI-15, section 8).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models.functions import Now

from apps.access.capabilities import Capability, role_has
from apps.accounts import purge_hooks
from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.accounts.throttles import CHECKIN_LOOKUPS, CHECKIN_SCANS, AttemptLimiter
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.db.snapshot import read_snapshot
from apps.events import locks, scope
from apps.events.models import EventState, ParticipationMode, RegisterableEvent
from apps.registrations import clock, qr
from apps.registrations.models import Registration
from apps.registrations.types import INACTIVE_REGISTRATION_STATES, RegistrationState

from . import cancellation, card, refs, validation
from . import hooks as attendance_hooks
from .models import AttendanceRecord
from .types import STATE_REFUSALS, Method, Outcome, Refusal

logger = logging.getLogger(__name__)

CHECKIN_ROLES = frozenset({Role.ADMIN, Role.EVENT_COORDINATOR, Role.VOLUNTEER})
NOT_LIVE = "Check-in is open only while the event is live."
MANUAL_CLOSED = "Manual check-in is open only while the event is live or awaiting results."
MANUAL_WINDOW = timedelta(hours=72)  # B-2: at most this far back
NOT_FOUND_EVENT = "There is no such event."


def after_gate_locked() -> None:
    """Called once G8g is granted (before the event is re-read). A no-op; race tests pause a holder here."""


def after_registration_locked() -> None:
    """Called once G12, the registration row, is granted. A no-op; race tests pause a holder here."""


def hash_session(session_key: str | None) -> str | None:
    """The `AccountSession` key as a hash (CI-2): the row itself may be purged, the record must survive."""
    if not session_key:
        return None
    return hashlib.sha256(session_key.encode()).hexdigest()


def _event_ref(event_id: int) -> str:
    """The event's ref; an unknown event is 404 (E-11), before anything else."""
    ref = RegisterableEvent.objects.filter(pk=event_id).values_list("ref", flat=True).first()
    if ref is None:
        raise validation.not_found(NOT_FOUND_EVENT)
    return ref


def _forbidden(message: str = scope.OWN_EVENTS_ONLY):
    return validation.forbidden(message)


def _conflict(message: str):
    return validation.field_error("event", message, status=409)


def _lock_accounts(actor_id: int, participant_id: int | None) -> None:
    """G1: the actor `FOR SHARE` and the participant `FOR KEY SHARE`, one statement each in ascending pk."""
    modes = {actor_id: locks.SHARE}
    if participant_id is not None and participant_id != actor_id:
        modes[participant_id] = locks.KEY_SHARE
    for pk in sorted(modes):
        locks.lock_rows(Account, [pk], modes[pk])


def _require_capability(actor: Account, capability: Capability) -> None:
    if not role_has(actor.role, capability):
        raise _forbidden("Your account may not do this.")


def _enter(
    actor_id: int, event_id: int, participant_id: int | None, *, manual: bool
) -> tuple[Account, RegisterableEvent]:
    """G1, G8g and G9 (inside the caller's transaction); the actor and the event as stored now. Raises 403 for
    an actor outside scope (before anything about a participant), 409 for a cancelled or not-live event."""
    _lock_accounts(actor_id, participant_id)
    actor = current_actor(actor_id, roles=CHECKIN_ROLES)  # re-read after the lock (AUD-30)
    _require_capability(
        actor, Capability.RECORD_MANUAL_CHECKIN if manual else Capability.CHECK_IN_PARTICIPANTS
    )
    if not locks.lock_gate(event_id, locks.SHARE):  # G8g: never the event row
        raise validation.not_found(NOT_FOUND_EVENT)
    after_gate_locked()
    event = RegisterableEvent.objects.get(pk=event_id)  # a new statement: sees what the gate waited for
    if actor.role != Role.ADMIN and not scope.is_assigned_under_share_lock(  # G9
        actor.pk, event.pk, kind=actor.role
    ):
        raise _forbidden()
    _require_open(event, manual=manual)
    return actor, event


def _require_open(event: RegisterableEvent, *, manual: bool) -> None:
    if cancellation.is_cancelled(event):
        raise _conflict(cancellation.MESSAGE)  # CI-17
    allowed = (EventState.LIVE, EventState.RESULTS_PENDING) if manual else (EventState.LIVE,)
    if event.state not in allowed:
        raise _conflict(MANUAL_CLOSED if manual else NOT_LIVE)


def _refusal_for(
    registration: Registration, participant: Account, event: RegisterableEvent
) -> Refusal | None:
    """CI-7, B-3, B-4: why this registration cannot check in now, or None (it is CONFIRMED and clear)."""
    if registration.state in STATE_REFUSALS:
        return STATE_REFUSALS[registration.state]
    if registration.state != RegistrationState.CONFIRMED.value:
        return Refusal.NOT_REGISTERED  # an unknown state: fail closed
    if participant.state != "ACTIVE":
        return Refusal.ACCOUNT_RESTRICTED  # B-3
    if event.participation_mode == ParticipationMode.TEAM and (
        event.roster_lock_at is None or clock.checkout_instant() < event.roster_lock_at
    ):
        return Refusal.ROSTER_NOT_LOCKED  # B-4: a second layer; 4.6d2 prevents a TEAM event going LIVE early
    return None


def _refused(
    reason: Refusal, *, actor: Account, event: RegisterableEvent, card_body: dict | None = None
) -> dict:
    logger.info("Check-in refused: staff=%s event=%s reason=%s", actor.pk, event.ref, reason.value)
    return {"outcome": Outcome.REFUSED.value, "reason": reason.value, "card": card_body}


def _insert_record(
    *,
    registration: Registration,
    actor: Account,
    method: Method,
    key_reason: str | None,
    reason: str | None,
    attended_at: datetime | None,
    session_hash: str | None,
    device_label: str | None,
    correlation_id: uuid.UUID,
) -> AttendanceRecord:
    for attempt in range(refs.MAX_ATTEMPTS):
        try:
            with transaction.atomic():
                record = AttendanceRecord.objects.create(
                    ref=refs.new_ref(),
                    registration_id=registration.pk,
                    event_id=registration.event_id,
                    participant_id=registration.participant_id,
                    staff_id=actor.pk,
                    method=method.value,
                    key_reason=key_reason,
                    reason=reason,
                    attended_at=attended_at if attended_at is not None else Now(),
                    staff_session_id=session_hash,
                    device_label=device_label,
                    correlation_id=correlation_id,
                )
            record.refresh_from_db()
            return record
        except IntegrityError as exc:
            if "attendance_record_ref_key" not in str(exc) or attempt == refs.MAX_ATTEMPTS - 1:
                raise
    raise AssertionError("unreachable")  # pragma: no cover


def _check_in(
    *,
    actor: Account,
    event: RegisterableEvent,
    registration: Registration,
    participant: Account,
    method: Method,
    key_reason: str | None = None,
    reason: str | None = None,
    attended_at: datetime | None = None,
    session_hash: str | None,
    device_label: str | None,
    correlation_id: uuid.UUID,
    source_address: str | None,
) -> dict:
    """G12 decided: record, state, audit. `registration` is the row as re-read under its lock."""
    record = _insert_record(
        registration=registration,
        actor=actor,
        method=method,
        key_reason=key_reason,
        reason=reason,
        attended_at=attended_at,
        session_hash=session_hash,
        device_label=device_label,
        correlation_id=correlation_id,
    )
    moved = Registration.objects.filter(pk=registration.pk, state=RegistrationState.CONFIRMED.value).update(
        state=RegistrationState.CHECKED_IN.value, updated_at=Now()
    )
    if moved != 1:  # cannot happen under the row lock; never leave a record without its state change
        raise RuntimeError("The registration was not CONFIRMED under its lock.")
    manual = method is Method.MANUAL
    metadata: dict[str, Any] = {"record": record.ref, "method": method.value}
    if key_reason:
        metadata["key_reason"] = key_reason
    if device_label:
        metadata["device_label"] = device_label
    if manual:
        metadata["attended_at"] = record.attended_at.isoformat()
    audit.record(
        AuditAction.ATTENDANCE_MANUAL_CHECKIN if manual else AuditAction.ATTENDANCE_CHECKED_IN,
        actor=actor,
        correlation_id=correlation_id,
        participant=participant,
        target=("registration", registration.ref),
        event_ref=event.ref,
        reason=reason or "",
        previous_status=RegistrationState.CONFIRMED.value,
        new_status=RegistrationState.CHECKED_IN.value,
        source_address=source_address,
        metadata=metadata,
    )
    registration.state = RegistrationState.CHECKED_IN.value
    reg_id = registration.pk
    ev_id = event.pk
    part_id = participant.pk
    staff_id = actor.pk
    rec_attended_at = record.attended_at
    transaction.on_commit(
        lambda: attendance_hooks.fire_attendance_recorded(
            registration_id=reg_id,
            event_id=ev_id,
            participant_id=part_id,
            staff_id=staff_id,
            attended_at=rec_attended_at,
            correlation_id=correlation_id,
            source_address=source_address,
        )
    )
    return {
        "outcome": Outcome.CHECKED_IN.value,
        "reason": None,
        "card": card.build(registration=registration, participant=participant, event=event, record=None),
        "record": record.ref,
        "attended_at": record.attended_at.isoformat(),
        "method": method.value,
    }


def _decide(
    *,
    actor: Account,
    event: RegisterableEvent,
    registration: Registration,
    participant: Account,
    **record_args,
) -> dict:
    """CI-10, section 5.1 step 5, under the registration's lock."""
    if registration.state == RegistrationState.CHECKED_IN.value:
        record = AttendanceRecord.objects.filter(registration_id=registration.pk).first()
        return {
            "outcome": Outcome.ALREADY_CHECKED_IN.value,
            "reason": None,
            "card": card.build(
                registration=registration, participant=participant, event=event, record=record
            ),
        }
    refusal = _refusal_for(registration, participant, event)
    if refusal is not None:
        body = card.build(registration=registration, participant=participant, event=event)
        return _refused(refusal, actor=actor, event=event, card_body=body)
    return _check_in(
        actor=actor, event=event, registration=registration, participant=participant, **record_args
    )


# --- scan -----------------------------------------------------------------------------------------------


def scan(
    *,
    actor_id: int,
    body: dict,
    session_key: str | None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> dict:
    """QR (`body["payload"]`) or KEY (`body["registration"]` and `body["key_reason"]`); `body` is the output
    of `validation.scan_body`. Returns the CI-6 envelope fields."""
    AttemptLimiter(CHECKIN_SCANS).consume(actor_id).enforce()  # CI-14
    event_id = body["event_id"]
    event_ref = _event_ref(event_id)
    method = Method.QR if "payload" in body else Method.KEY
    token = None
    found = None
    pre_refusal: Refusal | None = None
    registration_id = participant_id = None
    if method is Method.QR:
        verified = qr.verify(body["payload"], event_ref=event_ref)  # CI-12: the only check
        if isinstance(verified, qr.QrInvalid):
            pre_refusal = (
                Refusal.WRONG_EVENT if verified.reason is qr.QrReason.WRONG_EVENT else Refusal.QR_INVALID
            )
            if verified.reason is qr.QrReason.BAD_SIGNATURE:
                logger.warning("Check-in QR with a bad signature: staff=%s event_id=%s", actor_id, event_id)
        else:
            token = verified
            found = Registration.objects.filter(qr_token=token).values_list("pk", "participant_id").first()
    else:
        found = (
            Registration.objects.filter(ref=body["registration"], event_id=event_id)
            .values_list("pk", "participant_id")
            .first()
        )
    if pre_refusal is None:
        if found is None:
            pre_refusal = Refusal.QR_INVALID if method is Method.QR else Refusal.NOT_REGISTERED
        else:
            registration_id, participant_id = found
    with transaction.atomic():
        actor, event = _enter(actor_id, event_id, participant_id, manual=False)
        if pre_refusal is not None:
            return _refused(pre_refusal, actor=actor, event=event)
        locks.lock_rows(Registration, [registration_id], locks.NO_KEY_UPDATE)  # G12
        after_registration_locked()
        registration = Registration.objects.filter(pk=registration_id).first()  # re-read under the lock
        if (
            registration is None
            or registration.event_id != event.pk
            or (token is not None and registration.qr_token != token)  # reissued while we waited (CI-12)
        ):
            return _refused(
                Refusal.QR_INVALID if method is Method.QR else Refusal.NOT_REGISTERED,
                actor=actor,
                event=event,
            )
        participant = Account.objects.get(pk=registration.participant_id)
        return _decide(
            actor=actor,
            event=event,
            registration=registration,
            participant=participant,
            method=method,
            key_reason=body.get("key_reason"),
            session_hash=hash_session(session_key),
            device_label=body.get("device_label"),
            correlation_id=correlation_id,
            source_address=source_address,
        )


# --- manual ---------------------------------------------------------------------------------------------


def _went_live_at(event: RegisterableEvent) -> datetime | None:
    """The moment the event last went LIVE: the audit row of that transition (B-2)."""
    return (
        AuditLog.objects.filter(
            action=AuditAction.EVENT_STATE_CHANGED.value,
            event_ref=event.ref,
            new_status=EventState.LIVE.value,
        )
        .order_by("-created_at", "-id")
        .values_list("created_at", flat=True)
        .first()
    )


def manual(
    *,
    actor_id: int,
    body: dict,
    session_key: str | None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> dict:
    """Manual check-in (FR-REG-32): Admin, or a Coordinator on an assigned event; a free-text reason; an
    optional earlier `attended_at` (B-2). Same locks and decisions as a scan; method MANUAL."""
    AttemptLimiter(CHECKIN_SCANS).consume(actor_id).enforce()
    event_id = body["event_id"]
    _event_ref(event_id)
    found = (
        Registration.objects.filter(ref=body["registration"], event_id=event_id)
        .values_list("pk", "participant_id")
        .first()
    )
    registration_id, participant_id = found if found is not None else (None, None)
    with transaction.atomic():
        actor, event = _enter(actor_id, event_id, participant_id, manual=True)
        if registration_id is None:
            return _refused(Refusal.NOT_REGISTERED, actor=actor, event=event)
        attended_at = body.get("attended_at")
        if attended_at is not None:
            now = clock.checkout_instant()
            earliest = max(now - MANUAL_WINDOW, _went_live_at(event) or (now - MANUAL_WINDOW))
            if attended_at > now:
                raise validation.field_error("attended_at", "The time cannot be in the future.")
            if attended_at < earliest:
                raise validation.field_error(
                    "attended_at", "The time must be after the event went live and within the last 72 hours."
                )
        locks.lock_rows(Registration, [registration_id], locks.NO_KEY_UPDATE)  # G12
        after_registration_locked()
        registration = Registration.objects.filter(pk=registration_id).first()
        if registration is None or registration.event_id != event.pk:
            return _refused(Refusal.NOT_REGISTERED, actor=actor, event=event)
        participant = Account.objects.get(pk=registration.participant_id)
        return _decide(
            actor=actor,
            event=event,
            registration=registration,
            participant=participant,
            method=Method.MANUAL,
            reason=body["reason"],
            attended_at=attended_at,
            session_hash=hash_session(session_key),
            device_label=body.get("device_label"),
            correlation_id=correlation_id,
            source_address=source_address,
        )


# --- lookup ---------------------------------------------------------------------------------------------


def lookup(*, actor_id: int, body: dict) -> dict:
    """Section 5.2: read-only. Scope first, then the event (a cancelled one is 409), then the participant by
    SAP ID or Unique User ID, then a live registration for the event. The same `NOT_REGISTERED` answer for
    every miss, so the desk cannot probe which accounts exist (CI-7, CI-13)."""
    AttemptLimiter(CHECKIN_LOOKUPS).consume(actor_id).enforce()
    event_id = body["event_id"]
    _event_ref(event_id)
    key = body["key"]
    with read_snapshot():
        actor = current_actor(actor_id, roles=CHECKIN_ROLES)
        _require_capability(actor, Capability.CHECK_IN_PARTICIPANTS)
        event = RegisterableEvent.objects.get(pk=event_id)
        if actor.role != Role.ADMIN and not scope.is_assigned_as(actor.pk, event.pk, actor.role):
            raise _forbidden()  # before the key is read
        _require_open(event, manual=False)
        participant = (
            Account.objects.filter(sap_id=key).first()
            if key.isdigit()
            else Account.objects.filter(unique_user_id=key.upper()).first()
        )
        if participant is not None:
            purge_hooks.refuse_if_purged(participant)  # 4.15b D-11
        registration = None
        if participant is not None:
            registration = (
                Registration.objects.filter(event_id=event.pk, participant_id=participant.pk)
                .exclude(state__in=INACTIVE_REGISTRATION_STATES)
                .first()
            )
        if registration is None:
            logger.info("Check-in lookup found no registration: staff=%s event=%s", actor.pk, event.ref)
            return {"outcome": Outcome.REFUSED.value, "reason": Refusal.NOT_REGISTERED.value, "card": None}
        logger.info(
            "Check-in lookup hit: staff=%s event=%s registration=%s", actor.pk, event.ref, registration.ref
        )
        record = (
            AttendanceRecord.objects.filter(registration_id=registration.pk).first()
            if registration.state == RegistrationState.CHECKED_IN.value
            else None
        )
        return {
            "outcome": None,
            "reason": None,
            "card": card.build(
                registration=registration, participant=participant, event=event, record=record
            ),
        }
