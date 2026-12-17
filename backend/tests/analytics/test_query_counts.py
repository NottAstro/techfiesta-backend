"""T-10 (AN-3): a report runs a fixed number of statements, whatever the number of rows."""

from __future__ import annotations

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from tests.analytics.world import GROUPS, RECORD_LISTS, admin_api, seed_world

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
PATHS = (
    [f"dashboard/{g}" for g in GROUPS]
    + [
        "funnel",
        "circulation",
        "holds",
        "staff-activity",
        "coin-managers",
        "indicators",
        "oversight",
        "redemptions",
        "issued-coins",
    ]
    + RECORD_LISTS
)


def counts(api) -> dict[str, int]:
    out = {}
    for path in PATHS:
        cache.clear()  # more paths than the analytics limit allows in a minute
        with CaptureQueriesContext(connection) as ctx:
            assert api.client.get(f"/api/admin/analytics/{path}").status_code == 200
        out[path] = len(ctx.captured_queries)
    return out


@pytest.mark.srs("NFR-ANL-1")
def test_the_statement_count_of_every_endpoint_is_the_same_with_one_and_with_many_rows():
    api = admin_api()
    seed_world(scale=1)
    one = counts(api)
    seed_world(scale=4)
    many = counts(api)
    assert one == many, {k: (one[k], many[k]) for k in one if one[k] != many[k]}
    assert max(one.values()) <= 20, one
