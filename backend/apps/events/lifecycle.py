"""The event lifecycle engine (SRS §4.6, FR-CFG-16, FR-CFG-17; plan §5; E-13, E-14, E-18, E-33).

4.3 owns DRAFT -> PUBLISHED -> REGISTRATION_OPEN -> REGISTRATION_CLOSED -> LIVE and the two FR-CFG-16
backward moves (REGISTRATION_OPEN -> PUBLISHED, REGISTRATION_CLOSED -> REGISTRATION_OPEN). Every move needs
a reason (SD-106 (6)). Nothing moves on a timer (SD-103 O-3). The edges from LIVE onward (4.6f RF-3, RF-4:
LIVE -> RESULTS_PENDING, RESULTS_PENDING -> ADMIN_FINALIZED, ADMIN_FINALIZED -> RESULTS_PENDING,
ADMIN_FINALIZED
-> SETTLED, SETTLED -> ADMIN_FINALIZED) are written by `move_locked` only, which `apps.results.service` alone
calls; the public `transition` refuses them and names the endpoint to use. Concurrency is `expected_state`,
checked under the event row lock (a stale value is 409).

Lock order for a transition (E-24, E-32, E-33): the actor `FOR SHARE` (G1), the exhibit `FOR SHARE` (G7, for
a move to PUBLISHED or REGISTRATION_OPEN), the event `FOR NO KEY UPDATE` (G8; with every prerequisite event
`FOR SHARE` in one ascending-pk pass for REGISTRATION_OPEN), the event's gate `FOR NO KEY UPDATE` (G8g) when
providers are registered for the target. Readiness and blockers are read in new statements after the locks.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from django.db import connection, transaction

from apps.accounts.models import Account, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode

from . import blockers, locks, scope, transition_hooks, validation
from .models import (
    EventEligibleCampus,
    EventOption,
    EventPrerequisite,
    EventState,
    ParentExhibit,
    RegisterableEvent,
)

logger = logging.getLogger(__name__)

S = EventState
# Allowed moves in 4.3 (§5.2). The two backward moves are FR-CFG-16.
TRANSITIONS: dict[str, frozenset[str]] = {
    S.DRAFT: frozenset({S.PUBLISHED}),
    S.PUBLISHED: frozenset({S.REGISTRATION_OPEN}),
    S.REGISTRATION_OPEN: frozenset({S.REGISTRATION_CLOSED, S.PUBLISHED}),
    S.REGISTRATION_CLOSED: frozenset({S.REGISTRATION_OPEN, S.LIVE}),
}
# 4.6f RF-4 (FR-CFG-16 "from ADMIN_FINALIZED onward"): the edges from LIVE onward. Each is made by one
# endpoint of `apps.results` through `move_locked`; none is reachable through the generic `transition`.
RESULTS_EDGES: dict[str, frozenset[str]] = {
    S.LIVE: frozenset({S.RESULTS_PENDING}),
    S.RESULTS_PENDING: frozenset({S.ADMIN_FINALIZED}),
    S.ADMIN_FINALIZED: frozenset({S.RESULTS_PENDING, S.SETTLED}),
    S.SETTLED: frozenset({S.ADMIN_FINALIZED}),
}
FORWARD_RESULTS_EDGES = frozenset(
    {(S.LIVE, S.RESULTS_PENDING), (S.RESULTS_PENDING, S.ADMIN_FINALIZED), (S.ADMIN_FINALIZED, S.SETTLED)}
)
ENDPOINT_FOR_EDGE: dict[tuple[str, str], str] = {
    (S.LIVE, S.RESULTS_PENDING): "Submit the event's results to move it to RESULTS_PENDING.",
    (S.RESULTS_PENDING, S.ADMIN_FINALIZED): "Finalise the event's results to move it to ADMIN_FINALIZED.",
    (
        S.ADMIN_FINALIZED,
        S.RESULTS_PENDING,
    ): "Unfinalise the event's results to move it back to RESULTS_PENDING.",
    (S.ADMIN_FINALIZED, S.SETTLED): "Settle the event to move it to SETTLED.",
    (S.SETTLED, S.ADMIN_FINALIZED): "Unsettle the event to move it back to ADMIN_FINALIZED.",
}
FROZEN_STATES = frozenset({S.ADMIN_FINALIZED, S.SETTLED})  # SD-106 (4): every edit frozen
STRUCTURAL_FROZEN_STATES = frozenset({S.RESULTS_PENDING, S.ADMIN_FINALIZED, S.SETTLED})
ARCHIVABLE_STATES = frozenset({S.DRAFT, S.PUBLISHED})
# ED-03 (4.6a1): the states in which an event has opened for registration at least once; its prerequisites
# must then stay publicly visible (announced).
OPEN_OR_LATER_STATES = frozenset(
    {S.REGISTRATION_OPEN, S.REGISTRATION_CLOSED, S.LIVE, S.RESULTS_PENDING, S.ADMIN_FINALIZED, S.SETTLED}
)
LIVE_OR_LATER_STATES = frozenset({S.LIVE, S.RESULTS_PENDING, S.ADMIN_FINALIZED, S.SETTLED})
UNANNOUNCED_PREREQUISITE_MESSAGE = (
    "A prerequisite event is not announced yet. Publish it first, or remove it as a prerequisite."
)
ARCHIVED_MESSAGE = "This event is archived. Restore it first."
FROZEN_MESSAGE = "This event is finalised and can no longer be changed."
CHANGED_MESSAGE = "The event changed while the request was running. Reload it and try again."
CANCELLED_MESSAGE = "This event has been cancelled."  # 4.6d1 RL-22: the terminal marker refuses every edit


def require_editable(event: RegisterableEvent) -> None:
    """Archived events refuse every edit except restore; ADMIN_FINALIZED and later refuse every edit (400)."""
    if event.archived_at is not None:
        raise validation.field_error("event", ARCHIVED_MESSAGE)
    if event.cancelled_at is not None:
        raise validation.field_error("event", CANCELLED_MESSAGE)
    if event.state in FROZEN_STATES:
        raise validation.field_error("event", FROZEN_MESSAGE)


def registration_window_open(event: RegisterableEvent, now: datetime) -> bool:
    """Whether `now` lies inside the registration window: both bounds set, opens <= now < closes. The state
    is not consulted: 4.6a combines this with REGISTRATION_OPEN (FR-CFG-18; no timer moves the state)."""
    opens, closes = event.registration_opens_at, event.registration_closes_at
    return opens is not None and closes is not None and opens <= now < closes


# --- Readiness (§5.3), judged under the locks --------------------------------------------------------------


def _publish_problems(event: RegisterableEvent) -> dict[str, str]:
    problems: dict[str, str] = {}
    if event.parent_exhibit_id is not None:
        archived = ParentExhibit.objects.filter(
            pk=event.parent_exhibit_id, archived_at__isnull=False
        ).exists()
        if archived:
            problems["exhibit_id"] = "The exhibit is archived. Restore it first, or move the event."
    if event.category_id is None:
        problems["category_id"] = "Choose a category before publishing."
    return problems


def _open_problems(event: RegisterableEvent, now: datetime) -> dict[str, str]:
    problems = _publish_problems(event)
    if event.registration_opens_at is None:
        problems["registration_opens_at"] = "Set when registration opens."
    if event.registration_closes_at is None:
        problems["registration_closes_at"] = "Set when registration closes."
    elif event.registration_closes_at <= now:
        problems["registration_closes_at"] = "Registration must close in the future."
    if event.participation_mode == "TEAM" and event.roster_lock_at is None:
        problems["roster_lock_at"] = "Set the roster lock time for a team event (FR-TEAM-40)."
    if event.option_required and not EventOption.objects.filter(event_id=event.pk, is_active=True).exists():
        problems["options"] = "Add at least one active option, or turn off the required choice."
    prerequisites = EventPrerequisite.objects.filter(event_id=event.pk).values_list(
        "required_event_id", flat=True
    )
    prerequisite_ids = list(prerequisites)
    if RegisterableEvent.objects.filter(pk__in=prerequisite_ids, archived_at__isnull=False).exists():
        problems["eligibility.prior_event_ids"] = "A prerequisite event is archived. Remove it or restore it."
    elif RegisterableEvent.objects.filter(pk__in=prerequisite_ids, state=S.DRAFT).exists():
        # ED-03 (SD-120 refinement of 4.6a OQ-1 (a)): nobody can satisfy a prerequisite they cannot see.
        problems["eligibility.prior_event_ids"] = UNANNOUNCED_PREREQUISITE_MESSAGE
    if event.allow_external and EventEligibleCampus.objects.filter(event_id=event.pk).exists():
        problems["eligibility.campus_ids"] = "A campus restriction admits NMIMS students only."
    return problems


def _db_now() -> datetime:
    with connection.cursor() as cursor:
        cursor.execute("SELECT statement_timestamp()")
        return cursor.fetchone()[0]


def _live_problems(event: RegisterableEvent, now: datetime) -> dict[str, str]:
    """4.6d2 RL-26 (4.6e B-4): a TEAM event cannot go LIVE before its roster lock has passed."""
    if event.participation_mode == "TEAM" and (event.roster_lock_at is None or now < event.roster_lock_at):
        return {"to": "The roster lock time has not passed."}
    return {}


def readiness(event: RegisterableEvent, to: str, now: datetime) -> dict[str, str]:
    """The refusals for a forward move into `to`, keyed to the field to fix (empty = ready)."""
    if to == S.PUBLISHED:
        return _publish_problems(event)
    if to == S.REGISTRATION_OPEN:
        return _open_problems(event, now)
    if to == S.LIVE:
        return _live_problems(event, now)
    return {}  # -> REGISTRATION_CLOSED; backward moves need none


# --- The transition ----------------------------------------------------------------------------------------


def _dedicated_endpoint(source: str, target: str) -> ApiError | None:
    """RF-3: an edge from LIVE onward has its own endpoint (results, finalize, unfinalize, settle, unsettle);
    the generic move names it. Any other pair falls through to the ordinary "cannot move" refusal."""
    message = ENDPOINT_FOR_EDGE.get((source, target))
    return None if message is None else validation.field_error("to", message)


def transition(
    event_id: int,
    to: str,
    *,
    expected_state: str,
    actor: Account,
    reason: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> RegisterableEvent:
    problems = validation.Problems()
    if not isinstance(to, str) or to not in EventState.values:
        problems.add("to", "Must be an event state.")
    if not isinstance(expected_state, str) or expected_state not in EventState.values:
        problems.add("expected_state", "Must be an event state.")
    try:
        reason_text = validation.reason(reason, required=True, message="A reason is required for every move.")
    except ApiError as refused:
        problems.add("reason", refused.errors["reason"])
        reason_text = ""
    problems.check()
    pre = RegisterableEvent.objects.filter(pk=event_id).first()
    if pre is None:
        raise validation.not_found("There is no such event.")
    with transaction.atomic():
        stored = scope.lock_actor(actor.pk, roles={Role.ADMIN})  # G1: only an Admin moves an event
        if to in (S.PUBLISHED, S.REGISTRATION_OPEN) and pre.parent_exhibit_id is not None:
            locks.lock_exhibit(pre.parent_exhibit_id, locks.SHARE)  # G7 before G8 (C 4.3-3, E-33)
        prerequisite_ids: list[int] = []
        if to == S.REGISTRATION_OPEN:
            prerequisite_ids = _prerequisite_ids(event_id)
            event = locks.lock_event_and_prerequisites(event_id, prerequisite_ids)
        else:
            event = locks.lock_event(event_id)
        if event is None:
            raise validation.not_found("There is no such event.")
        if event.parent_exhibit_id != pre.parent_exhibit_id or (
            to == S.REGISTRATION_OPEN and _prerequisite_ids(event_id) != prerequisite_ids
        ):
            raise validation.field_error("event", CHANGED_MESSAGE, status=409)  # locked out of order: retry
        if blockers.has_providers(to):
            blockers.lock_gate_for_check(event)  # G8g, after G8
        if event.state != expected_state:
            raise validation.field_error("expected_state", f"The event is now {event.state}.", status=409)
        if event.archived_at is not None:
            raise validation.field_error("event", ARCHIVED_MESSAGE)
        if event.cancelled_at is not None:  # 4.6d1 RL-22: nothing reopens a cancelled event
            raise validation.field_error("event", CANCELLED_MESSAGE)
        source = event.state
        refusal = _dedicated_endpoint(source, to)
        if refusal is not None:
            raise refusal
        if to not in TRANSITIONS.get(source, frozenset()):
            raise validation.field_error("to", f"An event cannot move from {source} to {to}.")
        now = _db_now()
        forward = (
            to in (S.PUBLISHED, S.REGISTRATION_OPEN)
            and source in (S.DRAFT, S.PUBLISHED, S.REGISTRATION_CLOSED)
        ) or (source == S.REGISTRATION_CLOSED and to == S.LIVE)
        if forward:
            not_ready = readiness(event, to, now)
            if not_ready:
                raise validation.invalid(not_ready, "The event is not ready for this move.")
        _refuse_blocked(event, to)
        event.state = to
        fields = ["state", "version", "updated_at"]
        if event.first_published_at is None and to == S.PUBLISHED:
            event.first_published_at = now
            fields.append("first_published_at")
        event.version += 1
        event.save(update_fields=fields)
        audit.record(
            AuditAction.EVENT_STATE_CHANGED,
            actor=stored,
            correlation_id=correlation_id,
            target=("event", str(event.pk)),
            event_ref=event.ref,
            reason=reason_text,
            previous_status=source,
            new_status=to,
            source_address=source_address,
            metadata={"expected_state": expected_state},
        )
    return event


def _prerequisite_ids(event_id: int) -> list[int]:
    return sorted(
        EventPrerequisite.objects.filter(event_id=event_id).values_list("required_event_id", flat=True)
    )


def _refuse_blocked(event: RegisterableEvent, to: str, *, also: tuple[str, ...] = ()) -> None:
    """FR-CFG-17: run the providers registered for `to` (and for each state in `also`). A blocker refuses the
    move, with the structured list beside the catalogue code (`blockers`, `reason` BLOCKED); a provider fault
    fails closed with SERVER_ERROR."""
    found: list[blockers.Blocker] = []
    try:
        for target in (to, *also):
            found.extend(blockers.blockers_for(event, target))
    except blockers.BlockerProviderError as failed:
        raise ApiError(
            ErrorCode.SERVER_ERROR, "The event could not be checked for blockers.", status=500
        ) from failed
    if found:
        summary = " ".join(b.message for b in found)
        refusal = validation.invalid({"blockers": summary}, "Resolve the blockers before this move.")
        refusal.extra = {"reason": "BLOCKED", "blockers": [b.as_json() for b in found]}
        raise refusal


def move_locked(
    event: RegisterableEvent,
    to: str,
    *,
    actor: Account,
    reason: str,
    correlation_id: uuid.UUID,
    cause: str,
    source_address: str | None = None,
) -> RegisterableEvent:
    """The one writer of an event's state on the edges from LIVE onward (4.6f RF-3; FR-CFG-16, FR-CFG-17).

    The caller (`apps.results.service`, an AST guard proves it is the only one) is inside its transaction and
    holds, in order, the actor and the coin accounts (G1, G3), the event row `FOR NO KEY UPDATE` (G8) and the
    event's gate `FOR NO KEY UPDATE` (G8g), and passes the event as read after those locks. This checks the
    edge, then on a FORWARD move runs the FR-CFG-17 providers (settling also runs the ADMIN_FINALIZED
    providers, ED-11) and then `transition_hooks.run(event, to)`, once, after the blockers; a BACKWARD move
    runs
    neither. Then it writes `state`, `version`, `updated_at` and the `config.event_state_changed` row with
    `metadata.cause`. `reason` is mandatory on every move (SD-106 (6)); `actor` is the account as stored."""
    if not connection.in_atomic_block:
        raise RuntimeError("move_locked runs inside the caller's transaction.")
    source = event.state
    if to not in RESULTS_EDGES.get(source, frozenset()):
        raise validation.field_error("to", f"An event cannot move from {source} to {to}.")
    forward = (source, to) in FORWARD_RESULTS_EDGES
    text = validation.reason(reason, required=True, message="A reason is required for every move.")
    if forward:
        _refuse_blocked(event, to, also=(S.ADMIN_FINALIZED,) if to == S.SETTLED else ())
        transition_hooks.run(event, to)
    event.state = to
    event.version += 1
    event.save(update_fields=["state", "version", "updated_at"])
    audit.record(
        AuditAction.EVENT_STATE_CHANGED,
        actor=actor,
        correlation_id=correlation_id,
        target=("event", str(event.pk)),
        event_ref=event.ref,
        reason=text,
        previous_status=source,
        new_status=to,
        source_address=source_address,
        metadata={"expected_state": source, "cause": cause},
    )
    return event
