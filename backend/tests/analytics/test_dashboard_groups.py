"""T-2 and T-3 (FR-ANL-2, 3, 4; AT-ANL-06): each group's figures against a world built through the services;
`computed_at` present; every drill link names a portal route that exists."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.analytics.world import GROUPS, admin_api, by_key, group, seed_world, value

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
PORTAL_APP = Path(__file__).resolve().parents[3] / "admin-portal" / "src" / "App.tsx"


def portal_routes() -> set[str]:
    return set(re.findall(r'path="(/[^"]*)"', PORTAL_APP.read_text(encoding="utf-8")))


def matches(route: str, known: set[str]) -> bool:
    pattern = [re.sub(r":\w+", r"[^/]+", k) for k in known]
    return any(re.fullmatch(p, route) for p in pattern)


@pytest.fixture
def world():
    return seed_world()


@pytest.mark.srs("FR-ANL-2", "FR-ANL-4", scope="infrastructure")
def test_every_group_states_when_it_was_computed_and_the_figure_shape_is_fixed(world):
    api = admin_api()
    for name in GROUPS:
        body = group(api, name)
        assert body["group"] == name and body["computed_at"] and body["available"] is True
        assert body["figures"], name
        for fig in body["figures"]:
            assert set(fig) == {"key", "label", "value", "unit", "available", "drill"}
        assert len({f["key"] for f in body["figures"]}) == len(body["figures"])


@pytest.mark.srs("FR-ANL-2", scope="infrastructure")
def test_group_figures_against_the_seeded_world(world):
    api = admin_api()
    reg = group(api, "registrations")
    assert value(reg, "registrations.total") == 2 and value(reg, "registrations.state.CONFIRMED") == 2
    assert value(reg, "registrations.solo") == 2 and value(reg, "registrations.team") == 0
    orders = group(api, "orders")
    assert value(orders, "orders.created") == 2 and value(orders, "orders.paid") == 2
    assert value(orders, "orders.average_events") == 1.0
    revenue = group(api, "revenue")
    assert value(revenue, "revenue.total") == 0 and value(revenue, "revenue.REGISTRATION") == 0
    event = world["events"][0]
    assert value(revenue, f"revenue.event.{event.ref}") == 2 * event.fee_amount
    coins = group(api, "coins")
    assert coins["balanced"] is True and value(coins, "coins.redeemed") == 70
    assert value(coins, "coins.issued.quest") >= 100
    assert value(group(api, "predictions"), "predictions.open") == 1
    assert value(group(api, "predictions"), "predictions.active_holds") == 1
    vendors = group(api, "vendors")
    assert value(vendors, "vendors.redemptions") == 1 and value(vendors, "vendors.coins") == 70
    assert value(group(api, "accounts"), "accounts.participants") >= 4
    health = group(api, "health")
    assert value(health, "health.holds.lt_5_minutes") >= 1
    assert by_key(health)["health.indicator.topup_velocity"]["available"] is True


@pytest.mark.srs("AT-ANL-06", "FR-ANL-3", scope="infrastructure")
def test_every_drill_names_an_existing_portal_route_and_no_figure_invents_a_filter(world):
    known = portal_routes()
    assert "/accommodation/applications" in known
    api = admin_api()
    seen = 0
    for name in GROUPS:
        for fig in group(api, name)["figures"]:
            if fig["drill"] is None:
                continue
            seen += 1
            assert matches(fig["drill"]["route"], known), fig
            assert set(fig["drill"]) == {"route", "params"}
    assert seen > 5


def test_the_accommodation_drill_count_equals_the_figure(world):
    api = admin_api()
    body = group(api, "accommodation")
    fig = by_key(body)["accommodation.confirmed"]
    listed = api.client.get("/api/admin/accommodation/applications", fig["drill"]["params"]).json()
    assert listed["count"] == fig["value"] == 1
