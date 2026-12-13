# ruff: noqa: E501, S608
"""The registration guard after the merge of 4.6b1, 4.6e and 4.6c1 (review L3, L6; H-e): the whole edge matrix as
installed, the team-only edges, and the migration's predecessor and successor checks."""

from __future__ import annotations

import re

import pytest
from django.db import connection, transaction
from django.db.utils import IntegrityError, InternalError

from apps.core.db.retry import sqlstate_of
from tests.registrations.helpers import fire_deferred, make_participant, planted
from tests.registrations.team_world import make_team, mark_paid, person, team_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("team_on"),
]

EDGE = re.compile(r"\(OLD\.state = '([A-Z_]+)' AND NEW\.state (?:IN \(([^)]*)\)|= '([A-Z_]+)')\)")
EXPECTED = {
    "PENDING_PAYMENT": {"PENDING_TEAM_CONFIRMATION", "CONFIRMED", "VOID", "CANCELLED"},
    "PENDING_TEAM_CONFIRMATION": {"CONFIRMED", "VOID", "CANCELLED"},
    "CONFIRMED": {"CHECKED_IN", "PENDING_TEAM_CONFIRMATION", "VOID", "CANCELLED"},
    "CHECKED_IN": {"CANCELLED"},
}


def installed() -> str:
    with connection.cursor() as cursor:
        cursor.execute("SELECT prosrc FROM pg_proc WHERE proname = 'registrations_registration_guard'")
        return cursor.fetchone()[0]


def test_the_installed_edge_matrix_is_exactly_the_merged_one():
    text = installed()
    start = text.index("IF NEW.state IS DISTINCT FROM OLD.state AND NOT (")
    clause = text[start : text.index("    THEN", start)]
    found: dict[str, set[str]] = {}
    for old, many, one in EDGE.findall(clause):
        found.setdefault(old, set()).update(re.findall(r"'([A-Z_]+)'", many) if many else [one])
    assert found == EXPECTED  # nothing leaves VOID, CANCELLED or CHECKED_IN here; every other pair is refused
    assert "NEW.team_id" in text and "OLD.team_id" in text  # team_id is part of the frozen identity row


def _force(row_id: int, sql: str) -> None:
    planted([(sql, [row_id])])


def test_the_two_team_edges_are_for_a_team_registration_only():
    from apps.registrations.models import Registration

    leader, invitee = person(), person()
    team, _ = make_team(leader, team_event(), [invitee.sap_id])
    fire_deferred()
    mark_paid(team)
    row = Registration.objects.get(participant=leader)
    _force(
        row.pk,
        "UPDATE registrations_registration SET state = 'CONFIRMED', held_reason = NULL, confirmed_at = paid_at, "
        "base_coins_awarded = 0, qr_token = 'ABCDEFGHJKMNPQRSTVWXYZ0001' WHERE id = %s",
    )
    with connection.cursor() as cursor:  # a team row may be taken back ...
        cursor.execute(
            "UPDATE registrations_registration SET state = 'PENDING_TEAM_CONFIRMATION', held_reason = 'TEAM_SIZE' "
            "WHERE id = %s",
            [row.pk],
        )
    solo = make_participant()
    from tests.registrations.helpers import make_event, set_confirmed

    solo_row = set_confirmed(solo, make_event())
    for target, extra in (
        ("PENDING_TEAM_CONFIRMATION", ", held_reason = 'TEAM_SIZE'"),
        ("VOID", ", voided_at = statement_timestamp(), void_reason = 'MEMBER_REMOVED'"),
    ):
        with (
            pytest.raises((InternalError, IntegrityError)) as refused,
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(  # noqa: S608  (fixed test vocabulary)
                f"UPDATE registrations_registration SET state = '{target}'{extra} WHERE id = %s",
                [solo_row.pk],
            )
        # the guard's own refusal (restrict_violation), not a CHECK: deleting the team-only rule fails this
        assert sqlstate_of(refused.value) == "23001", (target, refused.value)
    assert Registration.objects.get(pk=solo_row.pk).state == "CONFIRMED"


def test_the_guard_migrations_check_their_predecessor_and_successor():
    import importlib

    class Editor:
        connection = connection

    teams = importlib.import_module("apps.registrations.migrations.0007_teams")
    with pytest.raises(RuntimeError, match="was changed after it"):
        teams.refuse_unless_successor(None, Editor)
    with pytest.raises(RuntimeError, match="not the text 0006 installed"):
        teams.refuse_unless_predecessor(None, Editor)
    cancel_mig = importlib.import_module("apps.registrations.migrations.0009_cancellation")
    cancel_mig.refuse_unless_successor(None, Editor)
