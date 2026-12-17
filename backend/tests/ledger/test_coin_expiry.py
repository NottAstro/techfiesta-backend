"""4.11b: the coin expiry sweep and scoped cohort expiry (FR-TOP-17 to 20c; ED-12, ED-C6; AT-TOP-10, 11, 11b,
11c, 11d, 11e, 11f). Every run is processed by `expiry.advance`, as the beat job does."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.festival.models import PlatformSettings
from apps.ledger import clock, expiry, tasks, verify
from apps.ledger.models import ExpiryRun, HoldExpiryMark, LedgerEntry
from apps.ledger.types import HoldKind
from tests.festival.fest_helpers import client_for, make_account
from tests.ledger.correction_helpers import adjust, admin, call, manager
from tests.ledger.expiry_helpers import (
    apply,
    campus,
    cohort,
    drain,
    expiries_of,
    external,
    past,
    with_campus,
)
from tests.ledger.helpers import (
    cid,
    credit,
    hold,
    make_participant,
    posting,
    seconds_from_now,
    set_coin_expiry,
    state_of,
)

pytestmark = pytest.mark.django_db


def _release(participant, hold_id):
    with posting([participant]) as session:
        return session.release(hold_id=hold_id, correlation_id=cid())


def _settle(participant, hold_id):
    with posting([participant]) as session:
        return session.settle(hold_id=hold_id, correlation_id=cid())


def _bonus(participant, hold_id, amount):
    with posting([participant], engine_system()) as session:
        return session.bonus(hold_id=hold_id, amount=amount, correlation_id=cid())


def engine_system():
    from apps.ledger import engine

    return engine.Actor.system()


def _everyone() -> object:
    """A cohort of every NMIMS participant."""
    return cohort(name="All NMIMS", participant_type="NMIMS")


# --- AT-TOP-11f: one cohort only ------------------------------------------------------------------


@pytest.mark.srs("AT-TOP-11f", "FR-TOP-20", "FR-TOP-26")
def test_AT_TOP_11f_an_expiry_applied_to_one_cohort_expires_only_that_cohorts_coins():
    """Mutation (expected, not yet run): dropping the campus filter in `_scope` expires the other
    campus too."""
    mumbai, pune = campus("Mumbai"), campus("Pune")
    in_cohort = [with_campus(make_participant(), mumbai) for _ in range(2)]
    other_campus = with_campus(make_participant(), pune)
    outside = external()
    for who in (*in_cohort, other_campus, outside):
        credit(who, 100)
    boss = admin()
    row = cohort(boss, name="Mumbai", participant_type="NMIMS", campus_id=mumbai.pk)

    run = apply(boss, row).run
    drain(run)

    for who in in_cohort:
        assert state_of(who)[:2] == (0, 0)
        (entry,) = expiries_of(who)
        assert (entry.amount, entry.linked_entry_id, entry.actor_type) == (100, None, "SYSTEM")
        assert (entry.source_type, entry.source_id) == ("expiry_run", run.ref)
    assert state_of(other_campus)[:2] == (100, 0) and state_of(outside)[:2] == (100, 0)
    assert not expiries_of(other_campus) and not expiries_of(outside)
    run.refresh_from_db()
    assert (run.state, run.affected_count, run.total_expired) == ("DONE", 2, 200)
    assert (run.preview_count, run.preview_total) == (2, 200)
    assert verify.problems(strict_corrections=True) == []


@pytest.mark.srs("FR-TOP-26")
def test_the_expiry_is_one_single_pool_amount_whatever_the_source_of_the_coins():
    a = make_participant()
    credit(a, 60)
    from apps.ledger.types import EntryType

    credit(a, 40, EntryType.QUEST_REWARD)
    run = apply(admin(), _everyone()).run
    drain(run)
    (entry,) = expiries_of(a)
    assert entry.amount == 100 and state_of(a)[0] == 0


# --- ED-12: holds ---------------------------------------------------------------------------------


@pytest.mark.srs("FR-TOP-18", "FR-LDG-10")
def test_the_sweep_expires_balance_minus_active_holds_and_a_later_release_is_expired_with_one_linked_entry():
    a = make_participant()
    credit(a, 100)
    held = hold(a, 30, HoldKind.PREDICTION)
    run = apply(admin(), _everyone()).run
    drain(run)
    assert state_of(a)[:2] == (30, 30)  # only balance minus holds went (FR-LDG-10: never below the hold)
    (sweep,) = expiries_of(a)
    assert sweep.amount == 70

    returned = _release(a, held.id)

    assert state_of(a)[:2] == (0, 0)  # the released coins came due at once
    linked = [e for e in expiries_of(a) if e.linked_entry_id is not None]
    assert len(linked) == 1
    after = linked[0]
    assert (after.amount, after.linked_entry_id, after.actor_type) == (30, returned.id, "SYSTEM")
    assert (after.source_type, after.source_id) == ("after", str(returned.id))
    assert after.idempotency_key == f"EXPIRY:after:{returned.id}:{a.pk}"
    assert verify.problems(strict_corrections=True) == []


@pytest.mark.srs("FR-TOP-18")
def test_a_sweep_that_expires_nothing_still_marks_the_hold_so_its_release_expires():
    a = make_participant()
    credit(a, 50)
    held = hold(a, 50, HoldKind.REDEMPTION)  # everything is held: the sweep has nothing to expire
    run = apply_global_like(a)
    assert not expiries_of(a) and HoldExpiryMark.objects.filter(hold_id=held.id, run=run).exists()
    _release(a, held.id)
    assert state_of(a)[:2] == (0, 0)
    assert verify.problems() == []


def apply_global_like(participant):
    """A cohort run over a participant with nothing available (the dry run counts 0, so run it directly)."""
    row = _everyone()
    run = ExpiryRun.objects.create(
        ref="XR-00000000",
        kind="COHORT",
        cohort=row,
        state="RUNNING",
        reason="test",
        requested_by=admin(),
        request_key="k" * 8,
        request_hash="0" * 64,
        correlation_id=cid(),
    )
    drain(run)
    return run


@pytest.mark.srs("FR-TOP-18")
def test_a_settled_hold_needs_no_linked_expiry_and_verify_agrees():
    a = make_participant()
    credit(a, 100)
    held = hold(a, 30, HoldKind.REDEMPTION)
    drain(apply(admin(), _everyone()).run)
    _settle(a, held.id)  # the 30 coins leave as a redemption debit: nothing remains to expire
    assert state_of(a)[:2] == (0, 0)
    assert [e.linked_entry_id for e in expiries_of(a)] == [None]
    assert verify.problems(strict_corrections=True) == []


@pytest.mark.srs("FR-TOP-18")
def test_a_stake_return_and_its_bonus_are_each_expired_once_up_to_the_available_balance():
    a = make_participant()
    credit(a, 100)
    held = hold(a, 40, HoldKind.PREDICTION)
    drain(apply(admin(), _everyone()).run)
    returned = _release(a, held.id)
    bonus = _bonus(a, held.id, 8)
    linked = {e.linked_entry_id: e.amount for e in expiries_of(a) if e.linked_entry_id}
    assert linked == {returned.id: 40, bonus.id: 8}
    assert state_of(a)[:2] == (0, 0)
    assert verify.problems() == []


@pytest.mark.srs("FR-TOP-18")
def test_a_release_by_the_participant_is_expired_as_system_and_a_hold_placed_after_the_sweep_is_not():
    a = make_participant()
    credit(a, 100)
    old = hold(a, 30, HoldKind.PREDICTION)
    drain(apply(admin(), _everyone()).run)
    credit(a, 50)  # earned after the sweep
    new = hold(a, 20, HoldKind.PREDICTION)  # placed after the sweep: no mark
    assert not HoldExpiryMark.objects.filter(hold_id=new.id).exists()
    _release(a, new.id)
    assert state_of(a)[:2] == (80, 30)  # 30 (swept hold) + 50 (late earning); the new hold's 20 stays
    _release(a, old.id)
    assert state_of(a)[:2] == (50, 0)  # the old hold's 30 expired; the late earning is untouched
    assert verify.problems() == []


@pytest.mark.srs("FR-TOP-20c", "AT-TOP-11d", scope="infrastructure")  # a cohort run: nothing is extended
def test_a_staff_correction_after_a_run_is_not_re_expired_and_the_expiry_entries_stay():
    """AT-TOP-11d: restoring is by compensating credit entries; the EXPIRY entries are never deleted."""
    a = make_participant()
    credit(a, 100)
    boss = admin()
    drain(apply(boss, _everyone()).run)
    (sweep,) = expiries_of(a)
    outcome = adjust(boss, a, kind="MANUAL_CREDIT", amount=100, reason="Restore the expired coins")
    assert outcome.status == 201
    assert state_of(a)[0] == 100
    assert expiry.advance(sweep_run_of(sweep).pk) == (0, True)  # the finished run, run again
    assert tasks.run_coin_expiry() == 0
    assert state_of(a)[0] == 100 and [e.pk for e in expiries_of(a)] == [sweep.pk]
    assert LedgerEntry.objects.filter(pk=sweep.pk, type="EXPIRY").exists()
    assert verify.problems(strict_corrections=True) == []


def sweep_run_of(entry) -> ExpiryRun:
    return ExpiryRun.objects.get(ref=entry.source_id)


@pytest.mark.urls("tests.security.probe_urls")
@pytest.mark.srs("FR-TOP-20c", "AT-TOP-11d")
def test_AT_TOP_11d_an_extension_after_a_sweep_restores_by_credit_and_nothing_is_expired_again():
    """The Admin extends the global timestamp after the scheduled sweep has expired the coins (through the
    real configuration route), restores them with a reasoned compensating credit, and the job runs again."""
    a = make_participant()
    credit(a, 100)
    set_coin_expiry(past())
    assert tasks.run_coin_expiry() == 1 and state_of(a)[0] == 0
    (sweep,) = expiries_of(a)
    run = sweep_run_of(sweep)
    boss = admin()
    client = client_for(boss)
    version = PlatformSettings.objects.get(pk=1).version
    later = seconds_from_now(7200)

    extended = call(
        client,
        "PATCH",
        "/api/admin/config",
        {"version": version, "reason": "Extend after the sweep", "coin_expiry_at": later.isoformat()},
    )

    assert extended.status_code == 200, extended.content
    assert PlatformSettings.objects.get(pk=1).coin_expiry_at == later
    assert AuditLog.objects.filter(reason="Extend after the sweep", actor_id=boss.pk).exists()
    assert state_of(a)[0] == 0  # an extension alone restores nothing
    restored = adjust(boss, a, kind="MANUAL_CREDIT", amount=100, reason="Restore after the extension")
    assert restored.status == 201
    assert tasks.run_coin_expiry() == 0 and expiry.advance(run.pk) == (0, True)
    assert state_of(a)[0] == 100
    assert [(e.pk, e.amount) for e in expiries_of(a)] == [(sweep.pk, sweep.amount)]  # kept, not deleted
    credit_row = LedgerEntry.objects.get(
        participant_id=a.pk, type="MANUAL_CREDIT", reason__startswith="Restore"
    )
    assert credit_row.amount == 100 and ExpiryRun.objects.filter(kind="GLOBAL").count() == 1
    assert verify.problems(strict_corrections=True) == []


@pytest.mark.urls("tests.security.probe_urls")
@pytest.mark.srs("AT-TOP-11a")
def test_AT_TOP_11a_after_the_configured_expiry_a_redemption_and_a_stake_are_both_refused():
    from apps.predictions.models import Stake
    from apps.redemption.models import Redemption
    from tests.predictions.helpers import admin as market_admin
    from tests.predictions.helpers import make_event, new_market
    from tests.redemption.world import http, make_scene, send, start_via_api
    from tests.redemption.world import new_key as fresh_key

    scene = make_scene(price=70, funds=200)
    market = new_market(market_admin(), make_event())
    set_coin_expiry(past())
    client = http(scene.participant)

    redemption = start_via_api(client, scene)
    stake_body = {"outcome": 1, "amount": 30, "basis_version": market.basis_version}
    staked = send(client, "POST", f"/api/predictions/markets/{market.ref}/stake", stake_body, key=fresh_key())

    for response in (redemption, staked):
        assert response.status_code == 409, response.content
        assert response.json()["code"] == "COIN_SPENDING_CLOSED"
    assert not Redemption.objects.exists() and not Stake.objects.exists()
    assert state_of(scene.participant)[:2] == (200, 0)


# --- idempotency ----------------------------------------------------------------------------------


@pytest.mark.srs("FR-TOP-18", "FR-LDG-5")
def test_a_rerun_writes_nothing_twice():
    a, b = make_participant(), make_participant()
    credit(a, 10)
    credit(b, 20)
    run = apply(admin(), _everyone()).run
    drain(run)
    entries = LedgerEntry.objects.filter(type="EXPIRY").count()
    audits = AuditLog.objects.count()
    assert entries == 2
    assert expiry.advance(run.pk) == (0, True)  # an ended run does nothing
    # a finished run cannot be reopened (L-2); a second pass over a participant meets its key
    assert expiry._expire_one(run.pk, a.pk) is False and expiry._expire_one(run.pk, b.pk) is False
    assert LedgerEntry.objects.filter(type="EXPIRY").count() == entries
    run.refresh_from_db()
    assert (run.affected_count, run.total_expired) == (2, 30)
    assert AuditLog.objects.count() == audits


# --- the dry run, apply and their guards ----------------------------------------------------------


def _urls():
    return pytest.mark.urls("tests.security.probe_urls")


@pytest.mark.srs("FR-TOP-20", "FR-TOP-20b")
@_urls()
def test_the_dry_run_reports_count_and_total_and_writes_nothing():
    a, b = make_participant(), make_participant()
    credit(a, 70)
    credit(b, 30)
    hold(b, 10, HoldKind.PREDICTION)
    row = _everyone()
    client = client_for(admin())
    before = (
        ExpiryRun.objects.count(),
        HoldExpiryMark.objects.count(),
        LedgerEntry.objects.count(),
        AuditLog.objects.count(),
        state_of(a),
        state_of(b),
    )

    response = call(client, "GET", f"/api/admin/coins/expiry/cohorts/{row.ref}/dry-run")

    assert response.status_code == 200, response.content
    assert response.json()["dry_run"] == {"count": 2, "total": 90}  # 70 + (30 - 10 held)
    after = (
        ExpiryRun.objects.count(),
        HoldExpiryMark.objects.count(),
        LedgerEntry.objects.count(),
        AuditLog.objects.count(),
        state_of(a),
        state_of(b),
    )
    assert after == before


@pytest.mark.srs("FR-TOP-20", "FR-TOP-20b")
@_urls()
def test_apply_needs_the_dry_run_figures_a_reason_and_a_key_and_is_audited():
    a = make_participant()
    credit(a, 70)
    boss = admin()
    row = cohort(boss, name="NMIMS", participant_type="NMIMS")
    client = client_for(boss)
    url = f"/api/admin/coins/expiry/cohorts/{row.ref}/apply"
    good = {"reason": "Festival over for NMIMS", "confirm_count": 1, "confirm_total": 70}

    assert call(client, "POST", url, good).status_code == 400  # no Idempotency-Key
    assert call(client, "POST", url, {**good, "reason": ""}, key="apply-key-1").status_code == 400
    missing = call(client, "POST", url, {"reason": "x"}, key="apply-key-1")
    assert missing.status_code == 400 and "confirm_count" in missing.json()["errors"]
    stale = call(client, "POST", url, {**good, "confirm_total": 69}, key="apply-key-1")
    assert stale.status_code == 409 and stale.json()["dry_run"] == {"count": 1, "total": 70}
    assert not ExpiryRun.objects.exists() and not expiries_of(a)

    first = call(client, "POST", url, good, key="apply-key-2")
    assert first.status_code == 202, first.content
    run_ref = first.json()["run"]["id"]
    again = call(client, "POST", url, good, key="apply-key-2")
    assert again.status_code == 200 and again.json()["run"]["id"] == run_ref  # idempotent
    other = call(client, "POST", url, {**good, "reason": "A different reason"}, key="apply-key-2")
    assert other.status_code == 409
    assert ExpiryRun.objects.count() == 1

    started = AuditLog.objects.get(action="coins.expiry_run_started")
    assert started.reason == "Festival over for NMIMS" and started.actor_id == boss.pk
    assert started.metadata["dry_run_count"] == 1 and started.metadata["dry_run_total"] == 70
    drain(ExpiryRun.objects.get(ref=run_ref))
    done = AuditLog.objects.get(action="coins.expiry_run_completed")
    assert (done.actor_role, done.metadata["affected_count"], done.metadata["total_expired"]) == (
        "SYSTEM",
        1,
        70,
    )
    listing = call(client, "GET", "/api/admin/coins/expiry/runs").json()
    assert listing["count"] == 1 and listing["results"][0]["state"] == "DONE"
    detail = call(client, "GET", f"/api/admin/coins/expiry/runs/{run_ref}").json()["run"]
    assert (detail["affected_count"], detail["total_expired"], detail["cohort_id"]) == (1, 70, row.ref)


@pytest.mark.srs("FR-TOP-20", "FR-TOP-20b")
def test_nothing_to_expire_is_refused():
    row = _everyone()
    with pytest.raises(ApiError) as refused:
        apply(admin(), row)
    assert refused.value.status == 409


@pytest.mark.srs("FR-TOP-20", "FR-TOP-20b")
@_urls()
def test_a_cohort_is_defined_by_attributes_only_and_creation_is_audited():
    boss = admin()
    client = client_for(boss)
    url = "/api/admin/coins/expiry/cohorts"
    mumbai = campus("Navi Mumbai")
    created = call(client, "POST", url, {"name": "NM", "participant_type": "NMIMS", "campus_id": mumbai.pk})
    assert created.status_code == 201, created.content
    assert created.json()["cohort"]["campus_id"] == mumbai.pk
    audit = AuditLog.objects.get(action="coins.expiry_cohort_created")
    assert audit.actor_id == boss.pk and audit.metadata["campus_id"] == mumbai.pk
    # no list of participants, no unknown field, no empty definition, no campus without NMIMS, no duplicate
    for body in (
        {"name": "L", "participant_type": "NMIMS", "participants": ["TF26-00000001"]},
        {"name": "Empty"},
        {"name": "E", "participant_type": "EXTERNAL", "campus_id": mumbai.pk},
        {"name": "Bad", "participant_type": "STAFF"},
        {"name": "NoCampus", "participant_type": "NMIMS", "campus_id": 999999},
        {"name": "", "participant_type": "NMIMS"},
    ):
        assert call(client, "POST", url, body).status_code == 400, body
    dup = call(client, "POST", url, {"name": "NM", "participant_type": "EXTERNAL"})
    assert dup.status_code == 409
    assert call(client, "GET", url).json()["count"] == 1


# --- Admin only (FR-TOP-20a, AT-TOP-11e) ----------------------------------------------------------


@pytest.mark.srs("FR-TOP-20a", "AT-TOP-11e", scope="infrastructure")
@pytest.mark.parametrize(
    "role",
    [
        Role.COIN_MANAGER,
        Role.SIDEQUEST_MANAGER,
        Role.EVENT_COORDINATOR,
        Role.VOLUNTEER,
        Role.VENDOR,
        Role.PARTICIPANT,
    ],
)
@_urls()
def test_a_non_admin_is_refused_before_any_lookup_and_nothing_is_written(role):
    a = make_participant()
    credit(a, 70)
    row = cohort(admin(), name="Guarded", participant_type="NMIMS")
    client = client_for(make_account(role))
    body = {"reason": "x", "confirm_count": 1, "confirm_total": 70}
    responses = [
        call(client, "GET", "/api/admin/coins/expiry/cohorts"),
        call(client, "POST", "/api/admin/coins/expiry/cohorts", {"name": "N", "participant_type": "NMIMS"}),
        call(client, "GET", f"/api/admin/coins/expiry/cohorts/{row.ref}/dry-run"),
        call(client, "GET", "/api/admin/coins/expiry/cohorts/XC-ZZZZZZZZ/dry-run"),  # unknown: still 403
        call(client, "POST", f"/api/admin/coins/expiry/cohorts/{row.ref}/apply", body, key="role-key-1"),
        call(client, "GET", "/api/admin/coins/expiry/runs"),
        call(client, "GET", "/api/admin/coins/expiry/runs/XR-ZZZZZZZZ"),
    ]
    for response in responses:
        assert response.status_code == 403, response.content
        assert response.json()["code"] == "FORBIDDEN"
    assert not ExpiryRun.objects.exists() and not expiries_of(a)
    assert state_of(a)[0] == 70


@pytest.mark.srs("FR-TOP-20a", "AT-TOP-11e", scope="infrastructure")
@_urls()
def test_anonymous_callers_get_401_and_a_coin_manager_cannot_apply_a_stale_admin_session():
    client = client_for(None)
    assert client.get("/api/admin/coins/expiry/runs").status_code == 401
    boss = admin()
    row = cohort(boss, name="C", participant_type="NMIMS")
    demoted = client_for(boss)
    from apps.accounts.models import Account

    Account.objects.filter(pk=boss.pk).update(role=Role.COIN_MANAGER)  # demoted since sign-in (AUD-30)
    refused = call(demoted, "GET", f"/api/admin/coins/expiry/cohorts/{row.ref}/dry-run")
    assert refused.status_code in (401, 403)


# --- the scheduled sweep (FR-TOP-17, 19, 19b; AT-TOP-10, 11, 11b, 11c) ----------------------------


@pytest.mark.srs("AT-TOP-10", "FR-TOP-18")
def test_AT_TOP_10_the_scheduled_sweep_expires_every_participants_coins_at_the_timestamp():
    a, b = make_participant(), external()
    credit(a, 100)
    credit(b, 50)
    held = hold(a, 20, HoldKind.REDEMPTION)
    set_coin_expiry(past())

    written = tasks.run_coin_expiry()

    assert written == 2
    assert state_of(a)[:2] == (20, 20) and state_of(b)[:2] == (0, 0)
    run = ExpiryRun.objects.get(kind="GLOBAL")
    assert (run.state, run.affected_count, run.total_expired, run.requested_by_id) == ("DONE", 2, 130, None)
    started = AuditLog.objects.get(action="coins.expiry_run_started")
    assert (started.actor_role, started.reason) == ("SYSTEM", expiry.SCHEDULED_REASON)
    assert tasks.run_coin_expiry() == 0  # idempotent: no second run for the same timestamp
    assert ExpiryRun.objects.filter(kind="GLOBAL").count() == 1
    _release(a, held.id)
    assert state_of(a)[:2] == (0, 0)
    assert verify.problems(strict_corrections=True) == []


@pytest.mark.srs("AT-TOP-11b", "FR-TOP-19b")
@pytest.mark.srs("AT-TOP-11", "FR-TOP-19", scope="infrastructure")  # the sweep alone, no redemption
def test_no_sweep_without_a_timestamp_or_before_it_and_the_festival_calendar_has_no_effect():
    a = make_participant()
    credit(a, 100)
    assert PlatformSettings.objects.get(pk=1).coin_expiry_at is None
    assert tasks.run_coin_expiry() == 0 and not ExpiryRun.objects.exists()
    set_coin_expiry(seconds_from_now(3600))
    assert tasks.run_coin_expiry() == 0 and not ExpiryRun.objects.exists()
    assert state_of(a)[0] == 100


@pytest.mark.urls("tests.security.probe_urls")
@pytest.mark.srs("AT-TOP-11", "FR-TOP-19")
@pytest.mark.parametrize("timestamp", ["unset", "ahead"])
def test_AT_TOP_11_a_redemption_after_the_festival_end_date_is_permitted(timestamp):
    """The festival has ended (its end date set through the configuration route) and no expiry timestamp is
    reached: a real redemption starts and is handed over."""
    from apps.redemption.models import Redemption
    from tests.redemption.world import http, make_scene, send, start_via_api
    from tests.redemption.world import new_key as redemption_key

    scene = make_scene(price=70, funds=100)
    today = timezone.localdate()
    changes = {
        "festival_start_date": (today - timezone.timedelta(days=10)).isoformat(),
        "festival_end_date": (today - timezone.timedelta(days=7)).isoformat(),
    }
    if timestamp == "ahead":
        changes["coin_expiry_at"] = seconds_from_now(3600).isoformat()
    version = PlatformSettings.objects.get(pk=1).version
    saved = call(
        client_for(admin()),
        "PATCH",
        "/api/admin/config",
        {"version": version, "reason": "The festival is over", **changes},
    )
    assert saved.status_code == 200, saved.content
    assert PlatformSettings.objects.get(pk=1).festival_end_date < today
    assert tasks.run_coin_expiry() == 0

    started = start_via_api(http(scene.participant), scene)

    assert started.status_code == 201, started.content
    row = Redemption.objects.get(ref=started.json()["redemption"]["ref"])
    done = send(
        http(scene.vendor.account),
        "POST",
        "/api/vendor/redemptions/confirm",
        {"redemption": row.ref, "code": row.code},
        key=redemption_key(),
    )
    assert done.status_code == 200, done.content
    assert state_of(scene.participant)[:2] == (30, 0) and not expiries_of(scene.participant)


@pytest.mark.srs("FR-TOP-17")
def test_the_sweep_begins_at_the_same_instant_as_the_spending_cut_off(monkeypatch):
    """The cut-off refuses at `instant >= coin_expiry_at`; the sweep creates its run at the same
    comparison."""
    moment = timezone.now()
    set_coin_expiry(moment)
    monkeypatch.setattr(clock, "posting_instant", lambda: moment - timezone.timedelta(microseconds=1))
    assert expiry.ensure_global_run() is None
    monkeypatch.setattr(clock, "posting_instant", lambda: moment)
    assert expiry.ensure_global_run() is not None


@pytest.mark.srs("AT-TOP-11c", "FR-TOP-20c")
def test_an_extension_before_the_job_runs_means_no_run_and_one_mid_run_supersedes_it_keeping_entries():
    a, b = make_participant(), make_participant()
    credit(a, 100)
    credit(b, 100)
    set_coin_expiry(past())
    run = expiry.ensure_global_run()
    first, ended = expiry.advance(run.pk, limit=1)  # one participant swept
    assert (first, ended) == (1, False)
    set_coin_expiry(seconds_from_now(7200))  # the Admin extends
    assert expiry.advance(run.pk) == (0, True)
    run.refresh_from_db()
    assert (run.state, run.affected_count, run.total_expired) == ("SUPERSEDED", 1, 100)
    assert state_of(a)[0] == 0 and state_of(b)[0] == 100  # what was written stays; the rest is spared
    assert tasks.run_coin_expiry() == 0  # and no new run while the new timestamp is ahead
    assert LedgerEntry.objects.filter(type="EXPIRY").count() == 1


# --- verify finds a missing linked expiry ---------------------------------------------------------


@pytest.mark.srs("FR-TOP-18")
def test_verify_reports_a_release_from_a_swept_hold_that_has_no_linked_expiry():
    a = make_participant()
    credit(a, 100)
    held = hold(a, 30, HoldKind.PREDICTION)
    returned = _release(a, held.id)  # released BEFORE any sweep: no mark, no expiry
    assert verify.problems() == []
    run = ExpiryRun.objects.create(
        ref="XR-00000001",
        kind="GLOBAL",
        expiry_at=past(),
        state="RUNNING",
        reason="forged",
        correlation_id=cid(),
    )
    HoldExpiryMark.objects.create(hold_id=held.id, run=run)  # a mark written after the hold ended (L-1)
    found = verify.problems()
    assert any("written outside its hold's life" in line for line in found), found
    assert not any(f"entry {returned.id}" in line and "linked expiries" in line for line in found), found


@pytest.mark.srs("FR-TOP-18")
def test_the_engine_refuses_a_participant_posting_the_sweep_entry():
    from apps.ledger import engine
    from apps.ledger.errors import LedgerMisuse

    a = make_participant()
    credit(a, 10)
    with pytest.raises(LedgerMisuse):
        with posting([a], engine.Actor.participant(a.pk)) as session:
            session.expire_available(participant=a.pk, run_ref="XR-AAAAAAAA", correlation_id=cid())


def test_unused_helpers_are_imported_for_the_record():
    assert manager and expiry


# --- review round: H-1, M-1, M-2, L-1, L-2, L-4, L-6 ----------------------------------------------------


def _swept_stake(amount_held=30):
    """A participant with 100 coins and a prediction stake placed before a scheduled sweep that has run."""
    a = make_participant()
    credit(a, 100)
    stake = hold(a, amount_held, HoldKind.PREDICTION)
    set_coin_expiry(past())
    assert tasks.run_coin_expiry() == 1
    assert state_of(a)[:2] == (amount_held, amount_held)
    return a, stake


@pytest.mark.srs("FR-TOP-20c", "AT-TOP-11c")
def test_H1_a_stake_returned_after_the_admin_extends_is_not_expired():
    """ED-C24: marks of a run whose timestamp was extended past no longer expire coins (DONE run, then an
    extension; nobody is debited after an extension)."""
    a, stake = _swept_stake()
    assert ExpiryRun.objects.get(kind="GLOBAL").state == "DONE"
    set_coin_expiry(seconds_from_now(3 * 86400))  # extended past the run's instant
    _release(a, stake.id)  # returned "days later"
    assert state_of(a)[:2] == (30, 0)
    assert not [e for e in expiries_of(a) if e.linked_entry_id]
    assert verify.problems() == []


@pytest.mark.srs("FR-TOP-20c")
def test_H1_a_cleared_timestamp_also_spares_a_returned_stake_and_a_cohort_mark_still_counts():
    a, stake = _swept_stake()
    set_coin_expiry(None)
    _release(a, stake.id)
    assert state_of(a)[:2] == (30, 0)
    b = make_participant()
    credit(b, 100)
    held = hold(b, 30, HoldKind.PREDICTION)
    drain(apply(admin(), _everyone()).run)  # a cohort run: its marks do not depend on the global timestamp
    _release(b, held.id)
    assert state_of(b)[:2] == (0, 0)


@pytest.mark.srs("FR-TOP-20c")
def test_H1_marks_of_a_superseded_run_do_not_expire_a_return():
    a = make_participant()
    credit(a, 100)
    stake = hold(a, 30, HoldKind.PREDICTION)
    set_coin_expiry(past())
    run = expiry.ensure_global_run()
    assert expiry.advance(run.pk, limit=1) == (1, False)
    set_coin_expiry(seconds_from_now(7200))
    assert expiry.advance(run.pk) == (0, True)
    assert ExpiryRun.objects.get(pk=run.pk).state == "SUPERSEDED"
    set_coin_expiry(past())  # even with the old timestamp back in force, a superseded run's mark is void
    _release(a, stake.id)
    assert state_of(a)[:2] == (30, 0)
    assert verify.problems() == []


@pytest.mark.srs("FR-TOP-20c")
def test_M1_an_extension_between_the_batch_and_the_lock_spares_the_participant():
    a = make_participant()
    credit(a, 100)
    set_coin_expiry(past())
    run = expiry.ensure_global_run()
    set_coin_expiry(seconds_from_now(7200))  # the extension lands before the participant's own transaction
    assert expiry._expire_one(run.pk, a.pk) is False
    assert state_of(a)[0] == 100 and not expiries_of(a)


@pytest.mark.srs("FR-TOP-18", "FR-TOP-20c")
def test_M2_reverting_to_a_superseded_timestamp_runs_again():
    a = make_participant()
    credit(a, 100)
    instant = past()
    set_coin_expiry(instant)
    first = expiry.ensure_global_run()
    set_coin_expiry(seconds_from_now(7200))
    assert expiry.advance(first.pk) == (0, True)
    set_coin_expiry(instant)  # set T again
    assert tasks.run_coin_expiry() == 1
    runs = list(ExpiryRun.objects.filter(kind="GLOBAL").order_by("id"))
    assert [r.state for r in runs] == ["SUPERSEDED", "DONE"] and state_of(a)[0] == 0


@pytest.mark.srs("FR-TOP-18")
def test_L1_verify_finds_a_sweep_entry_without_its_hold_marks_and_one_outside_its_cohort():
    from apps.ledger import engine

    mumbai = campus("Mumbai")
    a = with_campus(make_participant(), mumbai)
    outsider = make_participant()
    credit(a, 100)
    credit(outsider, 100)
    hold(a, 30, HoldKind.PREDICTION)
    boss = admin()
    row = cohort(boss, name="Mumbai only", participant_type="NMIMS", campus_id=mumbai.pk)
    run = ExpiryRun.objects.create(
        ref="XR-00000002",
        kind="COHORT",
        cohort=row,
        state="RUNNING",
        reason="forged",
        requested_by=boss,
        request_key="forged-key",
        request_hash="0" * 64,
        correlation_id=cid(),
    )
    for who in (a, outsider):
        with posting([who]) as session:
            session.expire_available(participant=who.pk, run_ref=run.ref, correlation_id=cid())
    found = verify.problems()
    assert any("was active at this expiry but has no mark" in line for line in found), found
    assert any("outside its run's cohort" in line for line in found), found
    assert engine  # imported for the record


@pytest.mark.srs("FR-TOP-18")
def test_L2_a_run_only_moves_its_cursor_forward_and_ends_once():
    from tests.ledger.helpers import sqlstate

    a = make_participant()
    credit(a, 10)
    run = apply(admin(), _everyone()).run
    expiry.advance(run.pk, limit=1)
    run.refresh_from_db()
    assert run.last_participant_id >= a.pk
    restrict = "23001"
    assert sqlstate("UPDATE ledger_expiryrun SET last_participant_id = 0 WHERE id = %s", [run.pk]) == restrict
    assert sqlstate("UPDATE ledger_expiryrun SET reason = 'x' WHERE id = %s", [run.pk]) == restrict
    assert sqlstate("UPDATE ledger_expiryrun SET state = 'RUNNING' WHERE id = %s", [run.pk]) is None
    drain(run)
    assert sqlstate("UPDATE ledger_expiryrun SET state = 'RUNNING' WHERE id = %s", [run.pk]) == restrict
    assert sqlstate("UPDATE ledger_expiryrun SET affected_count = 99 WHERE id = %s", [run.pk]) == restrict


@pytest.mark.srs("FR-TOP-18")
def test_L6_a_bonus_is_expired_when_any_hold_of_its_resolution_was_marked():
    """Rule: marked anywhere among the holds released under the bonus's correlation id means the whole bonus
    is
    expired (min with the available coins); none marked means no expiry, whichever hold anchors the bonus."""
    results = {}
    for name, anchor_marked in (("anchor_unmarked", False), ("anchor_marked", True)):
        a = make_participant()
        credit(a, 200)
        old = hold(a, 20, HoldKind.PREDICTION)
        row = cohort(name=f"bonus-{name}", participant_type="NMIMS")
        drain(apply(admin(), row).run)  # a cohort run marks `old`; spending stays open
        credit(a, 100)  # earned after the sweep
        new = hold(a, 20, HoldKind.PREDICTION)  # placed after the sweep: unmarked
        shared = cid()
        with posting([a]) as session:
            session.release(hold_id=old.id, correlation_id=shared)
        with posting([a]) as session:
            session.release(hold_id=new.id, correlation_id=shared)
        before = state_of(a)[0]
        anchor = old if anchor_marked else new
        with posting([a], engine_system()) as session:
            session.bonus(hold_id=anchor.id, amount=7, correlation_id=shared)
        results[name] = state_of(a)[0] - before
    # the old stake was marked in both worlds, so the bonus is expired whichever hold anchors it
    assert results == {"anchor_unmarked": 0, "anchor_marked": 0}
    assert verify.problems() == []


@pytest.mark.srs("FR-TOP-18")
def test_L6_a_bonus_with_no_marked_hold_is_kept():
    a = make_participant()
    credit(a, 100)
    held = hold(a, 20, HoldKind.PREDICTION)
    _release(a, held.id)
    before = state_of(a)[0]
    _bonus(a, held.id, 9)
    assert state_of(a)[0] == before + 9 and not expiries_of(a)
