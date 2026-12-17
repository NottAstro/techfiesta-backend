"""The §2.4 Coins rows, cell by cell, over the staff routes (4.4b plan 7; FR-RBAC-3, FR-RBAC-5, AT-PAY-16).

Lookups: Admin and Coin Manager. Create, list and cancel: Admin and Coin Manager (a Coin Manager's own
requests only; an Admin's apply at once). Approve and reject: Admin only, and never the requester. Every other
role, and every participant, is refused 403 `FORBIDDEN` BEFORE any lookup (an unknown reference never answers
to them). Anonymous callers get 401 on every route (`tests/security/test_route_registry.py`)."""

from __future__ import annotations

import pytest

from apps.access.selectors import NO_CONTEXT, has_permission
from apps.accounts.models import Role
from apps.ledger.models import AdjustmentRequest, LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType
from tests.access.helpers import make_grant
from tests.festival.fest_helpers import client_for, make_account
from tests.ledger.correction_helpers import (
    ADJUST,
    ADJUSTMENTS,
    REVERSALS,
    adjust,
    admin,
    call,
    fresh,
    manager,
    new_key,
    reverse,
)
from tests.ledger.helpers import credit, make_participant

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

ROLES = [
    Role.ADMIN,
    Role.COIN_MANAGER,
    Role.SIDEQUEST_MANAGER,
    Role.EVENT_COORDINATOR,
    Role.VOLUNTEER,
    Role.VENDOR,
    Role.PARTICIPANT,
]
ALLOWED = {Role.ADMIN, Role.COIN_MANAGER}


def _forbidden(response) -> None:
    assert response.status_code == 403, response.content
    body = response.json()
    assert (body["ok"], body["code"]) == (False, "FORBIDDEN")


@pytest.fixture
def world():
    participant = make_participant()
    credit(participant, 500)
    return participant, credit(participant, 40, EntryType.WINNER_REWARD)


@pytest.mark.srs("FR-RBAC-3", "FR-LDG-15", scope="infrastructure")
@pytest.mark.parametrize("role", ROLES)
def test_the_lookups_admit_the_admin_and_the_coin_manager_only(world, role):
    participant, target = world
    client = client_for(make_account(role))
    uid = participant.unique_user_id
    urls = [
        f"/api/admin/coins/participants/{uid}",
        f"/api/admin/coins/participants/{uid}/history",
        f"/api/admin/coins/entries/{target.ref}",
        # An unknown reference answers 403 to a refused role (the capability is checked first, N-5).
        "/api/admin/coins/participants/TF26-ZZZZZZZZ",
        "/api/admin/coins/entries/TX-ZZZZZZZZ",
    ]
    for index, url in enumerate(urls):
        response = client.get(url)
        if role not in ALLOWED:
            _forbidden(response)
        else:
            assert response.status_code == (200 if index < 3 else 404), (role, url)


@pytest.mark.srs("FR-RBAC-3", "FR-RBAC-5", "FR-LDG-13", scope="infrastructure")
@pytest.mark.parametrize("role", ROLES)
def test_create_and_list_admit_the_admin_and_the_coin_manager_and_the_outcomes_differ(world, role):
    participant, target = world
    client = client_for(make_account(role))
    adjustment = {
        "unique_user_id": participant.unique_user_id,
        "kind": "MANUAL_CREDIT",
        "amount": 5,
        "reason": "Goodwill",
    }
    reversal = {"transaction_id": target.ref, "reason": "Awarded twice"}
    created = call(client, "POST", ADJUST, adjustment, key=new_key())
    listing = client.get(ADJUSTMENTS)
    reversals = client.get(REVERSALS)
    if role not in ALLOWED:
        for response in (
            created,
            listing,
            reversals,
            call(client, "POST", REVERSALS, reversal, key=new_key()),
        ):
            _forbidden(response)
        assert AdjustmentRequest.objects.count() == 0 and ReversalRequest.objects.count() == 0
        return
    wanted = (
        201 if role == Role.ADMIN else 202
    )  # an Admin applies at once; a Coin Manager waits (no threshold)
    assert created.status_code == wanted and created.json()["request"]["state"] == (
        "APPLIED" if role == Role.ADMIN else "PENDING_APPROVAL"
    )
    assert listing.status_code == 200 and [row["id"] for row in listing.json()["results"]] == [
        created.json()["request"]["id"]
    ]
    assert reversals.status_code == 200
    again = call(client, "POST", REVERSALS, reversal, key=new_key())
    assert again.status_code == wanted  # a Coin Manager's reversal waits too: no direct route (AT-PAY-16)
    assert LedgerEntry.objects.filter(type="REVERSAL").count() == (1 if role == Role.ADMIN else 0)


@pytest.mark.srs("FR-RBAC-3", "FR-LDG-16", "FR-LDG-17", "AT-PAY-16", scope="infrastructure")
@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("table", ["adjustments", "reversals"])
def test_approve_and_reject_admit_an_admin_only_and_never_a_coin_manager(world, role, table):
    participant, target = world
    clerk = manager()
    waiting = (
        adjust(clerk, participant, amount=5) if table == "adjustments" else reverse(clerk, target.ref)
    ).request
    other = adjust(clerk, participant, amount=6).request if table == "adjustments" else None
    client = client_for(make_account(role))
    base = f"/api/admin/coins/{table}"
    approved = call(client, "POST", f"{base}/{waiting.ref}/approve", {})
    unknown = call(client, "POST", f"{base}/{waiting.ref[:3]}ZZZZZZZZ/approve", {})
    rejected = call(client, "POST", f"{base}/{(other or waiting).ref}/reject", {"reason": "Not justified"})
    if role != Role.ADMIN:
        for response in (approved, unknown, rejected):
            _forbidden(response)  # and, for a Coin Manager, the same: AT-PAY-16
        assert fresh(waiting).state == "PENDING_APPROVAL"
        return
    assert approved.status_code == 200 and approved.json()["request"]["state"] == "APPLIED"
    assert unknown.status_code == 404  # an Admin may ask; an unknown reference is just unknown
    if other is not None:
        assert rejected.status_code == 200 and rejected.json()["request"]["state"] == "REJECTED"
    else:
        assert rejected.status_code == 409 and list(rejected.json()["errors"]) == ["state"]  # decided already


@pytest.mark.srs("FR-RBAC-3", "FR-LDG-16", scope="infrastructure")
@pytest.mark.parametrize("role", ROLES)
def test_cancel_admits_the_requester_only(world, role):
    participant, _ = world
    clerk = manager()
    waiting = adjust(clerk, participant, amount=5).request
    account = clerk if role == Role.COIN_MANAGER else make_account(role)
    client = client_for(account)
    response = call(client, "POST", f"{ADJUSTMENTS}/{waiting.ref}/cancel", {"reason": "Withdrawn"})
    if role == Role.COIN_MANAGER:
        assert response.status_code == 200 and response.json()["request"]["state"] == "CANCELLED"
    elif role == Role.ADMIN:
        _forbidden(response)  # allowed by the capability, refused by the service: not the requester
        assert fresh(waiting).state == "PENDING_APPROVAL"
    else:
        _forbidden(response)


@pytest.mark.srs("FR-RBAC-3", "FR-LDG-16", scope="infrastructure")
def test_a_coin_manager_lists_only_their_own_requests_and_an_admin_lists_all(world):
    participant, _ = world
    clerk, other_clerk, boss = manager(), manager(), admin()
    mine = adjust(clerk, participant, amount=5).request
    theirs = adjust(other_clerk, participant, amount=6).request

    def ids(response):
        return sorted(row["id"] for row in response.json()["results"])

    assert ids(client_for(clerk).get(ADJUSTMENTS)) == [mine.ref]
    assert ids(client_for(boss).get(ADJUSTMENTS)) == sorted([mine.ref, theirs.ref])
    queue = client_for(boss).get(f"{ADJUSTMENTS}?state=PENDING_APPROVAL").json()["results"]
    assert [row["id"] for row in queue] == [mine.ref, theirs.ref]  # a queue: oldest first
    assert queue[0]["requested_by"] == {
        "name": clerk.full_name,
        "role_at_request": "COIN_MANAGER",
        "still_permitted": True,
    }
    assert "threshold" not in str(queue)  # the threshold is never shown (AJ-15)


@pytest.mark.srs("AT-RBAC-06", "AT-RBAC-07")
@pytest.mark.parametrize(
    ("role", "proctor"),
    [(Role.SIDEQUEST_MANAGER, False), (Role.VOLUNTEER, True), (Role.EVENT_COORDINATOR, True)],
    ids=["sidequest-manager", "volunteer-proctor", "coordinator-proctor"],
)
def test_a_sidequest_manager_and_a_proctor_cannot_credit_debit_or_reverse(world, role, proctor):
    """The direct coin routes, attempted by the role itself with valid bodies: 403 `FORBIDDEN` each time and
    nothing written. A held PROCTOR grant changes nothing."""
    participant, target = world
    actor = make_account(role)
    if proctor:
        grant = make_grant(actor, admin(), "PROCTOR")
        assert has_permission(actor, "PROCTOR", context=NO_CONTEXT), grant
    client = client_for(actor)
    before = (LedgerEntry.objects.count(), AdjustmentRequest.objects.count(), ReversalRequest.objects.count())
    body = {"unique_user_id": participant.unique_user_id, "amount": 10, "reason": "Direct attempt"}
    attempts = {
        "credit": (ADJUST, {**body, "kind": "MANUAL_CREDIT"}),
        "debit": (ADJUST, {**body, "kind": "MANUAL_DEBIT"}),
        "reversal": (REVERSALS, {"transaction_id": target.ref, "reason": "Direct attempt"}),
    }
    for name, (url, sent) in attempts.items():
        response = call(client, "POST", url, sent, key=new_key())
        assert response.status_code == 403, (name, response.content)
        assert response.json()["code"] == "FORBIDDEN", name
    after = (LedgerEntry.objects.count(), AdjustmentRequest.objects.count(), ReversalRequest.objects.count())
    assert after == before
