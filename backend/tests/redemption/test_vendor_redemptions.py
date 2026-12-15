# ruff: noqa: S101, E501
"""AT-RDM-11 & O-5a: GET /api/vendor/redemptions scoping for PRIMARY (Vendor) and OPERATOR (Volunteer)."""

from __future__ import annotations

import uuid

import pytest

from apps.accounts.models import Role
from apps.redemption.services import operators
from tests.redemption.world import (
    funded_participant,
    http,
    make_scene,
    named_staff,
    new_key,
    send,
    start_via_api,
)

pytestmark = pytest.mark.django_db

VENDOR_KEYS = {
    "redemption",
    "participant_name",
    "item",
    "price_coins",
    "state",
    "created_at",
    "confirmed_at",
    "method",
    "operator",
}
OPERATOR_KEYS = VENDOR_KEYS - {"operator"}


@pytest.mark.srs("AT-RDM-11", "FR-RDM-17", "NFR-PRIV-1")
def test_vendor_redemptions_o5a_scoping_filters_and_pii_exclusion():
    scene = make_scene(funds=2000)
    other_scene = make_scene(funds=1000)
    vol1 = named_staff(Role.VOLUNTEER, full_name="Vol One")
    vol2 = named_staff(Role.VOLUNTEER, full_name="Vol Two")

    # 1) vol1 early assignment confirms r_early, then ended.
    op1 = operators.assign(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        data={"account_id": vol1.pk, "reason": "Shift 1"},
        correlation_id=uuid.uuid4(),
    )
    p_early = funded_participant(
        balance=500, full_name="Secret Early", email="early@example.invalid", sap="9100000011"
    )
    r_early = start_via_api(http(p_early), scene, key=new_key()).json()["redemption"]
    assert (
        send(
            http(vol1),
            "POST",
            "/api/vendor/redemptions/confirm",
            {"redemption": r_early["ref"]},
            key=new_key(),
        ).status_code
        == 200
    )
    operators.end(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        operator_ref=op1.ref,
        reason="Break",
        correlation_id=uuid.uuid4(),
    )

    # 2) vol1 re-assigned later -> confirms r_now (SELECTION).
    operators.assign(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        data={"account_id": vol1.pk, "reason": "Shift 2"},
        correlation_id=uuid.uuid4(),
    )
    p_now = funded_participant(
        balance=500, full_name="Current Person", email="curr@example.invalid", sap="9100000022"
    )
    r_now = start_via_api(http(p_now), scene, key=new_key()).json()["redemption"]
    assert (
        send(
            http(vol1), "POST", "/api/vendor/redemptions/confirm", {"redemption": r_now["ref"]}, key=new_key()
        ).status_code
        == 200
    )

    # 3) vol2 suspended/active confirms r_vol2; Vendor confirms r_vendor; PENDING r_pending & other_scene row exist.
    operators.end(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        operator_ref=operators.list_for_vendor(vendor_ref=scene.vendor.ref)[0]["ref"],
        reason="Temp",
        correlation_id=uuid.uuid4(),
    )
    # Actually keep vol1 live and assign vol2? Partial unique index allows multiple volunteers per stall!
    assert False if len(operators.list_for_vendor(vendor_ref=scene.vendor.ref)) < 2 else True
    operators.assign(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        data={"account_id": vol1.pk, "reason": "Shift 3"},
        correlation_id=uuid.uuid4(),
    )
    # Wait: test r_early (before Shift 3!), r_shift2 (wait - confirm under Shift 3 for active vol1):
    p_s3 = funded_participant(
        balance=500, full_name="Shift3 Person", email="s3@example.invalid", sap="9100000033"
    )
    r_s3 = start_via_api(http(p_s3), scene, key=new_key()).json()["redemption"]
    assert (
        send(
            http(vol1),
            "POST",
            "/api/vendor/redemptions/confirm",
            {"redemption": r_s3["ref"], "code": r_s3["code"]},
            key=new_key(),
        ).status_code
        == 200
    )

    operators.assign(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        data={"account_id": vol2.pk, "reason": "Vol2"},
        correlation_id=uuid.uuid4(),
    )
    p_v2 = funded_participant(balance=500, full_name="Vol2 PeerSecret")
    r_v2 = start_via_api(http(p_v2), scene, key=new_key()).json()["redemption"]
    assert (
        send(
            http(vol2), "POST", "/api/vendor/redemptions/confirm", {"redemption": r_v2["ref"]}, key=new_key()
        ).status_code
        == 200
    )

    p_prim = funded_participant(balance=500, full_name="Vendor PeerSecret")
    r_prim = start_via_api(http(p_prim), scene, key=new_key()).json()["redemption"]
    assert (
        send(
            http(scene.vendor.account),
            "POST",
            "/api/vendor/redemptions/confirm",
            {"redemption": r_prim["ref"]},
            key=new_key(),
        ).status_code
        == 200
    )

    p_pend = funded_participant(balance=500, full_name="Pending PeerSecret")
    start_via_api(http(p_pend), scene, key=new_key())

    p_other = funded_participant(balance=500, full_name="OtherStall Secret")
    r_other = start_via_api(http(p_other), other_scene, key=new_key()).json()["redemption"]
    send(
        http(other_scene.vendor.account),
        "POST",
        "/api/vendor/redemptions/confirm",
        {"redemption": r_other["ref"]},
        key=new_key(),
    )

    # OPERATOR (vol1) sees ONLY r_s3 (own confirmation under Shift 3), no operator key, no peers, no earlier shifts!
    op_resp = http(vol1).get("/api/vendor/redemptions")
    assert op_resp.status_code == 200
    op_rows = op_resp.json()["results"]
    assert [row["redemption"] for row in op_rows] == [r_s3["ref"]]
    assert set(op_rows[0]) == OPERATOR_KEYS
    op_raw = str(op_resp.json())
    for forbidden_str in (
        "Secret Early",
        "Current Person",
        "Vol2 PeerSecret",
        "Vendor PeerSecret",
        "Pending PeerSecret",
        "OtherStall Secret",
        "s3@example.invalid",
        "9100000033",
        p_s3.unique_user_id,
    ):
        assert forbidden_str not in op_raw

    # OPERATOR state filter != CONFIRMED -> 400 VALIDATION_FAILED (NOT_ACCEPTED); NUL -> 400.
    bad_state = http(vol1).get("/api/vendor/redemptions?state=PENDING")
    assert bad_state.status_code == 400 and bad_state.json()["code"] == "VALIDATION_FAILED"
    assert bad_state.json().get("reason") == "NOT_ACCEPTED"
    assert http(vol1).get("/api/vendor/redemptions?method=CODE%00").status_code == 400
    assert len(http(vol1).get("/api/vendor/redemptions?method=SELECTION").json()["results"]) == 0
    assert len(http(vol1).get("/api/vendor/redemptions?method=CODE").json()["results"]) == 1

    # PRIMARY (Vendor) sees all 6 redemptions of its stall (none from other_scene) with operator name.
    v_resp = http(scene.vendor.account).get("/api/vendor/redemptions")
    assert v_resp.status_code == 200
    v_rows = v_resp.json()["results"]
    assert len(v_rows) == 6
    for row in v_rows:
        assert set(row) == VENDOR_KEYS
    assert "OtherStall Secret" not in str(v_resp.json())
    assert http(scene.vendor.account).get("/api/vendor/redemptions?state=PENDING").json()["count"] == 1
