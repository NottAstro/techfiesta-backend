"""Request bodies and response payloads of the events API (plan §6.2, §6.3).

The write endpoints take the whole JSON object and hand the event or exhibit fields to the service, which
refuses any name it does not know ("This field is not accepted.", FR-CFG-8: no editorial field exists). The
control names of an endpoint (`version`, `reason`, ...) are split off here. Every response body is built by
one function from one consistent read (`read_snapshot()` in the view), so a body never mixes two states.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import timedelta
from typing import Any

from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.festival.models import PlatformSettings

from . import eligibility, schedule, staff, validation
from .models import (
    EventOption,
    EventStaffAssignment,
    ParentExhibit,
    RegisterableEvent,
    ScheduleSlot,
    StaffKind,
)


def json_body(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise validation.invalid({}, "The request body must be a JSON object.")
    return data


def split(data: Any, control: Collection[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(control values, everything else) of a JSON object body."""
    body = json_body(data)
    return {k: body[k] for k in control if k in body}, {k: v for k, v in body.items() if k not in control}


def required(control: Mapping[str, Any], *names: str) -> None:
    missing = {name: "This field is required." for name in names if name not in control}
    if missing:
        raise validation.invalid(missing)


def local_iso(moment) -> str | None:
    return None if moment is None else timezone.localtime(moment).isoformat()


# --- Exhibits ----------------------------------------------------------------------------------------------


def exhibit_payload(exhibit: ParentExhibit, *, event_count: int | None = None) -> dict[str, Any]:
    if event_count is None:
        event_count = exhibit.events.filter(archived_at__isnull=True).count()
    return {
        "id": exhibit.pk,
        "title": exhibit.title,
        "slug": exhibit.slug,
        "description": exhibit.description,
        "display_order": exhibit.display_order,
        "version": exhibit.version,
        "archived_at": local_iso(exhibit.archived_at),
        "event_count": event_count,
        "created_at": local_iso(exhibit.created_at),
        "updated_at": local_iso(exhibit.updated_at),
    }


# --- Events ------------------------------------------------------------------------------------------------


def _places_remaining(event: RegisterableEvent) -> int | None:
    if event.capacity_limit is None:
        return None
    return event.capacity_limit - event.places_taken - event.places_reserved


def _exhibit_ref(event: RegisterableEvent) -> dict[str, Any] | None:
    exhibit = event.parent_exhibit
    return None if exhibit is None else {"id": exhibit.pk, "title": exhibit.title, "slug": exhibit.slug}


def _category_ref(event: RegisterableEvent) -> dict[str, Any] | None:
    category = event.category
    if category is None:
        return None
    return {"id": category.pk, "name": category.name, "is_active": category.is_active}


def event_summary(event: RegisterableEvent) -> dict[str, Any]:
    """One row of the list: what the Events screen shows (§13)."""
    return {
        "id": event.pk,
        "ref": event.ref,
        "slug": event.slug,
        "title": event.title,
        "exhibit": _exhibit_ref(event),
        "category": _category_ref(event),
        "state": event.state,
        "archived_at": local_iso(event.archived_at),
        "cancelled_at": local_iso(event.cancelled_at),  # 4.6d1: the portal hides "Cancel event" once set
        "participation_mode": event.participation_mode,
        "requires_sidequest_linkage": event.requires_sidequest_linkage,  # the portal's grant scope picker
        "capacity_limit": event.capacity_limit,
        "places_taken": event.places_taken,
        "places_reserved": event.places_reserved,
        "places_remaining": _places_remaining(event),
        "registration_opens_at": local_iso(event.registration_opens_at),
        "registration_closes_at": local_iso(event.registration_closes_at),
        "version": event.version,
    }


def option_payload(option: EventOption) -> dict[str, Any]:
    return {
        "id": option.pk,
        "title": option.title,
        "display_order": option.display_order,
        "is_active": option.is_active,
    }


def slot_payload(slot: ScheduleSlot, festival_start) -> dict[str, Any]:
    body = schedule.slot_json(slot)
    # The date is derived from the festival start and the day number (FR-DATA-20); a slot references a day
    # row, which exists only while both dates are set, so it is never null (§3.5).
    body["date"] = (
        None if festival_start is None else (festival_start + timedelta(days=slot.day_id - 1)).isoformat()
    )
    return {k: body[k] for k in ("id", "day", "date", "start", "end", "venue", "note")}


def assignment_payload(
    assignment: EventStaffAssignment, *, with_email: bool, with_removal: bool = False
) -> dict[str, Any]:
    account: Account = assignment.account
    body: dict[str, Any] = {
        "assignment_id": assignment.pk,
        "account_id": account.pk,
        "name": account.full_name,
        "kind": assignment.kind,
        "assigned_at": local_iso(assignment.assigned_at),
        "effective": staff.is_effective(assignment, account),
    }
    if with_email:
        body["email"] = account.email
    if with_removal:
        body["removed_at"] = local_iso(assignment.removed_at)
    return body


def staff_entry(assignment: EventStaffAssignment, viewer: Account, *, with_removal: bool = False) -> dict:
    """An Admin sees every field. A Coordinator sees Volunteers in full (they assign and remove them,
    FR-REG-25) and every other assigned staff member by name and kind only (plan 6.2; TD-40, 4.3 review L-3:
    `effective` would tell a Coordinator that a co-Coordinator was suspended or demoted)."""
    if viewer.role == Role.ADMIN:
        return assignment_payload(assignment, with_email=True, with_removal=with_removal)
    if assignment.kind == StaffKind.VOLUNTEER:
        return assignment_payload(assignment, with_email=False, with_removal=with_removal)
    return {"name": assignment.account.full_name, "kind": assignment.kind}


def event_payload(event_id: int, viewer: Account) -> dict[str, Any]:
    """The full representation (§6.2). A Coordinator's is the same, read-only, without staff emails."""
    event = RegisterableEvent.objects.select_related("parent_exhibit", "category").get(pk=event_id)
    config = eligibility.load(event)
    festival_start = PlatformSettings.objects.values_list("festival_start_date", flat=True).get(pk=1)
    slots = ScheduleSlot.objects.filter(event_id=event.pk).order_by("day_id", "starts_at", "pk")
    options = EventOption.objects.filter(event_id=event.pk).order_by("display_order", "pk")
    return {
        "id": event.pk,
        "ref": event.ref,
        "slug": event.slug,
        "title": event.title,
        "exhibit": _exhibit_ref(event),
        "category": _category_ref(event),
        "organising_club": event.organising_club,
        "description": event.description,
        "participation_mode": event.participation_mode,
        "min_team_size": event.min_team_size,
        "max_team_size": event.max_team_size,
        "fee_type": event.fee_type,
        "fee_amount": event.fee_amount,
        "capacity_limit": event.capacity_limit,
        "places_taken": event.places_taken,
        "places_reserved": event.places_reserved,
        "places_remaining": _places_remaining(event),
        "base_coin_reward": event.base_coin_reward,
        "winner_coin_reward": event.winner_coin_reward,
        "registration_opens_at": local_iso(event.registration_opens_at),
        "registration_closes_at": local_iso(event.registration_closes_at),
        "roster_lock_at": local_iso(event.roster_lock_at),
        "state": event.state,
        "first_published_at": local_iso(event.first_published_at),
        "archived_at": local_iso(event.archived_at),
        "cancelled_at": local_iso(event.cancelled_at),  # 4.6d1 (ED-10): the terminal marker
        "cancel_reason": event.cancel_reason,
        "cancellation_completed_at": local_iso(event.cancellation_completed_at),
        "requires_sidequest_linkage": event.requires_sidequest_linkage,
        "option_required": event.option_required,
        "options": [option_payload(o) for o in options],
        "eligibility": config.as_json(),
        "slots": [slot_payload(s, festival_start) for s in slots],
        "staff": [staff_entry(a, viewer) for a in staff.assignments_of(event.pk)],
        "config_version": event.config_version,
        "version": event.version,
        "created_at": local_iso(event.created_at),
        "updated_at": local_iso(event.updated_at),
    }
