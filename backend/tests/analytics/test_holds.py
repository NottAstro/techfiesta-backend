"""T-7 (FR-ANL-14, AT-ANL-05, AT-PRD-17 half, FR-LDG-20, FR-PRD-19)."""

from __future__ import annotations

import pytest

from apps.ledger.types import EntryType
from tests.analytics.world import admin_api, fetch
from tests.ledger.helpers import credit, hold, make_participant
from tests.predictions.helpers import admin, funded, make_event, new_market, stake
from tests.redemption.world import make_world

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-ANL-14", "AT-ANL-05", "AT-PRD-17", "FR-LDG-20", "FR-PRD-19")
def test_every_active_hold_is_listed_with_kind_participant_amount_age_and_source():
    world = make_world(price=70)
    event = make_event()
    market = new_market(admin(), event)
    staker = funded(500)
    stake(staker, market, 1, 40)
    body = fetch(admin_api(), "holds")
    rows = {r["kind"]: r for r in body["results"]}
    assert set(rows) == {"REDEMPTION", "PREDICTION"}
    assert rows["REDEMPTION"]["unique_user_id"] == world.participant.unique_user_id
    assert rows["REDEMPTION"]["amount"] == 70 and rows["REDEMPTION"]["source"] == {
        "type": "redemption",
        "ref": world.redemption.ref,
    }
    assert rows["PREDICTION"]["source"] == {"type": "market", "ref": market.ref}
    assert all(r["age_seconds"] >= 0 for r in body["results"])
    assert body["totals"]["count"] == 2 and body["totals"]["coins"] == 110
    assert body["unresolved_markets"] == 1  # the market is unsettled until voided or settled
    assert set(rows["REDEMPTION"]) == {
        "cursor",
        "ref",
        "kind",
        "unique_user_id",
        "amount",
        "age_seconds",
        "created_at",
        "expires_at",
        "source",
    }  # no name, email, mobile or SAP ID (B-5)


def test_a_resolved_hold_is_absent_and_filters_apply():
    world = make_world(price=70)
    from tests.redemption.world import resolve_in_ledger

    resolve_in_ledger(world, settle=False)
    other = make_participant()
    credit(other, 100, EntryType.TOPUP_CREDIT)
    hold(other, 30)
    api = admin_api()
    body = fetch(api, "holds")
    assert [r["amount"] for r in body["results"]] == [30]
    assert fetch(api, "holds", kind="PREDICTION")["results"] == []
    assert len(fetch(api, "holds", kind="REDEMPTION")["results"]) == 1
    assert fetch(api, "holds", older_than_minutes=60)["results"] == []


def test_keyset_paging_is_stable_under_inserts(monkeypatch):
    from apps.analytics.reports import holds

    monkeypatch.setattr(holds, "PAGE_SIZE", 2)
    people = [make_participant() for _ in range(5)]
    for p in people:
        credit(p, 100, EntryType.TOPUP_CREDIT)
        hold(p, 10)
    api = admin_api()
    first = fetch(api, "holds")
    assert len(first["results"]) == 2 and first["next_after"] == first["results"][-1]["cursor"]
    late = make_participant()
    credit(late, 100, EntryType.TOPUP_CREDIT)
    hold(late, 10)  # arrives while paging
    seen = [r["cursor"] for r in first["results"]]
    after = first["next_after"]
    while after:
        page = fetch(api, "holds", after=after)
        seen += [r["cursor"] for r in page["results"]]
        after = page["next_after"]
    assert seen == sorted(set(seen)) and len(seen) == 6
    assert fetch(api, "holds", after="x" if False else 1)["ok"]


def test_a_bad_filter_is_400():
    api = admin_api()
    for query in ({"kind": "NOPE"}, {"older_than_minutes": "-1"}, {"after": "abc"}):
        assert api.client.get("/api/admin/analytics/holds", query).status_code == 400
