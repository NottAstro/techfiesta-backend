# ruff: noqa: S101, E501
"""4.12b2 §D.3 permission matrix & 403-before-lookup enforcement (ED-C16, O-3..O-5a)."""

from __future__ import annotations

import uuid

import pytest

from apps.accounts.models import Role
from apps.redemption.services import operators
from tests.ledger.helpers import make_staff
from tests.redemption.world import http, make_scene, new_key, send, start_via_api

pytestmark = pytest.mark.django_db


def test_operator_permission_matrix_and_immediate_revocation():
    scene = make_scene(funds=1000)
    vol_assigned = make_staff(Role.VOLUNTEER)
    vol_unassigned = make_staff(Role.VOLUNTEER)
    other_admin = make_staff(Role.ADMIN)
    coin_mgr = make_staff(Role.COIN_MANAGER)
    vendor = scene.vendor.account

    op = operators.assign(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        data={"account_id": vol_assigned.pk, "reason": "Stall duty"},
        correlation_id=uuid.uuid4(),
    )
    started = start_via_api(http(scene.participant), scene, key=new_key()).json()["redemption"]

    # 1) Unassigned Volunteer, Admin, Coin Manager, Participant -> 403 on every /vendor/* route
    for caller in (vol_unassigned, other_admin, coin_mgr, scene.participant):
        api = http(caller)
        assert api.get("/api/vendor/stall").status_code == 403
        assert api.get("/api/vendor/stall/qr.svg").status_code == 403
        assert api.get("/api/vendor/holds").status_code == 403
        assert send(api, "POST", "/api/vendor/redemptions/lookup", {"code": "AAAAAA"}).status_code == 403
        assert (
            send(
                api,
                "POST",
                "/api/vendor/redemptions/confirm",
                {"redemption": started["ref"]},
                key=new_key(),
            ).status_code
            == 403
        )
        assert api.get("/api/vendor/inventory").status_code == 403
        assert api.get("/api/vendor/settlement").status_code == 403
        assert api.get("/api/vendor/redemptions").status_code == 403

    # 2) Assigned Volunteer -> 200 on stall/holds/lookup/confirm/inventory/redemptions; 403 on QR & settlement
    vol_api = http(vol_assigned)
    st = vol_api.get("/api/vendor/stall")
    assert st.status_code == 200 and "qr_rotated_at" not in st.json()["stall"]
    assert vol_api.get("/api/vendor/stall/qr.svg").status_code == 403
    assert vol_api.get("/api/vendor/settlement").status_code == 403
    assert vol_api.get("/api/vendor/holds").status_code == 200
    assert vol_api.get("/api/vendor/inventory").status_code == 200
    assert vol_api.get("/api/vendor/redemptions").status_code == 200
    assert (
        send(vol_api, "POST", "/api/vendor/redemptions/lookup", {"code": started["code"]}).status_code == 200
    )

    # Other stall's items are unreachable (no stall identifier accepted in vendor routes; 404 on unknown ref).
    other_scene = make_scene(funds=500)
    other_r = start_via_api(http(other_scene.participant), other_scene, key=new_key()).json()["redemption"]
    assert (
        send(vol_api, "POST", "/api/vendor/redemptions/lookup", {"code": other_r["code"]}).status_code == 404
    )
    assert (
        send(
            vol_api,
            "POST",
            "/api/vendor/redemptions/confirm",
            {"redemption": other_r["ref"]},
            key=new_key(),
        ).status_code
        == 404
    )

    # 3) Vendor keeps 200 on QR & settlement & stall (with qr_rotated_at).
    v_api = http(vendor)
    assert "qr_rotated_at" in v_api.get("/api/vendor/stall").json()["stall"]
    assert v_api.get("/api/vendor/stall/qr.svg").status_code == 200
    assert v_api.get("/api/vendor/settlement").status_code == 200

    # 4) Ending assignment revokes stall access immediately on the next request.
    operators.end(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        operator_ref=op.ref,
        reason="Shift over",
        correlation_id=uuid.uuid4(),
    )
    assert vol_api.get("/api/vendor/stall").status_code == 403
    assert vol_api.get("/api/vendor/holds").status_code == 403
    assert vol_api.get("/api/vendor/redemptions").status_code == 403

    # 5) Admin operator routes refuse Vendor, Volunteer, Coin Manager, Event Coordinator, Participant (403).
    for caller in (vendor, vol_assigned, coin_mgr, make_staff(Role.EVENT_COORDINATOR), scene.participant):
        api = http(caller)
        assert api.get(f"/api/admin/vendors/{scene.vendor.ref}/operators").status_code == 403
        assert (
            send(
                api,
                "POST",
                f"/api/admin/vendors/{scene.vendor.ref}/operators",
                {"account_id": vol_unassigned.pk, "reason": "Unauthorized"},
            ).status_code
            == 403
        )
