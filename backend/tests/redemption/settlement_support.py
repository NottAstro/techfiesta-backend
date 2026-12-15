"""TEST-ONLY helpers for the 4.12b1 settlement tests: real confirmed handovers through the routes, and rows
planted as the owner role to make the divergences the reports must catch."""

from __future__ import annotations

from apps.accounts.models import Role
from apps.redemption.models import Redemption, StockMovement
from tests.ledger.helpers import make_staff
from tests.redemption.world import (
    http,
    make_movement,
    new_key,
    resolve_in_ledger,
    send,
    start_via_api,
)


def hand_over(scene, *, client=None) -> Redemption:
    """The participant starts a redemption at the scene's stall and the stall confirms it by code."""
    started = start_via_api(client or http(scene.participant), scene)
    assert started.status_code == 201, started.content
    row = Redemption.objects.get(ref=started.json()["redemption"]["ref"])
    done = send(
        http(scene.vendor.account),
        "POST",
        "/api/vendor/redemptions/confirm",
        {"redemption": row.ref, "code": row.code},
        key=new_key(),
    )
    assert done.status_code == 200, done.content
    return Redemption.objects.get(pk=row.pk)


def admin_client():
    return http(make_staff(Role.ADMIN))


def coin_manager_client():
    return http(make_staff(Role.COIN_MANAGER))


def adjust(client, scene, kind: str, quantity: int, **extra):
    body = {"kind": kind, "quantity": quantity, "reason": "Counted again", **extra}
    response = send(
        client, "POST", f"/api/admin/inventory/items/{scene.item.ref}/adjustments", body, key=new_key()
    )
    assert response.status_code == 201, response.content
    return response


def debit_without_dispense(world) -> None:
    """The ledger side of a confirmation with no stock movement (coins debited, stock never left)."""
    entries = resolve_in_ledger(world, settle=True)
    Redemption.objects.filter(pk=world.redemption.pk).update(
        state="CONFIRMED",
        debit_entry_id=entries["debit"],
        settlement_entry_id=entries["settlement"],
        confirmed_by_id=world.vendor.account_id,
        operator_account_id=world.vendor.account_id,
        confirm_method="CODE",
        confirm_key=new_key(),
        confirmed_at="2026-12-11T00:00:00Z",
    )


def dispense_without_debit(world) -> StockMovement:
    """A DISPENSE movement for a redemption that was never debited (stock left, no coins)."""
    return make_movement(
        world.item,
        kind="DISPENSE",
        quantity=1,
        d_total=0,
        d_remaining=0,
        d_reserved=-1,
        d_dispensed=1,
        vendor=world.vendor,
        redemption=world.redemption,
        reason="",
        actor_type="STAFF",
        actor=world.vendor.account,
        request_key=None,
        request_hash=None,
    )
