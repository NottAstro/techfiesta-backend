"""The FR-REG-29 card (plan 4.6e CI-8): what the desk sees about the scanned participant. Built from a fixed
key set, never from a model dump: name, Unique User ID, the event's ref and title, the registration's ref and
state, the account flag (`state` when it is not ACTIVE) and, for an already checked-in registration, the
original time, method and recording staff member's name. **Never** email, mobile, SAP ID, campus or any
personal detail, the QR token or payload, or gender or welfare data (ED-35, TD-40).

The flag and the registration state are the scanned participant's own, never a teammate's (FR-REG-29, ED-C16
item 8). The team name and members belong to 4.6c1, which is not on this branch: `team_card` answers None
until that slice registers `team_provider` (dependency recorded in the slice record)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from apps.accounts.models import Account, AccountState
from apps.events.models import RegisterableEvent
from apps.registrations.models import Registration

from .models import AttendanceRecord

CARD_KEYS = frozenset(
    {"name", "unique_user_id", "event", "registration", "account_flag", "team", "attendance"}
)

# 4.6c1 registers `(registration) -> {"name": ..., "members": [{"name", "unique_user_id"}]} | None`.
team_provider: Callable[[Registration], dict | None] | None = None


def team_card(registration: Registration) -> dict | None:
    if team_provider is None:
        return None
    return team_provider(registration)


def attendance_card(record: AttendanceRecord) -> dict:
    staff_name = Account.objects.filter(pk=record.staff_id).values_list("full_name", flat=True).first()
    return {
        "record": record.ref,
        "attended_at": record.attended_at.isoformat(),
        "method": record.method,
        "staff_name": staff_name or "",
    }


def build(
    *,
    registration: Registration,
    participant: Account,
    event: RegisterableEvent,
    record: AttendanceRecord | None = None,
) -> dict[str, Any]:
    return {
        "name": participant.full_name,
        "unique_user_id": participant.unique_user_id,
        "event": {"ref": event.ref, "title": event.title},
        "registration": {"ref": registration.ref, "state": registration.state},
        "account_flag": None if participant.state == AccountState.ACTIVE else participant.state,
        "team": team_card(registration),
        "attendance": attendance_card(record) if record is not None else None,
    }
