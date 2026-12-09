"""Platform settings: reading and changing the Phase 2 security configuration (TB-02, TB-54; Task 4).

FR-CFG-12 (Admin-configurable values, Phase 2 subset), FR-CFG-13 (every change audited with before and after
values and the acting Admin), FR-DATA-18 (configuration is versioned). No HTTP here: the Admin endpoint of
checkpoint T4-B calls `update_settings` and maps its exceptions to the error envelope.

`update_settings` is one transaction: it locks the singleton row (`SELECT … FOR UPDATE`), refuses a stale
expected version (SD-38) or a change of nothing (SD-43), validates, applies the change and increments the
version, writes one append-only history row with full before and after snapshots of all 19 settings (SD-37),
and one `config.changed` audit record (SD-36). Everything commits together or not at all, so a refused or
failed update leaves the settings, the history and the audit log exactly as they were.

Audit metadata (SD-36) records each changed setting's name as a *value*:
`{"settings_version": n, "changes": [{"field": name, "before": old, "after": new}, ...]}`. Seven setting names
contain words such as "otp", "password" or "token"; used as keys, the audit service's credential-key guard
would refuse them. The guard is left exactly as it is.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from django.db import transaction
from django.db.models.functions import Now

from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction

from .models import SETTING_FIELDS, PlatformSettings, PlatformSettingsHistory

# The PostgreSQL `integer` range of the settings columns: a storage limit, not a business rule. A larger value
# is refused as invalid instead of failing in the database.
MAX_STORABLE = 2_147_483_647

# AUD-21 guardrails: a technical upper bound per setting, by unit, so a setting can neither overflow datetime
# arithmetic (`now + timedelta(hours=n)`) nor disable a control in effect. Not business rules and not DB
# constraints; the service is the single gate. Lower bound for every field is greater than zero.
MAX_MINUTES = 525_600  # one year
MAX_HOURS = 8_760  # one year
MAX_COUNT = 100_000
MAX_OTP_FAILED_VERIFICATIONS = 20
MAX_ID_DOCUMENT_BYTES = 50 * 1024 * 1024  # 52_428_800
BOUNDS: dict[str, int] = {
    "otp_validity_minutes": MAX_MINUTES,
    "otp_max_failed_verifications": MAX_OTP_FAILED_VERIFICATIONS,
    "otp_cooldown_minutes": MAX_MINUTES,
    "otp_requests_per_window": MAX_COUNT,
    "otp_request_window_minutes": MAX_MINUTES,
    "setup_link_validity_hours": MAX_HOURS,
    "temporary_password_validity_hours": MAX_HOURS,
    "reset_token_validity_minutes": MAX_MINUTES,
    "session_inactivity_staff_minutes": MAX_MINUTES,
    "session_inactivity_participant_minutes": MAX_MINUTES,
    "login_failures_per_account": MAX_COUNT,
    "login_failures_per_ip": MAX_COUNT,
    "login_failure_window_minutes": MAX_MINUTES,
    "reset_requests_per_account": MAX_COUNT,
    "reset_requests_per_ip": MAX_COUNT,
    "reset_request_window_minutes": MAX_MINUTES,
    "signups_per_ip": MAX_COUNT,
    "signup_window_minutes": MAX_MINUTES,
    "id_document_max_bytes": MAX_ID_DOCUMENT_BYTES,
}
# Every setting is classified: test_config_bounds.py asserts set(BOUNDS) == set(SETTING_FIELDS).
STAFF_TIMEOUT = "session_inactivity_staff_minutes"
PARTICIPANT_TIMEOUT = "session_inactivity_participant_minutes"
AUDIT_TARGET = ("platform_settings", "1")


class SettingsError(Exception):
    """Base class for refusals of a settings change."""


class SettingsValidationError(SettingsError):
    """The change is invalid; `errors` maps each offending field to a message (VALIDATION_FAILED)."""

    def __init__(
        self, errors: Mapping[str, str] | None = None, message: str = "The settings change is invalid."
    ):
        super().__init__(message)
        self.message = message
        self.errors = dict(errors or {})


class NoSettingsChange(SettingsValidationError):
    """The change would leave every value as it is (SD-43): nothing is written."""

    def __init__(self) -> None:
        super().__init__({}, "The request changes no setting.")


class StaleSettingsVersion(SettingsError):
    """The settings moved on since the caller read them (SD-38); the endpoint answers 409."""

    def __init__(self, expected: int, current: int) -> None:
        super().__init__(f"The settings are at version {current}, not {expected}.")
        self.expected = expected
        self.current = current


def current_settings() -> PlatformSettings:
    """The settings as stored now: one read of the singleton, with no cache across calls or requests."""
    return PlatformSettings.objects.get(pk=1)


def _snapshot(row: PlatformSettings) -> dict[str, int]:
    return {field: getattr(row, field) for field in SETTING_FIELDS}


def _validate_request(changes: Mapping[str, Any], reason: str, actor: object) -> None:
    errors: dict[str, str] = {}
    for field, value in changes.items():
        if field not in SETTING_FIELDS:
            errors[field] = "Not an editable setting."
        elif isinstance(value, bool) or not isinstance(value, int):
            errors[field] = "Must be a whole number."
        elif value <= 0:
            errors[field] = "Must be greater than zero."
        elif value > BOUNDS[field]:
            errors[field] = f"Must be at most {BOUNDS[field]}."
    if not isinstance(reason, str) or not reason.strip():
        errors["reason"] = "A reason is required."
    if errors:
        raise SettingsValidationError(errors)
    if not isinstance(actor, Account) or actor.pk is None:
        raise SettingsValidationError({}, "The change must be made by a saved account.")


def update_settings(
    changes: Mapping[str, Any],
    *,
    expected_version: int,
    actor: Account,
    reason: str,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> PlatformSettings:
    """Apply `changes` to the settings at `expected_version`; return the settings at the new version."""
    _validate_request(changes, reason, actor)
    with transaction.atomic():
        current = PlatformSettings.objects.select_for_update().get(pk=1)
        # AUD-30: judge the actor as stored now, after the settings row lock was granted. A plain re-read
        # (no account row lock) so no account-then-settings lock order is introduced here.
        actor = current_actor(actor.pk, roles={Role.ADMIN})
        if current.version != expected_version:
            raise StaleSettingsVersion(expected_version, current.version)
        before = _snapshot(current)
        after = {**before, **changes}
        changed = [field for field in SETTING_FIELDS if after[field] != before[field]]
        if not changed:
            raise NoSettingsChange
        if after[STAFF_TIMEOUT] >= after[PARTICIPANT_TIMEOUT]:  # NFR-SEC-3
            raise SettingsValidationError(
                {STAFF_TIMEOUT: "Must be shorter than the participant inactivity timeout."}
            )

        previous_version = current.version
        for field in changed:
            setattr(current, field, after[field])
        current.version = previous_version + 1
        current.updated_by = actor
        current.updated_at = Now()
        current.save(update_fields=[*changed, "version", "updated_by", "updated_at"])

        PlatformSettingsHistory.objects.create(
            version=current.version, changed_by=actor, reason=reason, before=before, after=after
        )
        audit.record(
            AuditAction.CONFIG_CHANGED,
            actor=actor,
            correlation_id=correlation_id,
            target=AUDIT_TARGET,
            reason=reason,
            previous_status=f"v{previous_version}",
            new_status=f"v{current.version}",
            source_address=source_address,
            metadata={
                "settings_version": current.version,
                "changes": [{"field": f, "before": before[f], "after": after[f]} for f in changed],
            },
        )
    return current_settings()
