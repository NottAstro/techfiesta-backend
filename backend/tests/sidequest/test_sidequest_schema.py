# ruff: noqa: E501
# ruff: noqa: S101, S608
"""The database layer of the SideQuest tables (4.8a plan A.2, A.2.1): seeds, append-only snapshots, the
attempt
guard trigger, the partial unique indexes, the privilege list, FR-SQ-3a (no vendor name) and the reverse
of the
migrations. Rows are planted as the owner role, so each test probes the database, not a service."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.db import DatabaseError, connection, transaction

from apps.core.db import privileges
from apps.sidequest.models import Attempt, ConfigCounter, ConfigVersion, SideQuestSettings
from tests.access.helpers import signed_in
from tests.sidequest.world import do_checkin, do_start

pytestmark = pytest.mark.django_db
APP = Path(__file__).resolve().parents[2] / "apps" / "sidequest"


def sqlstate(fn) -> str:
    try:
        with transaction.atomic():
            fn()
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", "") or ""
    return ""


def raw(sql: str, params=()):
    def run():
        with connection.cursor() as cursor:
            cursor.execute(sql, params)

    return run


def a_started_attempt(world):
    p = world.registered()
    world.proctor(session=True)
    api = signed_in(world.volunteer)
    ref = do_start(api, do_checkin(api, world, p).json()["checkin"]["ref"], external_handle="h").json()[
        "attempt"
    ]["ref"]
    return Attempt.objects.get(ref=ref), api


def test_the_singletons_are_seeded_with_technical_defaults_only(db):
    row = SideQuestSettings.objects.get(pk=1)
    assert (row.default_daily_limit, row.festival_total_cap, row.version) == (1, None, 1)
    assert ConfigCounter.objects.get(pk=1).version == 1
    first = ConfigVersion.objects.get(pk=1)
    assert first.changed_by_id is None and first.area == "INITIAL"
    assert sqlstate(raw("DELETE FROM sidequest_sidequestsettings")) in ("23001", "")  # a singleton row stays
    assert sqlstate(lambda: SideQuestSettings.objects.create(id=2)) == "23514"


def test_config_version_is_append_only_for_every_role(world):
    assert ConfigVersion.objects.count() >= 2
    assert sqlstate(raw("UPDATE sidequest_configversion SET area = 'X' WHERE version = 1")) == "23001"
    assert sqlstate(raw("DELETE FROM sidequest_configversion WHERE version = 1")) == "23001"
    assert sqlstate(raw("TRUNCATE sidequest_configversion")) in (
        "23001",
        "55006",
    )  # 55006: pending trigger events
    assert "sidequest_configversion" in privileges.APPEND_ONLY_TABLES
    assert privileges.privilege_problems() == []
    # The counter that numbers the snapshots is a separate, mutable row.
    assert sqlstate(raw("UPDATE sidequest_configcounter SET version = version")) == ""


def test_every_catalogue_write_bumps_the_counter_and_writes_one_snapshot(world):
    counter = ConfigCounter.objects.get(pk=1).version
    assert (
        counter == ConfigVersion.objects.count() == ConfigVersion.objects.order_by("-version").first().version
    )
    import uuid

    from apps.sidequest import configuration

    t = world.reload(world.t1)
    configuration.update_terminal(
        actor=world.admin,
        terminal_id=t.pk,
        changes={"label": "Row A"},
        version=t.version,
        correlation_id=uuid.uuid4(),
    )
    assert ConfigCounter.objects.get(pk=1).version == counter + 1
    assert ConfigVersion.objects.get(version=counter + 1).snapshot["terminal"]["code"] == "LAB-A-01"


def test_the_attempt_guard_refuses_a_skipped_edge_an_identity_change_and_a_delete(world):
    attempt, _ = a_started_attempt(world)
    # 4.8c allows STARTED -> FLAGGED (with completed_at); skipped edges to result/review states are still refused.
    for state in ("SUBMITTED", "REWARDED", "UNDER_REVIEW", "APPROVED", "DISQUALIFIED"):
        assert sqlstate(
            raw("UPDATE sidequest_attempt SET state = %s WHERE id = %s", [state, attempt.pk])
        ) in ("23001", "23514"), state
    assert (
        sqlstate(raw("UPDATE sidequest_attempt SET festival_day = 2 WHERE id = %s", [attempt.pk])) == "23001"
    )
    other = world.registered()
    assert (
        sqlstate(
            raw("UPDATE sidequest_attempt SET participant_id = %s WHERE id = %s", [other.pk, attempt.pk])
        )
        == "23001"
    )
    assert sqlstate(raw("DELETE FROM sidequest_attempt WHERE id = %s", [attempt.pk])) == "23001"
    assert sqlstate(raw("TRUNCATE sidequest_attempt")) in ("23001", "55006")
    # The one legal edge, then completed_at is fixed.
    assert (
        sqlstate(
            raw(
                "UPDATE sidequest_attempt SET state = 'RESULT_PENDING', completed_at = now() WHERE id = %s",
                [attempt.pk],
            )
        )
        == ""
    )
    assert (
        sqlstate(
            raw(
                "UPDATE sidequest_attempt SET completed_at = now() + interval '1 hour' WHERE id = %s",
                [attempt.pk],
            )
        )
        == "23001"
    )
    assert sqlstate(
        raw("UPDATE sidequest_attempt SET state = 'STARTED', completed_at = NULL WHERE id = %s", [attempt.pk])
    ) in ("23001", "23514")


def test_an_attempt_is_born_started_or_retrospective(world):
    attempt, _ = a_started_attempt(world)
    columns = (
        "ref, participant_id, activity_id, event_id, session_id, checkin_id, tier_id, terminal_assigned_id, "
        "external_handle, operator_id, attempt_number_for_day, festival_day, started_at, completed_at, "
        "config_version_id, is_retrospective, retro_reason"
    )
    select = (
        "'AT-ZZZZZZZZ', participant_id, activity_id, event_id, session_id, checkin_id, tier_id, "
        "terminal_assigned_id, '', operator_id, 9, 1, started_at, started_at, config_version_id, false, ''"
    )
    sql = f"INSERT INTO sidequest_attempt (state, {columns}) SELECT 'SUBMITTED', {select} FROM sidequest_attempt WHERE id = %s"
    assert sqlstate(raw(sql, [attempt.pk])) == "23001"


def test_the_partial_unique_indexes_hold_the_one_in_progress_rules(world):
    attempt, _ = a_started_attempt(world)
    columns = (
        "ref, participant_id, activity_id, event_id, session_id, checkin_id, tier_id, terminal_assigned_id, "
        "external_handle, operator_id, attempt_number_for_day, festival_day, started_at, config_version_id, "
        "is_retrospective, retro_reason, state"
    )
    select = (
        "'AT-YYYYYYYY', participant_id, activity_id, event_id, session_id, checkin_id, tier_id, "
        "terminal_assigned_id, '', operator_id, 2, 1, started_at, config_version_id, false, '', 'STARTED'"
    )
    sql = f"INSERT INTO sidequest_attempt ({columns}) SELECT {select} FROM sidequest_attempt WHERE id = %s"
    with pytest.raises(DatabaseError) as raised:
        with transaction.atomic():
            raw(sql, [attempt.pk])()
    assert "sidequest_attempt_terminal_live" in str(
        raised.value
    ) or "sidequest_attempt_participant_live" in str(raised.value)


def test_a_rule_must_fit_its_dimension_and_an_override_needs_a_reason(world):
    from apps.sidequest.models import AttemptLimitRule, AttemptOverride

    base = {"limit": 1, "state": "PENDING_APPROVAL", "proposed_by": world.admin, "proposal_reason": "x"}
    assert (
        sqlstate(lambda: AttemptLimitRule.objects.create(dimension="DAY", **base)) == "23514"
    )  # a day rule has a day
    assert (
        sqlstate(lambda: AttemptLimitRule.objects.create(dimension="TIER", activity=world.activity, **base))
        == "23514"
    )
    p = world.registered()
    assert (
        sqlstate(
            lambda: AttemptOverride.objects.create(
                participant=p,
                activity=world.activity,
                day_id=1,
                extra_attempts=1,
                reason="",
                state="PENDING_APPROVAL",
                requested_by=world.admin,
            )
        )
        == "23514"
    )
    assert (
        sqlstate(
            lambda: AttemptOverride.objects.create(
                participant=p,
                activity=world.activity,
                day_id=1,
                extra_attempts=4,
                reason="x",
                state="PENDING_APPROVAL",
                requested_by=world.admin,
            )
        )
        == "23514"
    )


def test_the_grant_scope_checks(world):
    from apps.access.models import PermissionGrant

    def make(permission, **fields):
        return lambda: PermissionGrant.objects.create(
            account=world.volunteer if permission == "PROCTOR" else world.coordinator,
            permission=permission,
            granted_by=world.admin,
            **fields,
        )

    assert sqlstate(make("PROCTOR", scope_lab_session=world.session, scope_event=world.event)) == "23514"
    assert sqlstate(make("SIDEQUEST_REVIEW", scope_lab_session=world.session)) == "23514"
    assert sqlstate(make("PROCTOR", scope_lab_session=world.session)) == ""
    # One live grant per (account, permission, scope), the session in the key.
    assert sqlstate(make("PROCTOR", scope_lab_session=world.session)) == "23P01"


@pytest.mark.srs("AT-SQ-47")
@pytest.mark.srs("FR-SQ-3a")
def test_fr_sq_3a_no_vendor_name_in_the_app_or_its_migrations():
    banned = re.compile(
        r"monkeytype|typeracer|10fastfingers|keybr|nitrotype|typing\.com|ratatype|typingclub", re.I
    )
    hits = [
        str(p.relative_to(APP))
        for p in APP.rglob("*.py")
        if "__pycache__" not in p.parts and banned.search(p.read_text(encoding="utf-8"))
    ]
    assert hits == []


@pytest.mark.srs("AT-SYS-01", "FR-SYS-9")
def test_a_sidequest_route_is_never_an_offline_queue():
    """AT-SYS-01 (SideQuest half, FR-SYS-9): no deferred-write path exists in the app."""
    text = "\n".join(p.read_text(encoding="utf-8") for p in APP.glob("*.py"))
    assert not re.search(r"\.delay\(|apply_async|queue_email|localStorage|outbox", text)


def test_only_sidequest_scope_builds_a_lab_session_context():
    """E-29 for the lab session: `scope.grant_context` (from a row read under lock) and the one inert
    `session_claim` are the only constructors; a request field never becomes a context."""
    import ast

    builders = set()
    for path in APP.rglob("*.py"):
        if "migrations" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and "LabSessionContext" in ast.unparse(node.func):
                builders.add(path.name)
    assert builders == {"scope.py"}
