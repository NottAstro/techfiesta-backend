"""AT-RDM-13: a Vendor views settlement, its own stall's figures only (4.12b1 plan sections 1, 4, 6;
FR-RDM-25, FR-RDM-26, FR-RDM-17, FR-RDM-12d fallback)."""

from __future__ import annotations

import json

import pytest

from apps.accounts.models import Role
from tests.ledger.helpers import make_staff
from tests.redemption.settlement_support import hand_over
from tests.redemption.world import http, make_scene, make_vendor, send, start_via_api

pytestmark = pytest.mark.django_db

URL = "/api/vendor/settlement"
KEYS = {
    "stall",
    "redemptions_completed",
    "coins_redeemed",
    "coins_reversed",
    "items_dispensed",
    "stock",
}


@pytest.mark.srs("AT-RDM-13")
@pytest.mark.srs("FR-RDM-26", "FR-RDM-25")
def test_a_vendor_sees_its_own_count_coins_items_and_stock():
    scene = make_scene(price=70, stock=10, funds=500)
    hand_over(scene)
    hand_over(scene)
    response = send(http(scene.vendor.account), "GET", URL)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True and set(body["settlement"]) == KEYS
    settlement = body["settlement"]
    assert settlement["stall"] == {"ref": scene.vendor.ref, "stall_name": scene.vendor.stall_name}
    assert (settlement["redemptions_completed"], settlement["coins_redeemed"]) == (2, 140)
    assert settlement["coins_reversed"] == 0
    dispensed = settlement["items_dispensed"]
    assert dispensed["total"] == 2
    assert {c["category"]: c["units"] for c in dispensed["by_category"]} == {
        "MERCHANDISE": 2,
        "SWAG": 0,
        "FOOD_COUPON": 0,
        "OTHER": 0,
    }
    assert dispensed["by_item"] == [{"item": {"ref": scene.item.ref, "name": scene.item.name}, "units": 2}]
    assert [(row["item"]["ref"], row["stock_remaining"]) for row in settlement["stock"]] == [
        (scene.item.ref, 8)
    ]


@pytest.mark.srs("AT-RDM-13")
@pytest.mark.srs("FR-RDM-26")
def test_a_vendor_never_sees_another_stalls_figures_and_takes_no_stall_parameter():
    scene = make_scene(price=70, stock=10, funds=500)
    hand_over(scene)
    other = make_vendor(stall_name="Other stall")
    mine = send(http(scene.vendor.account), "GET", URL + f"?vendor={other.ref}&stall={other.ref}")
    assert mine.status_code == 200
    text = json.dumps(mine.json())
    assert other.ref not in text and "Other stall" not in text
    assert mine.json()["settlement"]["stall"]["ref"] == scene.vendor.ref
    theirs = send(http(other.account), "GET", URL).json()["settlement"]
    assert (theirs["redemptions_completed"], theirs["coins_redeemed"]) == (0, 0)
    assert theirs["items_dispensed"]["total"] == 0 and theirs["stock"] == []


@pytest.mark.srs("FR-RDM-26", "FR-RDM-25")
def test_only_confirmed_handovers_count_not_waiting_or_cancelled_ones():
    scene = make_scene(price=70, stock=10, funds=500)
    hand_over(scene)
    waiting = start_via_api(http(scene.participant), scene)
    assert waiting.status_code == 201
    ref = waiting.json()["redemption"]["ref"]
    cancelled = start_via_api(http(scene.participant), scene)
    assert send(
        http(scene.participant), "DELETE", f"/api/redemptions/{cancelled.json()['redemption']['ref']}"
    )
    assert ref
    settlement = send(http(scene.vendor.account), "GET", URL).json()["settlement"]
    assert (settlement["redemptions_completed"], settlement["coins_redeemed"]) == (1, 70)
    assert settlement["items_dispensed"]["total"] == 1


@pytest.mark.srs("FR-RDM-17", "FR-RDM-26")
def test_the_settlement_body_holds_no_participant_value():
    scene = make_scene(price=70, stock=10, funds=500)
    hand_over(scene)
    text = json.dumps(send(http(scene.vendor.account), "GET", URL).json())
    participant = scene.participant
    for value in (participant.email, participant.unique_user_id, participant.full_name):
        assert value and value not in text
    for key in ("balance", "email", "mobile", "sap", "unique_user_id", "participant"):
        assert key not in text.lower()


@pytest.mark.srs("FR-RDM-12d", scope="infrastructure")
def test_without_a_shift_the_stall_account_alone_is_recorded():
    """FR-RDM-5 / FR-RDM-12d (4.12b2): PRIMARY Vendor confirmation records the stall account as operator."""
    scene = make_scene()
    row = hand_over(scene)
    assert (
        row.confirmed_by_id == scene.vendor.account_id and row.operator_account_id == scene.vendor.account_id
    )


@pytest.mark.srs("FR-RDM-26")
def test_only_a_stall_account_with_a_stall_may_read_it():
    scene = make_scene()
    assert send(http(make_staff(Role.VENDOR)), "GET", URL).status_code == 403  # a Vendor with no stall
    for person in (scene.participant, make_staff(Role.COIN_MANAGER), make_staff(Role.ADMIN)):
        assert send(http(person), "GET", URL).status_code == 403
    from django.test import Client

    assert Client().get(URL).status_code == 401


@pytest.mark.srs("FR-RDM-26")
def test_a_suspended_stall_still_reads_its_own_settlement():
    scene = make_scene(vendor_state="SUSPENDED")
    assert send(http(scene.vendor.account), "GET", URL).status_code == 200
