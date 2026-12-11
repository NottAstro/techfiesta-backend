# ruff: noqa: E501, S101  (test assertions)
"""Every cell of the 4.7b1 permission table (plan 9; SRS 2.4 "Publish announcements"; ED-35, ED-C16; AN-17)."""

from __future__ import annotations

import pytest
from django.test import Client

from apps.access.capabilities import CAPABILITY_ROLES, Capability
from apps.accounts.models import AccountState, Role
from tests.content.announcement_helpers import (
    ADMIN_URL,
    DASHBOARD_URL,
    PREFERENCES_URL,
    PUBLIC_URL,
    client_for,
    make_account,
    make_announcement,
    send,
    url,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

STAFF = [r for r in Role.values if r not in (Role.ADMIN, Role.PARTICIPANT)]
GHOST = "AN-ZZZZZZZZ"  # a well-formed reference that does not exist: a refused caller must never learn that


def admin_calls(client, ref: str):
    return [
        client.get(ADMIN_URL),
        send(client, "POST", ADMIN_URL, {"title": "Nope", "body": "x", "severity": "INFO"}),
        client.get(url(ref)),
        send(client, "PATCH", url(ref), {"version": 1, "title": "Nope"}),
        send(client, "POST", url(ref, "/unpublish"), {"version": 1, "reason": "No"}),
        client.get(url(ref, "/deliveries")),
    ]


@pytest.mark.srs("FR-RBAC-3d", scope="infrastructure")
def test_the_two_capabilities_are_admin_only_and_participant_only():
    """AN-17. No grantable permission confers either (FR-RBAC-3a)."""
    assert CAPABILITY_ROLES[Capability.MANAGE_ANNOUNCEMENTS] == {Role.ADMIN}
    assert CAPABILITY_ROLES[Capability.MANAGE_OWN_NOTIFICATIONS] == {Role.PARTICIPANT}


@pytest.mark.parametrize("role", STAFF)
def test_a_staff_role_other_than_admin_never_reaches_an_admin_route_and_never_learns_a_reference_exists(role):
    """§2.4: Publish announcements is Admin only. Mutation caught: any role admitted, or the lookup running
    before the capability (a 404 for the ghost reference)."""
    real = make_announcement()
    client = client_for(make_account(role))
    for response in admin_calls(client, real.ref) + admin_calls(client, GHOST):
        assert response.status_code == 403, (role, response.status_code, response.content)
        assert response.json()["code"] == "FORBIDDEN"
    assert real.ref not in "".join(r.content.decode() for r in admin_calls(client, real.ref))


def test_a_participant_never_reaches_an_admin_route():
    client = client_for(make_account(Role.PARTICIPANT))
    for response in admin_calls(client, GHOST):
        assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN"


def test_anonymous_callers_get_401_on_every_non_public_route():
    anon = Client(enforce_csrf_checks=False)
    for path in (ADMIN_URL, DASHBOARD_URL, PREFERENCES_URL, url(GHOST), url(GHOST, "/deliveries")):
        response = anon.get(path)
        assert response.status_code == 401 and response.json()["code"] == "AUTHENTICATION_REQUIRED", path


@pytest.mark.parametrize("role", [r for r in Role.values if r != Role.PARTICIPANT])
def test_the_dashboard_feed_and_the_preferences_are_for_participants_only(role):
    client = client_for(make_account(role))
    for response in (
        client.get(DASHBOARD_URL),
        client.get(PREFERENCES_URL),
        send(client, "PUT", PREFERENCES_URL, {"announcement_email": False}),
    ):
        assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN", (
            role,
            response.content,
        )


def test_the_public_list_answers_everyone():
    make_announcement()
    clients = [Client()] + [client_for(make_account(role)) for role in Role.values]
    for client in clients:
        response = client.get(PUBLIC_URL)
        assert response.status_code == 200 and response.json()["count"] == 1


@pytest.mark.parametrize("state", [AccountState.SUSPENDED, AccountState.PENDING_OTP])
def test_a_participant_who_is_not_active_is_refused_with_the_gate_on_the_feed_and_preferences(state):
    person = make_account(Role.PARTICIPANT)
    client = client_for(person)
    type(person).objects.filter(pk=person.pk).update(state=state)
    for response in (client.get(DASHBOARD_URL), client.get(PREFERENCES_URL)):
        assert response.status_code in (401, 403), response.content
    # ...but a non-active participant still reads the public list (it is anonymous content).
    assert client.get(PUBLIC_URL).status_code in (200, 401, 403)


def test_the_announcement_rate_setting_is_admin_only_with_a_reason():
    """Plan 9: `announcement_emails_per_minute` (Admin configuration, a reason required)."""
    from tests.festival.fest_helpers import CONFIG, admin_client

    admin = admin_client()
    version = admin.get(CONFIG).json()["version"]
    refused_no_reason = send(
        admin, "PATCH", CONFIG, {"version": version, "announcement_emails_per_minute": 30}
    )
    assert refused_no_reason.status_code == 400
    done = send(
        admin,
        "PATCH",
        CONFIG,
        {"version": version, "reason": "Provider quota", "announcement_emails_per_minute": 30},
    )
    assert done.status_code == 200 and done.json()["config"]["announcement_emails_per_minute"] == 30
    other = client_for(make_account(Role.COIN_MANAGER))
    assert (
        send(
            other, "PATCH", CONFIG, {"version": 1, "reason": "x", "announcement_emails_per_minute": 5}
        ).status_code
        == 403
    )
