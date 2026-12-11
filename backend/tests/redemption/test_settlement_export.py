"""The two Admin exports (4.12b1 plan sections 4, 5, 6; FR-RDM-28, FR-ANL-21, FR-ANL-22)."""

from __future__ import annotations

import csv
import io

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.redemption.models import InventoryItem
from tests.ledger.helpers import make_staff
from tests.redemption.settlement_support import admin_client, debit_without_dispense, hand_over
from tests.redemption.world import http, make_scene, make_world, send

pytestmark = pytest.mark.django_db

SETTLEMENT = "/api/admin/redemption/export/settlement"
INVENTORY = "/api/admin/redemption/export/inventory"


def _table(response) -> list[list[str]]:
    assert response.status_code == 200, response.content
    text = response.content.decode("utf-8")
    assert text.startswith("\ufeff")
    return list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))


@pytest.mark.srs("FR-RDM-28", "FR-ANL-21", "FR-ANL-22")
def test_the_settlement_export_is_a_csv_with_headers_and_an_audit_row():
    scene = make_scene(price=70, stock=10, funds=500)
    hand_over(scene)
    bad = make_world(price=70)
    debit_without_dispense(bad)
    admin = make_staff(Role.ADMIN)
    response = send(http(admin), "GET", SETTLEMENT)
    assert response["Content-Type"] == "text/csv; charset=utf-8"
    assert response["Cache-Control"] == "no-store" and response["X-Content-Type-Options"] == "nosniff"
    assert "attachment" in response["Content-Disposition"]
    table = _table(response)
    header = table[0]
    rows = {r[header.index("stall_ref")]: dict(zip(header, r, strict=True)) for r in table[1:]}
    assert rows[scene.vendor.ref]["coins_debited"] == "140" or rows[scene.vendor.ref]["coins_debited"] == "70"
    assert rows[scene.vendor.ref]["divergent"] == "no"
    assert (
        rows[bad.vendor.ref]["divergent"] == "yes" and rows[bad.vendor.ref]["flags"] == "COINS_WITHOUT_STOCK"
    )
    audit = AuditLog.objects.get(action="redemption.settlement_exported")
    assert audit.actor_id == admin.pk and audit.metadata == {"report": "settlement", "row_count": 2}
    assert audit.reason == "" and audit.created_at is not None


@pytest.mark.srs("FR-RDM-28", "FR-ANL-22")
def test_the_inventory_export_lists_every_pool_and_is_audited():
    shared = make_scene(price=70, stock=10, funds=0)
    per_stall = make_scene(price=30, stock=4, funds=0, scope="PER_VENDOR")
    admin = make_staff(Role.ADMIN)
    table = _table(send(http(admin), "GET", INVENTORY))
    header = table[0]
    rows = [dict(zip(header, r, strict=True)) for r in table[1:]]
    pools = {(r["item_ref"], r["stall_ref"]): r for r in rows}
    assert pools[(shared.item.ref, "")]["stock_remaining"] == "10"
    assert pools[(per_stall.item.ref, per_stall.vendor.ref)]["stock_remaining"] == "4"
    audit = AuditLog.objects.get(action="redemption.inventory_exported")
    assert audit.actor_id == admin.pk and audit.metadata == {"report": "inventory", "row_count": len(rows)}
    assert "@" not in str(audit.metadata)


@pytest.mark.srs("FR-RDM-28")
@pytest.mark.parametrize("url", [SETTLEMENT, INVENTORY])
def test_only_an_admin_may_export_and_a_refusal_writes_no_audit_row(url):
    scene = make_scene()
    for person in (make_staff(Role.COIN_MANAGER), scene.vendor.account, scene.participant):
        assert send(http(person), "GET", url).status_code == 403
    from django.test import Client

    assert Client().get(url).status_code == 401
    assert not AuditLog.objects.filter(
        action__endswith="_exported", action__startswith="redemption."
    ).exists()


@pytest.mark.srs("FR-RDM-28", "FR-ANL-22")
def test_a_staff_typed_name_cannot_inject_a_spreadsheet_formula():
    scene = make_scene(stock=3, funds=0)
    InventoryItem.objects.filter(pk=scene.item.pk).update(name='=HYPERLINK("http://x","y")')
    table = _table(send(admin_client(), "GET", INVENTORY))
    names = [r[table[0].index("item_name")] for r in table[1:]]
    assert names and all(not n.startswith("=") for n in names) and any(n.startswith("'=") for n in names)


@pytest.mark.srs("FR-ANL-22")
def test_the_export_read_runs_under_a_raised_statement_timeout_for_its_transaction_only(monkeypatch):
    from apps.redemption.services import settlement

    seen: list[tuple[float | None, ...]] = []
    real = settlement.local_timeouts

    def spy(**kwargs):
        seen.append(tuple(sorted(kwargs.items())))
        return real(**kwargs)

    monkeypatch.setattr(settlement, "local_timeouts", spy)
    make_scene()
    assert send(admin_client(), "GET", INVENTORY).status_code == 200
    assert seen == [(("statement", 120),)]
