"""The event schedule (SRS FR-CFG-6, FR-CFG-7, FR-API-14; TB-05; plan §3.5, §6.3; E-7, E-12).

Slots are replaced as a whole by one `PUT` (`replace_schedule`): listed ids are updated, entries without an
id are inserted, missing ones are deleted. A slot is a festival day number, a start time, an optional end
time (null = "onwards", never fabricated) and an optional venue and note. Times are local wall-clock; the
instant is derived from the festival date in Asia/Kolkata (FR-DATA-20), so moving the festival rewrites no
slot. A slot cannot cross midnight: an overnight event is several slots.

An Admin may edit the schedule until ADMIN_FINALIZED; a scoped Event Coordinator only before LIVE
(`scope.require_schedule_edit`, SD-103 O-2, SD-106 (4)).

Locks (E-24, E-32): the actor `FOR SHARE` (G1); the requested day rows `FOR KEY SHARE`, ascending (G5, before
the event lock); the event `FOR NO KEY UPDATE` (G8); then the slot rows (G9). The rows the day lock returns
are compared with the days requested: a day that a festival shrink deleted while this request waited is a
clean `slots[i].day` refusal, never a foreign-key error (4.1 plan S-3, C 4.1-3).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import time
from typing import Any

from django.db import transaction

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.festival.models import MAX_FESTIVAL_DAYS, FestivalDay
from apps.festival.registry import clean_text

from . import lifecycle, locks, scope, validation
from .config_versions import bump_version
from .models import RegisterableEvent, ScheduleSlot

MAX_SLOTS = 50
MAX_VENUE = 200
MAX_NOTE = 300
SLOT_KEYS = frozenset({"id", "day", "start", "end", "venue", "note"})
NO_DAYS_MESSAGE = "Set the festival dates first."


@dataclass(frozen=True)
class SlotInput:
    id: int | None
    day: int
    starts_at: time
    ends_at: time | None
    venue: str | None
    note: str | None

    @property
    def shape(self) -> tuple:
        return (self.day, self.starts_at, self.ends_at, self.venue, self.note)

    def as_json(self, slot_id: int | None = None) -> dict[str, Any]:
        return {
            "id": slot_id if slot_id is not None else self.id,
            "day": self.day,
            "start": validation.clock_text(self.starts_at),
            "end": validation.clock_text(self.ends_at),
            "venue": self.venue,
            "note": self.note,
        }


def slot_json(slot: ScheduleSlot) -> dict[str, Any]:
    return {
        "id": slot.pk,
        "day": slot.day_id,
        "start": validation.clock_text(slot.starts_at),
        "end": validation.clock_text(slot.ends_at),
        "venue": slot.venue,
        "note": slot.note,
    }


def parse_slots(raw: Any) -> list[SlotInput]:
    """The shape and values of the `slots` list (§9). No database, no lock."""
    if not isinstance(raw, list):
        raise validation.field_error("slots", "Must be a list.")
    if len(raw) > MAX_SLOTS:
        raise validation.field_error("slots", f"At most {MAX_SLOTS} slots.")
    problems = validation.Problems()
    slots: list[SlotInput | None] = []
    for index, entry in enumerate(raw):
        where = f"slots[{index}]"
        if not isinstance(entry, dict):
            problems.add(where, "Must be an object.")
            slots.append(None)
            continue
        for name in sorted(set(entry) - SLOT_KEYS):
            problems.add(f"{where}.{name}", validation.NOT_ACCEPTED)
        slot_id = problems.run(
            validation.integer,
            f"{where}.id",
            entry.get("id"),
            low=1,
            high=validation.MAX_STORABLE,
            nullable=True,
        )
        day = problems.run(
            validation.integer, f"{where}.day", entry.get("day"), low=1, high=MAX_FESTIVAL_DAYS
        )
        start = problems.run(validation.clock, f"{where}.start", entry.get("start"))
        end = None
        if entry.get("end") is not None:
            end = problems.run(validation.clock, f"{where}.end", entry["end"])
            if end is not None and start is not None and end <= start:
                problems.add(
                    f"{where}.end", "Must be later than the start (an overnight session is two slots)."
                )
        venue = note = None
        if entry.get("venue") is not None:
            venue = problems.run(clean_text, f"{where}.venue", entry["venue"], max_length=MAX_VENUE)
        if entry.get("note") is not None:
            note = problems.run(clean_text, f"{where}.note", entry["note"], max_length=MAX_NOTE)
        if day is None or start is None:
            slots.append(None)
        else:
            slots.append(SlotInput(slot_id, day, start, end, venue, note))
    seen_shapes: dict[tuple, int] = {}
    seen_ids: dict[int, int] = {}
    for index, slot in enumerate(slots):
        if slot is None:
            continue
        if slot.shape in seen_shapes:
            problems.add(f"slots[{index}]", f"Duplicate of slots[{seen_shapes[slot.shape]}].")
        seen_shapes.setdefault(slot.shape, index)
        if slot.id is not None:
            if slot.id in seen_ids:
                problems.add(f"slots[{index}].id", f"Listed twice (also slots[{seen_ids[slot.id]}]).")
            seen_ids.setdefault(slot.id, index)
    problems.check()
    return [slot for slot in slots if slot is not None]


def day_reference_check(day_numbers: Sequence[int]) -> dict[int, list[str]]:
    """4.1's hook (`festival.days.register_day_reference_check`): for each festival day about to be removed,
    the titles of the events that have a slot on it. A new statement; it takes no lock."""
    rows = (
        ScheduleSlot.objects.filter(day_id__in=list(day_numbers))
        .values_list("day_id", "event__title")
        .distinct()
        .order_by("day_id", "event__title")
    )
    found: dict[int, list[str]] = {}
    for day, title in rows:
        found.setdefault(day, []).append(title)
    return found


def replace_schedule(
    event_id: int,
    slots: Any,
    *,
    version: int,
    actor: Account,
    reason: str = "",
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> RegisterableEvent:
    wanted = parse_slots(slots)
    reason_text = validation.reason(reason, required=False)
    if isinstance(version, bool) or not isinstance(version, int):
        raise validation.field_error("version", "Must be a whole number.")
    pre = RegisterableEvent.objects.filter(pk=event_id).first()
    if pre is None:
        raise validation.not_found("There is no such event.")
    scope.require_schedule_edit(
        actor, pre
    )  # unlocked: a request that can only fail never queues behind locks
    days = sorted({slot.day for slot in wanted})
    with transaction.atomic():
        stored = scope.lock_actor(actor.pk)  # G1
        found_days = set(locks.lock_days_key_share(days))  # G5, before G8
        event = locks.lock_event(event_id)  # G8
        if event is None:
            raise validation.not_found("There is no such event.")
        scope.require_schedule_edit(stored, event)  # again, under the locks, on the re-read actor
        if event.version != version:
            raise validation.field_error("version", f"The current version is {event.version}.", status=409)
        lifecycle.require_editable(event)
        missing = [i for i, slot in enumerate(wanted) if slot.day not in found_days]
        if missing:
            none_exist = not FestivalDay.objects.exists()
            raise validation.invalid(
                {
                    f"slots[{i}].day": NO_DAYS_MESSAGE
                    if none_exist
                    else f"Day {wanted[i].day} no longer exists. Reload the festival days."
                    for i in missing
                }
            )
        current = {slot.pk: slot for slot in ScheduleSlot.objects.filter(event_id=event.pk)}  # G9
        unknown = [i for i, slot in enumerate(wanted) if slot.id is not None and slot.id not in current]
        if unknown:
            raise validation.invalid({f"slots[{i}].id": "No such slot on this event." for i in unknown})
        before = [slot_json(s) for s in sorted(current.values(), key=_order)]
        keep = {slot.id for slot in wanted if slot.id is not None}
        changed = False
        removed = [pk for pk in current if pk not in keep]
        if removed:
            ScheduleSlot.objects.filter(pk__in=removed).delete()
            changed = True
        to_insert: list[ScheduleSlot] = []
        for slot in wanted:
            if slot.id is None:
                to_insert.append(
                    ScheduleSlot(
                        event=event,
                        day_id=slot.day,
                        starts_at=slot.starts_at,
                        ends_at=slot.ends_at,
                        venue=slot.venue,
                        note=slot.note,
                    )
                )
                continue
            row = current[slot.id]
            if (row.day_id, row.starts_at, row.ends_at, row.venue, row.note) != slot.shape:
                row.day_id, row.starts_at, row.ends_at = slot.day, slot.starts_at, slot.ends_at
                row.venue, row.note = slot.venue, slot.note
                row.save(update_fields=["day", "starts_at", "ends_at", "venue", "note", "updated_at"])
                changed = True
        if to_insert:
            ScheduleSlot.objects.bulk_create(to_insert)
            changed = True
        if not changed:
            raise validation.field_error("slots", validation.NO_CHANGE_MESSAGE)
        bump_version(event)
        after = [
            slot_json(s)
            for s in ScheduleSlot.objects.filter(event_id=event.pk).order_by("day", "starts_at", "pk")
        ]
        audit.record(
            AuditAction.EVENT_CHANGED,
            actor=stored,
            correlation_id=correlation_id,
            target=("event", str(event.pk)),
            event_ref=event.ref,
            reason=reason_text,
            source_address=source_address,
            metadata={
                "operation": "schedule",
                "changes": [{"field": "slots", "before": before, "after": after}],
            },
        )
    return event


def _order(slot: ScheduleSlot) -> tuple:
    return (slot.day_id, slot.starts_at, slot.pk)
