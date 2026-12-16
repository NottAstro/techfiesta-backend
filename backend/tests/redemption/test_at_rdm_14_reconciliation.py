"""AT-RDM-14: the vendor reconciliation compares coins debited against stock dispensed per stall, and
flags a divergence (4.12b1 plan sections 3, 4, 6; FR-RDM-27, FR-ANL-18; CADO-10: tolerance zero,
adjustments listed and flagged)."""

from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Role
from apps.ledger.models import LedgerEntry
from apps.redemption.services import settlement
from tests.ledger.correction_helpers import approve, reverse
from tests.ledger.helpers import make_staff
from tests.redemption.settlement_support import (
    adjust,
    admin_client,
    coin_manager_client,
    debit_without_dispense,
    dispense_without_debit,
    hand_over,
)
from tests.redemption.world import http, make_scene, make_world, resolve_in_ledger, send

pytestmark = pytest.mark.django_db

URL = "/api/admin/redemption/reconciliation"


def _report(client=None, query: str = "") -> dict:
    response = send(client or admin_client(), "GET", URL + query)
    assert response.status_code == 200, response.content
    return response.json()


def _row(report: dict, stall_ref: str | None, item_ref: str) -> dict:
    rows = [
        r
        for r in report["results"]
        if r["item"]["ref"] == item_ref and (r["stall"] or {}).get("ref") == stall_ref
    ]
    assert len(rows) == 1, report
    return rows[0]


@pytest.mark.srs("AT-RDM-14")
@pytest.mark.srs("FR-RDM-27", "FR-ANL-18")
def test_a_clean_stall_reconciles_to_zero_and_is_not_flagged():
    scene = make_scene(price=70, stock=10, funds=500)
    hand_over(scene)
    hand_over(scene)
    report = _report()
    row = _row(report, scene.vendor.ref, scene.item.ref)
    assert (row["redemptions_completed"], row["coins_redeemed"], row["coins_debited"]) == (2, 140, 140)
    assert (row["units_dispensed"], row["expected_coins"], row["coins_net"]) == (2, 140, 140)
    assert row["difference_coins"] == 0 and row["flags"] == [] and row["divergent"] is False
    assert report["summary"]["divergent_rows"] == 0 and report["summary"]["unattributed_debits"] == 0


@pytest.mark.srs("AT-RDM-14")
@pytest.mark.srs("FR-RDM-27", "FR-ANL-18")
def test_coins_debited_without_stock_leaving_is_flagged():
    world = make_world(price=70)
    debit_without_dispense(world)
    row = _row(_report(), world.vendor.ref, world.item.ref)
    assert row["flags"] == ["COINS_WITHOUT_STOCK"] and row["divergent"] is True
    assert (row["coins_net"], row["units_dispensed"], row["difference_coins"]) == (70, 0, 70)


@pytest.mark.srs("AT-RDM-14")
@pytest.mark.srs("FR-RDM-27", "FR-ANL-18")
def test_stock_gone_without_coins_debited_is_flagged():
    world = make_world(price=70)
    dispense_without_debit(world)
    row = _row(_report(), world.vendor.ref, world.item.ref)
    assert row["flags"] == ["STOCK_WITHOUT_COINS"] and row["divergent"] is True
    assert (row["coins_net"], row["units_dispensed"], row["difference_coins"]) == (0, 1, -70)


@pytest.mark.srs("FR-RDM-27", "FR-ANL-18")
def test_a_reversal_after_handover_shows_as_stock_without_coins():
    scene = make_scene(price=70, stock=10, funds=500)
    row = hand_over(scene)
    debit = LedgerEntry.objects.get(pk=row.debit_entry_id)
    outcome = reverse(make_staff(Role.ADMIN), debit.ref)
    if outcome.status == 202:
        approve(make_staff(Role.ADMIN), outcome)
    assert LedgerEntry.objects.filter(type="REVERSAL", linked_entry_id=debit.pk).exists()
    result = _row(_report(), scene.vendor.ref, scene.item.ref)
    assert result["coins_reversed"] == 70 and result["coins_net"] == 0
    assert result["flags"] == ["STOCK_WITHOUT_COINS"] and result["divergent"] is True


@pytest.mark.srs("FR-RDM-27")
def test_a_stalls_write_off_and_correction_are_listed_and_flagged_but_not_divergent():
    scene = make_scene(price=70, stock=10, funds=500, scope="PER_VENDOR")
    hand_over(scene)
    manager = coin_manager_client()
    adjust(manager, scene, "WRITE_OFF", 2, vendor=scene.vendor.ref)
    adjust(manager, scene, "CORRECTION", 1, direction="DOWN", vendor=scene.vendor.ref)
    adjust(manager, scene, "CORRECTION", 3, direction="UP", vendor=scene.vendor.ref)
    report = _report(manager)
    row = _row(report, scene.vendor.ref, scene.item.ref)
    assert (row["written_off_units"], row["corrected_down_units"], row["corrected_up_units"]) == (2, 1, 3)
    assert row["flags"] == ["STOCK_ADJUSTED"] and row["adjusted"] is True and row["divergent"] is False
    assert report["summary"]["adjusted_rows"] == 1 and report["summary"]["divergent_rows"] == 0


@pytest.mark.srs("FR-RDM-27")
def test_a_platform_pools_adjustment_sits_on_a_row_with_no_stall():
    scene = make_scene(price=70, stock=10, funds=500, scope="PLATFORM")
    adjust(admin_client(), scene, "WRITE_OFF", 1)
    row = _row(_report(), None, scene.item.ref)
    assert row["stall"] is None and row["written_off_units"] == 1 and row["divergent"] is False


@pytest.mark.srs("FR-RDM-27", "FR-ANL-18")
def test_a_ledger_debit_no_redemption_points_at_is_counted_as_unattributed():
    world = make_world(price=70)
    resolve_in_ledger(world, settle=True)  # the coins moved; the redemption row was never linked
    assert _report()["summary"]["unattributed_debits"] == 1


@pytest.mark.srs("FR-RDM-27")
def test_each_flag_is_judged_on_independent_facts_with_zero_tolerance():
    base = {"price": 70, "debit": 70, "settlement": 70, "reversed": 0, "units": 1}
    assert settlement._flags_of(base) == set()
    assert settlement._flags_of({**base, "units": 2}) == {settlement.FLAG_AMOUNT_MISMATCH}
    assert settlement._flags_of({**base, "debit": 71}) == {settlement.FLAG_AMOUNT_MISMATCH}
    assert settlement._flags_of({**base, "settlement": 69}) == {settlement.FLAG_AMOUNT_MISMATCH}
    assert settlement._flags_of({**base, "settlement": None}) == {settlement.FLAG_AMOUNT_MISMATCH}
    assert settlement._flags_of({**base, "reversed": 70}) == {settlement.FLAG_STOCK_WITHOUT_COINS}
    assert settlement._flags_of({**base, "reversed": 30}) == {settlement.FLAG_AMOUNT_MISMATCH}
    assert settlement._flags_of({**base, "units": 0}) == {settlement.FLAG_COINS_WITHOUT_STOCK}
    assert settlement._flags_of({**base, "debit": None, "settlement": None}) == {
        settlement.FLAG_STOCK_WITHOUT_COINS
    }


@pytest.mark.srs("FR-RDM-27")
def test_filters_narrow_the_rows_and_the_summary_still_shows_the_whole_picture():
    clean = make_scene(price=70, stock=10, funds=500)
    hand_over(clean)
    bad = make_world(price=70)
    debit_without_dispense(bad)
    both = _report()
    assert both["summary"]["rows"] == 2 and both["summary"]["divergent_rows"] == 1
    only = _report(query="?divergent=true")
    assert [r["stall"]["ref"] for r in only["results"]] == [bad.vendor.ref]
    assert only["summary"]["rows"] == 2
    fine = _report(query="?divergent=false")
    assert [r["stall"]["ref"] for r in fine["results"]] == [clean.vendor.ref]
    one = _report(query=f"?vendor={clean.vendor.ref}")
    assert [r["stall"]["ref"] for r in one["results"]] == [clean.vendor.ref]
    assert _report(query="?vendor=VN-0000000A")["results"] == []


@pytest.mark.srs("FR-RDM-27")
@pytest.mark.parametrize(
    "query",
    ["?divergent=maybe", "?divergent=%00", "?vendor=nope", "?vendor=VN-%00", "?vendor=" + "A" * 200],
)
def test_a_malformed_filter_is_a_400_never_a_500(query):
    response = send(admin_client(), "GET", URL + query)
    assert response.status_code == 400, response.content
    assert response.json()["code"] == "VALIDATION_FAILED"


@pytest.mark.srs("FR-RDM-27")
def test_the_coin_manager_and_admin_view_a_vendor_and_a_participant_do_not():
    scene = make_scene()
    for person in (make_staff(Role.COIN_MANAGER), make_staff(Role.ADMIN)):
        assert send(http(person), "GET", URL).status_code == 200
        assert send(http(person), "GET", "/api/admin/redemption/settlement").status_code == 200
    for url in (URL, "/api/admin/redemption/settlement"):
        for person in (scene.vendor.account, scene.participant, make_staff(Role.EVENT_COORDINATOR)):
            assert send(http(person), "GET", url).status_code == 403


@pytest.mark.srs("FR-RDM-27", "FR-RDM-25")
def test_the_all_stalls_settlement_lists_every_stall_and_totals():
    one = make_scene(price=70, stock=10, funds=500)
    two = make_scene(price=30, stock=10, funds=500)
    hand_over(one)
    hand_over(two)
    hand_over(two)
    body = send(admin_client(), "GET", "/api/admin/redemption/settlement").json()
    by_ref = {r["stall"]["ref"]: r for r in body["results"]}
    assert (by_ref[one.vendor.ref]["redemptions_completed"], by_ref[one.vendor.ref]["coins_redeemed"]) == (
        1,
        70,
    )
    assert (by_ref[two.vendor.ref]["redemptions_completed"], by_ref[two.vendor.ref]["coins_redeemed"]) == (
        2,
        60,
    )
    assert body["totals"]["redemptions_completed"] == 3 and body["totals"]["coins_redeemed"] == 130


@pytest.mark.srs("FR-RDM-27", "FR-SYS-9", scope="infrastructure")
def test_a_report_only_reads():
    scene = make_scene(price=70, stock=10, funds=500)
    hand_over(scene)
    client, stall = admin_client(), http(scene.vendor.account)  # signing in writes; the reports do not
    with CaptureQueriesContext(connection) as queries:
        send(client, "GET", URL)
        send(client, "GET", "/api/admin/redemption/settlement")
        send(stall, "GET", "/api/vendor/settlement")
    writes = [
        q["sql"]
        for q in queries
        if q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "TRUNCATE"))
        and "accounts_accountsession" not in q["sql"]  # the sign-in clock, not the report
    ]
    assert writes == [], writes
