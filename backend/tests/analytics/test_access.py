"""T-1 (AN-5, ED-35, ED-C16): every analytics route is Admin only, GET only and never cached."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from tests.accounts.auth_api import Api
from tests.analytics.world import BASE, GROUPS, admin_api, api_for

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

ROUTES = [f"{BASE}/dashboard/{g}" for g in GROUPS] + [
    f"{BASE}/funnel",
    f"{BASE}/circulation",
    f"{BASE}/holds",
    f"{BASE}/staff-activity",
    f"{BASE}/coin-managers",
    f"{BASE}/indicators",
]
NON_ADMIN = [role for role in Role.values if role != Role.ADMIN]


@pytest.mark.srs("FR-ANL-1", scope="infrastructure")
@pytest.mark.parametrize("url", ROUTES)
def test_an_anonymous_caller_is_refused_401(url):
    response = Api().get(url)
    assert response.status_code == 401
    assert response.json()["ok"] is False


@pytest.mark.srs("FR-ANL-1", scope="infrastructure")
@pytest.mark.parametrize("role", NON_ADMIN)
def test_every_other_role_is_refused_403_on_every_route(role):
    api = api_for(role)
    for url in ROUTES:
        response = api.get(url)
        assert response.status_code == 403, (role, url, response.status_code)
        assert response.json()["code"] == "FORBIDDEN"


@pytest.mark.srs("FR-ANL-1", scope="infrastructure")
def test_an_admin_reads_every_route_and_nothing_is_cached():
    api = admin_api()
    for url in ROUTES:
        response = api.get(url)
        assert response.status_code == 200, (url, response.content)
        assert response["Cache-Control"] == "no-store"
        body = response.json()
        assert body["ok"] is True and body["computed_at"]


@pytest.mark.srs("FR-ANL-1", scope="infrastructure")
def test_the_routes_accept_get_only():
    api = admin_api()
    for url in ROUTES:
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            response = api.client.generic(
                method, url, "{}", content_type="application/json", HTTP_X_CSRFTOKEN=api.token
            )
            assert response.status_code == 405, (method, url, response.status_code)


def test_an_unknown_group_is_404_for_an_admin_and_403_for_anyone_else():
    assert admin_api().get(f"{BASE}/dashboard/nonsense").status_code == 404
    assert api_for(Role.COIN_MANAGER).get(f"{BASE}/dashboard/nonsense").status_code == 403
    # the 4.14a2 groups have no data yet: they are not routes, never an invented zero
    for name in ("teams", "attendance", "sidequest", "challenges"):
        assert admin_api().get(f"{BASE}/dashboard/{name}").status_code == 404
