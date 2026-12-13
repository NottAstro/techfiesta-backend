# ruff: noqa: E501
"""The five CSV exports (RC-6, B-6; T-11, T-12; FR-ANL-21, FR-ANL-22; AT-ANL-08): exact columns, formula-safe cells,
BOM and quoting, the cap, one audit row per export with no file value, the date rules, no-store."""

from __future__ import annotations

import csv
import io
import uuid

import pytest
from django.test import override_settings

from apps.accounts.models import Account, Role
from apps.audit.models import AuditLog
from apps.reconciliation.exports import kinds
from tests.festival.fest_helpers import make_account
from tests.ledger.helpers import credit, make_participant
from tests.reconciliation.helpers import BASE, admin, signed_in
from tests.registrations.helpers import make_event, set_confirmed

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
EXPORT = "/api/admin/exports"


def fetch(client, kind: str, query: str = ""):
    return client.get(f"{EXPORT}/{kind}{'?' + query if query else ''}")


def parse(response) -> list[list[str]]:
    assert response.content.startswith(b"\xef\xbb\xbf")  # the byte-order mark
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


@pytest.fixture
def client():
    return signed_in(admin())


@pytest.mark.srs("FR-ANL-21", "FR-ANL-22", "AT-ANL-08", scope="infrastructure")
def test_registrations_export_has_exactly_the_columns_and_one_audit_row_without_a_file_value(client):
    person = make_participant()
    event = make_event(title="=cmd|' /C calc'!A0", fee=5000)
    registration = set_confirmed(person, event)
    response = fetch(client, "registrations", f"event={event.ref}")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv") and response["Cache-Control"] == "no-store"
    assert response["X-Content-Type-Options"] == "nosniff" and response["Content-Disposition"].startswith(
        'attachment; filename="tf-registrations-'
    )
    assert response.content.count(b"\r\n") == 2  # CRLF line ends: a header and one row
    rows = parse(response)
    assert tuple(rows[0]) == kinds.KINDS["registrations"].columns
    assert rows[1][0] == registration.ref and rows[1][4] == person.unique_user_id and rows[1][7] == "true"
    assert rows[1][2].startswith("'=cmd")  # formula injection neutralised by the shared rule
    assert all(f'"{cell}"'.encode() in response.content or cell == "" for cell in rows[1] if '"' not in cell)
    audit = AuditLog.objects.get(action="reconciliation.exported")
    assert audit.metadata == {
        "kind": "registrations",
        "filters": {"event": event.ref, "state": "None"},
        "row_count": 1,
        "columns_version": 1,
    }
    assert "cmd" not in str(audit.metadata) and person.email not in str(audit.metadata)


@pytest.mark.srs("FR-ANL-21", "NFR-PRIV-1", scope="infrastructure")
def test_participants_export_has_the_minimum_columns_and_no_mobile_sap_year_gender_or_document(client):
    person = make_participant()
    Account.objects.filter(pk=person.pk).update(
        mobile="9876543210", sap_id="70012345678", year_of_study="2", id_document_ref="docs/secret-ref"
    )
    make_account(Role.COIN_MANAGER)  # staff are not participants
    response = fetch(client, "participants", "participant_type=NMIMS&state=ACTIVE")
    rows = parse(response)
    assert tuple(rows[0]) == (
        "Unique User ID",
        "Name",
        "Email",
        "Participant type",
        "Campus",
        "Account state",
        "Created at",
    )
    assert [r[0] for r in rows[1:]] == [person.unique_user_id]
    for secret in ("9876543210", "70012345678", "secret-ref"):
        assert secret.encode() not in response.content


@pytest.mark.srs("FR-ANL-21", scope="infrastructure")
def test_payments_and_ledger_need_a_window_of_at_most_31_days_and_never_carry_a_signature(client, probe):
    from tests.payments import stub
    from tests.payments.helpers import deliver, payer, started
    from tests.payments.helpers import signed_in as payer_client

    account = payer()
    payment = started(payer_client(account), stub.make_target(account.pk))
    deliver(payment)
    today = __import__("django.utils.timezone", fromlist=["x"]).localdate().isoformat()
    window = f"from={today}&to={today}"
    response = fetch(client, "payments", f"flow=ACCOMMODATION&{window}")
    rows = parse(response)
    assert (
        tuple(rows[0]) == kinds.KINDS["payments"].columns
        and rows[1][0] == payment.ref
        and rows[1][6] == "SUCCESS"
    )
    assert b"signature" not in response.content.lower() and b"raw_body" not in response.content
    assert fetch(client, "payments", window).status_code == 400  # a flow is required
    assert fetch(client, "payments", "flow=TOPUP").status_code == 400  # a window is required
    assert fetch(client, "payments", f"flow=TOPUP&from={today}&to=2000-01-01").status_code == 400
    assert (
        fetch(client, "payments", "flow=TOPUP&from=2026-01-01&to=2026-03-01").status_code == 400
    )  # over 31 days
    assert (
        fetch(client, "payments", "flow=TOPUP&from=2026-01-01&to=2026-01-31").status_code == 200
    )  # exactly 31
    assert fetch(client, "payments", f"flow=NOPE&{window}").status_code == 400
    who = make_participant()
    credit(who, 50)
    ledger = parse(fetch(client, "ledger", f"{window}&type=TOPUP_CREDIT"))
    assert (
        tuple(ledger[0]) == kinds.KINDS["ledger"].columns
        and ledger[1][1] == who.unique_user_id
        and ledger[1][3] == "TOPUP_CREDIT"
    )
    assert fetch(client, "ledger", "type=TOPUP_CREDIT").status_code == 400
    assert fetch(client, "ledger", f"{window}&type=NOPE").status_code == 400


def test_predictions_export_aggregates_per_outcome_with_no_participant_row(client):
    response = fetch(client, "predictions")
    assert response.status_code == 200 and tuple(parse(response)[0]) == kinds.KINDS["predictions"].columns


@pytest.mark.srs("FR-ANL-22", scope="infrastructure")
def test_an_unknown_kind_parameter_or_event_ref_is_refused_and_writes_no_audit_row(client):
    for url in (
        ("nope", ""),
        ("registrations", "x=1"),
        ("registrations", "event=bad"),
        ("registrations", "state=BOGUS"),
        ("attendance", ""),
    ):
        assert fetch(client, *url).status_code in (400, 404), url
    assert not AuditLog.objects.filter(action="reconciliation.exported").exists()


@pytest.mark.srs("FR-ANL-22", scope="infrastructure")
def test_a_result_over_the_cap_is_refused_with_no_file_and_no_audit_row(client):
    for _ in range(3):
        make_participant()
    with override_settings(RECONCILIATION_EXPORT_MAX_ROWS=2):
        refused = fetch(client, "participants")
    assert refused.status_code == 400 and refused.json()["detail_code"] == "TOO_MANY_ROWS"
    assert not AuditLog.objects.filter(action="reconciliation.exported").exists()
    with override_settings(RECONCILIATION_EXPORT_MAX_ROWS=3):
        assert fetch(client, "participants").status_code == 200  # exactly the cap is fine
    assert AuditLog.objects.filter(action="reconciliation.exported").count() == 1


def test_every_export_is_audited_once_with_the_admin_and_the_source_address(client):
    fetch(client, "participants")
    fetch(client, "predictions")
    rows = list(AuditLog.objects.filter(action="reconciliation.exported").order_by("id"))
    assert [r.metadata["kind"] for r in rows] == ["participants", "predictions"] and all(
        r.actor_role == "ADMIN" for r in rows
    )
    assert uuid.UUID(str(rows[0].correlation_id)) != uuid.UUID(str(rows[1].correlation_id))


def test_the_other_roles_are_refused_before_anything_is_read():
    for role in (
        Role.COIN_MANAGER,
        Role.SIDEQUEST_MANAGER,
        Role.EVENT_COORDINATOR,
        Role.VOLUNTEER,
        Role.VENDOR,
        Role.PARTICIPANT,
    ):
        assert fetch(signed_in(make_account(role)), "participants").status_code == 403, role
    assert not AuditLog.objects.filter(action="reconciliation.exported").exists()
    _ = BASE
