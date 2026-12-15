# ruff: noqa: S101, S106, E501
"""4.8c flags, evidence uploads, post-reward resolutions and notes (FR-SQ-39..49, FR-DATA-10, FR-RBAC-10..12,
AT-SQ-22, 25, 26, 27, 29, AT-RBAC-08, 09, AT-SEC-06)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.events import service as event_service
from apps.events import staff as event_staff
from apps.files.models import FilePurpose, StoredFile
from apps.sidequest import configuration, evidence
from apps.sidequest.models import (
    Attempt,
    AttemptState,
    FlagResolution,
    ProctorFlag,
    ReversalDue,
    SideQuestSettings,
)
from tests.access.helpers import make_grant
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import attempt_for, csrf, row_for, upload
from tests.sidequest.world import LAB, call, person, signed_in

pytestmark = pytest.mark.django_db

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"EXIF_METADATA_KEEP" + b"\x00" * 64
JPEG_BYTES = b"\xff\xd8\xff\xe1\x00\x10Exif\x00\x00\x00" + b"\x00" * 32
PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n"


def _submitted(world, *, with_first: bool = False):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    r = upload(signed_in(world.sqm), world.session.ref, xb.result_file([row_for(world, attempt, p)]))
    assert r.status_code == 201
    return p, Attempt.objects.get(pk=attempt.pk)


def _flag_multipart(api, ref: str, *, obs: str = "PHONE", reason: str = "Phone visible", files=(), **fields):
    body = {"observation": obs, "reason": reason, **fields}
    if files:
        body["evidence"] = list(files)
    return api.client.post(f"{LAB}/attempts/{ref}/flag", body, HTTP_X_CSRFTOKEN=csrf(api))


@pytest.mark.srs("AT-SQ-22", "FR-SQ-39", "FR-SQ-40")
def test_flag_records_observation_recommendation_evidence_and_moves_to_flagged(world, private_media):
    p, attempt = _submitted(world)
    world.proctor(world.volunteer, session=True)
    vol = signed_in(world.volunteer)

    img = SimpleUploadedFile("cam.jpg", PNG_BYTES, content_type="image/png")
    r = _flag_multipart(
        vol,
        attempt.ref,
        obs="SECOND_PERSON",
        reason="Two people",
        files=[img],
        recommended_outcome="DISQUALIFY",
    )
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["attempt"]["state"] == AttemptState.FLAGGED
    assert body["flag"]["observation"] == "SECOND_PERSON"
    assert body["flag"]["recommended_outcome"] == "DISQUALIFY"
    assert body["evidence_count"] == 1

    flag = ProctorFlag.objects.get(ref=body["flag"]["ref"])
    assert not flag.is_post_reward
    # Unresolved flag with no reward entry
    assert Attempt.objects.get(pk=attempt.pk).reward_entry_id is None


@pytest.mark.srs("AT-SQ-25", "FR-SQ-1", "FR-RBAC-12")
def test_clean_result_never_overrides_a_valid_flag(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=False)  # still STARTED
    world.proctor(world.volunteer, session=True)
    vol = signed_in(world.volunteer)

    r = call(
        vol, "POST", f"{LAB}/attempts/{attempt.ref}/flag", {"observation": "PHONE", "reason": "Holding phone"}
    )
    assert r.status_code == 201
    flagged = Attempt.objects.get(pk=attempt.pk)
    assert flagged.state == AttemptState.FLAGGED
    assert flagged.completed_at is not None  # set on leaving STARTED, freeing terminal

    up = upload(signed_in(world.sqm), world.session.ref, xb.result_file([row_for(world, flagged, p)]))
    assert up.status_code == 201
    assert up.json()["rows"][0]["check_failed"] == "FLAGGED_ATTEMPT"
    reloaded = Attempt.objects.get(pk=attempt.pk)
    assert reloaded.state == AttemptState.FLAGGED
    assert reloaded.result_row_id is not None


@pytest.mark.srs("AT-SQ-29", "FR-DATA-10", "FR-RBAC-10", "FR-RBAC-11", "AT-RBAC-08", "AT-RBAC-09")
def test_proctor_flag_is_append_only_cannot_be_edited_or_disqualified_by_proctor(world):
    p, attempt = _submitted(world)
    world.proctor(world.volunteer, session=True)
    vol = signed_in(world.volunteer)

    r = call(
        vol, "POST", f"{LAB}/attempts/{attempt.ref}/flag", {"observation": "OTHER", "reason": "Suspicious"}
    )
    assert r.status_code == 201
    flag_ref = r.json()["flag"]["ref"]

    # Proctor cannot edit/delete flag (404/405: no update route) and cannot disqualify via review/resolve (403)
    assert call(vol, "PATCH", f"{LAB}/flags/{flag_ref}", {"reason": "Edit"}).status_code in (404, 405)
    assert (
        call(
            vol,
            "POST",
            f"{LAB}/attempts/{attempt.ref}/review",
            {"decision": "DISQUALIFY", "notes": "x", "version": 1},
        ).status_code
        == 403
    )
    assert (
        call(
            vol, "POST", f"{LAB}/flags/{flag_ref}/resolve", {"resolution": "DISQUALIFY", "reason": "x"}
        ).status_code
        == 403
    )

    # FR-RBAC-10 metadata recorded on audit row
    audit = AuditLog.objects.filter(action=AuditAction.SIDEQUEST_FLAG_RAISED, target_id=flag_ref).get()
    assert audit.reason == "Suspicious"
    assert audit.event_ref == world.event.ref
    assert audit.terminal_ref == attempt.terminal_assigned.code
    assert audit.actor_permission == "PROCTOR"
    assert audit.metadata["attempt_ref"] == attempt.ref
    assert audit.metadata["session_ref"] == world.session.ref


@pytest.mark.srs("FR-SQ-40", "AT-SQ-22")
def test_flag_attempt_capability_and_scope_matrix(world):
    _, attempt = _submitted(world)
    other_event = event_service.create_event(
        {"title": "Other", "slug": f"other-{uuid.uuid4().hex[:6]}", "requires_sidequest_linkage": True},
        actor=world.admin,
        correlation_id=uuid.uuid4(),
    )

    # Role-only EC gets 403; EC assigned to a DIFFERENT event gets 403
    ec = person(Role.EVENT_COORDINATOR)
    assert (
        call(
            signed_in(ec),
            "POST",
            f"{LAB}/attempts/{attempt.ref}/flag",
            {"observation": "PHONE", "reason": "no scope"},
        ).status_code
        == 403
    )
    event_staff.assign(other_event.pk, account_id=ec.pk, actor=world.admin, correlation_id=uuid.uuid4())
    assert (
        call(
            signed_in(ec),
            "POST",
            f"{LAB}/attempts/{attempt.ref}/flag",
            {"observation": "PHONE", "reason": "wrong event"},
        ).status_code
        == 403
    )

    # Each of (PROCTOR, SIDEQUEST_REVIEW, event assignment) alone grants 201 for Coordinator
    ec_proctor = person(Role.EVENT_COORDINATOR)
    world.proctor(ec_proctor, session=True)
    assert (
        call(
            signed_in(ec_proctor),
            "POST",
            f"{LAB}/attempts/{attempt.ref}/flag",
            {"observation": "PHONE", "reason": "via proctor"},
        ).status_code
        == 201
    )

    ec_review = person(Role.EVENT_COORDINATOR)
    make_grant(ec_review, world.admin, "SIDEQUEST_REVIEW", scope_event=world.event)
    assert (
        call(
            signed_in(ec_review),
            "POST",
            f"{LAB}/attempts/{attempt.ref}/flag",
            {"observation": "OTHER", "reason": "via review"},
        ).status_code
        == 201
    )

    ec_assigned = person(Role.EVENT_COORDINATOR)
    event_staff.assign(
        world.event.pk, account_id=ec_assigned.pk, actor=world.admin, correlation_id=uuid.uuid4()
    )
    assert (
        call(
            signed_in(ec_assigned),
            "POST",
            f"{LAB}/attempts/{attempt.ref}/flag",
            {"observation": "SWAPPED_SEATS", "reason": "via assign"},
        ).status_code
        == 201
    )

    # Volunteer with no PROCTOR gets 403 (cannot hold assignment/SIDEQUEST_REVIEW to flag)
    vol_plain = person(Role.VOLUNTEER)
    event_staff.assign(
        world.event.pk, account_id=vol_plain.pk, actor=world.admin, correlation_id=uuid.uuid4()
    )
    assert (
        call(
            signed_in(vol_plain),
            "POST",
            f"{LAB}/attempts/{attempt.ref}/flag",
            {"observation": "PHONE", "reason": "vol assigned"},
        ).status_code
        == 403
    )


@pytest.mark.srs("FR-SEC-1", "AT-SEC-06")
def test_evidence_upload_signature_limit_attachment_download_and_orphan_cleanup(world, private_media):
    _, attempt = _submitted(world)
    world.proctor(world.volunteer, session=True)
    vol = signed_in(world.volunteer)
    sqm = signed_in(world.sqm)

    # Hostile executable/wrong magic refused, nothing stored
    bad = SimpleUploadedFile("bad.jpg", b"MZ\x90\x00not_image", content_type="image/jpeg")
    r_bad = _flag_multipart(vol, attempt.ref, files=[bad])
    assert r_bad.status_code == 400 and r_bad.json()["reason"] == "FILE_TYPE_REFUSED"
    assert StoredFile.objects.filter(purpose=FilePurpose.SQ_EVIDENCE).count() == 0

    # > 3 files refused
    too_many = [SimpleUploadedFile(f"e{i}.png", PNG_BYTES, content_type="image/png") for i in range(4)]
    assert _flag_multipart(vol, attempt.ref, files=too_many).status_code == 400
    assert StoredFile.objects.filter(purpose=FilePurpose.SQ_EVIDENCE).count() == 0

    # Size limit enforced (413)
    SideQuestSettings.objects.filter(pk=1).update(evidence_max_bytes=16)
    r_big = _flag_multipart(
        vol, attempt.ref, files=[SimpleUploadedFile("big.pdf", PDF_BYTES, content_type="application/pdf")]
    )
    assert r_big.status_code == 413
    assert StoredFile.objects.filter(purpose=FilePurpose.SQ_EVIDENCE).count() == 0
    SideQuestSettings.objects.filter(pk=1).update(evidence_max_bytes=5 * 1024 * 1024)

    # Valid JPEG + PDF preserved byte-for-byte without metadata stripping
    files_ok = [
        SimpleUploadedFile("a.jpg", JPEG_BYTES, content_type="image/jpeg"),
        SimpleUploadedFile("b.pdf", PDF_BYTES, content_type="application/pdf"),
    ]
    r_ok = _flag_multipart(vol, attempt.ref, files=files_ok)
    assert r_ok.status_code == 201
    ev_refs = r_ok.json()["flag"]["evidence_refs"]
    assert len(ev_refs) == 2

    # Proctor cannot download evidence (`VIEW_EVIDENCE` excludes Volunteers)
    assert call(vol, "GET", f"{LAB}/evidence/{ev_refs[0]}").status_code == 403
    # Reviewer downloads unmodified bytes as safe attachment + audited
    dl = call(sqm, "GET", f"{LAB}/evidence/{ev_refs[0]}")
    assert dl.status_code == 200 and dl.content == JPEG_BYTES
    assert 'attachment; filename="evidence-' in dl["Content-Disposition"]
    assert dl["X-Content-Type-Options"] == "nosniff"
    assert "sandbox" in dl["Content-Security-Policy"]
    assert AuditLog.objects.filter(
        action=AuditAction.SIDEQUEST_EVIDENCE_VIEWED, target_id=ev_refs[0]
    ).exists()

    # Orphan cleanup leaves referenced files alone and cleans >24h unreferenced ones
    import io

    from apps.files import service as files_service

    orphan = files_service.store(
        FilePurpose.SQ_EVIDENCE, io.BytesIO(PNG_BYTES), detected_type="png", owner=world.volunteer
    )
    assert evidence.cleanup_orphan_evidence(now=timezone.now() + timedelta(hours=25)) == 1
    assert StoredFile.objects.get(pk=orphan.pk).deleted_at is not None
    assert StoredFile.objects.get(ref=ev_refs[0]).deleted_at is None


@pytest.mark.srs("AT-SQ-26", "AT-SQ-27", "FR-SQ-47", "FR-SQ-48", "FR-SQ-49", "FR-SQ-41")
def test_post_decided_flags_and_resolution_matrix(world):
    configuration.update_settings(
        actor=world.admin,
        changes={"first_completion_reward_coins": 25},
        version=SideQuestSettings.objects.get(pk=1).version,
        correlation_id=uuid.uuid4(),
    )
    sqm = signed_in(world.sqm)
    admin = signed_in(world.admin)
    world.proctor(world.volunteer, session=True)
    vol = signed_in(world.volunteer)

    # 1) REWARDED -> post-reward flag -> DISMISS preserves REWARDED
    _, rewarded = _submitted(world)
    assert (
        call(
            sqm,
            "POST",
            f"{LAB}/attempts/{rewarded.ref}/review",
            {"decision": "APPROVE", "version": rewarded.version},
        ).status_code
        == 200
    )
    f1 = call(
        vol, "POST", f"{LAB}/attempts/{rewarded.ref}/flag", {"observation": "PHONE", "reason": "Late catch"}
    ).json()["flag"]["ref"]
    assert Attempt.objects.get(pk=rewarded.pk).state == AttemptState.REWARDED
    assert (
        call(
            admin, "POST", f"{LAB}/flags/{f1}/resolve", {"resolution": "DISMISS", "reason": "Verified OK"}
        ).status_code
        == 200
    )
    assert Attempt.objects.get(pk=rewarded.pk).state == AttemptState.REWARDED

    # 2) Post-reward flag resolved with DISQUALIFY -> DISQUALIFIED + ReversalDue per entry
    p2, rewarded2 = _submitted(world)
    assert (
        call(
            sqm,
            "POST",
            f"{LAB}/attempts/{rewarded2.ref}/review",
            {"decision": "APPROVE", "version": rewarded2.version},
        ).status_code
        == 200
    )
    assert Attempt.objects.get(pk=rewarded2.pk).is_first_completion is True
    f2 = call(
        vol,
        "POST",
        f"{LAB}/attempts/{rewarded2.ref}/flag",
        {"observation": "OUTSIDE_ASSISTANCE", "reason": "Cheated"},
    ).json()["flag"]["ref"]
    res = call(
        sqm, "POST", f"{LAB}/flags/{f2}/resolve", {"resolution": "DISQUALIFY", "reason": "Video confirmed"}
    )
    assert res.status_code == 200
    assert res.json()["attempt"]["state"] == AttemptState.DISQUALIFIED
    assert len(res.json()["reversals_due"]) == 2  # tier + first completion entries
    assert ReversalDue.objects.filter(attempt=rewarded2).count() == 2

    # 3) Flag on already-DISQUALIFIED attempt + DISMISS or DISQUALIFY closes flag cleanly
    f3 = call(
        vol, "POST", f"{LAB}/attempts/{rewarded2.ref}/flag", {"observation": "OTHER", "reason": "Extra note"}
    ).json()["flag"]["ref"]
    assert (
        call(
            sqm, "POST", f"{LAB}/flags/{f3}/resolve", {"resolution": "DISQUALIFY", "reason": "Already DQ"}
        ).status_code
        == 200
    )
    assert FlagResolution.objects.filter(flag__ref=f3).exists()

    # 4) Resolve refused on undecided attempt
    _, undecided = _submitted(world)
    f4 = call(
        vol, "POST", f"{LAB}/attempts/{undecided.ref}/flag", {"observation": "PHONE", "reason": "Open"}
    ).json()["flag"]["ref"]
    assert (
        call(sqm, "POST", f"{LAB}/flags/{f4}/resolve", {"resolution": "DISMISS", "reason": "x"}).json()[
            "reason"
        ]
        == "ATTEMPT_UNDECIDED"
    )

    # 5) Notes added cleanly without leaking note body in audit metadata (SD-88)
    r_note = call(
        sqm,
        "POST",
        f"{LAB}/attempts/{undecided.ref}/notes",
        {"kind": "NOTE", "text": "Confidential text with Student Name"},
    )
    assert r_note.status_code == 201
    note_audit = AuditLog.objects.filter(action=AuditAction.SIDEQUEST_NOTE_ADDED).latest("pk")
    assert "Student Name" not in str(note_audit.metadata)
