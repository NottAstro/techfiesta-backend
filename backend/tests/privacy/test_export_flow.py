"""4.15b2: the gates, the dry run, the attestations, the export run, the download, cancel and expiry.

Synthetic data in the isolated test database only. Every attestation here is a test row; the closed
reconciliation is stubbed (its own contract is tested by 4.14b1 and test_foundations)."""

from __future__ import annotations

import csv
import io
import json
import os
import uuid
from datetime import date, timedelta

import pytest
from django.db.models import F
from django.utils import timezone

from apps.accommodation.models import Settings
from apps.accounts.models import Account, Role
from apps.accounts.storage import private_storage
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings
from apps.notifications.models import EmailLog
from apps.privacy import gates, service
from apps.privacy.models import Attestation, PurgeRun
from tests.access.helpers import signed_in
from tests.accounts.auth_api import account
from tests.privacy.helpers import PAST, admin, person, pseudonymise, purge_run

pytestmark = pytest.mark.django_db

BASE = "/api/admin/privacy"
REASON = "Retention period reached for this test run"


@pytest.fixture
def ready(settings, monkeypatch):
    """Every gate open. Returns (the acting Admin, the other Admin)."""
    settings.PRIVACY_PURGE_ENABLED = True
    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=PAST, festival_end_date=PAST, personal_data_retention_days=30
    )
    Settings.objects.filter(pk=1).update(welfare_retention_days=30, version=F("version") + 1)
    closed = timezone.now() - timedelta(days=90)
    monkeypatch.setattr(gates, "closed_at", lambda lock=False: closed)
    first, second = admin(), admin()
    for kind, reference in (
        ("SD92_NO_INSTITUTIONAL_HOLD", ""),
        ("INSTITUTIONAL_PURGE_APPROVAL", "TEST-REFERENCE"),
    ):
        Attestation.objects.create(
            kind=kind,
            actor=first,
            reason=REASON,
            approval_reference=reference,
            correlation_id=uuid.uuid4(),
        )
    os.makedirs(private_storage().path("id-documents"), exist_ok=True)
    return first, second


def create(api, key="create-key-0001", reason=REASON):
    return api.post(f"{BASE}/purge-runs", {"reason": reason}, HTTP_IDEMPOTENCY_KEY=key)


def state_for(run, actor) -> None:
    """Both statements, naming the run (H-1). The approval is another Admin's (owner decision 35)."""
    other = Account.objects.filter(role=Role.ADMIN).exclude(pk=actor.pk).order_by("pk").first()
    for kind, reference in (
        ("SD92_NO_INSTITUTIONAL_HOLD", ""),
        ("INSTITUTIONAL_PURGE_APPROVAL", "TEST-REFERENCE"),
    ):
        Attestation.objects.create(
            kind=kind,
            actor=other if reference else actor,
            reason=REASON,
            approval_reference=reference,
            run_ref=run.ref if run else "",
            correlation_id=uuid.uuid4(),
        )


def made(ready) -> tuple:
    first, _ = ready
    api = signed_in(first)
    answer = create(api)
    assert answer.status_code == 201, answer.content
    run = PurgeRun.objects.get()
    state_for(run, first)
    return api, run


def code_of(answer) -> str:
    return answer.json()["detail_code"]


# --- gates and the kill switch ------------------------------------------------------------------------------


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_switch_is_off_by_default_and_refuses_create_while_the_preview_answers(settings):
    assert settings.PRIVACY_PURGE_ENABLED is False
    api = signed_in(admin())
    assert code_of(create(api)) == "PURGE_DISABLED"
    preview = api.post(f"{BASE}/purge/preview", {})
    assert preview.status_code == 200
    assert preview.json()["enabled"] is False
    assert PurgeRun.objects.count() == 0


@pytest.mark.parametrize(
    ("break_it", "code"),
    [
        (
            lambda: PlatformSettings.objects.filter(pk=1).update(personal_data_retention_days=None),
            "RETENTION_UNSET",
        ),
        (
            lambda: PlatformSettings.objects.filter(pk=1).update(
                festival_start_date=date(2090, 1, 1), festival_end_date=date(2090, 1, 2)
            ),
            "FESTIVAL_NOT_ENDED",
        ),
        (
            lambda: PlatformSettings.objects.filter(pk=1).update(personal_data_retention_days=3650),
            "RETENTION_NOT_ELAPSED",
        ),
        (
            lambda: Settings.objects.filter(pk=1).update(
                welfare_retention_days=None, version=F("version") + 1
            ),
            "WELFARE_RETENTION_PENDING",
        ),
    ],
)
def test_each_date_gate_fails_closed(ready, break_it, code):
    break_it()
    answer = create(signed_in(ready[0]))
    assert answer.status_code == 409
    assert code in answer.json()["gates"]
    assert PurgeRun.objects.count() == 0


def test_reconciliation_open_and_an_active_hold_refuse(ready, monkeypatch):
    api = signed_in(ready[0])
    monkeypatch.setattr(gates.holds, "active", lambda: ["welfare_purge_hold"])
    assert code_of(create(api)) == "PURGE_HELD"
    monkeypatch.setattr(gates.holds, "active", list)
    monkeypatch.setattr(gates, "closed_at", lambda lock=False: None)
    assert code_of(create(api)) == "RECONCILIATION_NOT_CLOSED"


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_without_the_institutions_approval_nothing_is_created_or_released(ready, monkeypatch):
    api, run = made(ready)
    Attestation.objects.create(
        kind="REVOCATION",
        revokes="INSTITUTIONAL_PURGE_APPROVAL",
        actor=ready[0],
        reason=REASON,
        correlation_id=uuid.uuid4(),
    )
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/export", {})
    assert code_of(answer) == "INSTITUTIONAL_APPROVAL_MISSING"
    monkeypatch.setattr(gates, "STAGES", {**gates.STAGES, "G-5": frozenset()})
    Attestation.objects.create(
        kind="SD92_NO_INSTITUTIONAL_HOLD", actor=ready[0], reason=REASON, correlation_id=uuid.uuid4()
    )
    assert code_of(create(api, key="create-key-0002")) == "INSTITUTIONAL_APPROVAL_MISSING"


def test_the_switch_also_refuses_download(ready, settings):
    api, run = made(ready)
    settings.PRIVACY_PURGE_ENABLED = False
    assert code_of(api.post(f"{BASE}/purge-runs/{run.ref}/export", {})) == "PURGE_DISABLED"
    assert not AuditLog.objects.filter(action="privacy.export_downloaded").exists()


@pytest.mark.parametrize("role", [r for r in Role.values if r != Role.ADMIN])
def test_only_an_admin_reaches_any_route(ready, role):
    api = signed_in(account(role=role))
    ref = "PG-00000000"
    assert api.get(f"{BASE}/purge-runs").status_code == 403
    assert api.get(f"{BASE}/attestations").status_code == 403
    assert api.get(f"{BASE}/purge-runs/{ref}").status_code == 403
    for path in (
        "purge/preview",
        "attestations",
        "purge-runs",
        f"purge-runs/{ref}/export",
        f"purge-runs/{ref}/cancel",
    ):
        assert api.post(f"{BASE}/{path}", {}).status_code == 403, path


# --- the export ---------------------------------------------------------------------------------------------


def test_the_export_holds_profile_fields_only_and_is_formula_safe(ready):
    subject = person(full_name="=HYPERLINK(1)")
    purged = pseudonymise(person())
    api, run = made(ready)
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/export", {})
    assert answer.status_code == 200
    assert answer["Cache-Control"] == "no-store"
    assert answer["X-Content-Type-Options"] == "nosniff"
    assert answer["Content-Disposition"] == f'attachment; filename="personal-data-export-{run.ref}.csv"'
    assert answer.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(answer.content.decode("utf-8-sig"))))
    header, body, last = rows[0], rows[1:-1], rows[-1]
    assert not {"food", "gender", "medical", "emergency_phone", "id_document_ref", "password"} & set(header)
    ids = [r[header.index("account_id")] for r in body]
    assert ids == [str(subject.pk)] and str(purged.pk) not in ids
    assert body[0][header.index("full_name")] == "'=HYPERLINK(1)"
    assert run.ref in last[0] and "institution-managed device" in last[0]
    assert run.export_rows == 1
    assert AuditLog.objects.filter(action="privacy.export_downloaded").count() == 1


def test_nothing_personal_reaches_the_audit_log_the_answers_or_the_notices(ready):
    person(full_name="Sentinel Person", mobile="9811112222")
    api, run = made(ready)
    preview = api.post(f"{BASE}/purge/preview", {}).content.decode()
    listed = api.get(f"{BASE}/purge-runs").content.decode()
    logged = json.dumps(list(AuditLog.objects.values("metadata", "reason", "target_id")), default=str)
    for text in (preview, listed, logged, json.dumps(list(EmailLog.objects.values()), default=str)):
        assert "Sentinel Person" not in text and "9811112222" not in text


def test_create_is_idempotent_and_one_run_is_active(ready):
    api, run = made(ready)
    again = create(api)
    assert again.status_code == 201 and again.json()["replayed"] is True
    assert again.json()["run"]["ref"] == run.ref
    assert code_of(create(api, reason="A different reason for it")) == "IDEMPOTENCY_CONFLICT"
    assert code_of(create(api, key="create-key-0003")) == "RUN_ACTIVE"
    assert PurgeRun.objects.count() == 1


def test_the_audit_row_is_written_before_any_byte_leaves(ready, monkeypatch):
    api, run = made(ready)
    seen = []
    real = service.emails.notify

    def check(action, **kwargs):
        if action == "GOT":
            seen.append(AuditLog.objects.filter(action="privacy.export_downloaded").count())
            raise RuntimeError("stop here")
        return real(action, **kwargs)

    monkeypatch.setattr(service.emails, "notify", check)
    with pytest.raises(RuntimeError):
        service.download(actor_id=ready[0].pk, ref=run.ref)
    assert seen == [1]


def test_open_business_blocks_the_export(ready, monkeypatch):
    subject = person()
    monkeypatch.setattr(service, "blockers", lambda ids: {"OPEN_PAYMENT": {subject.pk}})
    answer = create(signed_in(ready[0]))
    assert code_of(answer) == "BLOCKERS"
    assert answer.json()["blockers"] == [
        {"kind": "OPEN_PAYMENT", "count": 1, "participants": [subject.unique_user_id]}
    ]


def test_an_unrecognised_id_file_name_is_a_blocker(ready):
    subject = person()
    Account.objects.filter(pk=subject.pk).update(id_document_ref="not-a-generated-name")
    assert service.blockers([subject.pk]) == {"UNRECOGNISED_FILE_NAME": {subject.pk}}


def test_cancel_deletes_the_export_at_once_even_with_the_switch_off(ready, settings):
    api, run = made(ready)
    path = private_storage().path(run.export_name)
    settings.PRIVACY_PURGE_ENABLED = False
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/cancel", {"reason": "Cancelled in this test"})
    assert answer.json()["run"]["state"] == "CANCELLED"
    assert answer.json()["run"]["export_available"] is False
    with pytest.raises(FileNotFoundError):
        open(path, "rb")
    assert AuditLog.objects.filter(action="privacy.export_deleted").count() == 1
    assert (
        api.post(f"{BASE}/purge-runs/{run.ref}/cancel", {"reason": "Cancelled again here"}).status_code == 200
    )


def test_the_export_expires_after_thirty_days(ready, settings):
    api, run = made(ready)
    path = private_storage().path(run.export_name)
    assert service.delete_expired_exports(now=run.export_expires_at - timedelta(seconds=1)) == 0
    settings.PRIVACY_PURGE_ENABLED = False  # deleting a copy does not wait for the switch
    assert service.delete_expired_exports(now=run.export_expires_at) == 1
    with pytest.raises(FileNotFoundError):
        open(path, "rb")
    settings.PRIVACY_PURGE_ENABLED = True
    answer = api.post(f"{BASE}/purge-runs/{run.ref}/export", {})
    assert answer.status_code == 410 and code_of(answer) == "EXPORT_EXPIRED"


def test_an_attestation_records_the_admin_and_tells_the_other_one(settings):
    first, second = admin(), admin()
    api = signed_in(first)
    body = {"kind": "INSTITUTIONAL_PURGE_APPROVAL", "reason": REASON}
    assert api.post(f"{BASE}/attestations", body).status_code == 400  # no reference
    answer = api.post(f"{BASE}/attestations", {**body, "approval_reference": "TEST-REFERENCE"})
    assert answer.status_code == 201
    assert AuditLog.objects.filter(action="privacy.institutional_approval_recorded").count() == 1
    told = EmailLog.objects.filter(template="privacy_purge_notice")
    assert [row.account_id for row in told] == [second.pk]
    listed = api.get(f"{BASE}/attestations").json()
    assert listed["purge_enabled"] is False
    assert {h["item"] for h in listed["held"]} == {"C-9", "ED-C22"}


def test_a_run_created_while_the_gates_are_read_is_reported_as_the_active_run(ready, monkeypatch):
    """Two Admins at once: the run appears between two gate reads. The refusal names the run, not the
    statement that the new run has used up."""
    first, second = ready
    made = []

    def another_admin_creates_now() -> bool:
        if not made:
            made.append(purge_run("EXPORTED", first.pk))
        return False

    monkeypatch.setattr(gates.holds, "active", another_admin_creates_now)

    failed = gates.failures("create", actor_id=second.pk)

    assert made and failed[0].code == "RUN_ACTIVE", failed
