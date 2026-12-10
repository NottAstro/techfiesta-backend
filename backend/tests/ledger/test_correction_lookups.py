"""The staff lookups (4.4b plan 6.2; AJ-13, AJ-14; FR-LDG-14; review L-2, L-5): the participant, the full
history and one entry, with public references only, in one snapshot each."""

from __future__ import annotations

import pytest

from apps.accounts.models import Account, Role
from apps.ledger.models import Hold, LedgerEntry
from apps.ledger.types import EntryType, HoldKind
from tests.festival.fest_helpers import client_for
from tests.ledger.correction_helpers import adjust, admin, approve, manager, reverse
from tests.ledger.helpers import credit, hold, make_participant

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

PARTICIPANT_KEYS = {"ok", "participant", "balance", "holds", "open_requests"}
ENTRY_EXTRA_KEYS = {"participant", "reversible", "not_reversible_because", "reversal_request", "preview"}


@pytest.fixture
def world():
    participant = make_participant()
    credit(participant, 100)
    return participant, credit(participant, 40, EntryType.WINNER_REWARD)


@pytest.mark.srs("FR-LDG-15", "FR-LDG-11", scope="infrastructure")
def test_the_participant_lookup_shows_the_three_balances_the_holds_and_the_waiting_requests(world):
    participant, target = world
    placed = hold(participant, 30, HoldKind.REDEMPTION)
    clerk = manager()
    waiting_adjustment = adjust(clerk, participant, amount=5).request
    waiting_reversal = reverse(clerk, target.ref).request

    body = client_for(clerk).get(f"/api/admin/coins/participants/{participant.unique_user_id}").json()

    assert set(body) == PARTICIPANT_KEYS
    assert body["participant"] == {
        "unique_user_id": participant.unique_user_id,
        "full_name": participant.full_name,
        "state": "ACTIVE",
    }
    assert body["balance"] == {"confirmed_balance": 140, "active_holds": 30, "available_balance": 110}
    (shown,) = body["holds"]
    assert (shown["hold_id"], shown["kind"], shown["amount"]) == (
        Hold.objects.get(pk=placed.id).ref,
        "REDEMPTION",
        30,
    )
    assert body["open_requests"] == {
        "adjustments": [waiting_adjustment.ref],
        "reversals": [waiting_reversal.ref],
    }
    text = str(body)
    for hidden in (
        participant.email,
        "sap_id",
        "mobile",
    ):  # no personal value beyond name, ID and state (AJ-13)
        assert hidden not in text


@pytest.mark.srs("FR-LDG-15", scope="infrastructure")
def test_a_participant_in_any_state_is_found_by_unique_user_id_in_either_case_and_an_unknown_one_is_404(
    world,
):
    participant, _ = world
    Account.objects.filter(pk=participant.pk).update(state="SUSPENDED")
    boss = admin()
    client = client_for(boss)
    assert (
        client.get(f"/api/admin/coins/participants/{participant.unique_user_id}").json()["participant"][
            "state"
        ]
        == "SUSPENDED"
    )
    assert (
        client.get(f"/api/admin/coins/participants/{participant.unique_user_id.lower()}").status_code == 200
    )
    assert client.get("/api/admin/coins/participants/TF26-ZZZZZZZZ").status_code == 404


@pytest.mark.srs("FR-LDG-14", "FR-LDG-3", scope="infrastructure")
def test_the_history_is_paged_newest_first_and_shows_holds_and_requests_by_public_reference(world):
    participant, target = world
    placed = hold(participant, 30, HoldKind.REDEMPTION)
    done = reverse(admin(), target.ref)
    client = client_for(manager())

    body = client.get(f"/api/admin/coins/participants/{participant.unique_user_id}/history").json()

    types = [row["type"] for row in body["results"]]
    assert types == ["REVERSAL", "REDEMPTION_HOLD", "WINNER_REWARD", "TOPUP_CREDIT"]  # newest first
    rows = {row["transaction_id"]: row for row in body["results"]}
    hold_entry = LedgerEntry.objects.get(pk=placed.hold_entry_id)
    assert rows[hold_entry.ref]["hold"] == Hold.objects.get(pk=placed.id).ref
    assert (
        rows[target.ref]["reversed_by"] == done.entry.ref
        and rows[done.entry.ref]["request"] == done.request.ref
    )
    assert (body["count"], body["next"]) == (4, None)
    paged = client.get(
        f"/api/admin/coins/participants/{participant.unique_user_id}/history?page_size=2"
    ).json()
    assert (paged["count"], len(paged["results"]), paged["next"] is not None) == (4, 2, True)
    assert [r["type"] for r in paged["results"]] == ["REVERSAL", "REDEMPTION_HOLD"]


@pytest.mark.srs("FR-LDG-14", "FR-LDG-17", scope="infrastructure")
def test_the_entry_lookup_says_whether_a_reversal_is_possible_and_what_it_would_do(world):
    participant, target = world
    placed = hold(participant, 30, HoldKind.REDEMPTION)
    boss, clerk = admin(), manager()
    client = client_for(clerk)
    free = client.get(f"/api/admin/coins/entries/{target.ref}").json()
    assert ENTRY_EXTRA_KEYS <= set(free) and set(free) >= {"transaction_id", "reason", "actor", "hold"}
    assert (free["reversible"], free["not_reversible_because"], free["reversal_request"]) == (
        True,
        None,
        None,
    )
    assert free["preview"] == {"amount": 40, "would_recover": 40, "shortfall": 0}  # 110 available: all of it
    assert free["participant"]["unique_user_id"] == participant.unique_user_id

    waiting = reverse(clerk, target.ref).request
    open_one = client.get(f"/api/admin/coins/entries/{target.ref}").json()
    assert (open_one["reversible"], open_one["not_reversible_because"]) == (False, "REVERSAL_OPEN")
    assert (open_one["reversal_request"], open_one["preview"]) == (waiting.ref, None)

    done = approve(boss, waiting)
    for entry_ref, why in (
        (target.ref, "ALREADY_REVERSED"),
        (done.entry.ref, "REVERSAL"),
        (LedgerEntry.objects.get(pk=placed.hold_entry_id).ref, "NO_BALANCE_EFFECT"),
    ):
        body = client.get(f"/api/admin/coins/entries/{entry_ref}").json()
        assert (body["reversible"], body["not_reversible_because"]) == (False, why), entry_ref


@pytest.mark.srs("FR-LDG-17", scope="infrastructure")
def test_the_entry_preview_shows_a_shortfall_when_the_coins_were_spent_and_a_return_for_a_debit(world):
    participant, target = world
    credit(participant, 1, EntryType.WINNER_REWARD)  # an unrelated entry
    placed = hold(participant, 130, HoldKind.REDEMPTION)  # 141 coins, 130 held: 11 available
    assert placed.amount == 130
    client = client_for(manager())
    preview = client.get(f"/api/admin/coins/entries/{target.ref}").json()["preview"]
    assert preview == {"amount": 40, "would_recover": 11, "shortfall": 29}  # the clamp, informational
    debit = adjust(admin(), participant, kind="MANUAL_DEBIT", amount=5).entry
    back = client.get(f"/api/admin/coins/entries/{debit.ref}").json()["preview"]
    assert back == {"amount": 5, "would_recover": 5, "shortfall": 0}  # a debit is returned in full


@pytest.mark.srs("FR-LDG-16", scope="infrastructure")
def test_the_queue_flags_a_requester_who_is_no_longer_a_coin_manager_and_the_admin_still_decides(world):
    participant, _ = world
    clerk, boss = manager(), admin()
    waiting = adjust(clerk, participant, amount=5).request
    Account.objects.filter(pk=clerk.pk).update(role=Role.VOLUNTEER)
    (row,) = client_for(boss).get("/api/admin/coins/adjustments?state=PENDING_APPROVAL").json()["results"]
    assert row["id"] == waiting.ref
    assert row["requested_by"] == {
        "name": clerk.full_name,
        "role_at_request": "COIN_MANAGER",
        "still_permitted": False,
    }
    assert approve(boss, waiting).status == 200
