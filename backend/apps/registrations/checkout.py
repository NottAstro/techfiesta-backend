"""Checkout: the dry run and the submit (plan sections 5, 6; CK-8 to CK-15; FR-REG-1 to 5d, 10, 11, 13).

`submit` runs through one `retry_on_conflict` around one `atomic()` block (idempotent by `Idempotency-Key`,
CK-11). Lock order (plan 6.2): G1 the payer `FOR KEY SHARE`, re-read under it -> the key replay -> G4 the
settings stamp (a plain read) -> G8 the selected events `FOR NO KEY UPDATE`, ascending, then read again in a
new statement (L3) -> the instant -> CK-15 (the payer's own lapsed orders, `SKIP LOCKED`) -> ED-04 (the
payer's confirmed prerequisite registrations `FOR SHARE`) -> evaluation -> G12 the writes. Nothing is stored
when any event is blocked (FR-REG-5a): the transaction rolls back whole.

Checkout writes NO payment (adoption A-H1): the payments app inserts one at initiation. The order carries no
payment column; the response says `"payment": null`.

Services are keyword-only and never take `**` (TD-49 (a)). Only this module and `expiry.py` create or advance
the registration models (an AST guard).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils.crypto import salted_hmac

from apps.accounts import throttles
from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.events.models import EventOption, EventPrerequisite, ParticipationMode, RegisterableEvent
from apps.events.public import resolve_public_slug
from apps.festival.stamp import config_stamp
from apps.ledger import engine

from . import (
    blocked_audit,
    capacity,
    clock,
    confirmation,
    evaluate,
    expiry,
    features,
    keys,
    locks,
    lookup,
    refs,
    teams,
)
from . import selection as payload
from .models import (
    CapacityReservation,
    OrderLineItem,
    OrderStateChange,
    Registration,
    RegistrationOrder,
    TeamMembership,
)
from .types import (
    CONFIRMED_STATES,
    ActorType,
    HistoryCause,
    OrderState,
    RegistrationState,
    ReservationState,
)

CHECKOUT_BLOCKED_MESSAGE = "Some of the events you selected are not available."
NOT_ACTIVE_MESSAGE = "Your account may not register right now."
MAX_ORDER_TOTAL = 1_000_000_000  # paise: the ledger and payments amount bound
TOTAL_TOO_LARGE_MESSAGE = "The total of these events is too large for one order. Register in smaller groups."
KEY_REUSED_MESSAGE = "This Idempotency-Key was already used for a different request."
_ONE_ACTIVE = "registrations_registration_one_active"
_CAPACITY = "events_event_capacity_respected"


@dataclass(frozen=True)
class Outcome:
    order: RegistrationOrder
    replayed: bool


@dataclass(frozen=True)
class DryRun:
    evaluation: evaluate.Evaluation
    checkout_allowed: bool


def after_dry_run_read() -> None:
    """Called inside the dry run's snapshot after its reads. A no-op; a test replaces it to attempt a
    write and
    prove the transaction is READ ONLY (TD-51 (f))."""


# --- Resolution (plain reads, no lock) --------------------------------------------------------------------


def resolve(entries: payload.Selection) -> list[evaluate.Resolved]:
    """Slugs (current or retired, visible events only) and option titles. An unknown or hidden event is
    returned with `event=None`; a repeated event is a 400, and so is a TEAM event while the team checkout
    is off
    (CK-2, review M-3), a TEAM event with no team, and a team on a SOLO event (TM-5)."""
    errors: dict[str, str] = {}
    seen: set[int] = set()
    resolved: list[evaluate.Resolved] = []
    for index, entry in enumerate(entries.entries):
        event = resolve_public_slug(entry.slug)
        option = None
        if event is not None:
            if event.pk in seen:
                errors[f"events[{index}].event"] = "Selected twice."
            seen.add(event.pk)
            if event.participation_mode == ParticipationMode.TEAM:
                if not features.TEAM_CHECKOUT_ENABLED:  # review M-3: CK-2's interim refusal until 4.6d
                    errors[f"events[{index}].event"] = payload.TEAM_MESSAGE
                elif entry.team is None:
                    errors[f"events[{index}].team"] = "Send the team for this event."
            elif entry.team is not None:
                errors[f"events[{index}].team"] = "This event is not a team event."
            option = _option_of(event.pk, entry.option)
        resolved.append(evaluate.Resolved(index, entry.slug, event, option, entry.option, entry.team))
    if errors:
        raise payload.invalid(errors)
    return resolved


def _option_of(event_id: int, title: str | None) -> EventOption | None:
    if title is None:
        return None
    return EventOption.objects.filter(event_id=event_id, is_active=True, title__iexact=title).first()


def request_hash(entries: payload.Selection, resolved: list[evaluate.Resolved]) -> str:
    """SHA-256 of the canonical resolved body (CK-11): events by id (so an alias and the current slug agree),
    options by id, in submission order, with the expected total."""
    body = {
        "events": [
            {
                "event": item.event.pk if item.event is not None else f"slug:{item.slug}",
                "option": (item.option.pk if item.option is not None else None)
                if item.option_text is None or item.option is not None
                else f"title:{item.option_text}",
                **({"team": _team_digest(item.team)} if item.team is not None else {}),
            }
            for item in resolved
        ],
        "expected_total_amount": entries.expected_total,
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _team_digest(team: payload.TeamSpec) -> dict:
    """The team in the request hash: the name, and the member keys through a keyed hash (a SAP ID is personal
    data and low-entropy: it never sits in a column as a bare SHA-256)."""
    joined = ",".join(key.value for key in team.keys)
    return {"name": team.name, "members": salted_hmac("techfiesta.team.request", joined).hexdigest()}


def _all_keys(entries: payload.Selection) -> list[keys.Key]:
    return [key for entry in entries.entries if entry.team is not None for key in entry.team.keys]


# --- The dry run (CK-10) ----------------------------------------------------------------------------------


def validate(*, payer_id: int, entries: payload.Selection) -> DryRun:
    """The same evaluator in one READ ONLY snapshot: no lock, no write, advisory (FR-API-19a). A team's member
    keys are charged to the lookup budget first (TM-9) and judged here: this is the on-entry check of
    FR-TEAM-23 (review H-2: the lookup itself answers only name and state)."""
    lookup.charge_selection(payer_id, entries)
    with read_snapshot():
        payer = _read_payer(payer_id)
        resolved = resolve(entries)
        instant = clock.checkout_instant()
        ids = {item.event.pk for item in resolved if item.event is not None}
        confirmed = evaluate.confirmed_event_ids(payer.pk, _prerequisites_of(ids))
        result = evaluate.evaluate_selection(
            resolved,
            payer,
            instant=instant,
            confirmed=confirmed,
            members=keys.resolve_all(_all_keys(entries)),
        )
        after_dry_run_read()
    return DryRun(result, checkout_allowed=not result.blocking)


def _prerequisites_of(event_ids) -> set[int]:
    return set(
        EventPrerequisite.objects.filter(event_id__in=event_ids).values_list("required_event_id", flat=True)
    )


def _read_payer(payer_id: int) -> Account:
    payer = Account.objects.filter(pk=payer_id).first()
    if (
        payer is None
        or payer.role != Role.PARTICIPANT
        or payer.state != AccountState.ACTIVE
        or payer.security_state != SecurityState.NONE
    ):
        raise ApiError(ErrorCode.ACCOUNT_NOT_ACTIVE, NOT_ACTIVE_MESSAGE, status=403)
    return payer


# --- The submit -------------------------------------------------------------------------------------------


def submit(
    *,
    payer_id: int,
    entries: payload.Selection,
    request_key: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> Outcome:
    """Create the order, one reservation, one registration and one line item per event (FR-REG-4, 4a, 5b).
    A repeated key with the same body gives the same order as it is now (`replayed`); a blocked or refused
    attempt stores nothing and consumes no key (CK-11)."""
    resolved = resolve(entries)
    digest = request_hash(entries, resolved)
    lookup.charge_selection(payer_id, entries)  # TM-9: before any transaction, never refunded
    # ED-05: a per-account submission limit that fails closed (a store fault is a 503). One unit is reserved
    # before the transaction (the store must not be touched inside a retried transaction) and kept only for a
    # created order; a replay, a blocked or a refused attempt gives it back.
    reservation = throttles.AttemptLimiter(throttles.CHECKOUT_SUBMISSIONS_PER_ACCOUNT).reserve(payer_id)
    try:
        outcome = _run_with_restarts(
            payer_id=payer_id,
            resolved=resolved,
            entries=entries,
            request_key=request_key,
            digest=digest,
            correlation_id=correlation_id,
            source_address=source_address,
        )
    except BaseException as refusal:
        reservation.refund()
        if isinstance(refusal, ApiError) and refusal.code == ErrorCode.CHECKOUT_BLOCKED:
            _audit_blocked(
                payer_id, resolved, refusal, correlation_id, source_address
            )  # AN-7, after the rollback
        raise
    if outcome.replayed:
        reservation.refund()
    else:
        reservation.settle()
    return outcome


def _audit_blocked(payer_id: int, resolved, refusal: ApiError, correlation_id, source_address) -> None:
    """4.14a1 AN-7: the events and codes that blocked this checkout, as one de-duplicated audit row written
    after the rollback. Never raises (`blocked_audit.record_blocked` swallows its own faults)."""
    blocking = refusal.extra.get("blocking", [])
    refs = {item.slug: item.event.ref for item in resolved if item.event is not None}
    blocked_audit.record_blocked(
        payer_id=payer_id,
        events=[refs[b["event"]] for b in blocking if b.get("event") in refs],
        codes=[b["code"] for b in blocking if b.get("code")],
        correlation_id=correlation_id,
        source_address=source_address,
    )


def _run_with_restarts(*, entries, **rest) -> Outcome:
    """R-g: the member resolutions come from a plain read and are verified again under the locks; a change
    (a sign-up, an activation, a SAP ID change) restarts from the plain read, at most three times."""
    for _ in range(3):
        resolutions = keys.resolve_all(_all_keys(entries))
        try:
            return retry_on_conflict(
                lambda resolutions=resolutions: _run(entries=entries, resolutions=resolutions, **rest)
            )
        except locks.StaleLockSet:
            continue
    raise ApiError(ErrorCode.SERVER_ERROR, "This is taking longer than expected. Try again.", status=503)


def _find_by_key(payer_id: int, request_key: str) -> RegistrationOrder | None:
    """The pre-check (an optimisation): `registrations_order_request_key` is the guarantee, and the race tests
    replace this function to prove it."""
    return RegistrationOrder.objects.filter(payer_id=payer_id, request_key=request_key).first()


def _read_by_key(payer_id: int, request_key: str) -> RegistrationOrder | None:
    """The same read after a unique violation, which the tests never bypass."""
    return RegistrationOrder.objects.filter(payer_id=payer_id, request_key=request_key).first()


def _replay(order: RegistrationOrder, digest: str) -> Outcome:
    if order.request_hash != digest:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            KEY_REUSED_MESSAGE,
            status=409,
            errors={"idempotency_key": KEY_REUSED_MESSAGE},
        )
    return Outcome(order, replayed=True)


def _run(
    *,
    payer_id: int,
    resolved: list[evaluate.Resolved],
    entries: payload.Selection,
    request_key: str,
    digest: str,
    correlation_id: uuid.UUID,
    source_address: str | None,
    resolutions: dict[str, keys.Resolution],
) -> Outcome:
    with transaction.atomic():
        # G1, one ascending pass: the payer, the bound invitees of a team line (and the `PENDING_OTP` account
        # a held slot waits for), and the accepted members of the payer's own unpaid orders (CK-15 may expire
        # them, review M-2).
        wanted = {payer_id}
        wanted.update(r.lock_account_id for r in resolutions.values() if r.lock_account_id is not None)
        wanted.update(
            TeamMembership.objects.filter(
                order__payer_id=payer_id,
                order__state=OrderState.AWAITING_PAYMENT.value,
                state="ACCEPTED",
                account_id__isnull=False,
            ).values_list("account_id", flat=True)
        )
        session = None
        if entries.expected_total == 0:
            # 4.6b CF-13 (FR-PAY-3f): the G1 step IS `ledger.lock()` (G1 + G3) over the same set, because an
            # all-free order is confirmed in this same transaction and its rewards are posted; nothing is
            # locked twice and nothing waits on G3 after G8. A locked total other than 0 is a 409.
            session = engine.lock(participants=sorted(wanted), actor=engine.Actor.system())
            locks.after_payer_locked()
            held = set(wanted)
        else:
            held = locks.lock_accounts(wanted) or set()  # G1
        payer = _read_payer(payer_id)  # as stored now, after the lock (FR-REG-1; AT-REG-01)
        existing = _find_by_key(payer_id, request_key)
        if existing is not None:
            return _replay(existing, digest)
        stamp = config_stamp()  # G4: a plain read
        hold = timedelta(minutes=stamp.values["registration_hold_minutes"])
        event_ids = sorted({item.event.pk for item in resolved if item.event is not None})
        locks.lock_events(event_ids)  # G8
        fresh = {e.pk: e for e in RegisterableEvent.objects.filter(pk__in=event_ids)}  # L3: a new statement
        twin = _find_by_key(payer_id, request_key)  # a double tap that committed while this waited at G8
        if twin is not None:
            return _replay(twin, digest)
        instant = clock.checkout_instant()
        _expire_own_lapsed(payer_id, event_ids, instant, correlation_id, held)  # CK-15
        bound = _rebind(resolved, fresh)
        confirmed = _confirmed_under_lock(payer_id, event_ids)  # ED-04
        current = keys.resolve_all(_all_keys(entries))  # R-g: again, in new statements under the locks
        if {k: r.signature() for k, r in current.items()} != {
            k: r.signature() for k, r in resolutions.items()
        }:
            raise locks.StaleLockSet
        evaluation = evaluate.evaluate_selection(
            bound, payer, instant=instant, confirmed=confirmed, members=current
        )
        if evaluation.blocking:
            raise _blocked(evaluation.blocking)
        total = evaluation.total
        if total > MAX_ORDER_TOTAL:  # review L-7: no payment can be initiated for an unpayable total
            raise payload.invalid({"events": TOTAL_TOO_LARGE_MESSAGE}, TOTAL_TOO_LARGE_MESSAGE)
        if entries.expected_total is not None and entries.expected_total != total:
            message = f"The total is now {total} paise."
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, message, status=409, errors={"expected_total_amount": message}
            )
        if total == 0 and session is None:  # review L-5: unreachable, the mismatch above is a 409
            raise RuntimeError("A zero total must take the ledger-lock branch (CF-13).")
        outcome = _write(
            payer=payer,
            evaluation=evaluation,
            instant=instant,
            hold=hold,
            settings_version=stamp.version,
            request_key=request_key,
            digest=digest,
            total=total,
            correlation_id=correlation_id,
            source_address=source_address,
            members=current,
        )
        if session is not None and not outcome.replayed:  # total 0 == expected 0 (CF-13)
            confirmation.confirm_locked(
                order=outcome.order,
                session=session,
                instant=instant,
                cause=HistoryCause.ZERO_TOTAL,
                history_actor=ActorType.PARTICIPANT,
                audit_actor=payer,
                correlation_id=correlation_id,
                payment_ref=None,
            )
            return Outcome(RegistrationOrder.objects.get(pk=outcome.order.pk), replayed=False)
        return outcome


def _rebind(
    resolved: list[evaluate.Resolved], fresh: dict[int, RegisterableEvent]
) -> list[evaluate.Resolved]:
    """The entries with their events as read under the G8 lock (and their options as stored now)."""
    bound = []
    for item in resolved:
        event = fresh.get(item.event.pk) if item.event is not None else None
        if (
            event is not None
            and event.participation_mode == ParticipationMode.TEAM
            and not features.TEAM_CHECKOUT_ENABLED
        ):
            raise payload.invalid({f"events[{item.index}].event": payload.TEAM_MESSAGE})
        option = _option_of(event.pk, item.option_text) if event is not None else None
        bound.append(evaluate.Resolved(item.index, item.slug, event, option, item.option_text, item.team))
    return bound


def _expire_own_lapsed(
    payer_id: int, event_ids: list[int], instant, correlation_id: uuid.UUID, held: set[int]
) -> None:
    """CK-15: a lapsed order of this payer that holds a selected event is expired now (the job's function,
    `SKIP LOCKED`), so a lapse never blocks a resubmission as a duplicate (FR-REG-13)."""
    order_ids = sorted(
        set(
            OrderLineItem.objects.filter(
                event_id__in=event_ids,
                order__payer_id=payer_id,
                order__state=OrderState.AWAITING_PAYMENT.value,
                order__reservation_expires_at__lte=instant,
            ).values_list("order_id", flat=True)
        )
    )
    for order_id in order_ids:
        expiry.expire_inline(order_id=order_id, correlation_id=correlation_id, held_accounts=held)


def _confirmed_under_lock(payer_id: int, event_ids: list[int]) -> set[int]:
    """ED-04: the payer's confirmed registrations in the prerequisites of the selected events, locked `FOR
    SHARE` (ascending) and then judged in a new statement, so a concurrent cancellation either completed
    before this read or waits for this transaction. Only stored registrations count, never the selection."""
    prerequisite_ids = _prerequisites_of(event_ids)
    if not prerequisite_ids:
        return set()
    row_ids = list(
        Registration.objects.filter(
            participant_id=payer_id, event_id__in=prerequisite_ids, state__in=CONFIRMED_STATES
        ).values_list("id", flat=True)
    )
    locks.lock_registrations_share(row_ids)
    return evaluate.confirmed_event_ids(payer_id, prerequisite_ids)


def _blocked(items: list[evaluate.Blocking]) -> ApiError:
    return ApiError(
        ErrorCode.CHECKOUT_BLOCKED,
        CHECKOUT_BLOCKED_MESSAGE,
        status=409,
        errors={item.field: item.message for item in items},
        extra={"blocking": [item.as_json() for item in items]},
    )


# --- The writes (G12) -------------------------------------------------------------------------------------


def _create_order(*, payer, instant, hold, settings_version, request_key, digest, total, correlation_id):
    for attempt in range(refs.MAX_ATTEMPTS):
        try:
            with transaction.atomic():  # a savepoint: a refused insert leaves the transaction usable
                return RegistrationOrder.objects.create(
                    ref=refs.new_order_ref(),
                    payer_id=payer.pk,
                    state=OrderState.AWAITING_PAYMENT.value,
                    total_amount=total,
                    reservation_expires_at=instant + hold,
                    created_at=instant,
                    settings_version_id=settings_version,
                    request_key=request_key,
                    request_hash=digest,
                    correlation_id=correlation_id,
                )
        except IntegrityError as exc:
            name = constraint_name(exc)
            if name == "registrations_order_ref_key" and attempt + 1 < refs.MAX_ATTEMPTS:
                continue
            if name == "registrations_order_request_key":
                existing = _read_by_key(payer.pk, request_key)
                if existing is not None:
                    return existing  # converges on the original; the caller replays it
            raise
    raise AssertionError("unreachable")  # pragma: no cover


def _write(
    *,
    payer,
    evaluation,
    instant,
    hold,
    settings_version,
    request_key,
    digest,
    total,
    correlation_id,
    source_address,
    members,
) -> Outcome:
    order = _create_order(
        payer=payer,
        instant=instant,
        hold=hold,
        settings_version=settings_version,
        request_key=request_key,
        digest=digest,
        total=total,
        correlation_id=correlation_id,
    )
    if order.correlation_id != correlation_id:
        return _replay(order, digest)  # the key constraint caught a concurrent twin (race 3)
    registrations: list[tuple[evaluate.Line, Registration]] = []
    created: dict[int, tuple[object, list[TeamMembership]]] = {}
    for line in evaluation.lines:
        registration, team, slots = _write_event(order, payer, line, instant, members)
        registrations.append((line, registration))
        if team is not None:
            created[registration.pk] = (team, slots)
    for event_id in sorted(line.event.pk for line in evaluation.lines):  # ascending, as the G8 locks
        _recount(event_id, evaluation)
    OrderStateChange.objects.create(
        order_id=order.pk,
        from_state=None,
        to_state=OrderState.AWAITING_PAYMENT.value,
        cause=HistoryCause.SUBMITTED.value,
        actor_type=ActorType.PARTICIPANT.value,
        correlation_id=correlation_id,
        created_at=instant,
    )
    _audit(order, payer, registrations, settings_version, correlation_id, source_address, created, members)
    if created:
        from . import emails

        for _, slots in created.values():
            for slot in slots:
                if slot.account_id is not None:
                    emails.queue_team_invited(
                        Account.objects.filter(pk=slot.account_id).first(),
                        slot,
                        correlation_id=correlation_id,
                    )
    return Outcome(order, replayed=False)


def _write_event(order, payer, line: evaluate.Line, instant, members):
    """The place, the registration and the line item of one event; for a TEAM line also the team, the
    leader's slot and an INVITED slot per member key (bound to an account, or holding the SAP ID).
    Returns (registration, team or None, member slots)."""
    try:
        with transaction.atomic():
            reservation = CapacityReservation.objects.create(
                event_id=line.event.pk,
                order_id=order.pk,
                state=ReservationState.ACTIVE.value,
                places=1,
                expires_at=order.reservation_expires_at,
                created_at=instant,
            )
            team = None
            if line.mode == ParticipationMode.TEAM and line.team is not None:
                team = teams.create_team(
                    order=order, event=line.event, leader=payer, name=line.team.name, instant=instant
                )
            registration = None
            for _ in range(refs.MAX_ATTEMPTS):
                try:
                    with transaction.atomic():
                        registration = Registration.objects.create(
                            ref=refs.new_registration_ref(),
                            event_id=line.event.pk,
                            participant_id=payer.pk,
                            order_id=order.pk,
                            capacity_reservation_id=reservation.pk,
                            option_id=line.option.pk if line.option is not None else None,
                            state=RegistrationState.PENDING_PAYMENT.value,
                            is_paid=False,
                            event_config_version=line.event.config_version,
                            team_id=team.pk if team is not None else None,
                            created_at=instant,
                            updated_at=instant,
                        )
                    break
                except IntegrityError as exc:
                    if constraint_name(exc) != "registrations_registration_ref_key":
                        raise
            if registration is None:  # three ref collisions in a row: not a real world
                raise RuntimeError("A registration reference could not be drawn.")
            OrderLineItem.objects.create(
                order_id=order.pk,
                event_id=line.event.pk,
                registration_id=registration.pk,
                position=line.index,
                fee_amount=line.fee_amount,
                participation_mode=line.mode,
                event_config_version=line.event.config_version,
                team_id=team.pk if team is not None else None,
                created_at=instant,
            )
            slots: list[TeamMembership] = []
            if team is not None:
                teams.insert_leader_slot(
                    team=team, leader_id=payer.pk, registration=registration, instant=instant
                )
                for key in line.team.keys:
                    resolution = members[key.value]
                    bound = resolution.outcome == keys.Outcome.BOUND
                    slots.append(
                        teams.insert_slot(
                            team=team,
                            role="MEMBER",
                            invited_by_id=payer.pk,
                            instant=instant,
                            account_id=resolution.account.pk if bound else None,
                            held_sap_id=None if bound else key.value,
                        )
                    )
            return registration, team, slots
    except IntegrityError as exc:
        if constraint_name(exc) == _ONE_ACTIVE:  # the index is the guarantee; the pre-check is advisory
            raise _blocked_one(
                line, ErrorCode.DUPLICATE_REGISTRATION, evaluate.duplicate_message(line.event)
            ) from exc
        raise


def _blocked_one(line: evaluate.Line, code: ErrorCode, message: str) -> ApiError:
    item = evaluate.Blocking(line.index, line.slug, code.value, f"events[{line.index}]", message)
    return _blocked([item])


def _recount(event_id: int, evaluation) -> None:
    line = next(line for line in evaluation.lines if line.event.pk == event_id)
    try:
        with transaction.atomic():
            capacity.recount(event_id)
    except IntegrityError as exc:
        if constraint_name(exc) == _CAPACITY:  # the CHECK is the guarantee (C 4.3-9)
            raise _blocked_one(line, ErrorCode.EVENT_FULL, evaluate.full_message(line.event)) from exc
        raise


def _audit(
    order, payer, registrations, settings_version, correlation_id, source_address, created, members
) -> None:
    audit.record(
        AuditAction.REGISTRATION_ORDER_CREATED,
        actor=payer,
        correlation_id=correlation_id,
        participant=payer,
        target=("registration_order", order.ref),
        new_status=OrderState.AWAITING_PAYMENT.value,
        source_address=source_address,
        metadata={
            "order": order.ref,
            "total_amount": order.total_amount,
            "events": [line.event.ref for line, _ in registrations],
            "settings_version": settings_version,
        },
    )
    for line, registration in registrations:
        audit.record(
            AuditAction.REGISTRATION_CREATED,
            actor=payer,
            correlation_id=correlation_id,
            participant=payer,
            target=("registration", registration.ref),
            event_ref=line.event.ref,
            new_status=RegistrationState.PENDING_PAYMENT.value,
            source_address=source_address,
            metadata={
                "order": order.ref,
                "fee_amount": line.fee_amount,
                "option": line.option.title if line.option is not None else None,
                "event_config_version": line.event.config_version,
                **(
                    {"team": created[registration.pk][0].ref, "role": "LEADER"}
                    if registration.pk in created
                    else {}
                ),
            },
        )
        if registration.pk in created:
            team, slots = created[registration.pk]
            audit.record(
                AuditAction.REGISTRATION_TEAM_CREATED,
                actor=payer,
                correlation_id=correlation_id,
                participant=payer,
                target=("team", team.ref),
                event_ref=line.event.ref,
                source_address=source_address,
                metadata={
                    "order": order.ref,
                    "registration": registration.ref,
                    "invited": sum(1 for s in slots if s.account_id is not None),
                    "held": sum(1 for s in slots if s.account_id is None),
                },
            )
            for slot, key in zip(slots, line.team.keys, strict=True):
                audit.record(
                    AuditAction.REGISTRATION_TEAM_MEMBER_INVITED,
                    actor=payer,
                    correlation_id=correlation_id,
                    participant=Account.objects.get(pk=slot.account_id)
                    if slot.account_id is not None
                    else None,
                    target=("team_invitation", slot.ref),
                    event_ref=line.event.ref,
                    new_status="INVITED",
                    source_address=source_address,
                    metadata={
                        "team": team.ref,
                        "key_type": key.kind.value,
                        "held": slot.account_id is None,
                    },
                )
