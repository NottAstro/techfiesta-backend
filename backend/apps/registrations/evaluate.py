"""One evaluator for the dry run and the submit (plan section 5; CK-8, CK-9, CK-10; FR-REG-5a, FR-CFG-10).

One blocking item per failing event, by precedence: NOT_FOUND (unknown or hidden) -> REGISTRATION_CLOSED ->
DUPLICATE_REGISTRATION -> VALIDATION_FAILED (the option) -> ELIGIBILITY_FAILED -> EVENT_FULL. A hidden event
answers exactly like an unknown slug, and a prerequisite message names only visible events (CK-9; 4.2b K-3).

ED-04: a prerequisite selected in the same checkout does not count. `confirmed_event_ids` is read from stored
CONFIRMED or CHECKED_IN registrations only, never from the selection.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from apps.accounts.models import Account
from apps.core.errors import ErrorCode
from apps.events import eligibility, lifecycle
from apps.events.models import EventOption, EventState, RegisterableEvent

from . import capacity
from .models import Registration
from .types import INACTIVE_REGISTRATION_STATES

NOT_AVAILABLE = "This event is not available."
UNANNOUNCED = "an event not yet announced"


@dataclass(frozen=True)
class Resolved:
    """One payload entry after resolution: the event (None = unknown or hidden), and the chosen option."""

    index: int
    slug: str  # as submitted
    event: RegisterableEvent | None
    option: EventOption | None
    option_text: str | None  # as submitted


@dataclass(frozen=True)
class Blocking:
    index: int
    slug: str
    code: str
    field: str  # a payload path: `events[i]`, `events[i].option` or `events[i].<constraint field>`
    message: str

    def as_json(self) -> dict[str, Any]:
        return {"event": self.slug, "code": self.code, "field": self.field, "message": self.message}


@dataclass(frozen=True)
class Line:
    index: int
    slug: str  # as submitted
    event: RegisterableEvent
    option: EventOption | None
    fee_amount: int
    mode: str
    places_remaining: int | None


@dataclass(frozen=True)
class Evaluation:
    blocking: list[Blocking]
    lines: list[Line]  # every resolvable event, in submission order (the dry run totals them all)

    @property
    def total(self) -> int:
        return sum(line.fee_amount for line in self.lines)


def has_active_registration(payer_id: int, event_id: int) -> bool:
    """The duplicate pre-check (FR-DATA-2). Replaceable by the race tests;
    `registrations_registration_one_active`
    is the guarantee."""
    return (
        Registration.objects.filter(participant_id=payer_id, event_id=event_id)
        .exclude(state__in=INACTIVE_REGISTRATION_STATES)
        .exists()
    )


def confirmed_event_ids(payer_id: int, event_ids: Collection[int]) -> set[int]:
    """The events among `event_ids` where the payer holds a confirmed registration (plain read)."""
    from .types import CONFIRMED_STATES

    return set(
        Registration.objects.filter(
            participant_id=payer_id, event_id__in=event_ids, state__in=CONFIRMED_STATES
        ).values_list("event_id", flat=True)
    )


def visible_only(missing: Sequence[int]) -> str:
    """CK-9: names the visible prerequisites by title and says "an event not yet announced" for the rest."""
    from apps.events.public import publicly_visible

    titles = list(
        publicly_visible(RegisterableEvent.objects.filter(pk__in=missing))
        .order_by("title")
        .values_list("title", flat=True)
    )
    hidden = len(missing) - len(titles)
    names = [*titles, *([UNANNOUNCED] * min(hidden, 1))]
    return f"Needs a confirmed registration in: {', '.join(names)}."


def duplicate_message(event: RegisterableEvent) -> str:
    return f"You are already registered for {event.title}."


def full_message(event: RegisterableEvent) -> str:
    return f"{event.title} has reached capacity."


def _blocked(item: Resolved, code: ErrorCode, message: str, field: str | None = None) -> Blocking:
    return Blocking(item.index, item.slug, code.value, field or f"events[{item.index}]", message)


def _hidden(event: RegisterableEvent) -> bool:
    return event.archived_at is not None or event.state == EventState.DRAFT


def evaluate_selection(
    resolved: Sequence[Resolved],
    payer: Account,
    *,
    instant: datetime,
    confirmed: Collection[int],
) -> Evaluation:
    """Judge every entry against the events as given (read under the G8 locks for a submit; the dry run's own
    snapshot otherwise)."""
    blocking: list[Blocking] = []
    lines: list[Line] = []
    for item in resolved:
        event = item.event
        if event is None or _hidden(event):
            blocking.append(_blocked(item, ErrorCode.NOT_FOUND, NOT_AVAILABLE))
            continue
        live = capacity.live_count(event.pk, instant)
        lines.append(
            Line(
                item.index,
                item.slug,
                event,
                item.option,
                event.fee_amount,
                event.participation_mode,
                capacity.places_remaining(event, live),
            )
        )
        problem = _first_problem(item, event, payer, instant=instant, confirmed=confirmed, live=live)
        if problem is not None:
            blocking.append(problem)
    return Evaluation(blocking, lines)


def _first_problem(
    item: Resolved,
    event: RegisterableEvent,
    payer: Account,
    *,
    instant: datetime,
    confirmed: Collection[int],
    live: int,
) -> Blocking | None:
    if event.cancelled_at is not None:  # 4.6d1 RL-22: judged under the G8 lock of a submit
        return _blocked(item, ErrorCode.REGISTRATION_CLOSED, lifecycle.CANCELLED_MESSAGE)
    if event.state != EventState.REGISTRATION_OPEN or not lifecycle.registration_window_open(event, instant):
        return _blocked(item, ErrorCode.REGISTRATION_CLOSED, f"Registration for {event.title} is not open.")
    if has_active_registration(payer.pk, event.pk):
        return _blocked(item, ErrorCode.DUPLICATE_REGISTRATION, duplicate_message(event))
    if event.option_required and item.option is None:
        return _blocked(
            item, ErrorCode.VALIDATION_FAILED, "Choose one of the options.", f"events[{item.index}].option"
        )
    if item.option_text is not None and item.option is None:
        return _blocked(
            item, ErrorCode.VALIDATION_FAILED, "That option is not available.", f"events[{item.index}].option"
        )
    failures = eligibility.evaluate(event, payer, confirmed_event_ids=confirmed, describe_prior=visible_only)
    if failures:
        field = f"events[{item.index}].{failures[0].field}"
        return _blocked(item, ErrorCode.ELIGIBILITY_FAILED, " ".join(f.message for f in failures), field)
    if not capacity.has_room(event, live):
        return _blocked(item, ErrorCode.EVENT_FULL, full_message(event))
    return None
