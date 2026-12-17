"""Assignment (slice 4.9b; SRS §8.5; FR-CHL-11 to 15; ED-14, ED-15, ED-17; plan CL-08, CL-10, CL-15).

The 4.8c approval hook only inserts a `ChallengeTrigger` (in its own savepoint, so it can never undo an
approval). The worker turns a pending trigger into at most one assignment, after the approval and its reward
have committed. Lock order, one transaction per trigger: G1 the participant `FOR KEY SHARE`, then G12 the
trigger `FOR UPDATE SKIP LOCKED` and the pool `FOR SHARE`, then the inserts."""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import datetime, time, timedelta

from django.db import IntegrityError, connection, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, AccountState
from apps.accounts.passwords import participant_of
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import RETRYABLE_SQLSTATES, sqlstate_of
from apps.core.errors import ApiError
from apps.events import eligibility as event_eligibility
from apps.events import lifecycle as event_lifecycle
from apps.events.models import EventState, ParticipationMode, RegisterableEvent
from apps.festival.service import current_settings
from apps.ledger import locks as account_locks
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
from apps.payments import api as payments
from apps.payments.payables import TargetType
from apps.registrations import capacity, features, judge, teams
from apps.registrations.models import Registration, TeamMembership
from apps.registrations.types import (
    CONFIRMED_STATES,
    INACTIVE_REGISTRATION_STATES,
    RegistrationState,
    SlotState,
)
from apps.sidequest import clock
from apps.sidequest.models import Attempt

from . import facts, lifecycle, refs
from .models import (
    ChallengeAssignment,
    ChallengeDefinition,
    ChallengePool,
    ChallengePoolVersion,
    ChallengeTrigger,
    PoolState,
    SkipReason,
    TriggerState,
)

logger = logging.getLogger(__name__)

RETRY = timedelta(minutes=1)
BATCH = 200
MAX_ERRORS = 10  # a trigger that fails this often is given up (retries back off a minute more each time)
# A busy database says nothing about the trigger, so these do not count toward the limit.
TRANSIENT_SQLSTATES = RETRYABLE_SQLSTATES | {"55P03"}
_random = secrets.SystemRandom()
# A LIVE event is still attended; these are not.
FINISHED_STATES = event_lifecycle.LIVE_OR_LATER_STATES - {EventState.LIVE}
# A held registration in one of these still waits to be confirmed.
UNCONFIRMED_STATES = (
    RegistrationState.PENDING_PAYMENT.value,
    RegistrationState.PENDING_TEAM_CONFIRMATION.value,
)


# --- The trigger --------------------------------------------------------------------------------------------


def _insert_trigger(participant_id: int, festival_day: int, attempt_id: int, seq: int = 1) -> int | None:
    """`ON CONFLICT DO NOTHING` on the ED-17 key: concurrent approvals give one row. `created_at` is when
    the approval was seen: the worker judges staleness on it."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO challenges_challengetrigger "
            "(participant_id, festival_day, seq, attempt_id, state, created_at) "
            "VALUES (%s, %s, %s, %s, 'PENDING', %s) ON CONFLICT (participant_id, festival_day, seq) "
            "DO NOTHING RETURNING id",
            [participant_id, festival_day, seq, attempt_id, clock.instant()],
        )
        row = cursor.fetchone()
    return None if row is None else row[0]


def on_attempt_approved(attempt_id: int, *, by_human: bool) -> None:
    """The 4.8c `attempt_approved` hook (IC-3). Only a human approval triggers (FR-CHL-11a, ED-17)."""
    if not by_human:
        return
    participant_id, day, approved_at = Attempt.objects.values_list(
        "participant_id", "festival_day", "reviewed_at"
    ).get(pk=attempt_id)
    live_since = current_settings().challenges_live_since
    if live_since is None or approved_at < live_since:
        return  # ED-C32: not live when it was approved
    trigger_id = _insert_trigger(participant_id, day, attempt_id)
    if trigger_id is not None:
        transaction.on_commit(lambda: _dispatch(trigger_id), robust=True)


def _dispatch(trigger_id: int) -> None:
    from .tasks import process_trigger

    try:
        process_trigger.delay(trigger_id)
    except Exception:  # noqa: BLE001  (the minute sweep picks it up)
        logger.warning("Challenge trigger %s was not dispatched.", trigger_id, exc_info=True)


def reconcile() -> int:
    """A swallowed hook error cannot lose an assignment: a human-approved attempt with no trigger for its
    participant and day gets one (plan §3.4), however long ago it was approved (ED-C28), but never one
    approved before the go-live marker, and none while it is unset (ED-C32)."""
    live_since = current_settings().challenges_live_since
    if live_since is None:
        return 0
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO challenges_challengetrigger "
            "(participant_id, festival_day, seq, attempt_id, state, created_at) "
            "SELECT DISTINCT ON (a.participant_id, a.festival_day) a.participant_id, a.festival_day, 1, "
            "a.id, 'PENDING', %s FROM sidequest_attempt a "
            "WHERE a.state IN ('APPROVED', 'REWARDED') AND a.reviewed_by_id IS NOT NULL "
            "AND a.verification_method <> 'IN_SYSTEM' AND a.reviewed_at >= %s "
            "AND NOT EXISTS (SELECT 1 FROM challenges_challengetrigger t "
            "WHERE t.participant_id = a.participant_id AND t.festival_day = a.festival_day) "
            "ORDER BY a.participant_id, a.festival_day, a.reviewed_at, a.id "
            "ON CONFLICT (participant_id, festival_day, seq) DO NOTHING",
            [clock.instant(), live_since],
        )
        return cursor.rowcount


def offer_next(assignment: ChallengeAssignment) -> None:
    """CL-09, for 4.9c: call in the transaction that marks an assignment REWARDED. With a daily allowance
    above 1 the next challenge of the same day is triggered; rejection, expiry and failure never call this
    (FR-CHL-17)."""
    trigger = assignment.trigger
    if trigger.seq >= current_settings().challenge_daily_allowance:
        return
    trigger_id = _insert_trigger(
        assignment.participant_id, assignment.festival_day, trigger.attempt_id, trigger.seq + 1
    )
    if trigger_id is not None:
        transaction.on_commit(lambda: _dispatch(trigger_id), robust=True)


# --- The worker ---------------------------------------------------------------------------------------------


def _end_of_ist_day(day) -> datetime:
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=clock.IST)


def _pool_wait_ends(trigger: ChallengeTrigger) -> datetime:
    """How long a trigger waits for its day to have an ACTIVE pool (CL-15): to the end of the IST day of the
    approval. This limits the wait for a pool only; a late approval itself never costs the challenge."""
    return _end_of_ist_day(trigger.created_at.astimezone(clock.IST).date())


def _deadlines(terms: dict, now: datetime, festival_end: datetime | None, minimum: timedelta):
    """(acceptance, completion), or None where the clamp to the festival end leaves less than the minimum
    usable window (FR-CHL-11c to 11e). An unclamped window is Admin's own offset and is never refused."""
    acceptance = now + timedelta(minutes=terms["acceptance_offset_minutes"])
    completion = now + timedelta(minutes=terms["completion_offset_minutes"])
    if festival_end is not None:
        if completion > festival_end and festival_end - now < minimum:
            return None
        acceptance, completion = min(acceptance, festival_end), min(completion, festival_end)
    return (acceptance, completion) if acceptance > now else None


def _eligible(account: Account, definitions: dict[str, ChallengeDefinition], snapshot: list[dict]):
    """(definition, terms) the participant may be given: active and approved terms, within the eligibility
    rules, never assigned before (FR-CHL-12), and with no registration already held for the required event
    (CL-07) whose event still runs."""
    if account.state != AccountState.ACTIVE:
        return []
    assigned = set(
        ChallengeAssignment.objects.filter(participant=account).values_list("definition_id", flat=True)
    )
    mine = list(Registration.objects.filter(participant=account).values_list("event_id", "state"))
    confirmed = {event for event, state in mine if state in CONFIRMED_STATES}
    held = {event for event, state in mine if state not in INACTIVE_REGISTRATION_STATES}
    required = [t["required_event_id"] for t in snapshot if t["required_event_id"]]
    gone = set(
        RegisterableEvent.objects.filter(pk__in=required)
        .exclude(archived_at__isnull=True, cancelled_at__isnull=True)
        .values_list("pk", flat=True)
    )
    found = []
    for terms in snapshot:
        definition = definitions.get(terms["ref"])
        if definition is None or not terms["active"] or definition.pk in assigned:
            continue
        event_id = terms["required_event_id"]
        if event_id is not None and (event_id in held or event_id in gone):
            continue
        config = event_eligibility.parse(terms["eligibility_rules"])
        if event_eligibility.evaluate(None, account, confirmed_event_ids=confirmed, config=config):
            continue
        found.append((definition, terms))
    return sorted(found, key=lambda pair: pair[0].pk)


def _last_slot_end(event) -> datetime | None:
    """When the last slot of the event's schedule ends, or None with no schedule. A slot with no end
    ("onwards", FR-CFG-7) lasts to the end of its day."""
    start = current_settings().festival_start_date
    if start is None:
        return None
    ends = []
    for day, ends_at in event.slots.values_list("day_id", "ends_at"):
        date = start + timedelta(days=day - 1)
        ends.append(
            _end_of_ist_day(date) if ends_at is None else datetime.combine(date, ends_at, tzinfo=clock.IST)
        )
    return max(ends, default=None)


def _schedule_over(event, now) -> bool:
    """An event with no schedule is never taken to be over."""
    end = _last_slot_end(event)
    return end is not None and end <= now


def _live_ending(event, now) -> bool:
    """A LIVE event with less than the minimum usable window left of its schedule (B-38; ED-C34)."""
    if event.state != EventState.LIVE:
        return False
    end = _last_slot_end(event)
    return end is not None and end - now < timedelta(minutes=current_settings().challenge_min_window_minutes)


def _over(event, now) -> bool:
    return event.state in FINISHED_STATES or _schedule_over(event, now)


def _invited(event, account: Account, now, acceptance) -> bool:
    """Whether a pending team invitation is still a way into the event: the acceptance's own gates, which
    neither a closed registration window nor a full event stops, with the roster still open until the
    acceptance deadline."""
    if event.roster_lock_at is not None and event.roster_lock_at < acceptance:
        return False
    slots = TeamMembership.objects.filter(
        account=account, event_id=event.pk, state=SlotState.INVITED.value
    ).select_related("team__order")
    for slot in slots:
        team = slot.team
        try:
            teams.require_roster_open(
                event=event,
                order=team.order,
                leader_row=teams.leader_registration(team),
                instant=now,
                check_hold=True,
            )
        except ApiError:
            continue
        if judge.judge_account(account, event=event, team_type=team.participant_type) is None:
            return True
    return False


def _completable(event, account: Account, terms: dict, confirmed: set, now, acceptance) -> bool:
    """Whether the participant can still meet what the challenge asks of its event (FR-CHL-11e, B-38: never
    assign what cannot be completed). A finished event, or one past its schedule, is never drawn; a LIVE one
    is still attended. The event's own eligibility applies, and where a registration is required, a pending
    team invitation or else the checkout's own gates, with registration open until the acceptance deadline.
    An invitation does not serve a payment condition: the leader pays (CL-21)."""
    if _over(event, now) or _live_ending(event, now):
        return False
    if event_eligibility.evaluate(event, account, confirmed_event_ids=confirmed):
        return False
    if not terms["requires_registration"]:
        return True
    if not terms["requires_payment"] and _invited(event, account, now, acceptance):
        return True
    if event.participation_mode == ParticipationMode.TEAM and not features.TEAM_CHECKOUT_ENABLED:
        return False
    return (
        event.state == EventState.REGISTRATION_OPEN
        and event_lifecycle.registration_window_open(event, now)
        and event.registration_closes_at >= acceptance
        and capacity.has_room(event, capacity.live_count(event.pk, now))
    )


def _can_be_confirmed(registration: Registration, event, now) -> bool:
    """A held registration that still waits can no longer be confirmed once the event is over, or, for a team
    row, once the roster is locked."""
    if registration.state not in UNCONFIRMED_STATES:
        return True
    if _over(event, now):
        return False
    return registration.team_id is None or not teams.roster_locked(event, now)


def still_completable(terms: dict, account: Account, now) -> bool:
    """4.9c, at acceptance: whether what the challenge asks of its event can still be done. A registration the
    participant already holds counts while it can be confirmed; without one, there must be a way to register
    now. An event that needs no registration may be LIVE (that is when it is attended), but not over."""
    event_id = terms["required_event_id"]
    if event_id is None:
        return True
    event = RegisterableEvent.objects.filter(pk=event_id).first()
    if event is None or event.cancelled_at is not None or event.archived_at is not None:
        return False
    if _live_ending(event, now):
        return False
    if terms["requires_registration"]:
        held = Registration.objects.filter(participant=account, event_id=event_id).exclude(
            state__in=INACTIVE_REGISTRATION_STATES
        )
        registration = held.select_related("order").first()
        if registration is not None:
            if not _can_be_confirmed(registration, event, now):
                return False
            return not terms["requires_payment"] or _payment_can_count(registration, account)
        return _completable(event, account, terms, _confirmed_events(account), now, now)
    return not _over(event, now)


def _payment_can_count(registration: Registration, account: Account) -> bool:
    """For a registration already held: the participant is, or was, the payer (CL-21), and a payment already
    made was confirmed by a signed webhook (CL-17). An unpaid order of their own can still be paid."""
    order = registration.order
    if order is None or order.payer_id != account.pk or order.total_amount <= 0:
        return False
    paid = payments.succeeded_payment(target_type=TargetType.REGISTRATION_ORDER.value, target_id=order.pk)
    if paid is None:
        return True
    return facts.payment_fact(registration_id=registration.pk, participant_id=account.pk) is not None


def _confirmed_events(account: Account) -> set[int]:
    return set(
        Registration.objects.filter(participant=account, state__in=CONFIRMED_STATES).values_list(
            "event_id", flat=True
        )
    )


def _open_windows(account, eligible, now, festival_end, minimum) -> list[tuple]:
    """(definition, terms, (acceptance, completion)) for the eligible challenges that can be completed."""
    found = []
    for definition, terms in eligible:
        window = _deadlines(terms, now, festival_end, minimum)
        if window is not None:
            found.append((definition, terms, window))
    events = RegisterableEvent.objects.in_bulk(
        [terms["required_event_id"] for _, terms, _ in found if terms["required_event_id"]]
    )
    confirmed = _confirmed_events(account) if events else set()
    return [
        (definition, terms, window)
        for definition, terms, window in found
        if terms["required_event_id"] is None
        or _completable(events[terms["required_event_id"]], account, terms, confirmed, now, window[0])
    ]


def _close_trigger(trigger: ChallengeTrigger, state: str, now: datetime, reason: str = "") -> None:
    trigger.state, trigger.skip_reason, trigger.processed_at = state, reason, now
    trigger.save(update_fields=["state", "skip_reason", "processed_at"])


def _skip(trigger: ChallengeTrigger, account: Account, reason: str, now: datetime) -> str:
    _close_trigger(trigger, TriggerState.SKIPPED, now, reason)
    audit.record(
        AuditAction.CHALLENGE_ASSIGNMENT_SKIPPED,
        actor=audit.SYSTEM,
        correlation_id=uuid.uuid4(),
        participant=participant_of(account),
        target=("challenge_trigger", str(trigger.pk)),
        new_status=TriggerState.SKIPPED,
        metadata={"skip_reason": str(reason), "festival_day": trigger.festival_day},
    )
    return str(reason)


def _active_pool(festival_day: int) -> ChallengePool | None:
    """The day's ACTIVE pool `FOR SHARE`: an edit (FOR NO KEY UPDATE) waits, or is waited for."""
    rows = ChallengePool.objects.raw(
        "SELECT * FROM challenges_challengepool WHERE festival_day = %s AND state = %s FOR SHARE",
        [festival_day, PoolState.ACTIVE.value],
    )
    return next(iter(rows), None)


def process(trigger_id: int) -> str:
    """One trigger, one transaction. Returns ASSIGNED, a skip reason, PENDING (try again) or BUSY."""
    participant_id = (
        ChallengeTrigger.objects.filter(pk=trigger_id, state=TriggerState.PENDING)
        .values_list("participant_id", flat=True)
        .first()
    )  # immutable
    if participant_id is None:
        return "BUSY"
    with transaction.atomic():
        account_locks.lock_accounts({participant_id: account_locks.KEY_SHARE}, skip_locked=False)
        trigger = (
            ChallengeTrigger.objects.select_for_update(skip_locked=True)
            .filter(pk=trigger_id, state=TriggerState.PENDING)
            .first()
        )
        if trigger is None:
            return "BUSY"
        return _assign(trigger, Account.objects.get(pk=participant_id))


def _assign(trigger: ChallengeTrigger, account: Account) -> str:
    pool = _active_pool(trigger.festival_day)
    now = clock.instant()
    settings = current_settings()
    end = settings.festival_end_date
    festival_end = None if end is None else _end_of_ist_day(end)
    # Eligibility is the submission's, not the approval's (ED-C28): no day cutoff. After the festival no
    # window is left (FR-CHL-11e); the trigger keeps the reason and, through its attempt, the record.
    if festival_end is not None and now >= festival_end:
        return _skip(trigger, account, SkipReason.WINDOW_TOO_SHORT, now)
    if pool is None:
        # CL-15: a pool activated late in the day, or edited for a few minutes, loses nobody.
        if now >= _pool_wait_ends(trigger):
            return _skip(trigger, account, SkipReason.NO_ACTIVE_POOL, now)
        trigger.tries += 1
        trigger.next_try_at = now + RETRY
        trigger.save(update_fields=["tries", "next_try_at"])
        return "PENDING"

    given = ChallengeAssignment.objects.filter(participant=account, festival_day=trigger.festival_day)
    if given.count() >= settings.challenge_daily_allowance:
        return _skip(trigger, account, SkipReason.ALLOWANCE_USED, now)
    version = ChallengePoolVersion.objects.get(pool=pool, version=pool.version)
    definitions = {d.ref: d for d in pool.definitions.all()}
    eligible = _eligible(account, definitions, version.snapshot["definitions"])
    if not eligible:
        return _skip(trigger, account, SkipReason.NO_ELIGIBLE_CHALLENGE, now)
    minimum = timedelta(minutes=settings.challenge_min_window_minutes)
    open_now = _open_windows(account, eligible, now, festival_end, minimum)
    if not open_now:
        fits = any(_deadlines(terms, now, festival_end, minimum) is not None for _, terms in eligible)
        reason = SkipReason.NO_ELIGIBLE_CHALLENGE if fits else SkipReason.WINDOW_TOO_SHORT
        return _skip(trigger, account, reason, now)

    definition, terms, (acceptance, completion) = _random.choice(open_now)
    assignment = _create(
        participant=account,
        definition=definition,
        pool_version=version,
        definition_version=terms["version"],
        trigger=trigger,
        festival_day=trigger.festival_day,
        terms_snapshot=terms,
        candidate_ids=[pair[0].pk for pair in open_now],
        assigned_at=now,
        acceptance_deadline=acceptance,
        completion_deadline=completion,
    )
    _close_trigger(trigger, TriggerState.ASSIGNED, now)
    correlation_id = uuid.uuid4()
    assignment.assigned_email = queue_email(
        Template.CHALLENGE_ASSIGNED,
        account=account,
        trigger="challenge_assigned",
        correlation_id=correlation_id,
    )
    assignment.save(update_fields=["assigned_email"])
    lifecycle.record(
        AuditAction.CHALLENGE_ASSIGNED,
        assignment,
        actor=audit.SYSTEM,
        participant=participant_of(account),
        correlation_id=correlation_id,
        pool_ref=pool.ref,
        pool_version=version.version,
        challenge_ref=definition.ref,
        candidates=len(open_now),
        festival_day=trigger.festival_day,
    )
    return "ASSIGNED"


def _create(**values) -> ChallengeAssignment:
    for _ in range(3):
        try:
            with transaction.atomic():
                return ChallengeAssignment.objects.create(ref=refs.draw("CA"), **values)
        except IntegrityError as exc:
            if constraint_name(exc) != "challenges_challengeassignment_ref_key":
                raise
    raise RuntimeError("A challenge reference could not be drawn.")


def process_due(limit: int = BATCH) -> dict[str, int]:
    """The minute sweep: recover lost hooks, then every pending trigger that is due."""
    found = {"reconciled": reconcile()}
    due = list(
        ChallengeTrigger.objects.filter(state=TriggerState.PENDING, next_try_at__lte=clock.instant())
        .order_by("next_try_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    for trigger_id in due:
        try:
            outcome = process(trigger_id)
        except Exception as exc:  # noqa: BLE001  (one bad row must not stop the rest)
            logger.error("Challenge trigger %s failed.", trigger_id, exc_info=True)
            outcome = _failed(trigger_id, exc)
        found[outcome] = found.get(outcome, 0) + 1
    return found


def _failed(trigger_id: int, error: Exception) -> str:
    """After a failed attempt. Whatever happens here, the batch goes on and the row moves back in line."""
    try:
        if sqlstate_of(error) not in TRANSIENT_SQLSTATES:
            return _count_error(trigger_id)
    except Exception:  # noqa: BLE001
        logger.error("Challenge trigger %s: its failure was not recorded.", trigger_id, exc_info=True)
    try:
        ChallengeTrigger.objects.filter(pk=trigger_id, state=TriggerState.PENDING).update(
            next_try_at=clock.instant() + RETRY
        )
    except Exception:  # noqa: BLE001
        logger.error("Challenge trigger %s was not put back.", trigger_id, exc_info=True)
    return "ERROR"


def _count_error(trigger_id: int) -> str:
    """A failed attempt: retry later, or give the trigger up after `MAX_ERRORS` (the error is in the log)."""
    with transaction.atomic():
        trigger = (
            ChallengeTrigger.objects.select_for_update(skip_locked=True)
            .filter(pk=trigger_id, state=TriggerState.PENDING)
            .first()
        )
        if trigger is None:
            return "BUSY"
        now = clock.instant()
        trigger.errors += 1
        trigger.next_try_at = now + RETRY * trigger.errors
        trigger.save(update_fields=["errors", "next_try_at"])
        if trigger.errors < MAX_ERRORS:
            return "ERROR"
        return _skip(trigger, Account.objects.get(pk=trigger.participant_id), SkipReason.ERROR_LIMIT, now)
