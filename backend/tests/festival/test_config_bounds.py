"""Per-field upper bounds on the platform settings (AUD-21; FR-CFG-12, TB-54).

Technical guardrails, not business rules: no value may overflow datetime arithmetic or disable a control in
effect. A refused value is a 400 VALIDATION_FAILED per field and writes nothing.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.audit import service as audit
from apps.audit.models import AuditLog
from apps.festival.models import SETTING_FIELDS, PlatformSettings, PlatformSettingsHistory
from apps.festival.service import (
    BOUNDS,
    SettingsValidationError,
    current_settings,
    update_settings,
)

STAFF = "session_inactivity_staff_minutes"
PARTICIPANT = "session_inactivity_participant_minutes"


@pytest.fixture
def admin() -> Account:
    return Account.objects.create_account(
        "admin@example.com",
        full_name="Test Admin",
        role=Role.ADMIN,
        participant_type=ParticipantType.STAFF,
        state=AccountState.ACTIVE,
    )


def _update(admin: Account, changes: dict):
    return update_settings(
        changes,
        expected_version=1,
        actor=admin,
        reason="Bounds",
        correlation_id=audit.new_correlation_id(),
    )


def _state() -> tuple:
    return (
        PlatformSettings.objects.values().get(),
        list(PlatformSettingsHistory.objects.values_list("version", flat=True)),
        set(AuditLog.objects.values_list("pk", flat=True)),
    )


def test_every_setting_has_a_bound_and_the_units_are_as_decided():
    assert set(BOUNDS) == set(SETTING_FIELDS)
    for field, bound in BOUNDS.items():
        if field == "public_read_window_minutes":
            assert bound == 60  # Deliberate change (4.2a review B L-4): an hour at most
        elif field == "registration_hold_minutes":
            assert bound == 1_440  # Deliberate change (4.6a1 plan §14.3, CK-13): one day; the floor is 5
        elif field == "payment_pending_timeout_minutes":
            # Deliberate change (4.5 PY-18): one day at most (the CHECK says 5 to 1,440)
            assert bound == 1_440
        elif field == "accommodation_submissions_per_account":
            assert bound == 1_000  # Deliberate change (4.13a AC-16)
        elif field == "team_lookups_per_account":
            assert bound == 1_000  # Deliberate change (4.6c1 TM-9): the CHECK says 5 to 1,000
        elif field == "team_lookup_window_minutes":
            assert bound == 1_440  # Deliberate change (4.6c1 TM-9): one day at most; the floor is 1
        elif field == "announcement_emails_per_minute":
            # Deliberate change (4.7b1 AN-9): at most 100 a minute (the sweep's ceiling; the CHECK says 1-100)
            assert bound == 100
        elif field == "challenge_daily_allowance":
            assert bound == 10  # Deliberate change (4.9b review L-6)
        elif field.endswith("_minutes"):
            assert bound == 525_600
        elif field.endswith("_hours"):
            assert bound == 8_760
        elif field == "otp_max_failed_verifications":
            assert bound == 20
        elif field == "id_document_max_bytes":
            assert bound == 52_428_800
        else:
            assert bound == 100_000


def _maximum_changes(field: str) -> dict:
    if field == STAFF:  # staff must stay shorter than participant (NFR-SEC-3)
        return {STAFF: BOUNDS[STAFF] - 1, PARTICIPANT: BOUNDS[PARTICIPANT]}
    return {field: BOUNDS[field]}


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
@pytest.mark.django_db
@pytest.mark.parametrize("field", SETTING_FIELDS)
def test_the_maximum_and_the_minimum_are_accepted(admin, field):
    _update(admin, _maximum_changes(field))
    stored = current_settings()
    for name, value in _maximum_changes(field).items():
        assert getattr(stored, name) == value


@pytest.mark.django_db
@pytest.mark.parametrize("field", SETTING_FIELDS)
def test_one_over_the_maximum_and_zero_are_refused_and_write_nothing(admin, field):
    before = _state()
    for bad in (BOUNDS[field] + 1, 0):
        with pytest.raises(SettingsValidationError) as refused:
            _update(admin, {field: bad})
        assert set(refused.value.errors) == {field}
        assert _state() == before


@pytest.mark.django_db
def test_the_minimum_value_one_is_accepted(admin):
    _update(admin, {"otp_requests_per_window": 1})
    assert current_settings().otp_requests_per_window == 1


@pytest.mark.django_db
def test_the_staff_shorter_than_participant_rule_still_applies_at_the_bound(admin):
    before = _state()
    with pytest.raises(SettingsValidationError) as refused:
        _update(admin, {STAFF: BOUNDS[STAFF], PARTICIPANT: BOUNDS[PARTICIPANT]})
    assert set(refused.value.errors) == {STAFF}
    assert _state() == before


def test_a_validity_at_the_maximum_does_not_overflow_datetime_arithmetic():
    now = timezone.now()
    for field in ("setup_link_validity_hours", "temporary_password_validity_hours"):
        assert now + timedelta(hours=BOUNDS[field]) > now
    for field in SETTING_FIELDS:
        if field.endswith("_minutes"):
            assert now + timedelta(minutes=BOUNDS[field]) > now
