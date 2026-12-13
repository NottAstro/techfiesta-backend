"""The seams to branches that are not merged yet (slice 4.6f built before 4.6c1 and 4.6d1).

Each function names the branch it waits for and what changes when that branch lands. NOTHING here is a second
implementation of what the other slice owns; it only finds the other slice's code when it exists.

* `reverse_linked` (4.6d1 CP-1, `ledger.corrections.reverse_linked`, RF-9): the one business-reversal
function.
  Until it exists an unfinalisation that has an award to reverse is refused with `SeamUnavailable`
  (409 `reason` `REVERSAL_UNAVAILABLE`), and nothing is written. When 4.6d1 is merged `available()` is true
  and
  the seam is a plain call; delete this paragraph and the `SeamUnavailable` branch then.
* `event_cancelled` (4.6d1 CP-1, `events.cancelled_at`, ED-10): read when the model has the column; the
drift test
  `tests/results/test_cancellation_drift.py` fails if the database has it and the model does not (4.6e H1).
  When
  4.6d1 is merged replace the body with `return event.cancelled_at is not None`, delete `column_present`, and
  invert or delete the drift test.
* Team placements (4.6c1, CP-5): a TEAM event's submission is refused "Team results arrive with a later
release."
"""

from __future__ import annotations

from apps.events.models import RegisterableEvent
from apps.ledger import corrections

COLUMN = "cancelled_at"


class SeamUnavailable(Exception):
    """A function another slice owns is not merged into this branch yet."""


def available() -> bool:
    return all(hasattr(corrections, name) for name in ("reverse_linked", "Authority", "ReversalPending"))


def column_present() -> bool:
    return any(f.name == COLUMN for f in RegisterableEvent._meta.get_fields())


def event_cancelled(event: RegisterableEvent) -> bool:
    """Whether `event` (read under its row lock) carries the ED-10 cancellation marker."""
    return column_present() and getattr(event, COLUMN, None) is not None
