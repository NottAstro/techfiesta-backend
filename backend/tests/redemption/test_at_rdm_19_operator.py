# ruff: noqa: S101
"""AT-RDM-19, FR-RDM-5, FR-RDM-12c, FR-RDM-12d: operator selection vs code equivalence & fallback."""

from __future__ import annotations

import uuid

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.ledger.models import LedgerEntry
from apps.redemption.models import Redemption, StockMovement
from apps.redemption.services import operators
from tests.ledger.helpers import make_staff
from tests.redemption.world import (
    funded_participant,
    http,
    make_scene,
    make_world,
    new_key,
    resolve_in_ledger,
    send,
    start_via_api,
)

pytestmark = pytest.mark.django_db


@pytest.mark.srs("AT-RDM-19", "FR-RDM-5", "FR-RDM-12c", "FR-RDM-12d")
def test_operator_selection_and_code_produce_identical_entries_and_audit():
    scene = make_scene(funds=1000)
    vol = make_staff(Role.VOLUNTEER)
    op = operators.assign(
        actor_id=scene.admin.pk,
        vendor_ref=scene.vendor.ref,
        data={"account_id": vol.pk, "reason": "Afternoon desk"},
        correlation_id=uuid.uuid4(),
    )
    assert op.ended_at is None

    p_api = http(scene.participant)
    p2 = funded_participant(balance=500)
    p2_api = http(p2)

    r_sel = start_via_api(p_api, scene, key=new_key()).json()["redemption"]
    r_code = start_via_api(p2_api, scene, key=new_key()).json()["redemption"]

    vol_api = http(vol)
    # Selection confirmation (FR-RDM-12c)
    c1 = send(
        vol_api,
        "POST",
        "/api/vendor/redemptions/confirm",
        {"redemption": r_sel["ref"]},
        key=new_key(),
    )
    assert c1.status_code == 200, c1.content
    assert c1.json()["redemption"]["method"] == "SELECTION"

    # Code confirmation (FR-RDM-12a/c)
    c2 = send(
        vol_api,
        "POST",
        "/api/vendor/redemptions/confirm",
        {"redemption": r_code["ref"], "code": r_code["code"].lower()},
        key=new_key(),
    )
    assert c2.status_code == 200, c2.content
    assert c2.json()["redemption"]["method"] == "CODE"

    row_sel = Redemption.objects.get(ref=r_sel["ref"])
    row_code = Redemption.objects.get(ref=r_code["ref"])
    for r in (row_sel, row_code):
        assert r.state == "CONFIRMED"
        assert r.confirmed_by_id == scene.vendor.account_id
        assert r.operator_account_id == vol.pk
        debit = LedgerEntry.objects.get(pk=r.debit_entry_id)
        settle = LedgerEntry.objects.get(pk=r.settlement_entry_id)
        assert debit.type == "REDEMPTION_DEBIT" and settle.type == "VENDOR_SETTLEMENT"
        mv = StockMovement.objects.get(redemption=r, kind="DISPENSE")
        assert mv.actor_id == vol.pk
        ev = AuditLog.objects.filter(action=AuditAction.REDEMPTION_CONFIRMED, target_id=r.ref).latest("id")
        assert ev.actor_id == vol.pk
        assert ev.metadata["operator"] == vol.pk
        assert ev.metadata["operator_role"] == "OPERATOR"

    # Vendor PRIMARY confirmation records operator_account = vendor account & operator_role = PRIMARY.
    p3 = funded_participant(balance=500)
    r_prim = start_via_api(http(p3), scene, key=new_key()).json()["redemption"]
    c3 = send(
        http(scene.vendor.account),
        "POST",
        "/api/vendor/redemptions/confirm",
        {"redemption": r_prim["ref"]},
        key=new_key(),
    )
    assert c3.status_code == 200
    row_prim = Redemption.objects.get(ref=r_prim["ref"])
    assert row_prim.confirmed_by_id == scene.vendor.account_id
    assert row_prim.operator_account_id == scene.vendor.account_id
    ev3 = AuditLog.objects.filter(action=AuditAction.REDEMPTION_CONFIRMED, target_id=row_prim.ref).latest(
        "id"
    )
    assert ev3.metadata["operator"] == scene.vendor.account_id
    assert ev3.metadata["operator_role"] == "PRIMARY"


@pytest.mark.srs("FR-RDM-12d")
def test_historical_null_operator_row_stays_readable_in_vendor_redemptions():
    """FR-RDM-12d fallback: redemption_operator_required is NOT VALID so historical NULL rows stay valid,
    and vendor-redemptions serializer formats operator_account=None as operator=None."""
    from django.db import connection

    from apps.redemption.payloads import vendor_redemption_row

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT convalidated FROM pg_constraint WHERE conname = 'redemption_operator_required'"
        )
        row = cursor.fetchone()
    assert row is not None and row[0] is False

    world = make_world()
    ledger_ids = resolve_in_ledger(world, settle=True)
    legacy_row = Redemption(
        ref=world.redemption.ref,
        participant=world.participant,
        vendor=world.vendor,
        item=world.item,
        price_coins=world.redemption.price_coins,
        state="CONFIRMED",
        debit_entry_id=ledger_ids["debit"],
        settlement_entry_id=ledger_ids["settlement"],
        confirmed_by=world.vendor.account,
        operator_account=None,
        confirm_method="SELECTION",
        confirm_key="legacy000001",
        confirmed_at=timezone.now(),
        created_at=timezone.now(),
    )
    payload = vendor_redemption_row(legacy_row, include_operator=True)
    assert payload["redemption"] == world.redemption.ref
    assert payload["operator"] is None
