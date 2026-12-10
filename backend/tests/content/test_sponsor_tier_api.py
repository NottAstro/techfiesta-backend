# ruff: noqa: S101  (test assertions)
"""The sponsor-tier Admin API: `/api/admin/sponsor-tiers` (FR-CNT-18; plan §6.1, CS-11, CS-17, CS-25).

Requests go through the real middleware with CSRF enforced and a real session.
"""

from __future__ import annotations

import pytest
from django.test import Client

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.content import services
from apps.content.models import SponsorTier
from apps.events import validation
from tests.content.content_helpers import (
    TIERS,
    admin_client,
    audit_rows,
    client_for,
    make_account,
    new_sponsor,
    new_tier,
    patch,
    refused,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def url(row: dict) -> str:
    return f"{TIERS}/{row['id']}"


@pytest.mark.srs("FR-CNT-18")
def test_an_admin_creates_lists_reads_edits_and_deletes_a_tier():
    """FR-CNT-18: the Admin manages the tier list: names, descriptions and display order.

    Mutation caught: a field the route drops (the body would not echo it) or a delete that leaves the row."""
    client = admin_client()
    tier = new_tier(client, name="Title Sponsor", description="The largest.\nTwo lines.", display_order=5)
    assert tier["version"] == 1 and tier["sponsor_count"] == 0
    assert (tier["name"], tier["description"], tier["display_order"]) == (
        "Title Sponsor",
        "The largest.\nTwo lines.",
        5,
    )
    assert send(client, "GET", url(tier)).json()["tier"] == tier
    listed = send(client, "GET", TIERS).json()
    assert listed["ok"] is True and listed["count"] == 1 and listed["results"] == [tier]

    edited = patch(client, url(tier), tier, name="Presenting Sponsor", display_order=2)
    assert edited.status_code == 200, edited.content
    body = edited.json()["tier"]
    assert (body["name"], body["display_order"], body["version"]) == ("Presenting Sponsor", 2, 2)

    gone = send(client, "DELETE", url(body), {"version": 2, "reason": "Merged into another tier"})
    assert gone.status_code == 200 and gone.json() == {"ok": True}
    assert not SponsorTier.objects.exists()
    assert send(client, "GET", url(tier)).status_code == 404


def test_a_stale_version_is_a_409_naming_the_current_version_and_writes_nothing():
    """SD-46. Mutation caught: drop the version check (the stale edit would be a 200)."""
    client = admin_client()
    tier = new_tier(client)
    assert patch(client, url(tier), tier, name="Second").status_code == 200
    stale = refused(patch(client, url(tier), tier, name="Third"), 409)
    assert stale["errors"] == {"version": "The current version is 2."}
    assert SponsorTier.objects.get().name == "Second"
    assert refused(send(client, "PATCH", url(tier), {"name": "X"}))["errors"] == {
        "version": "This field is required."
    }
    for bad in (0, -1, True, "1", 1.5):
        assert "version" in refused(send(client, "PATCH", url(tier), {"version": bad, "name": "Y"}))["errors"]


def test_a_request_that_changes_nothing_is_a_400_with_the_message_only():
    """SD-43. Mutation caught: a no-op that bumps the version or writes an audit row."""
    client = admin_client()
    tier = new_tier(client, name="Same")
    body = refused(patch(client, url(tier), tier, name="Same"))
    assert body["message"] == validation.NO_CHANGE_MESSAGE and body["errors"] == {}
    assert SponsorTier.objects.get().version == 1
    assert audit_rows(AuditAction.SPONSOR_TIER_CHANGED).count() == 1  # the create only


def test_a_duplicate_name_ignoring_case_is_refused_on_the_name_field():
    """SD-87. Mutation caught: a case-sensitive pre-check, or no unique index behind it."""
    client = admin_client()
    new_tier(client, name="Gold")
    body = refused(send(client, "POST", TIERS, {"name": "gOLD"}))
    assert body["errors"] == {"name": "A sponsor tier with this name already exists."}
    other = new_tier(client, name="Silver")
    assert refused(patch(client, url(other), other, name="GOLD"))["errors"] == {
        "name": "A sponsor tier with this name already exists."
    }
    assert SponsorTier.objects.count() == 2


def test_the_unique_index_maps_to_the_name_field_when_the_pre_check_is_bypassed(monkeypatch):
    """C 4.3-7 / SD-87: the database is the arbiter. With the pre-check blind (as in a race), the violated
    constraint is matched by NAME and answered as `errors.name`, not a 500.

    Mutation caught: remove the constraint-name mapping (a 500) or the unique index (two rows)."""
    client = admin_client()
    new_tier(client, name="Gold")
    monkeypatch.setattr(services, "_name_taken", lambda *args, **kwargs: False)
    body = refused(send(client, "POST", TIERS, {"name": "gold"}))
    assert body["errors"] == {"name": "A sponsor tier with this name already exists."}
    assert SponsorTier.objects.count() == 1


def test_a_tier_in_use_cannot_be_deleted_and_is_deleted_once_it_is_empty():
    """CS-11. Mutation caught: delete a tier that still has sponsors (PROTECT would make it a 500)."""
    client = admin_client()
    tier = new_tier(client)
    sponsor = new_sponsor(client, tier)
    body = {"version": 1, "reason": "Tidying up"}
    in_use = refused(send(client, "DELETE", url(tier), body))
    assert in_use["errors"] == {"tier": "Move or delete its 1 sponsor first."}
    assert SponsorTier.objects.count() == 1
    assert (
        send(
            client, "DELETE", f"/api/admin/sponsors/{sponsor['id']}", {"version": 1, "reason": "Gone"}
        ).status_code
        == 200
    )
    assert send(client, "DELETE", url(tier), body).status_code == 200
    two = new_tier(client)
    new_sponsor(client, two)
    new_sponsor(client, two)
    assert refused(send(client, "DELETE", url(two), body))["errors"] == {
        "tier": "Move or delete its 2 sponsors first."
    }


def test_a_delete_needs_a_reason_but_an_edit_and_a_create_do_not():
    """CS-25. Mutation caught: a reason required on create or edit, or not required on delete."""
    client = admin_client()
    tier = new_tier(client)  # no reason sent
    assert patch(client, url(tier), tier, name="Renamed").status_code == 200  # no reason sent
    for bad in ({"version": 2}, {"version": 2, "reason": ""}, {"version": 2, "reason": "   "}):
        body = refused(send(client, "DELETE", url(tier), bad))
        assert body["errors"] == {"reason": "A reason is required to delete a sponsor tier."}
    assert SponsorTier.objects.count() == 1


@pytest.mark.parametrize(
    ("body", "key"),
    [
        ({}, "name"),
        ({"name": ""}, "name"),
        ({"name": "   "}, "name"),
        ({"name": "x" * 101}, "name"),
        ({"name": 7}, "name"),
        ({"name": "Gold", "description": "x" * 1001}, "description"),
        ({"name": "Gold", "description": "a\x00b"}, "description"),
        ({"name": "Gold", "description": 5}, "description"),
        ({"name": "Gold", "display_order": -1}, "display_order"),
        ({"name": "Gold", "display_order": 100001}, "display_order"),
        ({"name": "Gold", "display_order": True}, "display_order"),
        ({"name": "Gold", "display_order": "1"}, "display_order"),
        ({"name": "Gold", "colour": "red"}, "colour"),
        ({"name": "Gold", "id": 9}, "id"),
        ({"name": "Gold", "reason": 5}, "reason"),
    ],
)
def test_a_refused_value_names_its_field_and_writes_nothing(body, key):
    client = admin_client()
    response = refused(send(client, "POST", TIERS, body))
    assert key in response["errors"], response
    assert not SponsorTier.objects.exists()
    assert not audit_rows(AuditAction.SPONSOR_TIER_CHANGED).exists()


def test_the_unknown_field_message_is_the_standard_one():
    client = admin_client()
    body = refused(send(client, "POST", TIERS, {"name": "Gold", "colour": "red"}))
    assert body["errors"] == {"colour": validation.NOT_ACCEPTED}


def test_a_new_tier_is_refused_past_the_soft_cap_of_30():
    """CS-21. Mutation caught: no cap (a public payload without a bound)."""
    client = admin_client()
    SponsorTier.objects.bulk_create([SponsorTier(name=f"T{i}") for i in range(30)])
    body = refused(send(client, "POST", TIERS, {"name": "One too many"}))
    assert body["message"] == "At most 30 sponsor tiers can be kept. Delete one first."
    assert SponsorTier.objects.count() == 30


def test_a_missing_tier_is_a_404_on_every_method():
    client = admin_client()
    for method, body in (
        ("GET", None),
        ("PATCH", {"version": 1, "name": "x"}),
        ("DELETE", {"version": 1, "reason": "x"}),
    ):
        response = send(client, method, f"{TIERS}/999999", body)
        assert response.status_code == 404 and response.json()["code"] == "NOT_FOUND", method


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize("role", Role.values)
def test_only_an_admin_reaches_the_tier_routes(role):
    """Seven roles. An Admin reads; every other role is refused 403 on every method and changes nothing.

    Mutation caught: a capability that admits another role."""
    tier = new_tier(admin_client())
    client = client_for(make_account(role))
    if role == Role.ADMIN:
        assert send(client, "GET", TIERS).status_code == 200
        assert send(client, "GET", url(tier)).status_code == 200
        return
    for method, path, body in (
        ("GET", TIERS, None),
        ("POST", TIERS, {"name": f"By {role}"}),
        ("GET", url(tier), None),
        ("PATCH", url(tier), {"version": 1, "name": f"Edited by {role}"}),
        ("DELETE", url(tier), {"version": 1, "reason": "x"}),
    ):
        response = send(client, method, path, body)
        assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN", (method, path)
    assert list(SponsorTier.objects.values_list("name", "version")) == [(tier["name"], 1)]


def test_anonymous_callers_get_401_and_an_unsafe_request_without_a_csrf_token_is_403():
    assert Client().get(TIERS).status_code == 401
    client = admin_client()
    response = client.generic("POST", TIERS, '{"name": "x"}', "application/json")  # no X-CSRFToken header
    assert response.status_code == 403
    assert not SponsorTier.objects.exists()
