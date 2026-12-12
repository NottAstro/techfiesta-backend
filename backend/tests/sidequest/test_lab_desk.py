# ruff: noqa: S101
"""The lab desk: lookup, check-in, start, finish, limits, window and privacy (4.8a; AT-SQ-01 to 13, 36, 42;
FR-SQ-2 to 23, 35a, 35c; SQ-5, SQ-8, SQ-9, SQ-11, IC-8)."""

from __future__ import annotations

import pytest
from django.db import connection
from django.utils import timezone

from apps.accounts.models import AccountState, SecurityState
from apps.audit.models import AuditLog
from apps.sidequest.models import Attempt, AttemptState
from tests.access.helpers import signed_in
from tests.sidequest.world import LAB, call, do_checkin, do_start, key, participant, start_body

pytestmark = pytest.mark.django_db


def desk(world, who=None, **grant):
    """A signed-in Volunteer holding PROCTOR for the session (or an Admin / Manager when `who` is given)."""
    if who is None:
        world.proctor(session=True, **grant)
        who = world.volunteer
    return signed_in(who)


def lookup(api, world, who, **extra):
    return call(
        api,
        "POST",
        f"{LAB}/lookup",
        {"session": world.session.ref, "unique_user_id": who.unique_user_id, **extra},
    )


@pytest.mark.srs("AT-SQ-03", "FR-SQ-13", "FR-SQ-14")
def test_at_sq_03_check_in_shows_the_card(world):
    p = world.registered()
    api = desk(world)
    r = do_checkin(api, world, p)
    assert r.status_code == 201
    card = r.json()["card"]
    assert card["name"] == p.full_name and card["unique_user_id"] == p.unique_user_id
    assert card["sap_id"] == p.sap_id
    assert card["registration"]["state"] == "CONFIRMED"
    assert card["attempts"]["used_today"] == 0 and card["attempts"]["remaining"] == 1
    assert [t["code"] for t in card["tiers"]] == ["EASY", "MEDIUM", "PROGRAMMER"]
    assert do_checkin(api, world, p).status_code == 200  # natural-key idempotent


@pytest.mark.srs("FR-SQ-13", "FR-SQ-14", "FR-API-31b")
def test_lookup_by_sap_id_and_card(world):
    p = world.registered()
    r = call(desk(world), "POST", f"{LAB}/lookup", {"session": world.session.ref, "sap_id": p.sap_id})
    assert r.status_code == 200 and r.json()["card"]["unique_user_id"] == p.unique_user_id


@pytest.mark.srs("AT-SQ-04", "FR-SQ-16", "FR-SQ-2")
def test_at_sq_04_unregistered_is_refused_without_a_name(world):
    p = participant()
    api = desk(world)
    for r in (lookup(api, world, p), do_checkin(api, world, p)):
        body = r.json()
        assert (
            r.status_code == 409
            and body["code"] == "ELIGIBILITY_FAILED"
            and body["reason"] == "NOT_REGISTERED"
        )
        assert p.full_name not in r.content.decode() and p.unique_user_id not in r.content.decode()
    # An unknown identifier answers the same, so the desk cannot enumerate accounts (SQ-8).
    ghost = call(api, "POST", f"{LAB}/lookup", {"session": world.session.ref, "sap_id": "99999999"})
    assert ghost.status_code == 409 and ghost.json()["reason"] == "NOT_REGISTERED"
    assert set(ghost.json()) == {"ok", "message", "code", "errors", "reason"}


def test_suspended_participant_is_refused_after_the_registration_check(world):
    p = world.registered(state=AccountState.SUSPENDED)
    r = lookup(desk(world), world, p)
    assert r.status_code == 409 and r.json()["code"] == "ELIGIBILITY_FAILED"
    assert r.json()["reason"] == "ACCOUNT_NOT_ACTIVE"  # M-1: never the code that signs the caller out
    unreg = participant(state=AccountState.SUSPENDED)
    assert lookup(desk(world, world.admin), world, unreg).json()["reason"] == "NOT_REGISTERED"


def test_restricted_security_state_is_not_active(world):
    p = world.registered(security=SecurityState.FORCE_PASSWORD_RESET)
    assert lookup(desk(world), world, p).json()["reason"] == "ACCOUNT_NOT_ACTIVE"


@pytest.mark.srs("FR-SQ-17", "FR-RBAC-10")
def test_every_lookup_and_refusal_is_audited_with_the_key_type_only(world):
    p = world.registered()
    api = desk(world)
    lookup(api, world, p)
    lookup(api, world, participant())
    rows = list(AuditLog.objects.filter(action="sidequest.lookup").order_by("pk"))
    assert [r.metadata["outcome"] for r in rows] == ["FOUND", "REFUSED"]
    for row in rows:
        assert row.metadata["key_type"] == "unique_user_id"
        assert p.unique_user_id not in str(row.metadata) and p.sap_id not in str(row.metadata)
        assert row.metadata["session_ref"] == world.session.ref and row.event_ref == world.event.ref
        assert row.actor_permission == "PROCTOR"


def test_the_qr_path_is_dark_until_4_6b1a(world):
    r = call(desk(world), "POST", f"{LAB}/lookup", {"session": world.session.ref, "qr": "x"})
    assert r.status_code == 400 and "qr" in r.json()["errors"]


def test_lookup_is_rate_limited_fail_closed(world, monkeypatch):
    from apps.sidequest import ratelimit
    from apps.sidequest.models import SideQuestSettings

    SideQuestSettings.objects.filter(pk=1).update(lookup_limit_per_window=2)
    store: dict = {}

    class Cache:
        def get(self, k, d=None):
            return store.get(k, d)

        def add(self, k, v, timeout=None):
            store.setdefault(k, v)

        def incr(self, k):
            store[k] += 1
            return store[k]

        def touch(self, k, t):
            return True

        def decr(self, k):
            store[k] -= 1
            return store[k]

    monkeypatch.setattr(
        ratelimit.LookupLimiter,
        "__init__",
        lambda self, **kw: ratelimit.AttemptLimiter.__init__(self, ratelimit.LAB_LOOKUPS, cache=Cache()),
    )
    p = world.registered()
    api = desk(world)
    assert lookup(api, world, p).status_code == 200
    assert lookup(api, world, p).status_code == 200
    assert lookup(api, world, p).status_code == 429

    def broken(self, *a, **k):
        raise RuntimeError("down")

    Cache.get = broken
    Cache.add = broken
    assert lookup(api, world, p).status_code in (429, 503)


@pytest.mark.srs("AT-SQ-11", "FR-SQ-20", "FR-SQ-26")
def test_at_sq_11_start_records_everything(world):
    p = world.registered()
    api = desk(world)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    r = do_start(api, cin, tier="MEDIUM", external_handle="speedy_1")
    assert r.status_code == 201, r.content
    a = Attempt.objects.get(ref=r.json()["attempt"]["ref"])
    assert (a.participant_id, a.terminal_assigned.code, a.operator_id, a.session_id, a.event_id) == (
        p.pk,
        "LAB-A-01",
        world.volunteer.pk,
        world.session.pk,
        world.event.pk,
    )
    assert a.tier.code == "MEDIUM" and a.attempt_number_for_day == 1 and a.festival_day == 1
    assert a.state == AttemptState.STARTED and a.external_handle == "speedy_1"
    from apps.sidequest.models import ConfigCounter

    assert a.config_version_id == ConfigCounter.objects.get(pk=1).version
    row = AuditLog.objects.get(action="sidequest.attempt_started")
    assert row.terminal_ref == "LAB-A-01" and row.metadata["terminal_code"] == "LAB-A-01"
    assert row.metadata["participant_id"] == p.pk and "speedy_1" not in str(row.metadata)


@pytest.mark.srs("AT-SQ-42", "FR-SQ-35a", "FR-SQ-35c")
def test_handle_mapping_prefills_and_is_case_insensitively_unique(world):
    from apps.sidequest.models import ExternalHandle

    p, q = world.registered(), world.registered()
    api = desk(world)
    r = do_start(api, do_checkin(api, world, p).json()["checkin"]["ref"], external_handle="Alpha")
    assert r.status_code == 201 and ExternalHandle.objects.get(participant=p).handle == "Alpha"
    # q cannot take the same handle in another case.
    cq = do_checkin(api, world, q).json()["checkin"]["ref"]
    clash = do_start(api, cq, terminal="LAB-A-02", external_handle="ALPHA")
    assert clash.status_code == 409 and clash.json()["reason"] == "HANDLE_TAKEN"
    missing = do_start(api, cq, terminal="LAB-A-02")
    assert missing.status_code == 400  # no handle typed and none on file


def test_handle_prefill_from_the_mapping(world):
    from apps.sidequest.models import ExternalHandle

    p = world.registered()
    ExternalHandle.objects.create(participant=p, handle="mapped", set_by=world.admin)
    api = desk(world)
    r = do_start(api, do_checkin(api, world, p).json()["checkin"]["ref"])
    assert r.status_code == 201 and Attempt.objects.get().external_handle == "mapped"


@pytest.mark.srs("AT-SQ-01", "FR-SQ-7", "FR-SQ-11", "FR-SQ-15")
def test_at_sq_01_second_attempt_is_blocked_naming_the_limit(world):
    p = world.registered()
    api = desk(world)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    first = do_start(api, cin, external_handle="h1")
    aref = first.json()["attempt"]["ref"]
    assert call(api, "POST", f"{LAB}/attempts/{aref}/finish").status_code == 200
    r = do_start(api, cin, tier="MEDIUM")
    body = r.json()
    assert (
        r.status_code == 409 and body["code"] == "ATTEMPT_LIMIT_REACHED" and body["details"]["limit"] == "DAY"
    )
    # Check-in is refused too once the limit is reached (FR-SQ-11); both refusals are audited.
    again = do_checkin(api, world, p)
    assert again.status_code == 409 and again.json()["details"]["limit"] == "DAY"
    refused = AuditLog.objects.filter(action="sidequest.checkin_refused")
    assert refused.filter(metadata__stage="start").count() == 1
    assert refused.filter(metadata__stage="checkin").count() == 1


def test_a_new_participant_cannot_check_in_at_the_limit(world):
    import uuid

    from apps.sidequest import configuration
    from apps.sidequest.models import AttemptLimitRule, ProposalState

    configuration.propose_limit(
        actor=world.admin,
        dimension="DAY",
        activity_id=None,
        tier_id=None,
        day_number=1,
        limit=0,
        reason="Closed for the test",
        correlation_id=uuid.uuid4(),
    )
    assert AttemptLimitRule.objects.get().state == ProposalState.APPROVED
    p = world.registered()
    r = do_checkin(desk(world), world, p)
    assert r.status_code == 409 and r.json()["code"] == "ATTEMPT_LIMIT_REACHED"
    assert AuditLog.objects.filter(action="sidequest.checkin_refused", metadata__stage="checkin").count() == 1


@pytest.mark.srs("AT-SQ-13", "FR-SQ-22")
def test_at_sq_13_one_attempt_per_terminal_and_per_participant(world):
    p, q = world.registered(), world.registered()
    from apps.sidequest.models import SideQuestSettings

    SideQuestSettings.objects.filter(pk=1).update(default_daily_limit=3)
    api = desk(world)
    cp = do_checkin(api, world, p).json()["checkin"]["ref"]
    cq = do_checkin(api, world, q).json()["checkin"]["ref"]
    assert do_start(api, cp, external_handle="hp").status_code == 201
    r = do_start(api, cq, external_handle="hq")  # same terminal
    assert r.status_code == 409 and r.json()["reason"] == "TERMINAL_IN_USE"
    r = do_start(api, cp, terminal="LAB-A-02")  # the same participant again
    assert r.status_code == 409 and r.json()["reason"] == "ATTEMPT_IN_PROGRESS"
    assert do_start(api, cq, terminal="LAB-A-02", external_handle="hq").status_code == 201


def test_out_of_service_terminal_refuses_start_and_occupied_one_cannot_be_taken_out(world):
    import uuid

    from apps.sidequest import configuration

    t2 = world.t2
    configuration.update_terminal(
        actor=world.admin,
        terminal_id=t2.pk,
        changes={"status": "OUT_OF_SERVICE"},
        version=t2.version,
        correlation_id=uuid.uuid4(),
    )
    p = world.registered()
    api = desk(world)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    r = do_start(api, cin, terminal="LAB-A-02", external_handle="h")
    assert r.status_code == 409 and r.json()["reason"] == "TERMINAL_OUT_OF_SERVICE"
    assert do_start(api, cin, external_handle="h").status_code == 201
    t1 = world.reload(world.t1)
    admin_api = signed_in(world.admin)
    r = call(
        admin_api,
        "PATCH",
        f"/api/admin/sidequest/terminals/{t1.pk}",
        {"version": t1.version, "status": "OUT_OF_SERVICE"},
    )
    assert r.status_code == 409 and r.json()["reason"] == "TERMINAL_IN_USE"


@pytest.mark.srs("AT-SQ-08", "AT-SQ-09", "FR-SQ-6")
def test_at_sq_08_09_10_window_per_day_and_in_progress_finishes(world, at):
    p = world.registered()
    api = desk(world)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    at(1, 8, 59)
    r = do_start(api, cin, external_handle="h")
    assert r.status_code == 409 and r.json()["code"] == "OUTSIDE_OPERATING_WINDOW"
    at(1, 17, 0)  # the closing instant is outside
    assert do_start(api, cin, external_handle="h").status_code == 409
    at(1, 16, 59)
    aref = do_start(api, cin, external_handle="h").json()["attempt"]["ref"]
    at(1, 18, 30)  # the window closed mid-attempt: it still finishes (AT-SQ-09)
    assert call(api, "POST", f"{LAB}/attempts/{aref}/finish").status_code == 200
    # Day 2 has no window row: closed (SQ-4).
    at(2, 10, 0)
    assert do_start(api, cin, external_handle="h").status_code == 409


@pytest.mark.srs("AT-SQ-36", "FR-SQ-12")
def test_at_sq_36_the_day_is_the_ist_date(world, at):
    from apps.sidequest import clock

    at(1, 23, 50)
    assert clock.festival_day_of(clock.instant()) == 1
    at(2, 0, 10)
    assert clock.festival_day_of(clock.instant()) == 2
    at(3, 23, 59)
    assert clock.festival_day_of(clock.instant()) == 3
    from tests.sidequest.world import ist

    assert clock.festival_day_of(ist(3, 23, 59).replace(day=4)) is None  # not a festival day


def test_lab_start_is_not_gated_on_live_but_refused_once_settled(world):
    from apps.events.models import RegisterableEvent

    assert world.event.state != "LIVE"
    p = world.registered()
    api = desk(world)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    from apps.festival.models import EventCategory

    category = EventCategory.objects.create(name="SideQuest test")
    RegisterableEvent.objects.filter(pk=world.event.pk).update(
        state="SETTLED", category=category, first_published_at=timezone.now()
    )
    r = do_start(api, cin, external_handle="h")
    assert r.status_code == 409 and r.json()["reason"] == "EVENT_SETTLED"
    RegisterableEvent.objects.filter(pk=world.event.pk).update(state="PUBLISHED")
    assert do_start(api, cin, external_handle="h").status_code == 201  # accepted although not LIVE


def test_closed_session_refuses_check_in_and_start(world):
    import uuid

    from apps.sidequest import configuration

    p = world.registered()
    api = desk(world, world.admin)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    configuration.close_session(actor=world.admin, ref=world.session.ref, correlation_id=uuid.uuid4())
    assert do_start(api, cin, external_handle="h").json()["reason"] == "SESSION_CLOSED"
    assert do_checkin(api, world, world.registered()).json()["reason"] == "SESSION_CLOSED"
    assert lookup(api, world, p).json()["reason"] == "SESSION_CLOSED"


def test_session_cannot_close_with_a_started_attempt(world):
    p = world.registered()
    api = desk(world, world.sqm)
    do_start(api, do_checkin(api, world, p).json()["checkin"]["ref"], external_handle="h")
    r = call(api, "POST", f"{LAB}/sessions/{world.session.ref}/close")
    assert r.status_code == 409 and r.json()["reason"] == "ATTEMPTS_IN_PROGRESS"


def test_start_is_idempotent_per_key(world):
    p = world.registered()
    api = desk(world)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    k = key()
    first = do_start(api, cin, idem=k, external_handle="h")
    again = do_start(api, cin, idem=k, external_handle="h")
    assert again.status_code == 201 and again.json()["attempt"]["ref"] == first.json()["attempt"]["ref"]
    assert again.json()["replayed"] is True and Attempt.objects.count() == 1
    other = do_start(api, cin, idem=k, external_handle="h", tier="MEDIUM")
    assert other.status_code == 409
    assert (
        call(api, "POST", f"{LAB}/attempts", start_body(cin, external_handle="h")).status_code == 400
    )  # no key


@pytest.mark.srs("FR-SQ-23")
def test_finish_sets_completed_at_once_and_frees_the_terminal(world, at):
    p = world.registered()
    api = desk(world)
    aref = do_start(api, do_checkin(api, world, p).json()["checkin"]["ref"], external_handle="h").json()[
        "attempt"
    ]["ref"]
    at(1, 10, 30)
    r = call(api, "POST", f"{LAB}/attempts/{aref}/finish")
    assert r.status_code == 200 and r.json()["attempt"]["state"] == "RESULT_PENDING"
    a = Attempt.objects.get(ref=aref)
    from tests.sidequest.world import ist

    assert a.completed_at == ist(1, 10, 30)
    assert call(api, "POST", f"{LAB}/attempts/{aref}/finish").status_code == 409
    board = call(api, "GET", f"{LAB}/sessions/{world.session.ref}/board").json()
    assert all(t["occupied"] is False for t in board["terminals"])
    assert p.full_name not in str(board)


@pytest.mark.srs("FR-SQ-18", "FR-SQ-19")
def test_the_board_shows_in_use_terminals_without_names(world):
    p = world.registered()
    api = desk(world)
    aref = do_start(api, do_checkin(api, world, p).json()["checkin"]["ref"], external_handle="h").json()[
        "attempt"
    ]["ref"]
    board = call(api, "GET", f"{LAB}/sessions/{world.session.ref}/board").json()
    used = [t for t in board["terminals"] if t["occupied"]]
    assert [t["attempt"]["ref"] for t in used] == [aref] and p.full_name not in str(board)


@pytest.mark.srs("AT-SQ-46", "FR-SYS-10", "FR-SYS-11")
def test_retrospective_entry_is_marked_and_review_required(world, at):
    from tests.sidequest.world import ist

    p = world.registered()
    api = signed_in(world.sqm)
    body = {
        "unique_user_id": p.unique_user_id,
        "tier_id": world.tiers["EASY"].pk,
        "terminal": "LAB-A-01",
        "external_handle": "paper1",
        "started_at": ist(1, 9, 30).isoformat(),
        "completed_at": ist(1, 9, 45).isoformat(),
        "reason": "The lab network was down; a paper record was kept.",
    }
    r = call(api, "POST", f"{LAB}/attempts/retrospective", body)
    assert r.status_code == 201, r.content
    a = Attempt.objects.get()
    assert a.is_retrospective and a.state == AttemptState.RESULT_PENDING and a.checkin_id is None
    assert a.completed_at == ist(1, 9, 45) and a.retro_reason.startswith("The lab network")
    row = AuditLog.objects.get(action="sidequest.attempt_retrospective")
    assert row.reason.startswith("The lab network")
    # It counts against the limit (FR-SQ-51c) and needs a reason.
    assert call(api, "POST", f"{LAB}/attempts/retrospective", body).status_code == 409
    assert call(api, "POST", f"{LAB}/attempts/retrospective", {**body, "reason": ""}).status_code == 400
    # A Volunteer holding PROCTOR cannot record one.
    world.proctor(session=True)
    assert call(signed_in(world.volunteer), "POST", f"{LAB}/attempts/retrospective", body).status_code == 403


def test_m2_a_handle_that_differs_from_the_mapping_is_refused_at_the_desk(world):
    from apps.sidequest.models import ExternalHandle

    p, q = world.registered(), world.registered()
    ExternalHandle.objects.create(participant=p, handle="Mapped", set_by=world.admin)
    ExternalHandle.objects.create(participant=q, handle="theirs", set_by=world.admin)
    api = desk(world)
    cp = do_checkin(api, world, p).json()["checkin"]["ref"]
    r = do_start(api, cp, external_handle="THEIRS")  # another participant's handle, in another case
    assert r.status_code == 409 and r.json()["reason"] == "HANDLE_MISMATCH"
    assert do_start(api, cp, external_handle="other").json()["reason"] == "HANDLE_MISMATCH"
    ok = do_start(api, cp, external_handle="mapped")  # the same handle in another case is the mapping
    assert ok.status_code == 201 and Attempt.objects.get().external_handle == "Mapped"
    assert ExternalHandle.objects.get(participant=p).handle == "Mapped"


def test_l2_a_claimed_idempotency_key_is_a_409_not_a_500(world, monkeypatch):
    from apps.idempotency import records

    def clash(**kwargs):
        raise records.KeyConflict

    monkeypatch.setattr(records, "claim", clash)
    p = world.registered()
    api = desk(world)
    r = do_start(api, do_checkin(api, world, p).json()["checkin"]["ref"], external_handle="h")
    assert r.status_code == 409 and "idempotency_key" in r.json()["errors"]
    assert Attempt.objects.count() == 0  # the attempt rolled back with the failed claim


def test_l3_the_day_is_re_derived_after_the_locks(world, at, monkeypatch):
    from apps.sidequest import clock
    from tests.sidequest.world import ist

    p = world.registered()
    api = desk(world)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    moments = iter([ist(1, 23, 59), ist(2, 0, 1)])  # the pre-read, then the instant after the locks
    monkeypatch.setattr(clock, "instant", lambda: next(moments, ist(2, 0, 1)))
    r = do_start(api, cin, external_handle="h")
    assert r.status_code == 409 and r.json()["reason"] == "DAY_CHANGED"
    assert Attempt.objects.count() == 0


def test_l4_a_tier_deactivated_after_the_pre_read_is_refused_under_the_locks(world, monkeypatch):
    from apps.sidequest import locks
    from apps.sidequest.models import DifficultyTier

    p = world.registered()
    api = desk(world)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    original = locks.lock_counter

    def deactivate_then_lock(mode):
        DifficultyTier.objects.filter(code="EASY").update(active=False)  # as a committed configuration change
        return original(mode)

    monkeypatch.setattr(locks, "lock_counter", deactivate_then_lock)
    r = do_start(api, cin, external_handle="h")
    assert r.status_code == 400 and "tier" in r.json()["errors"]
    assert Attempt.objects.count() == 0


def test_l6_a_registration_cancelled_after_the_check_in_refuses_the_start(world):
    from apps.registrations.models import Registration

    p = world.registered()
    api = desk(world)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    # Merge fix: the CONFIRMED -> CANCELLED edge is 4.6d1's; until it lands, this test lifts the guard
    # (rolled back). Pending deferred checks run first, or the ALTER is refused.
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(
            "ALTER TABLE registrations_registration DISABLE TRIGGER registrations_registration_guard"
        )
    Registration.objects.filter(participant=p).update(state="CANCELLED")
    r = do_start(api, cin, external_handle="h")
    assert r.status_code == 409 and r.json()["reason"] == "NOT_REGISTERED"


def test_l7_a_retrospective_session_must_be_of_the_attempts_day_and_the_tier_active(world):
    import uuid

    from apps.sidequest import configuration
    from tests.sidequest.world import ist

    p = world.registered()
    api = signed_in(world.sqm)
    day2, _ = configuration.open_session(
        actor=world.sqm,
        activity_id=world.activity.pk,
        day_number=2,
        label="Day 2",
        correlation_id=uuid.uuid4(),
    )
    body = {
        "unique_user_id": p.unique_user_id,
        "tier_id": world.tiers["EASY"].pk,
        "terminal": "LAB-A-01",
        "external_handle": "paper",
        "started_at": ist(1, 9, 30).isoformat(),
        "completed_at": ist(1, 9, 45).isoformat(),
        "reason": "Paper record",
        "session": day2.ref,
    }
    assert call(api, "POST", f"{LAB}/attempts/retrospective", body).status_code == 400
    DifficultyTier = type(world.tiers["EASY"])
    DifficultyTier.objects.filter(pk=world.tiers["EASY"].pk).update(active=False)
    assert (
        call(api, "POST", f"{LAB}/attempts/retrospective", {**body, "session": world.session.ref}).status_code
        == 400
    )


def test_l8_the_start_takes_its_locks_in_the_one_fixed_order(world, monkeypatch):
    """SQ-L / SQ-12: G0 day, G1 actor with the participant, G8g gate, then the G12 rows (counter, session,
    registration, participant limit, terminal). Mutation caught: any reordering."""
    from apps.events import blockers
    from apps.sidequest import lab
    from apps.sidequest import locks as sq_locks

    seen: list[str] = []

    def spy(owner, name, label):
        original = getattr(owner, name)

        def wrapper(*args, **kwargs):
            seen.append(label)
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, wrapper)

    spy(sq_locks, "day_lock", "G0 day")
    spy(lab, "lock_actor", "G1 accounts")
    spy(blockers, "lock_gate_for_creation", "G8g gate")
    for name in (
        "lock_counter",
        "lock_session",
        "lock_registration",
        "lock_participant_limit",
        "lock_terminal",
    ):
        spy(sq_locks, name, f"G12 {name[5:]}")
    p = world.registered()
    api = desk(world)
    cin = do_checkin(api, world, p).json()["checkin"]["ref"]
    seen.clear()
    assert do_start(api, cin, external_handle="h").status_code == 201
    assert seen == [
        "G0 day",
        "G1 accounts",
        "G8g gate",
        "G12 counter",
        "G12 session",
        "G12 registration",
        "G12 participant_limit",
        "G12 terminal",
    ]


def test_l8_a_volunteer_cannot_open_a_session_and_a_coordinator_is_refused_the_desk(world):
    vol = signed_in(world.volunteer)
    world.proctor(session=True)
    r = call(
        vol, "POST", f"{LAB}/sessions", {"activity_id": world.activity.pk, "day_number": 1, "label": "x"}
    )
    assert r.status_code == 403  # a Proctor operates the lab; opening a session is configuration
    assert call(vol, "POST", f"{LAB}/sessions/{world.session.ref}/close").status_code == 403
    coord = signed_in(world.coordinator)
    for method, url, body in (
        ("POST", f"{LAB}/lookup", {"session": world.session.ref, "sap_id": "12345678"}),
        ("POST", f"{LAB}/checkin", {"session": world.session.ref, "sap_id": "12345678"}),
        ("POST", f"{LAB}/sessions", {"activity_id": 1, "day_number": 1, "label": "x"}),
        ("POST", f"{LAB}/attempts/retrospective", {}),
        ("GET", f"{LAB}/sessions/{world.session.ref}/board", None),
    ):
        assert call(coord, method, url, body).status_code == 403, url
    assert call(coord, "GET", f"{LAB}/sessions").json()["results"] == []
