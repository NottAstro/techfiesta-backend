"""Configuration versions (FR-CFG-14, FR-CFG-15, FR-DATA-24; plan §3.3; E-6).

`version` bumps on any change to the event or its children (optimistic concurrency); `config_version` bumps
only when a *governing* field changes, and each bump writes one append-only `EventConfigVersion` snapshot
(JSON-native values, eligibility as id lists). The event's `config_version` is tied to its snapshot by the
composite deferred foreign key `events_event_current_config_fk` (C 4.3-5): an event and its snapshot are
written in one transaction and the check at commit proves they agree.
"""

from __future__ import annotations

from typing import Any

from django.utils import timezone

from apps.accounts.models import Account

from . import eligibility
from .models import EventConfigVersion, RegisterableEvent

# The scalar governing columns (§3.2); eligibility is stored on the event and two join tables.
GOVERNING_SCALARS: tuple[str, ...] = (
    "participation_mode",
    "min_team_size",
    "max_team_size",
    "fee_type",
    "fee_amount",
    "capacity_limit",
    "base_coin_reward",
    "winner_coin_reward",
    "registration_opens_at",
    "registration_closes_at",
    "roster_lock_at",
    "option_required",
)
GOVERNING_FIELDS: tuple[str, ...] = (*GOVERNING_SCALARS, "eligibility")
TIMESTAMPS = ("registration_opens_at", "registration_closes_at", "roster_lock_at")


def json_value(name: str, value: Any) -> Any:
    """The JSON-native form of a column value: timestamps as ISO 8601 in Asia/Kolkata."""
    if name in TIMESTAMPS:
        return None if value is None else timezone.localtime(value).isoformat()
    return value


def snapshot(event: RegisterableEvent, config: eligibility.Eligibility) -> dict[str, Any]:
    values = {name: json_value(name, getattr(event, name)) for name in GOVERNING_SCALARS}
    values["eligibility"] = config.as_json()
    return values


def bump(
    event: RegisterableEvent, config: eligibility.Eligibility, *, actor: Account, reason: str
) -> tuple[int, int]:
    """Start the next configuration version of `event` (its governing fields already hold the new values):
    returns (before, after). One snapshot row; the event's `config_version` follows in the same save."""
    before = event.config_version
    event.config_version = before + 1
    event.save(update_fields=["config_version"])
    EventConfigVersion.objects.create(
        event=event,
        version=event.config_version,
        snapshot=snapshot(event, config),
        changed_by=actor,
        reason=reason,
    )
    return before, event.config_version


def first_version(event: RegisterableEvent, config: eligibility.Eligibility, *, actor: Account) -> None:
    """Version 1, written when the event is created (the event row already says `config_version = 1`)."""
    EventConfigVersion.objects.create(
        event=event, version=1, snapshot=snapshot(event, config), changed_by=actor, reason=""
    )


def bump_version(event: RegisterableEvent) -> None:
    """The optimistic-concurrency counter: any change to the event or its children (slots, staff, options)."""
    event.version += 1
    event.save(update_fields=["version", "updated_at"])
