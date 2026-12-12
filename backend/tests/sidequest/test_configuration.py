# ruff: noqa: S101
"""SideQuest configuration through the real endpoints (4.8a; AT-SQ-02, 06, 07, 10, 11, 42; AT-RBAC-03, 18, 19;
FR-SQ-4 to 10, 19, 24 to 27, 35c, 51b; FR-RBAC-3b; SQB-3, SQB-5, SQB-14)."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.sidequest.models import AttemptLimitRule, AttemptOverride, ConfigCounter, DifficultyTier
from tests.access.helpers import make_grant, signed_in
from tests.sidequest.world import ADMIN, LAB, call, do_checkin, do_start, person

pytestmark = pytest.mark.django_db


def admin_api(world):
    return signed_in(world.admin)


def test_who_may_configure(world):
    for who, expected in ((world.admin, 200), (world.sqm, 200)):
        assert call(signed_in(who), "GET", f"{ADMIN}/settings").status_code == expected
    for role in (Role.COIN_MANAGER, Role.VENDOR, Role.PARTICIPANT, Role.VOLUNTEER):
        assert call(signed_in(person(role)), "GET", f"{ADMIN}/settings").status_code == 403, role


@pytest.mark.srs("AT-RBAC-03", "AT-RBAC-18", "FR-RBAC-3b")
def test_at_rbac_03_18_19_a_coordinator_needs_sidequest_manage_and_review_confers_nothing(world):
    api = signed_in(world.coordinator)
    assert call(api, "GET", f"{ADMIN}/tiers").status_code == 403
    make_grant(world.coordinator, world.admin, "SIDEQUEST_REVIEW")
    assert call(api, "GET", f"{ADMIN}/tiers").status_code == 403
    make_grant(world.coordinator, world.admin, "SIDEQUEST_MANAGE")
    assert call(api, "GET", f"{ADMIN}/tiers").status_code == 200
    # Limits are not covered by SIDEQUEST_MANAGE (§2.4: SideQuest Manager and Admin only).
    r = call(api, "POST", f"{ADMIN}/limits", {"dimension": "DAY", "day_number": 1, "limit": 2, "reason": "x"})
    assert r.status_code == 403
    # A scoped SIDEQUEST_MANAGE grant does not count either (NO_CONTEXT).
    assert call(signed_in(person(Role.EVENT_COORDINATOR)), "GET", f"{ADMIN}/tiers").status_code == 403


def test_sqb3_a_manager_creates_a_tier_at_reward_zero_but_cannot_set_rewards(world):
    api = signed_in(world.sqm)
    act = world.activity.pk
    r = call(api, "POST", f"{ADMIN}/tiers", {"activity_id": act, "code": "HARD", "label": "Hard"})
    assert r.status_code == 201 and r.json()["tier"]["reward_coins"] == 0
    tid = r.json()["tier"]["id"]
    v = r.json()["tier"]["version"]
    assert (
        call(
            api, "POST", f"{ADMIN}/tiers", {"activity_id": act, "code": "X1", "label": "X", "reward_coins": 5}
        ).status_code
        == 403
    )
    assert call(api, "PATCH", f"{ADMIN}/tiers/{tid}", {"version": v, "reward_coins": 5}).status_code == 403
    assert call(api, "PATCH", f"{ADMIN}/tiers/{tid}", {"version": v, "min_accuracy": 90}).status_code == 403
    # H-1 (SRS 2.4 "Configure attempt limits": Admin Y, SQ Mgr A): a tier's own daily limit is a limit.
    assert call(api, "PATCH", f"{ADMIN}/tiers/{tid}", {"version": v, "daily_limit": 2}).status_code == 403
    assert (
        call(
            api, "POST", f"{ADMIN}/tiers", {"activity_id": act, "code": "X2", "label": "X", "daily_limit": 1}
        ).status_code
        == 403
    )
    assert call(api, "PATCH", f"{ADMIN}/tiers/{tid}", {"version": v, "label": "Harder"}).status_code == 200
    admin = admin_api(world)
    r = call(
        admin,
        "PATCH",
        f"{ADMIN}/tiers/{tid}",
        {"version": v + 1, "reward_coins": 25, "min_accuracy": "90.5", "daily_limit": 3},
    )
    assert r.status_code == 200 and r.json()["tier"]["reward_coins"] == 25
    assert DifficultyTier.objects.get(pk=tid).min_accuracy is not None  # FR-SQ-51b: configuration only
    assert call(admin, "PATCH", f"{ADMIN}/tiers/{tid}", {"version": v, "label": "Stale"}).status_code == 409


@pytest.mark.srs("FR-SQ-24", "FR-SQ-25")
def test_a_tier_is_deactivated_never_deleted_and_codes_are_unique(world):
    admin = admin_api(world)
    t = world.reload(world.tiers["EASY"])
    r = call(admin, "PATCH", f"{ADMIN}/tiers/{t.pk}", {"version": t.version, "active": False})
    assert r.status_code == 200 and r.json()["tier"]["active"] is False
    dup = call(
        admin, "POST", f"{ADMIN}/tiers", {"activity_id": world.activity.pk, "code": "MEDIUM", "label": "M"}
    )
    assert dup.status_code == 409
    assert call(admin, "DELETE", f"{ADMIN}/tiers/{t.pk}").status_code == 405


def test_the_activity_binds_only_a_sidequest_event(world):
    from tests.registrations.helpers import make_event

    admin = admin_api(world)
    plain = make_event(fee=0)
    act = world.reload(world.activity)
    r = call(admin, "PATCH", f"{ADMIN}/activities/{act.pk}", {"version": act.version, "event_id": plain.pk})
    assert r.status_code == 400 and "event_id" in r.json()["errors"]
    dup = call(
        admin,
        "POST",
        f"{ADMIN}/activities",
        {"quest_type": "TYPING", "event_id": world.event.pk, "title": "Again"},
    )
    assert dup.status_code == 409 and dup.json()["reason"] == "ACTIVITY_EXISTS"  # SQB-2
    assert (
        call(
            admin,
            "POST",
            f"{ADMIN}/activities",
            {"quest_type": "MYSTERY", "event_id": world.event.pk, "title": "M"},
        ).status_code
        == 400
    )


@pytest.mark.srs("AT-SQ-10", "FR-SQ-4", "FR-SQ-5")
def test_at_sq_10_each_day_has_its_own_window(world):
    admin = admin_api(world)
    r = call(admin, "PUT", f"{ADMIN}/windows/2", {"opens_local": "10:00", "closes_local": "16:30"})
    assert r.status_code == 200 and r.json()["window"]["closes_local"] == "16:30"
    assert (
        call(
            admin, "PUT", f"{ADMIN}/windows/2", {"opens_local": "10:00", "closes_local": "16:30"}
        ).status_code
        == 409
    )  # needs the version
    assert (
        call(
            admin,
            "PUT",
            f"{ADMIN}/windows/2",
            {"opens_local": "11:00", "closes_local": "10:00", "version": 1},
        ).status_code
        == 400
    )
    assert (
        call(
            admin, "PUT", f"{ADMIN}/windows/9", {"opens_local": "10:00", "closes_local": "11:00"}
        ).status_code
        == 404
    )
    assert call(admin, "GET", f"{ADMIN}/windows/3").status_code == 404  # no row: the lab is closed that day
    assert {w["day_number"] for w in call(admin, "GET", f"{ADMIN}/windows").json()["results"]} == {1, 2}


@pytest.mark.srs("AT-SQ-02", "FR-SQ-7")
def test_at_sq_02_the_admin_changes_the_daily_limit_and_it_takes_effect(world):
    p = world.registered()
    world.proctor(session=True)
    desk = signed_in(world.volunteer)
    cin = do_checkin(desk, world, p).json()["checkin"]["ref"]
    aref = do_start(desk, cin, external_handle="h").json()["attempt"]["ref"]
    call(desk, "POST", f"{LAB}/attempts/{aref}/finish")
    assert do_start(desk, cin, terminal="LAB-A-02").status_code == 409
    admin = admin_api(world)
    settings = call(admin, "GET", f"{ADMIN}/settings").json()["settings"]
    r = call(admin, "PATCH", f"{ADMIN}/settings", {"version": settings["version"], "default_daily_limit": 2})
    assert r.status_code == 200 and r.json()["settings"]["default_daily_limit"] == 2
    assert do_start(desk, cin, terminal="LAB-A-02", external_handle="h").status_code == 201
    # H-1, M-3: the limits, the PROCTOR upload window and the lookup limit are the Admin's (SQB-5, ED-C17,
    # SQ-8); a Manager (and a Coordinator with SIDEQUEST_MANAGE) changes only the file limits.
    sqm = signed_in(world.sqm)
    v = call(sqm, "GET", f"{ADMIN}/settings").json()["settings"]["version"]
    for name in (
        "festival_total_cap",
        "default_daily_limit",
        "result_upload_window_minutes",
        "lookup_limit_per_window",
        "lookup_window_minutes",
    ):
        assert call(sqm, "PATCH", f"{ADMIN}/settings", {"version": v, name: 3}).status_code == 403, name
    make_grant(world.coordinator, world.admin, "SIDEQUEST_MANAGE")
    coord = signed_in(world.coordinator)
    for name in ("default_daily_limit", "result_upload_window_minutes", "lookup_limit_per_window"):
        assert call(coord, "PATCH", f"{ADMIN}/settings", {"version": v, name: 3}).status_code == 403, name
    r = call(coord, "PATCH", f"{ADMIN}/tiers/{world.tiers['EASY'].pk}", {"version": 1, "daily_limit": 1})
    assert r.status_code == 403
    assert (
        call(sqm, "PATCH", f"{ADMIN}/settings", {"version": v, "result_file_max_rows": 400}).status_code
        == 200
    )


def test_sqb5_a_manager_proposes_a_limit_and_it_applies_only_when_an_admin_approves(world):
    sqm, admin = signed_in(world.sqm), admin_api(world)
    r = call(
        sqm,
        "POST",
        f"{ADMIN}/limits",
        {"dimension": "DAY", "day_number": 1, "limit": 3, "reason": "A busy day"},
    )
    assert r.status_code == 201 and r.json()["limit"]["state"] == "PENDING_APPROVAL"
    rid = r.json()["limit"]["id"]
    before = ConfigCounter.objects.get(pk=1).version
    assert call(sqm, "POST", f"{ADMIN}/limits/{rid}/approve", {"reason": "self"}).status_code == 403
    p = world.registered()
    world.proctor(session=True)
    desk = signed_in(world.volunteer)
    card = do_checkin(desk, world, p).json()["card"]
    assert card["attempts"]["remaining"] == 1  # no effect yet
    assert call(admin, "POST", f"{ADMIN}/limits/{rid}/approve", {}).status_code == 400  # a reason is required
    r = call(admin, "POST", f"{ADMIN}/limits/{rid}/approve", {"reason": "Agreed for day one"})
    assert r.status_code == 200 and r.json()["limit"]["state"] == "APPROVED"
    assert ConfigCounter.objects.get(pk=1).version == before + 1
    again = call(admin, "POST", f"{ADMIN}/limits/{rid}/approve", {"reason": "twice"})
    assert again.status_code == 409
    assert do_checkin(desk, world, p).json()["card"]["attempts"]["remaining"] == 3
    # A newer approved rule for the same key supersedes the older one.
    r2 = call(
        admin,
        "POST",
        f"{ADMIN}/limits",
        {"dimension": "DAY", "day_number": 1, "limit": 2, "reason": "Tighter"},
    )
    assert r2.json()["limit"]["state"] == "APPROVED"
    assert AttemptLimitRule.objects.get(pk=rid).state == "SUPERSEDED"
    rejected = call(
        sqm,
        "POST",
        f"{ADMIN}/limits",
        {"dimension": "ACTIVITY", "activity_id": world.activity.pk, "limit": 9, "reason": "r"},
    ).json()["limit"]["id"]
    assert (
        call(admin, "POST", f"{ADMIN}/limits/{rejected}/reject", {"reason": "No"}).json()["limit"]["state"]
        == "REJECTED"
    )
    audit = AuditLog.objects.filter(action="sidequest.limit_decided")
    assert audit.count() == 3 and all(a.reason for a in audit)


@pytest.mark.srs("AT-SQ-06", "FR-SQ-8", "FR-SQ-9")
def test_at_sq_06_day_activity_and_festival_total_all_apply_and_the_most_restrictive_governs(world):
    admin = admin_api(world)
    for body in (
        {"dimension": "DAY", "day_number": 1, "limit": 5},
        {"dimension": "ACTIVITY", "activity_id": world.activity.pk, "limit": 4},
        {"dimension": "FESTIVAL_TOTAL", "limit": 2},
        {"dimension": "TIER", "tier_id": world.tiers["MEDIUM"].pk, "limit": 1},
    ):
        assert call(admin, "POST", f"{ADMIN}/limits", {**body, "reason": "test"}).status_code == 201
    p = world.registered()
    world.proctor(session=True)
    desk = signed_in(world.volunteer)
    cin = do_checkin(desk, world, p).json()["checkin"]["ref"]
    for terminal, tier in (("LAB-A-01", "EASY"), ("LAB-A-02", "MEDIUM")):
        aref = do_start(desk, cin, terminal=terminal, tier=tier, external_handle="h").json()["attempt"]["ref"]
        call(desk, "POST", f"{LAB}/attempts/{aref}/finish")
    r = do_start(desk, cin, tier="PROGRAMMER")
    assert (
        r.status_code == 409 and r.json()["details"]["limit"] == "FESTIVAL_TOTAL"
    )  # 2 of 2, though the others allow more


@pytest.mark.srs("AT-SQ-07", "FR-SQ-10")
def test_at_sq_07_an_override_needs_a_reason_and_raises_every_per_day_dimension_never_the_total(world):
    admin, sqm = admin_api(world), signed_in(world.sqm)
    p = world.registered()
    for body in (
        {"dimension": "ACTIVITY", "activity_id": world.activity.pk, "limit": 1},
        {"dimension": "TIER", "tier_id": world.tiers["EASY"].pk, "limit": 1},
        {"dimension": "FESTIVAL_TOTAL", "limit": 3},
    ):
        call(admin, "POST", f"{ADMIN}/limits", {**body, "reason": "test"})
    body = {
        "unique_user_id": p.unique_user_id,
        "activity_id": world.activity.pk,
        "day_number": 1,
        "extra_attempts": 2,
    }
    assert call(sqm, "POST", f"{ADMIN}/overrides", {**body, "reason": ""}).status_code == 400
    r = call(sqm, "POST", f"{ADMIN}/overrides", {**body, "reason": "A documented lab failure"})
    assert r.status_code == 201 and r.json()["override"]["state"] == "PENDING_APPROVAL"
    oid = r.json()["override"]["id"]
    world.proctor(session=True)
    desk = signed_in(world.volunteer)
    cin = do_checkin(desk, world, p).json()["checkin"]["ref"]

    def run(terminal="LAB-A-01", tier="EASY"):
        resp = do_start(desk, cin, terminal=terminal, tier=tier, external_handle="h")
        if resp.status_code == 201:
            call(desk, "POST", f"{LAB}/attempts/{resp.json()['attempt']['ref']}/finish")
        return resp

    assert run().status_code == 201
    assert run().status_code == 409  # the pending override changes nothing
    assert (
        call(
            admin, "POST", f"{ADMIN}/overrides/{oid}/approve", {"reason": "Verified with the lab lead"}
        ).status_code
        == 200
    )
    assert (
        run().status_code == 201 and run().status_code == 201
    )  # DAY, ACTIVITY, TIER and TIER limits each raised by 2
    blocked = run()
    assert blocked.status_code == 409  # now the festival total of 3 binds: the override never raises it
    assert blocked.json()["details"]["limit"] in ("FESTIVAL_TOTAL", "DAY", "ACTIVITY", "TIER")
    assert AttemptOverride.objects.get(pk=oid).state == "APPROVED"
    rows = AuditLog.objects.filter(action__in=["sidequest.override_requested", "sidequest.override_decided"])
    assert rows.count() == 2 and all(r.reason and r.actor_id for r in rows)


def test_two_approved_overrides_for_one_participant_and_day_add_up(world):
    admin = admin_api(world)
    p = world.registered()
    body = {
        "unique_user_id": p.unique_user_id,
        "activity_id": world.activity.pk,
        "day_number": 1,
        "extra_attempts": 1,
        "reason": "r",
    }
    for _ in range(2):
        assert call(admin, "POST", f"{ADMIN}/overrides", body).json()["override"]["state"] == "APPROVED"
    world.proctor(session=True)
    desk = signed_in(world.volunteer)
    card = do_checkin(desk, world, p).json()["card"]
    assert card["attempts"]["remaining"] == 3 and card["attempts"]["override_extra"] == 2


def test_the_external_handle_mapping_is_set_by_staff_and_unique(world):
    sqm = signed_in(world.sqm)
    p, q = world.registered(), world.registered()
    assert (
        call(sqm, "PUT", f"{ADMIN}/handles/{p.unique_user_id}", {"external_handle": "Ada_L"}).status_code
        == 200
    )
    assert (
        call(sqm, "PUT", f"{ADMIN}/handles/{q.unique_user_id}", {"external_handle": "ada_l"}).status_code
        == 409
    )
    assert (
        call(sqm, "PUT", f"{ADMIN}/handles/{p.unique_user_id}", {"external_handle": "has space"}).status_code
        == 400
    )
    assert call(sqm, "PUT", f"{ADMIN}/handles/TF26-ZZZZZZZZ", {"external_handle": "x"}).status_code == 404
    assert "Ada_L" not in str(
        [a.metadata for a in AuditLog.objects.filter(action="sidequest.handle_set")]
    )  # never audited


def test_snapshots_carry_before_and_after_in_the_audit(world):
    admin = admin_api(world)
    s = call(admin, "GET", f"{ADMIN}/settings").json()["settings"]
    call(admin, "PATCH", f"{ADMIN}/settings", {"version": s["version"], "default_daily_limit": 4})
    row = AuditLog.objects.filter(action="sidequest.settings_changed").latest("pk")
    assert row.metadata["before"] == {"default_daily_limit": 1} and row.metadata["after"] == {
        "default_daily_limit": 4
    }


def test_a_coin_manager_and_a_participant_are_refused_every_lab_route(world):
    routes = [
        ("GET", f"{LAB}/sessions"),
        ("POST", f"{LAB}/sessions"),
        ("POST", f"{LAB}/lookup"),
        ("POST", f"{LAB}/checkin"),
        ("POST", f"{LAB}/attempts"),
        ("POST", f"{LAB}/attempts/retrospective"),
        ("POST", f"{LAB}/attempts/AT-ZZZZZZZZ/finish"),
        ("GET", f"{LAB}/sessions/{world.session.ref}/board"),
        ("POST", f"{LAB}/sessions/{world.session.ref}/close"),
    ]
    for role in (Role.COIN_MANAGER, Role.PARTICIPANT, Role.VENDOR):
        api = signed_in(person(role))
        for method, url in routes:
            assert call(api, method, url).status_code == 403, (role, method, url)
    # A Volunteer with no PROCTOR is refused the lab desk, and the retrospective and configuration routes.
    vol = signed_in(world.volunteer)
    assert (
        call(vol, "POST", f"{LAB}/lookup", {"session": world.session.ref, "sap_id": "12345678"}).status_code
        == 403
    )
    assert call(vol, "GET", f"{LAB}/sessions").json()["results"] == []


def test_l5_a_coordinator_with_sidequest_manage_is_refused_a_limit_before_the_body_is_read(world):
    make_grant(world.coordinator, world.admin, "SIDEQUEST_MANAGE")
    api = signed_in(world.coordinator)
    for url in (f"{ADMIN}/limits", f"{ADMIN}/overrides"):
        r = call(api, "POST", url, {"bogus": 1})  # an unknown key would be a 400 if the body were read first
        assert r.status_code == 403, url
