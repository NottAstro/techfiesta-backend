"""What the events module calls into registrations (4.6d plan RL-1, RL-3).

Registered from `RegistrationsConfig.ready()`; `events` never imports this app (ARCHITECTURE section 4).

STATUS (slice 4.6d1 CP-1): only the event-cancellation counter is here. The cascade, `cancel_locked`, the
RESULTS_PENDING hook and the FR-CFG-17 provider need 4.6b1 (`confirmed_at`, `base_coins_awarded`,
`capacity.convert`, `failure.fail_locked`) and follow at CP-2 and CP-3. Until then no registration carries a
reward, so `coins_to_reverse` and `expected_shortfall_participants` stay at their zero defaults.
"""

from __future__ import annotations

from django.db.models import Count

from apps.events.models import RegisterableEvent

from .models import OrderLineItem, Registration
from .types import OrderState, RegistrationState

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
    return {
        "registrations": by_state,
        "participants": live.values("participant_id").distinct().count(),
        "open_orders": open_orders,
    }
