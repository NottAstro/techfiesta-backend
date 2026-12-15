# ruff: noqa: S101, S608, E501
"""4.8c CP-1 database-layer tests: append-only review tables, ReversalDue one-time outcome, Attempt guard v3,
FirstCompletion uniqueness, ledger sources and TD-42 reverse guard."""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.core.db import privileges
from apps.files import service as files_service
from apps.files.models import FilePurpose
from apps.ledger import engine, sources
from apps.ledger.engine import Actor
from apps.ledger.types import EntryType
from apps.sidequest.models import (
    Attempt,
    AttemptNote,
    FirstCompletion,
    FlagResolution,
    NoteKind,
    ProctorFlag,
    ReversalDue,
    ReviewDecision,
)
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import attempt_for, row_for, upload
from tests.sidequest.world import signed_in

pytestmark = pytest.mark.django_db

APPEND_TABLES = (
    "sidequest_proctorflag",
    "sidequest_flagresolution",
    "sidequest_attemptnote",
    "sidequest_reviewdecision",
    "sidequest_firstcompletion",
)


def sqlstate(sql: str, params=()) -> str:
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", "") or ""
    return ""


def _imported(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    row = row_for(world, attempt, p)
    upload(signed_in(world.sqm), world.session.ref, xb.result_file([row]))
    return p, Attempt.objects.get(pk=attempt.pk)


def test_4_8c_append_only_tables_registered_and_enforced(world, as_runtime_role):
    p, attempt = _imported(world)
    flag = ProctorFlag.objects.create(
        ref="PF-AAAAAAAA",
        attempt=attempt,
        raised_by=world.volunteer,
        observation="PHONE",
        reason="Spotted phone",
        session=world.session,
    )
    res = FlagResolution.objects.create(
        flag=flag,
        kind="DISMISSED",
        decision="DISMISS",
        resolved_by=world.sqm,
        resolved_at=timezone.now(),
        reason="False alarm",
    )
    note = AttemptNote.objects.create(
        attempt=attempt,
        flag=flag,
        author=world.sqm,
        kind=NoteKind.NOTE,
        text="Checked seating",
    )
    dec = ReviewDecision.objects.create(
        attempt=attempt,
        decision="REJECT",
        reviewer=world.sqm,
        decided_at=timezone.now(),
        notes="Rejected",
    )
    fc = FirstCompletion.objects.create(
        participant=p,
        attempt=attempt,
        decided_at=timezone.now(),
        reward_posted=False,
    )
    assert set(APPEND_TABLES) <= set(privileges.APPEND_ONLY_TABLES)
    assert privileges.privilege_problems() == []

    checks = [
        ("sidequest_proctorflag", "reason", "'changed'", flag.pk, "id"),
        ("sidequest_flagresolution", "reason", "'changed'", res.pk, "id"),
        ("sidequest_attemptnote", "text", "'changed'", note.pk, "id"),
        ("sidequest_reviewdecision", "notes", "'changed'", dec.pk, "id"),
        ("sidequest_firstcompletion", "reward_posted", "true", fc.participant_id, "participant_id"),
    ]
    for table, col, val, key, key_col in checks:
        assert sqlstate(f"UPDATE {table} SET {col} = {val} WHERE {key_col} = %s", [key]) == "23001", table
        assert sqlstate(f"DELETE FROM {table} WHERE {key_col} = %s", [key]) == "23001", table
        assert sqlstate(f"TRUNCATE {table}") in ("23001", "55006"), table

    with as_runtime_role():
        for table, col, val, key, key_col in checks:
            assert sqlstate(f"UPDATE {table} SET {col} = {val} WHERE {key_col} = %s", [key]) == "42501"
            assert sqlstate(f"DELETE FROM {table} WHERE {key_col} = %s", [key]) == "42501"


def test_reversal_due_outcome_is_set_once_and_never_deleted(world):
    p, attempt = _imported(world)

    def post():
        with transaction.atomic():
            session = engine.lock(participants=[p.pk], actor=Actor.staff(world.admin.pk, roles={Role.ADMIN}))
            return session.credit(
                participant=p.pk,
                type=EntryType.QUEST_REWARD,
                amount=10,
                source=sources.Source("quest_attempt", attempt.ref),
                correlation_id=uuid.uuid4(),
                reason=f"{attempt.ref}",
            )

    entry = engine.run(post)
    due = ReversalDue.objects.create(
        ref="RD-AAAAAAAA",
        attempt=attempt,
        entry_id=entry.id,
        reason="Disqualified after reward",
    )
    assert sqlstate("DELETE FROM sidequest_reversaldue WHERE id = %s", [due.pk]) == "23001"
    assert sqlstate("UPDATE sidequest_reversaldue SET reason = 'hacked' WHERE id = %s", [due.pk]) == "23001"
    # Partial outcome rejected by CHECK
    assert (
        sqlstate("UPDATE sidequest_reversaldue SET waived_by_id = %s WHERE id = %s", [world.admin.pk, due.pk])
        == "23514"
    )
    # First complete outcome accepted
    assert (
        sqlstate(
            "UPDATE sidequest_reversaldue SET waived_by_id = %s, waived_at = now(), waive_reason = 'ok' WHERE id = %s",
            [world.admin.pk, due.pk],
        )
        == ""
    )
    # Second outcome update refused by trigger
    assert (
        sqlstate(
            "UPDATE sidequest_reversaldue SET waive_reason = 'changed' WHERE id = %s",
            [due.pk],
        )
        == "23001"
    )
    assert sqlstate(
        "UPDATE sidequest_reversaldue SET reversal_request_ref = 'RV-AAAAAAAA', filed_by_id = %s, filed_at = now(), waived_by_id = NULL, waived_at = NULL, waive_reason = '' WHERE id = %s",
        [world.admin.pk, due.pk],
    ) in ("23001", "23514")


def test_attempt_guard_v3_constraints_and_ledger_sources(world):
    p, attempt = _imported(world)
    assert sources.is_registered("quest_attempt")
    assert sources.is_registered("quest_first")
    assert sources.resolve_event("quest_attempt", attempt.ref) == attempt.event_id
    # Reviewer required for APPROVED / REWARDED (ED-15)
    assert sqlstate("UPDATE sidequest_attempt SET state = 'APPROVED' WHERE id = %s", [attempt.pk]) == "23514"
    assert (
        sqlstate(
            "UPDATE sidequest_attempt SET state = 'APPROVED', reviewed_by_id = %s, reviewed_at = now(), version = version + 1 WHERE id = %s",
            [world.sqm.pk, attempt.pk],
        )
        == ""
    )
    # Reviewer fixed once APPROVED
    assert (
        sqlstate(
            "UPDATE sidequest_attempt SET reviewed_by_id = %s WHERE id = %s",
            [world.admin.pk, attempt.pk],
        )
        == "23001"
    )
    # Version cannot go backwards
    assert sqlstate("UPDATE sidequest_attempt SET version = 1 WHERE id = %s", [attempt.pk]) == "23001"
    # Post-decided APPROVED -> DISQUALIFIED allowed
    assert (
        sqlstate(
            "UPDATE sidequest_attempt SET state = 'DISQUALIFIED', version = version + 1 WHERE id = %s",
            [attempt.pk],
        )
        == ""
    )
    # No return from DISQUALIFIED
    assert sqlstate("UPDATE sidequest_attempt SET state = 'APPROVED' WHERE id = %s", [attempt.pk]) == "23001"

    # StoredFile now supports jpg/png/pdf evidence uploads
    import io

    sf = files_service.store(
        FilePurpose.SQ_EVIDENCE,
        io.BytesIO(b"\x89PNG\r\n\x1a\npayload"),
        detected_type="png",
        owner=world.volunteer,
    )
    assert sf.storage_name.endswith(".png")
    files_service.discard(sf.storage_name)
