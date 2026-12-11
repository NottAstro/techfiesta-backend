"""Event eligibility (SRS FR-CFG-9 to FR-CFG-11; TB-06; plan §3.6; E-8, SD-106 (1), (7)).

Constraints combine with AND. A campus restriction implies NMIMS-only (an external participant has no
campus, SD-17). Every listed prerequisite is required, as a *confirmed* registration (supplied by 4.6a).
Programme restrictions match free text, ignoring case after whitespace normalisation (SD-106 (7)).

* `parse` checks the shape and values of the `eligibility` object (no database).
* `validate_config` checks what needs the database: campuses, prerequisite events, the acyclic rule. It runs
  under the `events.prereq_graph` advisory lock, so the graph cannot change underneath it.
* `evaluate` / `evaluate_team` are the one evaluator. 4.6a injects the registration lookup and maps the
  failures to `ELIGIBILITY_FAILED`; nothing in 4.3 calls them at registration time.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from apps.accounts.models import Account, ParticipantType
from apps.festival.models import Campus
from apps.festival.registry import ValueProblems, clean_text

from . import validation
from .models import YEAR_CHOICES, EventEligibleCampus, EventPrerequisite, RegisterableEvent

PARTICIPANT_TYPES = ("NMIMS", "EXTERNAL")
KEYS = frozenset({"participant_types", "years", "campus_ids", "programmes", "prior_event_ids"})
MAX_CAMPUSES = 50
MAX_PRIOR_EVENTS = 10
MAX_PROGRAMMES = 50
MAX_PROGRAMME_LENGTH = 120
YEAR_LABELS = {"1": "1st-year", "2": "2nd-year", "3": "3rd-year", "4": "4th-year", "5": "5th-year"}


@dataclass(frozen=True)
class Eligibility:
    """An event's eligibility as one value (compared, snapshotted and audited whole)."""

    participant_types: tuple[str, ...] = PARTICIPANT_TYPES
    years: tuple[str, ...] | None = None
    campus_ids: tuple[int, ...] = ()
    programmes: tuple[str, ...] | None = None
    prior_event_ids: tuple[int, ...] = ()

    @property
    def allow_nmims(self) -> bool:
        return "NMIMS" in self.participant_types

    @property
    def allow_external(self) -> bool:
        return "EXTERNAL" in self.participant_types

    def as_json(self) -> dict[str, Any]:
        return {
            "participant_types": list(self.participant_types),
            "years": None if self.years is None else list(self.years),
            "campus_ids": list(self.campus_ids),
            "programmes": None if self.programmes is None else list(self.programmes),
            "prior_event_ids": list(self.prior_event_ids),
        }


def types_of(allow_nmims: bool, allow_external: bool) -> tuple[str, ...]:
    return tuple(
        t for t, allowed in zip(PARTICIPANT_TYPES, (allow_nmims, allow_external), strict=True) if allowed
    )


def load(event: RegisterableEvent) -> Eligibility:
    """The stored eligibility of `event` (reads the two join tables)."""
    campuses = EventEligibleCampus.objects.filter(event_id=event.pk).values_list("campus_id", flat=True)
    prior = EventPrerequisite.objects.filter(event_id=event.pk).values_list("required_event_id", flat=True)
    return Eligibility(
        participant_types=types_of(event.allow_nmims, event.allow_external),
        years=None if event.eligible_years is None else _order_years(event.eligible_years),
        campus_ids=tuple(sorted(campuses)),
        programmes=None if event.eligible_programmes is None else tuple(event.eligible_programmes),
        prior_event_ids=tuple(sorted(prior)),
    )


def _order_years(years) -> tuple[str, ...]:
    return tuple(y for y in YEAR_CHOICES if y in set(years))


def normalise_programme(value: str) -> str:
    return " ".join(value.split())


def _id_list(path: str, raw: Any, *, maximum: int) -> tuple[int, ...]:
    if not isinstance(raw, list):
        raise ValueProblems({path: "Must be a list of ids."})
    if len(raw) > maximum:
        raise ValueProblems({path: f"At most {maximum}."})
    errors: dict[str, str] = {}
    seen: set[int] = set()
    for index, item in enumerate(raw):
        if isinstance(item, bool) or not isinstance(item, int) or item < 1:
            errors[f"{path}[{index}]"] = "Must be a whole number of 1 or more."
        elif item in seen:
            errors[f"{path}[{index}]"] = "Listed twice."
        else:
            seen.add(item)
    if errors:
        raise ValueProblems(errors)
    return tuple(sorted(seen))


def parse(raw: Any, path: str = "eligibility") -> Eligibility:
    """The shape and values of the `eligibility` object, as a full replacement: a key left out takes its
    default (both participant types, no year, campus, programme or prerequisite restriction)."""
    if not isinstance(raw, dict):
        raise ValueProblems({path: "Must be an object."})
    problems = validation.Problems()
    for name in sorted(set(raw) - KEYS):
        problems.add(f"{path}.{name}", validation.NOT_ACCEPTED)
    types: tuple[str, ...] = PARTICIPANT_TYPES
    years: tuple[str, ...] | None = None
    campuses: tuple[int, ...] = ()
    programmes: tuple[str, ...] | None = None
    prior: tuple[int, ...] = ()
    if "participant_types" in raw:
        value = raw["participant_types"]
        where = f"{path}.participant_types"
        if not isinstance(value, list) or not value or any(t not in PARTICIPANT_TYPES for t in value):
            problems.add(where, "Must be a non-empty list drawn from NMIMS and EXTERNAL.")
        elif len(set(value)) != len(value):
            problems.add(where, "Listed twice.")
        else:
            types = tuple(t for t in PARTICIPANT_TYPES if t in value)
    if "years" in raw and raw["years"] is not None:
        value = raw["years"]
        where = f"{path}.years"
        if not isinstance(value, list) or not value or any(y not in YEAR_CHOICES for y in value):
            problems.add(where, 'Must be null, or a non-empty list drawn from "1" to "5" and "PG".')
        elif len(set(value)) != len(value):
            problems.add(where, "Listed twice.")
        else:
            years = _order_years(value)
    if "campus_ids" in raw:
        campuses = problems.run(_id_list, f"{path}.campus_ids", raw["campus_ids"], maximum=MAX_CAMPUSES) or ()
    if "prior_event_ids" in raw:
        prior = (
            problems.run(
                _id_list, f"{path}.prior_event_ids", raw["prior_event_ids"], maximum=MAX_PRIOR_EVENTS
            )
            or ()
        )
    if "programmes" in raw and raw["programmes"] is not None:
        programmes = _parse_programmes(f"{path}.programmes", raw["programmes"], problems)
    problems.check()
    return Eligibility(types, years, campuses, programmes, prior)


def _parse_programmes(path: str, raw: Any, problems: validation.Problems) -> tuple[str, ...] | None:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PROGRAMMES:
        problems.add(path, f"Must be null, or a list of 1 to {MAX_PROGRAMMES} programmes.")
        return None
    found: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        where = f"{path}[{index}]"
        if not isinstance(item, str):  # includes a JSON null element (the CHECK backs this)
            problems.add(where, "Must be text.")
            continue
        value = problems.run(clean_text, where, normalise_programme(item), max_length=MAX_PROGRAMME_LENGTH)
        if value is None:
            continue
        if value.casefold() in seen:
            problems.add(where, "Duplicate programme (ignoring case).")
            continue
        seen.add(value.casefold())
        found.append(value)
    return tuple(found)


def validate_config(config: Eligibility, *, event_id: int | None, current: Eligibility | None) -> None:
    """Checks that need the database. Raises `ApiError` (400) naming every offending path. Run under the
    `events.prereq_graph` lock and after the event row lock; `current` is what is stored now (None on create),
    so only *newly* chosen campuses and prerequisites must be active and live (like a newly chosen category).
    """
    problems = validation.Problems()
    campuses = {c.pk: c for c in Campus.objects.filter(pk__in=config.campus_ids)}
    kept_campuses = set(current.campus_ids) if current else set()
    for index, pk in enumerate(config.campus_ids):
        if pk not in campuses:
            problems.add(f"eligibility.campus_ids[{index}]", "No such campus.")
        elif pk not in kept_campuses and not campuses[pk].is_active:
            problems.add(f"eligibility.campus_ids[{index}]", "This campus is not offered any more.")
    if config.campus_ids and config.participant_types != ("NMIMS",):
        problems.add(
            "eligibility.campus_ids",
            "A campus restriction admits NMIMS students only: set the participant types to NMIMS only.",
        )
    prior = {e.pk: e for e in RegisterableEvent.objects.filter(pk__in=config.prior_event_ids)}
    kept_prior = set(current.prior_event_ids) if current else set()
    for index, pk in enumerate(config.prior_event_ids):
        where = f"eligibility.prior_event_ids[{index}]"
        if event_id is not None and pk == event_id:
            problems.add(where, "An event cannot require itself.")
        elif pk not in prior:
            problems.add(where, "No such event.")
        elif pk not in kept_prior and prior[pk].archived_at is not None:
            problems.add(where, "This event is archived.")
    if not problems.errors and config.prior_event_ids and event_id is not None:
        cycle = _cycle_through(event_id, config.prior_event_ids)
        if cycle:
            problems.add(
                "eligibility.prior_event_ids",
                "A prerequisite cannot depend on this event, directly or through other events.",
            )
    problems.check()


def _cycle_through(event_id: int, required: Sequence[int]) -> bool:
    """Whether making `event_id` require `required` closes a cycle: some required event already (transitively)
    requires `event_id`. The event's own current edges are being replaced, so they are left out."""
    requires: dict[int, list[int]] = {}
    for left, right in EventPrerequisite.objects.exclude(event_id=event_id).values_list(
        "event_id", "required_event_id"
    ):
        requires.setdefault(left, []).append(right)
    seen: set[int] = set()
    stack = list(required)
    while stack:
        node = stack.pop()
        if node == event_id:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(requires.get(node, []))
    return False


# --- The evaluator (FR-CFG-10, FR-CFG-11) ------------------------------------------------------------------


@dataclass(frozen=True)
class Failure:
    constraint: str  # year | participant_type | campus | programme | prior_registration
    field: str  # the registration payload field (§3.6): year, participant_type, campus, program, events
    message: str  # names the unmet constraint


def _year_message(years: Sequence[str]) -> str:
    labels = [YEAR_LABELS.get(y, "postgraduate") for y in years]
    return f"Open to {' or '.join(labels)} students only."


def default_prior_message(missing: Sequence[int]) -> str:
    """The 4.3 text: names every missing prerequisite by title, hidden ones included. 4.6a's checkout passes
    its own `describe_prior` so a hidden event is never named (CK-9; 4.2b K-3)."""
    titles = list(
        RegisterableEvent.objects.filter(pk__in=missing).order_by("title").values_list("title", flat=True)
    )
    return f"Needs a confirmed registration in: {', '.join(titles)}."


def evaluate(
    event: RegisterableEvent,
    account: Account,
    *,
    confirmed_event_ids: Collection[int],
    config: Eligibility | None = None,
    describe_prior: Callable[[Sequence[int]], str] = default_prior_message,
) -> list[Failure]:
    """One `Failure` per unmet constraint (empty = eligible). `confirmed_event_ids` are the events in which
    the participant holds a confirmed registration; 4.6a supplies them. `config` may be passed to avoid
    re-reading the join tables for every team member. `describe_prior` words the unmet-prerequisite message
    from the missing event ids (4.6a1 CK-9)."""
    config = config or load(event)
    failures: list[Failure] = []
    kind = account.participant_type
    allowed = (kind == ParticipantType.NMIMS and config.allow_nmims) or (
        kind == ParticipantType.EXTERNAL and config.allow_external
    )
    if not allowed:
        failures.append(
            Failure(
                "participant_type",
                "participant_type",
                "Open to NMIMS students only."
                if not config.allow_external
                else "Open to external participants only."
                if not config.allow_nmims
                else "Not open to this type of participant.",
            )
        )
    if config.years is not None and account.year_of_study not in config.years:
        failures.append(Failure("year", "year", _year_message(config.years)))
    if config.campus_ids and account.campus_id not in config.campus_ids:
        names = list(
            Campus.objects.filter(pk__in=config.campus_ids).order_by("name").values_list("name", flat=True)
        )
        failures.append(
            Failure("campus", "campus", f"Open to students of these campuses only: {', '.join(names)}.")
        )
    if config.programmes is not None:
        wanted = {p.casefold() for p in config.programmes}
        if normalise_programme(account.programme or "").casefold() not in wanted:
            failures.append(
                Failure(
                    "programme", "program", f"Open to these programmes only: {', '.join(config.programmes)}."
                )
            )
    missing = sorted(set(config.prior_event_ids) - set(confirmed_event_ids))
    if missing:
        failures.append(Failure("prior_registration", "events", describe_prior(missing)))
    return failures


def evaluate_team(
    event: RegisterableEvent,
    members: Sequence[Account],
    *,
    confirmed_event_ids: Mapping[int, Collection[int]] | None = None,
) -> list[Failure]:
    """`evaluate` for every member, each failure's field prefixed `members[i].` (FR-CFG-11). A member with no
    entry in `confirmed_event_ids` (keyed by account id) has no confirmed registration."""
    config = load(event)
    confirmed = confirmed_event_ids or {}
    failures: list[Failure] = []
    for index, member in enumerate(members):
        for failure in evaluate(
            event, member, confirmed_event_ids=confirmed.get(member.pk, ()), config=config
        ):
            failures.append(Failure(failure.constraint, f"members[{index}].{failure.field}", failure.message))
    return failures
