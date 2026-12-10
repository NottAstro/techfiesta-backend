"""The approval-time re-check (4.4b review L-1, L-3): a reversal request that was fine when made, but whose
target was reversed around the workflow since, is refused at approval with 409 `errors.transaction_id`, not a
500, leaves the request waiting and posts nothing."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from tests.festival.fest_helpers import client_for
from tests.ledger.correction_helpers import Snapshot, admin, call, fresh, manager, reverse
from tests.ledger.helpers import Actor, cid, credit, make_participant, posting

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-LDG-17", "FR-LDG-14", scope="infrastructure")
def test_an_approval_after_the_target_was_reversed_around_the_workflow_is_a_409_and_posts_nothing():
    """Mutation (expected, not yet run): deleting `_check_reversal_target` from `_approve` lets `reverse()`
    replay the existing REVERSAL, which `_post` turns into `LedgerMisuse`, a 500."""
    participant = make_participant()
    credit(participant, 100)
    target = credit(participant, 40, EntryType.WINNER_REWARD)
    boss = admin()
    waiting = reverse(manager(), target.ref).request
    with posting([participant], Actor.staff(boss.pk, roles={Role.ADMIN})) as session:
        session.reverse(entry_id=target.id, correlation_id=cid(), reason="Around the workflow")
    nothing = Snapshot(participant)

    response = call(client_for(boss), "POST", f"/api/admin/coins/reversals/{waiting.ref}/approve", {})

    assert response.status_code == 409, response.content
    body = response.json()
    assert (body["ok"], body["code"], list(body["errors"])) == (
        False,
        "VALIDATION_FAILED",
        ["transaction_id"],
    )
    assert fresh(waiting).state == "PENDING_APPROVAL" and nothing.unchanged()
    assert LedgerEntry.objects.filter(linked_entry_id=target.id, type="REVERSAL").count() == 1
