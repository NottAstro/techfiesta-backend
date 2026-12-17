# ruff: noqa: E501
"""4.9c: the evidence submission, its review and view, the refusals and the orphan cleanup (FR-CHL-22;
AT-CHL-18; CL-16, CL-20, CL-22, CL-24)."""

from __future__ import annotations

import io
import pathlib
import re
import uuid
from datetime import timedelta

import pytest
from django.conf import settings
from django.conf import settings as settings_module
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, transaction
from rest_framework.test import APIClient

from apps.accounts.models import Account, AccountState, Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.challenges import submissions, verification, verify
from apps.challenges.models import AssignmentState as S
from apps.challenges.models import ChallengeEvidence
from apps.core.errors import ApiError
from apps.files import service as files
from apps.files.models import FilePurpose, StoredFile
from apps.sidequest import clock
from tests.challenges.assignment_world import ChallengeWorld, cid, definition, entries_of, reload
from tests.content import test_content_images_fixtures as images
from tests.festival.fest_helpers import make_account
from tests.sidequest.world import ist, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-CHL-22", "AT-CHL-18", scope="infrastructure")]


@pytest.fixture(autouse=True)
def at(monkeypatch):
    state = {"moment": ist(1, 10, 0)}
    monkeypatch.setattr(clock, "instant", lambda: state["moment"])

    def move(moment):
        state["moment"] = moment

    return move


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private-media")


@pytest.fixture
def world(db):
    return ChallengeWorld()


def accepted(world, **over):
    terms = {"verification_method": "EVIDENCE_REVIEWED", "requires_evidence": True, **over}
    world.pool(definition(**terms))
    who, row = world.assigned()
    world.act(who, row, "accept")
    return who, reload(row)


def upload(who, row, parts, *, field="evidence", extra=None, csrf=True, api=None):
    api = api or signed_in(who)
    body = dict(extra or {})
    named = []
    for index, data in enumerate(parts):
        stream = io.BytesIO(data)
        stream.name = f"p{index}.png"
        named.append(stream)
    body[field] = named
    headers = {}
    if csrf:
        headers["HTTP_X_CSRFTOKEN"] = api.client.cookies[settings.CSRF_COOKIE_NAME].value
    return api.client.post(f"/api/challenges/{row.ref}/evidence", body, format="multipart", **headers)


def stored_files():
    return StoredFile.objects.filter(purpose=FilePurpose.CHALLENGE_EVIDENCE)


def view(actor, row, file_ref):
    return submissions.view(actor=actor, ref=row.ref, file_ref=file_ref, correlation_id=cid())


def test_evidence_goes_under_review_once_and_a_reviewer_completes_it(world, at):
    who, row = accepted(world)
    photo = images.jpeg(head=(images.exif(orientation=6, gps=True),))
    done = upload(who, row, [photo, images.png_plain()])
    assert done.status_code == 201, done.content
    assert done.json()["challenge"]["state"] == "UNDER_REVIEW"
    assert not done.json()["challenge"]["can_reject"]
    row = reload(row)
    assert row.evidence_ref.startswith("CE-") and row.evidence_submitted_at
    first, second = stored_files().order_by("pk")
    assert b"GPSMARK" not in files.read_verified(first)
    assert upload(who, row, [images.png_plain()]).status_code == 409
    assert stored_files().count() == 2
    audit_row = AuditLog.objects.get(action=AuditAction.CHALLENGE_EVIDENCE_SUBMITTED)
    assert [f["ref"] for f in audit_row.metadata["files"]] == [first.ref, second.ref]

    stored, data = view(world.sqm, row, first.ref)
    assert data == files.read_verified(first) and stored.pk == first.pk
    assert AuditLog.objects.filter(action=AuditAction.CHALLENGE_EVIDENCE_VIEWED).count() == 1
    for role in (Role.COIN_MANAGER, Role.VOLUNTEER, Role.EVENT_COORDINATOR, Role.PARTICIPANT):
        with pytest.raises(ApiError) as caught:
            view(make_account(role), row, first.ref)
        assert caught.value.status == (404 if role == Role.EVENT_COORDINATOR else 403), role
    with pytest.raises(ApiError) as caught:
        view(world.sqm, row, "SF-00000000")
    assert caught.value.status == 404

    # a submission made in time may be judged after the deadline (CL-12)
    at(row.completion_deadline + timedelta(hours=1))
    verification.verify(
        actor=world.sqm, ref=row.ref, decision="COMPLETE", reason="Clear photo", correlation_id=cid()
    )
    row = reload(row)
    assert row.state == S.REWARDED and entries_of(row) == [("CHALLENGE_REWARD", 8)]
    assert verify.problems() == []
    call_command("challenges_verify", stdout=io.StringIO())


def test_refused_uploads_keep_nothing(world, at):
    who, row = accepted(world)
    png = images.png_plain()
    for parts, extra, status in (
        ([], None, 400),
        ([png] * 4, None, 400),
        ([png, b"%PDF-1.7 synthetic"], None, 400),
        ([png], {"note": "x"}, 400),
    ):
        done = upload(who, row, parts, extra=extra)
        assert done.status_code == status, done.content
    assert upload(who, row, [png], field="file").status_code == 400
    assert upload(who, row, [png], csrf=False).status_code == 403
    stranger = world.registered()
    assert upload(stranger, row, [png]).status_code == 404
    anonymous = APIClient().post(f"/api/challenges/{row.ref}/evidence", {}, format="multipart")
    assert anonymous.status_code in (401, 403)
    at(row.completion_deadline)
    done = upload(who, row, [png])
    assert done.status_code == 409 and done.json()["code"] == "CHALLENGE_DEADLINE_PASSED"
    at(ist(1, 10, 0))
    session = signed_in(who)
    Account.objects.filter(pk=who.pk).update(state=AccountState.SUSPENDED)
    assert upload(who, row, [png], api=session).status_code in (401, 403)
    assert stored_files().count() == 0 and reload(row).state == S.COMPLETION_PENDING


def test_a_staff_verified_challenge_takes_no_evidence(world):
    who, row = accepted(world, verification_method="STAFF_VERIFIED", requires_evidence=False)
    assert upload(who, row, [images.png_plain()]).status_code == 409
    assert stored_files().count() == 0


def test_a_fault_after_storing_discards_the_bytes(world, monkeypatch, settings):
    who, row = accepted(world)
    monkeypatch.setattr(submissions.refs, "draw", lambda _prefix: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        submissions.submit(
            account=who,
            ref=row.ref,
            checked=(images_checked(),),
            correlation_id=uuid.uuid4(),
        )
    kept = [p for p in pathlib.Path(settings.PRIVATE_MEDIA_ROOT).rglob("*") if p.is_file()]
    assert not any("CHALLENGE_EVIDENCE" in str(p) for p in kept)
    assert stored_files().count() == 0 and ChallengeEvidence.objects.count() == 0


def images_checked():
    from apps.challenges import evidence

    return evidence.validate_parts([images.png_plain()], cap=1024 * 1024)[0]


def test_evidence_is_append_only_and_a_changed_file_is_reported(world):
    who, row = accepted(world)
    assert upload(who, row, [images.png_plain()]).status_code == 201
    link = ChallengeEvidence.objects.get()
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        ChallengeEvidence.objects.filter(pk=link.pk).update(position=2)
    with pytest.raises(DatabaseError, match="recorded once"), transaction.atomic():
        type(row).objects.filter(pk=row.pk).update(evidence_ref="CE-00000000")
    path = files.private_storage().path(link.stored_file.storage_name)
    with open(path, "ab") as handle:
        handle.write(b"x")
    assert len(verify.problems()) == 1
    with pytest.raises(CommandError):
        call_command("challenges_verify", stdout=io.StringIO())


def test_the_cleanup_removes_only_old_unreferenced_files(world):
    who, row = accepted(world)
    assert upload(who, row, [images.png_plain()]).status_code == 201
    with transaction.atomic():
        orphan = files.store(
            FilePurpose.CHALLENGE_EVIDENCE, io.BytesIO(b"x" * 10), detected_type="png", owner=who
        )
    later = orphan.created_at + submissions.ORPHAN_MAX_AGE
    assert submissions.cleanup_orphans(now=later - timedelta(seconds=1)) == 0
    assert submissions.cleanup_orphans(now=later + timedelta(minutes=1)) == 1
    assert StoredFile.objects.get(pk=orphan.pk).deleted_at is not None
    assert stored_files().filter(deleted_at__isnull=True).count() == 1


EXECUTABLES = {
    "windows": b"MZ\x90\x00\x03\x00\x00\x00synthetic-executable",
    "elf": b"\x7fELF\x02\x01\x01\x00synthetic-executable",
    "shell": b"#!/bin/sh\necho synthetic\n",
    "php": b"<?php echo 'synthetic'; ?>",
    "svg": b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
    "html": b"<!doctype html><script>alert(1)</script>",
}


def _on_disk(root) -> list:
    base = pathlib.Path(root)
    return [p for p in base.rglob("*") if p.is_file() and "CHALLENGE_EVIDENCE" in p.parts]


def _upload_named(who, row, data: bytes, filename: str, content_type: str):
    api = signed_in(who)
    token = api.client.cookies[settings_module.CSRF_COOKIE_NAME].value
    part = SimpleUploadedFile(filename, data, content_type=content_type)
    return api.client.post(
        f"/api/challenges/{row.ref}/evidence",
        {"evidence": [part]},
        format="multipart",
        HTTP_X_CSRFTOKEN=token,
    )


@pytest.mark.srs("AT-SEC-06")
@pytest.mark.parametrize("kind", sorted(EXECUTABLES))
def test_executable_content_is_refused_as_challenge_evidence_whatever_it_is_called(world, settings, kind):
    """Both the name and the declared type say PNG; the bytes decide. Nothing is stored."""
    who, row = accepted(world)
    done = _upload_named(who, row, EXECUTABLES[kind], "proof.png", "image/png")
    assert done.status_code == 400, done.content
    assert stored_files().count() == 0 and ChallengeEvidence.objects.count() == 0
    assert _on_disk(settings.PRIVATE_MEDIA_ROOT) == [] and reload(row).state == S.COMPLETION_PENDING


@pytest.mark.srs("AT-SEC-07", "AT-SEC-06")
def test_the_stored_evidence_name_is_system_generated_and_an_appended_script_is_dropped(world, settings):
    who, row = accepted(world)
    polyglot = images.png_plain() + b"<?php echo 'SCRIPTMARK'; ?>"

    done = _upload_named(who, row, polyglot, "../../UPLOADNAME.php", "application/x-httpd-php")

    assert done.status_code == 201, done.content
    stored = stored_files().get()
    assert re.fullmatch(r"CHALLENGE_EVIDENCE/[0-9a-f]{32}\.png", stored.storage_name)
    (path,) = _on_disk(settings.PRIVATE_MEDIA_ROOT)
    assert path.name == stored.storage_name.split("/")[1]
    assert "uploadname" not in str(path).lower() and b"SCRIPTMARK" not in path.read_bytes()
    assert "uploadname" not in done.content.decode().lower()
    # private storage, outside the web root: no static or media URL reaches it
    root = pathlib.Path(settings.PRIVATE_MEDIA_ROOT).resolve()
    for public in (getattr(settings, "STATIC_ROOT", None), getattr(settings, "MEDIA_ROOT", None)):
        assert not public or not root.is_relative_to(pathlib.Path(public).resolve())
    assert APIClient().get(f"/media/{stored.storage_name}").status_code == 404
