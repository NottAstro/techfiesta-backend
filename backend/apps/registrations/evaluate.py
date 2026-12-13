"""One evaluator for the dry run and the submit (plan section 5; CK-8, CK-9, CK-10; FR-REG-5a, FR-CFG-10).

One blocking item per failing event, by precedence: NOT_FOUND (unknown or hidden) -> REGISTRATION_CLOSED ->
DUPLICATE_REGISTRATION -> VALIDATION_FAILED (the option) -> ELIGIBILITY_FAILED -> EVENT_FULL.
4.6c1 (TM-6) inserts ROSTER_LOCKED (B-3) after REGISTRATION_CLOSED, and TEAM_SIZE_INVALID and the member
problems (`judge.py`, FR-REG-5, 5a) between ELIGIBILITY_FAILED and EVENT_FULL, for a TEAM event. A hidden
event
answers exactly like an unknown slug, and a prerequisite message names only visible events (CK-9; 4.2b K-3).

ED-04: a prerequisite selected in the same checkout does not count. `confirmed_event_ids` is read from stored
CONFIRMED or CHECKED_IN registrations only, never from the selection.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from apps.accounts.models import Account
from apps.core.errors import ErrorCode
from apps.events import eligibility, lifecycle
from apps.events.models import EventOption, EventState, ParticipationMode, RegisterableEvent

from . import capacity, judge
from .keys import Resolution
from .models import Registration
from .selection import TeamSpec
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
    team: TeamSpec | None = None  # 4.6c1: the entry's team, as sent


@dataclass(frozen=True)
class Blocking:
    index: int
    slug: str
    code: str
    field: str  # a payload path: `events[i]`, `events[i].option` or `events[i].<constraint field>`
    message: str
    members: tuple[dict[str, Any], ...] = ()  # 4.6c1 (FR-API-20a): every failing member of a team line

    def as_json(self) -> dict[str, Any]:
        body = {"event": self.slug, "code": self.code, "field": self.field, "message": self.message}
        if self.members:
            body["members"] = list(self.members)
        return body


@dataclass(frozen=True)
class Line:
    index: int
    slug: str  # as submitted
    event: RegisterableEvent
    option: EventOption | None
    fee_amount: int
    mode: str
    places_remaining: int | None
    team: TeamSpec | None = None


@dataclass(frozen=True)
class Evaluation:
    blocking: list[Blocking]
    lines: list[Line]  # every resolvable event, in submission order (the dry run totals them all)

    @property
    def total(self) -> int:
        return sum(line.fee_amount for line in self.lines)


def _team_problem(
    item: Resolved, event: RegisterableEvent, payer: Account, members: Mapping[str, Resolution]
) -> Blocking | None:
    """TM-6: the team's size (held slots counted), then every member in turn; the item names the first failing
    member and lists them all (AT-REG-15: "the failing member is identified")."""
    spec = item.team
    if spec is None:  # callers pass only team entries
        raise RuntimeError("A team entry has no team.")
    size = 1 + len(spec.keys)
    if not event.min_team_size <= size <= event.max_team_size:
        return _blocked(
            item, ErrorCode.TEAM_SIZE_INVALID, judge.size_message(event), f"events[{item.index}].team.members"
        )
    failed: list[dict[str, Any]] = []
    seen: set[int] = set()
    for position, key in enumerate(spec.keys):
        resolution = members.get(key.value)
        if resolution is None:  # cannot happen: the caller resolves every key it parsed
            raise RuntimeError("A member key was not resolved.")
        problem = judge.judge(
            resolution, event=event, team_type=payer.participant_type, leader_id=payer.pk, seen_accounts=seen
        )
        if resolution.account is not None and resolution.outcome == judge.Outcome.BOUND:
            seen.add(resolution.account.pk)
        if problem is not None:
            failed.append(
                {
                    "index": position,
                    "code": problem.code.value,
                    "field": f"events[{item.index}].team.members[{position}].key",
                    "message": problem.message,
                }
            )
    if not failed:
        return None
    first = failed[0]
    return Blocking(
        item.index, item.slug, first["code"], first["field"], first["message"], members=tuple(failed)
    )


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
    members: Mapping[str, Resolution] | None = None,
) -> Evaluation:
    """Judge every entry against the events as given (read under the G8 locks for a submit; the dry run's own
    snapshot otherwise). `members` are the resolved member keys of the team entries (by normalised key)."""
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
                item.team,
            )
        )
        problem = _first_problem(
            item, event, payer, instant=instant, confirmed=confirmed, live=live, members=members or {}
        )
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
    members: Mapping[str, Resolution],
) -> Blocking | None:
    if event.cancelled_at is not None:  # 4.6d1 RL-22: judged under the G8 lock of a submit
        return _blocked(item, ErrorCode.REGISTRATION_CLOSED, lifecycle.CANCELLED_MESSAGE)
    if event.state != EventState.REGISTRATION_OPEN or not lifecycle.registration_window_open(event, instant):
        return _blocked(item, ErrorCode.REGISTRATION_CLOSED, f"Registration for {event.title} is not open.")
    if (
        event.participation_mode == ParticipationMode.TEAM
        and event.roster_lock_at is not None
        and instant >= event.roster_lock_at
    ):  # B-3 (i): a paid place that could never confirm is not sold
        return _blocked(item, ErrorCode.ROSTER_LOCKED, f"The roster for {event.title} is locked.")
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
    if event.participation_mode == ParticipationMode.TEAM and item.team is not None:
        problem = _team_problem(item, event, payer, members)
        if problem is not None:
            return problem
    if not capacity.has_room(event, live):
        return _blocked(item, ErrorCode.EVENT_FULL, full_message(event))
    return None
