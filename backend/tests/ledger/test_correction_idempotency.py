"""FR-API-6 at infrastructure scope (4.4b plan 5.2, 9; AJ-12): the two create routes' Idempotency-Key.

The same key and body give the stored request with its original status and `replayed: true`; the same key
with another body is a 409 `errors.idempotency_key`; a missing or malformed key is a 400. The pre-check is an
optimisation: with it bypassed the unique constraint still converges on the original, and the entry a losing
attempt posted is taken back with its savepoint."""

from __future__ import annotations

import pytest

from apps.core.errors import ErrorCode
from apps.ledger import corrections
from apps.ledger.models import AdjustmentRequest, LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType
from tests.festival.fest_helpers import client_for
from tests.ledger.correction_helpers import (
    ADJUST,
    REVERSALS,
    Snapshot,
    adjust,
    admin,
    call,
    manager,
    refused,
    reverse,
)
from tests.ledger.helpers import cid, credit, make_participant, state_of

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture
def world():
    participant = make_participant()
    credit(participant, 500)
    return participant, credit(participant, 40, EntryType.WINNER_REWARD)  # 540 coins and a target


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_the_same_key_and_body_replays_the_stored_request_with_its_original_status(world):
    participant, target = world
    clerk, boss = manager(), admin()
    waiting = adjust(clerk, participant, amount=25, key="replay-key-001")
    again = adjust(clerk, participant, amount=25, key="replay-key-001")
    assert (waiting.status, waiting.replayed, again.status, again.replayed) == (202, False, 202, True)
    assert again.request.pk == waiting.request.pk and AdjustmentRequest.objects.count() == 1

    applied = adjust(boss, participant, amount=25, key="replay-key-002")
    repeat = adjust(boss, participant, amount=25, key="replay-key-002")
    assert (applied.status, repeat.status, repeat.replayed) == (201, 201, True)  # 201 again, not 200
    assert state_of(participant)[0] == 565  # 540 + 25, once
    assert LedgerEntry.objects.filter(type="MANUAL_CREDIT").count() == 1

    held = reverse(clerk, target.ref, key="replay-key-003")
    assert reverse(clerk, target.ref, key="replay-key-003").replayed is True  # not "a reversal is open"
    assert ReversalRequest.objects.count() == 1 and held.status == 202


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_a_missing_or_malformed_key_is_a_validation_error_and_writes_nothing(world):
    participant, _ = world
    clerk = manager()
    nothing = Snapshot(participant)
    for bad in (None, "", "short", "has spaces in it", "x" * 65, "bad" + chr(0) + "key-1234"):
        error = refused(
            lambda bad=bad: corrections.request_adjustment(
                actor_id=clerk.pk,
                unique_user_id=participant.unique_user_id,
                kind="MANUAL_CREDIT",
                amount=5,
                reason="x",
                direction=None,
                linked_transaction_id=None,
                request_key=bad,
                correlation_id=cid(),
            )
        )
        assert (error.status, error.code, list(error.errors)) == (
            400,
            ErrorCode.VALIDATION_FAILED,
            ["idempotency_key"],
        )
    assert nothing.unchanged()


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_the_same_key_with_another_body_is_a_conflict_and_each_table_has_its_own_key_space(world):
    participant, target = world
    clerk = manager()
    adjust(clerk, participant, amount=25, key="conflict-key-1")
    nothing = Snapshot(participant)
    bodies = [
        {"amount": 26},
        {"reason": "A different reason"},
        {"kind": "MANUAL_DEBIT"},
    ]
    for changed in bodies:
        error = refused(
            lambda changed=changed: adjust(
                clerk,
                participant,
                key="conflict-key-1",
                amount=changed.get("amount", 25),
                reason=changed.get("reason", "Goodwill gesture"),
                kind=changed.get("kind", "MANUAL_CREDIT"),
            )
        )
        assert (error.status, error.code, list(error.errors)) == (
            409,
            ErrorCode.VALIDATION_FAILED,
            ["idempotency_key"],
        )
    assert nothing.unchanged()
    other_table = reverse(clerk, target.ref, key="conflict-key-1")  # the same text on the reversal table
    assert (other_table.status, other_table.replayed) == (202, False)


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_a_key_is_scoped_to_the_requester(world):
    participant, _ = world
    first, second = manager(), manager()
    one = adjust(first, participant, amount=25, key="shared-key-001")
    two = adjust(second, participant, amount=25, key="shared-key-001")
    assert two.replayed is False and two.request.pk != one.request.pk


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_with_the_precheck_bypassed_the_constraint_converges_and_takes_the_losing_entry_back(
    world, monkeypatch
):
    """The savepoint: an Admin's attempt posts its entry, then the insert meets the unique key, and the entry
    goes with it. Mutation (expected, not yet run): posting outside the savepoint leaves two entries."""
    participant, _ = world
    boss = admin()
    first = adjust(boss, participant, amount=25, key="constraint-key-1")
    entries, balance = LedgerEntry.objects.count(), state_of(participant)
    monkeypatch.setattr(corrections, "_find_by_key", lambda model, actor_id, key: None)

    again = adjust(boss, participant, amount=25, key="constraint-key-1")

    assert (again.replayed, again.status, again.request.pk) == (True, 201, first.request.pk)
    assert LedgerEntry.objects.count() == entries and state_of(participant) == balance


@pytest.mark.srs("FR-API-6", scope="infrastructure")
def test_the_routes_require_the_header_and_replay_over_http(world):
    participant, target = world
    client = client_for(admin())
    body = {
        "unique_user_id": participant.unique_user_id,
        "kind": "MANUAL_CREDIT",
        "amount": 9,
        "reason": "Goodwill",
    }

    missing = call(client, "POST", ADJUST, body)
    assert missing.status_code == 400 and list(missing.json()["errors"]) == ["idempotency_key"]
    first = call(client, "POST", ADJUST, body, key="http-key-0001")
    second = call(client, "POST", ADJUST, body, key="http-key-0001")
    assert (first.status_code, second.status_code) == (201, 201)
    assert (first.json()["replayed"], second.json()["replayed"]) == (False, True)
    assert first.json()["request"] == second.json()["request"]
    other = call(client, "POST", ADJUST, {**body, "amount": 10}, key="http-key-0001")
    assert other.status_code == 409 and list(other.json()["errors"]) == ["idempotency_key"]

    reversal = {"transaction_id": target.ref, "reason": "Awarded twice"}
    one = call(client, "POST", REVERSALS, reversal, key="http-key-0002")
    two = call(client, "POST", REVERSALS, reversal, key="http-key-0002")
    assert (one.status_code, two.status_code, two.json()["replayed"]) == (201, 201, True)
