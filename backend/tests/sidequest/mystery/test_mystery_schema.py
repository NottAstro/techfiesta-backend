# ruff: noqa: S101, S608, E501
"""Database schema, triggers, composite FK, append-only snapshots, and migration round-trip tests
for slice 4.8e Mystery Quest (`0005_mystery` + `files.0002`).
"""

from __future__ import annotations

import hashlib

import pytest
from django.db import connection

from apps.core.db import privileges
from apps.sidequest.models import (
    Attempt,
    AttemptState,
    ConfigCounter,
    MysteryQuestConfig,
    MysteryQuestConfigVersion,
)
from tests.access.helpers import signed_in
from tests.sidequest.test_sidequest_schema import raw, sqlstate
from tests.sidequest.world import call

pytestmark = pytest.mark.django_db


def test_mystery_schema_constraints_and_append_only_versions(world):
    api = signed_in(world.admin)
    lvl_id = call(
        api,
        "POST",
        "/api/admin/sidequest/mystery/levels",
        {"event_id": world.event.pk, "code": "ML1", "label": "ML1", "reward_coins": 30},
    ).json()["level"]["id"]
    cfg_ref = call(
        api,
        "POST",
        "/api/admin/sidequest/mystery",
        {
            "festival_day": 1,
            "title": "Schema Clue",
            "description": "Schema check",
            "level_id": lvl_id,
            "opens_local": "09:00",
            "closes_local": "17:00",
            "activity_kind": "CLUE",
            "expected_answer": "secret",
            "coin_reward": 30,
            "attempt_limit": 2,
        },
    ).json()["config"]["ref"]
    cfg = MysteryQuestConfig.objects.get(ref=cfg_ref)
    assert not MysteryQuestConfigVersion.objects.filter(config=cfg).exists()  # snapshot at approval (MQ-03)
    for step in ("submit", "approve"):
        assert (
            call(api, "POST", f"/api/admin/sidequest/mystery/{cfg_ref}/{step}", {"version": 1}).status_code
            == 200
        )
    ver = MysteryQuestConfigVersion.objects.get(config=cfg, version=1)

    # Append-only trigger on MysteryQuestConfigVersion (TB-49)
    assert (
        sqlstate(raw("UPDATE sidequest_mysteryquestconfigversion SET version = 9 WHERE id = %s", [ver.pk]))
        == "23001"
    )
    assert sqlstate(raw("DELETE FROM sidequest_mysteryquestconfigversion WHERE id = %s", [ver.pk])) == "23001"
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # TRUNCATE refuses while deferred checks are queued
    assert sqlstate(raw("TRUNCATE TABLE sidequest_mysteryquestconfigversion CASCADE")) == "23001"
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")

    # Runtime role cannot mutate MysteryQuestConfigVersion
    assert "sidequest_mysteryquestconfigversion" in privileges.APPEND_ONLY_TABLES
    assert privileges.privilege_problems() == []  # the runtime role holds no UPDATE, DELETE or TRUNCATE

    # Composite FK: an Attempt cannot pair (version_of_cfg_A, cfg_B)
    cfg2_ref = call(
        api,
        "POST",
        "/api/admin/sidequest/mystery",
        {
            "festival_day": 2,
            "title": "Other",
            "description": "Other",
            "level_id": lvl_id,
            "opens_local": "09:00",
            "closes_local": "17:00",
            "activity_kind": "PHYSICAL",
            "coin_reward": 20,
        },
    ).json()["config"]["ref"]
    cfg2 = MysteryQuestConfig.objects.get(ref=cfg2_ref)
    p = world.registered()
    bad_insert = sqlstate(
        lambda: Attempt.objects.create(
            ref="AT-BAD99999",
            participant=p,
            activity=cfg.activity,
            event=world.event,
            tier_id=lvl_id,
            operator=p,
            attempt_number_for_day=1,
            festival_day=1,
            state=AttemptState.RESULT_PENDING,
            started_at=cfg.created_at,
            completed_at=cfg.created_at,
            config_version_id=ConfigCounter.objects.get(pk=1).version,
            mystery_config=cfg2,
            mystery_config_version=ver,  # belongs to cfg, not cfg2!
            activity_kind="PHYSICAL",
            verification_method="STAFF_VERIFIED",
        )
    )
    assert bad_insert == "23503"  # FK violation from sidequest_attempt_mqv_fk

    # Non-Mystery Attempt cannot have null terminal_assigned (sidequest_attempt_mystery_shape)
    bad_typing = sqlstate(
        lambda: Attempt.objects.create(
            ref="AT-BAD88888",
            participant=p,
            activity=world.activity,
            event=world.event,
            tier=world.tiers["EASY"],
            operator=world.volunteer,
            attempt_number_for_day=1,
            festival_day=1,
            state=AttemptState.STARTED,
            started_at=cfg.created_at,
            config_version_id=ConfigCounter.objects.get(pk=1).version,
            is_retrospective=False,
        )
    )
    assert bad_typing == "23514"  # CheckViolation

    # ATTEMPT_GUARD_V4 freezes Mystery identity columns after insert
    good = Attempt.objects.create(
        ref="AT-GOOD1111",
        participant=p,
        activity=cfg.activity,
        event=world.event,
        tier_id=lvl_id,
        operator=p,
        attempt_number_for_day=1,
        festival_day=1,
        state=AttemptState.RESULT_PENDING,
        started_at=cfg.created_at,
        completed_at=cfg.created_at,
        config_version_id=ConfigCounter.objects.get(pk=1).version,
        mystery_config=cfg,
        mystery_config_version=ver,
        activity_kind="CLUE",
        verification_method="IN_SYSTEM",
        answer_submitted=hashlib.sha256(b"guess").hexdigest(),
    )
    assert (
        sqlstate(
            raw(
                "UPDATE sidequest_attempt SET activity_kind = 'PHOTO' WHERE id = %s",
                [good.pk],
            )
        )
        == "23001"
    )
    assert (
        sqlstate(
            raw(
                "UPDATE sidequest_attempt SET answer_submitted = 'tampered' WHERE id = %s",
                [good.pk],
            )
        )
        == "23001"
    )
    # Invalid edge RESULT_PENDING -> DISQUALIFIED refused
    assert (
        sqlstate(
            raw(
                "UPDATE sidequest_attempt SET state = 'DISQUALIFIED' WHERE id = %s",
                [good.pk],
            )
        )
        == "23001"
    )


def test_reverse_migration_refuses_when_mystery_data_exists_td42(world):
    import importlib

    mig = importlib.import_module("apps.sidequest.migrations.0005_mystery")
    api = signed_in(world.admin)
    lvl_id = call(
        api,
        "POST",
        "/api/admin/sidequest/mystery/levels",
        {"event_id": world.event.pk, "code": "MRV1", "label": "Rev", "reward_coins": 10},
    ).json()["level"]["id"]
    call(
        api,
        "POST",
        "/api/admin/sidequest/mystery",
        {
            "festival_day": 1,
            "title": "Hold",
            "description": "TD-42 hold",
            "level_id": lvl_id,
            "opens_local": "09:00",
            "closes_local": "17:00",
            "activity_kind": "MANUAL",
            "coin_reward": 10,
        },
    )
    with pytest.raises(RuntimeError, match="Refusing to unapply sidequest.0005"):
        mig.refuse_reverse_while_rows_exist(None, connection.schema_editor())
