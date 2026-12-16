# ruff: noqa: E501
# ruff: noqa: S101
"""Who may upload, how the bytes are received and what is kept (4.8b; AT-SQ-14; AT-SEC-06, 07; FR-SQ-28, 29,
33, 34; FR-SEC-1; the PROCTOR upload window, ED-C17, SQB-18)."""

from __future__ import annotations

import hashlib
import os

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.parsers import MultiPartParser

from apps.accounts import throttles
from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.events.models import EventStaffAssignment, StaffKind
from apps.files.models import StoredFile
from apps.sidequest import importing
from apps.sidequest.models import Attempt, AttemptState, ResultFile, ResultRow, SideQuestSettings
from apps.sidequest.uploads import CappedUploadHandler
from tests.access.helpers import make_grant, signed_in
from tests.accounts.auth_api import Api, account
from tests.sidequest import xlsx_build as xb
from tests.sidequest.import_world import RESULTS, attempt_for, csrf, row_for, upload
from tests.sidequest.world import LAB, call, key

pytestmark = pytest.mark.django_db


def stored_names(root) -> list[str]:
    base = os.path.join(root, "SQ_RESULT")
    return sorted(os.listdir(base)) if os.path.isdir(base) else []


def setup_row(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    return p, attempt, xb.result_file([row_for(world, attempt, p)])


class Spies:
    """Proof that a refused request never reached the multipart parser or the upload handler."""

    def __init__(self, monkeypatch):
        self.parsed = 0
        self.handled = 0
        real_parse, real_init = MultiPartParser.parse, CappedUploadHandler.__init__

        def parse(this, *a, **kw):
            self.parsed += 1
            return real_parse(this, *a, **kw)

        def init(this, *a, **kw):
            self.handled += 1
            return real_init(this, *a, **kw)

        monkeypatch.setattr(MultiPartParser, "parse", parse)
        monkeypatch.setattr(CappedUploadHandler, "__init__", init)


# --- who may upload -----------------------------------------------------------------------------------------


@pytest.mark.srs("AT-SQ-14", "FR-SQ-29", "AT-RBAC-03")
def test_a_participant_is_refused_before_the_body_is_parsed(world, monkeypatch):
    _, _, data = setup_row(world)
    spies = Spies(monkeypatch)
    for who in (world.registered(), account(role=Role.COIN_MANAGER), account(role=Role.VENDOR)):
        r = upload(signed_in(who), world.session.ref, data)
        assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN"
    assert (spies.parsed, spies.handled) == (0, 0)  # neither the parser nor the handler ran
    assert StoredFile.objects.count() == 0 and ResultFile.objects.count() == 0


def test_an_anonymous_upload_is_refused_without_parsing(world, monkeypatch):
    _, _, data = setup_row(world)
    spies = Spies(monkeypatch)
    api = Api()
    r = api.client.post(
        f"{RESULTS}/import",
        {"session": world.session.ref, "file": SimpleUploadedFile("r.xlsx", data)},
        HTTP_X_CSRFTOKEN=csrf(api),
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert r.status_code == 401 and (spies.parsed, spies.handled) == (0, 0)


def test_a_missing_csrf_header_is_refused_and_the_body_is_not_parsed(world, monkeypatch):
    _, _, data = setup_row(world)
    api = signed_in(world.sqm)
    spies = Spies(monkeypatch)
    r = api.client.post(
        f"{RESULTS}/import",
        {"session": world.session.ref, "file": SimpleUploadedFile("r.xlsx", data)},
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert r.status_code == 403 and r.json()["message"] == "CSRF verification failed."
    assert (spies.parsed, spies.handled) == (0, 0)


def test_a_form_field_csrf_token_is_not_accepted_on_this_route(world):
    """The check reads the header only: a token sent as a form field would need the body parsed first."""
    _, _, data = setup_row(world)
    api = signed_in(world.sqm)
    r = api.client.post(
        f"{RESULTS}/import",
        {
            "session": world.session.ref,
            "file": SimpleUploadedFile("r.xlsx", data),
            "csrfmiddlewaretoken": csrf(api),
        },
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert r.status_code == 403


def test_a_volunteer_with_no_proctor_grant_is_refused_before_the_body_is_parsed(world, monkeypatch):
    _, _, data = setup_row(world)
    spies = Spies(monkeypatch)
    for who in (world.volunteer, world.coordinator):
        assert upload(signed_in(who), world.session.ref, data).status_code == 403
    assert (spies.parsed, spies.handled) == (0, 0)


@pytest.mark.srs("FR-SQ-28", "FR-RBAC-3c")
def test_a_session_scoped_proctor_uploads_for_that_session_only(world):
    import uuid

    from apps.sidequest import configuration

    _, _, data = setup_row(world)
    world.proctor(session=True)
    api = signed_in(world.volunteer)
    r = upload(api, world.session.ref, data)
    assert r.status_code == 201, r.content
    audit = AuditLog.objects.filter(action="sidequest.result_applied").first()
    assert audit.actor_permission == "PROCTOR" and audit.event_ref == world.event.ref  # FR-RBAC-10
    other, _ = configuration.open_session(
        actor=world.sqm,
        activity_id=world.activity.pk,
        day_number=1,
        label="Lab B",
        correlation_id=uuid.uuid4(),
    )
    assert upload(api, other.ref, xb.result_file([])).status_code == 403


@pytest.mark.srs("SQB-18", "ED-C17")
def test_the_proctor_upload_window_a_session_scoped_grant_counts_for_the_window_after_close_only(world, at):
    _, _, data = setup_row(world)
    world.proctor(session=True)
    assert (
        call(signed_in(world.sqm), "POST", f"{LAB}/sessions/{world.session.ref}/close", {}).status_code == 200
    )
    api = signed_in(world.volunteer)
    at(1, 10, 5)  # within result_upload_window_minutes (10) of the close
    assert upload(api, world.session.ref, data).status_code == 201
    at(1, 10, 30)  # past the window: the grant no longer counts
    assert (
        upload(
            api, world.session.ref, xb.result_file([row_for(world, Attempt.objects.first(), world.volunteer)])
        ).status_code
        == 403
    )


def test_an_unscoped_proctor_may_still_upload_long_after_the_session_closed(world, at):
    _, _, data = setup_row(world)
    world.proctor()  # unscoped
    call(signed_in(world.sqm), "POST", f"{LAB}/sessions/{world.session.ref}/close", {})
    at(1, 16, 0)
    assert upload(signed_in(world.volunteer), world.session.ref, data).status_code == 201


def test_a_revoked_proctor_is_refused(world):
    _, _, data = setup_row(world)
    grant = world.proctor(session=True)
    from django.utils import timezone

    grant.revoked_at = timezone.now()
    grant.revoked_by = world.admin
    grant.save()
    assert upload(signed_in(world.volunteer), world.session.ref, data).status_code == 403


def test_a_coordinator_uploads_with_an_effective_assignment_to_the_event(world):
    _, _, data = setup_row(world)
    api = signed_in(world.coordinator)
    assert upload(api, world.session.ref, data).status_code == 403
    EventStaffAssignment.objects.create(
        event=world.event,
        account=world.coordinator,
        kind=StaffKind.EVENT_COORDINATOR,
        assigned_by=world.admin,
    )
    r = upload(api, world.session.ref, data)
    assert r.status_code == 201, r.content
    assert (
        AuditLog.objects.filter(action="sidequest.result_applied").first().actor_permission
        == "EVENT_ASSIGNMENT"
    )


def test_a_coordinator_with_a_proctor_grant_and_no_assignment_uploads(world):
    _, _, data = setup_row(world)
    world.proctor(world.coordinator, session=True)
    assert upload(signed_in(world.coordinator), world.session.ref, data).status_code == 201


def test_a_proctor_revoked_during_an_import_stops_at_the_next_row(world, monkeypatch):
    """The authority is re-checked under the locks on every row, not once."""
    from django.utils import timezone

    allow = SideQuestSettings.objects.filter(pk=1).update(default_daily_limit=1)
    assert allow == 1
    people = [world.registered() for _ in range(2)]
    attempts = [attempt_for(world, p, finish=True) for p in people]
    data = xb.result_file([row_for(world, a, p) for a, p in zip(attempts, people, strict=True)])
    grant = world.proctor(session=True)
    real = importing._apply_row
    calls = []

    def revoking(raw, **kw):
        calls.append(raw.row_number)
        if len(calls) == 2:
            grant.revoked_at, grant.revoked_by = timezone.now(), world.admin
            grant.save()
        return real(raw, **kw)

    monkeypatch.setattr(importing, "_apply_row", revoking)
    r = upload(signed_in(world.volunteer), world.session.ref, data)
    assert r.status_code == 403
    assert (
        ResultRow.objects.count() == 1 and Attempt.objects.filter(state=AttemptState.SUBMITTED).count() == 1
    )


# --- receiving the bytes ------------------------------------------------------------------------------------


@pytest.mark.srs("AT-SEC-06", "FR-SEC-1")
def test_an_oversized_upload_is_refused_when_declared_too_large_before_reading(world, monkeypatch):
    _, _, data = setup_row(world)
    SideQuestSettings.objects.filter(pk=1).update(result_file_max_bytes=1024)
    spies = Spies(monkeypatch)
    big = data + b"\x00" * 200_000
    r = upload(signed_in(world.sqm), world.session.ref, big)
    assert r.status_code == 413 and r.json()["reason"] == "FILE_TOO_LARGE"
    assert spies.parsed == 0  # refused on the declared length alone
    assert StoredFile.objects.count() == 0


def test_the_stream_is_stopped_at_the_cap_by_counting_the_bytes_as_they_arrive(world, monkeypatch):
    """The header lies low (a body inside the envelope allowance): the handler still stops the stream."""
    _, _, data = setup_row(world)
    SideQuestSettings.objects.filter(pk=1).update(result_file_max_bytes=100 * 1024)
    handlers = []
    real_init = CappedUploadHandler.__init__

    def init(this, *a, **kw):
        real_init(this, *a, **kw)
        handlers.append(this)

    monkeypatch.setattr(CappedUploadHandler, "__init__", init)
    big = b"PK\x03\x04" + b"\x00" * 160_000
    r = upload(signed_in(world.sqm), world.session.ref, big)
    assert r.status_code == 413 and r.json()["reason"] == "FILE_TOO_LARGE"
    handler = handlers[0]
    assert handler.exceeded and 100 * 1024 < handler.received < len(big)  # stopped before the end of the body
    assert StoredFile.objects.count() == 0


@pytest.mark.parametrize(
    "build",
    [
        lambda world, data: {"extra_fields": {"surprise": "1"}},
        lambda world, data: {"extra_fields": {"session": [world.session.ref, "LS-ABCD1234"]}},  # two values
        lambda world, data: {"extra_fields": {"file2": SimpleUploadedFile("b.xlsx", data)}},
    ],
)
def test_the_multipart_body_must_be_one_file_and_one_session(world, build):
    _, _, data = setup_row(world)
    r = upload(signed_in(world.sqm), world.session.ref, data, **build(world, data))
    assert r.status_code == 400 and r.json()["reason"] == "UPLOAD_SHAPE"
    assert StoredFile.objects.count() == 0


def test_a_file_under_another_field_name_is_refused(world):
    _, _, data = setup_row(world)
    api = signed_in(world.sqm)
    r = api.client.post(
        f"{RESULTS}/import",
        {"session": world.session.ref, "upload": SimpleUploadedFile("r.xlsx", data)},
        HTTP_X_CSRFTOKEN=csrf(api),
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert r.status_code == 400 and r.json()["reason"] == "UPLOAD_SHAPE"


def test_a_missing_or_malformed_session_is_a_400_or_404(world):
    _, _, data = setup_row(world)
    api = signed_in(world.sqm)
    assert upload(api, "not-a-ref", data).status_code == 400
    assert upload(api, "LS-ZZZZZZZZ", data).status_code == 404


# --- what is kept -------------------------------------------------------------------------------------------

HOSTILE = {
    "macro": lambda: xb.build([["x"]], extra={"xl/vbaProject.bin": b"\x00"}),
    "xlsm": lambda: xb.build(
        [["x"]], replace={"[Content_Types].xml": xb.CONTENT_TYPES.replace("sheet.main", "macroEnabled.main")}
    ),
    "dtd": lambda: xb.build(
        [], replace={"xl/worksheets/sheet1.xml": "<?xml version='1.0'?><!DOCTYPE a [<!ENTITY b 'c'>]><a/>"}
    ),
    "bomb": lambda: xb.bomb(size=50 * 1024 * 1024),
    "forged": lambda: xb.forge_declared_size(
        xb.bomb(size=50 * 1024 * 1024), "xl/worksheets/sheet1.xml", 1024
    ),
    "dde": lambda: xb.build([[("f", "x", "cmd|' /C calc'!A0")]]),
    "pdf": lambda: b"%PDF-1.7\n" + b"x" * 500,
    "exe": lambda: b"MZ" + b"\x00" * 500,
    "csv": lambda: b"handle,accuracy\na,1\n",
    "xls": lambda: b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 500,
    "polyglot": lambda: b"MZ" + xb.build([["x"]]),
    "external link": lambda: xb.build(
        [["x"]],
        extra={
            "xl/worksheets/_rels/sheet1.xml.rels": f'<Relationships xmlns="{xb.PKG_REL}"><Relationship Id="a" Type="x/hyperlink" Target="http://e.invalid" TargetMode="External"/></Relationships>'
        },
    ),
    "bad sheet target": lambda: xb.build(
        [["x"]], replace={"xl/_rels/workbook.xml.rels": xb.workbook_rels("../../x.xml")}
    ),
}


@pytest.mark.srs("AT-SEC-06", "AT-SEC-07", "FR-SEC-1", "FR-DATA-23")
@pytest.mark.parametrize("name", sorted(HOSTILE))
def test_a_hostile_file_is_refused_and_leaves_nothing_behind(world, private_media, name):
    api = signed_in(world.sqm)
    before = (StoredFile.objects.count(), ResultFile.objects.count(), ResultRow.objects.count())
    r = upload(api, world.session.ref, HOSTILE[name](), name=f"{name}.xlsx")
    assert r.status_code == 400, r.content
    body = r.json()
    assert body["code"] == "VALIDATION_FAILED" and body["reason"] in {"FILE_TYPE_REFUSED", "FILE_TOO_LARGE"}
    assert (StoredFile.objects.count(), ResultFile.objects.count(), ResultRow.objects.count()) == before
    assert stored_names(private_media) == []  # no file in storage either
    refused = AuditLog.objects.filter(action="sidequest.results_file_refused").latest("pk")
    assert (
        refused.metadata["reason_code"]
        and len(refused.metadata["sha256"]) == 64
        and refused.metadata["size_bytes"] > 0
    )
    assert "content" not in refused.metadata


def test_a_kept_file_is_stored_privately_under_a_generated_name_with_its_hash(world, private_media):
    p, attempt, data = setup_row(world)
    r = upload(signed_in(world.sqm), world.session.ref, data, name="../../etc/<script>.xlsx")
    assert r.status_code == 201
    rf = ResultFile.objects.get()
    names = stored_names(private_media)
    assert len(names) == 1 and names[0] == rf.stored_file.storage_name.split("/")[1]
    assert (
        rf.stored_file.storage_name.startswith("SQ_RESULT/") and "script" not in rf.stored_file.storage_name
    )
    assert rf.sha256 == hashlib.sha256(data).hexdigest() == rf.stored_file.sha256
    assert "/" not in rf.original_filename_display and "<" not in rf.original_filename_display  # display only
    with open(os.path.join(private_media, rf.stored_file.storage_name), "rb") as fh:
        assert fh.read() == data
    audit = AuditLog.objects.get(action="sidequest.results_uploaded", metadata__stage="stored")
    assert audit.metadata["sha256"] == rf.sha256 and "name" not in str(audit.metadata).lower().replace(
        "filename", ""
    )


# --- reading and downloading --------------------------------------------------------------------------------


@pytest.mark.srs("FR-SQ-33", "FR-SQ-34", "AT-SQ-19")
def test_the_raw_file_downloads_unchanged_as_an_attachment_and_is_audited(world):
    p, attempt, data = setup_row(world)
    up = upload(signed_in(world.sqm), world.session.ref, data)
    ref = up.json()["result_file"]["ref"]
    r = call(signed_in(world.sqm), "GET", f"{RESULTS}/{ref}/download")
    assert r.status_code == 200 and r.content == data
    assert r["Content-Disposition"] == f'attachment; filename="result-{ref}.xlsx"'
    assert (
        r["X-Content-Type-Options"] == "nosniff"
        and r["Content-Security-Policy"] == "default-src 'none'; sandbox"
    )
    assert r["Cache-Control"] == "private, no-store"
    assert AuditLog.objects.filter(action="sidequest.results_downloaded", target_id=ref).count() == 1


def test_a_tampered_stored_file_is_never_served(world, private_media):
    p, attempt, data = setup_row(world)
    ref = upload(signed_in(world.sqm), world.session.ref, data).json()["result_file"]["ref"]
    rf = ResultFile.objects.get(ref=ref)
    with open(os.path.join(private_media, rf.stored_file.storage_name), "ab") as fh:
        fh.write(b"tamper")
    r = call(signed_in(world.sqm), "GET", f"{RESULTS}/{ref}/download")
    assert r.status_code == 500 and b"tamper" not in r.content and b"PK" not in r.content[:2]


@pytest.mark.srs("FR-RBAC-3b", "ED-C16")
def test_who_may_read_result_files(world):
    p, attempt, data = setup_row(world)
    ref = upload(signed_in(world.sqm), world.session.ref, data).json()["result_file"]["ref"]
    for who in (world.admin, world.sqm):
        for url in (RESULTS, f"{RESULTS}/{ref}", f"{RESULTS}/{ref}/download", f"{RESULTS}/unmatched"):
            assert call(signed_in(who), "GET", url).status_code == 200
    for who in (
        world.volunteer,
        world.registered(),
        account(role=Role.COIN_MANAGER),
        account(role=Role.VENDOR),
    ):
        for url in (RESULTS, f"{RESULTS}/{ref}", f"{RESULTS}/{ref}/download", f"{RESULTS}/unmatched"):
            assert call(signed_in(who), "GET", url).status_code == 403
    coordinator = signed_in(world.coordinator)  # the role alone confers nothing
    assert call(coordinator, "GET", f"{RESULTS}/{ref}").status_code == 403
    assert call(coordinator, "GET", RESULTS).json()["results"] == []
    make_grant(world.coordinator, world.admin, "SIDEQUEST_REVIEW")
    assert call(coordinator, "GET", f"{RESULTS}/{ref}/download").status_code == 200
    assert [f["ref"] for f in call(coordinator, "GET", RESULTS).json()["results"]] == [ref]


def test_a_coordinator_assigned_to_the_event_may_read_without_a_grant(world):
    p, attempt, data = setup_row(world)
    ref = upload(signed_in(world.sqm), world.session.ref, data).json()["result_file"]["ref"]
    EventStaffAssignment.objects.create(
        event=world.event,
        account=world.coordinator,
        kind=StaffKind.EVENT_COORDINATOR,
        assigned_by=world.admin,
    )
    assert call(signed_in(world.coordinator), "GET", f"{RESULTS}/{ref}").status_code == 200


def test_a_bind_is_refused_for_everyone_but_a_manager_and_an_admin(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    data = xb.result_file([row_for(world, attempt, p, handle="nobody")])
    row = upload(signed_in(world.sqm), world.session.ref, data).json()["rows"][0]
    url = f"{RESULTS}/rows/{row['id']}/bind"
    body = {"attempt": attempt.ref, "reason": "Typed another handle"}
    make_grant(world.coordinator, world.admin, "SIDEQUEST_REVIEW")
    for who in (world.coordinator, world.volunteer, p):
        assert call(signed_in(who), "POST", url, body).status_code == 403
    assert call(signed_in(world.admin), "POST", url, body).status_code == 200


def test_the_bind_validates_its_input(world):
    api = signed_in(world.sqm)
    assert (
        call(
            api, "POST", f"{RESULTS}/rows/999999/bind", {"attempt": "AT-ABCD1234", "reason": "x"}
        ).status_code
        == 404
    )
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    row = upload(
        api, world.session.ref, xb.result_file([row_for(world, attempt, p, handle="nobody")])
    ).json()["rows"][0]
    url = f"{RESULTS}/rows/{row['id']}/bind"
    assert call(api, "POST", url, {"attempt": "bad", "reason": "x"}).status_code == 400
    assert call(api, "POST", url, {"attempt": "AT-ZZZZZZZZ", "reason": "x"}).status_code == 400
    assert call(api, "POST", url, {"attempt": attempt.ref, "reason": "x", "extra": 1}).status_code == 400
    assert call(api, "POST", url, {"attempt": 5, "reason": "x"}).status_code == 400
    assert call(api, "POST", url, {"attempt": attempt.ref, "reason": "bad\x00reason"}).status_code == 400


def test_an_attempt_of_another_session_or_with_a_result_cannot_be_bound(world):

    api = signed_in(world.sqm)
    p, q = world.registered(), world.registered()
    a1 = attempt_for(world, p, finish=True)
    a2 = attempt_for(world, q, finish=True)
    rows = upload(
        api, world.session.ref, xb.result_file([row_for(world, a1, p, handle="x1"), row_for(world, a2, q)])
    ).json()["rows"]
    assert [r["outcome"] for r in rows] == ["UNMATCHED", "APPLIED"]
    url = f"{RESULTS}/rows/{rows[0]['id']}/bind"
    dup = call(api, "POST", url, {"attempt": a2.ref, "reason": "Typed another"})
    assert (
        dup.status_code == 409 and dup.json()["code"] == "DUPLICATE_SUBMISSION"
    )  # R-b4: one result per attempt


def test_the_payloads_carry_no_name_identifier_or_contact(world):
    p = world.registered()
    attempt = attempt_for(world, p, finish=True)
    data = xb.result_file(
        [row_for(world, attempt, p, handle="nobody-1"), row_for(world, attempt, p, sap=p.sap_id)]
    )
    api = signed_in(world.sqm)
    ref = upload(api, world.session.ref, data).json()["result_file"]["ref"]
    texts = [
        call(api, "GET", RESULTS).content,
        call(api, "GET", f"{RESULTS}/{ref}").content,
        call(api, "GET", f"{RESULTS}/unmatched").content,
    ]
    for text in texts:
        for secret in (p.full_name, p.email, p.sap_id, p.unique_user_id, p.mobile or "-none-"):
            assert secret.encode() not in text
    # the handle of an unmatched row is shown only where a manager needs it: the detail and the bind queue
    assert b"nobody-1" in texts[2] and b"nobody-1" in texts[1] and b"nobody-1" not in texts[0]


# --- NFR-SEC-8: the upload is rate limited -----------------------------------------------------------------


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_uploads_are_rate_limited_per_account_before_the_body_is_parsed(world, monkeypatch):
    """TD: 30 uploads per staff account per 10 minutes (ED-43). Every request of an uploader counts, refused
    files included; past the limit nothing is parsed or stored; another account is unaffected."""
    monkeypatch.setattr(throttles, "_now", lambda: 1_800_000_001.0)  # no window boundary can be crossed
    api = signed_in(world.sqm)
    for _ in range(30):
        assert upload(api, world.session.ref, b"not a workbook").status_code != 429
    stored = ResultFile.objects.count()
    spies = Spies(monkeypatch)
    r = upload(api, world.session.ref, b"not a workbook")
    assert r.status_code == 429 and r.json()["code"] == "RATE_LIMITED"
    assert int(r.headers["Retry-After"]) > 0
    assert (spies.parsed, spies.handled) == (0, 0) and ResultFile.objects.count() == stored
    assert upload(signed_in(world.admin), world.session.ref, b"not a workbook").status_code != 429


def test_an_upload_is_refused_when_the_rate_limit_store_is_unavailable(world, monkeypatch):
    """SD-40: fail closed."""
    api = signed_in(world.sqm)
    spies = Spies(monkeypatch)

    def down(*args, **kwargs):
        raise throttles.RateLimitStoreUnavailable

    monkeypatch.setattr(throttles.AttemptLimiter, "consume", down)
    r = upload(api, world.session.ref, b"not a workbook")
    assert r.status_code == 503 and (spies.parsed, spies.handled) == (0, 0)
