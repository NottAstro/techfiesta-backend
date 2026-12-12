# ruff: noqa: E501  (long lines in test data and SQL text)
"""The member lookup and its budget (4.6c1 TM-8, TM-9; FR-TEAM-23 to 25, NFR-SEC-10, FR-API-22; AT-TEAM-04, 05;
review H-2, M-1, L-1, L-4)."""

from __future__ import annotations

import logging

import pytest
from django.core.cache import cache

from apps.accounts.models import Account
from apps.festival.models import PlatformSettings
from tests.registrations.helpers import audit_rows, client_for, refused, send
from tests.registrations.team_world import new_sap, person, submit_team, team_event, validate_team

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]
URL = "/api/teams/lookup"
KEYS = {"key_type", "found", "name", "account_state", "can_hold"}


def lookup(client, key):
    return send(client, "GET", f"{URL}?key={key}")


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.mark.srs("FR-TEAM-25", "FR-API-22", "AT-TEAM-04")
def test_the_lookup_answers_exactly_name_and_account_state_whatever_the_profile_holds():
    asker = client_for(person())
    target = person(year="3", campus_other="Planted Campus")
    Account.objects.filter(pk=target.pk).update(mobile="9876543210", programme="Planted Programme")
    for key in (target.sap_id, target.unique_user_id, target.unique_user_id.lower()):
        r = lookup(asker, key)
        assert r.status_code == 200, r.content
        body = r.json()
        assert set(body["lookup"]) == KEYS and body["lookup"]["name"] == "Reg Tester"
        assert body["lookup"]["account_state"] == "ACTIVE" and body["lookup"]["found"] is True
        raw = r.content.decode()
        for planted_value in (
            target.email,
            "9876543210",
            "Planted Campus",
            "Planted Programme",
            target.sap_id if "TF26" in key else "TF26-",
        ):
            if planted_value != "TF26-":
                assert planted_value not in raw, planted_value
        assert r["Cache-Control"] == "private, no-store"
    assert audit_rows("registration.team_member_invited").count() == 0


@pytest.mark.srs("FR-TEAM-24", "FR-TEAM-23")
def test_no_account_pending_otp_and_suspended_answers():
    asker = client_for(person())
    free = lookup(asker, new_sap()).json()["lookup"]
    assert (free["found"], free["name"], free["account_state"], free["can_hold"]) == (False, None, None, True)
    uid = lookup(asker, "TF26-ZZZZZZZZ").json()["lookup"]
    assert (uid["found"], uid["can_hold"]) == (False, False)
    pending = person(state="PENDING_OTP")
    got = lookup(asker, pending.sap_id).json()["lookup"]
    assert (got["found"], got["name"], got["account_state"]) == (True, None, "PENDING_OTP")  # review L-1
    suspended = person(state="SUSPENDED")
    got = lookup(asker, suspended.sap_id).json()["lookup"]
    assert got["account_state"] == "SUSPENDED" and got["name"] == "Reg Tester"


@pytest.mark.srs("FR-API-22")
def test_context_parameters_and_malformed_keys_are_400():
    asker = client_for(person())
    for query in ("key=70012345&event=x", "key=70012345&team=TM-00000000", "event=x"):
        assert refused(send(asker, "GET", f"{URL}?{query}"))["errors"]
    for bad in ("abc", "1234567", "1" * 13, "TF26-AAAAAAA", "%00", "TF26-ILOUILOU"):
        assert refused(send(asker, "GET", f"{URL}?key={bad}"))["errors"]["key"]
    assert refused(send(asker, "GET", URL))["errors"]["key"]


def test_a_staff_caller_is_refused_before_any_lookup():
    from apps.accounts.models import Role
    from tests.festival.fest_helpers import client_for as staff_client
    from tests.festival.fest_helpers import make_account

    assert refused(lookup(staff_client(make_account(Role.EVENT_COORDINATOR)), new_sap()), 403, "FORBIDDEN")


@pytest.mark.srs("NFR-SEC-10", "AT-TEAM-05")
def test_the_budget_counts_distinct_keys_per_window_and_the_next_one_is_429_with_retry_after():
    PlatformSettings.objects.filter(pk=1).update(team_lookups_per_account=5)
    asker = client_for(person())
    keys = [new_sap() for _ in range(6)]
    for key in keys[:5]:
        assert lookup(asker, key).status_code == 200
    for key in keys[:5]:  # a key already resolved in the window is free (review M-1)
        assert lookup(asker, key).status_code == 200
    r = lookup(asker, keys[5])
    assert r.status_code == 429 and int(r["Retry-After"]) >= 1 and r.json()["code"] == "RATE_LIMITED"
    assert lookup(asker, keys[5]).status_code == 429  # the refused key was not charged
    assert lookup(client_for(person()), keys[5]).status_code == 200  # per account


@pytest.mark.srs("NFR-SEC-10", "AT-TEAM-05")
def test_validate_submit_and_invite_draw_on_the_same_budget_and_a_repeat_is_free():
    PlatformSettings.objects.filter(pk=1).update(team_lookups_per_account=5)
    leader = person()
    event = team_event(max_size=10)
    client = client_for(leader)
    members = [new_sap() for _ in range(4)]
    assert validate_team(client, event, members).status_code == 200  # 4 units
    assert validate_team(client, event, members).status_code == 200  # free: same keys
    assert submit_team(client, event, members).status_code == 201  # free
    assert lookup(client, members[0]).status_code == 200
    assert lookup(client, new_sap()).status_code == 200  # the fifth distinct key
    assert lookup(client, new_sap()).status_code == 429
    assert validate_team(client, event, [new_sap()]).status_code == 429


@pytest.mark.srs("NFR-SEC-10", "SD-40")
def test_a_store_fault_is_503_and_nothing_is_written(monkeypatch):
    from apps.accounts import throttles
    from tests.registrations.helpers import tables_empty

    asker = client_for(person())

    def broken(*args, **kwargs):
        raise ConnectionError("store down")

    monkeypatch.setattr(cache, "add", broken)
    assert lookup(asker, new_sap()).status_code == 503
    leader = person()
    r = submit_team(client_for(leader), team_event(), [new_sap()])
    assert r.status_code == 503 and tables_empty()
    assert throttles.RateLimitStoreUnavailable


def test_the_lookup_key_reaches_no_log_line(caplog):
    caplog.set_level(logging.DEBUG)
    target = person()
    asker = client_for(person())
    lookup(asker, target.sap_id)
    lookup(asker, new_sap())
    assert target.sap_id not in caplog.text and target.unique_user_id not in caplog.text


def test_the_lookup_and_every_roster_write_fail_closed_while_the_team_checkout_is_off(monkeypatch):
    """Review L5: until the roster-lock job exists the routes that start or change a roster answer 404 (invite,
    remove, accept, decline, the lookup); the reads stay open."""
    from apps.registrations import features
    from apps.registrations.models import TeamMembership
    from tests.registrations.team_world import make_team

    leader, invitee = person(), person()
    team, lead = make_team(leader, team_event(), [invitee.sap_id])
    slot = TeamMembership.objects.get(team=team, account=invitee)
    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", False)
    theirs = client_for(invitee)
    assert lookup(client_for(person()), new_sap()).status_code == 404
    assert send(lead, "POST", f"/api/teams/{team.ref}/members", {"key": new_sap()}).status_code == 404
    assert send(lead, "DELETE", f"/api/teams/{team.ref}/members/{slot.ref}").status_code == 404
    assert send(theirs, "POST", f"/api/invitations/{slot.ref}/accept", {}).status_code == 404
    assert send(theirs, "POST", f"/api/invitations/{slot.ref}/decline", {}).status_code == 404
    slot.refresh_from_db()
    assert slot.state == "INVITED"  # nothing changed
    assert send(lead, "GET", f"/api/teams/{team.ref}").status_code == 200
    assert send(lead, "GET", "/api/invitations").status_code == 200
