"""T-4, T-5, T-6 (AN-4; FR-ANL-12, 13; FR-TOP-6a, FR-TOP-25; AT-ANL-03/04, AT-SQ-45e, AT-TOP-15)."""

from __future__ import annotations

import pytest

from apps.analytics.reports import circulation
from apps.ledger.types import TYPE_TABLE, EntryType, Mode
from apps.redemption.selectors import remaining_stock_value
from tests.analytics.world import admin_api, debit, fetch, group
from tests.ledger.helpers import credit, make_participant
from tests.redemption.world import make_allocation, make_item, make_vendor, make_world, resolve_in_ledger

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def mixed_ledger():
    a, b = make_participant(), make_participant()
    credit(a, 1000, EntryType.TOPUP_CREDIT)
    credit(a, 200, EntryType.REGISTRATION_REWARD)
    credit(b, 300, EntryType.LEADERBOARD_REWARD)
    credit(b, 100, EntryType.WINNER_REWARD)
    credit(b, 50, EntryType.QUEST_REWARD)
    debit(a, 40, EntryType.EXPIRY)
    debit(b, 10, EntryType.CHALLENGE_ACCEPT_FEE)
    world = make_world(price=70, funds=500)
    resolve_in_ledger(world, settle=True)
    return a, b, world


@pytest.mark.srs("FR-ANL-12", "FR-ANL-13", "FR-TOP-25", "AT-SQ-45e", "AT-ANL-03")
def test_a_mixed_ledger_balances_and_splits_purchased_from_earned():
    mixed_ledger()
    report = fetch(admin_api(), "circulation")
    assert report["balanced"] is True and report["unmapped"] == []
    assert len(set(report["checks"].values())) == 1
    lines = {line["key"]: line["coins"] for line in report["lines"]}
    assert lines["leaderboard"] == 300 and lines["winner"] == 100  # AT-SQ-45e: its own line
    assert lines["redeemed"] == 70 and lines["expired"] == 40 and lines["challenge_fee"] == 10
    assert report["purchased"] == 1000 + 500 and report["earned"] == 200 + 300 + 100 + 50
    assert report["issued_total"] - report["removed_total"] == report["in_circulation"]
    assert report["rounding_surplus"] == {"available": True, "coins": 0, "teams": 0}


def test_every_entry_type_is_mapped_and_a_balance_moving_type_is_never_on_the_zero_line():
    assert {t for t in EntryType} == set(circulation.LINE_OF)
    for entry_type, spec in TYPE_TABLE.items():
        target = circulation.LINE_OF[entry_type]
        keys = set(target.values()) if isinstance(target, dict) else {target}
        on_zero = {k for k in keys if circulation.LINES[k][1] == circulation.ZERO}
        if spec.mode in (Mode.CREDIT, Mode.DEBIT, Mode.CLAMPED, Mode.EITHER, Mode.SETTLE):
            assert on_zero == set(), entry_type
        else:
            assert on_zero == keys, entry_type
    for key in {
        k for t in circulation.LINE_OF.values() for k in (t.values() if isinstance(t, dict) else [t])
    }:
        assert key in circulation.LINES


@pytest.mark.srs("FR-ANL-13", "AT-ANL-04")
def test_a_type_removed_from_the_mapping_is_surfaced_as_an_imbalance(monkeypatch):
    mixed_ledger()
    monkeypatch.delitem(circulation.LINE_OF, EntryType.LEADERBOARD_REWARD)
    report = fetch(admin_api(), "circulation")
    assert report["balanced"] is False
    assert report["unmapped"] and report["unmapped"][0]["type"] == "LEADERBOARD_REWARD"
    assert report["differences"]["balances_vs_lines"] == 300
    assert group(admin_api(), "coins")["balanced"] is False


@pytest.mark.srs("FR-ANL-13", "AT-ANL-04")
def test_an_altered_balance_row_is_surfaced_with_the_three_figures(monkeypatch):
    mixed_ledger()
    real = circulation.Balance.objects.aggregate

    def altered(*args, **kwargs):  # the head key of a balance row forbids planting one: alter what is read
        out = real(*args, **kwargs)
        return {**out, "balance": out["balance"] + 7}

    monkeypatch.setattr(circulation.Balance.objects, "aggregate", altered)
    report = fetch(admin_api(), "circulation")
    assert report["balanced"] is False
    assert report["checks"]["balances_sum"] - report["checks"]["entries_effect_sum"] == 7
    assert set(report["checks"]) == {"issued_minus_removed", "balances_sum", "entries_effect_sum"}


@pytest.mark.srs("FR-TOP-6a", "AT-TOP-15")
def test_circulation_above_the_inventory_value_is_reported_and_the_sum_matches_the_selector():
    p = make_participant()
    credit(p, 1000, EntryType.TOPUP_CREDIT)
    vendor = make_vendor()
    platform = make_item("PLATFORM", 10, price_coins=20)
    per_vendor = make_item("PER_VENDOR", 10, price_coins=5)
    make_allocation(per_vendor, vendor)
    report = fetch(admin_api(), "circulation")
    assert report["inventory_value"] == remaining_stock_value()
    assert report["inventory_value"] > 0
    assert report["circulation_exceeds_inventory"] is True
    assert report["excess_over_inventory"] == report["spendable"] - report["inventory_value"]
    del platform


def test_the_active_holds_must_equal_the_held_balances(monkeypatch):
    """Review L5: a fourth check. Holds add up to `Balance.held`, and a mismatch is an imbalance."""
    make_world(price=70)  # one active redemption hold of 70
    report = fetch(admin_api(), "circulation")
    assert report["holds_check"] == {"active_holds": 70, "balances_held": 70, "matches": True}
    assert report["balanced"] is True

    class Fake:
        @staticmethod
        def aggregate(**kwargs):
            return {"n": 71}

    monkeypatch.setattr(circulation.Hold.objects, "filter", lambda **kwargs: Fake)
    broken = fetch(admin_api(), "circulation")
    assert broken["holds_check"]["matches"] is False and broken["balanced"] is False
