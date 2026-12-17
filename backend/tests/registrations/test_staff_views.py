# ruff: noqa: E501, S101  (long lines in test data; test assertions)
"""Slice 4.6a2 (plan section 22; ED-35, ED-C16; FR-RBAC-6 advanced): the staff registration reads. Admin sees
every event; a Coordinator only its assigned events (403 on a foreign event, 404 on a foreign registration
ref); no other role sees any of it; personal data is limited to the name and the Unique User ID."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.events.models import EventStaffAssignment, StaffKind
from apps.registrations import qr
from apps.registrations.models import (
    CapacityReservation,
    OrderLineItem,
    OrderStateChange,
    Registration,
    RegistrationOrder,
)
from tests.registrations.helpers import (
    checkout,
    client_for,
    make_account,
    make_event,
    make_participant,
    refs_new_registration,
    refused,
    send,
    set_confirmed,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


def _list(event) -> str:
    return f"/api/admin/events/{event.pk}/registrations"


def _coordinator(admin, *events):
    account = make_account(Role.EVENT_COORDINATOR)
    for event in events:
        EventStaffAssignment.objects.create(
            event=event, account=account, kind=StaffKind.EVENT_COORDINATOR, assigned_by=admin
        )
    return account, client_for(account)


@pytest.fixture
def world():
    admin = make_account(Role.ADMIN)
    mine, other = make_event(capacity=5), make_event()
    ada, bob = make_participant(), make_participant()
    ada.full_name, bob.full_name = "Ada Lovelace", "Bob Builder"
    ada.save(update_fields=["full_name"])
    bob.save(update_fields=["full_name"])
    reg_ada = set_confirmed(ada, mine)
    checkout(client_for(bob), [mine], 10000)  # PENDING_PAYMENT, one place reserved
    reg_other = set_confirmed(ada, other)
    _, coordinator_client = _coordinator(admin, mine)
    return {
        "admin": client_for(admin),
        "admin_account": admin,
        "mine": mine,
        "other": other,
        "ada": ada,
        "bob": bob,
        "reg_ada": reg_ada,
        "reg_other": reg_other,
        "coord": coordinator_client,
    }


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_admin_lists_every_event_and_a_coordinator_only_its_own(world):
    body = world["admin"].get(_list(world["mine"])).json()
    assert body["ok"] and body["count"] == 2
    assert body["event"]["slug"] == world["mine"].slug and body["event"]["capacity_limit"] == 5
    assert world["admin"].get(_list(world["other"])).json()["count"] == 1
    assert world["coord"].get(_list(world["mine"])).json()["count"] == 2


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_a_coordinator_is_forbidden_on_an_unassigned_event_and_the_detail_is_a_plain_404(world):
    """Mutation caught: scope judged on the role alone (the Coordinator would read event B)."""
    foreign = world["coord"].get(_list(world["other"]))
    assert foreign.status_code == 403 and foreign.json()["code"] == "FORBIDDEN"
    assert world["coord"].get(_list(world["other"]) + "?state=CONFIRMED").status_code == 403
    detail = world["coord"].get(f"/api/admin/registrations/{world['reg_other'].ref}")
    unknown = world["coord"].get("/api/admin/registrations/RG-00000000")
    assert detail.status_code == 404 and unknown.status_code == 404
    assert detail.json() == unknown.json()
    assert world["coord"].get(f"/api/admin/registrations/{world['reg_ada'].ref}").status_code == 200
    assert world["admin"].get(f"/api/admin/registrations/{world['reg_other'].ref}").status_code == 200
    assert world["admin"].get("/api/admin/events/999999/registrations").status_code == 404


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_an_unassigned_or_removed_coordinator_sees_nothing(world):
    assert client_for(make_account(Role.EVENT_COORDINATOR)).get(_list(world["mine"])).status_code == 403
    assignment = EventStaffAssignment.objects.get(event=world["mine"])
    assignment.removed_at, assignment.removed_by = timezone.now(), world["admin_account"]
    assignment.save(update_fields=["removed_at", "removed_by"])
    assert world["coord"].get(_list(world["mine"])).status_code == 403
    assert world["coord"].get(f"/api/admin/registrations/{world['reg_ada'].ref}").status_code == 404


@pytest.mark.parametrize("role", [Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.VOLUNTEER, Role.VENDOR])
def test_no_other_staff_role_and_no_participant_sees_registrations(world, role):
    client = client_for(make_account(role))
    for url in (_list(world["mine"]), f"/api/admin/registrations/{world['reg_ada'].ref}"):
        response = client.get(url)
        assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN"
    participant = client_for(world["ada"])
    assert participant.get(_list(world["mine"])).status_code == 403
    assert participant.get(f"/api/admin/registrations/{world['reg_ada'].ref}").status_code == 403


def test_anonymous_is_refused(world):
    assert Client().get(_list(world["mine"])).status_code in (401, 403)


def test_filters_by_state_and_by_name_or_unique_user_id(world):
    admin = world["admin"]
    states = [r["state"] for r in admin.get(_list(world["mine"]) + "?state=CONFIRMED").json()["results"]]
    assert states == ["CONFIRMED"]
    assert admin.get(_list(world["mine"]) + "?state=PENDING_PAYMENT").json()["count"] == 1
    by_name = admin.get(_list(world["mine"]) + "?q=lovel").json()
    assert [r["participant"]["name"] for r in by_name["results"]] == ["Ada Lovelace"]
    by_id = admin.get(_list(world["mine"]) + f"?q={world['bob'].unique_user_id.lower()}").json()
    assert [r["participant"]["unique_user_id"] for r in by_id["results"]] == [world["bob"].unique_user_id]
    assert admin.get(_list(world["mine"]) + "?q=nobody").json()["count"] == 0
    assert admin.get(_list(world["mine"]) + "?q=%25").json()["count"] == 0  # a wildcard is literal


def test_bad_filters_are_400_not_500(world):
    admin = world["admin"]
    for query in ("state=NOPE", "state=confirmed", "q=a%00b", "q=" + "x" * 101, "q=a%0Ab"):
        body = refused(admin.get(_list(world["mine"]) + "?" + query))
        assert body["errors"]
    assert admin.get(_list(world["mine"]) + "?page=9").status_code == 404


def test_the_list_is_paged_with_the_place_counts(world):
    body = world["admin"].get(_list(world["mine"]) + "?page_size=1").json()
    assert len(body["results"]) == 1 and body["count"] == 2 and body["next"]
    event = body["event"]
    assert event["places_reserved"] == 1
    assert event["places_remaining"] == 5 - event["places_taken"] - event["places_reserved"]
    assert world["admin"].get(_list(world["other"])).json()["event"]["places_remaining"] is None


@pytest.mark.srs("NFR-PRIV-1", scope="infrastructure")
def test_personal_data_is_limited_to_name_and_unique_user_id(world):
    ada = world["ada"]
    ada.mobile, ada.sap_id = "+919800000001", "98765432101"
    ada.save(update_fields=["mobile", "sap_id"])
    for client in (world["admin"], world["coord"]):
        listing = client.get(_list(world["mine"]))
        detail = client.get(f"/api/admin/registrations/{world['reg_ada'].ref}")
        for response in (listing, detail):
            text = response.content.decode().lower()
            for secret in (ada.email, "+919800000001", "98765432101", "gender", "welfare", "emergency"):
                assert secret.lower() not in text, secret
        for row in listing.json()["results"]:
            assert set(row["participant"]) == {"name", "unique_user_id"}
        assert set(detail.json()["registration"]["participant"]) == {"name", "unique_user_id"}


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_the_detail_carries_the_order_history_and_state(world):
    body = world["coord"].get(f"/api/admin/registrations/{world['reg_ada'].ref}").json()["registration"]
    assert body["state"] == "CONFIRMED" and body["event"]["slug"] == world["mine"].slug
    assert body["order"]["state"] == "PAID" and [h["to"] for h in body["order"]["state_history"]] == ["PAID"]
    assert body["order"]["payment"] is None and body["fee_amount"] == 10000


def _shared_order(world):
    """One order holding a registration in `mine` AND one in `other` (a two-event checkout), for Ada."""
    now = timezone.now()
    ada, mine, other = make_participant(), world["mine"], world["other"]
    order = RegistrationOrder.objects.create(
        ref="OR-SHARED01".replace("0", "A")[:11],
        payer=ada,
        state="PAID",
        total_amount=mine.fee_amount + other.fee_amount,
        reservation_expires_at=now + timedelta(hours=1),
        created_at=now - timedelta(minutes=5),
        paid_at=now,
        settings_version_id=1,
        request_key=f"seed-{uuid.uuid4().hex[:16]}",
        request_hash="0" * 64,
        correlation_id=uuid.uuid4(),
    )
    made = []
    for position, event in enumerate((mine, other)):
        reservation = CapacityReservation.objects.create(
            event=event, order=order, state="CONVERTED", places=1,
            expires_at=order.reservation_expires_at, created_at=order.created_at, resolved_at=now,
        )  # fmt: skip
        registration = Registration.objects.create(
            ref=refs_new_registration(), event=event, participant=ada, order=order,
            capacity_reservation=reservation, state="CONFIRMED", is_paid=True, paid_at=now,
            # Deliberate change (4.6b1a, M-3; merge fix): a CONFIRMED row carries confirmed_at, coins and a QR token.
            confirmed_at=now, base_coins_awarded=0, qr_token=qr.new_token(),
            event_config_version=event.config_version,
        )  # fmt: skip
        OrderLineItem.objects.create(
            order=order, event=event, registration=registration, position=position,
            fee_amount=event.fee_amount, participation_mode=event.participation_mode,
            event_config_version=event.config_version,
        )  # fmt: skip
        made.append(registration)
    OrderStateChange.objects.create(
        order=order, from_state=None, to_state="PAID", cause="PAYMENT_SUCCEEDED",
        actor_type="SYSTEM", correlation_id=uuid.uuid4(),
    )  # fmt: skip
    return made


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_a_two_event_order_shows_a_coordinator_nothing_of_the_other_event(world):
    """Mutation caught: serialising the whole order (its line items, total or the other event)."""
    other = world["other"]
    other.title, other.fee_amount = "Hidden Zebra Showcase", 73131
    other.save(update_fields=["title", "fee_amount"])
    mine_reg, _ = _shared_order(world)
    listing = world["coord"].get(_list(world["mine"]))
    detail = world["coord"].get(f"/api/admin/registrations/{mine_reg.ref}")
    assert detail.status_code == 200 and listing.status_code == 200
    for response in (listing, detail):
        text = response.content.decode()
        for leaked in (other.slug, other.title, other.ref, "73131", "total_amount", "line_items", "73,131"):
            assert leaked not in text, leaked
    assert detail.json()["registration"]["fee_amount"] == world["mine"].fee_amount


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_no_staff_registration_view_carries_the_order_reference(world):
    """4.6a2/I2 (owner decision of 17 December 2026): a shared order must not link two events."""
    mine_reg, _ = _shared_order(world)
    order_ref = mine_reg.order.ref
    for client in (world["coord"], world["admin"]):
        for url in (_list(world["mine"]), f"/api/admin/registrations/{mine_reg.ref}"):
            response = client.get(url)
            assert response.status_code == 200
            text = response.content.decode()
            assert order_ref not in text and "order_id" not in text


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_searching_a_participant_registered_elsewhere_shows_only_this_events_row(world):
    body = world["coord"].get(_list(world["mine"]) + "?q=lovelace").json()
    assert body["count"] == 1 and body["results"][0]["registration_id"] == world["reg_ada"].ref
    assert world["other"].slug not in str(body) and world["reg_other"].ref not in str(body)


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
@pytest.mark.parametrize(
    "change",
    [
        {"state": AccountState.SUSPENDED},
        {"security_state": SecurityState.MUST_CHANGE_PASSWORD},
        {"role": Role.VOLUNTEER},  # the assignment row stays live; the role no longer equals its kind
    ],
    ids=["suspended", "restricted", "role-changed"],
)
def test_a_coordinator_whose_standing_changed_sees_nothing(world, change):
    account = EventStaffAssignment.objects.get(event=world["mine"]).account
    Account.objects.filter(pk=account.pk).update(**change)
    assert EventStaffAssignment.objects.filter(event=world["mine"], removed_at__isnull=True).exists()
    for url in (_list(world["mine"]), f"/api/admin/registrations/{world['reg_ada'].ref}"):
        assert world["coord"].get(url).status_code in (401, 403)


@pytest.mark.srs("FR-RBAC-6", scope="infrastructure")
def test_the_detail_shows_only_the_payment_ref_and_state(world, monkeypatch):
    class _View:
        ref, state = "PY-ABCD2345", "SUCCESS"
        amount_paise, raw_payload, signature, gateway_order_id = 10000, "RAW", "SIG", "GW-SECRET"

    monkeypatch.setattr("apps.registrations.payable.open_payment", lambda order: _View())
    body = world["coord"].get(f"/api/admin/registrations/{world['reg_ada'].ref}")
    # 4.6a2/I2 (17 December 2026): a Coordinator gets no reference that two registrations could share.
    assert body.json()["registration"]["order"]["payment"] == {"state": "SUCCESS"}
    admin = world["admin"].get(f"/api/admin/registrations/{world['reg_ada'].ref}").json()["registration"]
    assert admin["order"]["payment"] == {"payment_id": "PY-ABCD2345", "state": "SUCCESS"}
    for leaked in ("RAW", "SIG", "GW-SECRET", "amount_paise"):
        assert leaked not in body.content.decode()


def test_a_huge_event_id_is_a_404_not_a_500(world):
    for client in (world["admin"], world["coord"]):
        response = client.get("/api/admin/events/99999999999999999999/registrations")
        assert response.status_code in (403, 404) and response.status_code != 500


def test_reads_write_nothing_and_use_one_snapshot(world):
    before = Registration.objects.count()
    with CaptureQueriesContext(connection) as queries:
        world["admin"].get(_list(world["mine"]))
    sql = [q["sql"].upper() for q in queries]
    writes = [s for s in sql if s.startswith(("INSERT", "UPDATE", "DELETE"))]
    assert not [s for s in writes if "REGISTRATIONS_" in s or "AUDIT" in s or "EVENTS_" in s]
    assert Registration.objects.count() == before
    assert send(world["admin"], "POST", _list(world["mine"])).status_code == 405
