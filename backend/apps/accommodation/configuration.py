"""The accommodation settings (AC-2; FR-ACM-10, FR-ACM-11): reading them and the Admin's change.

The settings row is the capacity mutex (G11a): every submission, settings change and preference change takes
it
`FOR NO KEY UPDATE` before it reads or counts. Applications stay CLOSED until an Admin sets the values:
nothing
here is invented (ED-C5 and the institutional values of the product design section 4).

4.13d (owner, 17 December 2026): no payment and no amount, so no charge and no hold. Places are limited per
gender option (persons), and the Admin chooses which university campuses are eligible.
"""

from __future__ import annotations

import unicodedata
import uuid
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.db.models.functions import Now

from apps.accounts.models import Account, ParticipantType
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.errors import ApiError
from apps.events import validation as ev
from apps.festival.models import RETENTION_FLOOR_DAYS, Campus, PlatformSettings
from apps.festival.registry import ValueProblems

from . import clock, locks
from .errors import conflict, invalid_many
from .models import Application, GenderOption, Settings
from .types import (
    HOLDING_STATES,
    MAX_INSTRUCTIONS,
    MAX_NIGHTS,
    ClosedReason,
)
from .validation import day

MAX_CAMPUSES = 100
INTAKE_MODES = ("CLOSED", "REQUESTS", "BOOKING")  # ED-34; the default is CLOSED
EDITABLE = (
    "intake_mode",
    "privacy_approval_ref",
    "welfare_retention_days",
    "first_night",
    "last_night",
    "opens_at",
    "closes_at",
    "nmims_eligible",
    "eligible_campus_ids",
    "instructions",
    "review_required",
)
AUDIT_TARGET = ("accommodation_settings", "1")


def read() -> Settings:
    return Settings.objects.get(pk=1)


def _people(states: tuple[str, ...], gender: str | None = None) -> int:
    rows = Application.objects.filter(state__in=states)
    if gender is not None:
        rows = rows.filter(gender_id=gender)
    return int(rows.aggregate(total=Sum("occupant_count"))["total"] or 0)


def held_places(gender: str | None = None) -> int:
    return _people(tuple(s.value for s in HOLDING_STATES), gender)


def booked_places() -> int:
    """People on applications decided in their favour (PAID is a historic state)."""
    return _people(("PAID", "CONFIRMED", "COMPLETED"))


def free_places(options: list[GenderOption]) -> dict[str, int]:
    """Places left per option, in persons; an option without a limit has none."""
    return {o.code: max((o.capacity or 0) - held_places(o.code), 0) for o in options}


def active_options() -> list[GenderOption]:
    return list(GenderOption.objects.filter(active=True).order_by("display_order", "code"))


def booking_blockers(row: Settings, *, options: list[GenderOption]) -> list[str]:
    """What still stops BOOKING from opening (ED-34, ED-33 launch gate, ED-C5, FR-ACM-10). Fail-closed: the
    institutional values are never invented, so each one is a blocker until an Admin sets it."""
    blockers = []
    if not options:
        blockers.append("NO_GENDER_OPTIONS")
    if not (row.privacy_approval_ref or "").strip():
        blockers.append("PRIVACY_APPROVAL_UNSET")
    if row.welfare_retention_days is None:
        blockers.append("RETENTION_UNSET")
    if row.first_night is None:
        blockers.append("NIGHTS_UNSET")
    if row.opens_at is None or row.closes_at is None:
        blockers.append("WINDOW_UNSET")
    if any(o.capacity is None for o in options):
        blockers.append("CAPACITY_UNSET")
    return blockers


def requests_blockers(row: Settings) -> list[str]:
    """What stops REQUESTS from opening (CADO-06): PR #4's request form also collects medical, accessibility
    and emergency-contact text, so it needs the same privacy approval and retention period as BOOKING."""
    blockers = []
    if not (row.privacy_approval_ref or "").strip():
        blockers.append("PRIVACY_APPROVAL_UNSET")
    if row.welfare_retention_days is None:
        blockers.append("RETENTION_UNSET")
    return blockers


def closed_reason(row: Settings, *, now: datetime, options: list[GenderOption]) -> str | None:
    """Why applications are not accepted right now, or None when they are (FR-ACM-10)."""
    if row.intake_mode != "BOOKING" or booking_blockers(row, options=options):
        return ClosedReason.NOT_OPEN
    if row.opens_at is not None and now < row.opens_at:
        return ClosedReason.NOT_YET_OPEN
    if row.closes_at is not None and now >= row.closes_at:
        return ClosedReason.CLOSED
    if not any(free_places(options).values()):
        return ClosedReason.FULL
    return None


def is_eligible(account: Account, row: Settings) -> bool:
    """FR-ACM-11 and 4.13d: external participants always; a university student only when the Admin allows it
    and has chosen the student's campus. A campus typed under "Other" is on no list, so it is not eligible."""
    if account.participant_type == ParticipantType.EXTERNAL:
        return True
    return (
        account.participant_type == ParticipantType.NMIMS
        and row.nmims_eligible
        and account.campus_id in row.eligible_campus_ids
    )


def covered(row: Settings) -> dict[str, Any] | None:
    if row.first_night is None or row.last_night is None:
        return None
    return {
        "first_night": row.first_night.isoformat(),
        "last_night": row.last_night.isoformat(),
        "nights": (row.last_night - row.first_night).days + 1,
    }


# --- The Admin's change
# --------------------------------------------------------------------------------------


def _parse(data: Mapping[str, Any]) -> dict[str, Any]:
    errors: dict[str, str] = {}
    values: dict[str, Any] = {}

    def run(name: str, parse):
        try:
            values[name] = parse()
        except ValueProblems as problem:
            errors.update(problem.errors)

    for name, raw in data.items():
        if name == "intake_mode":
            run(name, lambda name=name, raw=raw: ev.choice(name, raw, INTAKE_MODES))
        elif name == "privacy_approval_ref":
            if (
                not isinstance(raw, str)
                or len(raw.strip()) > 200
                or any(unicodedata.category(ch).startswith("C") for ch in raw)
            ):
                errors[name] = "Text of at most 200 characters, no control characters."
            else:
                values[name] = raw.strip()
        elif name == "welfare_retention_days":
            run(
                name,
                lambda name=name, raw=raw: ev.integer(
                    name, raw, low=RETENTION_FLOOR_DAYS, high=3650, nullable=True
                ),
            )
        elif name in ("nmims_eligible", "review_required"):
            run(name, lambda name=name, raw=raw: ev.boolean(name, raw))
        elif name == "eligible_campus_ids":
            if (
                not isinstance(raw, list)
                or len(raw) > MAX_CAMPUSES
                or any(type(item) is not int or not 0 < item < 2**63 for item in raw)
                or Campus.objects.filter(pk__in=raw).count() != len(set(raw))
            ):
                errors[name] = "Choose campuses from the campus list."
            else:
                values[name] = sorted(set(raw))
        elif name in ("first_night", "last_night"):
            if raw is None:
                values[name] = None
            else:
                try:
                    values[name] = day(name, raw)
                except ApiError as exc:
                    errors.update(exc.errors)
        elif name in ("opens_at", "closes_at"):
            run(name, lambda name=name, raw=raw: ev.instant(name, raw))
        elif name == "instructions":
            run(name, lambda name=name, raw=raw: ev.markdown(name, raw, max_length=MAX_INSTRUCTIONS))
    if errors:
        raise invalid_many(errors)
    return values


def _check_calendar(first: date | None, last: date | None) -> dict[str, str]:
    errors: dict[str, str] = {}
    if (first is None) != (last is None):
        errors["first_night"] = "Set both the first and the last night, or neither."
        return errors
    if first is None:
        return errors
    if first > last:
        errors["last_night"] = "Must not be before the first night."
    elif (last - first).days + 1 > MAX_NIGHTS:
        errors["last_night"] = f"At most {MAX_NIGHTS} nights."
    festival = PlatformSettings.objects.only("festival_start_date", "festival_end_date").get()
    if festival.festival_start_date and first < festival.festival_start_date - timedelta(days=1):
        errors["first_night"] = "Must not be earlier than the day before the festival starts."
    if festival.festival_end_date and last > festival.festival_end_date:
        errors["last_night"] = "Must not be after the festival's last day."
    return errors


def _jsonable(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date | datetime) else value


def update_settings(
    *, actor: Account, changes: Mapping[str, Any], version: int, reason: str, correlation_id: uuid.UUID
) -> Settings:
    """Change the settings under the settings lock, with a stale-`version` check and a mandatory reason."""
    parsed = _parse(changes)
    if not parsed:
        raise invalid_many({"changes": ev.NO_CHANGE_MESSAGE})

    def attempt() -> Settings:
        with transaction.atomic():
            locks.lock_accounts([], actor_id=actor.pk)  # G1: the Admin `FOR SHARE`
            locks.lock_settings()  # G11a
            row = read()
            if row.version != version:
                raise conflict("version", "The settings changed since you loaded them. Reload and try again.")
            merged = {name: parsed.get(name, getattr(row, name)) for name in EDITABLE}
            calendar = _check_calendar(merged["first_night"], merged["last_night"])
            if merged["opens_at"] and merged["closes_at"] and merged["opens_at"] >= merged["closes_at"]:
                calendar["closes_at"] = "Must be after the opening time."
            if calendar:
                raise invalid_many(calendar)
            actual = {n: v for n, v in parsed.items() if getattr(row, n) != v}
            if not actual:
                raise invalid_many({"changes": ev.NO_CHANGE_MESSAGE})
            options = active_options()
            if merged["intake_mode"] == "REQUESTS":
                blockers = requests_blockers(Settings(**merged))
                if blockers:
                    raise conflict("intake_mode", "REQUESTS cannot open yet: " + ", ".join(blockers) + ".")
            if merged["intake_mode"] == "BOOKING":
                blockers = booking_blockers(Settings(**merged), options=options)
                if blockers:
                    raise conflict("intake_mode", "BOOKING cannot open yet: " + ", ".join(blockers) + ".")
            before = {n: _jsonable(getattr(row, n)) for n in actual}
            try:
                with transaction.atomic():
                    Settings.objects.filter(pk=1).update(
                        **actual, version=row.version + 1, updated_at=Now(), updated_by=actor
                    )
            except IntegrityError as exc:
                if _constraint(exc) in (
                    "accommodation_open_needs_gender",
                    "accommodation_settings_booking_complete",
                    "accommodation_settings_requests_complete",
                ):
                    raise conflict("intake_mode", "BOOKING cannot open without its required values.") from exc
                raise
            audit.record(
                AuditAction.ACCOMMODATION_SETTINGS_CHANGED,
                actor=actor,
                correlation_id=correlation_id,
                target=AUDIT_TARGET,
                reason=reason,
                metadata={
                    "version": row.version + 1,
                    "changes": [
                        {"field": n, "before": before[n], "after": _jsonable(v)} for n, v in actual.items()
                    ],
                },
            )
            return read()

    return retry_on_conflict(attempt)


def _constraint(exc: BaseException) -> str:
    diag = getattr(exc.__cause__, "diag", None)
    return getattr(diag, "constraint_name", None) or ""


def capacity_summary(options: list[GenderOption]) -> dict[str, int | None]:
    """The totals over the active options (the per-gender figures are on the gender-option list)."""
    unset = not options or any(o.capacity is None for o in options)
    booked = booked_places()
    return {
        "capacity": None if unset else sum(o.capacity for o in options),
        "booked": booked,
        "held": held_places() - booked,
        "free": None if unset else sum(free_places(options).values()),
    }


def settings_payload(row: Settings) -> dict[str, Any]:
    options = active_options()
    return {
        "version": row.version,
        "intake_mode": row.intake_mode,
        "privacy_approval_ref": row.privacy_approval_ref,
        "welfare_retention_days": row.welfare_retention_days,
        "first_night": row.first_night.isoformat() if row.first_night else None,
        "last_night": row.last_night.isoformat() if row.last_night else None,
        "opens_at": row.opens_at.isoformat() if row.opens_at else None,
        "closes_at": row.closes_at.isoformat() if row.closes_at else None,
        "nmims_eligible": row.nmims_eligible,
        "eligible_campus_ids": row.eligible_campus_ids,
        "campuses": list(Campus.objects.order_by("display_order", "name").values("id", "name", "is_active")),
        "instructions": row.instructions,
        "review_required": row.review_required,
        "places_held": held_places(),
        "capacity_summary": capacity_summary(options),
        "active_gender_options": len(options),
        "booking_blockers": booking_blockers(row, options=options),
        "requests_blockers": requests_blockers(row),
        "updated_at": row.updated_at.isoformat(),
    }


def now() -> datetime:
    return clock.instant()
