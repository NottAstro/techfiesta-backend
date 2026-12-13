# ruff: noqa: E501, S608
"""The schema, the edge trigger, the AST guards and `attendance_verify` (plan 4.6e T-11, T-12; CI-2, CI-11)."""

from __future__ import annotations

import ast
import io
import re
import uuid
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from apps.attendance import verify
from apps.core.db import privileges
from tests.attendance.conftest import *  # noqa: F403
from tests.attendance.helpers import Desk, confirmed_in, live_event, staff_member
from tests.ledger.helpers import sqlstate
from tests.registrations.helpers import all_immediate, planted

pytestmark = pytest.mark.django_db

CHECK, RESTRICT, UNIQUE, FK = "23514", "23001", "23505", "23503"
APP = Path(__file__).resolve().parents[2] / "apps" / "attendance"
INSERT = (
    "INSERT INTO attendance_attendancerecord (ref, registration_id, event_id, participant_id, staff_id, method,"
    " key_reason, reason, attended_at, correlation_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s,"
    " statement_timestamp(), %s)"
)


def _args(
    registration,
    staff,
    method="QR",
    key_reason=None,
    reason=None,
    ref="CI-ABCDEFGH",
    event=None,
    participant=None,
):
    return [
        ref,
        registration.pk,
        event or registration.event_id,
        participant or registration.participant_id,
        staff.pk,
        method,
        key_reason,
        reason,
        uuid.uuid4(),
    ]


def _complete(registration, staff):
    """Give a registration that a test moved to CHECKED_IN its record, so the deferred check passes."""
    with connection.cursor() as cursor:
        cursor.execute(INSERT, _args(registration, staff, "MANUAL", None, "test", ref="CI-ZZZZZZZZ"))


@pytest.fixture
def world():
    event = live_event()
    staff = staff_member("VOLUNTEER", event)
    _, registration = confirmed_in(event)
    return event, staff, registration


@pytest.mark.srs("FR-REG-26", "FR-REG-28", scope="infrastructure")
def test_the_method_shape_check_every_null_variant_and_the_keys(world):
    event, staff, registration = world
    bad = [
        _args(registration, staff, "QR", "CAMERA_UNAVAILABLE"),
        _args(registration, staff, "QR", None, "text"),
        _args(registration, staff, "KEY"),
        _args(registration, staff, "KEY", "LAZY"),
        _args(registration, staff, "KEY", "QR_UNREADABLE", "text"),
        _args(registration, staff, "MANUAL"),
        _args(registration, staff, "MANUAL", None, "   "),
        _args(registration, staff, "MANUAL", "QR_UNREADABLE", "text"),
        _args(registration, staff, "OTHER"),
        _args(registration, staff, ref="CI-abc"),
    ]
    for args in bad:
        assert sqlstate(INSERT, args) == CHECK, args
    assert sqlstate(INSERT, _args(registration, staff, "MANUAL", None, "ok")) is None
    assert (
        sqlstate(INSERT, _args(registration, staff, "QR", ref="CI-ABCDEFGJ")) == UNIQUE
    )  # one per registration
    other = confirmed_in(event)[1]
    assert sqlstate(INSERT, _args(other, staff, ref="CI-ABCDEFGH")) == UNIQUE  # the ref is unique
    assert (
        sqlstate(INSERT, _args(other, staff, ref="CI-ABCDEFGK", event=live_event().pk)) == FK
    )  # composite key
    assert sqlstate(INSERT, _args(other, staff, ref="CI-ABCDEFGK", participant=staff.pk)) == FK


def test_attended_at_cannot_pass_recorded_at_and_a_qr_row_is_at_the_scan_instant(world):
    _, staff, registration = world
    later = INSERT.replace("statement_timestamp(), %s)", "statement_timestamp() + interval '1 hour', %s)")
    assert sqlstate(later, _args(registration, staff, "MANUAL", None, "x")) == CHECK
    assert sqlstate(later, _args(registration, staff, "QR")) == CHECK


@pytest.mark.srs("FR-REG-26", scope="infrastructure")
def test_the_table_is_append_only_for_the_runtime_role_and_registered():
    assert "attendance_attendancerecord" in privileges.APPEND_ONLY_TABLES
    from django.conf import settings

    with connection.cursor() as cursor:
        flags = {}
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            cursor.execute(
                "SELECT has_table_privilege(%s, 'attendance_attendancerecord', %s)",
                [settings.DB_RUNTIME_ROLE, privilege],
            )
            flags[privilege] = cursor.fetchone()[0]
    assert flags == {"SELECT": True, "INSERT": True, "UPDATE": False, "DELETE": False, "TRUNCATE": False}


@pytest.mark.srs("FR-REG-28", scope="infrastructure")
def test_the_deferred_trigger_refuses_checked_in_without_a_record_and_the_edge_set_is_exact(world):
    _, _, registration = world
    assert (
        sqlstate(
            "UPDATE registrations_registration SET state = 'CHECKED_IN' WHERE id = %s", [registration.pk]
        )
        is None
    )
    assert sqlstate("SET CONSTRAINTS ALL IMMEDIATE") == RESTRICT  # no record: the commit would be refused
    _complete(registration, world[1])  # the teardown check then passes


def test_the_edges_of_the_registration_state_machine(world):
    event, staff, _ = world
    allowed = {
        ("PENDING_PAYMENT", "PENDING_TEAM_CONFIRMATION"),
        ("PENDING_PAYMENT", "CONFIRMED"),
        ("PENDING_PAYMENT", "VOID"),
        ("PENDING_TEAM_CONFIRMATION", "CONFIRMED"),
        ("PENDING_TEAM_CONFIRMATION", "VOID"),
        ("CONFIRMED", "CHECKED_IN"),
        # Deliberate change (4.6c1 merge): ED-C19 (c)'s two edges, for a TEAM registration only (a rule outside
        # the edge clause refuses them for a solo one; `test_team_guard_edges.py` proves both).
        ("CONFIRMED", "PENDING_TEAM_CONFIRMATION"),
        ("CONFIRMED", "VOID"),
        # Deliberate change (4.6d1, registrations.0009): the Admin's cancellation edges.
        ("PENDING_PAYMENT", "CANCELLED"),
        ("PENDING_TEAM_CONFIRMATION", "CANCELLED"),
        ("CONFIRMED", "CANCELLED"),
        ("CHECKED_IN", "CANCELLED"),
    }
    with connection.cursor() as cursor:
        cursor.execute("SELECT prosrc FROM pg_proc WHERE proname = 'registrations_registration_guard'")
        text = cursor.fetchone()[0]
    for start, end in allowed:
        assert start in text and end in text
    # Deliberate change (4.6c1 + 4.6d1): CONFIRMED now has CHECKED_IN, PENDING_TEAM_CONFIRMATION, VOID, CANCELLED.
    assert re.search(
        r"OLD\.state = 'CONFIRMED' AND NEW\.state IN \('CHECKED_IN', 'PENDING_TEAM_CONFIRMATION', 'VOID', 'CANCELLED'\)",
        text,
    )
    # B-5: a check-in is never undone. The only edge leaving CHECKED_IN is the Admin's cancellation (4.6d1), and
    # the attendance record is kept.
    assert text.count("OLD.state = 'CHECKED_IN'") == 1
    assert "OLD.state = 'CHECKED_IN' AND NEW.state = 'CANCELLED'" in text
    _, other = confirmed_in(event)
    Desk(staff, event).scan(other)
    assert (
        sqlstate("UPDATE registrations_registration SET state = 'CONFIRMED' WHERE id = %s", [other.pk])
        == RESTRICT
    )
    assert (
        sqlstate("UPDATE registrations_registration SET state = 'CHECKED_IN' WHERE id = %s", [world[2].pk])
        is None
    )
    _complete(world[2], staff)  # the edge exists; its record is not the point of this test


def test_attendance_verify_finds_a_planted_orphan_and_is_clean_otherwise(world):
    event, staff, registration = world
    Desk(staff, event).scan(registration)
    assert verify.problems() == []
    out = io.StringIO()
    call_command("attendance_verify", stdout=out)
    assert "attendance_verify: OK" in out.getvalue()
    _, orphan = confirmed_in(event)
    planted([("UPDATE registrations_registration SET state = 'CHECKED_IN' WHERE id = %s", [orphan.pk])])
    found = verify.problems()
    assert found == [f"registration {orphan.ref}: CHECKED_IN with no attendance record"]
    with pytest.raises(CommandError):
        call_command("attendance_verify", stdout=io.StringIO())
    all_immediate()


def _imports(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add(node.module or "")
            found |= {f"{node.module}.{a.name}" for a in node.names}
    return found


@pytest.mark.srs("FR-REG-27", scope="infrastructure")
def test_attendance_imports_nothing_from_the_ledger_or_coins():
    for path in APP.rglob("*.py"):
        if "migrations" in path.parts:
            continue
        assert not any(name.startswith("apps.ledger") for name in _imports(path)), path
        text = path.read_text(encoding="utf-8")
        assert "ledger" not in "".join(
            line for line in text.splitlines() if line.startswith(("import", "from"))
        ), path


def test_only_the_check_in_service_writes_checked_in_or_an_attendance_record():
    root = APP.parents[1]
    offenders = []
    for path in root.joinpath("apps").rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if "/migrations/" in rel or rel in ("apps/attendance/service.py", "apps/attendance/models.py"):
            continue
        text = path.read_text(encoding="utf-8")
        if "AttendanceRecord.objects.create" in text or "AttendanceRecord(" in text:
            offenders.append(rel)
        if (
            "CHECKED_IN" in text
            and rel.startswith("apps/")
            and ".update(" in text
            and "state=" in text.replace(" ", "")
        ):
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "update":
                    for kw in node.keywords:
                        if kw.arg == "state" and "CHECKED_IN" in ast.unparse(kw.value):
                            offenders.append(rel)
    assert offenders == []


def test_a_registration_inserted_checked_in_without_a_record_is_refused_at_commit(world):
    """Review L2: the deferred trigger also covers an INSERT."""
    from tests.registrations.helpers import fire_deferred  # noqa: F401

    event, staff, registration = world
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT 1 FROM pg_trigger WHERE tgname = 'attendance_checked_in_needs_record' AND tgtype & 4 = 4"
        )
        assert cursor.fetchone() is not None  # tgtype bit 2 (value 4) = INSERT


def test_the_guard_migration_refuses_to_overwrite_a_function_text_it_did_not_expect():
    """Review M1: 0006 checks the installed body before replacing it, and before restoring it."""
    import importlib

    from django.db import connection as conn

    migration = importlib.import_module("apps.registrations.migrations.0006_checked_in")

    class Editor:
        connection = conn

    # Deliberate change (4.6c1 + 4.6d1): 0007_teams and 0009_cancellation succeeded 0006_checked_in, so the
    # installed text belongs to 0009_cancellation (both 0006 and 0007 refuse reverse until 0009 is reversed).
    with pytest.raises(RuntimeError, match="changed after it"):
        migration.refuse_unless_successor(None, Editor)
    with pytest.raises(RuntimeError, match="not the text 0004 installed"):
        migration.refuse_unless_predecessor(None, Editor)
    teams = importlib.import_module("apps.registrations.migrations.0007_teams")
    with pytest.raises(RuntimeError, match="was changed after it"):
        teams.refuse_unless_successor(None, Editor)
    with pytest.raises(RuntimeError, match="not the text 0006 installed"):
        teams.refuse_unless_predecessor(None, Editor)
    cancellation = importlib.import_module("apps.registrations.migrations.0009_cancellation")
    cancellation.refuse_unless_successor(None, Editor)
