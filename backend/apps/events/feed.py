"""The public event feed and schedule (SRS §15.3, FR-API-13 to 15, FR-API-18; slice 4.2b EF-1 to EF-14).

Every function here runs inside `public_content.public_json`'s `read_snapshot()` (TD-36), so a body is one
committed state, and takes no row, advisory or explicit lock (EF-14): a public read never waits on, or blocks,
4.6a's capacity lock on the event row. Bulk reads keep the query count constant.

One predicate decides what is public: `events.public.publicly_visible` (EF-2). The list, the detail (an alias
included), the schedule, the prerequisite references and the exhibit list all use it, so nothing public names
a DRAFT or archived event. The payload is written separately from the Admin one on purpose: it carries no
database id, no staff, no counter other than `places_remaining`, and no version or timestamp of the record
(EF-3, FR-API-18). `id` is the event's `ref`.

Text is plain except the event and exhibit `description`, which are Markdown source (SD-108 (2), SD-113). An
empty list in `eligibility` means no restriction (L-5); `years` and `programmes` are null for no restriction.
`prior_events` lists only announced (publicly visible) prerequisites, so `[]` does not prove the event has
no prerequisite: a hidden one is left out with no marker (EF-6, K-3).
Operational notes are comments, not docstrings, on the public views (DRF publishes docstrings through
OPTIONS)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import F, QuerySet
from django.utils import timezone

from apps.core.errors import ApiError, ErrorCode
from apps.core.public_content import PublicPagination
from apps.festival import days as festival_days
from apps.festival.models import PlatformSettings
from apps.festival.registry import ValueProblems

from . import eligibility, lifecycle, slugs, validation
from .models import (
    EventEligibleCampus,
    EventOption,
    EventPrerequisite,
    EventState,
    ParentExhibit,
    RegisterableEvent,
    ScheduleSlot,
)
from .public import publicly_visible, resolve_public_slug

NOT_FOUND_MESSAGE = "There is no such event."


def after_events_read() -> None:
    """Called inside the body build, after the first read of the events. A no-op; the committed test
    replaces it to look at the transaction the body is built in (4.2b M-2)."""


def _not_found() -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE, status=404)


def _visible_events() -> QuerySet[RegisterableEvent]:
    return publicly_visible(RegisterableEvent.objects.all())


def _local_iso(moment: datetime | None) -> str | None:
    return None if moment is None else timezone.localtime(moment).isoformat()


def _festival_start() -> date | None:
    return PlatformSettings.objects.values_list("festival_start_date", flat=True).get(pk=1)


# --- slots ----------------------------------------------------------------------------------------------


def _slot_date(festival_start: date | None, day: int) -> date | None:
    return None if festival_start is None else festival_start + timedelta(days=day - 1)


def _instant(day_date: date | None, clock: time | None) -> str | None:
    """An ISO 8601 instant in the festival time zone (EF-7); null when there is no clock time ("onwards")."""
    if day_date is None or clock is None:
        return None
    return datetime.combine(day_date, clock, tzinfo=ZoneInfo(settings.TIME_ZONE)).isoformat()


def _slot_order(slot: ScheduleSlot) -> tuple:
    """Day, start, end (nulls last), venue, note (§4.3)."""
    return (
        slot.day_id,
        slot.starts_at,
        slot.ends_at is None,
        slot.ends_at or time.min,
        slot.venue is None,
        slot.venue or "",
        slot.note is None,
        slot.note or "",
    )


def _slot_times(slot: ScheduleSlot, festival_start: date | None) -> dict[str, Any]:
    day_date = _slot_date(festival_start, slot.day_id)
    return {
        "start": validation.clock_text(slot.starts_at),
        "end": validation.clock_text(slot.ends_at),
        "starts_at": _instant(day_date, slot.starts_at),
        "ends_at": _instant(day_date, slot.ends_at),
        "venue": slot.venue,
        "note": slot.note,
    }


def _event_slot(slot: ScheduleSlot, festival_start: date | None) -> dict[str, Any]:
    day_date = _slot_date(festival_start, slot.day_id)
    times = _slot_times(slot, festival_start)
    return {
        "day": slot.day_id,
        "date": None if day_date is None else day_date.isoformat(),
        **times,
    }


# --- the event object (§4.2) ------------------------------------------------------------------------------


def _places_remaining(event: RegisterableEvent) -> int | None:
    if event.capacity_limit is None:
        return None
    return max(0, event.capacity_limit - event.places_taken - event.places_reserved)


def _years(event: RegisterableEvent) -> list[str] | None:
    if event.eligible_years is None:
        return None
    return list(eligibility._order_years(event.eligible_years))


def _participant_types(event: RegisterableEvent) -> list[str]:
    return list(eligibility.types_of(event.allow_nmims, event.allow_external))


def public_events(events: list[RegisterableEvent], *, now: datetime) -> list[dict[str, Any]]:
    """The public objects of `events` (all publicly visible), in the order given. One bulk read each for the
    slots, the campus names, the prerequisites and the festival start date."""
    ids = [event.pk for event in events]
    festival_start = _festival_start()
    slots: dict[int, list[ScheduleSlot]] = defaultdict(list)
    for slot in ScheduleSlot.objects.filter(event_id__in=ids):
        slots[slot.event_id].append(slot)
    campuses: dict[int, list[str]] = defaultdict(list)
    for event_id, name in EventEligibleCampus.objects.filter(event_id__in=ids).values_list(
        "event_id", "campus__name"
    ):
        campuses[event_id].append(name)
    prior: dict[int, list[dict[str, Any]]] = defaultdict(list)
    prerequisites = EventPrerequisite.objects.filter(
        event_id__in=ids,
        required_event__in=_visible_events(),  # a hidden prerequisite is left out (EF-6)
    ).values_list("event_id", "required_event__ref", "required_event__slug", "required_event__title")
    for event_id, ref, slug, title in prerequisites:
        prior[event_id].append({"id": ref, "slug": slug, "title": title})
    options: dict[int, list[dict[str, str]]] = defaultdict(list)  # CK-20: active options, shown in order
    for event_id, title in (
        EventOption.objects.filter(event_id__in=ids, is_active=True)
        .order_by("display_order", "title", "id")
        .values_list("event_id", "title")
    ):
        options[event_id].append({"title": title})
    return [
        _public_event(
            event,
            options=options[event.pk],
            slots=sorted(slots[event.pk], key=_slot_order),
            campuses=sorted(campuses[event.pk]),
            prior_events=sorted(prior[event.pk], key=lambda p: (p["title"], p["id"])),
            festival_start=festival_start,
            now=now,
        )
        for event in events
    ]


def _public_event(
    event: RegisterableEvent,
    *,
    options: list[dict[str, str]],
    slots: list[ScheduleSlot],
    campuses: list[str],
    prior_events: list[dict[str, Any]],
    festival_start: date | None,
    now: datetime,
) -> dict[str, Any]:
    exhibit = event.parent_exhibit
    # An archived exhibit is hidden defensively (4.2b nit; the service's E-33 rule already prevents the case).
    shown = exhibit if exhibit is not None and exhibit.archived_at is None else None
    return {
        "id": event.ref,
        "slug": event.slug,
        "parent_exhibit": None if shown is None else {"slug": shown.slug, "title": shown.title},
        "title": event.title,
        "organising_club": event.organising_club,
        "category": None if event.category is None else event.category.name,
        "description": event.description,
        "participation_mode": event.participation_mode,
        "min_team_size": event.min_team_size,
        "max_team_size": event.max_team_size,
        "fee_type": event.fee_type,
        "fee_amount": event.fee_amount,
        "capacity": event.capacity_limit,
        "places_remaining": _places_remaining(event),
        "base_coin_reward": event.base_coin_reward,
        "option_required": event.option_required,  # 4.6a1 CK-20 (additive)
        "options": options,
        "slots": [_event_slot(slot, festival_start) for slot in slots],
        "eligibility": {
            "participant_types": _participant_types(event),
            "years": _years(event),
            "campuses": campuses,
            "programmes": None if event.eligible_programmes is None else list(event.eligible_programmes),
            "prior_events": prior_events,
        },
        "registration_state": event.state,
        # 4.6d1 RL-20 (additive): a cancelled event stays listed, flagged; its reason is never public.
        "cancelled": event.cancelled_at is not None,
        # EF-4: advisory. No timer moves the state (SD-103 O-3), so both are checked.
        "registration_open": event.cancelled_at is None
        and event.state == EventState.REGISTRATION_OPEN
        and lifecycle.registration_window_open(event, now),
        "registration_opens_at": _local_iso(event.registration_opens_at),
        "registration_closes_at": _local_iso(event.registration_closes_at),
        "roster_lock_at": _local_iso(event.roster_lock_at),
    }


# --- the list (EF-8) --------------------------------------------------------------------------------------


def _exhibit_order() -> tuple:
    return (
        F("parent_exhibit__display_order").asc(nulls_last=True),
        F("parent_exhibit__title").asc(nulls_last=True),
        F("parent_exhibit__slug").asc(nulls_last=True),
        "title",
        "slug",
    )


def _visible_exhibits() -> list[dict[str, Any]]:
    """Every exhibit that is not archived and holds at least one publicly visible event (EF-2)."""
    rows = (
        ParentExhibit.objects.filter(
            archived_at__isnull=True, pk__in=_visible_events().values("parent_exhibit_id")
        )
        .order_by("display_order", "title", "slug")
        .values("slug", "title", "description")
    )
    return [dict(row) for row in rows]


def event_list(request, view) -> dict[str, Any]:
    queryset = _visible_events().select_related("parent_exhibit", "category").order_by(*_exhibit_order())
    paginator = PublicPagination()
    page = list(paginator.paginate_queryset(queryset, request, view=view))
    body = paginator.body(public_events(page, now=timezone.now()))
    body["exhibits"] = _visible_exhibits()
    after_events_read()  # M-2: after every read of the body
    return body


# --- the detail (EF-9) ------------------------------------------------------------------------------------


def event_detail(slug: str) -> dict[str, Any]:
    try:
        slugs.parse("slug", slug)
    except ValueProblems:
        raise _not_found() from None  # L-3: never a 500, and the same answer as an unknown slug
    event = resolve_public_slug(slug, select_related=("parent_exhibit", "category"))
    if event is None:
        raise _not_found()
    body = {"event": public_events([event], now=timezone.now())[0]}
    after_events_read()  # M-2: after every read of the body
    return body


# --- the schedule (EF-10) ---------------------------------------------------------------------------------


def schedule() -> dict[str, Any]:
    row = PlatformSettings.objects.get(pk=1)
    start, end = row.festival_start_date, row.festival_end_date
    entries = festival_days.day_entries(start, end, festival_days.stored_labels())
    slots = list(
        ScheduleSlot.objects.filter(event__in=_visible_events())
        .select_related("event", "event__category")
        # L-6: only what the schedule shows, so an event's description is never loaded per slot.
        .only(
            "event",
            "day",
            "starts_at",
            "ends_at",
            "venue",
            "note",
            "event__ref",
            "event__slug",
            "event__title",
            "event__category",
            "event__category__name",
        )
    )
    by_day: dict[int, list[ScheduleSlot]] = defaultdict(list)
    for slot in slots:
        by_day[slot.day_id].append(slot)

    def order(slot: ScheduleSlot) -> tuple:
        # §4.3: start, end (nulls last), event title, event slug, venue, note.
        return (
            slot.starts_at,
            slot.ends_at is None,
            slot.ends_at or time.min,
            slot.event.title,
            slot.event.slug,
            slot.venue is None,
            slot.venue or "",
            slot.note is None,
            slot.note or "",
        )

    def entry(slot: ScheduleSlot) -> dict[str, Any]:
        event = slot.event
        category = None if event.category is None else event.category.name
        return {
            **_slot_times(slot, start),
            "event": {"id": event.ref, "slug": event.slug, "title": event.title, "category": category},
        }

    body = {
        "provisional": row.provisional_timings,
        "days": [
            {
                "day": e["day"],
                "label": e["label"],
                "date": e["date"],
                "slots": [entry(slot) for slot in sorted(by_day.get(e["day"], []), key=order)],
            }
            for e in entries
        ],
    }
    after_events_read()  # M-2: after every read of the body
    return body
