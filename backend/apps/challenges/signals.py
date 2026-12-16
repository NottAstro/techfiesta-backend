"""The registration confirm hook of the challenges app (slice 4.9c, plan sections 4 and 5.2). Insert only: it
runs inside the confirming transaction (a payment's included), so it judges nothing, locks no challenge row
and posts no coin. `worker.py` judges after the commit."""

from __future__ import annotations

import logging
from collections.abc import Collection
from datetime import datetime

from django.db import transaction

from apps.registrations.models import Registration

from .models import ChallengeConditionSignal, SignalState

logger = logging.getLogger(__name__)


def record_confirmations(registration_ids: Collection[int], *, instant: datetime, cause: str) -> None:
    """One pending signal per registration, the first one kept (`ON CONFLICT DO NOTHING`, never an update: an
    update would lock a signal row inside the payment's transaction). The stored instant is the
    registration's own `confirmed_at`, which a re-confirmation does not move; `instant` is not used."""
    rows = Registration.objects.filter(pk__in=registration_ids, confirmed_at__isnull=False).values_list(
        "pk", "participant_id", "event_id", "confirmed_at"
    )
    ChallengeConditionSignal.objects.bulk_create(
        [
            ChallengeConditionSignal(
                registration_id=pk,
                participant_id=participant_id,
                event_id=event_id,
                registration_confirmed_at=confirmed_at,
                cause=cause,
            )
            for pk, participant_id, event_id, confirmed_at in rows.order_by("pk")
        ],
        ignore_conflicts=True,
    )
    ids = list(registration_ids)
    transaction.on_commit(lambda: _dispatch(ids), robust=True)


def _dispatch(registration_ids: list[int]) -> None:
    from .tasks import process_signal

    pending = ChallengeConditionSignal.objects.filter(
        registration_id__in=registration_ids, state=SignalState.PENDING
    ).values_list("pk", flat=True)
    try:
        for signal_id in pending:
            process_signal.delay(signal_id)
    except Exception:  # noqa: BLE001  (the minute job picks it up)
        logger.warning("Could not queue a challenge condition signal.", exc_info=True)
