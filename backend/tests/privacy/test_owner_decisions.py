# ruff: noqa: F811  (the `ready` fixture is imported from the export-flow tests)
"""4.15b, the owner's decisions of 17 December 2026 (C-8, C-10, C-11, the reviewer's reason, a different
Admin for the institution's approval) and the Low review findings L-1 and L-2. Synthetic data only, in the
isolated test database."""

from __future__ import annotations

import contextlib
import importlib
import io
import uuid
from types import SimpleNamespace

import pytest
from django.core.management import CommandError, call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.accounts.models import Account, AccountState
from apps.accounts.purge_hooks import AccountPurged
from apps.audit.models import AuditLog
from apps.challenges import participation, submissions
from apps.challenges.models import AssignmentState as S
from apps.challenges.models import ChallengeAssignment
from apps.files import purge_hooks as file_hooks
from apps.files.models import FilePurpose, StoredFile
from apps.privacy import engine, inventory, service
from apps.privacy.models import Attestation, PurgeRun
from apps.registrations.models import Team, TeamMembership
from apps.sidequest import clock
from apps.sidequest.models import Attempt, ResultFile, ResultRow
from tests.challenges.assignment_world import ChallengeWorld, cid, definition, reload
from tests.privacy.helpers import person, pseudonymise, purge_run, refused_by_database
from tests.privacy.test_challenges import decide, under_review
from tests.privacy.test_export_flow import BASE, code_of, made, ready  # noqa: F401
from tests.privacy.test_purge_engine import begin, drain, start_body
from tests.privacy.test_purge_proofs import VERIFY, scan
from tests.registrations.team_world import make_team, new_sap, team_event
from tests.sidequest.world import ist

pytestmark = [pytest.mark.django_db, pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")]

REFUSED = "23001"  # restrict_violation: the immutable tables' guards
CHECKED = "23514"  # check_violation: the challenge guard and the approval guard
TEAM_NAME = "Zq Synthetic Heroes"


@pytest.fixture(autouse=True)
def at(monkeypatch):
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 0))


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


@pytest.fixture
def team_on(monkeypatch):
    from apps.registrations import features

    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", True)


def lab_data():
    """A reviewed challenge (with its imported result file) of one participant."""
    world = ChallengeWorld()
    who, row = under_review(world)
    return world, who, decide(world, row)


def team_data():
    """A free team with a participant-chosen name and one invitation held by SAP ID."""
    held = new_sap()
    leader = person(sap=new_sap())
    team, _ = make_team(leader, team_event(fee=0), [held], name=TEAM_NAME)
    slot = TeamMembership.objects.get(team=team, held_sap_id=held)
    return leader, team, slot, held


def verify_output() -> set[str]:
    """Every line the verify commands report. These worlds are not all consistent to begin with (a challenge
    fixture's order, a held SAP ID given to an account after the invitation), so before and after are
    compared."""
    found: set[str] = set()
    for command in VERIFY:
        out = io.StringIO()
        with contextlib.suppress(CommandError):
            call_command(command, stdout=out)
        found |= set(out.getvalue().splitlines())
    return found


def run_purge(request) -> PurgeRun:
    api, run = made(request.getfixturevalue("ready"))
    people = service.export.population().count()
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, people))
    assert answer.status_code == 202, answer.content
    run.refresh_from_db()
    return drain(begin(run))


# --- C-8, C-10, C-11 and the reviewer's reason --------------------------------------------------------------


@pytest.mark.urls("tests.security.probe_urls")
def test_a_run_clears_result_files_handles_team_names_and_the_reviewers_reason(request, team_on):
    _, who, row = lab_data()
    leader, team, slot, held = team_data()
    teammate = person(sap=held)  # signed up with the held SAP ID and never bound (L-2)
    attempt = Attempt.objects.get(participant=who)
    handle = attempt.external_handle
    result_file = ResultFile.objects.get()
    stored = StoredFile.objects.get(pk=result_file.stored_file_id)
    assert handle and row.verification_reason and result_file.original_filename_display
    assert ResultRow.objects.filter(handle=handle).exists() and file_hooks.bytes_exist(stored.storage_name)

    before = verify_output()

    run = run_purge(request)

    assert run.state == "COMPLETED", (run.state, run.halt_cause, run.skipped)
    attempt.refresh_from_db()
    assert attempt.external_handle == ""
    assert not ResultRow.objects.exclude(unique_user_id="", sap_id="", handle="").exists()
    result_file.refresh_from_db()
    stored.refresh_from_db()
    assert (result_file.original_filename_display, result_file.raw_retained) == ("", False)
    assert stored.deleted_at is not None and not file_hooks.bytes_exist(stored.storage_name)
    team.refresh_from_db()
    assert team.name == f"Team {team.ref}"
    assert ChallengeAssignment.objects.get(pk=row.pk).verification_reason == ""
    slot.refresh_from_db()
    assert (slot.state, slot.held_sap_id) == ("EXPIRED", None)
    assert {h["item"] for h in service.held_residue()} == {"C-9", "ED-C22"}
    assert not any(engine._has_residue(pk) for pk in (who.pk, leader.pk, teammate.pk))
    for needle in (handle, TEAM_NAME, held):
        assert scan(needle) <= {f"{t}.{c}" for t, c in inventory.keep_text_columns()}, needle
    assert verify_output() <= before  # the purge introduces no inconsistency


@pytest.mark.urls("tests.security.probe_urls")
def test_the_whole_run_works_as_the_runtime_role(request, team_on, as_runtime_role):
    """The application connects without ownership: the guards, their predicates and the one owner-executed
    function must all work for it."""
    lab_data()
    team_data()
    api, run = made(request.getfixturevalue("ready"))
    people = service.export.population().count()
    assert api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, people)).status_code == 202
    run.refresh_from_db()
    with as_runtime_role():
        run = drain(begin(run))
    assert run.state == "COMPLETED", (run.state, run.halt_cause, run.error_count)
    assert ResultFile.objects.get().original_filename_display == ""
    assert not Team.objects.filter(name=TEAM_NAME).exists()


def test_the_dry_run_counts_the_result_files(request):
    lab_data()
    api, _ = made(request.getfixturevalue("ready"))
    preview = api.post(f"{BASE}/purge/preview", {}).json()
    assert preview["files"]["SQ_RESULT"]["files"] == 1


# --- the guards: every other path is still refused ----------------------------------------------------------


def statements(who: Account, row, team: Team) -> list[tuple[str, str, list, str]]:
    """(name, SQL, params, SQLSTATE): exactly the changes the purge makes."""
    attempt = Attempt.objects.get(participant=who)
    result_row = ResultRow.objects.filter(attempt=attempt).get()
    result_file = ResultFile.objects.get()
    return [
        ("handle", "UPDATE sidequest_attempt SET external_handle = '' WHERE id = %s", [attempt.pk], REFUSED),
        (
            "row ids",
            "UPDATE sidequest_resultrow SET unique_user_id = '', sap_id = '', handle = '' WHERE id = %s",
            [result_row.pk],
            REFUSED,
        ),
        (
            "file name",
            "UPDATE sidequest_resultfile SET original_filename_display = '', raw_retained = false "
            "WHERE id = %s",
            [result_file.pk],
            REFUSED,
        ),
        (
            "raw file",
            "UPDATE files_storedfile SET deleted_at = now() WHERE id = %s",
            [result_file.stored_file_id],
            REFUSED,
        ),
        (
            "team name",
            "UPDATE registrations_team SET name = 'Team ' || ref WHERE id = %s",
            [team.pk],
            REFUSED,
        ),
        (
            "reason",
            "UPDATE challenges_challengeassignment SET verification_reason = '' WHERE id = %s",
            [row.pk],
            CHECKED,
        ),
    ]


def set_purge_run(ref: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('techfiesta.purge_run', %s, true)", [ref])


@pytest.mark.urls("tests.security.probe_urls")
def test_the_guards_refuse_every_path_but_the_purge(team_on):
    _, who, row = lab_data()
    team, _ = make_team(who, team_event(fee=0), [new_sap()], name=TEAM_NAME)
    every = statements(who, row, team)

    def all_refused(why: str) -> None:
        for name, sql, params, state in every:
            assert refused_by_database(sql, params) == state, (why, name)

    all_refused("no run at all")
    staff = person()  # any account id serves as the run's creator here
    run = purge_run("PURGING", staff.pk)
    all_refused("a run, but not the purge's own transaction")
    set_purge_run(run.ref)
    all_refused("the purge, but the participant is not purged")
    pseudonymise(who)
    set_purge_run("PG-00000000")
    all_refused("another run's reference")
    set_purge_run(run.ref)
    others = [
        ("UPDATE sidequest_attempt SET external_handle = 'x' WHERE participant_id = %s", [who.pk], REFUSED),
        (
            "UPDATE sidequest_attempt SET external_handle = '', operator_id = %s WHERE participant_id = %s",
            [who.pk, who.pk],
            REFUSED,
        ),
        ("UPDATE sidequest_resultrow SET message = 'x', handle = ''", [], REFUSED),
        ("UPDATE sidequest_resultrow SET handle = 'x'", [], REFUSED),
        ("DELETE FROM sidequest_resultrow", [], REFUSED),
        ("UPDATE sidequest_resultfile SET row_count = 9, original_filename_display = ''", [], REFUSED),
        ("DELETE FROM sidequest_resultfile", [], REFUSED),
        ("UPDATE registrations_team SET name = 'Another name' WHERE id = %s", [team.pk], REFUSED),
        ("DELETE FROM registrations_team", [], REFUSED),
        ("UPDATE challenges_challengeassignment SET verification_reason = 'x'", [], CHECKED),
    ]
    for sql, params, state in others:
        assert refused_by_database(sql, params) == state, sql
    for name, sql, params, _ in every:
        assert refused_by_database(sql, params) == "", name
    PurgeRun.objects.filter(pk=run.pk).update(state="HALTED", halted_at=run.created_at, halt_cause="ADMIN")
    assert refused_by_database("UPDATE registrations_team SET name = 'x'") == REFUSED


def test_the_runtime_role_keeps_its_revoke_and_gets_only_the_purge_function(as_runtime_role):
    _, who, _ = lab_data()
    result_file = ResultFile.objects.get()
    run = purge_run("PURGING", person().pk)
    pseudonymise(who)
    set_purge_run(run.ref)
    with as_runtime_role():
        assert (
            refused_by_database(
                "UPDATE sidequest_resultfile SET original_filename_display = '' WHERE id = %s",
                [result_file.pk],
            )
            == "42501"
        )
        assert refused_by_database("SELECT privacy_purge_result_file(%s)", [result_file.pk]) == ""
    result_file.refresh_from_db()
    assert result_file.original_filename_display == ""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT has_function_privilege('public', 'privacy_purge_result_file(bigint)', 'EXECUTE'), "
            "has_table_privilege(%s, 'sidequest_resultfile', 'UPDATE')",
            ["techfiesta_app"],
        )
        assert cursor.fetchone() == (False, False)


def test_a_result_file_that_names_an_unpurged_participant_is_left_alone(as_runtime_role):
    lab_data()
    result_file = ResultFile.objects.get()
    run = purge_run("PURGING", person().pk)
    set_purge_run(run.ref)
    sql = "SELECT privacy_purge_result_file(%s)"
    assert refused_by_database(sql, [result_file.pk]) == REFUSED


# --- decision 35: a different Admin records the institution's approval --------------------------------------


def approve(actor, run_ref: str) -> None:
    Attestation.objects.create(
        kind="INSTITUTIONAL_PURGE_APPROVAL",
        actor=actor,
        reason="Synthetic approval for this test",
        approval_reference="TEST-REFERENCE",
        run_ref=run_ref,
        correlation_id=uuid.uuid4(),
    )


def test_start_is_refused_when_the_starter_recorded_the_approval(ready):
    first, second = ready
    person()
    api, run = made(ready)  # the statements naming the run: the approval is the other Admin's
    approve(first, run.ref)  # the latest word is now the starter's own
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1))
    assert answer.status_code == 409 and code_of(answer) == "APPROVAL_BY_STARTER"
    approve(second, run.ref)
    assert api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1)).status_code == 202


def test_a_batch_halts_when_the_starter_records_a_later_approval(ready):
    first, _ = ready
    subject = person()
    api, run = made(ready)
    assert api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1)).status_code == 202
    run.refresh_from_db()
    run = begin(run)
    approve(first, run.ref)
    run = drain(run)
    assert (run.state, run.halt_code) == ("HALTED", "APPROVAL_BY_STARTER")
    assert Account.objects.get(pk=subject.pk).personal_data_purged_at is None


@pytest.mark.parametrize("state", ["COOLING_OFF", "PURGING"])
@pytest.mark.parametrize("who", ["nobody", "starter", "withdrawn"])
def test_the_database_refuses_a_run_without_another_admins_approval(state, who):
    from tests.privacy.helpers import admin, run_values

    starter, other = admin(), admin()
    ref = "PG-ABCDEF12"
    if who != "nobody":
        approve(starter if who == "starter" else other, ref)
    if who == "withdrawn":
        Attestation.objects.create(
            kind="REVOCATION",
            revokes="INSTITUTIONAL_PURGE_APPROVAL",
            actor=other,
            reason="Synthetic withdrawal",
            correlation_id=uuid.uuid4(),
        )
    values = run_values(state, starter.pk)
    from django.db import IntegrityError, transaction

    with pytest.raises(IntegrityError), transaction.atomic():
        PurgeRun.objects.create(ref=ref, **values)
    exported = PurgeRun.objects.create(ref=ref, **run_values("EXPORTED", starter.pk))
    with pytest.raises(IntegrityError), transaction.atomic():
        PurgeRun.objects.filter(pk=exported.pk).update(**values)
    if who != "starter":
        approve(other, ref)
        PurgeRun.objects.filter(pk=exported.pk).update(**values)


# --- L-1: an already purged account ------------------------------------------------------------------------


def test_l1_a_purged_account_cannot_accept_a_challenge():
    world = ChallengeWorld()
    world.pool(definition())
    who, row = world.assigned()
    stale = Account.objects.get(pk=who.pk)  # the request that passed its session check before the purge
    pseudonymise(who)
    for act in (participation.accept, participation.reject):
        with pytest.raises(AccountPurged):
            act(account=stale, ref=row.ref, correlation_id=cid())
    assert reload(row).state == S.ASSIGNED
    assert not AuditLog.objects.filter(action="challenge.accepted").exists()


def test_l1_a_purged_account_cannot_submit_evidence():
    world = ChallengeWorld()
    world.pool(definition(verification_method="EVIDENCE_REVIEWED", requires_evidence=True))
    who, row = world.assigned()
    world.act(who, row, "accept")
    stale = Account.objects.get(pk=who.pk)
    pseudonymise(who)
    with pytest.raises(AccountPurged):
        submissions.submit(account=stale, ref=row.ref, checked=(), correlation_id=cid())
    assert not StoredFile.objects.filter(purpose=FilePurpose.CHALLENGE_EVIDENCE).exists()
    assert Account.objects.get(pk=who.pk).state == AccountState.ACTIVE


# --- the migration ------------------------------------------------------------------------------------------


def guard_triggers() -> list[tuple[str, str]]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname, pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal ORDER BY 1, 2"
        )
        return cursor.fetchall()


def test_the_migration_reverses_and_applies_again():
    after = guard_triggers()
    MigrationExecutor(connection).migrate([("privacy", "0002_review_fixes")])
    before = dict(guard_triggers())
    assert "privacy_purgerun_approval" not in before
    assert "BEFORE INSERT OR UPDATE" in before["sidequest_attempt_guard"]
    assert "BEFORE DELETE OR UPDATE" in before["registrations_team_guard"]
    MigrationExecutor(connection).migrate([("privacy", "0003_purge_only_guards")])
    assert guard_triggers() == after


def test_the_migration_is_not_reversed_while_a_run_exists():
    purge_run("EXPORTED", person().pk)
    migration = importlib.import_module("apps.privacy.migrations.0003_purge_only_guards").Migration
    reverse = migration.operations[-1].reverse_code  # last in the list, so first in reverse
    with pytest.raises(RuntimeError, match="holds rows"):
        reverse(None, SimpleNamespace(connection=connection))
