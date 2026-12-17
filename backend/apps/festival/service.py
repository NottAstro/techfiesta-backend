"""Platform settings: reading and changing the Phase 2 security configuration (TB-02, TB-54; Task 4).

FR-CFG-12 (Admin-configurable values, Phase 2 subset), FR-CFG-13 (every change audited with before and after
values and the acting Admin), FR-DATA-18 (configuration is versioned). No HTTP here: the Admin endpoint of
checkpoint T4-B calls `update_settings` and maps its exceptions to the error envelope.

`update_settings` is one transaction: it locks the singleton row (`SELECT … FOR UPDATE`), refuses a stale
expected version (SD-38) or a change of nothing (SD-43), validates, applies the change and increments the
version, writes one append-only history row with full before and after snapshots of all 19 settings (SD-37),
and one `config.changed` audit record (SD-36). Everything commits together or not at all, so a refused or
failed update leaves the settings, the history and the audit log exactly as they were.

Phase 4.1 extends this to the calendar, info and social-link settings and the day labels (the typed registry,
`registry.py`; S-1). Snapshots in history and audit hold JSON-native values only (S-2): dates are ISO
strings and `day_labels` is a list indexed by day number minus one. The day rows are reconciled in the
same transaction (`days.reconcile_days`, S-3). History rows written before 4.1 lack the new keys and are
never rewritten.

Audit metadata (SD-36) records each changed setting's name as a *value*:
`{"settings_version": n, "changes": [{"field": name, "before": old, "after": new}, ...]}`. Seven setting names
contain words such as "otp", "password" or "token"; used as keys, the audit service's credential-key guard
would refuse them. The guard is left exactly as it is.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any

from django.db import transaction
from django.db.models.functions import Now
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction

from . import days, registry, sales_gate
from .models import (
    CHALLENGE_SETTING_FIELDS,
    COIN_SETTING_FIELDS,
    FESTIVAL_SETTING_FIELDS,
    MAX_ANNOUNCEMENT_RATE,
    MAX_PAYMENT_TIMEOUT,
    MAX_REGISTRATION_HOLD_MINUTES,
    MAX_TEAM_LOOKUP_WINDOW,
    MAX_TEAM_LOOKUPS,
    MIN_ANNOUNCEMENT_RATE,
    MIN_PAYMENT_TIMEOUT,
    MIN_REGISTRATION_HOLD_MINUTES,
    MIN_TEAM_LOOKUP_WINDOW,
    MIN_TEAM_LOOKUPS,
    PRIVACY_SETTING_FIELDS,
    SETTING_FIELDS,
    SIDEQUEST_SETTING_FIELDS,
    PlatformSettings,
    PlatformSettingsHistory,
)

# The PostgreSQL `integer` range of the settings columns: a storage limit, not a business rule. A larger value
# is refused as invalid instead of failing in the database.
MAX_STORABLE = 2_147_483_647

# AUD-21 guardrails: a technical upper bound per setting, by unit, so a setting can neither overflow datetime
# arithmetic (`now + timedelta(hours=n)`) nor disable a control in effect. Not business rules and not DB
# constraints; the service is the single gate. Lower bound for every field is greater than zero.
MAX_MINUTES = 525_600  # one year
MAX_HOURS = 8_760  # one year
MAX_COUNT = 100_000
MAX_ACCOMMODATION_SUBMISSIONS = 1_000  # 4.13a AC-16 (TD-14)
# 4.2a review B L-4: the public-read counters live one window on a store that never evicts, so the window is
# an hour at most (not a year, like the other windows).
MAX_PUBLIC_WINDOW_MINUTES = 60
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
    # 4.2a CS-9 (M-4): TD-14 bounds for the public-content limits.
    "public_reads_per_ip": MAX_COUNT,
    "public_image_reads_per_ip": MAX_COUNT,
    "public_read_window_minutes": MAX_PUBLIC_WINDOW_MINUTES,
    # 4.4a LG-13 (TD-14): one year at most, like the other minute settings.
    "redemption_hold_expiry_minutes": MAX_MINUTES,
    # 4.6a1 CK-13: one day at most; the lower bound is in MINIMUMS.
    "registration_hold_minutes": MAX_REGISTRATION_HOLD_MINUTES,
    # 4.13a AC-16 (TD-14): the accommodation submission limit and its window.
    "accommodation_submissions_per_account": MAX_ACCOMMODATION_SUBMISSIONS,
    "accommodation_submission_window_minutes": MAX_MINUTES,
    # 4.6c1 TM-9 (TD-14): the team-member lookup budget and its window (5 to 1,000; 1 to 1,440; CHECK).
    "team_lookups_per_account": MAX_TEAM_LOOKUPS,
    "team_lookup_window_minutes": MAX_TEAM_LOOKUP_WINDOW,
    # 4.12a RD-15 (TD-14): the redemption limits and their window.
    "redemption_scans_per_participant": MAX_COUNT,
    "redemption_starts_per_participant": MAX_COUNT,
    "redemption_code_misses_per_stall": MAX_COUNT,
    "redemption_limit_window_minutes": MAX_MINUTES,
    # 4.5 PY-18 (TD-14): 5 minutes to one day (the lower bound is MINIMUMS and the CHECK).
    "payment_pending_timeout_minutes": MAX_PAYMENT_TIMEOUT,
    # 4.11a TU-15 (TD-14): the top-up initiation limit and its window.
    "topup_initiations_per_participant": MAX_COUNT,
    "topup_initiation_window_minutes": MAX_MINUTES,
    # 4.7b1 AN-9 (TD-14): at most 100 a minute (the sweep's own ceiling; the lower bound is MINIMUMS = 1).
    "announcement_emails_per_minute": MAX_ANNOUNCEMENT_RATE,
    # 4.9b (TD-14): technical guards, as for the other counts and minute settings.
    "challenge_min_window_minutes": MAX_MINUTES,
    "challenge_daily_allowance": 10,  # a participant-day is never offered more
    "challenge_reminder_minutes": MAX_MINUTES,
}
# A lower bound above zero, for the settings that have one (4.5 PY-18, 4.6a1 CK-13, 4.7b1 AN-9); every other
# setting only needs > 0.
MINIMUMS: dict[str, int] = {
    "payment_pending_timeout_minutes": MIN_PAYMENT_TIMEOUT,
    "registration_hold_minutes": MIN_REGISTRATION_HOLD_MINUTES,
    "team_lookups_per_account": MIN_TEAM_LOOKUPS,
    "team_lookup_window_minutes": MIN_TEAM_LOOKUP_WINDOW,
    "announcement_emails_per_minute": MIN_ANNOUNCEMENT_RATE,
}
# Every setting is classified: test_config_bounds.py asserts set(BOUNDS) == set(SETTING_FIELDS).
STAFF_TIMEOUT = "session_inactivity_staff_minutes"
PARTICIPANT_TIMEOUT = "session_inactivity_participant_minutes"
MAX_REASON_LENGTH = 2000  # SD-93 guidance, as the serializer
AUDIT_TARGET = ("platform_settings", "1")
DP6_MESSAGE = "Set the festival dates before labelling days."  # 4.1 DP-6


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


# ED-C32: the request may take a moment to arrive; a marker older than this is backdated.
GO_LIVE_TOLERANCE = timedelta(minutes=5)


def current_settings() -> PlatformSettings:
    """The settings as stored now: one read of the singleton, with no cache across calls or requests."""
    return PlatformSettings.objects.get(pk=1)


def snapshot(row: PlatformSettings, day_labels: list[str | None]) -> dict[str, Any]:
    """Every editable setting as JSON-native values (S-2): the 19 integers, the 4.1 fields, `day_labels`."""
    values: dict[str, Any] = {field: getattr(row, field) for field in SETTING_FIELDS}
    for field in (
        *FESTIVAL_SETTING_FIELDS,
        *COIN_SETTING_FIELDS,
        *SIDEQUEST_SETTING_FIELDS,
        *PRIVACY_SETTING_FIELDS,
        *CHALLENGE_SETTING_FIELDS,
    ):
        values[field] = registry.to_json(field, getattr(row, field))
    values[registry.DAY_LABELS] = list(day_labels)
    return values


def _validate_request(changes: Mapping[str, Any], reason: str, actor: object) -> dict[str, Any]:
    """Check types and per-field values before any lock; returns the parsed changes (dates as `date`)."""
    errors: dict[str, str] = {}
    parsed: dict[str, Any] = {}
    for field, value in changes.items():
        if field not in registry.EDITABLE:
            errors[field] = "Not an editable setting."
        elif field in SETTING_FIELDS:
            if isinstance(value, bool) or not isinstance(value, int):
                errors[field] = "Must be a whole number."
            elif value <= 0:
                errors[field] = "Must be greater than zero."
            elif value < MINIMUMS.get(field, 1):
                errors[field] = f"Must be at least {MINIMUMS[field]}."
            elif value > BOUNDS[field]:
                errors[field] = f"Must be at most {BOUNDS[field]}."
            else:
                parsed[field] = value
        else:
            try:
                parsed[field] = registry.SPECS[field].parse(field, value)
            except registry.ValueProblems as problem:
                errors.update(problem.errors)
    if not isinstance(reason, str) or not reason.strip():
        errors["reason"] = "A reason is required."
    elif len(reason) > MAX_REASON_LENGTH:
        errors["reason"] = f"At most {MAX_REASON_LENGTH} characters."
    if errors:
        raise SettingsValidationError(errors)
    if not isinstance(actor, Account) or actor.pk is None:
        raise SettingsValidationError({}, "The change must be made by a saved account.")
    return parsed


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
    parsed = _validate_request(changes, reason, actor)
    with transaction.atomic():
        current = PlatformSettings.objects.select_for_update().get(pk=1)
        if "topup_closed" in parsed:  # FR-TOP-6c: wait for sales in flight; later ones see this change
            sales_gate.hold_for_change()
        # AUD-30: judge the actor as stored now, after the settings row lock was granted. A plain re-read
        # (no account row lock) so no account-then-settings lock order is introduced here.
        actor = current_actor(actor.pk, roles={Role.ADMIN})
        if current.version != expected_version:
            raise StaleSettingsVersion(expected_version, current.version)
        old_labels = days.stored_labels()  # only this code writes day rows, and we hold G4
        before = snapshot(current, old_labels)
        after = {**before, **{f: registry.to_json(f, v) for f, v in parsed.items()}}
        start = _date_of(after["festival_start_date"])
        end = _date_of(after["festival_end_date"])
        # The span is judged before anything is sized by the day count (4.1 review H L-1): a mistyped range
        # such as 0001-01-01..9999-12-31 is refused by _cross_field_errors without building a huge label list.
        span_refused = days.span_problem(start, end) is not None
        new_count = 0 if span_refused else days.day_count(start, end)
        if registry.DAY_LABELS in parsed and new_count == 0 and not span_refused:
            # DP-6 before the no-op check (4.1 review H-1): `day_labels: []` with no days would otherwise
            # equal the stored empty list and be answered as a no-op, without naming the field.
            raise SettingsValidationError({registry.DAY_LABELS: DP6_MESSAGE})
        # The labels follow the dates unless the request sends the full list (5.4). Computed before the no-op
        # check so a date change that drops or adds days is a change even if nothing else is.
        if registry.DAY_LABELS not in parsed:
            after[registry.DAY_LABELS] = [
                (old_labels[i] if i < len(old_labels) else None) for i in range(new_count)
            ]
        changed = [field for field in registry.EDITABLE if after[field] != before[field]]
        if not changed:
            raise NoSettingsChange
        errors = _cross_field_errors(after, parsed, start, end, new_count)
        if "challenges_live_since" in changed and _backdated(parsed["challenges_live_since"]):
            errors["challenges_live_since"] = "Must not be in the past: earlier approvals get no challenge."
        if errors:
            raise SettingsValidationError(errors)

        previous_version = current.version
        columns = [field for field in changed if field != registry.DAY_LABELS]
        for field in columns:
            setattr(current, field, parsed[field])
        current.version = previous_version + 1
        current.updated_by = actor
        current.updated_at = Now()
        current.save(update_fields=[*columns, "version", "updated_by", "updated_at"])
        try:
            days.reconcile_days(old_labels, after[registry.DAY_LABELS])
        except days.DaysReferenced as referenced:
            raise SettingsValidationError({"festival_end_date": referenced.message()}) from referenced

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


def _date_of(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)


def _backdated(marker: datetime | None) -> bool:
    """ED-C32: a marker set in the past would let reconciliation backfill earlier approvals."""
    return marker is not None and marker < timezone.now() - GO_LIVE_TOLERANCE


def _cross_field_errors(
    after: Mapping[str, Any], parsed: Mapping[str, Any], start: date | None, end: date | None, count: int
) -> dict[str, str]:
    errors: dict[str, str] = {}
    problem = days.span_problem(start, end)  # DP-2, DP-3, DP-4
    if problem:
        errors["festival_end_date"] = problem
    if after[STAFF_TIMEOUT] >= after[PARTICIPANT_TIMEOUT]:  # NFR-SEC-3
        errors[STAFF_TIMEOUT] = "Must be shorter than the participant inactivity timeout."
    low, high = after["topup_min_amount_paise"], after["topup_max_total_paise"]
    if low is not None and high is not None and low > high:  # 4.11a TU-6: the minimum <= the maximum
        errors["topup_min_amount_paise"] = "Must not be more than the maximum total per participant."
    if registry.DAY_LABELS in parsed and "festival_end_date" not in errors:
        sent = parsed[registry.DAY_LABELS]
        # count is at least 1 here: labels sent with no days were refused earlier, before the no-op check
        # (DP-6).
        if len(sent) != count:
            errors[registry.DAY_LABELS] = f"Send exactly {count} entries, one for each day."
    return errors
