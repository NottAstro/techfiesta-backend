"""Payment confirmation: the ONLY writer of order PAID, registration `is_paid`/`paid_at`, CONFIRMED,
PENDING_TEAM_CONFIRMATION (from payment), `confirmed_at`, `qr_token` and `base_coins_awarded`, and the only
caller that posts `REGISTRATION_REWARD` (plan 4.6b CF-2; an AST guard enforces it). Slice 4.6b1a.

`confirm_locked` is called by the payable's `on_success` (S-6, a verified capture or an Admin-applied missed
one) and by the zero-total checkout (CF-13). The caller holds, in order: G1 and G3 (the ledger `session`, from
`engine.lock`), G8 every event of the order (ascending) and G12 the order. Steps (plan section 5.1):

  1. order AWAITING_PAYMENT -> PAID, one history row;      2. reservations ACTIVE -> CONVERTED;
  3. counters (`capacity.convert`, ascending);              4. children `is_paid`/`paid_at`;
  5. each child, in line-item position order (CF-6): an ACTIVE payer's SOLO child -> CONFIRMED with its
     reward (the event's LIVE `base_coin_reward`, read after G8; AT-CFG-05) and QR token; otherwise ->
     PENDING_TEAM_CONFIRMATION, paid, no reward and no token (B-1, SD-115);
  6. audit.

4.6d1 (handover H-h, FR-REG-34): an event cancelled before the capture landed is read under G8. For its
line the
reservation is RELEASED `EVENT_CANCELLED` (not converted, no place), the child is CANCELLED with the marker's
Admin and reason (`cancellation.cancel_paid_after_marker`), no reward, no QR; the payment stays SUCCESS and
nothing is refunded. The order is still PAID and its other lines confirm as usual.

Eligibility, fee, window, capacity are NOT re-judged (FR-REG-7 (6); CK-17). A business condition is never an
exception here: the callers decide `NotApplied` first, so no gateway retry can repeat a failure.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, AccountState
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.events.models import RegisterableEvent
from apps.ledger.engine import Session
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from . import cancellation, capacity, confirm_hooks, qr, readiness, roster_lock, team_end
from .models import (
    CapacityReservation,
    OrderLineItem,
    OrderStateChange,
    Registration,
    RegistrationOrder,
    Team,
)
from .types import (
    ActorType,
    ExpireReason,
    HeldReason,
    HistoryCause,
    OrderState,
    RegistrationState,
    ReleaseReason,
    ReservationState,
)

PURPOSE_NOTE = "registration"
TOKEN_ATTEMPTS = 3


def before_postings() -> None:
    """Between steps 4 and 5. A no-op; race tests replace it to pause a holder."""


def after_confirmed() -> None:
    """After every child is advanced. A no-op; race tests replace it."""


class ConfirmationMisuse(RuntimeError):
    """A caller broke the contract (a state that the callers' checks already exclude): fail closed."""


def _confirm_with_token(registration_id: int, *, instant: datetime, reward: int) -> str:
    """Set CONFIRMED with a fresh token; a collision (23505 on the partial unique index) retries in a
    savepoint."""
    for attempt in range(TOKEN_ATTEMPTS):
        token = qr.new_token()
        try:
            with transaction.atomic():
                Registration.objects.filter(pk=registration_id).update(
                    qr_token=token,
                    state=RegistrationState.CONFIRMED.value,
                    confirmed_at=instant,
                    base_coins_awarded=reward,
                    held_reason=None,
                    held_at=None,
                    updated_at=instant,
                )
            return token
        except IntegrityError as exc:
            # review L-3: only a token collision is retried; any other violation is a real fault
            if constraint_name(exc) != "registrations_registration_qr_key" or attempt == TOKEN_ATTEMPTS - 1:
                raise
    raise AssertionError("unreachable")  # pragma: no cover


def confirm_locked(
    *,
    order: RegistrationOrder,
    session: Session,
    instant: datetime,
    cause: HistoryCause,
    history_actor: ActorType,
    audit_actor: Any,
    correlation_id: uuid.UUID,
    payment_ref: str | None,
    counted_at: datetime | None = None,
) -> dict[str, int]:
    """Advance a locked AWAITING_PAYMENT order. Returns `{"confirmed": n, "held": m, "cancelled": c}`.
    `instant` is when the order counts as paid; `counted_at` (default `instant`) is when live reservations are
    recounted, for a payment received in time and processed after the hold (owner decision 16)."""
    items = list(OrderLineItem.objects.filter(order_id=order.pk).order_by("position"))
    event_ids = sorted(item.event_id for item in items)
    paid = RegistrationOrder.objects.filter(pk=order.pk, state=OrderState.AWAITING_PAYMENT.value).update(
        state=OrderState.PAID.value, paid_at=instant
    )
    if paid != 1:
        raise ConfirmationMisuse("The order is not AWAITING_PAYMENT.")
    OrderStateChange.objects.create(
        order_id=order.pk,
        from_state=OrderState.AWAITING_PAYMENT.value,
        to_state=OrderState.PAID.value,
        cause=cause.value,
        actor_type=history_actor.value,
        correlation_id=correlation_id,
        created_at=instant,
    )
    cancelled_events = set(  # H-h: read under G8, which every caller holds on all of the order's events
        RegisterableEvent.objects.filter(pk__in=event_ids, cancelled_at__isnull=False).values_list(
            "pk", flat=True
        )
    )
    active = CapacityReservation.objects.filter(order_id=order.pk, state=ReservationState.ACTIVE.value)
    released = active.filter(event_id__in=cancelled_events).update(
        state=ReservationState.RELEASED.value,
        resolved_at=instant,
        release_reason=ReleaseReason.EVENT_CANCELLED.value,
    )
    converted = active.exclude(event_id__in=cancelled_events).update(
        state=ReservationState.CONVERTED.value, resolved_at=instant
    )
    if converted + released != len(items):
        raise ConfirmationMisuse("Every line item needs its live reservation.")
    for event_id in event_ids:
        if event_id in cancelled_events:
            capacity.recount(event_id)  # the released reservation no longer counts as reserved
        else:
            capacity.convert(event_id=event_id, instant=counted_at or instant)
    # 4.6c1: a team's accepted members hold their own PENDING_PAYMENT rows on this order (TM-15), paid
    # with it.
    members = (
        Registration.objects.filter(
            order_id=order.pk, team_id__isnull=False, capacity_reservation_id__isnull=True
        )
        .filter(state=RegistrationState.PENDING_PAYMENT.value)
        .count()
    )
    advanced = Registration.objects.filter(
        order_id=order.pk, state=RegistrationState.PENDING_PAYMENT.value
    ).update(is_paid=True, paid_at=instant, updated_at=instant)
    if advanced != len(items) + members:
        raise ConfirmationMisuse("Every child must be PENDING_PAYMENT.")
    before_postings()

    payer = Account.objects.get(pk=order.payer_id)
    confirmed = held = cancelled = 0
    solo_confirmed: list[int] = []  # team rows are announced by `confirm_team_locked`
    events = {event.pk: event for event in RegisterableEvent.objects.filter(pk__in=event_ids)}
    base = {"order": order.ref, "payment": payment_ref}
    for item in items:
        registration = Registration.objects.get(pk=item.registration_id)
        event = events[item.event_id]
        if event.pk in cancelled_events:
            if item.team_id is not None:
                team_rows = list(
                    Registration.objects.filter(
                        order_id=order.pk,
                        team_id=item.team_id,
                        state=RegistrationState.PENDING_PAYMENT.value,
                    ).order_by("id")
                )
                for member_row in team_rows:
                    member_account = session.accounts.get(member_row.participant_id) or Account.objects.get(
                        pk=member_row.participant_id
                    )
                    cancellation.cancel_paid_after_marker(
                        registration=member_row,
                        event=event,
                        payer=member_account,
                        audit_actor=audit_actor,
                        instant=instant,
                        correlation_id=correlation_id,
                    )
                    cancelled += 1
                team = Team.objects.select_related("event").get(pk=item.team_id)
                team_end.end_team(
                    team=team,
                    order=order,
                    reason=ExpireReason.TEAM_CANCELLED,
                    instant=instant,
                    correlation_id=correlation_id,
                    leader=payer,
                )
            else:
                cancellation.cancel_paid_after_marker(
                    registration=registration,
                    event=event,
                    payer=payer,
                    audit_actor=audit_actor,
                    instant=instant,
                    correlation_id=correlation_id,
                )
                cancelled += 1
            continue
        elif item.team_id is not None:  # a TEAM line: readiness decides (TM-12, TM-13)
            got, kept = _team_line(
                item=item,
                order=order,
                event=event,
                session=session,
                instant=instant,
                cause=cause,
                audit_actor=audit_actor,
                correlation_id=correlation_id,
                base=base,
            )
            confirmed += got
            held += kept
            continue
        stored = session.accounts.get(registration.participant_id)
        if stored is not None and stored.state == AccountState.ACTIVE:
            reward = int(event.base_coin_reward)
            ledger_ref = ""
            if reward > 0:
                entry = session.credit(
                    participant=registration.participant_id,
                    type=EntryType.REGISTRATION_REWARD,
                    amount=reward,
                    source=Source("registration", registration.ref),
                    correlation_id=correlation_id,
                )
                ledger_ref = entry.ref
            _confirm_with_token(registration.pk, instant=instant, reward=reward)
            audit.record(
                AuditAction.REGISTRATION_CONFIRMED,
                actor=audit_actor,
                correlation_id=correlation_id,
                participant=payer,
                target=("registration", registration.ref),
                event_ref=event.ref,
                previous_status=RegistrationState.PENDING_PAYMENT.value,
                new_status=RegistrationState.CONFIRMED.value,
                metadata={**base, "base_coins_awarded": reward, "ledger_entry": ledger_ref},
            )
            queue_email(  # the outbox: an EmailLog row in this transaction (a rollback queues nothing)
                Template.REGISTRATION_CONFIRMED,
                account=payer,
                trigger="registration_confirmed",
                correlation_id=correlation_id,
                purpose=registration.ref,
            )
            confirmed += 1
            solo_confirmed.append(registration.pk)
        else:
            Registration.objects.filter(pk=registration.pk).update(
                state=RegistrationState.PENDING_TEAM_CONFIRMATION.value,
                held_reason="ACCOUNT_NOT_ACTIVE",
                held_at=instant,
                updated_at=instant,
            )
            audit.record(
                AuditAction.REGISTRATION_CONFIRMATION_HELD,
                actor=audit_actor,
                correlation_id=correlation_id,
                participant=payer,
                target=("registration", registration.ref),
                event_ref=event.ref,
                previous_status=RegistrationState.PENDING_PAYMENT.value,
                new_status=RegistrationState.PENDING_TEAM_CONFIRMATION.value,
                metadata={**base, "held_reason": "ACCOUNT_NOT_ACTIVE"},
            )
            held += 1
    confirm_hooks.fire(
        solo_confirmed,
        instant=instant,
        cause=confirm_hooks.PAYMENT if order.total_amount > 0 else confirm_hooks.ZERO_TOTAL,
    )
    after_confirmed()
    audit.record(
        AuditAction.REGISTRATION_ORDER_PAID,
        actor=audit_actor,
        correlation_id=correlation_id,
        participant=payer,
        target=("registration_order", order.ref),
        previous_status=OrderState.AWAITING_PAYMENT.value,
        new_status=OrderState.PAID.value,
        metadata={
            **base,
            "cause": cause.value,
            "total_amount": order.total_amount,
            "events": [events[event_id].ref for event_id in event_ids],
            "confirmed": confirmed,
            "held": held,
            "cancelled": cancelled,
        },
    )
    if order.total_amount > 0:  # a free order has no payment to confirm
        queue_email(
            Template.REGISTRATION_PAYMENT_CONFIRMED,
            account=payer,
            trigger="registration_payment_confirmed",
            correlation_id=correlation_id,
            purpose=order.ref,
        )
    return {"confirmed": confirmed, "held": held, "cancelled": cancelled}


# --- Teams (4.6c1 CP-3; TM-12 to TM-14; ED-C19 (c); ED-37) -------------------------------------------------

CONFIRMABLE = (RegistrationState.PENDING_PAYMENT.value, RegistrationState.PENDING_TEAM_CONFIRMATION.value)
LIVE_ROWS = (
    RegistrationState.PENDING_PAYMENT.value,
    RegistrationState.PENDING_TEAM_CONFIRMATION.value,
    RegistrationState.CONFIRMED.value,
    RegistrationState.CHECKED_IN.value,
)


def _team_line(
    *, item, order, event, session, instant, cause, audit_actor, correlation_id, base
) -> tuple[int, int]:
    """One TEAM line of a payment (or zero-total) confirmation: ready -> every team row confirms; otherwise
    every team row waits in PENDING_TEAM_CONFIRMATION with the first reason. Never raises for a business
    condition (the webhook path would repeat it on every gateway retry)."""
    team = Team.objects.get(pk=item.team_id)
    fresh = RegistrationOrder.objects.get(pk=order.pk)
    reason = readiness.evaluate(
        team=team, event=event, order=fresh, instant=instant, session_accounts=session.participants
    )
    if reason == HeldReason.ROSTER_LOCKED:  # owner decision 8 (ED-C20b): complete at lock still confirms
        reason = readiness.evaluate(
            team=team,
            event=event,
            order=fresh,
            instant=instant,
            session_accounts=session.participants,
            bypass_roster_lock=True,
        )
        if reason not in (None, HeldReason.LOCK_SET_STALE):  # incomplete (LOCK_SET_STALE: the lock job does)
            reason = HeldReason.ROSTER_LOCKED
    if reason is None:
        done = confirm_team_locked(
            team=team,
            event=event,
            session=session,
            instant=instant,
            cause=cause.value,
            audit_actor=audit_actor,
            correlation_id=correlation_id,
            base=base,
        )
        return done, 0
    if reason == HeldReason.ROSTER_LOCKED:  # 4.6d2 (B-2 / H-b): incomplete at lock voids immediately
        roster_lock.void_team_locked(
            team=team,
            event=event,
            order=fresh,
            session=session,
            instant=instant,
            held_reason=HeldReason.ROSTER_LOCKED,
            audit_actor=audit_actor,
            correlation_id=correlation_id,
            include_pending_payment=True,
        )
        return 0, 0
    return 0, hold_team_locked(
        team=team,
        event=event,
        reason=reason,
        instant=instant,
        audit_actor=audit_actor,
        correlation_id=correlation_id,
        base=base,
    )


def hold_team_locked(
    *, team, event, reason, instant, audit_actor, correlation_id, base, demote: bool = False
) -> int:
    """Every live row of the team waits with `reason`. A PENDING_PAYMENT row (a first payment) or a CONFIRMED
    one (the demotion of ED-C19 (c): a confirmed team below its minimum) moves to PENDING_TEAM_CONFIRMATION,
    keeping its coins and its QR token (ED-37: the remaining members keep what they were paid); a row that is
    already waiting only gets the new reason. A CONFIRMED row moves only with `demote`. Returns the number of
    rows that moved."""
    moved = 0
    for row in Registration.objects.filter(team_id=team.pk, state__in=LIVE_ROWS).order_by("id"):
        if row.state == RegistrationState.CHECKED_IN.value:
            continue
        if row.state == RegistrationState.CONFIRMED.value and not demote:
            continue  # only the size rule takes a confirmed team back (ED-C19 (c)); nothing else demotes
        if row.state == RegistrationState.PENDING_TEAM_CONFIRMATION.value:
            if row.held_reason != reason.value:
                Registration.objects.filter(pk=row.pk).update(
                    held_reason=reason.value, held_at=instant, updated_at=instant
                )
            continue
        Registration.objects.filter(pk=row.pk).update(
            state=RegistrationState.PENDING_TEAM_CONFIRMATION.value,
            held_reason=reason.value,
            held_at=instant,
            updated_at=instant,
        )
        moved += 1
        audit.record(
            AuditAction.REGISTRATION_CONFIRMATION_HELD,
            actor=audit_actor,
            correlation_id=correlation_id,
            participant=Account.objects.get(pk=row.participant_id),
            target=("registration", row.ref),
            event_ref=event.ref,
            previous_status=row.state,
            new_status=RegistrationState.PENDING_TEAM_CONFIRMATION.value,
            metadata={**base, "team": team.ref, "held_reason": reason.value},
        )
    return moved


def split_pool(pool: int, count: int) -> list[int]:
    """ED-C26: `pool` coins shared equally by `count` members: each gets `floor(pool / count)` and the
    remainder
    `pool mod count` goes one coin each to the FIRST members (the caller passes them in ascending registration
    id, the leader first when its row has the lowest id). The total is exactly `pool`, never more (the retired
    `ceil(R / n)` issued 52 for a reward of 50 over 4 members)."""
    if count <= 0 or pool <= 0:
        return [0] * max(count, 0)
    base, remainder = divmod(pool, count)
    return [base + (1 if index < remainder else 0) for index in range(count)]


def extra_coin_counts(account_ids: list[int]) -> dict[int, int]:
    """ED-C51: how many times each account has already received one of the remainder coins of a team split.
    Read from the confirmation audit rows (`extra_coin` is recorded on each), so no new column is needed."""
    from django.db.models import Count

    rows = (
        AuditLog.objects.filter(
            action=AuditAction.REGISTRATION_CONFIRMED.value,
            participant_id__in=account_ids,
            metadata__extra_coin=True,
        )
        .values("participant_id")
        .annotate(n=Count("id"))
    )
    return {row["participant_id"]: row["n"] for row in rows}


def split_rotating(pool: int, unpaid: list) -> tuple[dict[int, int], set[int]]:
    """ED-C26 with the owner's rotation (ED-C51): the total is exactly `pool`. Every unpaid row gets
    `floor(pool / n)`; the `pool mod n` remainder coins go to the members who have received the fewest
    remainder coins in earlier splits, the lower registration id first on a tie. Returns the amount for
    each row id and the set of row ids that carry a remainder coin. With nobody ahead the result equals
    `split_pool` (13, 13, 12, 12 in ascending id)."""
    count = len(unpaid)
    if count == 0 or pool <= 0:
        return {row.pk: 0 for row in unpaid}, set()
    base, remainder = divmod(pool, count)
    chosen: set[int] = set()
    if remainder:
        seen = extra_coin_counts([row.participant_id for row in unpaid])
        order = sorted(unpaid, key=lambda row: (seen.get(row.participant_id, 0), row.pk))
        chosen = {row.pk for row in order[:remainder]}
    return {row.pk: base + (1 if row.pk in chosen else 0) for row in unpaid}, chosen


def team_net_issued(team) -> int:
    """The coins the team's registrations hold now: every `REGISTRATION_REWARD` posted for one of its
    rows minus
    the linked reversals of those entries (ED-C26's net issuance), read from the ledger itself, so a reversal
    that was clamped to the member's balance (LG-14) leaves its shortfall counted as issued."""
    from apps.ledger.models import LedgerEntry

    refs = list(Registration.objects.filter(team_id=team.pk).values_list("ref", flat=True))
    rewards = list(
        LedgerEntry.objects.filter(
            type=EntryType.REGISTRATION_REWARD.value, source_type="registration", source_id__in=refs
        ).values_list("pk", "amount")
    )
    if not rewards:
        return 0
    issued = sum(amount for _, amount in rewards)
    reversed_back = sum(
        LedgerEntry.objects.filter(
            linked_entry_id__in=[pk for pk, _ in rewards],
            type__in=(EntryType.REVERSAL.value,),  # read-only filter; `type__in` satisfies correction_guards
        ).values_list("abs_effect", flat=True)
    )
    return issued - reversed_back


def confirm_team_locked(
    *, team, event, session, instant, cause: str, audit_actor, correlation_id, base
) -> int:
    """Confirm every waiting row of a READY team in one transaction (FR-REG-7, 16, 17; ED-C26).

    POOL ACCOUNTING (ED-C26). The team's registration reward is capped at the event's LIVE reward `R`:
    `pool = R - net issued` (`team_net_issued`, from the ledger under the order and ledger locks), and
    the pool
    is shared equally by the rows that hold no coins yet (`base_coins_awarded IS NULL`), in ascending id, by
    `split_pool`. So: at first confirmation the pool is `R` and every row is paid (50 over 4 gives 13, 13, 12,
    12); a member who joins a confirmed team receives only what is still unissued (0 while the pool is empty;
    nobody already paid is debited); a member removed with their reward reversed returns exactly that
    amount to
    the pool for a replacement; a row that already holds coins (ED-37: a demoted row, or a repeated request)
    gets nothing more and only returns to CONFIRMED; a lowered `R` never issues (the pool is floored at 0).
    One `REGISTRATION_REWARD` per row, keyed by the row's own ref, with one correlation id (FR-REG-17), so a
    repeat is idempotent. Rows are taken in ascending id, each with its own QR token (a collision retries)."""
    rows = list(Registration.objects.filter(team_id=team.pk, state__in=LIVE_ROWS).order_by("id"))
    waiting = [row for row in rows if row.state in CONFIRMABLE]
    unpaid = [row for row in waiting if row.base_coins_awarded is None]
    reward = int(event.base_coin_reward)
    pool = max(0, reward - team_net_issued(team))
    amounts, extras = split_rotating(pool, unpaid)
    confirmed = 0
    for row in waiting:
        account = session.accounts[row.participant_id]
        ledger_ref = ""
        share = amounts.get(row.pk, row.base_coins_awarded)
        if row.base_coins_awarded is None:
            if share > 0:
                entry = session.credit(
                    participant=row.participant_id,
                    type=EntryType.REGISTRATION_REWARD,
                    amount=share,
                    source=Source("registration", row.ref),
                    correlation_id=correlation_id,
                )
                ledger_ref = entry.ref
            _confirm_with_token(row.pk, instant=instant, reward=share)
        else:
            Registration.objects.filter(pk=row.pk).update(
                state=RegistrationState.CONFIRMED.value, held_reason=None, held_at=None, updated_at=instant
            )
        audit.record(
            AuditAction.REGISTRATION_CONFIRMED,
            actor=audit_actor,
            correlation_id=correlation_id,
            participant=account,
            target=("registration", row.ref),
            event_ref=event.ref,
            previous_status=row.state,
            new_status=RegistrationState.CONFIRMED.value,
            metadata={
                **base,
                "team": team.ref,
                "base_coins_awarded": share,
                "ledger_entry": ledger_ref,
                "extra_coin": row.pk in extras,
            },
        )
        if row.base_coins_awarded is None:  # a re-confirmed row was told once already
            queue_email(
                Template.REGISTRATION_CONFIRMED,
                account=account,
                trigger="registration_confirmed",
                correlation_id=correlation_id,
                purpose=row.ref,
            )
        confirmed += 1
    if confirmed:
        audit.record(
            AuditAction.REGISTRATION_TEAM_CONFIRMED,
            actor=audit_actor,
            correlation_id=correlation_id,
            participant=Account.objects.get(pk=team.leader_id),
            target=("team", team.ref),
            event_ref=event.ref,
            metadata={
                **base,
                "team": team.ref,
                "size": len(rows),
                "pool": pool,
                "issued": sum(amounts.values()),
                "cause": cause,
            },
        )
    confirm_hooks.fire([row.pk for row in waiting], instant=instant, cause=confirm_hooks.TEAM)
    return confirmed


def confirm_held_solo_locked(
    *, registration, event, session, instant, audit_actor, correlation_id, base
) -> bool:
    """The job's solo case (4.6b B-1 handover): a paid SOLO row that waited for an ACTIVE account. The caller
    holds G1/G3 (the session), the event and the order; False when the account is still not active."""
    stored = session.accounts.get(registration.participant_id)
    if stored is None or stored.state != AccountState.ACTIVE:
        return False
    reward = int(event.base_coin_reward)
    ledger_ref = ""
    if reward > 0:
        entry = session.credit(
            participant=registration.participant_id,
            type=EntryType.REGISTRATION_REWARD,
            amount=reward,
            source=Source("registration", registration.ref),
            correlation_id=correlation_id,
        )
        ledger_ref = entry.ref
    _confirm_with_token(registration.pk, instant=instant, reward=reward)
    audit.record(
        AuditAction.REGISTRATION_CONFIRMED,
        actor=audit_actor,
        correlation_id=correlation_id,
        participant=stored,
        target=("registration", registration.ref),
        event_ref=event.ref,
        previous_status=RegistrationState.PENDING_TEAM_CONFIRMATION.value,
        new_status=RegistrationState.CONFIRMED.value,
        metadata={**base, "base_coins_awarded": reward, "ledger_entry": ledger_ref, "cause": "REINSTATEMENT"},
    )
    queue_email(
        Template.REGISTRATION_CONFIRMED,
        account=stored,
        trigger="registration_confirmed",
        correlation_id=correlation_id,
        purpose=registration.ref,
    )
    confirm_hooks.fire([registration.pk], instant=instant, cause=confirm_hooks.REINSTATEMENT)
    return True
