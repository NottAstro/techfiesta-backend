"""`GET /api/coins/balance` and `GET /api/coins/history` (4.4a plan section 7, LG-21; FR-API-25,
FR-TOP-21, FR-TOP-19a,
FR-TOP-17 (held)). Requests go through the real middleware, CSRF enforcement and sessions
(`tests.security.probe_urls`)."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.ledger.models import LedgerEntry
from apps.ledger.sources import Source
from apps.ledger.types import EntryType, HoldKind
from tests.festival.fest_helpers import client_for, make_account, refused
from tests.ledger.helpers import Actor, cid, credit, hold, posting, set_coin_expiry

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

BALANCE = "/api/coins/balance"
HISTORY = "/api/coins/history"
HISTORY_KEYS = {
    "transaction_id",
    "type",
    "effect",
    "amount",
    "balance_change",
    "balance_after",
    "available_after",
    "shortfall",
    "linked_transaction_id",
    "source_type",
    # Deliberate change (4.4b plan SD-116, OQ-B1 (a)): the additive `reason`, the entry's own staff reason on
    # a correction entry and null on every other row.
    "reason",
    "created_at",
}


@pytest.fixture
def participant() -> Account:
    return make_account(Role.PARTICIPANT)


@pytest.mark.srs("FR-API-25", "FR-TOP-21", "FR-TOP-19b", "AT-TOP-11b")
def test_a_participant_with_no_balance_gets_zeros_and_no_default_expiry(participant):
    body = client_for(participant).get(BALANCE).json()
    assert body == {
        "ok": True,
        "confirmed_balance": 0,
        "active_holds": 0,
        "available_balance": 0,
        "coin_expiry_at": None,
        "spending_closed": False,
    }
    listing = client_for(participant).get(HISTORY).json()
    assert (listing["ok"], listing["count"], listing["results"]) == (True, 0, [])


@pytest.mark.srs("FR-API-25", "FR-LDG-11")
def test_balance_shows_three_distinct_values(participant):
    """Mutation (expected, not yet run): reporting `confirmed_balance` as the available balance fails 100
    != 60."""
    credit(participant, 100)
    hold(participant, 40, HoldKind.REDEMPTION)
    body = client_for(participant).get(BALANCE).json()
    assert (body["confirmed_balance"], body["active_holds"], body["available_balance"]) == (100, 40, 60)


@pytest.mark.srs("FR-TOP-21", "FR-TOP-17", "FR-TOP-19a")
def test_the_expiry_is_shown_with_its_offset_and_spending_closed_follows_the_database_clock(participant):
    client = client_for(participant)
    future = timezone.now() + timedelta(days=30)
    set_coin_expiry(future)
    body = client.get(BALANCE).json()
    assert body["coin_expiry_at"].endswith("+05:30") and body["spending_closed"] is False
    assert datetime.fromisoformat(body["coin_expiry_at"]) == future
    set_coin_expiry(timezone.now() - timedelta(seconds=5))
    assert client.get(BALANCE).json()["spending_closed"] is True


@pytest.mark.srs("FR-API-25", "FR-RBAC-3")
def test_only_a_participant_may_read_the_coin_routes(participant):
    for url in (BALANCE, HISTORY):
        refused(client_for().get(url), 401, "AUTHENTICATION_REQUIRED")
        for role in (Role.ADMIN, Role.COIN_MANAGER, Role.VOLUNTEER):
            refused(client_for(make_account(role)).get(url), 403, "FORBIDDEN")


@pytest.mark.srs("FR-API-25", "FR-RBAC-14p")
def test_pending_sessions_and_security_states_are_refused_by_the_gate():
    pending = Account.objects.create_account(
        "pending-coins@example.com",
        password="correct horse battery staple",
        full_name="Pending",
        role=Role.PARTICIPANT,
        participant_type=ParticipantType.EXTERNAL,
        state=AccountState.PENDING_APPROVAL,
        unique_user_id="TF26-00009991",
    )
    for url in (BALANCE, HISTORY):
        refused(client_for(pending).get(url), 403, "APPROVAL_PENDING")
    active = make_account(Role.PARTICIPANT)
    client = client_for(active)
    Account.objects.filter(pk=active.pk).update(security_state="MUST_CHANGE_PASSWORD")
    refused(client.get(BALANCE), 403, "PASSWORD_CHANGE_REQUIRED")


@pytest.mark.srs("FR-API-25", "FR-API-7", "FR-TOP-21")
def test_history_is_own_newest_first_without_internal_fields_and_hides_vendor_settlements(participant):
    other = make_account(Role.PARTICIPANT)
    credit(other, 999)
    first = credit(participant, 100, EntryType.QUEST_REWARD)
    placed = hold(participant, 40, HoldKind.REDEMPTION)
    with posting([participant], Actor.system()) as session:
        released = session.release(hold_id=placed.id, correlation_id=cid())
        session.note(
            participant=participant.pk,
            type=EntryType.VENDOR_SETTLEMENT,
            amount=3,
            source=Source("probe", "vendor-1"),
            correlation_id=cid(),
        )
    body = client_for(participant).get(HISTORY).json()
    rows = body["results"]
    assert body["count"] == 3 and [r["type"] for r in rows] == [
        "REDEMPTION_RETURN",
        "REDEMPTION_HOLD",
        "QUEST_REWARD",
    ]
    assert all(set(row) == HISTORY_KEYS for row in rows)
    assert [r["effect"] for r in rows] == ["RELEASE", "HOLD", "CREDIT"]
    assert (
        rows[0]["transaction_id"] == released.ref
        and rows[0]["linked_transaction_id"] == rows[1]["transaction_id"]
    )
    assert rows[1]["balance_after"] == 100 and rows[1]["available_after"] == 60
    assert rows[2]["transaction_id"] == first.ref and rows[2]["linked_transaction_id"] is None
    text = str(body)
    for hidden in ("idempotency", "actor", "VENDOR_SETTLEMENT", "vendor-1"):
        assert hidden not in text
    assert LedgerEntry.objects.filter(participant=participant).count() == 4  # the internal row exists, unseen
    paged = client_for(participant).get(HISTORY + "?page_size=2").json()
    assert (paged["count"], len(paged["results"]), paged["next"] is not None) == (3, 2, True)
