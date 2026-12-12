"""AT-CFG-06 (FR-TOP-4, FR-CFG-14): each top-up keeps the rate, the coins and the settings version it was
started with; later edits change nothing already issued."""

from __future__ import annotations

import pytest

from apps.festival.models import PlatformSettingsHistory
from apps.topups.models import TopUp
from tests.festival.fest_helpers import admin_client, configured
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("AT-CFG-06", "FR-TOP-4", "FR-CFG-14")
def test_AT_CFG_06_three_top_ups_at_three_rates_keep_their_own_rate_coins_and_version():
    admin = admin_client()
    account = tw.participant()
    client = tw.signed_in(account)
    refs = []
    for rate in (10, 20, 5):
        configured(admin, {"topup_coins_per_rupee": rate}, reason=f"Rate {rate}")
        refs.append(tw.started(client, 10000)["id"])
    rows = [TopUp.objects.get(ref=ref) for ref in refs]
    assert [(r.rate_coins_per_rupee, r.coins) for r in rows] == [(10, 1000), (20, 2000), (5, 500)]
    versions = [r.settings_version_id for r in rows]
    assert len(set(versions)) == 3 and versions == sorted(versions)
    for row in rows:  # the stamp names the history row whose value the top-up used
        assert (
            PlatformSettingsHistory.objects.get(version=row.settings_version_id).after[
                "topup_coins_per_rupee"
            ]
            == row.rate_coins_per_rupee
        )
    configured(admin, {"topup_coins_per_rupee": 99})
    for ref in refs:  # a later edit changes nothing already issued
        assert TopUp.objects.get(ref=ref).coins in (1000, 2000, 500)
    assert [TopUp.objects.get(ref=r).rate_coins_per_rupee for r in refs] == [10, 20, 5]
