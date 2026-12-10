"""`ledger_verify` and the request tables (4.4b plan 5.2; AJ-20; review M-2, M-3).

The checks run on planted rows (the owner role, so the CHECKs and keys still hold but the service never ran):
* a mismatched APPLIED request is found (type, source, amount, direction, link, reversal target);
* a request that is not APPLIED but has an entry under its source is found;
* `threshold_seen` is compared with the threshold in the `after` snapshot of the request's settings version
  (a fail-open reading that stores a huge threshold while the setting is unset is found, M-2);
* with `strict_corrections` (the command), a correction entry that no APPLIED request applied is found
  (M-3)."""

from __future__ import annotations

import io
import uuid

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.accounts.models import Role
from apps.ledger import verify
from apps.ledger.models import AdjustmentRequest, ReversalRequest
from apps.ledger.sources import Source
from apps.ledger.types import EntryType
from tests.ledger.correction_helpers import (
    adjust,
    admin,
    approve,
    cancel,
    manager,
    reject,
    reverse,
    set_threshold,
)
from tests.ledger.helpers import Actor, cid, credit, make_participant, posting

pytestmark = pytest.mark.django_db

REF = "AJ-ABCDEFGH"


@pytest.fixture
def world():
    participant = make_participant()
    credit(participant, 500)
    return {
        "p": participant,
        "target": credit(participant, 50, EntryType.WINNER_REWARD),
        "boss": admin(),
        "cm": manager(),
    }


def _problems(w, *, strict: bool = True) -> list[str]:
    return verify.problems([w["p"].pk], strict_corrections=strict)


def _post_manual(w, ref: str, amount: int = 5, *, by: str = "boss"):
    """A MANUAL_CREDIT under the source `ref`, as the Admin (or the Coin Manager), posted straight through the
    engine."""
    role = Role.ADMIN if by == "boss" else Role.COIN_MANAGER
    with posting([w["p"]], Actor.staff(w[by].pk, roles={role})) as session:
        return session.credit(
            participant=w["p"].pk,
            type=EntryType.MANUAL_CREDIT,
            amount=amount,
            source=Source("coin_adjustment", ref),
            correlation_id=cid(),
            reason="Planted",
        )


def _plant(w, **override) -> AdjustmentRequest:
    """An APPLIED adjustment request of the Admin's, with the columns of `override` changed."""
    values = {
        "ref": REF,
        "participant_id": w["p"].pk,
        "kind": "MANUAL_CREDIT",
        "direction": None,
        "linked_entry_id": None,
        "amount": 5,
        "reason": "Planted",
        "state": "APPLIED",
        "approval_required": False,
        "threshold_seen": None,
        "settings_version_id": 1,
        "requested_by_id": w["boss"].pk,
        "requested_role": "ADMIN",
        "request_key": "key-" + uuid.uuid4().hex[:16],
        "request_hash": "0" * 64,
        "correlation_id": uuid.uuid4(),
        "decided_by_id": None,
        "decided_at": timezone.now(),
        "decision_reason": "",
        "applied_entry_id": None,
    }
    values.update(override)
    return AdjustmentRequest.objects.create(**values)


@pytest.mark.srs("FR-LDG-16", "FR-LDG-17", "AT-PAY-07", scope="infrastructure")
def test_a_ledger_built_only_by_the_workflow_is_clean_in_every_state_of_a_request(world):
    w = world
    set_threshold(w["boss"], 100)
    adjust(w["boss"], w["p"], amount=300)  # applied at once, above the threshold
    adjust(w["cm"], w["p"], amount=60)  # applied at once: within the threshold
    waiting = adjust(w["cm"], w["p"], amount=101)
    approve(w["boss"], adjust(w["cm"], w["p"], amount=150))
    reject(w["boss"], waiting)
    cancel(w["cm"], adjust(w["cm"], w["p"], amount=200))
    approve(w["boss"], reverse(w["cm"], w["target"].ref))
    reverse(w["boss"], credit(w["p"], 9, EntryType.WINNER_REWARD).ref)
    assert _problems(w) == []


@pytest.mark.srs("FR-LDG-16", scope="infrastructure")
def test_a_planted_applied_request_that_does_not_match_its_entry_is_found(world):
    """AJ-20. Mutation (expected, not yet run): `_adjustment_requests` checking nothing returns [] here."""
    w = world
    wrong_type = credit(w["p"], 5, EntryType.WINNER_REWARD)
    _plant(w, applied_entry_id=wrong_type.id)
    found = " | ".join(_problems(w, strict=False))
    assert "the applied entry is WINNER_REWARD, not MANUAL_CREDIT" in found
    assert "does not name the request as its source" in found
    assert "0 entries exist under its source, not 1" in found


@pytest.mark.srs("FR-LDG-16", scope="infrastructure")
def test_a_matching_planted_request_is_clean_and_a_wrong_direction_or_link_is_found(world):
    w = world
    entry = _post_manual(w, REF)
    _plant(w, applied_entry_id=entry.id)
    assert _problems(w) == []  # the converse also holds: this entry is applied by exactly one request
    adjustment_ref = "AJ-BCDEFGHJ"
    with posting([w["p"]], Actor.staff(w["boss"].pk, roles={Role.ADMIN})) as session:
        fixed = session.adjust(
            participant=w["p"].pk,
            direction="DEBIT",
            amount=5,
            linked_entry_id=w["target"].id,
            source=Source("coin_adjustment", adjustment_ref),
            correlation_id=cid(),
            reason="Planted",
        )
    _plant(
        w,
        ref=adjustment_ref,
        kind="ADJUSTMENT",
        direction="CREDIT",  # the entry went the other way
        linked_entry_id=w["target"].id,
        applied_entry_id=fixed.id,
    )
    assert "the applied entry's direction or link differs" in " | ".join(_problems(w))


@pytest.mark.srs("FR-LDG-16", scope="infrastructure")
def test_an_entry_under_the_source_of_a_request_that_is_not_applied_is_found(world):
    w = world
    waiting = adjust(w["cm"], w["p"], amount=5)
    _post_manual(w, waiting.request.ref)  # posted around the workflow
    found = _problems(w)
    assert any("PENDING_APPROVAL but 1 entries exist under its source" in line for line in found), found
    assert any("applied entry of 0 APPLIED requests" in line for line in found), found


@pytest.mark.srs("FR-LDG-17", scope="infrastructure")
def test_a_planted_applied_reversal_request_whose_entry_is_not_a_reversal_of_its_target_is_found(world):
    w = world
    other = credit(w["p"], 50, EntryType.WINNER_REWARD)  # 50 coins, as the target: the keys accept it
    ReversalRequest.objects.create(
        ref="RV-ABCDEFGH",
        participant_id=w["p"].pk,
        target_entry_id=w["target"].id,
        amount=50,
        reason="Planted",
        state="APPLIED",
        approval_required=False,
        settings_version_id=1,
        requested_by_id=w["boss"].pk,
        requested_role="ADMIN",
        request_key="key-" + uuid.uuid4().hex[:16],
        request_hash="0" * 64,
        correlation_id=uuid.uuid4(),
        decided_by=None,
        decided_at=timezone.now(),
        decision_reason="",
        applied_entry_id=other.id,
    )
    assert any("is not a reversal of its target" in line for line in _problems(w, strict=False))


@pytest.mark.srs("FR-LDG-16", "FR-CFG-15", scope="infrastructure")
def test_threshold_seen_must_equal_the_threshold_of_its_settings_version_review_m_2(world):
    """A fail-open reading stores a huge `threshold_seen` while the setting is unset: the CHECK, which only
    proves the stored fields agree with each other, accepts it, so `ledger_verify` compares it with the
    snapshot. Mutation (expected, not yet run): dropping `_threshold_problems` returns [] for each row."""
    w = world
    entry = _post_manual(w, REF, by="cm")
    _plant(  # a Coin Manager's 5 coins "within" a threshold of 10^9 that was never set
        w,
        applied_entry_id=entry.id,
        requested_by_id=w["cm"].pk,
        requested_role="COIN_MANAGER",
        threshold_seen=10**9,
    )
    request_id = AdjustmentRequest.objects.get(ref=REF).pk
    assert _problems(w) == [
        f"adjustment request {request_id} (participant {w['p'].pk}): "
        "threshold_seen differs from the threshold in its settings version"
    ]


@pytest.mark.srs("FR-LDG-16", "FR-CFG-15", scope="infrastructure")
def test_a_request_stamped_with_a_version_that_set_the_threshold_must_have_seen_it(world):
    w = world
    set_threshold(w["boss"], 100)
    version = 2  # the version that set it: its history row holds 100
    honest = adjust(w["cm"], w["p"], amount=101)  # waits, having seen 100
    assert honest.request.threshold_seen == 100 and honest.request.settings_version_id == version
    assert _problems(w) == []
    _plant(
        w,
        ref="AJ-CDEFGHJK",
        state="PENDING_APPROVAL",
        approval_required=True,
        requested_by_id=w["cm"].pk,
        requested_role="COIN_MANAGER",
        threshold_seen=None,  # unset, though version 2 says 100
        settings_version_id=version,
        decided_at=None,
        applied_entry_id=None,
    )
    assert any("threshold_seen differs" in line for line in _problems(w))


@pytest.mark.srs("FR-RBAC-5", "FR-LDG-17", scope="infrastructure")
def test_a_correction_posted_around_the_workflow_is_found_by_the_strict_check_and_the_command(world):
    """Review M-3, the converse. The library default leaves it off (the engine's own tests post corrections
    directly); the operator's command turns it on. Mutation (expected, not yet run): without the converse a
    MANUAL_CREDIT with no request is reported OK."""
    w = world
    _post_manual(w, "rogue-1")
    assert _problems(w, strict=False) == []
    found = _problems(w, strict=True)
    assert (
        len(found) == 1
        and "a MANUAL_CREDIT that is the applied entry of 0 APPLIED requests, not 1" in found[0]
    )
    out = io.StringIO()
    with pytest.raises(CommandError, match="1 ledger problem"):
        call_command("ledger_verify", stdout=out)
    assert "MANUAL_CREDIT" in out.getvalue()
    with posting([w["p"]], Actor.staff(w["boss"].pk, roles={Role.ADMIN})) as session:
        session.reverse(entry_id=w["target"].id, correlation_id=cid(), reason="Around the workflow")
    assert len(_problems(w, strict=True)) == 2  # a REVERSAL too


@pytest.mark.srs("FR-LDG-16", "FR-CFG-15", scope="infrastructure")
def test_a_threshold_that_was_set_and_cleared_reads_as_null_through_a_present_null_key(world):
    """The snapshot of the clearing version holds the key with a JSON null (not a missing key): a request
    stamped with it and `threshold_seen` null is clean, and a stored 100 would be found."""
    w = world
    set_threshold(w["boss"], 100)
    set_threshold(w["boss"], None)
    waiting = adjust(w["cm"], w["p"], amount=5)  # unset again: it waits
    assert (waiting.status, waiting.request.threshold_seen) == (202, None)
    assert waiting.request.settings_version_id == 3  # set (2), cleared (3)
    assert _problems(w) == []
    _plant(
        w,
        ref="AJ-DEFGHJKM",
        state="PENDING_APPROVAL",
        approval_required=True,
        requested_by_id=w["cm"].pk,
        requested_role="COIN_MANAGER",
        threshold_seen=100,  # the cleared version says null
        amount=1000,  # above 100, so the stored row is consistent with its own threshold
        settings_version_id=3,
        decided_at=None,
        applied_entry_id=None,
    )
    assert any("threshold_seen differs" in line for line in _problems(w))


@pytest.mark.srs("FR-LDG-16", scope="infrastructure")
def test_a_request_whose_participant_has_no_balance_entry_or_hold_is_still_checked(world):
    """Review L-3: the full run finds participants through the request tables too."""
    lone = make_participant()  # no balance row, no entry, no hold
    _plant(
        world,
        ref="AJ-EFGHJKMN",
        participant_id=lone.pk,
        state="PENDING_APPROVAL",
        approval_required=True,
        requested_by_id=world["cm"].pk,
        requested_role="COIN_MANAGER",
        threshold_seen=999,
        amount=1000,  # above 999, so the row is consistent with its own threshold
        settings_version_id=1,
        decided_at=None,
        applied_entry_id=None,
    )
    assert any("threshold_seen differs" in line for line in verify.problems())  # no participant ids given


@pytest.mark.srs("FR-LDG-16", "FR-LDG-17", scope="infrastructure")
def test_the_applied_entrys_actor_must_be_the_staff_member_who_held_the_authority(world):
    """AJ-9, planted rows. An approved request's entry is the approving Admin's; one applied at once is the
    requester's. Mutation (expected, not yet run): without `_actor_problems` both rows below report clean."""
    w = world
    entry = _post_manual(w, REF, by="cm")  # posted by the Coin Manager
    # Applied at once by the Admin, but the entry is the Coin Manager's: the actor is wrong.
    _plant(w, applied_entry_id=entry.id)
    assert any("actor is not the staff member who held the authority" in line for line in _problems(w))

    other = make_participant()
    credit(other, 100)
    second = _post_manual({**w, "p": other}, "AJ-FGHJKMNP", by="boss")
    _plant(  # approved by the other Admin, but the entry is this Admin's
        {**w, "p": other},
        ref="AJ-FGHJKMNP",
        state="APPLIED",
        approval_required=True,
        requested_by_id=w["cm"].pk,
        requested_role="COIN_MANAGER",
        decided_by_id=admin().pk,
        applied_entry_id=second.id,
    )
    found = verify.problems([other.pk], strict_corrections=True)
    assert any("actor is not the staff member who held the authority" in line for line in found), found
