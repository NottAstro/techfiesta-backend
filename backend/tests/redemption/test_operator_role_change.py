# ruff: noqa: S101
"""4.12b2 O-9 & redemption_verify checks 6..8: role-change releaser hook & integrity verifier."""

from __future__ import annotations

import uuid

import pytest
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.accounts.services import staff_accounts
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.redemption import verify as redemption_verify
from apps.redemption.models import Redemption, StallOperator
from apps.redemption.services import operators
from tests.ledger.helpers import make_staff
from tests.redemption.world import http, make_scene, make_world, new_ref, resolve_in_ledger, start_via_api

pytestmark = pytest.mark.django_db


def test_accounts_module_never_imports_redemption():
    import apps.accounts.services.role_change_releasers as rcr
    import apps.accounts.services.staff_accounts as sa

    assert "redemption" not in sa.__file__
    with open(rcr.__file__, encoding="utf-8") as fh:
        assert "redemption" not in fh.read()


def test_role_change_ends_live_assignment_atomically_and_rollback_preserves_it():
    scene = make_scene(funds=1000)
    vol = make_staff(Role.VOLUNTEER)
    op = operators.assign(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        data={"account_id": vol.pk, "reason": "Desk duty"},
        correlation_id=uuid.uuid4(),
    )

    # Simulated rollback of change_role rolls the ended assignment back with it.
    with pytest.raises(RuntimeError, match="boom"), transaction.atomic():
        staff_accounts.change_role(
            vol.pk,
            role=Role.EVENT_COORDINATOR,
            reason="Promotion test",
            actor=scene.admin,
            source_address=None,
        )
        raise RuntimeError("boom")
    op.refresh_from_db()
    assert op.ended_at is None
    assert http(vol).get("/api/vendor/stall").status_code == 200

    # Committed role change ends assignment under same correlation_id with cause=role_change.
    staff_accounts.change_role(
        vol.pk,
        role=Role.EVENT_COORDINATOR,
        reason="Promoted to EC",
        actor=scene.admin,
        source_address="127.0.0.1",
    )
    op.refresh_from_db()
    assert op.ended_at is not None and op.ended_by_id == scene.admin.pk and op.end_reason == "Role changed"
    role_ev = AuditLog.objects.filter(action=AuditAction.ROLE_ASSIGNED, target_id=str(vol.pk)).latest("id")
    end_ev = AuditLog.objects.filter(action=AuditAction.REDEMPTION_OPERATOR_ENDED).latest("id")
    assert end_ev.correlation_id == role_ev.correlation_id
    assert end_ev.metadata["cause"] == "role_change"
    assert http(vol).get("/api/vendor/stall").status_code == 403


def test_redemption_verify_checks_6_7_and_8_catch_planted_anomalies():
    scene = make_scene(funds=500)
    assert redemption_verify.problems() == []

    # Check 6: live operator row belonging to a non-VOLUNTEER (Bypass via raw DB update on account role)
    vol = make_staff(Role.VOLUNTEER)
    op = StallOperator.objects.create(
        ref=new_ref("SO-"),
        vendor=scene.vendor,
        account=vol,
        assigned_by=scene.admin,
        assigned_at=timezone.now(),
        assign_reason="Planted",
    )
    from apps.accounts.models import Account

    Account.objects.filter(pk=vol.pk).update(role=Role.COIN_MANAGER)
    assert any("non-VOLUNTEER" in p for p in redemption_verify.problems())

    # End it cleanly via DB so Check 6 clears, then plant Check 7 (VENDOR account as live operator).
    StallOperator.objects.filter(pk=op.pk).update(
        ended_at=timezone.now(), ended_by=scene.admin, end_reason="Clean"
    )
    v_acc = scene.vendor.account
    StallOperator.objects.create(
        ref=new_ref("SO-"),
        vendor=scene.vendor,
        account=v_acc,
        assigned_by=scene.admin,
        assigned_at=timezone.now(),
        assign_reason="Planted vendor",
    )
    probs = redemption_verify.problems()
    assert any("owns a vendor stall" in p for p in probs)

    # Check 8: CONFIRMED redemption with operator_account not Vendor and not live at confirmed_at.
    StallOperator.objects.filter(vendor=scene.vendor, account=v_acc, ended_at__isnull=True).update(
        ended_at=timezone.now(), ended_by=scene.admin, end_reason="Clean"
    )
    world = make_world()
    ids = resolve_in_ledger(world, settle=True)
    stranger = make_staff(Role.VOLUNTEER)
    Redemption.objects.filter(pk=world.redemption.pk).update(
        state="CONFIRMED",
        debit_entry_id=ids["debit"],
        settlement_entry_id=ids["settlement"],
        confirmed_by=world.vendor.account,
        operator_account=stranger,
        confirm_method="SELECTION",
        confirm_key="planted000001",
        confirmed_at=timezone.now(),
    )
    assert any("no live assignment at confirmed_at" in p for p in redemption_verify.problems())
    assert connection is not None and start_via_api is not None
