"""An Admin cancels a registration (slice 4.6d1 CP-2; plan 4.6d RL-5 to RL-9; FR-REG-35, 36, 37, 23, 12).

THE WRITER OF `CANCELLED` (R-i): `cancel_locked` (one row, FR-REG-36 items 1 to 6), and two cases that
have no reward and no place to return: `cancel_paid_after_marker` (4.6b1 handover H-h: a capture that lands
after its event's cancellation) and `cancel_unpaid_of_cancelled_event` (the cascade closing an open order).
A participant has no way here (FR-REG-33, AT-REG-16): the callers are the Admin route's service below, the
event-cancellation cascade (`event_cancellation.py`) and the payment confirmation for the H-h case. No refund
exists anywhere (FR-REG-34).

`cancel_locked(row, ...)` runs inside the caller's transaction, which holds, in the order of plan RL-10:
G1 and G3 (`ledger.lock`, with the cancelling Admin as the staff actor, so the Admin is locked `FOR SHARE`
in the same pass, R-f), G8 the event (when a place is returned) and G12 the order. It never writes CONFIRMED
and never
posts a positive entry. In order:

  1. the row is re-read and must be in a cancellable state (B-1);
  2. a reward (`base_coins_awarded > 0`) is reversed EXACTLY ONCE through `corrections.reverse_linked`
     (replay if already done; `ReversalPending` becomes `ReversalBlocked`), shortfall recorded (FR-REG-37);
  3. `state = CANCELLED`, the cancellation columns, and `qr_invalidated_at` when a token exists (the token is
     kept so a scan can say "cancelled", RL-8);
  4. `capacity.release` when the row's reservation is CONVERTED and the caller asks (RL-7);
  5. audit `registration.cancelled`; 6. the email to the participant (queued in this transaction, B-5).

Every public name of this module that touches a registration is a clearly named function, so a later merge of
the guard texts and of the confirmation module is mechanical (H-e).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.errors import ApiError
from apps.events import locks as event_locks
from apps.events import validation
from apps.events.models import EventState, ParticipationMode, RegisterableEvent
from apps.ledger import corrections, engine
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.ledger.types import RequestState
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from . import capacity, locks
from .models import CapacityReservation, Registration, RegistrationOrder
from .types import OrderState, RegistrationState, ReservationState

REQUEST_KEY_PREFIX = "reg-cancel-"  # FR-ANL-19 reads the shortfall of reversals whose key starts with this
MAX_REASON = 500
CANCELLABLE = (
    RegistrationState.PENDING_TEAM_CONFIRMATION.value,
    RegistrationState.CONFIRMED.value,
    RegistrationState.CHECKED_IN.value,
)
FINAL_EVENT_STATES = (EventState.ADMIN_FINALIZED.value, EventState.SETTLED.value)
CAUSE_DIRECT = "DIRECT"
CAUSE_EVENT = "EVENT_CANCELLED"

NOT_FOUND = "There is no such record."
AWAITING_MESSAGE = "This registration is waiting for payment. It expires unpaid, or cancel it after payment."
FINAL_MESSAGE = "The event's results are final: a registration can no longer be cancelled."
ENDED_MESSAGE = "This registration has already ended."
PENDING_MESSAGE = "A reversal request for this reward is pending; approve or reject it first."
CASCADE_MESSAGE = "This event is being cancelled: its registrations are cancelled by that process."
TEAM_MESSAGE = "Team cancellation arrives with the roster tools."


def after_row_read() -> None:
    """After `cancel_locked` locked and read the row. A no-op; the race test pauses a holder here."""


class RewardEntryMissing(RuntimeError):
    """A row says it was rewarded but its ledger entry cannot be found: corrupt, never guessed over."""


class ReversalBlocked(Exception):
    """A Coin Manager's reversal request for the row's reward is waiting (`ReversalPending`): the unit is not
    cancelled. The direct cancel answers 409; the cascade lists the unit as blocked and retries it."""

    def __init__(self, request_ref: str) -> None:
        super().__init__(PENDING_MESSAGE)
        self.request_ref = request_ref


class NotCancellable(Exception):
    """The row is not in a state an Admin may cancel (B-1)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Cancelled:
    """What `cancel_locked` did. `reversal` is None for a row with no reward."""

    reversal: corrections.Reversed | None
    place_returned: bool
    previous_state: str


def request_key(registration_ref: str) -> str:
    return f"{REQUEST_KEY_PREFIX}{registration_ref}"


def reward_entry(row: Registration) -> LedgerEntry | None:
    """The row's Base Coin reward entry, found by its source (the one credit posted for the registration;
    a reversal's own source is the entry it reverses, so only the reward has `source_type = registration`)."""
    return LedgerEntry.objects.filter(
        balance_effect__gt=0,
        source_type="registration",
        source_id=row.ref,
        participant_id=row.participant_id,
    ).first()


def pending_reversal_ref(row: Registration) -> str | None:
    """The waiting Coin Manager request for the row's reward, if any (a plain read)."""
    if not row.base_coins_awarded:
        return None
    entry = reward_entry(row)
    if entry is None:
        return None
    return (
        ReversalRequest.objects.filter(target_entry_id=entry.pk, state=RequestState.PENDING_APPROVAL.value)
        .values_list("ref", flat=True)
        .first()
    )


def reversal_of(row: Registration) -> corrections.Reversed | None:
    """The applied reversal of the row's reward, for a replayed answer."""
    entry = reward_entry(row)
    if entry is None:
        return None
    request = ReversalRequest.objects.filter(
        target_entry_id=entry.pk, state=RequestState.APPLIED.value
    ).first()
    if request is None:
        return None
    applied = LedgerEntry.objects.get(pk=request.applied_entry_id)
    return corrections.Reversed(
        reversal_id=request.ref,
        amount=applied.amount,
        recovered=abs(applied.balance_effect),
        shortfall=applied.shortfall,
        already_reversed=True,
        entry_ref=applied.ref,
    )


def _email(row: Registration, participant: Account, correlation_id: uuid.UUID) -> None:
    """FR-CNT-13 "Registration cancelled by Admin" (B-5): queued in the business transaction, only for an
    ACTIVE account (a rolled-back unit queues nothing)."""
    if participant.state == AccountState.ACTIVE:
        queue_email(
            Template.REGISTRATION_CANCELLED,
            account=participant,
            trigger="registration_cancelled",
            correlation_id=correlation_id,
            purpose=row.ref,
        )


def _audit(
    row: Registration,
    *,
    admin: Account,
    participant: Account,
    reason: str,
    previous: str,
    correlation_id: uuid.UUID,
    cause: str,
    reversal: corrections.Reversed | None,
    place_returned: bool,
    source_address: str | None = None,
) -> None:
    audit.record(
        AuditAction.REGISTRATION_CANCELLED,
        actor=admin,
        correlation_id=correlation_id,
        participant=participant,
        target=("registration", row.ref),
        event_ref=row.event.ref,
        reason=reason,
        previous_status=previous,
        new_status=RegistrationState.CANCELLED.value,
        source_address=source_address,
        metadata={
            "registration": row.ref,
            "event_ref": row.event.ref,
            "previous_state": previous,
            "cause": cause,
            "reversed": 0 if reversal is None else reversal.recovered,
            "shortfall": 0 if reversal is None else reversal.shortfall,
            "reversal": "" if reversal is None else reversal.reversal_id,
            "place_returned": place_returned,
        },
    )


def cancel_locked(
    *,
    row: Registration,
    session: engine.Session,
    admin: Account,
    reason: str,
    correlation_id: uuid.UUID,
    cause: str,
    release_place: bool,
    source_address: str | None = None,
) -> Cancelled:
    """FR-REG-36 for one registration. The caller holds G1/G3 (`session`, the Admin as its staff actor), G8
    the event when `release_place`, and G12 the order. Raises `NotCancellable`, `ReversalBlocked` or
    `RewardEntryMissing`; each leaves nothing written when the caller lets it leave the transaction."""
    # The row lock first (a scan or a confirmation holds it while it judges the row), then the read, then the
    # instant: so the state judged, the audit's `previous_state` and `cancelled_at` are all the row's own,
    # and no attendance record can be dated after the cancellation (review F2).
    event_locks.lock_rows(Registration, [row.pk], event_locks.NO_KEY_UPDATE)
    row = Registration.objects.select_related("event").get(pk=row.pk)  # as stored now, after the locks
    after_row_read()
    instant = timezone.now()
    if row.state not in CANCELLABLE:
        raise NotCancellable(ENDED_MESSAGE)
    participant = session.accounts[row.participant_id]
    reversal = None
    if row.base_coins_awarded:
        entry = reward_entry(row)
        if entry is None:
            raise RewardEntryMissing(f"registration {row.ref} has no reward entry")
        try:
            reversal = corrections.reverse_linked(
                session=session,
                target_entry_id=entry.pk,
                authority=corrections.Authority.admin(admin.pk),
                reason=reason,
                request_key=request_key(row.ref),
                correlation_id=correlation_id,
            )
        except corrections.ReversalPending as pending:
            raise ReversalBlocked(pending.request_ref) from pending
    changed = Registration.objects.filter(pk=row.pk, state=row.state).update(
        state=RegistrationState.CANCELLED.value,
        held_reason=None,
        held_at=None,
        cancelled_at=instant,
        cancelled_by_id=admin.pk,
        cancellation_reason=reason,
        qr_invalidated_at=instant if row.qr_token else None,
        updated_at=instant,
    )
    if changed != 1:
        raise RuntimeError(f"registration {row.ref} changed under its row lock")
    place_returned = False
    if release_place and (
        row.capacity_reservation_id is not None
        and CapacityReservation.objects.filter(
            pk=row.capacity_reservation_id, state=ReservationState.CONVERTED.value
        ).exists()
    ):
        capacity.release(event_id=row.event_id)
        place_returned = True
    _audit(
        row,
        admin=admin,
        participant=participant,
        reason=reason,
        previous=row.state,
        correlation_id=correlation_id,
        cause=cause,
        reversal=reversal,
        place_returned=place_returned,
        source_address=source_address,
    )
    _email(row, participant, correlation_id)
    return Cancelled(reversal, place_returned, row.state)


def cancel_paid_after_marker(
    *,
    registration: Registration,
    event: RegisterableEvent,
    payer: Account,
    audit_actor: Any,
    instant: datetime,
    correlation_id: uuid.UUID,
) -> None:
    """4.6b1 handover H-h: a capture landed after its event's cancellation. The child (PENDING_PAYMENT, now
    marked paid) is cancelled with the marker's Admin and reason: no reward, no QR, nothing to reverse, no
    place
    to return (its reservation was released, not converted). The payment stays SUCCESS and nothing is refunded
    (FR-REG-34). The caller (`confirmation.confirm_locked`) holds G1 (including `event.cancelled_by_id` when
    already cancelled at acquire), G8 and the order."""
    if event.cancelled_at is None or event.cancelled_by_id is None or event.cancel_reason is None:
        raise RuntimeError("cancel_paid_after_marker needs a cancelled event.")
    changed = Registration.objects.filter(
        pk=registration.pk, state=RegistrationState.PENDING_PAYMENT.value
    ).update(
        state=RegistrationState.CANCELLED.value,
        cancelled_at=instant,
        cancelled_by_id=event.cancelled_by_id,
        cancellation_reason=event.cancel_reason,
        updated_at=instant,
    )
    if changed != 1:
        raise RuntimeError(f"registration {registration.ref} was not PENDING_PAYMENT under its order lock")
    audit.record(
        AuditAction.REGISTRATION_CANCELLED,
        actor=audit_actor,
        correlation_id=correlation_id,
        participant=payer,
        target=("registration", registration.ref),
        event_ref=event.ref,
        reason=event.cancel_reason,
        previous_status=RegistrationState.PENDING_PAYMENT.value,
        new_status=RegistrationState.CANCELLED.value,
        metadata={
            "registration": registration.ref,
            "event_ref": event.ref,
            "previous_state": RegistrationState.PENDING_PAYMENT.value,
            "cause": CAUSE_EVENT,
            "reversed": 0,
            "shortfall": 0,
            "reversal": "",
            "place_returned": False,
        },
    )
    _email(registration, payer, correlation_id)


def cancel_unpaid_of_cancelled_event(
    *,
    registration: Registration,
    event: RegisterableEvent,
    payer: Account,
    admin: Account,
    instant: datetime,
    correlation_id: uuid.UUID,
) -> None:
    """RL-5: the cascade closes an open order. The cancelled event's own child (PENDING_PAYMENT, never paid)
    becomes CANCELLED, with the marker's Admin and reason; nothing to reverse, no QR. The order's other
    reservations and children are ended by `failure.fail_locked` afterwards."""
    changed = Registration.objects.filter(
        pk=registration.pk, state=RegistrationState.PENDING_PAYMENT.value
    ).update(
        state=RegistrationState.CANCELLED.value,
        cancelled_at=instant,
        cancelled_by_id=admin.pk,
        cancellation_reason=event.cancel_reason,
        updated_at=instant,
    )
    if changed != 1:
        raise RuntimeError(f"registration {registration.ref} was not PENDING_PAYMENT under its order lock")
    audit.record(
        AuditAction.REGISTRATION_CANCELLED,
        actor=admin,
        correlation_id=correlation_id,
        participant=payer,
        target=("registration", registration.ref),
        event_ref=event.ref,
        reason=event.cancel_reason or "The event was cancelled.",
        previous_status=RegistrationState.PENDING_PAYMENT.value,
        new_status=RegistrationState.CANCELLED.value,
        metadata={
            "registration": registration.ref,
            "event_ref": event.ref,
            "previous_state": RegistrationState.PENDING_PAYMENT.value,
            "cause": CAUSE_EVENT,
            "reversed": 0,
            "shortfall": 0,
            "reversal": "",
            "place_returned": False,
        },
    )
    _email(registration, payer, correlation_id)


# --- The direct Admin cancellation (RL-9) -------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    registration: Registration
    replayed: bool
    reversal: corrections.Reversed | None
    place_returned: bool


def _parse(data: Any) -> tuple[str, bool]:
    if not isinstance(data, dict):
        raise validation.invalid({}, "The request body must be a JSON object.")
    validation.reject_unknown(data, frozenset({"reason", "scope"}))
    problems = validation.Problems()
    reason = None
    if "reason" not in data:
        problems.add("reason", "This field is required.")
    else:
        reason = problems.run(validation.text, "reason", data["reason"], max_length=MAX_REASON)
    team = False
    if "scope" in data:
        if data["scope"] != "TEAM":
            problems.add("scope", 'Must be "TEAM" or absent.')
        team = True
    problems.check()
    assert reason is not None  # noqa: S101  (check() raised otherwise)
    return reason, team


def cancel_registration(
    ref: str,
    data: Any,
    *,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> Outcome:
    """`POST /api/admin/registrations/<RG>/cancel` (FR-REG-35). Idempotent by state: the same reason again
    is a 200 replay, another reason a 409."""
    reason, team = _parse(data)
    pre = Registration.objects.filter(ref=ref).select_related("event", "order", "team").first()
    if pre is None:
        raise validation.not_found(NOT_FOUND)
    if team:
        if pre.team_id is None:
            raise validation.field_error("scope", "Only a team registration supports scope TEAM.", status=409)
        from . import intervention

        out = intervention.cancel_team(
            pre.team.ref,
            {"reason": reason},
            actor=actor,
            correlation_id=correlation_id,
            source_address=source_address,
        )
        row = Registration.objects.select_related("event", "order", "option", "participant", "team").get(
            pk=pre.pk
        )
        return Outcome(row, out.replayed, reversal_of(row), out.place_returned)
    return retry_on_conflict(lambda: _cancel_once(pre, reason, actor, correlation_id, source_address))


def _conflict(message: str) -> ApiError:
    return validation.field_error("registration", message, status=409)


def _cancel_once(
    pre: Registration, reason: str, actor: Account, correlation_id: uuid.UUID, source_address: str | None
) -> Outcome:
    from .event_cancellation import blocked_reason  # the cascade owns the list of blocked units

    with transaction.atomic():
        session = engine.lock(
            participants=[pre.participant_id], actor=engine.Actor.staff(actor.pk, roles={Role.ADMIN})
        )  # G1 + G3: the Admin FOR SHARE (as stored now, 403 if no longer an Admin) and the participant
        admin = session.actor_account
        event = event_locks.lock_event(pre.event_id)  # G8
        locks.lock_order(pre.order_id, skip_locked=False)  # G12
        row = Registration.objects.select_related("event").get(pk=pre.pk)
        if row.state == RegistrationState.CANCELLED.value:
            if row.cancellation_reason == reason:
                return Outcome(row, True, reversal_of(row), False)
            raise _conflict("This registration was already cancelled.")
        order = RegistrationOrder.objects.get(pk=row.order_id)
        if (
            row.state == RegistrationState.PENDING_PAYMENT.value
            or order.state == OrderState.AWAITING_PAYMENT.value
        ):
            raise _conflict(AWAITING_MESSAGE)
        if row.state not in CANCELLABLE:
            raise _conflict(ENDED_MESSAGE)
        if event.state in FINAL_EVENT_STATES:
            raise _conflict(FINAL_MESSAGE)
        if event.participation_mode == ParticipationMode.TEAM and row.team_id is not None:  # RL-9
            size = Registration.objects.filter(team_id=row.team_id, state__in=CANCELLABLE).count()
            raise _conflict(
                f"Team registration belongs to team {row.team.ref} ({size} live members); "
                "pass scope='TEAM' or use team cancellation."
            )
        if event.cancelled_at is not None and blocked_reason(row, event) is None:
            raise _conflict(CASCADE_MESSAGE)
        try:
            done = cancel_locked(
                row=row,
                session=session,
                admin=admin,
                reason=reason,
                correlation_id=correlation_id,
                cause=CAUSE_DIRECT,
                release_place=True,
                source_address=source_address,
            )
        except ReversalBlocked as pending:
            raise _conflict(PENDING_MESSAGE) from pending
        except NotCancellable as refused:
            raise _conflict(refused.message) from refused
        return Outcome(Registration.objects.get(pk=row.pk), False, done.reversal, done.place_returned)
