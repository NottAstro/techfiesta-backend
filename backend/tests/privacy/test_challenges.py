# ruff: noqa: F811  (the `ready` fixture is imported from the export-flow tests)
"""4.15b against the 4.9 challenge tables: evidence files are deleted, records are kept, and an unfinished
challenge blocks its participant. Synthetic data only, in the isolated test database."""

from __future__ import annotations

import io
import uuid

import pytest

from apps.accounts.models import Account, AccountState
from apps.challenges import purge_hooks as hooks
from apps.challenges import submissions, verification
from apps.challenges.models import AssignmentState as S
from apps.challenges.models import ChallengeAssignment, ChallengeEvidence
from apps.core.errors import ApiError
from apps.files import purge_hooks as file_hooks
from apps.files import service as files
from apps.files.models import FilePurpose, StoredFile
from apps.privacy import engine, inventory, service
from apps.sidequest import clock
from tests.challenges.assignment_world import ChallengeWorld, cid, definition, reload
from tests.content import test_content_images_fixtures as images
from tests.privacy.helpers import person
from tests.privacy.test_export_flow import BASE, made, ready  # noqa: F401
from tests.privacy.test_purge_engine import begin, drain, purged_ids, start_body
from tests.sidequest.world import ist, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")]


@pytest.fixture(autouse=True)
def at(monkeypatch):
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 0))


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


def under_review(world):
    """A participant with one evidence file waiting for a reviewer."""
    world.pool(definition(verification_method="EVIDENCE_REVIEWED", requires_evidence=True))
    who, row = world.assigned()
    world.act(who, row, "accept")
    api = signed_in(who)
    stream = io.BytesIO(images.png_plain())
    stream.name = "proof.png"
    done = api.client.post(
        f"/api/challenges/{row.ref}/evidence",
        {"evidence": [stream]},
        format="multipart",
        HTTP_X_CSRFTOKEN=api.client.cookies["csrftoken"].value,
    )
    assert done.status_code == 201, done.content
    return who, reload(row)


def decide(world, row, decision="COMPLETE"):
    verification.verify(
        actor=world.sqm, ref=row.ref, decision=decision, reason="Checked", correlation_id=cid()
    )
    return reload(row)


def spare_file(owner) -> StoredFile:
    """An evidence file no submission names (a submission that crashed)."""
    return files.store(
        FilePurpose.CHALLENGE_EVIDENCE, io.BytesIO(images.png_plain()), detected_type="png", owner=owner
    )


def test_every_challenge_table_is_classified_and_none_is_still_planned():
    assert inventory.problems() == []
    for name in ("ChallengeTrigger", "ChallengeAssignment", "ChallengeConditionSignal", "ChallengeEvidence"):
        expected = inventory.PURGE if name == "ChallengeAssignment" else inventory.KEEP  # decision 33
        assert inventory.INVENTORY[f"challenges.{name}"].kind == expected
    assert not [k for k, v in inventory.INVENTORY.items() if k.startswith("challenges.") and v.planned]
    assert "PLANNED" not in inventory.FILE_STORES["CHALLENGE_EVIDENCE"]


def test_a_run_deletes_the_evidence_bytes_and_keeps_the_records(request):
    world = ChallengeWorld()
    who, row = under_review(world)
    row = decide(world, row)
    spare = spare_file(who)
    stored = list(StoredFile.objects.filter(purpose=FilePurpose.CHALLENGE_EVIDENCE).order_by("pk"))
    assert len(stored) == 2

    api, run = made(request.getfixturevalue("ready"))
    preview = api.post(f"{BASE}/purge/preview", {}).json()
    assert preview["files"]["CHALLENGE_EVIDENCE"]["files"] == 2
    people = service.export.population().count()
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, people))
    assert answer.status_code == 202, answer.content
    run.refresh_from_db()
    run = drain(begin(run))

    assert run.state == "COMPLETED", (run.state, run.halt_cause)
    assert who.pk in purged_ids()
    for item in stored:
        item.refresh_from_db()
        assert item.deleted_at is not None
        assert not file_hooks.bytes_exist(item.storage_name)
    assert spare.pk in {item.pk for item in stored}
    assert ChallengeEvidence.objects.count() == 1
    assert ChallengeAssignment.objects.get(pk=row.pk).state == S.REWARDED
    with pytest.raises(ApiError) as caught:
        submissions.view(actor=world.sqm, ref=row.ref, file_ref=stored[0].ref, correlation_id=uuid.uuid4())
    assert caught.value.status == 404


def test_the_handler_reaches_named_and_unnamed_files_and_reports_residue():
    world = ChallengeWorld()
    who, _ = under_review(world)
    spare = spare_file(who)
    assert hooks.participant_files([who.pk]).count() == 2
    assert hooks.has_residue(who.pk) and engine._has_residue(who.pk)
    StoredFile.objects.filter(purpose=FilePurpose.CHALLENGE_EVIDENCE).exclude(pk=spare.pk).update(
        deleted_at=clock.instant()
    )
    assert hooks.has_residue(who.pk)
    assert not hooks.participant_files([world.sqm.pk]).exists()


def test_evidence_of_someone_outside_the_run_does_not_hold_it_up(request):
    gates_open = request.getfixturevalue("ready")
    person()
    api, run = made(gates_open)
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/start", start_body(run, 1))
    assert answer.status_code == 202, answer.content
    run.refresh_from_db()
    run = begin(run)
    outsider = spare_file(person())  # an account newer than the run's snapshot
    run = drain(run)
    assert run.state == "COMPLETED", (run.state, run.halt_cause)
    outsider.refresh_from_db()
    assert outsider.deleted_at is None


def test_an_unfinished_challenge_blocks_until_it_is_decided():
    world = ChallengeWorld()
    who, row = under_review(world)
    assert service.blockers([who.pk]) == {"OPEN_CHALLENGE": {who.pk}}
    decide(world, row, "FAIL")
    assert "OPEN_CHALLENGE" not in service.blockers([who.pk])


def test_an_offered_challenge_does_not_block_and_an_accepted_one_does():
    world = ChallengeWorld()
    world.pool(definition())
    who, row = world.assigned()
    assert "OPEN_CHALLENGE" not in service.blockers([who.pk])
    world.act(who, row, "accept")
    assert service.blockers([who.pk])["OPEN_CHALLENGE"] == {who.pk}


def test_a_completed_challenge_blocks_only_while_its_reward_can_still_be_posted():
    world = ChallengeWorld()
    who, row = under_review(world)
    Account.objects.filter(pk=who.pk).update(state=AccountState.SUSPENDED)
    row = decide(world, row)
    assert row.state == S.COMPLETED  # the reward is blocked for an account that is not active (CL-11)
    assert "OPEN_CHALLENGE" not in service.blockers([who.pk])
    Account.objects.filter(pk=who.pk).update(state=AccountState.ACTIVE)
    assert service.blockers([who.pk])["OPEN_CHALLENGE"] == {who.pk}
