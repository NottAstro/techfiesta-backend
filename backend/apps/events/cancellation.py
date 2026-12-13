"""Event cancellation: the terminal marker, its dry run and its progress read (ED-10; 4.6d plan RL-2, RL-3,
RL-22; SRS §5.8, FR-PRD-7).

An Admin cancels an event for good: the three `cancelled_*` columns are set together, once, and a database
trigger (`events_cancellation_guard`, migration 0004) refuses every later change to them and to `state` and
`archived_at`. The eight lifecycle states are unchanged (ED-10: columns, not a ninth state). Cancelling needs
the reason, the event's own slug typed back (the typed confirmation), and the event's current `version`.
No refund is built anywhere (FR-REG-34; ED-C3).

`events` imports neither `registrations` nor `predictions` (ARCHITECTURE section 4). They plug in from their
own `AppConfig.ready()` through four registries:

* `register_in_transaction(fn)`: `fn(Context) -> Mapping[str, int] | None`, run inside the marker's
  transaction after the marker is stamped (the predictions void: FR-PRD-7);
* `register_counter(fn)`: `fn(event) -> Mapping`, the dry run's counts and the progress read's remainder;
* `register_blocked(fn)`: `fn(event) -> list[dict]`, the cascade units that cannot proceed (4.6d RL-4);
* `register_after_commit(fn)`: `fn(event) -> None`, run after the marker commits (the cascade's kick); a fault
  there is logged, never raised: the marker has committed.

Lock order (4.6d RL-10): G1 the acting Admin `FOR SHARE` -> G8 the event `FOR NO KEY UPDATE` -> G8g the
event's gate `FOR NO KEY UPDATE` (blocks `open_market`'s `FOR SHARE`, so no market opens on a cancelled
event) -> G12 the event's markets, ascending (inside the predictions hook). The dry run holds no lock and
reads one REPEATABLE READ, READ ONLY snapshot, so its counts agree with one another.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.db.snapshot import read_snapshot

from . import blockers, locks, scope, slugs, validation
from .models import (
    CANCELLABLE_STATES,
    MAX_CANCEL_REASON_LENGTH,
    EventPrerequisite,
    EventState,
    RegisterableEvent,
)

logger = logging.getLogger(__name__)

CANCELLED_MESSAGE = "This event has been cancelled."
CONFIRM_MESSAGE = "Type the event's slug to confirm."
CHANGED_MESSAGE = "The event changed since you opened it. Reload it and try again."
ALLOWED_KEYS = frozenset({"reason", "confirm", "expected_version", "dry_run"})
MAX_DEPENDENT_REFS = 50


@dataclass(frozen=True)
class Context:
    """What an in-transaction hook is given: the event (stamped, locked G8 and G8g), the Admin as stored under
    the G1 lock, the reason and the correlation id of the marker's audit row."""

    event: RegisterableEvent
    admin: Account
    reason: str
    correlation_id: uuid.UUID


InTransactionHook = Callable[[Context], "Mapping[str, int] | None"]
CounterHook = Callable[[RegisterableEvent], Mapping[str, Any]]
BlockedHook = Callable[[RegisterableEvent], list[dict[str, str]]]
AfterCommitHook = Callable[[RegisterableEvent], None]

_IN_TRANSACTION: list[InTransactionHook] = []
_COUNTERS: list[CounterHook] = []
_BLOCKED: list[BlockedHook] = []
_AFTER_COMMIT: list[AfterCommitHook] = []


def _add(registry: list, fn) -> None:
    if fn not in registry:
        registry.append(fn)


def register_in_transaction(fn: InTransactionHook) -> InTransactionHook:
    _add(_IN_TRANSACTION, fn)
    return fn


def register_counter(fn: CounterHook) -> CounterHook:
    _add(_COUNTERS, fn)
    return fn


def register_blocked(fn: BlockedHook) -> BlockedHook:
    _add(_BLOCKED, fn)
    return fn


def register_after_commit(fn: AfterCommitHook) -> AfterCommitHook:
    _add(_AFTER_COMMIT, fn)
    return fn


def unregister(fn) -> None:
    """Remove `fn` from whichever registries hold it (tests)."""
    for registry in (_IN_TRANSACTION, _COUNTERS, _BLOCKED, _AFTER_COMMIT):
        if fn in registry:
            registry.remove(fn)


# --- Input (§11: checked before any query; never a 500) ----------------------------------------------------


@dataclass(frozen=True)
class Parsed:
    reason: str | None
    confirm: str | None
    expected_version: int | None
    dry_run: bool


def parse(data: Any) -> Parsed:
    """`{reason, confirm, expected_version, dry_run}`. A real cancellation needs the first three; a dry run
    needs none (the dialog shows the counts before the Admin has typed anything) but a value that is
    present is judged all the same. Unknown keys are 400 `NOT_ACCEPTED`."""
    if not isinstance(data, dict):
        raise validation.invalid({}, "The request body must be a JSON object.")
    validation.reject_unknown(data, ALLOWED_KEYS)
    problems = validation.Problems()
    dry_run = False
    if "dry_run" in data:
        dry_run = bool(problems.run(validation.boolean, "dry_run", data["dry_run"]))
    reason = confirm = expected = None
    if "reason" in data:
        reason = problems.run(validation.text, "reason", data["reason"], max_length=MAX_CANCEL_REASON_LENGTH)
    if "confirm" in data:
        confirm = problems.run(slugs.parse, "confirm", data["confirm"])
    if "expected_version" in data:
        expected = problems.run(
            validation.integer,
            "expected_version",
            data["expected_version"],
            low=1,
            high=validation.MAX_STORABLE,
        )
    if not dry_run:
        for name in ("reason", "confirm", "expected_version"):
            if name not in data:
                problems.add(name, "This field is required.")
    problems.check()
    return Parsed(reason, confirm, expected, dry_run)


# --- Counts (the dry run and the progress read) ------------------------------------------------------------


def _blank_counts() -> dict[str, Any]:
    return {
        "registrations": {"PENDING_TEAM_CONFIRMATION": 0, "CONFIRMED": 0, "CHECKED_IN": 0},
        "participants": 0,
        "teams": 0,
        "open_orders": 0,
        "coins_to_reverse": 0,
        "expected_shortfall_participants": 0,
        "markets": {"open": 0, "closed": 0, "active_stakes": 0},
        "dependent_events": [],
    }


def gather_counts(event: RegisterableEvent) -> dict[str, Any]:
    """The counts of what cancelling `event` affects: the registered providers' keys over a zeroed body,
    plus the events that list this one as a prerequisite (no automatic action is taken on them: FR-SEC-3
    spirit)."""
    counts = _blank_counts()
    for provider in list(_COUNTERS):
        counts.update(provider(event))
    dependents = (
        EventPrerequisite.objects.filter(required_event_id=event.pk, event__archived_at__isnull=True)
        .order_by("event__ref")
        .values_list("event__ref", flat=True)
    )
    counts["dependent_events"] = list(dependents[:MAX_DEPENDENT_REFS])
    return counts


def _live_registrations(counts: Mapping[str, Any]) -> int:
    return sum(int(n) for n in counts["registrations"].values())


def progress(event: RegisterableEvent) -> dict[str, Any] | None:
    """The cancellation as the progress read shows it (None while the event is not cancelled): who
    cancelled it and why, what remains for the cascade, and the units that cannot proceed."""
    if event.cancelled_at is None:
        return None
    counts = gather_counts(event)
    blocked: list[dict[str, str]] = []
    for provider in list(_BLOCKED):
        blocked.extend(provider(event))
    admin_name = Account.objects.filter(pk=event.cancelled_by_id).values_list("full_name", flat=True).first()
    return {
        "cancelled_at": timezone.localtime(event.cancelled_at).isoformat(),
        "cancelled_by": admin_name or "",
        "reason": event.cancel_reason,
        "completed_at": None
        if event.cancellation_completed_at is None
        else timezone.localtime(event.cancellation_completed_at).isoformat(),
        "remaining": {
            "open_orders": counts["open_orders"],
            "registrations": _live_registrations(counts),
            "teams": counts["teams"],
        },
        "blocked": blocked[: blockers.MAX_REFS],
        "markets_voided": counts["markets"].get("voided", 0),
    }


# --- The service -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    """`dry_run`: the counts, nothing written. Otherwise the event as stored, and whether the request found
    the same cancellation already done (`replayed`)."""

    event: RegisterableEvent
    dry_run: bool = False
    replayed: bool = False
    counts: dict[str, Any] | None = None


def _refuse_state(event: RegisterableEvent) -> None:
    if event.archived_at is not None:
        raise validation.field_error(
            "event", "This event is archived. Restore it first, or leave it archived.", status=409
        )
    if event.state == EventState.DRAFT:
        raise validation.field_error(
            "event", "A draft event is archived, not cancelled. Archive it instead.", status=409
        )
    if event.state not in CANCELLABLE_STATES:
        raise validation.field_error(
            "event",
            f"An event that is {event.state} has results and cannot be cancelled.",
            status=409,
        )


def _judge(event: RegisterableEvent, parsed: Parsed) -> bool:
    """The refusals shared by the dry run and the real run, in one order. True when the event is already
    cancelled with the same reason (a replay); the caller decides what a replay means."""
    if parsed.confirm is not None and parsed.confirm != event.slug:
        raise validation.field_error("confirm", CONFIRM_MESSAGE)
    if event.cancelled_at is not None:
        if parsed.reason is not None and parsed.reason == event.cancel_reason:
            return True
        raise validation.field_error("event", "This event was already cancelled.", status=409)
    if parsed.expected_version is not None and parsed.expected_version != event.version:
        raise validation.field_error("event", f"{CHANGED_MESSAGE} (version {event.version}).", status=409)
    _refuse_state(event)
    return False


def cancel_event(
    event_id: int,
    data: Any,
    *,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> Outcome:
    """The dry run (`dry_run: true`: the counts, no lock, no write, no audit) or the marker (RL-3)."""
    parsed = parse(data)
    if not RegisterableEvent.objects.filter(pk=event_id).exists():
        raise validation.not_found("There is no such event.")
    if parsed.dry_run:
        current_actor(actor.pk, roles={Role.ADMIN})
        with read_snapshot():
            event = RegisterableEvent.objects.filter(pk=event_id).first()
            if event is None:
                raise validation.not_found("There is no such event.")
            _judge(event, parsed)
            return Outcome(event, dry_run=True, counts=gather_counts(event))
    return retry_on_conflict(lambda: _mark(event_id, parsed, actor, correlation_id, source_address))


def _mark(
    event_id: int, parsed: Parsed, actor: Account, correlation_id: uuid.UUID, source_address: str | None
) -> Outcome:
    assert parsed.reason is not None and parsed.expected_version is not None  # noqa: S101  (parse guarantees)
    with transaction.atomic():
        admin = scope.lock_actor(actor.pk, roles={Role.ADMIN})  # G1
        event = locks.lock_event(event_id)  # G8, read after the lock
        if event is None:
            raise validation.not_found("There is no such event.")
        blockers.lock_gate_for_check(event)  # G8g, after G8: no market can open from here to commit
        if _judge(event, parsed):
            return Outcome(event, replayed=True)
        counts = gather_counts(event)
        previous = event.state
        event.cancelled_at = timezone.now()
        event.cancelled_by = admin
        event.cancel_reason = parsed.reason
        event.version += 1
        event.save(update_fields=["cancelled_at", "cancelled_by", "cancel_reason", "version", "updated_at"])
        context = Context(event, admin, parsed.reason, correlation_id)
        results: dict[str, int] = {}
        for hook in list(_IN_TRANSACTION):
            for name, value in (hook(context) or {}).items():
                results[name] = results.get(name, 0) + int(value)
        audit.record(
            AuditAction.EVENT_CANCELLED,
            actor=admin,
            correlation_id=correlation_id,
            target=("event", str(event.pk)),
            event_ref=event.ref,
            reason=parsed.reason,
            previous_status=previous,
            new_status=previous,
            source_address=source_address,
            metadata={
                "expected_version": parsed.expected_version,
                "markets_voided": results.get("markets_voided", 0),
                "counts": counts,
            },
        )
        transaction.on_commit(lambda: _after_commit(event_id))
    return Outcome(event)


def _after_commit(event_id: int) -> None:
    """The cascade's kick. The marker has committed: nothing here may undo it, so a fault is logged only."""
    event = RegisterableEvent.objects.filter(pk=event_id).first()
    if event is None:
        return
    for hook in list(_AFTER_COMMIT):
        try:
            hook(event)
        except Exception:  # noqa: BLE001  (the marker is durable; the 60 s beat is the fallback)
            logger.error("An event-cancellation after-commit hook failed", exc_info=True)
