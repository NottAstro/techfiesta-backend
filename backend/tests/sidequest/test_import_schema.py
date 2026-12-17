# ruff: noqa: S101, S608, E501
"""The database layer of the 4.8b tables (plan B.2): append-only guards for every role, the composite keys, the
attempt's result columns and the replaced attempt guard. Rows are planted through the real import, then each
test probes the database, not a service."""

from __future__ import annotations

import ast
import io
import os
import re
from pathlib import Path

import pytest
from django.db import DatabaseError, connection, transaction

from apps.core.db import privileges
from apps.files import service as files
from apps.files.models import FilePurpose
from apps.sidequest.models import Attempt, ResultFile, ResultRow
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import attempt_for, row_for, upload
from tests.sidequest.world import signed_in

pytestmark = pytest.mark.django_db
MIGRATIONS = Path(__file__).resolve().parents[2] / "apps" / "sidequest" / "migrations"


def sqlstate(sql: str, params=()) -> str:
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", "") or ""
    return ""


def imported(world, *, clean=True, finish=True):
    p = world.registered()
    attempt = attempt_for(world, p, finish=finish)
    row = row_for(world, attempt, p) if clean else row_for(world, attempt, p, handle="nobody")
    upload(signed_in(world.sqm), world.session.ref, xb.result_file([row]))
    return Attempt.objects.get(pk=attempt.pk), ResultFile.objects.get(), ResultRow.objects.get()


def test_stored_file_is_append_only_except_deleted_at_once(world):
    attempt, rf, row = imported(world)
    sf = rf.stored_file
    assert sqlstate("UPDATE files_storedfile SET ref = 'SF-ZZZZZZZZ' WHERE id = %s", [sf.pk]) == "23001"
    assert sqlstate("UPDATE files_storedfile SET sha256 = %s WHERE id = %s", ["0" * 64, sf.pk]) in (
        "23001",
        "23503",
    )
    assert sqlstate("UPDATE files_storedfile SET storage_name = 'x' WHERE id = %s", [sf.pk]) == "23001"
    assert sqlstate("DELETE FROM files_storedfile WHERE id = %s", [sf.pk]) == "23001"
    assert sqlstate("TRUNCATE files_storedfile") in ("23001", "55006")
    # a raw result file is deleted only by the purge (owner decision 30, privacy.0003)
    assert sqlstate("UPDATE files_storedfile SET deleted_at = now() WHERE id = %s", [sf.pk]) == "23001"
    other = files.store(
        FilePurpose.SQ_EVIDENCE, io.BytesIO(b"%PDF-1.4 synthetic"), detected_type="pdf", owner=world.sqm
    )
    assert sqlstate("UPDATE files_storedfile SET deleted_at = now() WHERE id = %s", [other.pk]) == ""
    assert (
        sqlstate(
            "UPDATE files_storedfile SET deleted_at = now() + interval '1 day' WHERE id = %s", [other.pk]
        )
        == "23001"
    )


def test_result_file_is_append_only_for_every_role(world):
    attempt, rf, row = imported(world)
    assert sqlstate("UPDATE sidequest_resultfile SET row_count = 9 WHERE id = %s", [rf.pk]) == "23001"
    assert sqlstate("DELETE FROM sidequest_resultfile WHERE id = %s", [rf.pk]) == "23001"
    assert sqlstate("TRUNCATE sidequest_resultfile") in ("23001", "55006")
    assert "sidequest_resultfile" in privileges.APPEND_ONLY_TABLES
    assert privileges.privilege_problems() == []


def test_the_copied_hash_must_be_the_stored_files_hash(world):
    attempt, rf, row = imported(world)
    plant = (
        "INSERT INTO files_storedfile (ref, purpose, storage_name, detected_type, size_bytes, sha256, owner_account_id) "
        "VALUES ('SF-ZZZZZZZZ', 'SQ_RESULT', 'SQ_RESULT/' || repeat('a', 32) || '.xlsx', 'xlsx', 5, repeat('a', 64), %s) "
        "RETURNING id"
    )
    with connection.cursor() as cursor:
        cursor.execute(plant, [world.sqm.pk])
        stored_id = cursor.fetchone()[0]
    sql = (
        "INSERT INTO sidequest_resultfile (ref, stored_file_id, sha256, session_id, source_kind, uploaded_by_id, "
        "original_filename_display, row_count, raw_retained) VALUES ('RF-ZZZZZZZZ', %s, %s, %s, 'EXCEL', %s, '', 0, true)"
    )
    assert sqlstate(sql, [stored_id, "b" * 64, rf.session_id, world.sqm.pk]) == "23503"  # the composite key
    assert (
        sqlstate(sql, [stored_id, "a" * 64, rf.session_id, world.sqm.pk]) == ""
    )  # the real hash is accepted
    # the same bytes cannot be filed twice for one session
    assert (
        sqlstate(
            sql.replace("'RF-ZZZZZZZZ'", "'RF-YYYYYYYY'"),
            [rf.stored_file_id, rf.sha256, rf.session_id, world.sqm.pk],
        )
        == "23505"
    )


def test_a_result_row_keeps_its_content_and_is_bound_once(world):
    attempt, rf, row = imported(world, clean=False)
    assert row.outcome == "UNMATCHED"
    assert sqlstate("UPDATE sidequest_resultrow SET accuracy = 1 WHERE id = %s", [row.pk]) == "23001"
    assert sqlstate("UPDATE sidequest_resultrow SET handle = 'x' WHERE id = %s", [row.pk]) == "23001"
    assert sqlstate("UPDATE sidequest_resultrow SET outcome = 'APPLIED' WHERE id = %s", [row.pk]) in (
        "23001",
        "23514",
    )
    assert sqlstate("DELETE FROM sidequest_resultrow WHERE id = %s", [row.pk]) == "23001"
    assert sqlstate("TRUNCATE sidequest_resultrow") in ("23001", "55006")
    # a bind must be complete (CHECK) and is allowed once
    assert sqlstate("UPDATE sidequest_resultrow SET bound_at = now() WHERE id = %s", [row.pk]) == "23514"
    bind = (
        "UPDATE sidequest_resultrow SET attempt_id = %s, bound_by_id = %s, bound_at = now(), bind_reason = 'r', "
        "outcome = 'REVIEW_REQUIRED' WHERE id = %s"
    )
    assert sqlstate(bind, [attempt.pk, world.sqm.pk, row.pk]) == ""


def test_a_bound_row_cannot_be_bound_again(world):
    from tests.sidequest.world import call

    attempt, rf, row = imported(world, clean=False)
    r = call(
        signed_in(world.sqm),
        "POST",
        f"/api/staff/sidequest/results/rows/{row.pk}/bind",
        {"attempt": attempt.ref, "reason": "r"},
    )
    assert r.status_code == 200
    assert sqlstate("UPDATE sidequest_resultrow SET bind_reason = 'again' WHERE id = %s", [row.pk]) == "23001"
    assert sqlstate("UPDATE sidequest_resultrow SET attempt_id = NULL WHERE id = %s", [row.pk]) in (
        "23001",
        "23514",
    )


def test_the_attempt_keeps_its_first_result_and_the_edges_need_a_result(world):
    attempt, rf, row = imported(world)
    assert attempt.state == "SUBMITTED"
    for column, value in (
        ("accuracy", "1"),
        ("time_taken_ms", "5"),
        ("score", "5"),
        ("terminal_reported", "'X'"),
        ("submitted_at", "now()"),
    ):
        assert (
            sqlstate(f"UPDATE sidequest_attempt SET {column} = {value} WHERE id = %s", [attempt.pk])
            == "23001"
        ), column
    assert sqlstate(
        "UPDATE sidequest_attempt SET result_row_id = NULL, result_file_id = NULL WHERE id = %s", [attempt.pk]
    ) in ("23001", "23514")
    # 4.8c: APPROVED requires a reviewer (`23514`), backwards edges (`STARTED`, `RESULT_PENDING`) are `23001`.
    assert sqlstate("UPDATE sidequest_attempt SET state = 'APPROVED' WHERE id = %s", [attempt.pk]) == "23514"
    assert sqlstate("UPDATE sidequest_attempt SET state = 'STARTED' WHERE id = %s", [attempt.pk]) == "23001"
    assert (
        sqlstate("UPDATE sidequest_attempt SET external_handle = 'x' WHERE id = %s", [attempt.pk]) == "23001"
    )  # 4.8a still holds


def test_a_result_moves_the_attempt_out_of_started_and_result_pending_and_fills_the_shape(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    assert (
        sqlstate("UPDATE sidequest_attempt SET state = 'SUBMITTED' WHERE id = %s", [attempt.pk]) == "23001"
    )  # no result
    assert (
        sqlstate("UPDATE sidequest_attempt SET accuracy = 50 WHERE id = %s", [attempt.pk]) == "23514"
    )  # half a result
    assert sqlstate("UPDATE sidequest_attempt SET accuracy = 101 WHERE id = %s", [attempt.pk]) == "23514"
    assert sqlstate("UPDATE sidequest_attempt SET time_taken_ms = 0 WHERE id = %s", [attempt.pk]) == "23514"
    insert = (
        "INSERT INTO sidequest_attempt (state, ref, participant_id, activity_id, event_id, session_id, checkin_id, tier_id, "
        "terminal_assigned_id, external_handle, operator_id, attempt_number_for_day, festival_day, started_at, config_version_id, "
        "is_retrospective, retro_reason, result_row_id, result_file_id, accuracy, time_taken_ms, submitted_at) "
        "SELECT 'STARTED', 'AT-ZZZZZZZZ', participant_id, activity_id, event_id, session_id, checkin_id, tier_id, "
        "terminal_assigned_id, '', operator_id, 9, 1, started_at, config_version_id, false, '', 1, 1, 50, 5, now() "
        "FROM sidequest_attempt WHERE id = %s"
    )
    assert sqlstate(insert, [attempt.pk]) == "23001"  # an attempt is created without a result


def test_the_attempt_row_must_belong_to_its_file(world):
    p, q = world.registered(), world.registered()
    a1 = attempt_for(world, p, finish=True)
    a2 = attempt_for(world, q, finish=True)
    up = upload(signed_in(world.sqm), world.session.ref, xb.result_file([row_for(world, a1, p, handle="x1")]))
    up2 = upload(
        signed_in(world.sqm),
        world.session.ref,
        xb.result_file([row_for(world, a2, q, handle="x2"), row_for(world, a2, q, handle="x3")]),
    )
    assert up.status_code == 201 and up2.status_code == 201
    row = ResultRow.objects.filter(result_file__ref=up.json()["result_file"]["ref"]).get()
    other_file = ResultFile.objects.exclude(ref=up.json()["result_file"]["ref"]).get()
    sql = (
        "UPDATE sidequest_attempt SET state = 'SUBMITTED', completed_at = completed_at, result_row_id = %s, result_file_id = %s, "
        "accuracy = 50, time_taken_ms = 5, submitted_at = now() WHERE id = %s"
    )
    assert sqlstate(sql, [row.pk, other_file.pk, a2.pk]) == "23503"  # the composite key


def test_the_two_migrations_end_with_their_reverse_guard():
    """TD-42: the reverse guard is the LAST operation, so it runs first on the way back."""
    for path in (
        MIGRATIONS / "0002_import.py",
        MIGRATIONS / "0003_review.py",
        MIGRATIONS.parents[1] / "files" / "migrations" / "0001_initial.py",
    ):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        ops = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "operations"
        ).value.elts
        last = ast.unparse(ops[-1])
        assert "RunPython" in last and "noop" in last and "refuse_reverse_while_rows_exist" in last, path.name


def test_every_trigger_function_pins_its_search_path():
    for path in (
        MIGRATIONS / "0002_import.py",
        MIGRATIONS / "0003_review.py",
        MIGRATIONS.parents[1] / "files" / "migrations" / "0001_initial.py",
    ):
        text = path.read_text(encoding="utf-8")
        functions = len(re.findall(r"CREATE (?:OR REPLACE )?FUNCTION", text))
        assert functions >= 1
        assert text.count("SET search_path = pg_catalog, public, pg_temp") >= functions, path.name


def test_sidequest_verify_re_hashes_the_stored_files_and_checks_the_links(world, private_media):
    from apps.sidequest import verify

    attempt, rf, row = imported(world)
    assert verify.problems() == []
    path = os.path.join(private_media, rf.stored_file.storage_name)
    with open(path, "ab") as fh:
        fh.write(b"x")
    assert any("does not match its size and hash" in p and rf.ref in p for p in verify.problems())
    os.remove(path)
    assert any("cannot be read" in p for p in verify.problems())


def test_the_close_out_integrity_check_reads_no_stored_file(world, private_media, monkeypatch):
    """M-4: I-1 runs inside every dry run, close and drift view, so it keeps to database checks."""
    from apps.files import service as files
    from apps.reconciliation import checks
    from apps.sidequest import verify

    _, rf, _ = imported(world)
    with open(os.path.join(private_media, rf.stored_file.storage_name), "ab") as fh:
        fh.write(b"x")
    real, read = files.hash_stored, []
    monkeypatch.setattr(files, "hash_stored", lambda stored: read.append(stored.pk) or real(stored))
    assert checks.evaluate("I-1").detail["sidequest"] == "PASS" and read == []
    assert any("does not match its size and hash" in p for p in verify.problems())  # the command still does
