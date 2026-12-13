"""What the events module calls into registrations (4.6d plan RL-1, RL-3).

Registered from `RegistrationsConfig.ready()`; `events` never imports this app (ARCHITECTURE section 4).

* `cancellation_counts`: the event-cancellation dry run and progress read (4.6d1 RL-3), including the Base
Coins
  the cancellation will reverse and how many participants may not have enough left (a forecast, FR-REG-37).
* `void_held_at_end` (RL-23 (a), B-3): the `transition_hooks` hook for RESULTS_PENDING. THE ONLY WRITER OF
VOID
  `EVENT_ENDED`. It acts as SYSTEM (the caller may be a Coordinator), posts no coins, and fails closed.
* `pending_team_confirmations` (RL-23 (b)): the FR-CFG-17 provider for ADMIN_FINALIZED;
`held_rows_with_rewards`
  (RL-23 (c)): the RESULTS_PENDING provider.

Nothing calls `transition_hooks.run` yet (4.6f builds the edges), so the hook and the providers are proven
directly, as the 4.10 hook is.
"""

from __future__ import annotations

import uuid

from django.db import connection
from django.db.models import Count, Sum
from django.utils import timezone

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.events.blockers import MAX_REFS, Blocker
from apps.events.models import RegisterableEvent
from apps.ledger.models import Balance

from . import capacity, locks
from .models import CapacityReservation, OrderLineItem, Registration
from .types import OrderState, RegistrationState, ReservationState, VoidReason

LIVE_STATES = (
    RegistrationState.PENDING_TEAM_CONFIRMATION.value,
    RegistrationState.CONFIRMED.value,
    RegistrationState.CHECKED_IN.value,
)


def cancellation_counts(event: RegisterableEvent) -> dict:
    """The registrations an event's cancellation will end (the dry run, the progress read): live
    registrations by state, their distinct participants, and the unpaid orders that contain the event."""
    live = Registration.objects.filter(event_id=event.pk, state__in=LIVE_STATES)
    by_state = {state: 0 for state in LIVE_STATES}
    by_state.update(dict(live.values_list("state").annotate(n=Count("id"))))
    open_orders = (
        OrderLineItem.objects.filter(event_id=event.pk, order__state=OrderState.AWAITING_PAYMENT.value)
        .values("order_id")
        .distinct()
        .count()
    )
    # The Base Coins to reverse, and the participants whose available balance is below their reward (a
    # forecast: it can change before the cascade runs).
    rewarded = live.filter(base_coins_awarded__gt=0)
    coins = rewarded.aggregate(total=Sum("base_coins_awarded"))["total"] or 0
    shortfall = 0
    available = {
        pid: balance - held
        for pid, balance, held in Balance.objects.filter(
            participant_id__in=rewarded.values("participant_id")
        ).values_list("participant_id", "balance", "held")
    }
    for participant_id, reward in (
        rewarded.values("participant_id")
        .annotate(r=Sum("base_coins_awarded"))
        .values_list("participant_id", "r")
    ):
        if available.get(participant_id, 0) < reward:
            shortfall += 1
    return {
        "registrations": by_state,
        "participants": live.values("participant_id").distinct().count(),
        "open_orders": open_orders,
        "coins_to_reverse": coins,
        "expected_shortfall_participants": shortfall,
    }


# --- Held rows at the end of an event (4.6d RL-23, B-3; 4.6c review M-4)
# ---------------------------------------

END_REASON = "The event ended before this registration was confirmed."


def _refs(rows) -> tuple[str, ...]:
    return tuple(rows.order_by("id").values_list("ref", flat=True)[:MAX_REFS])


def pending_team_confirmations(event: RegisterableEvent) -> list[Blocker]:
    """FR-CFG-17 "pending team confirmations" (ADMIN_FINALIZED): any row still PENDING_TEAM_CONFIRMATION."""
    rows = Registration.objects.filter(
        event_id=event.pk, state=RegistrationState.PENDING_TEAM_CONFIRMATION.value
    )
    count = rows.count()
    if not count:
        return []
    return [
        Blocker(
            kind="registrations.pending_confirmations",
            count=count,
            message=f"{count} registration{'s are' if count != 1 else ' is'} still waiting for confirmation. "
            "Cancel each one first.",
            refs=_refs(rows),
        )
    ]


def held_rows_with_rewards(event: RegisterableEvent) -> list[Blocker]:
    """RESULTS_PENDING (RL-23 (c)): a held row that still carries a reward cannot be voided without its
    reversal, so the move is refused with this list (the hook never posts coins)."""
    rows = Registration.objects.filter(
        event_id=event.pk,
        state=RegistrationState.PENDING_TEAM_CONFIRMATION.value,
        base_coins_awarded__gt=0,
    )
    count = rows.count()
    if not count:
        return []
    return [
        Blocker(
            kind="registrations.held_rows_with_rewards",
            count=count,
            message=f"{count} held registration{'s carry' if count != 1 else ' carries'} a Base Coin reward. "
            "Cancel each one first.",
            refs=_refs(rows),
        )
    ]


def void_held_at_end(event: RegisterableEvent) -> None:
    """The `transition_hooks` hook for RESULTS_PENDING: VOID every remaining PENDING_TEAM_CONFIRMATION row of
    the
    event with `EVENT_ENDED`, as SYSTEM. The caller holds the event (G8) and its gate (G8g). A row that holds
    a
    CONVERTED place returns it once. It posts no coins: a row that still carries a reward raises (fail closed,
    no row voided without its reversal). The participants named in the audit rows are taken `KEY SHARE SKIP
    LOCKED` first, then the orders ascending; a busy account raises a retryable 409 `ApiError`."""
    if not connection.in_atomic_block:
        raise RuntimeError("void_held_at_end runs inside the event transition's transaction.")
    rows = list(
        Registration.objects.filter(
            event_id=event.pk, state=RegistrationState.PENDING_TEAM_CONFIRMATION.value
        )
        .order_by("id")
        .select_related("event")
    )
    if not rows:
        return
    if any(row.base_coins_awarded for row in rows):
        raise RuntimeError("A held registration carries an unreversed reward; cancel it first.")
    for participant_id in sorted({row.participant_id for row in rows}):
        if not locks._lock_one(Account._meta.db_table, participant_id, locks.KEY_SHARE, skip_locked=True):
            message = "A participant of a held registration is busy; try the move again."
            raise ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={"event": message})
    for order_id in sorted({row.order_id for row in rows}):
        locks.lock_order(order_id, skip_locked=False)
    instant = timezone.now()
    correlation_id = uuid.uuid4()
    for row in rows:
        row = Registration.objects.get(pk=row.pk)
        if row.state != RegistrationState.PENDING_TEAM_CONFIRMATION.value:
            continue
        if row.base_coins_awarded:  # re-checked under the locks: never void a row without its reversal
            raise RuntimeError("A held registration carries an unreversed reward; cancel it first.")
        changed = Registration.objects.filter(
            pk=row.pk, state=RegistrationState.PENDING_TEAM_CONFIRMATION.value
        ).update(
            state=RegistrationState.VOID.value,
            voided_at=instant,
            void_reason=VoidReason.EVENT_ENDED.value,
            updated_at=instant,
        )
        if changed != 1:
            raise RuntimeError(f"registration {row.ref} changed under its order lock")
        returned = (
            row.capacity_reservation_id is not None
            and CapacityReservation.objects.filter(
                pk=row.capacity_reservation_id, state=ReservationState.CONVERTED.value
            ).exists()
        )
        if returned:
            capacity.release(event_id=event.pk)
        audit.record(
            AuditAction.REGISTRATION_VOIDED,
            actor=audit.SYSTEM,
            correlation_id=correlation_id,
            participant=Account.objects.get(pk=row.participant_id),
            target=("registration", row.ref),
            event_ref=event.ref,
            reason=END_REASON,
            previous_status=RegistrationState.PENDING_TEAM_CONFIRMATION.value,
            new_status=RegistrationState.VOID.value,
            metadata={
                "registration": row.ref,
                "void_reason": VoidReason.EVENT_ENDED.value,
                "place_returned": returned,
            },
        )
