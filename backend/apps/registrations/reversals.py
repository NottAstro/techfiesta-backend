"""The reversal of a removed member's Base Coin reward (4.6c1 CP-3; ED-C19 (c); coordinator decision ED-37).

ED-37: when a leader removes a CONFIRMED member, ONLY that member's reward is reversed (through 4.6d1's
`corrections.reverse_linked`, FR-REG-36 (2)); the remaining members keep their coins, and a re-confirmation
replays the same keyed rewards. `reverse_linked` lives on `wip/4.6d1-cancellation` and needs a requester: a
SYSTEM-requested reversal is handover H-c (a `ledger` migration that makes `requested_by` nullable).
Until both
are on the base this adapter is the one place that knows: `available()` is False, and the roster refuses the
removal of a member who holds coins (a member whose reward was 0 has nothing to reverse and is removed
freely).
When the function arrives, `reverse_reward` is the only line to change.
"""

from __future__ import annotations

import uuid

from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType


def reward_entry(registration) -> LedgerEntry | None:
    """The member's reward entry, if one was posted (its source is the registration's ref)."""
    # A READ of one type (an allowlisted exception to the AST guard, like `verify.py`): this registration's
    # reward, for this participant.
    return (
        LedgerEntry.objects.filter(
            type=EntryType.REGISTRATION_REWARD.value,
            source_type="registration",
            source_id=registration.ref,
            participant_id=registration.participant_id,
        )
        .order_by("id")
        .first()
    )


def available() -> bool:
    """Whether a SYSTEM-authorised linked reversal can be posted on this base."""
    try:
        from apps.ledger import corrections
    except ImportError:  # pragma: no cover
        return False
    return hasattr(corrections, "reverse_linked") and hasattr(corrections, "system_authority")


def reverse_reward(*, session, entry, reason: str, request_key: str, correlation_id: uuid.UUID):
    """Reverse `entry` inside the caller's ledger session (the member and the leader are in it)."""
    from apps.ledger import corrections

    return corrections.reverse_linked(
        session=session,
        target_entry_id=entry.pk,
        authority=corrections.system_authority(),
        reason=reason,
        request_key=request_key,
        correlation_id=correlation_id,
    )
