"""Exhibits and events: create, edit, archive, restore (SRS FR-CFG-1 to 8, 13 to 15, FR-DATA-1, 21;
FR-API-19; plan §3, §5.4, §6, §9; E-2 to E-8, E-14 to E-16, E-21, E-22).

One transaction per operation. Locks (E-24, E-32, E-33), always ascending:
  G0 advisory (`slug_claim`, then `prereq_graph`)  ->  G1 the acting Admin `FOR SHARE`  ->
  G7 the exhibit (`FOR SHARE` for a create, restore or move into it; `FOR NO KEY UPDATE` for an exhibit edit
  or archive; `FOR UPDATE` when its slug changes)  ->  G8 the event (`FOR NO KEY UPDATE`; `FOR UPDATE` when
  its slug changes)  ->  G9 children.
Every decision is re-made under the locks (R5); values that need no lock are checked before them.

Version rules (E-6): `version` bumps on any change to the event or its children; `config_version` bumps only
when a governing field changes, and then one append-only `EventConfigVersion` row is written
(`config_versions`). Reasons (E-21, SD-106 (6)): required for archive, restore and a confirmed change of a
published slug; optional for routine edits.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.functions import Now

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.festival.models import EventCategory

from . import (
    config_versions,
    eligibility,
    guards,
    integrity,
    lifecycle,
    locks,
    markdown,
    refs,
    scope,
    slugs,
    validation,
)
from .config_versions import TIMESTAMPS, json_value
from .eligibility import Eligibility
from .models import (
    EventEligibleCampus,
    EventGate,
    EventOption,
    EventPrerequisite,
    EventState,
    ParentExhibit,
    RegisterableEvent,
)
from .validation import Problems

# --- Event fields ------------------------------------------------------------------------------------------

# request name -> column. Nothing else is accepted (FR-CFG-8: there is no editorial field; `ref`, `state`,
# `places_*`, `version`, `config_version` and `first_published_at` are never writable).
EVENT_COLUMNS: dict[str, str] = {
    "exhibit_id": "parent_exhibit_id",
    "title": "title",
    "slug": "slug",
    "category_id": "category_id",
    "organising_club": "organising_club",
    "description": "description",
    "participation_mode": "participation_mode",
    "min_team_size": "min_team_size",
    "max_team_size": "max_team_size",
    "fee_type": "fee_type",
    "fee_amount": "fee_amount",
    "capacity_limit": "capacity_limit",
    "base_coin_reward": "base_coin_reward",
    "winner_coin_reward": "winner_coin_reward",
    "registration_opens_at": "registration_opens_at",
    "registration_closes_at": "registration_closes_at",
    "roster_lock_at": "roster_lock_at",
    "requires_sidequest_linkage": "requires_sidequest_linkage",
    "option_required": "option_required",
}
COLUMN_TO_NAME = {column: name for name, column in EVENT_COLUMNS.items()}
EVENT_FIELDS = frozenset({*EVENT_COLUMNS, "options", "eligibility"})
STRUCTURAL = ("participation_mode", "fee_type", "requires_sidequest_linkage")  # §5.4
MAX_STORABLE = validation.MAX_STORABLE
MAX_COIN_REWARD = 1_000_000_000  # the ledger's MAX_AMOUNT (4.6b CF-9): a reward above it could not be posted
ELIGIBILITY_COLUMNS = ["allow_nmims", "allow_external", "eligible_years", "eligible_programmes"]


def _parse_column(name: str, raw: Any) -> Any:
    v = validation
    if name in ("exhibit_id", "category_id"):
        return v.integer(name, raw, low=1, high=MAX_STORABLE, nullable=True)
    if name == "title":
        return v.text(name, raw, max_length=v.MAX_TITLE)
    if name == "slug":
        return slugs.parse(name, raw)
    if name == "organising_club":
        return v.optional_text(name, raw, max_length=v.MAX_CLUB)
    if name == "description":
        # 4.2b EF-15, L-8: the link rule applies whenever a description is sent, changed or not.
        return markdown.checked_markdown(name, raw, max_length=v.MAX_DESCRIPTION_LENGTH)
    if name == "participation_mode":
        return v.choice(name, raw, ("SOLO", "TEAM"))
    if name in ("min_team_size", "max_team_size"):
        return v.integer(name, raw, low=1, high=v.MAX_TEAM_SIZE, nullable=True)
    if name == "fee_type":
        return v.choice(name, raw, ("FREE", "PAID"))
    if name == "fee_amount":
        return v.integer(name, raw, low=0, high=MAX_STORABLE)
    if name in ("base_coin_reward", "winner_coin_reward"):
        return v.integer(name, raw, low=0, high=MAX_COIN_REWARD)  # 4.6b CF-9
    if name == "capacity_limit":
        return v.integer(name, raw, low=1, high=v.MAX_CAPACITY, nullable=True)
    if name in TIMESTAMPS:
        return v.instant(name, raw)
    return v.boolean(name, raw)  # requires_sidequest_linkage, option_required


@dataclass(frozen=True)
class OptionInput:
    id: int | None
    title: str
    display_order: int | None
    is_active: bool | None


@dataclass
class ParsedEvent:
    columns: dict[str, Any]  # column -> value, for what the request sent
    options: list[OptionInput] | None
    eligibility: Eligibility | None


def parse_options(raw: Any) -> list[OptionInput]:
    if not isinstance(raw, list):
        raise validation.field_error("options", "Must be a list.")
    if len(raw) > validation.MAX_OPTIONS:
        raise validation.field_error("options", f"At most {validation.MAX_OPTIONS} options.")
    problems = Problems()
    found: list[OptionInput] = []
    seen_titles: set[str] = set()
    seen_ids: set[int] = set()
    for index, entry in enumerate(raw):
        where = f"options[{index}]"
        if not isinstance(entry, dict):
            problems.add(where, "Must be an object.")
            continue
        for name in sorted(set(entry) - {"id", "title", "display_order", "is_active"}):
            problems.add(f"{where}.{name}", validation.NOT_ACCEPTED)
        option_id = problems.run(
            validation.integer, f"{where}.id", entry.get("id"), low=1, high=MAX_STORABLE, nullable=True
        )
        title = problems.run(
            validation.text, f"{where}.title", entry.get("title"), max_length=validation.MAX_OPTION_TITLE
        )
        order = None
        if entry.get("display_order") is not None:
            order = problems.run(
                validation.integer,
                f"{where}.display_order",
                entry["display_order"],
                low=0,
                high=validation.MAX_DISPLAY_ORDER,
            )
        active = None
        if entry.get("is_active") is not None:
            active = problems.run(validation.boolean, f"{where}.is_active", entry["is_active"])
        if option_id is not None:
            if option_id in seen_ids:
                problems.add(f"{where}.id", "Listed twice.")
            seen_ids.add(option_id)
        if title is not None:
            if title.lower() in seen_titles:
                problems.add(f"{where}.title", "Option titles must be different, ignoring case.")
            seen_titles.add(title.lower())
            found.append(OptionInput(option_id, title, order, active))
    problems.check()
    return found


def parse_event(data: Mapping[str, Any], *, creating: bool) -> ParsedEvent:
    """Values only (no lock, no database); a refusal names every offending path."""
    validation.reject_unknown(data, EVENT_FIELDS)
    problems = Problems()
    columns: dict[str, Any] = {}
    for name, column in EVENT_COLUMNS.items():
        if name in data:
            value = problems.run(_parse_column, name, data[name])
            if name not in problems.errors:
                columns[column] = value
    if creating:
        for name in ("title", "slug"):
            if name not in data:
                problems.add(name, "This field is required.")
    options = problems.run(parse_options, data["options"]) if "options" in data else None
    config = problems.run(eligibility.parse, data["eligibility"]) if "eligibility" in data else None
    problems.check()
    return ParsedEvent(columns, options, config)


# --- Cross-field rules, judged on the merged values under the lock -----------------------------------------


def cross_problems(values: Mapping[str, Any], *, occupied: int) -> dict[str, str]:
    errors: dict[str, str] = {}
    mode, low, high = values["participation_mode"], values["min_team_size"], values["max_team_size"]
    if mode == "SOLO":
        for name, size in (("min_team_size", low), ("max_team_size", high)):
            if size is not None:
                errors[name] = "Team sizes apply to team events only."
    else:
        for name, size in (("min_team_size", low), ("max_team_size", high)):
            if size is None:
                errors[name] = "A team event needs a size."
        if low is not None and high is not None:
            if high < 2:
                errors["max_team_size"] = "A team has at least 2 members."
            elif low > high:
                errors["min_team_size"] = "Must not be larger than the maximum team size."
    if values["fee_type"] == "FREE" and values["fee_amount"] != 0:
        errors["fee_amount"] = "A free event has no fee: set the fee type to PAID or the amount to 0."
    if values["fee_type"] == "PAID" and values["fee_amount"] < 1:
        errors["fee_amount"] = "A paid event needs a fee above zero (in paise)."
    opens, closes = values["registration_opens_at"], values["registration_closes_at"]
    if opens is not None and closes is not None and opens >= closes:
        errors["registration_closes_at"] = "Must be after registration opens."
    capacity = values["capacity_limit"]
    if capacity is not None and capacity < occupied:
        errors["capacity_limit"] = (
            f"Capacity cannot go below the {occupied} places taken or reserved. "
            "To stop sign-ups, close registration."
        )
    return errors


def _merged(event: RegisterableEvent | None, parsed: ParsedEvent) -> dict[str, Any]:
    """The event's column values with the request laid over them (the model defaults for a create)."""
    base = RegisterableEvent() if event is None else event
    values = {column: getattr(base, column) for column in EVENT_COLUMNS.values()}
    values.update(parsed.columns)
    sent = parsed.columns
    if sent.get("participation_mode") == "SOLO":  # switching to SOLO clears the sizes the request left alone
        for column in ("min_team_size", "max_team_size"):
            if column not in sent:
                values[column] = None
    if sent.get("fee_type") == "FREE" and "fee_amount" not in sent:
        values["fee_amount"] = 0
    return values


# --- Options -----------------------------------------------------------------------------------------------


def option_rows(event_id: int) -> list[EventOption]:
    return list(EventOption.objects.filter(event_id=event_id).order_by("display_order", "pk"))


def _option_json(option: EventOption) -> dict[str, Any]:
    return {
        "id": option.pk,
        "title": option.title,
        "display_order": option.display_order,
        "is_active": option.is_active,
    }


@dataclass
class OptionPlan:
    create: list[OptionInput]
    update: list[tuple[EventOption, OptionInput]]
    remove: list[EventOption]
    deactivated: bool


def plan_options(event: RegisterableEvent | None, requested: list[OptionInput]) -> OptionPlan:
    """What the requested list does to the stored options. Raises on an id that is not this event's, and on a
    removal after the first publication (options are then only deactivated)."""
    current = {o.pk: o for o in option_rows(event.pk)} if event is not None else {}
    problems = Problems()
    plan = OptionPlan([], [], [], False)
    kept: set[int] = set()
    for index, item in enumerate(requested):
        if item.id is None:
            plan.create.append(item)
        elif item.id not in current:
            problems.add(f"options[{index}].id", "No such option on this event.")
        else:
            kept.add(item.id)
            row = current[item.id]
            order = row.display_order if item.display_order is None else item.display_order
            active = row.is_active if item.is_active is None else item.is_active
            if (row.title, row.display_order, row.is_active) != (item.title, order, active):
                plan.update.append((row, OptionInput(row.pk, item.title, order, active)))
                if row.is_active and not active:
                    plan.deactivated = True
    plan.remove = [row for pk, row in current.items() if pk not in kept]
    if plan.remove and event is not None and event.first_published_at is not None:
        problems.add(
            "options",
            "Options cannot be removed once the event has been published. Deactivate them instead.",
        )
    problems.check()
    return plan


def _apply_options(event: RegisterableEvent, plan: OptionPlan) -> None:
    if plan.remove:
        EventOption.objects.filter(pk__in=[o.pk for o in plan.remove]).delete()
    renamed = [(row, item) for row, item in plan.update if item.title != row.title]
    for row, _ in renamed:  # every changing title passes through a temporary name, so a swap or a chain of
        EventOption.objects.filter(pk=row.pk).update(title=f"~renaming~{row.pk}")  # renames never collides
    for row, item in plan.update:
        row.title, row.display_order, row.is_active = item.title, item.display_order, item.is_active
        integrity.guarded(
            lambda row=row: row.save(update_fields=["title", "display_order", "is_active", "updated_at"])
        )
    if plan.create:
        integrity.guarded(
            lambda: EventOption.objects.bulk_create(
                [
                    EventOption(
                        event=event,
                        title=item.title,
                        display_order=0 if item.display_order is None else item.display_order,
                        is_active=True if item.is_active is None else item.is_active,
                    )
                    for item in plan.create
                ]
            )
        )


# --- The logical state of an event, for diffs and audit ----------------------------------------------------


def logical(event: RegisterableEvent, options: list[EventOption], config: Eligibility) -> dict[str, Any]:
    values = {name: json_value(column, getattr(event, column)) for name, column in EVENT_COLUMNS.items()}
    values["options"] = [_option_json(o) for o in options]
    values["eligibility"] = config.as_json()
    return values


def _changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        {"field": f, "before": before.get(f), "after": after[f]} for f in after if before.get(f) != after[f]
    ]


def _set_eligibility_columns(event: RegisterableEvent, config: Eligibility) -> None:
    event.allow_nmims, event.allow_external = config.allow_nmims, config.allow_external
    event.eligible_years = None if config.years is None else list(config.years)
    event.eligible_programmes = None if config.programmes is None else list(config.programmes)


def _apply_eligibility_rows(event: RegisterableEvent, new: Eligibility, old: Eligibility) -> None:
    removed_campuses = set(old.campus_ids) - set(new.campus_ids)
    if removed_campuses:
        EventEligibleCampus.objects.filter(event_id=event.pk, campus_id__in=removed_campuses).delete()
    added_campuses = sorted(set(new.campus_ids) - set(old.campus_ids))
    if added_campuses:
        EventEligibleCampus.objects.bulk_create(
            [EventEligibleCampus(event=event, campus_id=pk) for pk in added_campuses]
        )
    removed_prior = set(old.prior_event_ids) - set(new.prior_event_ids)
    if removed_prior:
        EventPrerequisite.objects.filter(event_id=event.pk, required_event_id__in=removed_prior).delete()
    added_prior = sorted(set(new.prior_event_ids) - set(old.prior_event_ids))
    if added_prior:
        EventPrerequisite.objects.bulk_create(
            [EventPrerequisite(event=event, required_event_id=pk) for pk in added_prior]
        )


def _prerequisite_ids_of(event_id: int) -> list[int]:
    rows = EventPrerequisite.objects.filter(event_id=event_id)
    return list(rows.values_list("required_event_id", flat=True))


def _unannounced_prerequisites(
    event: RegisterableEvent, config: Eligibility, before: Eligibility, locked: set[int]
) -> dict[str, str]:
    """ED-03 (i): once an event has opened, a prerequisite it newly gains must be publicly visible. The
    refusal names the field only, never the event. The added prerequisites were locked `FOR SHARE` before the
    event's state was judged; a state that moved on since the pre-read, with an added one not locked, is a
    409 (retry)."""
    if event.state not in lifecycle.OPEN_OR_LATER_STATES:
        return {}
    added = [pk for pk in config.prior_event_ids if pk not in before.prior_event_ids]
    if set(added) - locked:
        raise validation.field_error("event", lifecycle.CHANGED_MESSAGE, status=409)
    hidden = set(
        RegisterableEvent.objects.filter(pk__in=added)
        .filter(Q(state=EventState.DRAFT) | Q(archived_at__isnull=False))
        .values_list("pk", flat=True)
    )
    return {
        f"eligibility.prior_event_ids[{index}]": lifecycle.UNANNOUNCED_PREREQUISITE_MESSAGE
        for index, pk in enumerate(config.prior_event_ids)
        if pk in hidden
    }


def _category_problem(category_id: int | None, event: RegisterableEvent | None, state: str) -> dict[str, str]:
    """A category is active when newly chosen; one that is already on the event is kept (§9)."""
    if category_id is None:
        return {"category_id": "An event past DRAFT needs a category."} if state != EventState.DRAFT else {}
    category = EventCategory.objects.filter(pk=category_id).first()
    if category is None:
        return {"category_id": "No such category."}
    if not category.is_active and (event is None or event.category_id != category_id):
        return {"category_id": "This category is not offered any more."}
    return {}


def _stale(entity) -> ApiError:
    return validation.field_error("version", f"The current version is {entity.version}.", status=409)


def _require_version(raw: Any) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise validation.field_error("version", "Must be a whole number of 1 or more.")
    return raw


def _slug_warning() -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED, slugs.SLUG_WARNING, status=400, errors={"slug": slugs.SLUG_WARNING}
    )


# --- Create ------------------------------------------------------------------------------------------------


def create_event(
    data: Mapping[str, Any],
    *,
    actor: Account,
    reason: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> RegisterableEvent:
    parsed = parse_event(data, creating=True)
    reason_text = validation.reason(reason, required=False)
    config = parsed.eligibility or Eligibility()
    advisory = [locks.SLUG_CLAIM] + ([locks.PREREQ_GRAPH] if config.prior_event_ids else [])
    with transaction.atomic():
        locks.advisory(*advisory)  # G0
        stored = scope.lock_actor(actor.pk, roles={Role.ADMIN})  # G1
        exhibit_id = parsed.columns.get("parent_exhibit_id")
        if exhibit_id is not None:  # G7 before G8 (E-33)
            exhibit = locks.lock_exhibit(exhibit_id, locks.SHARE)
            if exhibit is None:
                raise validation.field_error("exhibit_id", "No such exhibit.")
            if exhibit.archived_at is not None:
                raise validation.field_error("exhibit_id", "This exhibit is archived. Restore it first.")
        values = _merged(None, parsed)
        errors = cross_problems(values, occupied=0)
        errors.update(_category_problem(values["category_id"], None, EventState.DRAFT))
        if errors:
            raise validation.invalid(errors)
        problem = slugs.availability_problem(values["slug"], event_id=None)
        if problem:
            raise validation.field_error("slug", problem)
        eligibility.validate_config(config, event_id=None, current=None)
        event = RegisterableEvent(created_by=stored, config_version=1, version=1, **values)
        _set_eligibility_columns(event, config)
        _insert_event(event)
        EventGate.objects.create(event=event)  # E-31: one gate row per event, never updated
        config_versions.first_version(event, config, actor=stored)
        if parsed.options:
            _apply_options(event, plan_options(None, parsed.options))
        _apply_eligibility_rows(event, config, Eligibility(participant_types=config.participant_types))
        after = logical(event, option_rows(event.pk), config)
        audit.record(
            AuditAction.EVENT_CHANGED,
            actor=stored,
            correlation_id=correlation_id,
            target=("event", str(event.pk)),
            event_ref=event.ref,
            reason=reason_text,
            source_address=source_address,
            metadata={
                "operation": "create",
                "changes": [{"field": f, "before": None, "after": v} for f, v in after.items()],
                "config_version": {"before": None, "after": 1},
            },
        )
    return event


def _insert_event(event: RegisterableEvent) -> None:
    """Insert with a fresh public reference. A collision on `events_event_ref_key` retries (E-5, at most 3
    attempts); a duplicate slug that won a race is the `slug` refusal (SD-87)."""
    for attempt in range(refs.MAX_ATTEMPTS):
        event.ref = refs.new_ref()
        try:
            with transaction.atomic():
                event.save(force_insert=True)
            return
        except IntegrityError as exc:
            if constraint_name(exc) == "events_event_ref_key" and attempt + 1 < refs.MAX_ATTEMPTS:
                continue
            refusal = integrity.refusal_for(exc)
            if refusal is None:
                raise
            raise refusal from exc


# --- Update ------------------------------------------------------------------------------------------------


def update_event(
    event_id: int,
    data: Mapping[str, Any],
    *,
    version: int,
    reason: str = "",
    confirm_slug_change: bool = False,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> RegisterableEvent:
    parsed = parse_event(data, creating=False)
    reason_text = validation.reason(reason, required=False)
    version = _require_version(version)
    if not isinstance(confirm_slug_change, bool):
        raise validation.field_error("confirm_slug_change", "Must be true or false.")
    pre = RegisterableEvent.objects.filter(pk=event_id).first()
    if pre is None:
        raise validation.not_found("There is no such event.")
    new_slug = parsed.columns.get("slug")
    slug_moving = new_slug is not None and new_slug != pre.slug
    advisory = []
    if "slug" in parsed.columns:
        advisory.append(locks.SLUG_CLAIM)
    if parsed.eligibility is not None and parsed.eligibility.prior_event_ids:
        advisory.append(locks.PREREQ_GRAPH)
    with transaction.atomic():
        if advisory:
            locks.advisory(*advisory)  # G0
        stored = scope.lock_actor(actor.pk, roles={Role.ADMIN})  # G1
        new_exhibit_id = parsed.columns.get("parent_exhibit_id")
        exhibit = None
        moving_in = new_exhibit_id is not None and new_exhibit_id != pre.parent_exhibit_id
        if moving_in:  # G7 before G8 (E-33)
            exhibit = locks.lock_exhibit(new_exhibit_id, locks.SHARE)
        event_mode = locks.UPDATE if slug_moving else locks.NO_KEY_UPDATE
        guarded_prior: set[int] = set()
        if parsed.eligibility is not None and pre.state in lifecycle.OPEN_OR_LATER_STATES:
            # ED-03: a prerequisite added to an event that has opened is locked `FOR SHARE` in the same
            # ascending-pk pass as the event (G8), so an archive of it (`FOR NO KEY UPDATE`) cannot
            # interleave.
            guarded_prior = set(parsed.eligibility.prior_event_ids) - set(_prerequisite_ids_of(event_id))
        if guarded_prior:
            event = locks.lock_event_and_prerequisites(event_id, guarded_prior, event_mode=event_mode)
        else:
            event = locks.lock_event(event_id, event_mode)  # G8
        if event is None:
            raise validation.not_found("There is no such event.")
        if event.version != version:
            raise _stale(event)
        lifecycle.require_editable(event)

        before_options = option_rows(event.pk)
        before_config = eligibility.load(event)
        before = logical(event, before_options, before_config)
        before_snapshot = config_versions.snapshot(event, before_config)

        values = _merged(event, parsed)
        errors = cross_problems(values, occupied=event.places_taken + event.places_reserved)
        if values["participation_mode"] == "TEAM" and values["max_team_size"] is not None:
            largest = guards.largest_team(event)  # 4.6c1 TM-11: never below a live team's size
            if values["max_team_size"] < largest:
                errors["max_team_size"] = f"Cannot go below {largest}, the largest team's size."
        if "category_id" in parsed.columns:
            errors.update(_category_problem(values["category_id"], event, event.state))
        if moving_in and new_exhibit_id != event.parent_exhibit_id:
            if exhibit is None:
                errors["exhibit_id"] = "No such exhibit."
            elif exhibit.archived_at is not None:
                errors["exhibit_id"] = "This exhibit is archived. Restore it first."
        config = parsed.eligibility if parsed.eligibility is not None else before_config
        if parsed.eligibility is not None:
            try:
                eligibility.validate_config(config, event_id=event.pk, current=before_config)
            except ApiError as refused:
                errors.update(refused.errors)
            if not errors:
                errors.update(_unannounced_prerequisites(event, config, before_config, guarded_prior))
        plan = plan_options(event, parsed.options) if parsed.options is not None else None
        if errors:
            raise validation.invalid(errors)

        changed = {COLUMN_TO_NAME[c] for c, v in parsed.columns.items() if getattr(event, c) != v}
        if (
            values["participation_mode"] == "TEAM"
            and event.state in lifecycle.LIVE_OR_LATER_STATES
            and "roster_lock_at" in changed
        ):
            raise validation.invalid(
                {"roster_lock_at": "Cannot change the roster lock time once the event is live."}
            )
        structural = {name for name in STRUCTURAL if name in changed}
        if plan is not None and (plan.deactivated or plan.remove):
            structural.add("options")
        _check_structural(event, structural)

        confirmed = False
        if "slug" in parsed.columns and new_slug != event.slug:
            confirmed = _claim_slug(
                event, new_slug, confirm=confirm_slug_change, reason=reason_text, actor=stored
            )
        for column, value in values.items():
            setattr(event, column, value)
        fields = [*values, "version", "updated_at"]
        if parsed.eligibility is not None:
            _set_eligibility_columns(event, config)
            fields += ELIGIBILITY_COLUMNS
        event.version += 1
        integrity.guarded(lambda: event.save(update_fields=fields))
        if parsed.eligibility is not None:
            _apply_eligibility_rows(event, config, before_config)
        if plan is not None:
            _apply_options(event, plan)
        governing_changed = config_versions.snapshot(event, config) != before_snapshot
        bump = (
            config_versions.bump(event, config, actor=stored, reason=reason_text)
            if governing_changed
            else None
        )
        after = logical(event, option_rows(event.pk), config)
        changes = _changes(before, after)
        if not changes:
            raise validation.invalid({}, validation.NO_CHANGE_MESSAGE)  # nothing is kept
        metadata: dict[str, Any] = {"operation": "update", "changes": changes}
        if bump:
            metadata["config_version"] = {"before": bump[0], "after": bump[1]}
        if confirmed:
            metadata["slug_change_confirmed"] = True
        audit.record(
            AuditAction.EVENT_CHANGED,
            actor=stored,
            correlation_id=correlation_id,
            target=("event", str(event.pk)),
            event_ref=event.ref,
            reason=reason_text,
            source_address=source_address,
            metadata=metadata,
        )
    return event


def _check_structural(event: RegisterableEvent, structural: set[str]) -> None:
    """§5.4: structural fields are frozen once registrations exist and from RESULTS_PENDING on (FR-CFG-14)."""
    if not structural or event.state == EventState.DRAFT:
        return
    if event.state in lifecycle.STRUCTURAL_FROZEN_STATES:
        message = "Cannot change this once results are pending."
    elif guards.has_registrations(event):
        message = "Cannot change this after registrations exist."
    else:
        return
    raise validation.invalid({name: message for name in sorted(structural)})


def _claim_slug(
    event: RegisterableEvent, new_slug: str, *, confirm: bool, reason: str, actor: Account
) -> bool:
    """Claim `new_slug` for `event` under the `slug_claim` lock (held by the caller). Returns whether this was
    a confirmed change of a published slug (the old slug is then reserved as an alias, E-16, FR-API-19)."""
    problem = slugs.availability_problem(new_slug, event_id=event.pk)
    if problem:
        raise validation.field_error("slug", problem)
    if event.first_published_at is None:
        return False  # free while the event has never been published
    if not confirm:
        raise _slug_warning()
    if not reason:
        raise validation.field_error("reason", slugs.CONFIRM_REASON_MESSAGE)
    slugs.retire(event, event.slug, actor=actor)
    return True


# --- Archive and restore -----------------------------------------------------------------------------------


def archive_event(
    event_id: int,
    *,
    version: int,
    reason: str,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> RegisterableEvent:
    """Delete means archive (E-15, FR-DATA-21): a DRAFT or PUBLISHED event, with a reason (SD-106 (6))."""
    reason_text = validation.reason(
        reason, required=True, message="A reason is required to archive an event."
    )
    version = _require_version(version)
    if not RegisterableEvent.objects.filter(pk=event_id).exists():
        raise validation.not_found("There is no such event.")
    with transaction.atomic():
        stored = scope.lock_actor(actor.pk, roles={Role.ADMIN})  # G1
        event = locks.lock_event(event_id)  # G8
        if event is None:
            raise validation.not_found("There is no such event.")
        if event.version != version:
            raise _stale(event)
        if event.archived_at is not None:
            raise validation.field_error("event", "This event is already archived.")
        if event.cancelled_at is not None:  # 4.6d1 RL-22 (the database refuses it as well)
            raise validation.field_error("event", lifecycle.CANCELLED_MESSAGE)
        if event.state not in lifecycle.ARCHIVABLE_STATES:
            raise validation.field_error(
                "event",
                "Only a draft or published event can be archived. "
                "Withdrawing a later event is event cancellation, which arrives with a later release.",
            )
        if event.places_taken + event.places_reserved > 0:  # CK-18: places are held or taken
            raise validation.field_error(
                "event", "This event has registrations or reserved places and cannot be archived."
            )
        if EventPrerequisite.objects.filter(
            required_event_id=event.pk, event__state__in=lifecycle.OPEN_OR_LATER_STATES
        ).exists():  # ED-03 (ii): read in a new statement after the event lock (an opening holds it SHARE)
            raise validation.field_error(
                "event", "This event is a prerequisite of an event that has opened for registration."
            )
        event.archived_at, event.archived_by = Now(), stored
        event.version += 1
        event.save(update_fields=["archived_at", "archived_by", "version", "updated_at"])
        event.refresh_from_db()
        _record_archive(event, "archive", stored, reason_text, correlation_id, source_address)
    return event


def restore_event(
    event_id: int,
    *,
    version: int,
    reason: str,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> RegisterableEvent:
    reason_text = validation.reason(
        reason, required=True, message="A reason is required to restore an event."
    )
    version = _require_version(version)
    pre = RegisterableEvent.objects.filter(pk=event_id).first()
    if pre is None:
        raise validation.not_found("There is no such event.")
    with transaction.atomic():
        stored = scope.lock_actor(actor.pk, roles={Role.ADMIN})  # G1
        if pre.parent_exhibit_id is not None:  # G7 before G8 (C 4.3-3)
            locks.lock_exhibit(pre.parent_exhibit_id, locks.SHARE)
        event = locks.lock_event(event_id)  # G8
        if event is None:
            raise validation.not_found("There is no such event.")
        if event.parent_exhibit_id != pre.parent_exhibit_id:
            raise validation.field_error("event", lifecycle.CHANGED_MESSAGE, status=409)
        if event.version != version:
            raise _stale(event)
        if event.archived_at is None:
            raise validation.field_error("event", "This event is not archived.")
        archived_exhibit = (
            event.parent_exhibit_id is not None
            and ParentExhibit.objects.filter(pk=event.parent_exhibit_id, archived_at__isnull=False).exists()
        )
        if archived_exhibit:
            raise validation.field_error(
                "exhibit_id", "The exhibit is archived. Restore it first, or move the event."
            )
        event.archived_at = event.archived_by = None
        event.version += 1
        event.save(update_fields=["archived_at", "archived_by", "version", "updated_at"])
        _record_archive(event, "restore", stored, reason_text, correlation_id, source_address)
    return event


def _record_archive(event, operation, actor, reason, correlation_id, source_address) -> None:
    audit.record(
        AuditAction.EVENT_CHANGED,
        actor=actor,
        correlation_id=correlation_id,
        target=("event", str(event.pk)),
        event_ref=event.ref,
        reason=reason,
        source_address=source_address,
        metadata={
            "operation": operation,
            "changes": [
                {"field": "archived", "before": operation == "restore", "after": operation == "archive"}
            ],
        },
    )


# --- Exhibits ----------------------------------------------------------------------------------------------

EXHIBIT_FIELDS = frozenset({"title", "slug", "description", "display_order"})
EXHIBIT_LOGICAL = ("title", "slug", "description", "display_order")


def parse_exhibit(data: Mapping[str, Any], *, creating: bool) -> dict[str, Any]:
    validation.reject_unknown(data, EXHIBIT_FIELDS)
    problems = Problems()
    values: dict[str, Any] = {}
    for name in sorted(EXHIBIT_FIELDS & set(data)):
        if name == "title":
            values[name] = problems.run(validation.text, name, data[name], max_length=validation.MAX_TITLE)
        elif name == "slug":
            values[name] = problems.run(slugs.parse, name, data[name])
        elif name == "description":
            values[name] = problems.run(  # 4.2b EF-15: the same link rule as an event description
                markdown.checked_markdown, name, data[name], max_length=validation.MAX_DESCRIPTION_LENGTH
            )
        else:
            values[name] = problems.run(
                validation.integer, name, data[name], low=0, high=validation.MAX_DISPLAY_ORDER
            )
    if creating:
        for name in ("title", "slug"):
            if name not in data:
                problems.add(name, "This field is required.")
    problems.check()
    return values


def _exhibit_values(exhibit: ParentExhibit) -> dict[str, Any]:
    return {name: getattr(exhibit, name) for name in EXHIBIT_LOGICAL}


def _record_exhibit(exhibit, operation, changes, *, actor, reason, correlation_id, source_address, **extra):
    audit.record(
        AuditAction.EXHIBIT_CHANGED,
        actor=actor,
        correlation_id=correlation_id,
        target=("exhibit", str(exhibit.pk)),
        reason=reason,
        source_address=source_address,
        metadata={"operation": operation, "changes": changes, **extra},
    )


def create_exhibit(
    data: Mapping[str, Any],
    *,
    actor: Account,
    reason: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> ParentExhibit:
    values = parse_exhibit(data, creating=True)
    reason_text = validation.reason(reason, required=False)
    with transaction.atomic():
        stored = scope.lock_actor(actor.pk, roles={Role.ADMIN})  # G1
        if ParentExhibit.objects.filter(slug=values["slug"]).exists():
            raise validation.field_error("slug", slugs.SLUG_TAKEN)
        exhibit = ParentExhibit(created_by=stored, **values)
        integrity.guarded(lambda: exhibit.save(force_insert=True))
        _record_exhibit(
            exhibit,
            "create",
            [{"field": f, "before": None, "after": v} for f, v in _exhibit_values(exhibit).items()],
            actor=stored,
            reason=reason_text,
            correlation_id=correlation_id,
            source_address=source_address,
        )
    return exhibit


def update_exhibit(
    exhibit_id: int,
    data: Mapping[str, Any],
    *,
    version: int,
    reason: str = "",
    confirm_slug_change: bool = False,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> ParentExhibit:
    values = parse_exhibit(data, creating=False)
    reason_text = validation.reason(reason, required=False)
    version = _require_version(version)
    if not isinstance(confirm_slug_change, bool):
        raise validation.field_error("confirm_slug_change", "Must be true or false.")
    pre = ParentExhibit.objects.filter(pk=exhibit_id).first()
    if pre is None:
        raise validation.not_found("There is no such exhibit.")
    slug_moving = "slug" in values and values["slug"] != pre.slug
    with transaction.atomic():
        stored = scope.lock_actor(actor.pk, roles={Role.ADMIN})  # G1
        exhibit = locks.lock_exhibit(exhibit_id, locks.UPDATE if slug_moving else locks.NO_KEY_UPDATE)  # G7
        if exhibit is None:
            raise validation.not_found("There is no such exhibit.")
        if exhibit.version != version:
            raise _stale(exhibit)
        if exhibit.archived_at is not None:
            raise validation.field_error("exhibit", "This exhibit is archived. Restore it first.")
        before = _exhibit_values(exhibit)
        confirmed = False
        if "slug" in values and values["slug"] != exhibit.slug:
            if ParentExhibit.objects.filter(slug=values["slug"]).exclude(pk=exhibit.pk).exists():
                raise validation.field_error("slug", slugs.SLUG_TAKEN)
            published = RegisterableEvent.objects.filter(
                parent_exhibit_id=exhibit.pk, first_published_at__isnull=False
            ).exists()
            if published:
                if not confirm_slug_change:
                    raise _slug_warning()
                if not reason_text:
                    raise validation.field_error("reason", slugs.CONFIRM_REASON_MESSAGE)
                confirmed = True
        for name, value in values.items():
            setattr(exhibit, name, value)
        changes = _changes(before, _exhibit_values(exhibit))
        if not changes:
            raise validation.invalid({}, validation.NO_CHANGE_MESSAGE)
        exhibit.version += 1
        integrity.guarded(lambda: exhibit.save())
        _record_exhibit(
            exhibit,
            "update",
            changes,
            actor=stored,
            reason=reason_text,
            correlation_id=correlation_id,
            source_address=source_address,
            **({"slug_change_confirmed": True} if confirmed else {}),
        )
    return exhibit


def _archive_flip(exhibit_id, *, version, reason, actor, correlation_id, source_address, archive: bool):
    verb = "archive" if archive else "restore"
    reason_text = validation.reason(
        reason, required=True, message=f"A reason is required to {verb} an exhibit."
    )
    version = _require_version(version)
    if not ParentExhibit.objects.filter(pk=exhibit_id).exists():
        raise validation.not_found("There is no such exhibit.")
    with transaction.atomic():
        stored = scope.lock_actor(actor.pk, roles={Role.ADMIN})  # G1
        exhibit = locks.lock_exhibit(exhibit_id, locks.NO_KEY_UPDATE)  # G7
        if exhibit is None:
            raise validation.not_found("There is no such exhibit.")
        if exhibit.version != version:
            raise _stale(exhibit)
        if (exhibit.archived_at is not None) == archive:
            raise validation.field_error(
                "exhibit", "This exhibit is already archived." if archive else "This exhibit is not archived."
            )
        if archive:
            live = RegisterableEvent.objects.filter(
                parent_exhibit_id=exhibit.pk, archived_at__isnull=True
            ).count()  # a new statement after the lock (C 4.3-3)
            if live:
                raise validation.field_error(
                    "events",
                    f"The exhibit still has {live} event(s). Archive them or move them elsewhere first.",
                )
            exhibit.archived_at, exhibit.archived_by = Now(), stored
        else:
            exhibit.archived_at = exhibit.archived_by = None
        exhibit.version += 1
        exhibit.save(update_fields=["archived_at", "archived_by", "version", "updated_at"])
        exhibit.refresh_from_db()
        _record_exhibit(
            exhibit,
            verb,
            [{"field": "archived", "before": not archive, "after": archive}],
            actor=stored,
            reason=reason_text,
            correlation_id=correlation_id,
            source_address=source_address,
        )
    return exhibit


def archive_exhibit(
    exhibit_id: int, *, version: int, reason: str, actor: Account, correlation_id, source_address=None
):
    return _archive_flip(
        exhibit_id,
        version=version,
        reason=reason,
        actor=actor,
        correlation_id=correlation_id,
        source_address=source_address,
        archive=True,
    )


def restore_exhibit(
    exhibit_id: int, *, version: int, reason: str, actor: Account, correlation_id, source_address=None
):
    return _archive_flip(
        exhibit_id,
        version=version,
        reason=reason,
        actor=actor,
        correlation_id=correlation_id,
        source_address=source_address,
        archive=False,
    )
