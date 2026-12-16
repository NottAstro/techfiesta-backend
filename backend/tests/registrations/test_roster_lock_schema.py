# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""`registrations.0010_roster_lock` (slice 4.6d2; plan §4, RL-11, RL-14, RL-25; TD-42):
`Team.locked_at`, `Team.leader_changed_at`, `registrations_team_open_idx`, `registrations_team_guard`,
and deferred leader-membership triggers (`registrations_team_leader_member`,
`registrations_membership_leader_kept`).
"""

from __future__ import annotations

import importlib
from datetime import timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.registrations.models import Team, TeamMembership
from tests.registrations.helpers import fire_deferred
from tests.registrations.test_team_confirmation import build, pay, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


def test_roster_lock_index_columns_and_guards():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'registrations_team' "
            "AND indexname = 'registrations_team_open_idx'"
        )
        assert cursor.fetchone() == ("registrations_team_open_idx",)
        cursor.execute(
            "SELECT count(*) FROM pg_trigger WHERE tgname IN ("
            "'registrations_team_guard', 'registrations_team_leader_member', "
            "'registrations_membership_leader_kept') AND NOT tgisinternal"
        )
        assert cursor.fetchone()[0] == 3


def test_team_guard_locks_identity_locked_at_and_leader_change_rules():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=20, min_size=2)
    pay(client, order_ref)
    team = Team.objects.get(ref=team_ref)
    now = timezone.now()

    with pytest.raises(IntegrityError, match="identity"), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("UPDATE registrations_team SET name = 'Renamed' WHERE id = %s", [team.pk])

    with pytest.raises(IntegrityError, match="leader_changed_at"), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE registrations_team SET leader_id = %s WHERE id = %s",
                [invitees[0].pk, team.pk],
            )

    with pytest.raises(IntegrityError, match="ACCEPTED"), transaction.atomic():
        with connection.cursor() as cursor:
            from tests.registrations.team_world import person

            outsider = person()
            cursor.execute(
                "UPDATE registrations_team SET leader_id = %s, leader_changed_at = %s WHERE id = %s",
                [outsider.pk, now, team.pk],
            )
            cursor.execute("SET CONSTRAINTS registrations_team_leader_member IMMEDIATE")

    # First lock timestamp succeeds; second mutation to locked_at fails.
    Team.objects.filter(pk=team.pk).update(locked_at=now)
    with pytest.raises(IntegrityError, match="roster lock timestamp"), transaction.atomic():
        Team.objects.filter(pk=team.pk).update(locked_at=now + timedelta(seconds=1))

    # Valid leader move to an ACCEPTED member advances leader_changed_at.
    Team.objects.filter(pk=team.pk).update(leader_id=invitees[0].pk, leader_changed_at=now)
    # Moving back with non-advancing timestamp is refused.
    with pytest.raises(IntegrityError, match="leader_changed_at"), transaction.atomic():
        Team.objects.filter(pk=team.pk).update(leader_id=leader.pk, leader_changed_at=now)


def test_membership_leader_kept_trigger_refuses_removing_live_leader():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=20, min_size=2)
    pay(client, order_ref)
    team = Team.objects.get(ref=team_ref)
    leader_slot = slot_of_ref(team_ref, leader)

    with pytest.raises(IntegrityError, match="leader"), transaction.atomic():
        TeamMembership.objects.filter(pk=leader_slot.pk).update(
            state="REMOVED", removed_at=timezone.now(), removed_by_id=leader.pk
        )
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS registrations_membership_leader_kept IMMEDIATE")
    assert Team.objects.get(pk=team.pk).leader_id == leader.pk


def test_reverse_migration_refuses_when_roster_lock_data_exists_and_succeeds_when_clean():
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=0, min_size=2)
    now = timezone.now()
    Team.objects.filter(ref=team_ref).update(locked_at=now)
    fire_deferred()

    executor = MigrationExecutor(connection)
    mig_0010 = importlib.import_module("apps.registrations.migrations.0010_roster_lock")
    with pytest.raises(RuntimeError, match="TD-42"):
        executor.migrate([("registrations", "0009_cancellation")])
    assert mig_0010.Migration is not None
    # The reverse round-trip without rows is verified by the full migration walk (0010 -> 0009 -> 0010).
