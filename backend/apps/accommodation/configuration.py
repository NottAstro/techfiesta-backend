"""The accommodation settings (AC-2; FR-ACM-10, FR-ACM-11): reading them and the Admin's change.

The settings row is the capacity mutex (G11a): every submission, settings change and preference change takes
it
`FOR NO KEY UPDATE` before it reads or counts. Applications stay CLOSED until an Admin sets the values:
nothing
here is invented (ED-C5 and the institutional values of the product design section 4).

The hold length is not a setting of this app: it reuses 4.6a's `registration_hold_minutes` (FR-ACM-12d "same
basis as FR-REG-13", adoption L-6). Until 4.6a is integrated the column does not exist and the 4.6a default of
20 minutes is used (`hold_minutes`).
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
from apps.festival.models import PlatformSettings
from apps.festival.registry import ValueProblems
from apps.festival.service import current_settings

from . import clock, locks
from .errors import conflict, invalid_many
from .models import Application, GenderOption, Settings
from .types import (
    HOLDING_STATES,
    MAX_CHARGE_PAISE,
    MAX_INSTRUCTIONS,
    MAX_NIGHTS,
    MIN_CHARGE_PAISE,
    ClosedReason,
)
from .validation import day

DEFAULT_HOLD_MINUTES = 20  # 4.6a's `registration_hold_minutes` default (FR-REG-13)
INTAKE_MODES = ("CLOSED", "REQUESTS", "BOOKING")  # ED-34; the default is CLOSED
EDITABLE = (
    "intake_mode",
    "privacy_approval_ref",
    "welfare_retention_days",
    "charge_per_person_paise",
    "first_night",
    "last_night",
    "opens_at",
    "closes_at",
    "capacity",
    "nmims_eligible",
    "instructions",
    "review_required",
)
AUDIT_TARGET = ("accommodation_settings", "1")


def hold_minutes() -> int:
    """The hold of an unpaid application: 4.6a's `registration_hold_minutes` once integrated."""
    return int(getattr(current_settings(), "registration_hold_minutes", DEFAULT_HOLD_MINUTES))


def read() -> Settings:
    return Settings.objects.get(pk=1)


def held_places() -> int:
    total = Application.objects.filter(state__in=[s.value for s in HOLDING_STATES]).aggregate(
        total=Sum("occupant_count")
    )["total"]
    return int(total or 0)


def booked_places() -> int:
    """Places of applications that are paid for (PAID, CONFIRMED, COMPLETED)."""
    total = Application.objects.filter(state__in=["PAID", "CONFIRMED", "COMPLETED"]).aggregate(
        total=Sum("occupant_count")
    )["total"]
    return int(total or 0)


def active_options() -> list[GenderOption]:
    return list(GenderOption.objects.filter(active=True).order_by("display_order", "code"))


def booking_blockers(row: Settings, *, active_option_count: int) -> list[str]:
    """What still stops BOOKING from opening (ED-34, ED-33 launch gate, ED-C5, FR-ACM-10). Fail-closed: the
    institutional values are never invented, so each one is a blocker until an Admin sets it."""
    blockers = []
    if active_option_count == 0:
        blockers.append("NO_GENDER_OPTIONS")
    if not (row.privacy_approval_ref or "").strip():
        blockers.append("PRIVACY_APPROVAL_UNSET")
    if row.welfare_retention_days is None:
        blockers.append("RETENTION_UNSET")
    if row.charge_per_person_paise is None:
        blockers.append("CHARGE_UNSET")
    if row.first_night is None:
        blockers.append("NIGHTS_UNSET")
    if row.opens_at is None or row.closes_at is None:
        blockers.append("WINDOW_UNSET")
    if row.capacity is None:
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


def closed_reason(
    row: Settings, *, now: datetime, active_option_count: int, held: int | None = None
) -> str | None:
    """Why applications are not accepted right now, or None when they are (FR-ACM-10)."""
    if row.intake_mode != "BOOKING" or booking_blockers(row, active_option_count=active_option_count):
        return ClosedReason.NOT_OPEN
    if row.opens_at is not None and now < row.opens_at:
        return ClosedReason.NOT_YET_OPEN
    if row.closes_at is not None and now >= row.closes_at:
        return ClosedReason.CLOSED
    if row.capacity is not None and (held if held is not None else held_places()) >= row.capacity:
        return ClosedReason.FULL
    return None


def is_eligible(account: Account, row: Settings) -> bool:
    """FR-ACM-11: external participants always; NMIMS participants only when the Admin allows it. A student
    who typed a campus under "Other" (SD-119) is an NMIMS participant like any other."""
    if account.participant_type == ParticipantType.EXTERNAL:
        return True
    return account.participant_type == ParticipantType.NMIMS and row.nmims_eligible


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
            run(name, lambda name=name, raw=raw: ev.integer(name, raw, low=1, high=3650, nullable=True))
        elif name in ("nmims_eligible", "review_required"):
            run(name, lambda name=name, raw=raw: ev.boolean(name, raw))
        elif name == "charge_per_person_paise":
            if raw is None:
                values[name] = None
            else:
                run(
                    name,
                    lambda name=name, raw=raw: ev.integer(
                        name, raw, low=MIN_CHARGE_PAISE, high=MAX_CHARGE_PAISE
                    ),
                )
                if name in values and values[name] % 100:
                    errors[name] = "Must be a whole number of rupees (a multiple of 100 paise)."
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
        elif name == "capacity":
            run(name, lambda name=name, raw=raw: ev.integer(name, raw, low=1, high=100_000, nullable=True))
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
            options = GenderOption.objects.filter(active=True).count()
            if merged["intake_mode"] == "REQUESTS":
                blockers = requests_blockers(Settings(**merged))
                if blockers:
                    raise conflict("intake_mode", "REQUESTS cannot open yet: " + ", ".join(blockers) + ".")
            if merged["intake_mode"] == "BOOKING":
                blockers = booking_blockers(Settings(**merged), active_option_count=options)
                if blockers:
                    raise conflict("intake_mode", "BOOKING cannot open yet: " + ", ".join(blockers) + ".")
            if merged["capacity"] is not None and merged["capacity"] < held_places():
                raise conflict("capacity", "The capacity may not be lower than the places already held.")
            before = {n: _jsonable(getattr(row, n)) for n in actual}
            try:
                with transaction.atomic():
                    Settings.objects.filter(pk=1).update(
                        **actual, version=row.version + 1, updated_at=Now(), updated_by=actor
                    )
            except IntegrityError as exc:
                name = _constraint(exc)
                if name == "accommodation_capacity":
                    raise conflict("capacity", "The capacity may not be lower than the places held.") from exc
                if name in (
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


def settings_payload(row: Settings, *, options_active: int) -> dict[str, Any]:
    held = held_places()
    booked = booked_places()
    return {
        "version": row.version,
        "intake_mode": row.intake_mode,
        "privacy_approval_ref": row.privacy_approval_ref,
        "welfare_retention_days": row.welfare_retention_days,
        "charge_per_person_paise": row.charge_per_person_paise,
        "currency": "INR",
        "first_night": row.first_night.isoformat() if row.first_night else None,
        "last_night": row.last_night.isoformat() if row.last_night else None,
        "opens_at": row.opens_at.isoformat() if row.opens_at else None,
        "closes_at": row.closes_at.isoformat() if row.closes_at else None,
        "capacity": row.capacity,
        "nmims_eligible": row.nmims_eligible,
        "instructions": row.instructions,
        "review_required": row.review_required,
        "places_held": held,
        "capacity_summary": {
            "capacity": row.capacity,
            "booked": booked,
            "held": held - booked,
            "free": None if row.capacity is None else max(row.capacity - held, 0),
        },
        "active_gender_options": options_active,
        "booking_blockers": booking_blockers(row, active_option_count=options_active),
        "requests_blockers": requests_blockers(row),
        "updated_at": row.updated_at.isoformat(),
    }


def now() -> datetime:
    return clock.instant()
