"""The Admin configuration API: `GET` / `PATCH /api/admin/config` (Phase 2 Task 4, checkpoint T4-B).

AT-RBAC-01 / FR-RBAC-3 (a Participant calling the Admin configuration endpoint directly is refused FORBIDDEN
on the server), FR-CFG-12 / FR-CFG-13 / AT-CFG-07 / FR-DATA-18 through the real endpoint, SD-35 (Admin role
only), SD-38 and IMP-01 (stale version → 409), SD-43 (no-op), I-14 (a changed timeout applies at once).
Requests go through the real middleware, CSRF enforcement and cookies (`tests.security.probe_urls`).
"""

from __future__ import annotations

import itertools
from datetime import timedelta

import pytest
from django.conf import settings
from django.test import Client
from django.utils import timezone

from apps.accounts.models import Account, AccountSession, AccountState, ParticipantType, Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.festival.models import (
    CHALLENGE_SETTING_FIELDS,
    COIN_SETTING_FIELDS,
    FESTIVAL_SETTING_FIELDS,
    PRIVACY_SETTING_FIELDS,
    SETTING_FIELDS,
    SIDEQUEST_SETTING_FIELDS,
    PlatformSettings,
    PlatformSettingsHistory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

URL = "/api/admin/config"
CSRF_COOKIE = settings.CSRF_COOKIE_NAME
STAFF_ROLES = [Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER, Role.VENDOR]
_ids = itertools.count(1)


def _account(role: str = Role.ADMIN) -> Account:
    n = next(_ids)
    participant = role == Role.PARTICIPANT
    return Account.objects.create_account(
        f"config{n}@example.com",
        password="correct horse battery staple",
        full_name="Config Tester",
        role=role,
        participant_type=ParticipantType.NMIMS if participant else ParticipantType.STAFF,
        state=AccountState.ACTIVE,
        unique_user_id=f"TF26-{n:08d}" if participant else None,
    )


def _client(account: Account | None = None) -> Client:
    client = Client(enforce_csrf_checks=True)
    if account is not None:
        assert client.post("/probe/sign-in", {"account": account.pk}).status_code == 200
    client.get("/probe/csrf")
    return client


def _patch(client: Client, body: dict, *, csrf: bool = True):
    headers = {"HTTP_X_CSRFTOKEN": client.cookies[CSRF_COOKIE].value} if csrf else {}
    return client.patch(URL, body, content_type="application/json", **headers)


def _refused(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code
    return body


def _admin_changes():
    """config.changed records made by an Admin (the Task 2 seed record is SYSTEM's)."""
    return AuditLog.objects.filter(action=AuditAction.CONFIG_CHANGED, actor__isnull=False)


def _nothing_written() -> None:
    assert PlatformSettings.objects.get().version == 1
    assert PlatformSettingsHistory.objects.count() == 1
    assert not _admin_changes().exists()


# --- AT-RBAC-01 and the Admin-only rule (SD-35) -----------------------------------------------------------


@pytest.mark.srs("FR-RBAC-3", "AT-RBAC-01")
def test_AT_RBAC_01_a_participant_calling_the_admin_configuration_endpoint_directly_is_forbidden():
    client = _client(_account(Role.PARTICIPANT))
    _refused(client.get(URL), 403, "FORBIDDEN")
    _refused(_patch(client, {"version": 1, "reason": "x", "signups_per_ip": 1}), 403, "FORBIDDEN")
    _nothing_written()


@pytest.mark.srs("FR-RBAC-3")
@pytest.mark.parametrize("role", STAFF_ROLES)
def test_every_staff_role_other_than_admin_is_forbidden(role):
    client = _client(_account(role))
    _refused(client.get(URL), 403, "FORBIDDEN")
    _refused(_patch(client, {"version": 1, "reason": "x", "signups_per_ip": 1}), 403, "FORBIDDEN")
    _nothing_written()


def test_an_anonymous_caller_must_sign_in():
    client = _client()
    _refused(client.get(URL), 401, "AUTHENTICATION_REQUIRED")
    _refused(
        _patch(client, {"version": 1, "reason": "x", "signups_per_ip": 1}), 401, "AUTHENTICATION_REQUIRED"
    )


def test_a_role_change_applies_on_the_next_request():
    admin = _account()
    client = _client(admin)
    assert client.get(URL).status_code == 200
    Account.objects.filter(pk=admin.pk).update(role=Role.VOLUNTEER)
    _refused(client.get(URL), 403, "FORBIDDEN")  # read fresh per request (FR-RBAC-16, FR-DATA-28)


def test_a_patch_without_a_csrf_token_is_refused_before_anything_else():
    client = _client(_account())
    _refused(_patch(client, {"version": 1, "reason": "x", "signups_per_ip": 1}, csrf=False), 403, "FORBIDDEN")
    _nothing_written()


# --- Admin reads and changes -------------------------------------------------------------------------------


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_an_admin_reads_every_setting_and_the_version():
    response = _client(_account()).get(URL)
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True and body["version"] == 1
    # Deliberate change (4.1 plan 10.2): config carries the editable set; days is derived and read-only.
    # Deliberate change (4.4a plan §12.2, LG-13): the config also carries the coin settings.
    assert set(body["config"]) == (
        set(SETTING_FIELDS)
        | set(FESTIVAL_SETTING_FIELDS)
        | set(COIN_SETTING_FIELDS)
        | set(SIDEQUEST_SETTING_FIELDS)
        | set(PRIVACY_SETTING_FIELDS)
        | set(CHALLENGE_SETTING_FIELDS)
        | {"day_labels"}
    )
    assert body["days"] == []  # dates unset (DP-1)
    assert body["config"]["otp_validity_minutes"] == 10  # SRS §4.5


@pytest.mark.srs("FR-CFG-12", "FR-CFG-13", "AT-CFG-07", "FR-DATA-18", scope="infrastructure")
def test_an_admin_change_is_applied_versioned_and_audited_with_before_after_and_actor():
    admin = _account()
    client = _client(admin)
    response = _patch(client, {"version": 1, "reason": "Campus Wi-Fi", "login_failures_per_ip": 200})
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True and body["version"] == 2 and body["config"]["login_failures_per_ip"] == 200
    assert client.get(URL).json()["config"]["login_failures_per_ip"] == 200

    entry = _admin_changes().get()
    assert entry.actor == admin and entry.reason == "Campus Wi-Fi"
    assert entry.metadata == {
        "settings_version": 2,
        "changes": [{"field": "login_failures_per_ip", "before": 100, "after": 200}],
    }
    assert entry.source_address == "127.0.0.1"
    history = PlatformSettingsHistory.objects.get(version=2)
    assert history.before["login_failures_per_ip"] == 100 and history.after["login_failures_per_ip"] == 200


def test_several_settings_change_together():
    client = _client(_account())
    body = {"version": 1, "reason": "Tighten", "otp_validity_minutes": 5, "otp_cooldown_minutes": 30}
    assert _patch(client, body).json()["version"] == 2
    changes = _admin_changes().get().metadata["changes"]
    assert [c["field"] for c in changes] == ["otp_validity_minutes", "otp_cooldown_minutes"]


# --- Refusals ---------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-DATA-18", scope="infrastructure")
def test_a_stale_version_is_refused_409_and_writes_nothing():
    client = _client(_account())
    assert _patch(client, {"version": 1, "reason": "first", "signups_per_ip": 40}).status_code == 200
    body = _refused(
        _patch(client, {"version": 1, "reason": "second", "signups_per_ip": 30}), 409, "VALIDATION_FAILED"
    )
    assert body["errors"] == {"version": "The current version is 2."}
    assert PlatformSettings.objects.get().signups_per_ip == 40
    assert PlatformSettingsHistory.objects.count() == 2
    assert _admin_changes().count() == 1


def test_a_change_of_nothing_is_refused_and_writes_nothing():
    client = _client(_account())
    _refused(_patch(client, {"version": 1, "reason": "noop"}), 400, "VALIDATION_FAILED")
    _refused(_patch(client, {"version": 1, "reason": "noop", "signups_per_ip": 50}), 400, "VALIDATION_FAILED")
    _nothing_written()


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"reason": "x", "signups_per_ip": 40}, "version"),
        ({"version": 1, "signups_per_ip": 40}, "reason"),
        ({"version": 1, "reason": "   ", "signups_per_ip": 40}, "reason"),
        ({"version": "1", "reason": "x", "signups_per_ip": 40}, "version"),
        ({"version": 1, "reason": "x", "signups_per_ip": "40"}, "signups_per_ip"),
        ({"version": 1, "reason": "x", "signups_per_ip": 40.0}, "signups_per_ip"),
        ({"version": 1, "reason": "x", "signups_per_ip": True}, "signups_per_ip"),
        ({"version": 1, "reason": "x", "signups_per_ip": None}, "signups_per_ip"),
        ({"version": 1, "reason": "x", "signups_per_ip": 0}, "signups_per_ip"),
        ({"version": 1, "reason": "x", "signups_per_ip": -1}, "signups_per_ip"),
        ({"version": 1, "reason": "x", "signups_per_ip": 2**31}, "signups_per_ip"),
        ({"version": 1, "reason": "x", "favourite_colour": 3}, "favourite_colour"),
        ({"version": 1, "reason": "x", "id": 2}, "id"),
        ({"version": 1, "reason": "x", "updated_by": 2}, "updated_by"),
    ],
)
def test_invalid_payloads_are_refused_per_field_and_write_nothing(body, field):
    response = _patch(_client(_account()), body)
    assert field in _refused(response, 400, "VALIDATION_FAILED")["errors"]
    _nothing_written()


@pytest.mark.srs("NFR-SEC-3", scope="infrastructure")
def test_staff_inactivity_must_stay_shorter_than_participant_inactivity():
    client = _client(_account())
    body = {"version": 1, "reason": "x", "session_inactivity_staff_minutes": 1440}
    errors = _refused(_patch(client, body), 400, "VALIDATION_FAILED")["errors"]
    assert errors == {
        "session_inactivity_staff_minutes": "Must be shorter than the participant inactivity timeout."
    }
    _nothing_written()


def test_a_body_that_is_not_an_object_is_refused():
    client = _client(_account())
    response = client.patch(
        URL, "[1, 2]", content_type="application/json", HTTP_X_CSRFTOKEN=client.cookies[CSRF_COOKIE].value
    )
    _refused(response, 400, "VALIDATION_FAILED")
    _nothing_written()


@pytest.mark.parametrize("method", ["post", "put", "delete"])
def test_other_methods_are_not_allowed(method):
    client = _client(_account())
    response = getattr(client, method)(
        URL, "{}", content_type="application/json", HTTP_X_CSRFTOKEN=client.cookies[CSRF_COOKIE].value
    )
    _refused(response, 405, "METHOD_NOT_ALLOWED")


# --- I-14: a shortened inactivity timeout applies to existing sessions at once ------------------------------


@pytest.mark.srs("NFR-SEC-3", scope="infrastructure")
def test_a_shortened_staff_timeout_applies_to_existing_sessions_on_their_next_request():
    admin, other = _account(), _account()
    other_client = _client(other)
    idle = timezone.now() - timedelta(minutes=20)  # live under the 30-minute default
    AccountSession.objects.filter(account=other).update(last_activity_at=idle)
    body = {"version": 1, "reason": "Shorter staff sessions", "session_inactivity_staff_minutes": 15}
    assert _patch(_client(admin), body).status_code == 200
    _refused(other_client.get(URL), 401, "AUTHENTICATION_REQUIRED")
    assert not AccountSession.objects.filter(account=other).exists()  # deleted, not hidden (I-14)
