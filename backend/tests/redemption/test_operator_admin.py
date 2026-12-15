# ruff: noqa: S101, E501
"""4.12b2 Admin operator assignment/end routes, audit keys & lock ordering."""

from __future__ import annotations

import uuid

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.redemption.services import flow, operators
from tests.ledger.helpers import make_staff
from tests.redemption.world import http, make_scene, make_vendor, new_key, send, start_via_api

pytestmark = pytest.mark.django_db


def test_admin_assign_end_replay_reassign_and_validation():
    from apps.accounts.models import Account

    admin = make_staff(Role.ADMIN)
    vol = make_staff(Role.VOLUNTEER)
    Account.objects.filter(pk=vol.pk).update(email="vol.secret@example.invalid")
    vol.refresh_from_db()
    ec = make_staff(Role.EVENT_COORDINATOR)
    v1 = make_vendor()
    v2 = make_vendor()
    a_api = http(admin)

    # Missing reason -> 400
    bad = send(
        a_api, "POST", f"/api/admin/vendors/{v1.ref}/operators", {"account_id": vol.pk, "reason": "  "}
    )
    assert bad.status_code == 400

    # Non-VOLUNTEER account -> 409
    non_vol = send(
        a_api, "POST", f"/api/admin/vendors/{v1.ref}/operators", {"account_id": ec.pk, "reason": "Desk"}
    )
    assert non_vol.status_code == 409 and "account_id" in non_vol.json()["errors"]

    # Valid assign -> 201
    created = send(
        a_api,
        "POST",
        f"/api/admin/vendors/{v1.ref}/operators",
        {"account_id": vol.pk, "reason": "Day 1 shift"},
    )
    assert created.status_code == 201, created.content
    op_ref = created.json()["operator"]["ref"]
    assert created.json()["operator"]["ended_at"] is None

    # Second live assignment (even to v2) -> 409
    dup = send(
        a_api,
        "POST",
        f"/api/admin/vendors/{v2.ref}/operators",
        {"account_id": vol.pk, "reason": "Double assign"},
    )
    assert dup.status_code == 409 and "account_id" in dup.json()["errors"]

    # End requires reason -> 400; then 200; replay -> 200 replayed=True
    assert (
        send(a_api, "POST", f"/api/admin/vendors/{v1.ref}/operators/{op_ref}/end", {"reason": ""}).status_code
        == 400
    )
    ended = send(
        a_api,
        "POST",
        f"/api/admin/vendors/{v1.ref}/operators/{op_ref}/end",
        {"reason": "Shift complete"},
    )
    assert ended.status_code == 200 and ended.json()["replayed"] is False
    assert ended.json()["operator"]["ended_at"] is not None

    replayed = send(
        a_api,
        "POST",
        f"/api/admin/vendors/{v1.ref}/operators/{op_ref}/end",
        {"reason": "Shift complete"},
    )
    assert replayed.status_code == 200 and replayed.json()["replayed"] is True

    # Re-assigning creates a new row; GET returns newest first.
    reassigned = send(
        a_api,
        "POST",
        f"/api/admin/vendors/{v1.ref}/operators",
        {"account_id": vol.pk, "reason": "Shift 2"},
    )
    assert reassigned.status_code == 201
    op_ref2 = reassigned.json()["operator"]["ref"]
    assert op_ref2 != op_ref
    listed = a_api.get(f"/api/admin/vendors/{v1.ref}/operators").json()["operators"]
    assert [row["ref"] for row in listed] == [op_ref2, op_ref]

    # Audit metadata carries only IDs/refs/cause; Volunteer email never appears in audit rows.
    assign_ev = AuditLog.objects.filter(action=AuditAction.REDEMPTION_OPERATOR_ASSIGNED).latest("id")
    end_ev = AuditLog.objects.filter(action=AuditAction.REDEMPTION_OPERATOR_ENDED).latest("id")
    assert assign_ev.metadata == {"operator": op_ref2, "account_id": vol.pk}
    assert end_ev.metadata == {"operator": op_ref, "account_id": vol.pk, "cause": "admin"}
    assert "vol.secret@example.invalid" not in str(list(AuditLog.objects.values()))


def test_operator_confirm_takes_assignment_lock_after_g3_and_before_vendor():
    scene = make_scene(funds=1000)
    vol = make_staff(Role.VOLUNTEER)
    operators.assign(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        data={"account_id": vol.pk, "reason": "Lock test"},
        correlation_id=uuid.uuid4(),
    )
    started = start_via_api(http(scene.participant), scene, key=new_key()).json()["redemption"]

    with CaptureQueriesContext(connection) as cap:
        res = flow.confirm(
            stall_account=vol,
            ref=started["ref"],
            code=None,
            request_key=new_key(),
            correlation_id=uuid.uuid4(),
        )
        assert res.status == 200
    sqls = [q["sql"] for q in cap.captured_queries if "FOR " in q["sql"]]
    idx_bal = next(i for i, s in enumerate(sqls) if "ledger_balance" in s)
    idx_op = next(i for i, s in enumerate(sqls) if "redemption_stalloperator" in s)
    idx_vn = next(i for i, s in enumerate(sqls) if "redemption_vendor" in s)
    assert idx_bal < idx_op < idx_vn
