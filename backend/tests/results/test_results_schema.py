# ruff: noqa: S101, E501, S608  (test assertions; fixed SQL with bound parameters)
"""The results schema (plan 4.6f section 4; T-12; RF-2): every CHECK with its NULL variants, the keys, the
composite foreign keys, the guard triggers and their pinned search_path, the privileges and the reverse guard."""

from __future__ import annotations

import uuid

import pytest
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.core.db import privileges
from apps.results.models import EventFinalisation, EventResult, FinalisationAward, ResultPlacement
from tests.ledger.helpers import credit, sqlstate
from tests.registrations.helpers import all_immediate, fire_deferred
from tests.results.helpers import (
    client_for,
    confirmed_in,
    entries,
    finalise,
    live_event,
    make_account,
    submit,
)

pytestmark = pytest.mark.django_db

CHECK, RESTRICT, UNIQUE, FK = "23514", "23001", "23505", "23503"
TABLES = (
    "results_eventresult",
    "results_resultplacement",
    "results_eventfinalisation",
    "results_finalisationaward",
)


@pytest.fixture
def world():
    event = live_event()
    people = [confirmed_in(event) for _ in range(2)]
    client = client_for(make_account("ADMIN"))
    assert submit(client, event, [r for _, r in people]).status_code == 201
    assert finalise(client, event).status_code == 200
    return event, people


def _one(sql: str, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()[0]


def test_the_result_checks_every_variant(world):
    event, _ = world
    insert = (
        "INSERT INTO results_eventresult (ref, event_id, revision, participation_mode, notes, submitted_by_id, reason, correlation_id{extra}) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s{vals})"
    )
    admin = EventResult.objects.get(event_id=event.pk).submitted_by_id

    def args(ref="ER-AAAAAAAA", revision=2, mode="SOLO", notes="", reason="r"):
        return [ref, event.pk, revision, mode, notes, admin, reason, uuid.uuid4()]

    plain = insert.format(extra="", vals="")
    for bad in (
        args(ref="ER-abc"),
        args(revision=0),
        args(mode="DUO"),
        args(notes="x" * 1001),
        args(reason=""),
        args(reason="   "),
    ):
        assert sqlstate(plain, bad) == CHECK, bad
    assert sqlstate(plain, args(reason="x" * 501)) == "22001"  # the column itself is 500 characters
    # NULL variants: a NOT NULL column refuses NULL before any CHECK can evaluate to NULL.
    assert sqlstate(plain, args(reason=None)) == "23502"
    assert sqlstate(plain, args(notes=None)) == "23502"
    superseded = insert.format(extra=", superseded_at", vals=", %s")
    assert (
        sqlstate(superseded, [*args(), "2000-01-01T00:00:00+00:00"]) == CHECK
    )  # superseded before submitted
    assert sqlstate(plain, args(revision=1)) == UNIQUE  # (event, revision)
    assert sqlstate(plain, args(ref=EventResult.objects.get().ref, revision=2)) == UNIQUE  # the ref key
    assert sqlstate(plain, args(revision=2)) == UNIQUE  # a second CURRENT revision for the event


def test_the_placement_checks_keys_and_composite_foreign_keys(world):
    event, people = world
    result = EventResult.objects.get(event_id=event.pk)
    (_, reg_a), (_, reg_b) = people
    insert = (
        "INSERT INTO results_resultplacement (result_id, event_id, position, registration_id, participant_id, checked_in_at_submission) "
        "VALUES (%s, %s, %s, %s, %s, false)"
    )
    other_event = live_event()
    other_reg = confirmed_in(other_event)[1]
    assert sqlstate(insert, [result.pk, event.pk, 0, reg_a.pk, reg_a.participant_id]) == CHECK
    assert sqlstate(insert, [result.pk, event.pk, 51, reg_a.pk, reg_a.participant_id]) == CHECK
    assert sqlstate(insert, [result.pk, event.pk, 3, None, reg_a.participant_id]) == CHECK  # one entrant
    assert sqlstate(insert, [result.pk, event.pk, 3, reg_a.pk, None]) == CHECK
    assert sqlstate(insert, [result.pk, event.pk, 3, None, None]) == CHECK
    assert (
        sqlstate(insert, [result.pk, event.pk, 1, reg_a.pk, reg_a.participant_id]) == UNIQUE
    )  # one per position
    assert (
        sqlstate(insert, [result.pk, event.pk, 3, reg_a.pk, reg_a.participant_id]) == UNIQUE
    )  # one per entrant
    assert (
        sqlstate(insert, [result.pk, other_event.pk, 3, other_reg.pk, other_reg.participant_id]) == FK
    )  # the result's event
    assert (
        sqlstate(insert, [result.pk, event.pk, 3, other_reg.pk, other_reg.participant_id]) == FK
    )  # the registration's event
    reg_c = confirmed_in(event)[1]
    assert (
        sqlstate(insert, [result.pk, event.pk, 3, reg_c.pk, reg_a.participant_id]) == FK
    )  # the registration's participant
    assert sqlstate(insert, [result.pk, event.pk, 3, reg_a.pk + 10_000, reg_a.participant_id]) == FK


def test_the_finalisation_and_award_checks_and_keys(world):
    event, people = world
    fin = EventFinalisation.objects.get()
    result = EventResult.objects.get(event_id=event.pk)
    admin = fin.finalised_by_id
    insert = (
        "INSERT INTO results_eventfinalisation (ref, event_id, result_id, finalised_by_id, reward, event_config_version, rewarded_positions, reason, correlation_id{extra}) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s{vals})"
    )
    plain = insert.format(extra="", vals="")

    def args(ref="FN-AAAAAAAA", reward=5, config=1, positions="1", reason="r"):
        return [ref, event.pk, result.pk, admin, reward, config, positions, reason, uuid.uuid4()]

    for bad in (
        args(ref="FN-abc"),
        args(reward=-1),
        args(reward=1_000_000_001),
        args(config=0),
        args(positions=""),
        args(positions="x"),
        args(positions="1,"),
        args(reason=""),
    ):
        assert sqlstate(plain, bad) == CHECK, bad
    assert sqlstate(plain, args(reason="x" * 501)) == "22001"  # the column itself is 500 characters
    assert sqlstate(plain, args()) == UNIQUE  # a second LIVE finalisation of the event
    reversed_ = insert.format(extra=", reversed_at", vals=", statement_timestamp()")
    assert sqlstate(reversed_, args()) == CHECK  # the four reversal columns are set together
    assert sqlstate(plain, args(ref=fin.ref)) == UNIQUE
    award = FinalisationAward.objects.get()
    ins = (
        "INSERT INTO results_finalisationaward (finalisation_id, event_id, position, registration_id, participant_id, team_size, share, entry_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
    )
    reg_b = people[1][1]
    entry = entries(people[0][0], "WINNER_REWARD").get()

    def award_args(position=2, size=1, share=0, entry_id=None, registration=reg_b, participant=None):
        return [
            fin.pk,
            event.pk,
            position,
            registration.pk,
            participant or registration.participant_id,
            size,
            share,
            entry_id,
        ]

    assert sqlstate(ins, award_args(position=0)) == CHECK
    assert sqlstate(ins, award_args(size=0)) == CHECK
    assert sqlstate(ins, award_args(size=51)) == CHECK
    assert sqlstate(ins, award_args(share=-1)) == CHECK
    assert sqlstate(ins, award_args(share=5)) == CHECK  # a share above 0 has its entry
    assert sqlstate(ins, award_args(share=0, entry_id=entry.pk)) == CHECK  # a zero share has none
    loose = credit(people[0][0], 5)
    assert sqlstate(ins, award_args(share=5, entry_id=loose.id)) == FK  # the entry is another participant's
    assert sqlstate(ins, award_args(registration=award.registration)) == UNIQUE  # one award per recipient
    assert sqlstate(ins, award_args()) is None
    assert (
        sqlstate(
            "UPDATE results_finalisationaward SET reversal_entry_id = %s WHERE id = %s",
            [loose.id, award.pk],
        )
        is None
    )
    assert (
        sqlstate(
            "UPDATE results_finalisationaward SET reversal_entry_id = %s WHERE id = %s", [entry.pk, award.pk]
        )
        == RESTRICT
    )  # set once


def test_the_guard_triggers_refuse_every_unlisted_change_and_every_delete(world):
    event, people = world
    result, fin, award = (
        EventResult.objects.get(),
        EventFinalisation.objects.get(),
        FinalisationAward.objects.get(),
    )
    placement = ResultPlacement.objects.filter(result=result).first()
    for sql, params in (
        ("UPDATE results_eventresult SET notes = 'x' WHERE id = %s", [result.pk]),
        ("UPDATE results_eventresult SET revision = 9 WHERE id = %s", [result.pk]),
        ("DELETE FROM results_eventresult WHERE id = %s", [result.pk]),
        ("UPDATE results_eventfinalisation SET reward = 1 WHERE id = %s", [fin.pk]),
        ("UPDATE results_eventfinalisation SET reason = 'x' WHERE id = %s", [fin.pk]),
        ("DELETE FROM results_eventfinalisation WHERE id = %s", [fin.pk]),
        ("UPDATE results_finalisationaward SET share = 1 WHERE id = %s", [award.pk]),
        ("UPDATE results_finalisationaward SET entry_id = NULL WHERE id = %s", [award.pk]),
        ("DELETE FROM results_finalisationaward WHERE id = %s", [award.pk]),
    ):
        assert sqlstate(sql, params) in (RESTRICT, CHECK), sql
    # A placement has no trigger: it is append-only by privilege (below). The owner role is not the runtime role.
    assert placement is not None
    # superseded_at: NULL -> a time once; then final.
    assert (
        sqlstate(
            "UPDATE results_eventresult SET superseded_at = statement_timestamp() WHERE id = %s", [result.pk]
        )
        is None
    )
    assert (
        sqlstate(
            "UPDATE results_eventresult SET superseded_at = statement_timestamp() + interval '1 hour' WHERE id = %s",
            [result.pk],
        )
        == RESTRICT
    )
    assert (
        sqlstate("UPDATE results_eventresult SET superseded_at = NULL WHERE id = %s", [result.pk]) == RESTRICT
    )
    # The four reversal columns: set together, once, then final.
    reverse = "UPDATE results_eventfinalisation SET reversed_at = statement_timestamp(), reversed_by_id = %s, reversal_reason = 'x', reversal_correlation_id = %s WHERE id = %s"
    assert sqlstate(reverse, [fin.finalised_by_id, uuid.uuid4(), fin.pk]) is None
    assert sqlstate(reverse, [fin.finalised_by_id, uuid.uuid4(), fin.pk]) == RESTRICT
    all_immediate()


def test_the_guard_functions_pin_their_search_path():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT proname, proconfig FROM pg_proc WHERE proname IN "
            "('results_guard_result', 'results_guard_finalisation', 'results_guard_award', "
            "'results_guard_placement_entrant') ORDER BY proname"
        )
        rows = cursor.fetchall()
    assert [r[0] for r in rows] == [
        "results_guard_award",
        "results_guard_finalisation",
        "results_guard_placement_entrant",
        "results_guard_result",
    ]
    for _name, config in rows:
        assert config == ["search_path=pg_catalog, public, pg_temp"], config


@pytest.mark.srs("FR-DATA-6", scope="infrastructure")
def test_privileges_placements_are_append_only_and_nothing_is_truncatable():
    assert "results_resultplacement" in privileges.APPEND_ONLY_TABLES
    expected = {
        "results_resultplacement": {
            "SELECT": True,
            "INSERT": True,
            "UPDATE": False,
            "DELETE": False,
            "TRUNCATE": False,
        },
        "results_eventresult": {
            "SELECT": True,
            "INSERT": True,
            "UPDATE": True,
            "DELETE": True,
            "TRUNCATE": False,
        },
        "results_eventfinalisation": {
            "SELECT": True,
            "INSERT": True,
            "UPDATE": True,
            "DELETE": True,
            "TRUNCATE": False,
        },
        "results_finalisationaward": {
            "SELECT": True,
            "INSERT": True,
            "UPDATE": True,
            "DELETE": True,
            "TRUNCATE": False,
        },
    }
    for table, want in expected.items():
        with connection.cursor() as cursor:
            flags = {}
            for privilege in want:
                cursor.execute(
                    "SELECT has_table_privilege(%s, %s, %s)", [settings.DB_RUNTIME_ROLE, table, privilege]
                )
                flags[privilege] = cursor.fetchone()[0]
        assert flags == want, table
    assert privileges.privilege_problems() == []


def _restore_leaf(executor: MigrationExecutor) -> None:
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.mark.srs("FR-DATA-6", scope="infrastructure")
def test_the_reverse_refuses_while_any_results_row_exists_and_round_trips_when_empty(world):
    """TD-42. The executor takes `results` to zero with NO post-migrate signal, so the runtime role's refusals prove
    the REVOKE inside `0001` (the 4.7a H-1 pattern)."""
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="holds rows"):
            executor.migrate([("results", None)])
    finally:
        _restore_leaf(executor)
    assert _one("SELECT to_regclass('public.results_eventresult') IS NOT NULL")


def test_the_migration_is_in_the_leaf_and_depends_on_the_attendee_and_team_keys():
    from apps.results.migrations import __name__ as _  # noqa: F401  (the package imports)

    executor = MigrationExecutor(connection)
    node_0001 = executor.loader.graph.node_map[("results", "0001_initial")]
    parents_0001 = {p.key for p in node_0001.parents}
    assert ("registrations", "0005_attendee_key") in parents_0001
    assert not any(app == "registrations" and name != "0005_attendee_key" for app, name in parents_0001)
    node_0002 = executor.loader.graph.node_map[("results", "0002_team_placements")]
    parents_0002 = {p.key for p in node_0002.parents}
    assert parents_0002 == {("results", "0001_initial"), ("registrations", "0007_teams")}
    assert ("results", "0002_team_placements") in executor.loader.graph.leaf_nodes()
    fire_deferred()


@pytest.mark.usefixtures("team_on")
def test_team_placement_keys_mode_trigger_and_reverse_guard(settled):
    from datetime import timedelta

    from django.utils import timezone

    from apps.accounts.models import Role
    from apps.events.models import RegisterableEvent
    from apps.registrations.models import Team
    from tests.registrations.test_team_confirmation import build, pay
    from tests.results.helpers import post

    leader, _invitees, team_event, client, order_ref, team_ref = build(
        2, reward=30, lock_in=timedelta(days=1)
    )
    pay(client, order_ref)
    RegisterableEvent.objects.filter(pk=team_event.pk).update(
        state="LIVE", roster_lock_at=timezone.now() - timedelta(minutes=5)
    )
    admin = client_for(make_account(Role.ADMIN))
    team = Team.objects.get(ref=team_ref)
    res = post(
        admin,
        f"/api/admin/events/{team_event.pk}/results",
        {
            "expected_revision": 0,
            "placements": [{"position": 1, "team": team_ref}],
            "reason": "Team winners",
        },
    )
    assert res.status_code == 201, res.content
    team_result = EventResult.objects.get(event_id=team_event.pk)

    other_team_event = live_event(
        participation_mode="TEAM",
        min_team_size=2,
        max_team_size=4,
        roster_lock_at=timezone.now() - timedelta(minutes=5),
    )
    solo_event = live_event()
    solo_reg = confirmed_in(solo_event)[1]
    solo_admin = client_for(make_account(Role.ADMIN))
    assert submit(solo_admin, solo_event, [solo_reg]).status_code == 201
    solo_result = EventResult.objects.get(event_id=solo_event.pk)

    team_ins = (
        "INSERT INTO results_resultplacement (result_id, event_id, position, registration_id, participant_id, team_id, checked_in_at_submission) "
        "VALUES (%s, %s, %s, %s, %s, %s, false)"
    )
    # CHECK variants with a real team FK: participant/registration must both be NULL for a team placement
    assert sqlstate(team_ins, [team_result.pk, team_event.pk, 2, solo_reg.pk, None, team.pk]) == CHECK
    assert (
        sqlstate(team_ins, [team_result.pk, team_event.pk, 2, None, solo_reg.participant_id, team.pk])
        == CHECK
    )
    # Unique (result, team)
    assert sqlstate(team_ins, [team_result.pk, team_event.pk, 2, None, None, team.pk]) == UNIQUE
    # Foreign-event team refused by results_placement_entrant_guard
    assert sqlstate(team_ins, [team_result.pk, other_team_event.pk, 2, None, None, team.pk]) == FK
    # Team placement on SOLO result refused
    assert sqlstate(team_ins, [solo_result.pk, solo_event.pk, 2, None, None, team.pk]) == CHECK
    # Solo placement on TEAM result refused
    assert (
        sqlstate(team_ins, [team_result.pk, team_event.pk, 2, solo_reg.pk, solo_reg.participant_id, None])
        == CHECK
    )

    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="team placements exist"):
            executor.migrate([("results", "0001_initial")])
    finally:
        _restore_leaf(executor)
    assert (
        _one(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'results_resultplacement' AND column_name = 'team_id'"
        )
        == "team_id"
    )
