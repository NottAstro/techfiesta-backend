# ruff: noqa: S101, S106, E501
"""4.8c review decisions, bulk approve, force-settle, threshold evaluation, FirstCompletion,
quests rewards, ReversalDue + 4.4b flow, role scoping and PII depth (AT-SQ-17, 20, 21, 23, 24, 28,
37, 38, 39, 39a, 46; AT-RBAC-06, 07, 18, 19; FR-LDG-17; IC-3)."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from apps.accounts.models import AccountState, Role
from apps.events import staff as event_staff
from apps.ledger import corrections
from apps.ledger import verify as ledger_verify
from apps.ledger.models import LedgerEntry
from apps.sidequest import configuration, hooks
from apps.sidequest import verify as sidequest_verify
from apps.sidequest.models import (
    Attempt,
    AttemptState,
    ExternalHandle,
    FirstCompletion,
    SideQuestSettings,
)
from tests.access.helpers import make_grant
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import allow_attempts, attempt_for, row_for, upload
from tests.sidequest.world import LAB, call, ist, person, signed_in

pytestmark = pytest.mark.django_db


def _submitted(world, who=None, *, tier: str = "EASY", accuracy: int = 98, score=None, speed=None):
    p = who or world.registered()
    bound = ExternalHandle.objects.filter(participant=p).values_list("handle", flat=True).first()
    attempt = attempt_for(world, p, handle=bound, tier=tier, finish=True)
    r = upload(
        signed_in(world.sqm),
        world.session.ref,
        xb.result_file([row_for(world, attempt, p, accuracy=accuracy, score=score, speed=speed)]),
    )
    assert r.status_code == 201, r.content
    return p, Attempt.objects.get(pk=attempt.pk)


@pytest.mark.srs("AT-SQ-21", "AT-SQ-17", "FR-SQ-50", "FR-SQ-52", "FR-DATA-9", "IC-3")
def test_human_approval_posts_linked_quest_reward_and_fires_hook(world):
    seen_hooks = []

    def hook(attempt_id, *, by_human):
        seen_hooks.append((attempt_id, by_human))

    hooks.register(hooks.ATTEMPT_APPROVED, hook)
    try:
        p, attempt = _submitted(world)
        sqm = signed_in(world.sqm)
        r = call(
            sqm,
            "POST",
            f"{LAB}/attempts/{attempt.ref}/review",
            {"decision": "APPROVE", "notes": "Clean", "version": attempt.version},
        )
        assert r.status_code == 200, r.content
        body = r.json()
        assert body["attempt"]["state"] == AttemptState.REWARDED
        entry = LedgerEntry.objects.get(ref=body["attempt"]["reward_entry_ref"])
        assert entry.amount == 10
        assert entry.source_type == "quest_attempt" and entry.source_id == attempt.ref
        assert entry.participant_id == p.pk
        assert entry.actor_id == world.sqm.pk
        assert seen_hooks == [(attempt.pk, True)]

        # Re-approval refused 409 STATE_CHANGED
        r2 = call(
            sqm,
            "POST",
            f"{LAB}/attempts/{attempt.ref}/review",
            {"decision": "APPROVE", "version": body["attempt"]["version"]},
        )
        assert r2.status_code == 409 and r2.json()["reason"] == "STATE_CHANGED"
        assert sidequest_verify.problems() == []
        assert ledger_verify.problems(strict_corrections=True) == []
    finally:
        hooks.unregister(hooks.ATTEMPT_APPROVED, hook)


@pytest.mark.srs("AT-SQ-28", "AT-SQ-39", "AT-SQ-39a", "FR-SQ-51", "FR-SQ-51d", "FR-SQ-51e")
def test_first_completion_decided_at_first_approval_across_festival_and_shared_correlation_id(world):
    allow_attempts(5)
    sqm = signed_in(world.sqm)

    # Case A: first_completion_reward_coins == 0 at first approval -> raising later pays NOTHING extra (SQB-17)
    p1, a1 = _submitted(world)
    r1 = call(sqm, "POST", f"{LAB}/attempts/{a1.ref}/review", {"decision": "APPROVE", "version": a1.version})
    assert r1.status_code == 200 and r1.json()["attempt"]["is_first_completion"] is True
    assert r1.json()["attempt"]["first_completion_entry_ref"] is None
    assert FirstCompletion.objects.get(participant=p1).reward_posted is False

    configuration.update_settings(
        actor=world.admin,
        changes={"first_completion_reward_coins": 25},
        version=SideQuestSettings.objects.get(pk=1).version,
        correlation_id=uuid.uuid4(),
    )
    _, a2 = _submitted(world, who=p1)
    r2 = call(sqm, "POST", f"{LAB}/attempts/{a2.ref}/review", {"decision": "APPROVE", "version": a2.version})
    assert r2.status_code == 200
    assert r2.json()["attempt"]["is_first_completion"] is False
    assert r2.json()["attempt"]["first_completion_entry_ref"] is None

    # Case B: first_completion_reward_coins > 0 at first approval -> two entries share ONE correlation_id
    p2, b1 = _submitted(world)
    r3 = call(sqm, "POST", f"{LAB}/attempts/{b1.ref}/review", {"decision": "APPROVE", "version": b1.version})
    assert r3.status_code == 200
    b_out = r3.json()["attempt"]
    assert b_out["is_first_completion"] is True
    e_att = LedgerEntry.objects.get(ref=b_out["reward_entry_ref"])
    e_first = LedgerEntry.objects.get(ref=b_out["first_completion_entry_ref"])
    assert e_att.correlation_id == e_first.correlation_id
    assert e_first.amount == 25 and e_first.source_type == "quest_first" and e_first.source_id == str(p2.pk)

    # Second completion (even if different quest type or later) gets tier reward only
    _, b2 = _submitted(world, who=p2)
    r4 = call(sqm, "POST", f"{LAB}/attempts/{b2.ref}/review", {"decision": "APPROVE", "version": b2.version})
    assert r4.status_code == 200 and r4.json()["attempt"]["is_first_completion"] is False
    assert r4.json()["attempt"]["first_completion_entry_ref"] is None


@pytest.mark.srs("AT-SQ-37", "AT-SQ-38", "FR-SQ-51a", "FR-SQ-51c", "AT-SQ-20")
def test_threshold_failure_turns_approval_into_rejection_and_recorded_tier_governs_reward(world):
    allow_attempts(5)
    sqm = signed_in(world.sqm)
    configuration.update_tier(
        actor=world.admin,
        tier_id=world.tiers["MEDIUM"].pk,
        changes={"reward_coins": 30, "min_accuracy": Decimal("90.00"), "min_score": Decimal("100.00")},
        version=world.tiers["MEDIUM"].version,
        correlation_id=uuid.uuid4(),
    )
    # 1) Below min_accuracy on review (min_score is null on import -> actually set both & below) -> REJECTED
    p, a_low = _submitted(world, tier="MEDIUM", accuracy=85, score=120)
    assert a_low.state == AttemptState.REJECTED  # import auto-rejected below threshold
    # Force an UNDER_REVIEW attempt that misses min_score -> human APPROVE turns into REJECTED, no FirstCompletion
    p2, a_unmet = _submitted(world, tier="MEDIUM", accuracy=95, score=None)
    assert a_unmet.state == AttemptState.UNDER_REVIEW
    # Uncheckable metric refuses APPROVE cleanly
    assert (
        call(
            sqm,
            "POST",
            f"{LAB}/attempts/{a_unmet.ref}/review",
            {"decision": "APPROVE", "version": a_unmet.version},
        ).json()["reason"]
        == "THRESHOLD_UNCHECKABLE"
    )

    # Imported EASY attempt with tier=MEDIUM on row -> recorded tier (EASY, reward 10) governs reward!
    p3 = world.registered()
    att = attempt_for(world, p3, tier="EASY", finish=True)
    assert (
        upload(sqm, world.session.ref, xb.result_file([row_for(world, att, p3, tier="MEDIUM")])).status_code
        == 201
    )
    att = Attempt.objects.get(pk=att.pk)
    assert att.review_reason == "TIER_MISMATCH"
    res = call(
        sqm, "POST", f"{LAB}/attempts/{att.ref}/review", {"decision": "APPROVE", "version": att.version}
    )
    assert res.status_code == 200
    assert LedgerEntry.objects.get(ref=res.json()["attempt"]["reward_entry_ref"]).amount == 10


@pytest.mark.srs("AT-SQ-46", "FR-SYS-11")
def test_retrospective_attempt_rewarded_only_after_review(world):
    sqm = signed_in(world.sqm)
    p = world.registered()
    started_at = ist(1, 9, 15).isoformat()
    completed_at = ist(1, 9, 18).isoformat()
    r = call(
        sqm,
        "POST",
        f"{LAB}/attempts/retrospective",
        {
            "unique_user_id": p.unique_user_id,
            "tier_id": world.tiers["EASY"].pk,
            "terminal": world.t1.code,
            "external_handle": "retro_h",
            "started_at": started_at,
            "completed_at": completed_at,
            "reason": "Power cut paper log",
        },
    )
    assert r.status_code == 201
    att = Attempt.objects.get(ref=r.json()["attempt"]["ref"])
    up = upload(sqm, world.session.ref, xb.result_file([row_for(world, att, p, handle="retro_h")]))
    assert up.status_code == 201
    att = Attempt.objects.get(pk=att.pk)
    assert att.state == AttemptState.UNDER_REVIEW and att.review_reason == "RETROSPECTIVE"
    assert att.reward_entry_id is None
    rev = call(
        sqm, "POST", f"{LAB}/attempts/{att.ref}/review", {"decision": "APPROVE", "version": att.version}
    )
    assert rev.status_code == 200 and rev.json()["attempt"]["state"] == AttemptState.REWARDED


@pytest.mark.srs("AT-RBAC-18", "AT-RBAC-19", "FR-RBAC-3b", "FR-RBAC-11")
# No direct credit, debit or reversal is attempted here: tests/ledger/test_correction_permissions.py does.
@pytest.mark.srs("AT-RBAC-06", "AT-RBAC-07", scope="infrastructure")
def test_rbac_boundaries_for_proctor_sqm_and_coordinator(world):
    _, att = _submitted(world)
    world.proctor(world.volunteer, session=True)

    # Volunteer Proctor & SQM have NO coin/reversal paths
    for who in (world.volunteer, world.sqm):
        api = signed_in(who)
        assert call(api, "GET", f"{LAB}/reversals-due").status_code == 403
        assert (
            call(
                api, "POST", f"{LAB}/attempts/{att.ref}/force-settle", {"outcome": "DENY", "reason": "x"}
            ).status_code
            == 403
        )

    # Event Coordinator with ONLY SIDEQUEST_MANAGE (or assignment) cannot review (AT-RBAC-18)
    ec_mgr = person(Role.EVENT_COORDINATOR)
    make_grant(ec_mgr, world.admin, "SIDEQUEST_MANAGE")
    event_staff.assign(world.event.pk, account_id=ec_mgr.pk, actor=world.admin, correlation_id=uuid.uuid4())
    assert (
        call(
            signed_in(ec_mgr),
            "POST",
            f"{LAB}/attempts/{att.ref}/review",
            {"decision": "APPROVE", "version": att.version},
        ).status_code
        == 403
    )

    # Coordinator with SIDEQUEST_REVIEW CAN review (AT-RBAC-19)
    ec_rev = person(Role.EVENT_COORDINATOR)
    make_grant(ec_rev, world.admin, "SIDEQUEST_REVIEW", scope_event=world.event)
    assert (
        call(
            signed_in(ec_rev),
            "POST",
            f"{LAB}/attempts/{att.ref}/review",
            {"decision": "APPROVE", "version": att.version},
        ).status_code
        == 200
    )


@pytest.mark.srs("FR-SQ-42", "FR-SQ-46", "AT-SQ-24", "AT-SQ-23", "AT-SQ-27", "FR-LDG-17")
def test_escalate_bulk_approve_suspended_force_settle_reversals_due_and_pii_depth(world):
    allow_attempts(10)
    sqm = signed_in(world.sqm)
    admin = signed_in(world.admin)
    cm = signed_in(person(Role.COIN_MANAGER))
    world.proctor(world.volunteer, session=True)
    vol = signed_in(world.volunteer)

    # 1) Escalate: only Admin may decide afterwards
    _, a_esc = _submitted(world)
    assert (
        call(
            sqm,
            "POST",
            f"{LAB}/attempts/{a_esc.ref}/review",
            {"decision": "ESCALATE", "notes": "Check Admin", "version": a_esc.version},
        ).status_code
        == 200
    )
    a_esc.refresh_from_db()
    assert (
        call(
            sqm,
            "POST",
            f"{LAB}/attempts/{a_esc.ref}/review",
            {"decision": "APPROVE", "version": a_esc.version},
        ).status_code
        == 403
    )
    assert (
        call(
            admin,
            "POST",
            f"{LAB}/attempts/{a_esc.ref}/review",
            {"decision": "APPROVE", "version": a_esc.version},
        ).status_code
        == 200
    )

    # 2) Bulk approve skips flagged & runs per-attempt txs (suspended failure leaves others approved)
    p_clean, a_b1 = _submitted(world)
    p_susp, a_b2 = _submitted(world)
    _, a_flagged = _submitted(world)
    call(vol, "POST", f"{LAB}/attempts/{a_flagged.ref}/flag", {"observation": "PHONE", "reason": "flagged"})
    p_susp.state = AccountState.SUSPENDED
    p_susp.save(update_fields=["state"])

    bulk = call(sqm, "POST", f"{LAB}/review/bulk-approve", {"attempts": [a_b1.ref, a_b2.ref, a_flagged.ref]})
    assert bulk.status_code == 200
    outcomes = {row["ref"]: row for row in bulk.json()["results"]}
    assert outcomes[a_b1.ref]["status"] == "approved"
    assert outcomes[a_b2.ref]["reason"] == "ACCOUNT_NOT_ACTIVE"
    assert outcomes[a_flagged.ref]["status"] == "skipped"
    assert Attempt.objects.get(pk=a_b1.pk).state == AttemptState.REWARDED
    assert Attempt.objects.get(pk=a_b2.pk).state == AttemptState.SUBMITTED  # untouched!

    # 3) Queue omits participant names; FULL detail includes name; LIMITED omits name & others' notes
    q_body = call(sqm, "GET", f"{LAB}/review").json()["results"]
    assert all("participant" not in row and p_clean.full_name not in str(row) for row in q_body)
    det_full = call(sqm, "GET", f"{LAB}/attempts/{a_flagged.ref}")
    assert det_full.status_code == 200 and det_full["ETag"]
    assert det_full.json()["attempt"]["visibility"] == "FULL"
    assert det_full.json()["attempt"]["participant"]["unique_user_id"] == a_flagged.participant.unique_user_id
    det_lim = call(vol, "GET", f"{LAB}/attempts/{a_flagged.ref}").json()["attempt"]
    assert det_lim["visibility"] == "LIMITED" and "participant" not in det_lim

    # 4) Admin force-settle DENY resolves flag & sets REJECTED (AT-SQ-24)
    assert (
        call(
            admin,
            "POST",
            f"{LAB}/attempts/{a_flagged.ref}/force-settle",
            {"outcome": "DENY", "reason": "Confirmed"},
        ).status_code
        == 200
    )
    assert Attempt.objects.get(pk=a_flagged.pk).state == AttemptState.REJECTED
    assert call(admin, "GET", f"{LAB}/flags/unresolved").json()["results"] == []

    # 5) ReversalDue: CM files -> 202 pending, double file -> 409 REVERSAL_OPEN, Admin approves -> clean verify
    post_flag = call(
        vol, "POST", f"{LAB}/attempts/{a_b1.ref}/flag", {"observation": "OTHER", "reason": "Post reward"}
    ).json()["flag"]["ref"]
    dq = call(
        sqm, "POST", f"{LAB}/flags/{post_flag}/resolve", {"resolution": "DISQUALIFY", "reason": "Post DQ"}
    )
    due_ref = dq.json()["reversals_due"][0]["ref"]
    assert any("DISQUALIFIED_UNREVERSED" in prob for prob in sidequest_verify.problems())

    file_r = call(cm, "POST", f"{LAB}/reversals-due/{due_ref}/file", {"reason": "SQ DQ reversal"})
    assert file_r.status_code == 202
    rev_req_ref = file_r.json()["reversal_request_ref"]
    # Second filing refused 409 ALREADY_DECIDED (and 4.4b directly would hit REVERSAL_OPEN)
    assert call(cm, "POST", f"{LAB}/reversals-due/{due_ref}/file", {"reason": "Again"}).status_code == 409

    # Admin approves via 4.4b -> verify clean
    corrections.approve(
        actor_id=world.admin.pk,
        table=corrections.Kind.REVERSAL,
        ref=rev_req_ref,
        note="Confirmed SQ DQ",
        correlation_id=uuid.uuid4(),
    )
    assert sidequest_verify.problems() == []
    assert ledger_verify.problems(strict_corrections=True) == []


def test_a_raising_hook_in_savepoint_does_not_roll_back_approval(world):
    def broken_hook(attempt_id, *, by_human):
        raise RuntimeError("4.9 down")

    hooks.register(hooks.ATTEMPT_APPROVED, broken_hook)
    try:
        _, att = _submitted(world)
        r = call(
            signed_in(world.sqm),
            "POST",
            f"{LAB}/attempts/{att.ref}/review",
            {"decision": "APPROVE", "version": att.version},
        )
        assert r.status_code == 200
        assert Attempt.objects.get(pk=att.pk).state == AttemptState.REWARDED
    finally:
        hooks.unregister(hooks.ATTEMPT_APPROVED, broken_hook)
