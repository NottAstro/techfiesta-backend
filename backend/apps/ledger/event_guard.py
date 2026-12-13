"""The ED-11 posting guard (4.6f RF-13): after an event is SETTLED, a correction of one of its entries is
refused
unless an Admin first reopens it (unsettle).

The ledger imports nothing from `events` or `registrations`: `apps.results` registers, for each source type
tied
to an event, a resolver `(source_id) -> event id | None` (`sources.register_event_resolver`). A correction
that
names an entry (a reversal request or its approval, an adjustment linked to an entry) calls
`refuse_if_settled`
after G1 and G3 (the session's locks) and before the request row (G12). The event row is then taken `FOR
SHARE`
(G8) and its state read in a new statement, so the check serialises with the event's settle, which holds the
event `FOR NO KEY UPDATE`. With no resolver registered it does nothing.

(4.6d1's `corrections.guard_event_not_settled` is the same rule for `reverse_linked`; the merge should make
that
function delegate here and delete its own copy: `docs/phase-4/4.6f-SLICE-RECORD.md`, hand-over H-3.)
"""

from __future__ import annotations

from django.db import connection

from apps.core.errors import ApiError, ErrorCode

from . import sources
from .errors import LedgerMisuse

SETTLED_MESSAGE = "This event is settled. An Admin must reopen it first."


def after_event_share_locked() -> None:
    """Called once the event row is held `FOR SHARE`. A no-op; the race tests pause a holder here."""


def refuse_if_settled(source_type: str, source_id: str) -> None:
    if not connection.in_atomic_block:
        raise LedgerMisuse("The settled-event guard runs inside the caller's transaction.")
    event_id = sources.resolve_event(source_type, source_id)
    if event_id is None:
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM events_registerableevent WHERE id = %s FOR SHARE", [event_id])
        after_event_share_locked()
        cursor.execute("SELECT state FROM events_registerableevent WHERE id = %s", [event_id])
        row = cursor.fetchone()
    if row is not None and row[0] == "SETTLED":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            SETTLED_MESSAGE,
            status=409,
            errors={"event": SETTLED_MESSAGE},
            extra={"reason": "EVENT_SETTLED"},
        )
