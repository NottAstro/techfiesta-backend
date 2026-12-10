# ruff: noqa: S101  (test assertions)
"""The sponsor Admin API: `/api/admin/sponsors` (FR-CNT-17; plan §6.1, CS-10, CS-14, CS-17, M-3)."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.content import services
from apps.content.models import Sponsor, SponsorTier
from tests.content.content_helpers import (
    SPONSORS,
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
    return f"{SPONSORS}/{row['id']}"


@pytest.mark.srs("FR-CNT-17")
def test_an_admin_manages_a_sponsor_with_name_tier_website_order_and_active_flag():
    """FR-CNT-17 (the logo is in test_content_images.py). A new sponsor is a draft (CS-10).

    Mutation caught: `is_active` defaulting to true (a draft would be public)."""
    client = admin_client()
    tier = new_tier(client, name="Gold")
    sponsor = new_sponsor(
        client, tier, name="Acme", website_url="https://acme.example/about?ref=tf", display_order=3
    )
    assert sponsor["is_active"] is False and sponsor["logo"] is None and sponsor["version"] == 1
    assert sponsor["tier"] == {"id": tier["id"], "name": "Gold"}
    assert sponsor["website_url"] == "https://acme.example/about?ref=tf" and sponsor["display_order"] == 3
    assert send(client, "GET", url(sponsor)).json()["sponsor"] == sponsor

    edited = patch(client, url(sponsor), sponsor, is_active=True, name="Acme Corp", website_url=None)
    assert edited.status_code == 200, edited.content
    body = edited.json()["sponsor"]
    assert (body["is_active"], body["name"], body["website_url"], body["version"]) == (
        True,
        "Acme Corp",
        None,
        2,
    )
    gone = send(client, "DELETE", url(body), {"version": 2, "reason": "Contract ended"})
    assert gone.status_code == 200 and not Sponsor.objects.exists()


def test_a_website_with_a_mixed_case_scheme_and_host_is_stored_lower_cased_and_never_a_500():
    """M-3: `HTTPS://X.ORG/a` passed validation and then failed the `https://` CHECK with a 500. The path
    keeps its case.

    Mutation caught: return the URL as typed (the CHECK would refuse it, a 500)."""
    client = admin_client()
    sponsor = new_sponsor(client, website_url="HTTPS://X.ORG/Path?Q=1#Frag")
    assert sponsor["website_url"] == "https://x.org/Path?Q=1#Frag"
    assert Sponsor.objects.get().website_url == "https://x.org/Path?Q=1#Frag"
    edited = patch(client, url(sponsor), sponsor, website_url="HtTpS://Y.Example/a")
    assert edited.json()["sponsor"]["website_url"] == "https://y.example/a"


@pytest.mark.parametrize(
    "link",
    [
        "http://acme.example",
        "javascript:alert(1)",
        "//acme.example",
        "https://user:pw@acme.example/",
        "https://acme.example/a b",
        "https://acme.example/" + "a" * 500,
        "https://",
        "acme.example",
        "",
        5,
    ],
)
def test_a_website_that_is_not_an_https_address_is_refused(link):
    client = admin_client()
    tier = new_tier(client)
    body = refused(
        send(client, "POST", SPONSORS, {"name": "Acme", "tier_id": tier["id"], "website_url": link})
    )
    assert "website_url" in body["errors"], body
    assert not Sponsor.objects.exists()


@pytest.mark.parametrize(
    ("fields", "key"),
    [
        ({}, "name"),
        ({"name": "A"}, "tier_id"),
        ({"name": "  ", "tier_id": 1}, "name"),
        ({"name": "x" * 201, "tier_id": 1}, "name"),
        ({"name": "A", "tier_id": True}, "tier_id"),
        ({"name": "A", "tier_id": "1"}, "tier_id"),
        ({"name": "A", "tier_id": 0}, "tier_id"),
        ({"name": "A", "tier_id": 1, "is_active": "yes"}, "is_active"),
        ({"name": "A", "tier_id": 1, "display_order": 100001}, "display_order"),
        ({"name": "A", "tier_id": 1, "logo": "x.png"}, "logo"),
        ({"name": "A", "tier_id": 1, "id": 4}, "id"),
    ],
)
def test_a_refused_value_names_its_field_and_writes_nothing(fields, key):
    client = admin_client()
    new_tier(client)
    if type(fields.get("tier_id")) is int and fields["tier_id"] == 1:  # a real tier, not a boolean or a zero
        fields["tier_id"] = SponsorTier.objects.get().pk
    body = refused(send(client, "POST", SPONSORS, fields))
    assert key in body["errors"], body
    assert not Sponsor.objects.exists()
    assert not audit_rows(AuditAction.SPONSOR_CHANGED).exists()


def test_a_missing_or_vanished_tier_is_refused_on_tier_id():
    """Mutation caught: no existence check (the foreign key would fail at commit, a 500)."""
    client = admin_client()
    body = refused(send(client, "POST", SPONSORS, {"name": "A", "tier_id": 999999}))
    assert body["errors"] == {"tier_id": "There is no such tier."}
    sponsor = new_sponsor(client)
    moved = refused(patch(client, url(sponsor), sponsor, tier_id=999999))
    assert moved["errors"] == {"tier_id": "There is no such tier."}
    assert Sponsor.objects.get().tier_id == sponsor["tier"]["id"]


def test_a_sponsor_moves_to_another_tier_and_the_counts_follow():
    client = admin_client()
    first, second = new_tier(client, name="One"), new_tier(client, name="Two")
    sponsor = new_sponsor(client, first)
    moved = patch(client, url(sponsor), sponsor, tier_id=second["id"])
    assert moved.status_code == 200 and moved.json()["sponsor"]["tier"]["id"] == second["id"]
    counts = {t["name"]: t["sponsor_count"] for t in send(client, "GET", TIERS).json()["results"]}
    assert counts == {"One": 0, "Two": 1}


def test_a_duplicate_name_ignoring_case_is_refused_and_the_constraint_maps_when_the_pre_check_is_blind(
    monkeypatch,
):
    """SD-87. Mutation caught: no pre-check, no constraint-name mapping (a 500), or a case-sensitive index."""
    client = admin_client()
    tier = new_tier(client)
    new_sponsor(client, tier, name="Acme")
    duplicate = {"name": "ACME", "tier_id": tier["id"]}
    assert refused(send(client, "POST", SPONSORS, duplicate))["errors"] == {
        "name": "A sponsor with this name already exists."
    }
    monkeypatch.setattr(services, "_name_taken", lambda *args, **kwargs: False)
    assert refused(send(client, "POST", SPONSORS, duplicate))["errors"] == {
        "name": "A sponsor with this name already exists."
    }
    assert Sponsor.objects.count() == 1


def test_the_list_filters_by_tier_active_flag_and_search_and_is_ordered():
    client = admin_client()
    gold, silver = new_tier(client, name="Gold"), new_tier(client, name="Silver")
    b = new_sponsor(client, gold, name="Bravo", display_order=2)
    a = new_sponsor(client, gold, name="Alpha", display_order=2)
    c = new_sponsor(client, silver, name="Charlie", display_order=1)
    patch(client, url(b), b, is_active=True)

    def names(query: str) -> list[str]:
        response = send(client, "GET", f"{SPONSORS}?{query}")
        assert response.status_code == 200, response.content
        return [row["name"] for row in response.json()["results"]]

    assert names("") == ["Charlie", "Alpha", "Bravo"]  # display order, then name
    assert names(f"tier={gold['id']}") == ["Alpha", "Bravo"]
    assert names("active=true") == ["Bravo"] and names("active=false") == ["Charlie", "Alpha"]
    assert names("q=harl") == ["Charlie"]
    for bad in ("active=maybe", "tier=x", "tier=-1", "q=" + "x" * 101, "q=a%00b"):
        assert send(client, "GET", f"{SPONSORS}?{bad}").status_code == 400, bad
    assert c["name"] == "Charlie" and a["name"] == "Alpha"


def test_a_stale_version_is_a_409_and_a_delete_needs_a_reason():
    client = admin_client()
    sponsor = new_sponsor(client)
    assert patch(client, url(sponsor), sponsor, name="Renamed").status_code == 200
    assert refused(patch(client, url(sponsor), sponsor, name="Again"), 409)["errors"] == {
        "version": "The current version is 2."
    }
    assert refused(send(client, "DELETE", url(sponsor), {"version": 2}))["errors"] == {
        "reason": "A reason is required to delete a sponsor."
    }
    assert Sponsor.objects.count() == 1


@pytest.mark.srs("FR-RBAC-14r", scope="infrastructure")
@pytest.mark.parametrize("role", Role.values)
def test_only_an_admin_reaches_the_sponsor_routes(role):
    sponsor = new_sponsor(admin_client())
    client = client_for(make_account(role))
    if role == Role.ADMIN:
        assert send(client, "GET", SPONSORS).status_code == 200
        return
    for method, path, body in (
        ("GET", SPONSORS, None),
        ("POST", SPONSORS, {"name": "X", "tier_id": sponsor["tier"]["id"]}),
        ("GET", url(sponsor), None),
        ("PATCH", url(sponsor), {"version": 1, "name": "Y"}),
        ("DELETE", url(sponsor), {"version": 1, "reason": "x"}),
    ):
        response = send(client, method, path, body)
        assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN", (method, path)
    assert Sponsor.objects.count() == 1
