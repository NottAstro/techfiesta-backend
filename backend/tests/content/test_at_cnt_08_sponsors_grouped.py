# ruff: noqa: S101  (test assertions)
"""AT-CNT-08 (FR-CNT-19): "Sponsors API called -> Grouped by tier in display order" (SRS §17; plan §12;
CS-10).

The orderings this test really exercises, each with a row set whose insertion order is the opposite of it:
tiers by `display_order`, then by name when two tiers share an order; sponsors by `display_order`, then by
name when two share one. (The `id` tie-break in the queries can never be reached, because names are unique, so
it is not claimed: plan review Low.)"""

from __future__ import annotations

import pytest
from django.test import Client

from apps.content.models import Sponsor, SponsorTier

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def sponsor(
    tier: SponsorTier, name: str, order: int, *, active: bool = True, url: str | None = None
) -> Sponsor:
    return Sponsor.objects.create(
        tier=tier, name=name, display_order=order, is_active=active, website_url=url
    )


@pytest.mark.srs("AT-CNT-08", "FR-CNT-19")
def test_at_cnt_08_sponsors_are_grouped_by_tier_in_display_order():
    """Rows are inserted in an order opposite to their display orders. Inactive sponsors and tiers that have
    no active sponsor are left out.

    Mutation caught: drop `display_order` or `name` from the tier or the sponsor ordering (the sponsor
    "Aardvark" at order 9 sorts first by name alone; "Gold B1" and "Gold B2" tie on order and were inserted
    in the opposite order of their names), serve an inactive sponsor, or serve an empty tier."""
    bronze = SponsorTier.objects.create(name="Bronze", display_order=3)
    zeta = SponsorTier.objects.create(name="Zeta Partners", display_order=2)
    alpha = SponsorTier.objects.create(name="Alpha Partners", display_order=2)  # ties with Zeta on order
    gold = SponsorTier.objects.create(name="Gold", display_order=1)
    SponsorTier.objects.create(name="Empty tier", display_order=0)  # no sponsor at all
    only_inactive = SponsorTier.objects.create(name="Inactive only", display_order=0)

    sponsor(gold, "Aardvark", 9)  # sorts first by name, last by display order
    sponsor(gold, "Gold C", 3)
    sponsor(gold, "Gold B2", 2)
    sponsor(gold, "Gold B1", 2)  # ties with Gold B2 on order; the name decides
    sponsor(gold, "Gold A", 1, url="https://gold-a.example")
    sponsor(gold, "Gold hidden", 0, active=False)
    sponsor(zeta, "Zeta one", 1)
    sponsor(alpha, "Alpha one", 1)
    sponsor(bronze, "Bronze one", 1)
    sponsor(only_inactive, "Never shown", 1, active=False)

    response = Client().get("/api/sponsors")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert [t["name"] for t in body["tiers"]] == ["Gold", "Alpha Partners", "Zeta Partners", "Bronze"]
    by_tier = {t["name"]: [s["name"] for s in t["sponsors"]] for t in body["tiers"]}
    assert by_tier["Gold"] == ["Gold A", "Gold B1", "Gold B2", "Gold C", "Aardvark"]
    assert by_tier["Bronze"] == ["Bronze one"]
    gold_tier = body["tiers"][0]
    assert set(gold_tier) == {"name", "description", "sponsors"}  # no internal id (review Low)
    assert gold_tier["sponsors"][0] == {
        "name": "Gold A",
        "website_url": "https://gold-a.example",
        "logo": None,
    }
    text = response.content.decode()
    assert "Gold hidden" not in text and "Never shown" not in text and "Empty tier" not in text
