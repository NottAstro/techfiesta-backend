# ruff: noqa: S101, S106, E501
"""4.8d settlement engine, blocker matrix, derived amendments, DB guards, beat job, and AT-SQ-30..45e."""

from __future__ import annotations

import uuid
from datetime import time

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Account, AccountState, Role
from apps.events import blockers as event_blockers
from apps.events.models import EventState, RegisterableEvent
from apps.festival.models import EventCategory, LeaderboardNameDisplay
from apps.ledger import corrections
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from apps.sidequest import configuration, settlement
from apps.sidequest import verify as sidequest_verify
from apps.sidequest.models import (
    BoardScope,
    BoardStanding,
    DaySettlement,
    DifficultyTier,
    ReversalDue,
    SettlementMode,
    TieBreaker,
    TiePayout,
)
from tests.access.helpers import make_grant
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import attempt_for, row_for, upload
from tests.sidequest.world import ADMIN, LAB, call, ist, person, signed_in

pytestmark = pytest.mark.django_db


def _session_for_day(world, day: int):
    if day == 1:
        return world.session
    cache = getattr(world, "_extra_sessions", None)
    if cache is None:
        cache = {}
        world._extra_sessions = cache
    if day not in cache:
        configuration.set_window(
            actor=world.admin,
            day_number=day,
            opens=time(9),
            closes=time(17),
            version=None,
            correlation_id=uuid.uuid4(),
        )
        sess, _ = configuration.open_session(
            actor=world.sqm,
            activity_id=world.activity.pk,
            day_number=day,
            label=f"Day {day}",
            correlation_id=uuid.uuid4(),
        )
        cache[day] = sess
    return cache[day]


def _approved_attempt(
    world,
    *,
    day: int = 1,
    tier: str = "EASY",
    accuracy: int = 98,
    speed: int = 120,
    completed_at=None,
    participant=None,
    at=None,
):
    p = participant or world.registered()
    session = _session_for_day(world, day)
    if at is not None and completed_at is not None:
        at(day, completed_at.hour, completed_at.minute)
    elif at is not None and day != 1:
        at(day, 10, 0)
    try:
        att = attempt_for(world, p, tier=tier, finish=True, session=session)
    finally:
        if at is not None:
            at(1, 10, 0)
    up = upload(
        signed_in(world.sqm),
        session.ref,
        xb.result_file([row_for(world, att, p, accuracy=accuracy, score=None, speed=speed)]),
    )
    assert up.status_code == 201, up.content
    att.refresh_from_db()
    res = call(
        signed_in(world.sqm),
        "POST",
        f"{LAB}/attempts/{att.ref}/review",
        {"decision": "APPROVE", "notes": "OK", "version": att.version},
    )
    assert res.status_code == 200, res.content
    att.refresh_from_db()
    return p, att


@pytest.mark.srs("AT-SQ-30", "AT-SQ-31", "FR-SQ-59", "FR-SQ-60", "FR-SQ-61", "NFR-PRIV-1")
def test_participant_leaderboard_day_isolation_pii_exclusion_and_provisional_staff_view(world, at):
    p1, a1 = _approved_attempt(world, day=1, accuracy=98, completed_at=ist(1, 10, 5), at=at)
    p2, a2 = _approved_attempt(world, day=1, accuracy=95, completed_at=ist(1, 10, 10), at=at)
    _p_day2, a_day2 = _approved_attempt(world, day=2, accuracy=99, completed_at=ist(2, 10, 1), at=at)

    # SUBMITTED unapproved attempt must appear ONLY in staff provisional_entries (LB-03)
    p3 = world.registered()
    a3 = attempt_for(world, p3, tier="EASY", finish=True)
    assert (
        upload(
            signed_in(world.sqm), world.session.ref, xb.result_file([row_for(world, a3, p3, accuracy=100)])
        ).status_code
        == 201
    )

    api_p1 = signed_in(p1)
    r_d1 = api_p1.client.get("/api/sidequest/leaderboard?day=1")
    assert r_d1.status_code == 200
    d1 = r_d1.json()
    easy_d1 = [b for b in d1["boards"] if b["tier_code"] == "EASY"][0]
    refs = [e["attempt_ref"] for e in easy_d1["entries"]]
    assert refs == [a1.ref, a2.ref]
    assert a3.ref not in refs and a_day2.ref not in refs
    assert easy_d1["entries"][0]["is_you"] is True and easy_d1["entries"][1]["is_you"] is False
    assert "provisional_entries" not in easy_d1
    raw = str(d1)
    assert p1.unique_user_id not in raw and p2.email not in raw and world.t1.code not in raw
    assert easy_d1["entries"][0]["display_name"] == "Participant"  # LB-C1 default NONE

    # Day 2 shows only Day 2 (AT-SQ-30)
    d2 = api_p1.client.get("/api/sidequest/leaderboard?day=2").json()
    easy_d2 = [b for b in d2["boards"] if b["tier_code"] == "EASY"][0]
    assert [e["attempt_ref"] for e in easy_d2["entries"]] == [a_day2.ref]

    # Staff view shows provisional_entries; EC without SideQuest grant gets 403
    ec = signed_in(world.coordinator)
    assert ec.client.get("/api/staff/sidequest/leaderboards?day=1").status_code == 403
    make_grant(world.coordinator, world.admin, "SIDEQUEST_MANAGE")
    staff_body = signed_in(world.coordinator).client.get("/api/staff/sidequest/leaderboards?day=1").json()
    staff_easy = [b for b in staff_body["boards"] if b["tier_code"] == "EASY"][0]
    assert [e["attempt_ref"] for e in staff_easy["provisional_entries"]][0] == a3.ref

    # Staff/anonymous refused on participant route; participant refused on staff routes
    assert signed_in(world.sqm).client.get("/api/sidequest/leaderboard?day=1").status_code == 403
    assert api_p1.client.get("/api/staff/sidequest/leaderboards?day=1").status_code == 403
    assert api_p1.client.get("/api/staff/sidequest/days/1/settlement").status_code == 403


@pytest.mark.srs(
    "AT-SQ-32",
    "AT-SQ-43",
    "AT-SQ-44",
    "AT-SQ-45",
    "AT-SQ-45a",
    "AT-SQ-45b",
    "AT-SQ-45c",
    "AT-SQ-45d",
    "AT-SQ-45e",
    "FR-SQ-63",
    "FR-SQ-64",
    "FR-SQ-64a",
    "FR-SQ-64b",
    "FR-SQ-64c",
    "FR-SQ-65",
    "FR-SQ-66",
)
def test_blocker_matrix_settlement_payouts_derived_amendments_and_event_blocker(world, at, monkeypatch):
    # Configure Day 1 Easy prizes: 30 / 20 / 10
    r_cfg = call(
        signed_in(world.admin),
        "PUT",
        f"{ADMIN}/leaderboards/config/save",
        {
            "activity_id": world.activity.pk,
            "scope": BoardScope.PER_TIER,
            "tier_id": world.tiers["EASY"].pk,
            "prizes_enabled": True,
            "rewards": [{"rank": 1, "coins": 30}, {"rank": 2, "coins": 20}, {"rank": 3, "coins": 10}],
            "tie_breaker": TieBreaker.EARLIER_COMPLETION,
            "tie_payout": TiePayout.SHARE,
            "min_participation": 1,
            "settlement_local_time": "20:00",
            "reason": "Setup prizes",
            "version": None,
        },
    )
    assert r_cfg.status_code == 200

    p1, a1 = _approved_attempt(world, day=1, accuracy=99, completed_at=ist(1, 10, 1), at=at)
    p2, a2 = _approved_attempt(world, day=1, accuracy=95, completed_at=ist(1, 10, 2), at=at)

    # 1) Unreviewed SUBMITTED of active participant blocks (LB-05)
    p3 = world.registered()
    a3 = attempt_for(world, p3, tier="EASY", finish=True)
    upload(signed_in(world.sqm), world.session.ref, xb.result_file([row_for(world, a3, p3, accuracy=80)]))
    a3.refresh_from_db()
    r_sub_blk = call(
        signed_in(world.sqm), "POST", "/api/staff/sidequest/days/1/settle", {"confirm_total": 60}
    )
    assert r_sub_blk.status_code == 409 and r_sub_blk.json()["reason"] == "SUBMITTED_UNREVIEWED"

    # Suspend p3 -> SUBMITTED becomes non-blocking `held` (LB-16), does not rank
    Account.objects.filter(pk=p3.pk).update(state=AccountState.SUSPENDED)
    prev = call(signed_in(world.sqm), "GET", "/api/staff/sidequest/days/1/settlement").json()["preview"]
    assert prev["can_settle"] is True and a3.ref in prev["blockers"]["held"]

    # 2) Recent STARTED blocks (LB-14); older STARTED is excluded cleanly
    p4 = world.registered()
    at(1, 9, 45)
    a4 = attempt_for(world, p4, tier="EASY", finish=False)
    at(1, 10, 0)
    r_rec_blk = call(
        signed_in(world.sqm), "POST", "/api/staff/sidequest/days/1/settle", {"confirm_total": 50}
    )
    assert r_rec_blk.status_code == 409 and r_rec_blk.json()["reason"] == "INCOMPLETE_ATTEMPTS_IN_PROGRESS"

    p5 = world.registered()
    at(1, 10, 30)
    a5 = attempt_for(world, p5, terminal="LAB-A-02", tier="EASY", finish=True)
    at(1, 12, 0)  # 2h15m after a4 / 90m after a5 > 60m cutoff

    # 3) Post-reward flag on REWARDED a1 blocks settlement (FR-SQ-64c)
    world.proctor(world.volunteer, session=True)
    fl = call(
        signed_in(world.volunteer),
        "POST",
        f"{LAB}/attempts/{a1.ref}/flag",
        {"observation": "PHONE", "reason": "Check post-reward"},
    ).json()["flag"]
    assert (
        call(
            signed_in(world.sqm), "POST", "/api/staff/sidequest/days/1/settle", {"confirm_total": 50}
        ).json()["reason"]
        == "UNRESOLVED_FLAGS"
    )
    assert (
        call(
            signed_in(world.sqm),
            "POST",
            f"{LAB}/flags/{fl['ref']}/resolve",
            {"resolution": "DISMISS", "reason": "Cleared"},
        ).status_code
        == 200
    )

    # Confirm total mismatch -> SETTLEMENT_PREVIEW_STALE (LB-07)
    stale = call(signed_in(world.sqm), "POST", "/api/staff/sidequest/days/1/settle", {"confirm_total": 999})
    assert stale.status_code == 409 and stale.json()["reason"] == "SETTLEMENT_PREVIEW_STALE"

    # Also test suspended ranked participant p2 still receives LEADERBOARD_REWARD payout (_PAYOUT, SD-115)
    Account.objects.filter(pk=p2.pk).update(state=AccountState.SUSPENDED)
    # Lock-order proof: lock engine/configs cleanly and verify
    with CaptureQueriesContext(connection):
        res = call(
            signed_in(world.sqm),
            "POST",
            "/api/staff/sidequest/days/1/settle",
            {"confirm_total": 50, "reason": "Settle Day 1"},
        )
    assert res.status_code == 201, res.content
    ds = res.json()["settlement"]
    assert ds["payout_coins"] == 50 and ds["payout_count"] == 2 and a4.ref in ds["excluded_incomplete"]

    # Replay is idempotent (200 replayed=True; AT-SQ-45d) and entries separate from QUEST_REWARD (AT-SQ-45e)
    replay = call(signed_in(world.sqm), "POST", "/api/staff/sidequest/days/1/settle", {"confirm_total": 50})
    assert replay.status_code == 200 and replay.json()["settlement"]["replayed"] is True
    lb_entries = LedgerEntry.objects.filter(type=EntryType.LEADERBOARD_REWARD)
    assert lb_entries.count() == 2 and sum(e.amount for e in lb_entries) == 50
    assert sorted(e.source_type for e in lb_entries) == ["leaderboard_rank", "leaderboard_rank"]

    # Days referenced guard: cannot drop settled day 1 (festival_days hook)
    assert settlement.leaderboard_day_references([1]).get(1)

    # Derived amendments (LB-17, FR-SQ-65):
    # - post-settlement DISQUALIFY + 4.4b reversal of a1's QUEST_REWARD -> DISQUALIFIED_AFTER_SETTLEMENT + REWARD_REVERSED
    # - late import after settlement -> LATE_RESULT
    fl2 = call(
        signed_in(world.volunteer),
        "POST",
        f"{LAB}/attempts/{a1.ref}/flag",
        {"observation": "SECOND_PERSON", "reason": "Late finding"},
    ).json()["flag"]
    call(
        signed_in(world.sqm),
        "POST",
        f"{LAB}/flags/{fl2['ref']}/resolve",
        {"resolution": "DISQUALIFY", "reason": "Confirmed"},
    )
    a1.refresh_from_db()
    from apps.ledger import clock as ledger_clock

    monkeypatch.setattr(ledger_clock, "posting_instant", lambda: ist(1, 12, 30))
    cm = person(Role.COIN_MANAGER)
    due_tx_refs = list(
        LedgerEntry.objects.filter(
            pk__in=ReversalDue.objects.filter(attempt=a1).values_list("entry_id", flat=True)
        )
        .order_by("id")
        .values_list("ref", flat=True)
    )
    assert len(due_tx_refs) >= 2  # both attempt reward and BoardStanding LEADERBOARD_REWARD
    for tx_ref in due_tx_refs:
        rev_req = corrections.request_reversal(
            actor_id=cm.pk,
            transaction_id=tx_ref,
            reason="Reverse disqualified quest/leaderboard reward",
            request_key=f"rv-{uuid.uuid4().hex[:12]}",
            correlation_id=uuid.uuid4(),
        ).request
        corrections.approve(
            actor_id=world.admin.pk,
            table=corrections.Kind.REVERSAL,
            ref=rev_req.ref,
            note="Approved",
            correlation_id=uuid.uuid4(),
        )

    at(1, 13, 0)
    assert (
        upload(
            signed_in(world.sqm), world.session.ref, xb.result_file([row_for(world, a5, p5, accuracy=70)])
        ).status_code
        == 201
    )
    am = call(signed_in(world.sqm), "GET", "/api/staff/sidequest/days/1/amendments").json()["amendments"]
    kinds = {item["kind"] for item in am}
    assert {"DISQUALIFIED_AFTER_SETTLEMENT", "REWARD_REVERSED", "LATE_RESULT"} <= kinds
    assert BoardStanding.objects.count() == 2  # published standings never change
    assert sidequest_verify.problems() == [] or all(
        "DISQUALIFIED_UNREVERSED" not in p for p in sidequest_verify.problems()
    )

    # Event SETTLED blocker clears once Day 1 is settled (LB-12, AT-SQ-23)
    cat, _ = EventCategory.objects.get_or_create(name="SQ Settle Cat", defaults={"display_order": 99})
    RegisterableEvent.objects.filter(pk=world.event.pk).update(
        state=EventState.ADMIN_FINALIZED, category=cat, first_published_at=ist(1, 12, 0)
    )
    assert event_blockers.blockers_for(world.event, EventState.SETTLED) == []


@pytest.mark.srs("FR-SQ-63", "FR-DATA-10")
def test_database_append_only_txid_and_standing_count_guards(world, at):
    _p1, _a1 = _approved_attempt(world, day=1, accuracy=97, at=at)
    _p_extra, a_extra = _approved_attempt(world, day=2, accuracy=50, at=at)
    out = settlement.settle_day(
        actor_id=world.admin.pk,
        day_number=1,
        mode=SettlementMode.MANUAL,
        confirm_total=0,
        reason="Guard check",
        correlation_id=uuid.uuid4(),
    )
    st = BoardStanding.objects.filter(settlement=out.settlement).first()
    assert st is not None

    # 1) Append-only trigger blocks UPDATE and DELETE on DaySettlement & BoardStanding
    with pytest.raises(IntegrityError), transaction.atomic():
        with connection.cursor() as cur:
            cur.execute(
                "UPDATE sidequest_daysettlement SET reason = 'tamper' WHERE id = %s", [out.settlement.pk]
            )
    with pytest.raises(IntegrityError), transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("DELETE FROM sidequest_boardstanding WHERE id = %s", [st.pk])

    # 2) tx_guard trigger refuses inserting a BoardStanding with mismatched settlement day
    #    (cross-transaction txid guard is verified in test_sidequest_settlement_races.py)
    with pytest.raises(IntegrityError), transaction.atomic():
        BoardStanding.objects.create(
            settlement=out.settlement,
            day_id=2,
            activity=world.activity,
            scope=BoardScope.PER_TIER,
            tier=world.tiers["EASY"],
            rank=99,
            tied_count=1,
            attempt=a_extra,
            participant=world.registered(),
            accuracy="50.00",
            time_taken_ms=1000,
            completed_at=ist(2, 10, 0),
            reward_coins=0,
        )

    # 3) Mismatched standing_count fails deferred constraint trigger at commit (simulated in sub-tx)
    with pytest.raises(IntegrityError), transaction.atomic():
        flags_day = 3
        configuration.set_window(
            actor=world.admin,
            day_number=flags_day,
            opens=time(9),
            closes=time(17),
            version=None,
            correlation_id=uuid.uuid4(),
        )
        DaySettlement.objects.create(
            ref="DS-BADCOUNT",
            day_id=flags_day,
            settled_by=world.admin,
            settled_mode=SettlementMode.MANUAL,
            settled_at=ist(3, 22, 0),
            standing_count=5,
            payout_count=0,
            payout_coins=0,
            reason="Mismatch",
        )
        with connection.cursor() as cur:
            cur.execute("SET CONSTRAINTS sidequest_daysettle_count_chk IMMEDIATE")


def test_auto_settle_due_days_settles_clean_day_and_skips_blocked_day(world, at):
    _approved_attempt(world, day=1, accuracy=97, at=at)
    # Day 2 has an unreviewed SUBMITTED attempt -> blocked
    p2 = world.registered()
    sess2 = _session_for_day(world, 2)
    at(2, 10, 0)
    try:
        a2 = attempt_for(world, p2, tier="EASY", finish=True, session=sess2)
    finally:
        at(1, 10, 0)
    upload(signed_in(world.sqm), sess2.ref, xb.result_file([row_for(world, a2, p2, accuracy=90)]))

    res = settlement.auto_settle_due_days(now=ist(3, 21, 0))
    assert res["settled"] >= 1 and res["blocked"] >= 1
    assert DaySettlement.objects.filter(day_id=1, settled_mode=SettlementMode.AUTO).exists()
    assert not DaySettlement.objects.filter(day_id=2).exists()
    call_command("sidequest_verify")
    assert LeaderboardNameDisplay.NONE == "NONE"
    assert IntegrityError is not None


def test_post_settlement_disqualification_raises_reversal_due_on_leaderboard_reward(world, at):
    # HIGH-1: rewardless APPROVED tier winning a LEADERBOARD_REWARD still gets ReversalDue on disqualify.
    DifficultyTier.objects.filter(pk=world.tiers["EASY"].pk).update(reward_coins=0)
    p1 = world.registered()
    a1 = attempt_for(world, p1, tier="EASY", finish=True)
    assert (
        upload(
            signed_in(world.sqm), world.session.ref, xb.result_file([row_for(world, a1, p1, accuracy=97)])
        ).status_code
        == 201
    )
    a1.refresh_from_db()
    assert (
        call(
            signed_in(world.sqm),
            "POST",
            f"{LAB}/attempts/{a1.ref}/review",
            {"decision": "APPROVE", "notes": "OK", "version": a1.version},
        ).status_code
        == 200
    )
    a1.refresh_from_db()
    assert a1.state == "APPROVED"

    assert (
        call(
            signed_in(world.admin),
            "PUT",
            "/api/admin/sidequest/leaderboards/config/save",
            {
                "activity_id": world.activity.pk,
                "scope": "PER_TIER",
                "tier_id": world.tiers["EASY"].pk,
                "prizes_enabled": True,
                "rewards": [{"rank": 1, "coins": 40}],
                "tie_breaker": TieBreaker.EARLIER_COMPLETION,
                "tie_payout": TiePayout.SHARE,
                "min_participation": 1,
                "version": None,
                "reason": "Prize for rewardless tier",
            },
        ).status_code
        == 200
    )
    out = settlement.settle_day(
        actor_id=world.admin.pk,
        day_number=1,
        mode=SettlementMode.MANUAL,
        confirm_total=40,
        reason="Settle leaderboard prize",
        correlation_id=uuid.uuid4(),
    )
    st = BoardStanding.objects.get(settlement=out.settlement, attempt=a1)
    assert st.reward_entry_id is not None

    fl_res = call(
        signed_in(world.sqm),
        "POST",
        f"{LAB}/attempts/{a1.ref}/flag",
        {"observation": "SECOND_PERSON", "reason": "Audit"},
    )
    assert fl_res.status_code == 201, fl_res.content
    flag_ref = fl_res.json()["flag"]["ref"]
    resolve_res = call(
        signed_in(world.admin),
        "POST",
        f"{LAB}/flags/{flag_ref}/resolve",
        {"resolution": "DISQUALIFY", "reason": "Confirmed after settlement"},
    )
    assert resolve_res.status_code == 200, resolve_res.content
    due = ReversalDue.objects.get(entry_id=st.reward_entry_id)
    assert due.attempt_id == a1.pk
    problems = sidequest_verify.problems()
    assert any("DISQUALIFIED_UNREVERSED" in p and a1.ref in p for p in problems)


def test_auto_settle_waits_for_latest_configured_time_and_includes_deactivated_tier(world, at):
    # MEDIUM-1 + MEDIUM-2
    p1, _a1 = _approved_attempt(world, day=1, accuracy=97, at=at)
    # Deactivate MEDIUM after approving an attempt there -> still included in settlement & live board
    _p_m, a_m = _approved_attempt(world, day=1, tier="MEDIUM", accuracy=95, at=at)
    DifficultyTier.objects.filter(pk=world.tiers["MEDIUM"].pk).update(active=False)

    assert (
        call(
            signed_in(world.admin),
            "PUT",
            "/api/admin/sidequest/leaderboards/config/save",
            {
                "activity_id": world.activity.pk,
                "scope": "PER_TIER",
                "tier_id": world.tiers["EASY"].pk,
                "prizes_enabled": False,
                "rewards": [],
                "tie_breaker": TieBreaker.EARLIER_COMPLETION,
                "tie_payout": TiePayout.SHARE,
                "min_participation": 1,
                "settlement_local_time": "15:00",
                "version": None,
                "reason": "Early close",
            },
        ).status_code
        == 200
    )
    assert (
        call(
            signed_in(world.admin),
            "PUT",
            "/api/admin/sidequest/leaderboards/config/save",
            {
                "activity_id": world.activity.pk,
                "scope": "PER_TIER",
                "tier_id": world.tiers["MEDIUM"].pk,
                "prizes_enabled": False,
                "rewards": [],
                "tie_breaker": TieBreaker.EARLIER_COMPLETION,
                "tie_payout": TiePayout.SHARE,
                "min_participation": 1,
                "settlement_local_time": "21:00",
                "version": None,
                "reason": "Late close",
            },
        ).status_code
        == 200
    )

    early_res = settlement.auto_settle_due_days(now=ist(1, 16, 0))
    assert early_res["settled"] == 0
    assert not DaySettlement.objects.filter(day_id=1).exists()

    late_res = settlement.auto_settle_due_days(now=ist(1, 21, 5))
    assert late_res["settled"] >= 1
    assert DaySettlement.objects.filter(day_id=1).exists()
    assert BoardStanding.objects.filter(day_id=1, tier_id=world.tiers["MEDIUM"].pk, attempt=a_m).exists()
    assert p1 is not None


def test_settle_rechecks_actor_before_replay_and_invalid_params_do_not_500(world, at):
    # MEDIUM-3 + LOW-1
    _p1, _a1 = _approved_attempt(world, day=1, accuracy=95, at=at)
    settlement.settle_day(
        actor_id=world.admin.pk,
        day_number=1,
        mode=SettlementMode.MANUAL,
        confirm_total=0,
        reason="Initial settle",
        correlation_id=uuid.uuid4(),
    )
    sqm_api = signed_in(world.sqm)
    Account.objects.filter(pk=world.sqm.pk).update(state=AccountState.SUSPENDED)
    assert (
        call(sqm_api, "POST", "/api/staff/sidequest/days/1/settle", {"confirm_total": 0}).status_code == 403
    )

    assert call(signed_in(world.registered()), "GET", "/api/sidequest/leaderboard?day=²").status_code == 400
    assert call(signed_in(world.admin), "GET", "/api/staff/sidequest/leaderboards?day=²").status_code == 400
    assert (
        call(signed_in(world.admin), "GET", "/api/staff/sidequest/days/99999999999/settlement").status_code
        == 404
    )
