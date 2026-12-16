"""The registration confirm hook of the challenges app (slice 4.9c, plan sections 4 and 5.2). Insert only: it
runs inside the confirming transaction (a payment's included), so it judges nothing, locks no challenge row
and posts no coin."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from apps.registrations.models import Registration

from .models import ChallengeConditionSignal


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
