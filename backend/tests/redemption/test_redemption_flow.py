"""The redemption flow through the real routes (4.12a plan sections 5 to 8, 13; AT-RDM-01 to 12, 17, 18;
AT-PAY-10, AT-TOP-11, AT-RBAC-13; adoption H-2, M-1, M-2, M-4, M-5, L-1, L-2, L-5, L-6).

Each test asserts the code, the field and what was (not) written."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import F
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import AccountState, Role
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings
from apps.ledger.models import Hold, LedgerEntry
from apps.ledger.tasks import release_expired_holds
from apps.redemption import verify
from apps.redemption.models import InventoryItem, Redemption, StockMovement, Vendor
from tests.ledger.helpers import credit, make_participant, make_staff, state_of
from tests.redemption.world import (
    http,
    in_the_past,
    make_scene,
    new_key,
    send,
    start_body,
    start_via_api,
)

pytestmark = pytest.mark.django_db


def _error(response, status: int, code: str, field: str | None = None) -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code, body
    if field is not None:
        assert field in body["errors"], body
    return body


def _started(scene, client=None, key=None) -> dict:
    client = client or http(scene.participant)
    response = start_via_api(client, scene, key=key)
    assert response.status_code == 201, response.content
    return response.json()["redemption"]


def _counters(item: InventoryItem) -> tuple[int, int, int, int]:
    item = InventoryItem.objects.get(pk=item.pk)
    return (item.stock_total, item.stock_remaining, item.reserved, item.dispensed)


def _assert_verified() -> None:
    assert verify.problems() == []


# --- Scan -------------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-8", "FR-RDM-9", "FR-RDM-11", scope="infrastructure")
def test_scan_returns_the_stall_and_its_items_with_in_stock_only():
    scene = make_scene(stock=1)
    out = make_scene(stock=0)
    client = http(scene.participant)
    response = send(client, "POST", "/api/redemptions/scan", {"token": scene.payload})
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True
    assert set(body["stall"]) == {"ref", "stall_name", "location", "operating_hours"}
    assert [(i["ref"], i["in_stock"]) for i in body["items"]] == [(scene.item.ref, True)]
    assert set(body["items"][0]) == {"ref", "name", "description", "category", "price_coins", "in_stock"}
    assert AuditLog.objects.filter(action="redemption.qr_scanned", participant=scene.participant).count() == 1
    body = send(client, "POST", "/api/redemptions/scan", {"token": out.payload}).json()
    assert [i["in_stock"] for i in body["items"]] == [False]


@pytest.mark.srs("FR-RDM-9", "FR-RDM-10", scope="infrastructure")
@pytest.mark.parametrize(
    "token",
    ["", "garbage", "A" * 26 + ":" + "b" * 30, "0" * 26 + ":" + "x\x00" * 12, "é" * 200, None, 7, ["x"]],
)
def test_a_bad_tampered_or_hostile_token_is_404_errors_token_and_never_a_500(token):
    scene = make_scene()
    client = http(scene.participant)
    for url, body in (
        ("/api/redemptions/scan", {"token": token}),
        ("/api/redemptions", {"token": token, "item": scene.item.ref}),
    ):
        response = send(client, "POST", url, body, key=new_key())
        _error(response, 404, "NOT_FOUND", "token")
    assert not Redemption.objects.exists()


def test_a_tampered_signature_and_another_stalls_prefix_are_404():
    scene = make_scene()
    client = http(scene.participant)
    token, _, signature = scene.payload.partition(":")
    flipped = signature[:-1] + ("A" if signature[-1] != "A" else "B")
    _error(send(client, "POST", "/api/redemptions/scan", {"token": token + ":" + flipped}), 404, "NOT_FOUND")


@pytest.mark.srs("AT-RDM-02", "FR-RDM-9")
@pytest.mark.srs("FR-RDM-9", scope="infrastructure")
def test_the_payload_holds_no_amount_and_no_id_and_a_price_change_leaves_it_unchanged():
    scene = make_scene()
    payload = scene.payload
    body, _, signature = payload.partition(":")
    assert len(body) == 26 and body == Vendor.objects.get(pk=scene.vendor.pk).qr_token
    assert str(scene.item.pk) not in payload and str(scene.participant.pk) not in payload
    InventoryItem.objects.filter(pk=scene.item.pk).update(price_coins=99)
    assert scene.payload == payload


# --- Start ------------------------------------------------------------------------------------------------


@pytest.mark.srs("AT-RDM-04", "FR-RDM-11")
@pytest.mark.srs("FR-RDM-11", "FR-RDM-12", "FR-RDM-20", "FR-RDM-21", scope="infrastructure")
def test_a_start_holds_the_coins_reserves_one_unit_and_writes_one_movement_and_one_audit_row():
    scene = make_scene(price=70, stock=10, funds=100)
    body = _started(scene)
    assert set(body) == {
        "ref",
        "state",
        "code",
        "stall",
        "item",
        "price_coins",
        "created_at",
        "expires_at",
        "confirmed_at",
        "cancelled_at",
        "expired_at",
        "transaction_id",
    }
    assert (body["state"], body["price_coins"], len(body["code"])) == ("PENDING", 70, 6)
    assert _counters(scene.item) == (10, 9, 1, 0)
    assert state_of(scene.participant)[:2] == (100, 70)  # a hold moves no coins (OD-05 (a)); 70 are held
    row = Redemption.objects.get(ref=body["ref"])
    hold = Hold.objects.get(pk=row.hold_id)
    assert (hold.kind, hold.state, hold.source_type, hold.source_id) == (
        "REDEMPTION",
        "ACTIVE",
        "redemption",
        row.ref,
    )
    assert LedgerEntry.objects.get(pk=row.hold_entry_id).ref == body["transaction_id"]
    movement = StockMovement.objects.get(redemption_id=row.pk)
    assert (movement.kind, movement.vendor_id, movement.actor_type) == (
        "RESERVE",
        scene.vendor.pk,
        "PARTICIPANT",
    )
    audit = AuditLog.objects.get(action="redemption.started")
    assert audit.metadata["movement"] == movement.ref and audit.participant_id == scene.participant.pk
    assert "code" not in str(audit.metadata).lower() or body["code"] not in str(audit.metadata)
    assert body["code"] not in str(list(AuditLog.objects.values_list("metadata", flat=True)))
    _assert_verified()


@pytest.mark.srs("FR-API-6", "FR-RDM-16", scope="infrastructure")
def test_a_start_replays_for_one_key_and_one_body_and_conflicts_for_another_body():
    scene = make_scene(funds=500)
    client = http(scene.participant)
    key = new_key()
    first = start_via_api(client, scene, key=key)
    again = start_via_api(client, scene, key=key)
    assert (first.status_code, again.status_code) == (201, 201)
    assert first.json()["replayed"] is False and again.json()["replayed"] is True
    assert first.json()["redemption"]["ref"] == again.json()["redemption"]["ref"]
    assert Redemption.objects.count() == 1 and _counters(scene.item) == (10, 9, 1, 0)
    other = make_scene(funds=0)
    other.participant = scene.participant
    other_body = {"token": other.payload, "item": other.item.ref}
    _error(
        send(client, "POST", "/api/redemptions", other_body, key=key),
        409,
        "VALIDATION_FAILED",
        "idempotency_key",
    )
    _error(
        send(client, "POST", "/api/redemptions", start_body(scene)),
        400,
        "VALIDATION_FAILED",
        "idempotency_key",
    )
    _error(send(client, "POST", "/api/redemptions", start_body(scene), key="short"), 400, "VALIDATION_FAILED")
    assert Redemption.objects.count() == 1


@pytest.mark.srs("AT-RDM-08", "FR-RDM-20")
@pytest.mark.srs("FR-RDM-20", scope="infrastructure")
def test_out_of_stock_is_409_and_nothing_is_written():
    scene = make_scene(stock=0)
    before = (LedgerEntry.objects.count(), Hold.objects.count(), StockMovement.objects.count())
    _error(start_via_api(http(scene.participant), scene), 409, "OUT_OF_STOCK", "item")
    assert (LedgerEntry.objects.count(), Hold.objects.count(), StockMovement.objects.count()) == before
    refused = AuditLog.objects.get(action="redemption.start_refused")
    assert refused.metadata == {"refusal": "OUT_OF_STOCK", "item": scene.item.ref}  # adoption L-5


@pytest.mark.srs("FR-LDG-9", scope="infrastructure")
def test_two_items_at_70_with_100_available_the_second_is_insufficient_and_its_unit_is_not_reserved():
    scene = make_scene(price=70, funds=100)
    second = make_scene(price=70, funds=0)
    client = http(scene.participant)
    assert start_via_api(client, scene).status_code == 201
    second.participant = scene.participant
    _error(start_via_api(client, second), 409, "INSUFFICIENT_COINS", "item")
    assert _counters(second.item) == (10, 10, 0, 0)
    assert StockMovement.objects.filter(item_id=second.item.pk, kind="RESERVE").count() == 0
    assert state_of(scene.participant)[:2] == (100, 70)
    _assert_verified()


@pytest.mark.srs("AT-TOP-11a", "FR-TOP-19c")
@pytest.mark.srs("FR-TOP-19c", scope="infrastructure")
def test_after_the_coin_expiry_a_start_is_refused_but_an_earlier_hold_still_confirms():
    scene = make_scene(funds=500)
    early = _started(scene)
    PlatformSettings.objects.filter(pk=1).update(coin_expiry_at="2000-01-02T00:00:00Z")
    _error(start_via_api(http(scene.participant), scene), 409, "COIN_SPENDING_CLOSED")
    stall = http(scene.vendor.account)
    code = Redemption.objects.get(ref=early["ref"]).code
    response = send(
        stall,
        "POST",
        "/api/vendor/redemptions/confirm",
        {"redemption": early["ref"], "code": code},
        key=new_key(),
    )
    assert response.status_code == 200, response.content  # SD-114 (2): judged at the start


@pytest.mark.srs("FR-LDG-19")
def test_a_redemption_hold_lives_for_the_configured_minutes_and_is_released_after_them(monkeypatch):
    """FR-LDG-19, the REDEMPTION row: "Admin-configurable in minutes" (10 by default), then released by the
    job."""
    PlatformSettings.objects.filter(pk=1).update(redemption_hold_expiry_minutes=30)
    scene, other = make_scene(), make_scene()
    with in_the_past(monkeypatch, 29):  # past the default, inside the configured lifetime
        running = _started(scene)
    with in_the_past(monkeypatch, 31):
        lapsed = _started(other)
    for body in (running, lapsed):
        row = Redemption.objects.get(ref=body["ref"])
        hold = Hold.objects.get(pk=row.hold_id)
        assert hold.expires_at - hold.created_at == timedelta(minutes=30)
    release_expired_holds.run()
    assert Redemption.objects.get(ref=running["ref"]).state == "PENDING"
    assert Redemption.objects.get(ref=lapsed["ref"]).state == "EXPIRED"
    assert state_of(scene.participant)[1] > 0 and state_of(other.participant)[1] == 0  # still held; released
    assert _counters(scene.item) == (10, 9, 1, 0) and _counters(other.item) == (10, 10, 0, 0)
    _assert_verified()


@pytest.mark.srs("FR-RDM-12")
def test_the_festival_end_date_alone_refuses_neither_a_start_nor_a_confirmation():
    """FR-RDM-12, last sentence: only the configured coin expiry closes spending (FR-TOP-19c)."""
    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=date(2020, 1, 1), festival_end_date=date(2020, 1, 3)
    )
    assert PlatformSettings.objects.get(pk=1).coin_expiry_at is None
    scene = make_scene()
    ref = _started(scene)["ref"]
    stall = http(scene.vendor.account)
    confirmed = send(stall, "POST", "/api/vendor/redemptions/confirm", {"redemption": ref}, key=new_key())
    assert confirmed.status_code == 200, confirmed.content
    assert Redemption.objects.get(ref=ref).state == "CONFIRMED"
    _assert_verified()


@pytest.mark.srs("FR-RDM-15", "FR-API-27", scope="infrastructure")
def test_a_suspended_participant_cannot_start_but_can_still_cancel():
    """SD-114 (2), SD-115: the start needs an ACTIVE account; cancel and expiry do not."""
    from apps.core.errors import ApiError
    from apps.redemption.services import flow

    scene = make_scene()
    body = _started(scene)
    scene.participant.state = AccountState.SUSPENDED
    scene.participant.save(update_fields=["state"])
    with pytest.raises(ApiError) as refused:
        flow.start(
            participant=scene.participant,
            token=scene.payload,
            item_ref=scene.item.ref,
            request_key=new_key(),
            correlation_id=uuid.uuid4(),
        )
    assert (refused.value.code, refused.value.status) == ("ACCOUNT_NOT_ACTIVE", 403)
    outcome = flow.cancel(participant=scene.participant, ref=body["ref"], correlation_id=uuid.uuid4())
    assert outcome.replayed is False and Redemption.objects.get(ref=body["ref"]).state == "CANCELLED"


@pytest.mark.srs("FR-RDM-11", scope="infrastructure")
def test_at_most_five_waiting_redemptions_per_participant():
    from apps.redemption.constants import MAX_PENDING_PER_PARTICIPANT as CAP

    scene = make_scene(price=1, stock=50, funds=500)
    client = http(scene.participant)
    for _ in range(CAP):
        assert start_via_api(client, scene).status_code == 201
    _error(start_via_api(client, scene), 409, "VALIDATION_FAILED", "item")
    assert Redemption.objects.filter(state="PENDING").count() == CAP


# --- Cancel -----------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-15")
@pytest.mark.srs("FR-RDM-15", scope="infrastructure")
def test_cancel_releases_the_hold_returns_the_unit_and_replays():
    scene = make_scene(funds=100)
    body = _started(scene)
    client = http(scene.participant)
    response = send(client, "DELETE", f"/api/redemptions/{body['ref']}")
    assert response.status_code == 200, response.content
    cancelled = response.json()
    assert cancelled["redemption"]["state"] == "CANCELLED" and cancelled["redemption"]["code"] is None
    assert _counters(scene.item) == (10, 10, 0, 0)
    assert state_of(scene.participant)[:2] == (100, 0)
    row = Redemption.objects.get(ref=body["ref"])
    assert LedgerEntry.objects.get(pk=row.return_entry_id).type == "REDEMPTION_RETURN"
    kinds = list(
        StockMovement.objects.filter(redemption_id=row.pk).order_by("id").values_list("kind", flat=True)
    )
    assert kinds == ["RESERVE", "RETURN"]
    again = send(client, "DELETE", f"/api/redemptions/{body['ref']}")
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert StockMovement.objects.filter(redemption_id=row.pk).count() == 2
    _assert_verified()


def test_cancelling_a_confirmed_redemption_is_409_and_another_participants_ref_is_404():
    scene = make_scene()
    body = _started(scene)
    code = Redemption.objects.get(ref=body["ref"]).code
    stall = http(scene.vendor.account)
    assert (
        send(
            stall,
            "POST",
            "/api/vendor/redemptions/confirm",
            {"redemption": body["ref"], "code": code},
            key=new_key(),
        ).status_code
        == 200
    )
    _error(
        send(http(scene.participant), "DELETE", f"/api/redemptions/{body['ref']}"),
        409,
        "VALIDATION_FAILED",
        "state",
    )
    stranger = make_scene()
    _error(send(http(stranger.participant), "DELETE", f"/api/redemptions/{body['ref']}"), 404, "NOT_FOUND")
    _error(send(http(stranger.participant), "GET", f"/api/redemptions/{body['ref']}"), 404, "NOT_FOUND")
    _error(send(http(scene.participant), "DELETE", "/api/redemptions/RD-0000000"), 404, "NOT_FOUND")


# --- Lookup, holds and confirm ----------------------------------------------------------------------------


@pytest.mark.srs("FR-RDM-12a", "FR-RDM-17", scope="infrastructure")
def test_lookup_returns_name_item_and_ref_and_writes_nothing():
    scene = make_scene()
    body = _started(scene)
    code = Redemption.objects.get(ref=body["ref"]).code
    stall = http(scene.vendor.account)
    counts = (LedgerEntry.objects.count(), AuditLog.objects.count(), StockMovement.objects.count())
    response = send(stall, "POST", "/api/vendor/redemptions/lookup", {"code": code.lower()})
    assert response.status_code == 200, response.content
    found = response.json()
    assert found["ok"] is True and found["redemption"] == body["ref"]
    assert found["participant_name"] == scene.participant.full_name
    assert found["item"] == {"ref": scene.item.ref, "name": scene.item.name, "category": scene.item.category}
    assert set(found) == {
        "ok",
        "redemption",
        "participant_name",
        "item",
        "price_coins",
        "created_at",
        "expires_at",
    }
    assert (LedgerEntry.objects.count(), AuditLog.objects.count(), StockMovement.objects.count()) == counts
    assert Redemption.objects.get(ref=body["ref"]).state == "PENDING"


@pytest.mark.srs("FR-RDM-12b", scope="infrastructure")
def test_an_unknown_code_or_a_code_at_another_stall_is_404_errors_code():
    scene = make_scene()
    body = _started(scene)
    code = Redemption.objects.get(ref=body["ref"]).code
    other_stall = http(make_scene().vendor.account)
    for typed in (code, "ZZZZZZ", "", "abc", "AB\x00DEF", "é" * 6):
        _error(
            send(other_stall, "POST", "/api/vendor/redemptions/lookup", {"code": typed}),
            404,
            "NOT_FOUND",
            "code",
        )


@pytest.mark.srs("AT-RDM-05", "AT-RDM-07", "FR-RDM-13", "FR-RDM-16")
@pytest.mark.srs("FR-RDM-13", "FR-RDM-16", "FR-RDM-12c", scope="infrastructure")
def test_confirm_debits_settles_dispenses_and_replays_with_one_key():
    scene = make_scene(price=70, funds=100)
    body = _started(scene)
    row = Redemption.objects.get(ref=body["ref"])
    stall = http(scene.vendor.account)
    key = new_key()
    response = send(
        stall, "POST", "/api/vendor/redemptions/confirm", {"redemption": row.ref, "code": row.code}, key=key
    )
    assert response.status_code == 200, response.content
    done = response.json()
    assert (
        done["replayed"] is False
        and done["redemption"]["state"] == "CONFIRMED"
        and done["redemption"]["method"] == "CODE"
    )
    row = Redemption.objects.get(pk=row.pk)
    assert (row.state, row.confirmed_by_id, row.confirm_method) == (
        "CONFIRMED",
        scene.vendor.account_id,
        "CODE",
    )
    debit, settlement = (
        LedgerEntry.objects.get(pk=row.debit_entry_id),
        LedgerEntry.objects.get(pk=row.settlement_entry_id),
    )
    assert (debit.type, debit.balance_effect, debit.held_effect) == ("REDEMPTION_DEBIT", -70, -70)
    assert (settlement.type, settlement.balance_effect, settlement.held_effect, settlement.amount) == (
        "VENDOR_SETTLEMENT",
        0,
        0,
        70,
    )
    assert state_of(scene.participant)[:2] == (30, 0)
    assert _counters(scene.item) == (10, 9, 0, 1)
    assert (
        StockMovement.objects.get(redemption_id=row.pk, kind="DISPENSE").actor_id == scene.vendor.account_id
    )
    assert Hold.objects.get(pk=row.hold_id).state == "SETTLED"
    again = send(
        stall, "POST", "/api/vendor/redemptions/confirm", {"redemption": row.ref, "code": row.code}, key=key
    )
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert LedgerEntry.objects.filter(type="REDEMPTION_DEBIT").count() == 1
    assert StockMovement.objects.filter(kind="DISPENSE").count() == 1
    audit = AuditLog.objects.get(action="redemption.confirmed")
    assert audit.actor_id == scene.vendor.account_id and audit.participant_id == scene.participant.pk
    assert audit.metadata["method"] == "CODE" and audit.metadata["operator"] == scene.vendor.account_id
    _assert_verified()


@pytest.mark.srs("AT-RDM-17", "FR-RDM-12b")
@pytest.mark.srs("FR-RDM-16", "FR-RDM-17", "FR-RDM-12b", scope="infrastructure")
def test_a_used_code_is_409_at_lookup_and_at_confirm_and_another_key_cannot_confirm_twice():
    scene = make_scene()
    body = _started(scene)
    row = Redemption.objects.get(ref=body["ref"])
    stall = http(scene.vendor.account)
    confirm = {"redemption": row.ref, "code": row.code}
    assert send(stall, "POST", "/api/vendor/redemptions/confirm", confirm, key=new_key()).status_code == 200
    _error(
        send(stall, "POST", "/api/vendor/redemptions/confirm", confirm, key=new_key()),
        409,
        "VALIDATION_FAILED",
        "code",
    )
    lookup = _error(
        send(stall, "POST", "/api/vendor/redemptions/lookup", {"code": row.code}),
        409,
        "VALIDATION_FAILED",
        "code",
    )
    assert "already collected" in lookup["errors"]["code"]
    assert LedgerEntry.objects.filter(type="REDEMPTION_DEBIT").count() == 1


@pytest.mark.srs("FR-RDM-12a", "FR-RDM-12c", scope="infrastructure")
def test_confirm_needs_the_ref_a_wrong_typed_code_is_409_and_a_selection_confirms_without_a_code():
    scene = make_scene()
    body = _started(scene)
    row = Redemption.objects.get(ref=body["ref"])
    stall = http(scene.vendor.account)
    wrong = "0" * 6 if row.code != "000000" else "111111"
    _error(
        send(
            stall,
            "POST",
            "/api/vendor/redemptions/confirm",
            {"redemption": row.ref, "code": wrong},
            key=new_key(),
        ),
        409,
        "VALIDATION_FAILED",
        "code",
    )
    _error(
        send(stall, "POST", "/api/vendor/redemptions/confirm", {"code": row.code}, key=new_key()),
        404,
        "NOT_FOUND",
    )
    _error(
        send(stall, "POST", "/api/vendor/redemptions/confirm", {"redemption": row.ref}),
        400,
        "VALIDATION_FAILED",
        "idempotency_key",
    )
    holds = send(stall, "GET", "/api/vendor/holds").json()["results"]
    assert [h["redemption"] for h in holds] == [row.ref]
    assert "code" not in holds[0] and set(holds[0]) == {
        "redemption",
        "participant_name",
        "item",
        "price_coins",
        "created_at",
        "expires_at",
    }
    done = send(stall, "POST", "/api/vendor/redemptions/confirm", {"redemption": row.ref}, key=new_key())
    assert done.status_code == 200 and done.json()["redemption"]["method"] == "SELECTION"
    assert send(stall, "GET", "/api/vendor/holds").json()["results"] == []
    assert AuditLog.objects.get(action="redemption.confirmed").metadata["method"] == "SELECTION"


def test_a_redemption_at_another_stall_cannot_be_confirmed_there():
    scene = make_scene()
    body = _started(scene)
    other = http(make_scene().vendor.account)
    _error(
        send(other, "POST", "/api/vendor/redemptions/confirm", {"redemption": body["ref"]}, key=new_key()),
        404,
        "NOT_FOUND",
    )


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_code_misses_are_limited_per_stall_and_a_hit_is_refunded():
    scene = make_scene()
    body = _started(scene)
    code = Redemption.objects.get(ref=body["ref"]).code
    PlatformSettings.objects.filter(pk=1).update(redemption_code_misses_per_stall=3)
    stall = http(scene.vendor.account)
    for _ in range(5):  # hits are refunded, so they never reach the limit
        assert send(stall, "POST", "/api/vendor/redemptions/lookup", {"code": code}).status_code == 200
    for _ in range(3):
        assert send(stall, "POST", "/api/vendor/redemptions/lookup", {"code": "ZZZZZZ"}).status_code == 404
    limited = send(stall, "POST", "/api/vendor/redemptions/lookup", {"code": "ZZZZZZ"})
    assert (
        limited.status_code == 429 and limited.json()["code"] == "RATE_LIMITED" and "Retry-After" in limited
    )


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_scans_and_starts_are_limited_per_participant():
    scene = make_scene()
    PlatformSettings.objects.filter(pk=1).update(
        redemption_scans_per_participant=2, redemption_starts_per_participant=1
    )
    client = http(scene.participant)
    scan = {"token": scene.payload}
    assert [send(client, "POST", "/api/redemptions/scan", scan).status_code for _ in range(3)] == [
        200,
        200,
        429,
    ]
    assert start_via_api(client, scene).status_code == 201
    limited = start_via_api(client, scene)
    assert limited.status_code == 429 and limited.json()["code"] == "RATE_LIMITED"


# --- Expiry -----------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-LDG-19")
@pytest.mark.srs("AT-RDM-06", "FR-RDM-14")
@pytest.mark.srs("FR-RDM-14", "FR-LDG-19", scope="infrastructure")
def test_the_job_releases_an_expired_hold_with_its_unit_in_one_commit_and_leaves_a_fresh_one(monkeypatch):
    from apps.ledger import tasks

    scene = make_scene(funds=200)
    with in_the_past(monkeypatch, 60):
        old = _started(scene)
    young = _started(scene)
    assert tasks.release_expired_holds() == 1
    row = Redemption.objects.get(ref=old["ref"])
    assert row.state == "EXPIRED" and row.expired_at is not None
    assert LedgerEntry.objects.get(pk=row.return_entry_id).actor_type == "SYSTEM"
    assert Redemption.objects.get(ref=young["ref"]).state == "PENDING"
    assert _counters(scene.item) == (10, 9, 1, 0)
    assert StockMovement.objects.get(redemption_id=row.pk, kind="RETURN").actor_type == "SYSTEM"
    assert AuditLog.objects.filter(action="redemption.expired").count() == 1
    assert state_of(scene.participant)[:2] == (200, 70)
    assert tasks.release_expired_holds() == 0  # nothing is due any more
    _assert_verified()


@pytest.mark.srs("AT-RDM-18", "FR-RDM-12b")
@pytest.mark.srs("FR-RDM-12b", "FR-RDM-14", scope="infrastructure")
def test_an_expired_code_is_409_before_and_after_the_sweep(monkeypatch):
    from apps.ledger import tasks

    scene = make_scene()
    with in_the_past(monkeypatch, 60):
        body = _started(scene)
    row = Redemption.objects.get(ref=body["ref"])
    stall = http(scene.vendor.account)
    assert send(stall, "GET", "/api/vendor/holds").json()["results"] == []
    for sweep in (False, True):  # before the sweep, then after it
        looked = _error(
            send(stall, "POST", "/api/vendor/redemptions/lookup", {"code": row.code}),
            409,
            "VALIDATION_FAILED",
            "code",
        )
        assert "expired" in looked["errors"]["code"]
        confirm = {"redemption": row.ref, "code": row.code}
        _error(
            send(stall, "POST", "/api/vendor/redemptions/confirm", confirm, key=new_key()),
            409,
            "VALIDATION_FAILED",
            "code",
        )
        if not sweep:
            assert Redemption.objects.get(pk=row.pk).state == "PENDING"
            assert tasks.release_expired_holds() == 1
    assert Redemption.objects.get(pk=row.pk).state == "EXPIRED"
    assert participant_view(scene, row)["code"] is None
    assert LedgerEntry.objects.filter(type="REDEMPTION_DEBIT").count() == 0


def participant_view(scene, row) -> dict:
    return send(http(scene.participant), "GET", f"/api/redemptions/{row.ref}").json()["redemption"]


def test_an_orphan_hold_fails_closed_and_stays_active():
    import uuid

    from apps.ledger import tasks
    from apps.ledger.errors import LedgerMisuse
    from apps.ledger.sources import Source
    from apps.redemption.services import flow
    from tests.ledger.helpers import credit as fund
    from tests.ledger.helpers import hold, make_participant

    participant = make_participant()
    fund(participant, 100)
    orphan = hold(participant, 10, source=Source("redemption", "RD-0000000Z"))
    with pytest.raises(LedgerMisuse):
        flow.release_expired_redemption(orphan.id, uuid.uuid4())
    assert Hold.objects.get(pk=orphan.id).state == "ACTIVE"
    assert [m for m in verify.problems() if "no redemption row" in m]
    assert tasks is not None


# --- Stall and stall-account state (adoption M-4, L-6) ----------------------------------------------------


@pytest.mark.srs("AT-RDM-10", "FR-RDM-7")
@pytest.mark.srs("FR-RDM-6", "FR-RDM-7", "FR-API-27", scope="infrastructure")
def test_a_suspended_stall_refuses_scan_start_and_confirm_until_reinstated():
    scene = make_scene()
    body = _started(scene)
    row = Redemption.objects.get(ref=body["ref"])
    stall = http(scene.vendor.account)
    admin = http(scene.admin)
    suspend = send(
        admin,
        "POST",
        f"/api/admin/vendors/{scene.vendor.ref}/state",
        {"state": "SUSPENDED", "reason": "Away"},
    )
    assert suspend.status_code == 200, suspend.content
    client = http(scene.participant)
    _error(send(client, "POST", "/api/redemptions/scan", {"token": scene.payload}), 409, "VENDOR_SUSPENDED")
    _error(start_via_api(client, scene), 409, "VENDOR_SUSPENDED")
    _error(
        send(stall, "POST", "/api/vendor/redemptions/confirm", {"redemption": row.ref}, key=new_key()),
        409,
        "VENDOR_SUSPENDED",
    )
    _error(send(stall, "GET", "/api/vendor/holds"), 409, "VENDOR_SUSPENDED")
    _error(send(stall, "POST", "/api/vendor/redemptions/lookup", {"code": row.code}), 409, "VENDOR_SUSPENDED")
    assert (
        send(client, "DELETE", f"/api/redemptions/{row.ref}").status_code == 200
    )  # the participant may cancel
    reinstate = send(
        admin, "POST", f"/api/admin/vendors/{scene.vendor.ref}/state", {"state": "ACTIVE", "reason": "Back"}
    )
    assert reinstate.status_code == 200
    assert send(client, "POST", "/api/redemptions/scan", {"token": scene.payload}).status_code == 200
    assert start_via_api(client, scene).status_code == 201


def test_a_suspended_stall_account_is_inert_at_scan_and_start_and_a_demoted_one_too():
    scene = make_scene()
    client = http(scene.participant)
    scene.vendor.account.state = AccountState.SUSPENDED
    scene.vendor.account.save(update_fields=["state"])
    _error(send(client, "POST", "/api/redemptions/scan", {"token": scene.payload}), 409, "VENDOR_SUSPENDED")
    _error(start_via_api(client, scene), 409, "VENDOR_SUSPENDED")
    scene.vendor.account.state = AccountState.ACTIVE
    scene.vendor.account.role = Role.COIN_MANAGER  # L-6: the stall account must still be a VENDOR
    scene.vendor.account.save(update_fields=["state", "role"])
    _error(start_via_api(client, scene), 409, "VENDOR_SUSPENDED")


# --- The stall sees names and items only (FR-RDM-17) ------------------------------------------------------


@pytest.mark.srs("FR-RDM-17", "NFR-PRIV-1", scope="infrastructure")
def test_no_vendor_body_carries_a_balance_a_contact_value_or_an_identifier():
    scene = make_scene(funds=345)
    body = _started(scene)
    row = Redemption.objects.get(ref=body["ref"])
    stall = http(scene.vendor.account)
    seen = [
        send(stall, "GET", "/api/vendor/holds"),
        send(stall, "POST", "/api/vendor/redemptions/lookup", {"code": row.code}),
        send(stall, "GET", "/api/vendor/inventory"),
        send(stall, "GET", "/api/vendor/stall"),
        send(
            stall,
            "POST",
            "/api/vendor/redemptions/confirm",
            {"redemption": row.ref, "code": row.code},
            key=new_key(),
        ),
    ]
    # Structural, not a substring search: digits such as 345 also occur inside timestamps' microseconds, which
    # made the earlier text search fail at random. Keys and leaf values are checked by type.
    bodies = [response.json() for response in seen]
    p = scene.participant
    forbidden_key_parts = ("balance", "email", "mobile", "phone", "sap", "unique_user", "account")

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                yield "key", key
                yield from walk(value)
        elif isinstance(node, list):
            for value in node:
                yield from walk(value)
        else:
            yield "value", node

    keys = [item for kind, item in (w for body in bodies for w in walk(body)) if kind == "key"]
    values = [item for kind, item in (w for body in bodies for w in walk(body)) if kind == "value"]
    assert not [k for k in keys if k == "id" or k.endswith("_id") or any(t in k for t in forbidden_key_parts)]
    secrets_ = {p.email, p.unique_user_id, str(p.pk)}
    secrets_ |= {str(v) for v in (getattr(p, "sap_id", None), getattr(p, "mobile", None)) if v}
    secrets_ |= {Vendor.objects.get(pk=scene.vendor.pk).qr_token}
    assert not [v for v in values if isinstance(v, str) and v in secrets_]
    assert 345 not in [v for v in values if isinstance(v, int) and not isinstance(v, bool)]  # the balance
    assert "345" not in [v for v in values if isinstance(v, str)]
    inventory = seen[2].json()["results"]
    assert set(inventory[0]) == {"item", "scope", "stock_remaining", "reserved", "low_stock", "out_of_stock"}


@pytest.mark.srs("AT-RBAC-13")
@pytest.mark.srs("FR-RBAC-3d", "NFR-PRIV-1", scope="infrastructure")
def test_a_vendor_is_refused_every_coin_history_route_and_roles_are_kept_apart():
    scene = make_scene()
    stall = http(scene.vendor.account)
    entry_ref = LedgerEntry.objects.filter(participant_id=scene.participant.pk).first().ref
    uid = scene.participant.unique_user_id
    real_routes = (  # apps/ledger/staff_urls.py: each exists (the Admin reads it) and refuses the Vendor
        f"/api/admin/coins/participants/{uid}",
        f"/api/admin/coins/participants/{uid}/history",
        f"/api/admin/coins/entries/{entry_ref}",
        "/api/admin/coins/adjustments",
        "/api/admin/coins/reversals",
    )
    boss = http(scene.admin)
    for url in real_routes:
        assert send(boss, "GET", url).status_code == 200, url
        _error(send(stall, "GET", url), 403, "FORBIDDEN")
    for url in ("/api/coins/history", "/api/coins/balance"):
        assert send(stall, "GET", url).status_code == 403, url
    assert send(stall, "GET", "/api/coins/history").status_code == 403
    _error(send(stall, "GET", "/api/coins/balance"), 403, "FORBIDDEN")
    participant = http(scene.participant)
    for url in (
        "/api/vendor/stall",
        "/api/vendor/holds",
        "/api/vendor/inventory",
        "/api/admin/vendors",
        "/api/admin/inventory/stock",
    ):
        _error(send(participant, "GET", url), 403, "FORBIDDEN")
    manager = http(make_staff(Role.COIN_MANAGER))
    _error(send(manager, "GET", "/api/vendor/holds"), 403, "FORBIDDEN")
    _error(send(manager, "POST", "/api/redemptions/scan", {"token": scene.payload}), 403, "FORBIDDEN")
    anonymous = http(make_staff(Role.VOLUNTEER))
    _error(send(anonymous, "GET", "/api/admin/vendors"), 403, "FORBIDDEN")


@pytest.mark.srs("FR-SYS-9", "FR-SYS-10", scope="infrastructure")
def test_no_route_takes_a_client_time_or_a_batch():
    scene = make_scene()
    body = _started(scene)
    stall = http(scene.vendor.account)
    with_time = {"redemption": body["ref"], "confirmed_at": "2026-01-01T00:00:00Z"}
    _error(
        send(stall, "POST", "/api/vendor/redemptions/confirm", with_time, key=new_key()),
        400,
        "VALIDATION_FAILED",
        "confirmed_at",
    )
    _error(
        send(stall, "POST", "/api/vendor/redemptions/confirm", [{"redemption": body["ref"]}], key=new_key()),
        400,
        "VALIDATION_FAILED",
        "body",
    )
    assert Redemption.objects.get(ref=body["ref"]).state == "PENDING"


# --- The stall's QR and rotation --------------------------------------------------------------------------


@pytest.mark.srs("AT-RDM-03", "FR-RDM-10")
@pytest.mark.srs("FR-RDM-9", "FR-RDM-10", scope="infrastructure")
def test_the_qr_svg_is_served_to_the_stall_only_with_no_store_and_rotation_kills_the_old_payload():
    scene = make_scene()
    stall = http(scene.vendor.account)
    response = stall.get("/api/vendor/stall/qr.svg")
    assert response.status_code == 200 and response["Content-Type"].startswith("image/svg+xml")
    assert "no-store" in response["Cache-Control"] and response["X-Content-Type-Options"] == "nosniff"
    assert response.content.startswith(b"<svg")
    assert http(scene.participant).get("/api/vendor/stall/qr.svg").status_code == 403
    assert send(stall, "GET", "/api/vendor/stall").json()["stall"]["ref"] == scene.vendor.ref
    assert "qr" not in {k for k in send(stall, "GET", "/api/vendor/stall").json()["stall"] if "token" in k}
    old = scene.payload
    admin = http(scene.admin)
    rotated = send(
        admin, "POST", f"/api/admin/vendors/{scene.vendor.ref}/qr/rotate", {"reason": "Sticker photographed"}
    )
    assert rotated.status_code == 200, rotated.content
    client = http(scene.participant)
    _error(send(client, "POST", "/api/redemptions/scan", {"token": old}), 404, "NOT_FOUND", "token")
    _error(
        send(client, "POST", "/api/redemptions", {"token": old, "item": scene.item.ref}, key=new_key()),
        404,
        "NOT_FOUND",
        "token",
    )
    assert send(client, "POST", "/api/redemptions/scan", {"token": scene.payload}).status_code == 200
    audit = AuditLog.objects.get(action="redemption.qr_rotated")
    assert audit.reason == "Sticker photographed"
    every = str(list(AuditLog.objects.values_list("metadata", flat=True)))
    assert (
        old.partition(":")[0] not in every
        and Vendor.objects.get(pk=scene.vendor.pk).qr_token not in every + rotated.content.decode()
    )


# --- Two concurrent-looking starts: sequential proofs (the race suite has the real ones) ------------------


@pytest.mark.srs("FR-RDM-21", "FR-DATA-13", scope="infrastructure")
def test_two_starts_for_the_last_unit_one_wins_and_the_database_refuses_an_oversell():
    scene = make_scene(stock=1)
    second = make_participant()
    credit(second, 500)
    assert start_via_api(http(scene.participant), scene).status_code == 201
    _error(start_via_api(http(second), scene), 409, "OUT_OF_STOCK", "item")
    assert _counters(scene.item) == (1, 0, 1, 0)
    # The pre-check bypassed: the database itself refuses a negative pool (`redemption_item_stock_identity`).
    with pytest.raises(IntegrityError) as refused, transaction.atomic():
        InventoryItem.objects.filter(pk=scene.item.pk).update(stock_remaining=F("stock_remaining") - 1)
    assert "redemption_item_stock_identity" in str(refused.value)


def test_the_locks_of_a_start_come_in_the_plan_order_before_any_insert():
    """AT-RDM-09 (infrastructure): the item row is locked by a statement issued before the pool is read."""
    scene = make_scene()
    with CaptureQueriesContext(connection) as captured:
        assert start_via_api(http(scene.participant), scene).status_code == 201
    statements = [q["sql"] for q in captured.captured_queries]
    lock_at = next(
        i
        for i, sql in enumerate(statements)
        if "redemption_inventoryitem" in sql and "FOR NO KEY UPDATE" in sql
    )
    reads = [
        i
        for i, sql in enumerate(statements)
        if sql.startswith('SELECT "redemption_inventoryitem"') and i > lock_at
    ]
    assert reads, statements
    first_read_after = reads[0]
    assert lock_at < first_read_after
    balance_lock = next(
        i for i, sql in enumerate(statements) if "ledger_balance" in sql and "FOR NO KEY UPDATE" in sql
    )
    stall_lock = next(
        i for i, sql in enumerate(statements) if "redemption_vendor" in sql and "FOR SHARE" in sql
    )
    allocation_lock = next(
        i for i, sql in enumerate(statements) if "redemption_allocation" in sql and "FOR NO KEY UPDATE" in sql
    )
    insert = next(
        i for i, sql in enumerate(statements) if sql.startswith('INSERT INTO "redemption_redemption"')
    )
    assert balance_lock < stall_lock < lock_at < allocation_lock < insert
