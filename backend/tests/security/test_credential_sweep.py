"""Self-tests of the suite-wide credential sweep (tests/security/credential_sweep.py).

The sweep runs under every test in `tests/` (AT-SEC-08, NFR-SEC-4); it is infrastructure-scope evidence
because scanning source control and deployed logs is a Phase 6 item. These tests prove the sweep is not
vacuous: a response that echoes a submitted password, an audit metadata value holding a minted OTP, an email
row, and a log line holding a setup token are each caught (the log after redaction), while the
allowlisted places and look-alikes (a microsecond in a timestamp, a `TF26-000123` id) are not flagged.

The end-to-end cases deliberately leak and are marked `credential_sweep_exempt`; they ask the live sweep for
its verdict themselves. All other cases use a private `Sweep()` so the live one is not disturbed.

The verdict hook itself (`pytest_runtest_call` in tests/conftest.py) is proven by running tiny tests in a
SUBPROCESS through pytest's `pytester` fixture: pytester copies no project configuration, so the inner session
loads the project's fixtures and hook with `-p tests.conftest` and the test settings with `--ds`, gets the
backend directory on PYTHONPATH, and uses a database suffix of its own (so it can never touch this run's
database; the inner tests need no database at all). An inner non-exempt test that leaks must FAIL with
"credential sweep found"; one that already fails keeps its own failure; an exempt one passes; a test without
database access that tracked a credential must not error (the database part is judged only with `django_db`).
"""

from __future__ import annotations

import io
import json
import logging
import os
from pathlib import Path

import pytest
from django.core import mail
from django.db import transaction
from django.http import FileResponse, HttpResponse, HttpResponseRedirect, StreamingHttpResponse
from django.test import Client

from apps.accounts import credentials
from apps.accounts import views as account_views
from apps.accounts.models import (
    Account,
    AccountSession,
    CredentialSetupToken,
    EmailOtp,
    PasswordResetToken,
    PendingProfileChange,
    ProfileField,
    Role,
)
from apps.accounts.session_store import SessionStore
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.festival.models import Campus, PlatformSettingsHistory
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import PASSWORD, Api, account, last_code, nmims_body
from tests.accounts.auth_api import campus as make_campus
from tests.security import credential_sweep as cs
from tests.security.credential_sweep import Sweep

pytest_plugins = ["pytester"]  # the verdict-hook tests below run an inner pytest session
BACKEND = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("AT-SEC-08", "NFR-SEC-4", scope="infrastructure"),
]

OTP = "482916"
TOKEN = "Tk_9fQ2xLmN7vB4cZaR8sWd1EhJ3uYp0"  # 31 characters
SECRET_PASSWORD = "a chosen password for tests"
VERIFY = "/api/auth/password/reset/verify"
CREDENTIAL_SETUP = "/api/admin/accounts/7/credential-setup"


def _json(**body) -> bytes:
    return json.dumps(body).encode()


def _record(**fields):
    audit.record(
        AuditAction.OTP_ISSUED,
        actor=audit.SYSTEM,
        correlation_id=audit.new_correlation_id(),
        **{"target": ("account", "1"), **fields},
    )


# --- Collection ---------------------------------------------------------------------------------


def test_sent_credentials_are_collected_from_every_credential_key_including_nested_ones():
    sweep = Sweep()
    sweep.note_request(
        _json(
            password="first password here",
            current="second password here",
            next="third password here",
            new_password="fourth password here",
            new_password_confirm="fourth password here",
            otp=OTP,
            setup_token=TOKEN,
            reset_token="reset-token-value-0123456789",
            nested={"password": "nested password value"},
            name="Not A Credential Value",
        )
    )
    assert set(sweep.secrets) == {
        "first password here",
        "second password here",
        "third password here",
        "fourth password here",
        OTP,
        TOKEN,
        "reset-token-value-0123456789",
        "nested password value",
    }


@pytest.mark.parametrize(
    "body",
    [_json(password="short"), _json(otp="12345"), _json(otp="abcdef"), b"not json", _json(next=None)],
)
def test_values_too_short_to_track_and_non_json_bodies_are_ignored(body):
    sweep = Sweep()
    sweep.note_request(body)
    assert not sweep.secrets


def test_the_real_test_client_feeds_the_live_sweep_with_requests_and_responses(credential_sweep):
    person = account(role=Role.COIN_MANAGER)
    assert Api().login(person.email, PASSWORD).status_code == 200
    assert PASSWORD in credential_sweep.secrets
    assert any(path == "/api/auth/login" for _method, path, _body in credential_sweep.exchanges)
    assert not credential_sweep.violations()


def test_the_credential_issuers_are_wrapped_so_that_minted_credentials_are_collected(credential_sweep):
    person = account(role=Role.VOLUNTEER)
    code, _minutes = credentials.issue_otp(person, "PASSWORD_RESET")
    token, _hours = credentials.issue_setup_token(person)
    reset_token, _expires = credentials.issue_reset_token(person)
    temporary = credentials.new_temporary_password()
    assert credential_sweep.secrets[code] == {"otp"}
    assert credential_sweep.secrets[token] == {"setup_token"}
    assert credential_sweep.secrets[reset_token] == {"reset_token"}
    assert credential_sweep.secrets[temporary] == {"temporary_password"}


def test_codes_and_links_in_the_mail_outbox_are_collected(django_capture_on_commit_callbacks):
    make_campus()
    body = nmims_body()
    sweep = Sweep()
    with django_capture_on_commit_callbacks(execute=True):
        assert Api().post("/api/auth/signup/nmims", body).status_code == 201
    sweep.scan_outbox()
    assert sweep.secrets == {last_code(): {"otp"}}
    mail.outbox.append(mail.EmailMessage("x", f"Open https://h.test/setup?token={TOKEN}", to=["a@b.test"]))
    sweep.scan_outbox()
    assert sweep.secrets[TOKEN] == {"setup_token"}


# --- Responses ----------------------------------------------------------------------------------


def test_a_response_echoing_a_submitted_password_is_caught():
    sweep = Sweep()
    sweep.note_request(_json(id="a@b.test", password=SECRET_PASSWORD))
    sweep.note_exchange("POST", "/api/auth/login", json.dumps({"ok": True, "echo": SECRET_PASSWORD}).encode())
    found = sweep.violations(database=False)
    assert found == ["response to POST /api/auth/login: a credential of length 27 appears"]
    assert SECRET_PASSWORD not in found[0]  # the report never carries the credential


def test_a_response_with_a_minted_otp_in_prose_or_in_a_non_json_body_is_caught():
    sweep = Sweep()
    sweep.add(OTP, "otp")
    sweep.note_exchange("GET", "/api/x", json.dumps({"detail": f"your code {OTP}."}).encode())
    sweep.note_exchange("GET", "/api/y", f"a,b\n1,{OTP}\n".encode())
    assert len(sweep.violations(database=False)) == 2


def test_a_response_that_only_resembles_a_short_credential_is_not_flagged():
    sweep = Sweep()
    sweep.add(OTP, "otp")
    sweep.note_exchange(
        "GET",
        "/api/x",
        json.dumps(
            {
                "at": f"2026-12-09T10:11:12.{OTP}+00:00",
                "uid": f"TF26-{OTP}",
                "n": f"1{OTP}",
                "m": f"{OTP}0",
                "f": f"{OTP}.5",
            }
        ).encode(),
    )
    assert not sweep.violations(database=False)


def test_the_allowlisted_responses_may_carry_their_credential_and_nothing_else_may():
    sweep = Sweep()
    sweep.add(TOKEN, "reset_token")
    sweep.add("Temp-Password-Value-9", "temporary_password")
    sweep.note_exchange("POST", VERIFY, json.dumps({"reset_token": TOKEN}).encode())
    sweep.note_exchange(
        "POST", CREDENTIAL_SETUP, json.dumps({"temporary_password": "Temp-Password-Value-9"}).encode()
    )
    assert not sweep.violations(database=False)

    wrong = Sweep()
    wrong.secrets = {TOKEN: {"reset_token"}, "Temp-Password-Value-9": {"temporary_password"}}
    wrong.note_exchange("POST", "/api/auth/password/reset/complete", json.dumps({"x": TOKEN}).encode())
    wrong.note_exchange("GET", VERIFY, json.dumps({"x": TOKEN}).encode())
    wrong.note_exchange("POST", VERIFY, json.dumps({"x": "Temp-Password-Value-9"}).encode())  # wrong kind
    wrong.note_exchange("POST", "/api/admin/accounts/7/force-password-reset", b'"Temp-Password-Value-9"')
    assert len(wrong.violations(database=False)) == 4


def test_a_setup_token_is_not_allowed_in_the_reset_verify_response():
    sweep = Sweep()
    sweep.add(TOKEN, "setup_token")
    sweep.note_exchange("POST", VERIFY, json.dumps({"reset_token": TOKEN}).encode())
    assert len(sweep.violations(database=False)) == 1


# --- Logs (after redaction) ---------------------------------------------------------------------


def test_a_log_line_with_a_setup_token_is_caught_after_redaction():
    sweep = Sweep()
    sweep.add(TOKEN, "setup_token")
    sweep.attach_logging()
    try:
        logging.getLogger("tests.sweep").error("could not deliver the setup email; link /setup/%s", TOKEN)
    finally:
        sweep.detach_logging()
    assert len(sweep.log_lines) == 1 and TOKEN in sweep.log_lines[0]
    assert sweep.violations(database=False) == [
        f"log line 0: a credential of length {len(TOKEN)} appears after redaction"
    ]


def test_a_log_line_the_projects_redaction_masks_is_not_flagged_and_the_check_sees_the_redacted_text():
    sweep = Sweep()
    sweep.add(TOKEN, "setup_token")
    sweep.add(OTP, "otp")
    sweep.attach_logging()
    try:
        logger = logging.getLogger("tests.sweep")
        logger.error("setup_token=%s otp=%s", TOKEN, OTP)
        logger.error("payload %s", {"setup_token": TOKEN, "otp": OTP})
    finally:
        sweep.detach_logging()
    assert len(sweep.log_lines) == 2
    assert all(TOKEN not in line and OTP not in line and "[REDACTED]" in line for line in sweep.log_lines)
    assert not sweep.violations(database=False)


def test_a_log_line_with_an_otp_as_a_whole_word_is_caught_but_a_timestamp_microsecond_is_not():
    sweep = Sweep()
    sweep.add(OTP, "otp")
    sweep.log_lines += [f"2026-12-09 10:11:12,345 INFO x sent code {OTP} to the user"]
    assert len(sweep.violations(database=False)) == 1
    clean = Sweep()
    clean.add(OTP, "otp")
    clean.log_lines += [f"2026-12-09T10:11:12.{OTP}+00:00 INFO x user TF26-{OTP} id1{OTP}"]
    assert not clean.violations(database=False)


# --- The database -------------------------------------------------------------------------------


def test_an_audit_metadata_value_holding_a_minted_otp_is_caught_and_a_clean_row_is_not():
    sweep = Sweep()
    sweep.add(OTP, "otp")
    _record(metadata={"purpose": "reset"})
    assert not sweep.violations()
    _record(metadata={"memo": {"deep": [OTP]}})
    found = sweep.violations()
    assert found == [f"AuditLog[{AuditAction.OTP_ISSUED}].metadata: a credential of length 6 appears"]


@pytest.mark.parametrize(
    ("column", "kwargs"),
    [
        ("recipient", {"recipient": f"{OTP}@example.com"}),
        ("last_error", {"last_error": f"SMTP rejected the message containing {OTP}."}),
        ("template", {"template": OTP}),
        ("purpose", {"purpose": OTP}),
    ],
)
def test_an_email_log_row_holding_a_credential_is_caught_in_a_fixed_or_free_column(column, kwargs):
    sweep = Sweep()
    sweep.add(OTP, "otp")
    base = {
        "recipient": "someone@example.com",
        "template": "signup_otp",
        "trigger": "signup",
        "correlation_id": audit.new_correlation_id(),
    }
    EmailLog.objects.create(**base)
    assert not sweep.violations()
    EmailLog.objects.create(**{**base, **kwargs})
    expected = [
        f"EmailLog[{kwargs.get('template', 'signup_otp')}].{column}: a credential of length 6 appears"
    ]
    assert sweep.violations() == expected


def test_an_email_log_error_holding_a_long_token_is_caught_by_containment():
    sweep = Sweep()
    sweep.add(TOKEN, "setup_token")
    EmailLog.objects.create(
        recipient="someone@example.com",
        template="x",
        trigger="y",
        last_error=f"failed for {TOKEN}",
        correlation_id=audit.new_correlation_id(),
    )
    assert sweep.violations() == [f"EmailLog[x].last_error: a credential of length {len(TOKEN)} appears"]


# --- Every model's text columns (the classification) --------------------------------------------


def test_every_text_column_of_every_project_model_is_classified_by_the_sweep():
    """A model that gains a text/JSON column, or a stale classification entry, fails here (item 3)."""
    assert cs.classification_problems() == []
    assert {cs.model_label(m) for m in cs.classified_models()} == set(cs.CLASSIFICATION)


def test_the_classification_check_reports_an_unclassified_column_a_stale_entry_and_a_missing_model():
    table = {label: dict(kinds) for label, kinds in cs.CLASSIFICATION.items()}
    del table["accounts.Account"]["city"]  # the model has it, the table does not
    table["accounts.Account"]["nickname"] = cs.FREE  # the table has it, the model does not
    del table["festival.Campus"]  # a whole model with a text column, unclassified
    table["accounts.Gone"] = {"x": cs.FREE}
    table["audit.AuditLog"]["metadata"] = "unheard-of"
    problems = cs.classification_problems(table)
    assert "accounts.Account.city: a text column the sweep does not classify" in problems
    assert "accounts.Account.nickname: classified, but the model has no such text column" in problems
    assert "festival.Campus.name: a text column the sweep does not classify" in problems
    assert "accounts.Gone: classified, but no such project model" in problems
    assert "audit.AuditLog.metadata: unknown kind 'unheard-of'" in problems
    assert len(problems) == 5


def test_the_credential_tables_hold_only_hmacs_and_the_sweep_reads_them(credential_sweep):
    person = account(role=Role.VOLUNTEER)
    code, _ = credentials.issue_otp(person, "PASSWORD_RESET")
    token, _ = credentials.issue_setup_token(person)
    reset_token, _ = credentials.issue_reset_token(person)
    for column in (
        EmailOtp.objects.get(account=person).code_hash,
        CredentialSetupToken.objects.get(account=person).token_hash,
        PasswordResetToken.objects.get(account=person).token_hash,
    ):
        assert cs.HEX64.fullmatch(column)
    assert {code, token, reset_token} <= set(credential_sweep.secrets)
    assert not credential_sweep.violations()  # none of the three plaintexts is stored anywhere
    for label in ("accounts.EmailOtp", "accounts.CredentialSetupToken", "accounts.PasswordResetToken"):
        assert cs.HMAC in cs.CLASSIFICATION[label].values()


def test_a_credential_table_column_is_skipped_only_when_it_is_a_proven_hmac():
    kinds = cs.CLASSIFICATION["accounts.CredentialSetupToken"]
    hmac = "ab12" * 16
    assert cs.HEX64.fullmatch(hmac)
    assert not cs.row_hits({OTP, TOKEN}, "T[1]", {"kind": "SETUP_LINK", "token_hash": hmac}, kinds)
    for plaintext in (OTP, TOKEN, f"prefix-{TOKEN}"):  # not a 64-digit hex string: swept like a fixed column
        found = cs.row_hits({OTP, TOKEN}, "T[1]", {"token_hash": plaintext}, kinds)
        assert found and all(hit.startswith("T[1].token_hash:") for hit in found)
    # A plaintext credential that merely LOOKS like an HMAC (64 hex digits) is still caught by equality.
    assert cs.row_hits({hmac}, "T[1]", {"token_hash": hmac}, kinds)


def test_a_fixed_column_needs_equality_for_a_short_secret_and_a_free_column_a_whole_token():
    kinds = {"role": cs.FIXED, "city": cs.FREE}
    assert not cs.row_hits({OTP}, "A[1]", {"role": f"{OTP}0", "city": f"zone {OTP}0"}, kinds)
    assert [
        h.split(":")[0] for h in cs.row_hits({OTP}, "A[1]", {"role": OTP, "city": f"zone {OTP}"}, kinds)
    ] == [
        "A[1].role",
        "A[1].city",
    ]
    assert not cs.row_hits({OTP}, "A[1]", {"role": None, "city": None}, kinds)  # NULL holds nothing


def _rewrite_session(person: Account, **payload) -> None:
    """Put extra keys into the person's stored session payload, written by the session engine's encoder."""
    row = AccountSession.objects.get(account=person)
    store = SessionStore()
    data = {**store.decode(row.session_data), **payload}
    AccountSession.objects.filter(pk=row.pk).update(session_data=store.encode(data))


def _plant_session(person, secret):
    assert Api().login(person.email, PASSWORD).status_code == 200
    _rewrite_session(person, memo={"deep": [secret]})


PLANTS = {
    "Account.approval_reason": lambda p, s: Account.objects.filter(pk=p.pk).update(
        approval_reason=f"code {s}."
    ),
    "Account.mobile": lambda p, s: Account.objects.filter(pk=p.pk).update(mobile=s),
    "Account.id_document_ref": lambda p, s: Account.objects.filter(pk=p.pk).update(
        id_document_ref=f"ref {s}"
    ),
    "Account.sap_id": lambda p, s: account(sap=s),  # an NMIMS participant whose SAP ID is the credential
    "Account.password": lambda p, s: Account.objects.filter(pk=p.pk).update(password=s),
    "PendingProfileChange.new_value": lambda p, s: PendingProfileChange.objects.create(
        account=p, field=ProfileField.EMAIL, new_value=f"{s}@example.test"
    ),
    "Campus.name": lambda p, s: Campus.objects.create(name=f"Campus {s}"),
    "PlatformSettingsHistory.reason": lambda p, s: PlatformSettingsHistory.objects.create(
        version=900, reason=f"because {s}", after={}
    ),
    "PlatformSettingsHistory.before": lambda p, s: PlatformSettingsHistory.objects.create(
        version=900, reason="r", before={"memo": s}, after={}
    ),
    "PlatformSettingsHistory.after": lambda p, s: PlatformSettingsHistory.objects.create(
        version=900, reason="r", after={"memo": {"deep": [s]}}
    ),
    "AccountSession.session_data": _plant_session,
}


@pytest.mark.parametrize("name", PLANTS)
def test_a_credential_planted_in_a_column_of_any_model_is_caught(name):
    """Item 3: the sweep reads every classified model, not only the audit and email tables."""
    secret = "482916" if name != "Account.sap_id" else "48291637"  # sap_id is fixed: equality, any length
    if name == "Account.password":
        secret = SECRET_PASSWORD
    sweep = Sweep()
    sweep.add(secret, "otp")
    person = account(role=Role.VOLUNTEER)
    assert not sweep.violations()  # the same world without the plant is clean
    PLANTS[name](person, secret)
    found = sweep.violations()
    model, column = name.split(".")
    assert found, name
    assert all(hit.split("[")[0] == model and f".{column}:" in hit for hit in found), found
    assert all(secret not in hit for hit in found)


def test_a_session_payload_is_decoded_so_a_credential_inside_it_is_found_but_its_signature_is_not_a_hit():
    person = account(role=Role.VOLUNTEER)
    assert Api().login(person.email, PASSWORD).status_code == 200
    row = AccountSession.objects.get(account=person)
    assert (
        OTP not in row.session_data
    )  # the stored form is signed and encoded: a raw search could not find it
    _rewrite_session(person, memo=OTP)
    assert OTP not in AccountSession.objects.get(pk=row.pk).session_data
    sweep = Sweep()
    sweep.add(OTP, "otp")
    assert sweep.violations() == [f"AccountSession[{row.pk}].session_data: a credential of length 6 appears"]


def test_the_timestamp_skip_applies_to_json_leaves_only_never_to_free_text_columns_or_bodies():
    stamped = f"2026-12-09 10:11:12 {OTP}"  # looks like an ISO timestamp, and holds the code as a whole token
    sweep = Sweep()
    sweep.add(OTP, "otp")
    _record(metadata={"at": stamped})  # a JSON leaf: skipped (timestamps carry microseconds)
    sweep.note_exchange("GET", "/api/x", json.dumps({"at": stamped}).encode())
    assert not sweep.violations()
    _record(reason=stamped)  # a free-text column: swept
    sweep.note_exchange("GET", "/api/y", stamped.encode())  # a non-JSON body: swept
    sweep.log_lines.append(stamped)  # a log line: swept
    found = sweep.violations()
    assert len(found) == 3
    assert any(hit.startswith(f"AuditLog[{AuditAction.OTP_ISSUED}].reason") for hit in found)
    assert any("response to GET /api/y" in hit for hit in found)
    assert any(hit.startswith("log line") for hit in found)


def test_an_aborted_transaction_is_reported_not_silently_skipped():
    sweep = Sweep()
    sweep.add(OTP, "otp")
    transaction.set_rollback(True)  # the outer atomic can no longer be read from
    try:
        assert sweep.violations() == [
            "database not swept: the test's transaction is aborted (needs_rollback), so it cannot be read"
        ]
        assert not Sweep().violations()  # nothing was tracked: nothing to report
    finally:
        transaction.set_rollback(False)
    assert not sweep.violations()


# --- Headers, cookies and streaming bodies ------------------------------------------------------


def _swept(response, secret=TOKEN, kind="setup_token") -> list[str]:
    sweep = Sweep()
    sweep.add(secret, kind)
    sweep.note_response("GET", "/api/x", response)
    return sweep.violations(database=False)


def test_a_credential_in_a_response_header_cookie_location_or_content_disposition_is_caught():
    leaking_header = HttpResponse("ok")
    leaking_header["X-Debug"] = f"seen {TOKEN}"
    assert _swept(leaking_header) == [
        f"response header X-Debug of GET /api/x: a credential of length {len(TOKEN)} appears"
    ]

    cookie = HttpResponse("ok")
    cookie.set_cookie("memo", TOKEN)
    assert _swept(cookie) == [
        f"response cookie memo of GET /api/x: a credential of length {len(TOKEN)} appears"
    ]

    redirect = HttpResponseRedirect(f"/setup?token={TOKEN}")
    assert _swept(redirect) == [
        f"response header Location of GET /api/x: a credential of length {len(TOKEN)} appears"
    ]

    download = FileResponse(io.BytesIO(b"x"), as_attachment=True, filename=f"{TOKEN}.csv")
    found = _swept(download)
    assert len(found) == 1 and "header Content-Disposition" in found[0]


def test_a_clean_response_and_the_ordinary_headers_are_not_flagged():
    response = HttpResponse("ok", content_type="application/json")
    response.set_cookie("csrftoken", "x" * 32)
    response["Location"] = "/api/auth/me"
    assert not _swept(response)
    assert not _swept(response, secret=OTP, kind="otp")


def test_a_streaming_body_is_swept_and_can_still_be_read_by_the_test_afterwards():
    leaking = StreamingHttpResponse(iter([b"id,name\n", f"1,{TOKEN}\n".encode()]), content_type="text/csv")
    assert _swept(leaking) == [f"response to GET /api/x: a credential of length {len(TOKEN)} appears"]
    assert b"".join(leaking.streaming_content) == f"id,name\n1,{TOKEN}\n".encode()  # nothing was lost

    clean = FileResponse(io.BytesIO(b"PNGDATA"), as_attachment=True, filename="id.png")
    assert not _swept(clean)
    assert b"".join(clean.streaming_content) == b"PNGDATA"


def test_the_django_test_client_wrapper_is_installed_on_client_alone_and_catches_every_client_method(
    credential_sweep,
):
    assert "generic" in Client.__dict__  # installed for this test by the autouse fixture, removed afterwards
    person = account(role=Role.COIN_MANAGER)
    api = Api()
    api.login(person.email, PASSWORD)
    api.client.get("/api/auth/me")
    api.client.options("/api/auth/me")
    paths = [(method, path) for method, path, _ in credential_sweep.exchanges]
    assert ("POST", "/api/auth/login") in paths and ("GET", "/api/auth/me") in paths
    assert ("OPTIONS", "/api/auth/me") in paths
    assert any(what.startswith("cookie") for _m, _p, what, _v in credential_sweep.headers)


def test_the_drf_api_client_feeds_the_live_sweep_too(credential_sweep):
    from rest_framework.test import APIClient

    person = account(role=Role.COIN_MANAGER)
    response = APIClient().post("/api/auth/login", {"id": person.email, "password": PASSWORD}, format="json")
    assert response.status_code == 200
    assert PASSWORD in credential_sweep.secrets  # the request body was collected through APIClient
    assert ("POST", "/api/auth/login") in [(m, p) for m, p, _ in credential_sweep.exchanges]
    assert not credential_sweep.violations()


@pytest.mark.credential_sweep_exempt
def test_a_password_echoed_through_the_drf_api_client_is_caught_by_the_live_sweep(
    credential_sweep, monkeypatch
):
    from rest_framework.test import APIClient

    person = account(role=Role.COIN_MANAGER)
    original = account_views.LoginView.post

    def echoing(self, request):
        original(self, request)
        response = account_views.ok({"echo": request.data["password"]})
        response["X-Echo"] = request.data["password"]
        return response

    monkeypatch.setattr(account_views.LoginView, "post", echoing)
    APIClient().post("/api/auth/login", {"id": person.email, "password": PASSWORD}, format="json")
    found = credential_sweep.violations()
    assert f"response to POST /api/auth/login: a credential of length {len(PASSWORD)} appears" in found
    assert (
        f"response header X-Echo of POST /api/auth/login: a credential of length {len(PASSWORD)} appears"
        in found
    )


# --- End to end, on the live sweep (these leak on purpose) --------------------------------------


@pytest.mark.credential_sweep_exempt
def test_a_real_view_made_to_echo_the_password_is_caught_by_the_live_sweep(credential_sweep, monkeypatch):
    person = account(role=Role.COIN_MANAGER)
    original = account_views.LoginView.post

    def echoing(self, request):
        original(self, request)
        return account_views.ok({"echo": request.data["password"]})

    monkeypatch.setattr(account_views.LoginView, "post", echoing)
    assert Api().login(person.email, PASSWORD).json()["echo"] == PASSWORD
    assert credential_sweep.violations() == [
        f"response to POST /api/auth/login: a credential of length {len(PASSWORD)} appears"
    ]


@pytest.mark.credential_sweep_exempt
def test_an_audit_row_made_to_carry_a_really_minted_otp_is_caught_by_the_live_sweep(
    credential_sweep, django_capture_on_commit_callbacks
):
    make_campus()
    with django_capture_on_commit_callbacks(execute=True):
        assert Api().post("/api/auth/signup/nmims", nmims_body()).status_code == 201
    code = last_code()  # minted by the real worker path, found by the wrapper and the outbox
    assert credential_sweep.secrets[code] == {"otp"}
    assert not credential_sweep.violations()
    _record(metadata={"leaked": code})
    assert [h for h in credential_sweep.violations() if h.startswith("AuditLog")]


@pytest.mark.credential_sweep_exempt
def test_a_log_line_made_to_carry_a_really_minted_setup_token_is_caught_by_the_live_sweep(credential_sweep):
    person = account(role=Role.VOLUNTEER)
    token, _hours = credentials.issue_setup_token(person)
    logging.getLogger("apps.accounts").warning("setup email failed for link /setup/%s", token)
    assert [h for h in credential_sweep.violations() if h.startswith("log line")]


# --- The verdict hook itself, proven in a subprocess (pytester) ----------------------------------

INNER_URLS = """
import json

from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.urls import path


def _password(request):
    return json.loads(request.body)["password"]


def echo(request):
    return JsonResponse({"echo": _password(request)})


def header(request):
    response = HttpResponse("ok")
    response["X-Echo"] = _password(request)
    return response


def stream(request):
    return StreamingHttpResponse(iter([b"first line\\n", _password(request).encode()]))


def quiet(request):
    _password(request)
    return JsonResponse({"ok": True})


urlpatterns = [path("echo", echo), path("header", header), path("stream", stream), path("quiet", quiet)]
"""

INNER_HEAD = """
import json

import pytest
from django.test import Client

SECRET = "an inner leaking password"


@pytest.fixture(autouse=True)
def _plain_site(settings):
    settings.ROOT_URLCONF = "echo_urls"
    settings.MIDDLEWARE = []  # no database is touched: the inner tests have no `django_db`


def post(path, client=None):
    body = json.dumps({"password": SECRET})
    return (client or Client()).post(path, body, content_type="application/json")
"""

INNER_CASES = {
    "body": "def test_it():\n    assert post('/echo').status_code == 200\n",
    "header": "def test_it():\n    assert post('/header')['X-Echo'] == SECRET\n",
    "stream": (
        "def test_it():\n    response = post('/stream')\n"
        "    assert b''.join(response.streaming_content) == b'first line\\n' + SECRET.encode()\n"
    ),
    "apiclient": (
        "def test_it():\n    from rest_framework.test import APIClient\n"
        "    assert APIClient().post('/echo', {'password': SECRET}, format='json').status_code == 200\n"
    ),
    "exempt": (
        "@pytest.mark.credential_sweep_exempt\ndef test_it():\n    assert post('/echo').status_code == 200\n"
    ),
    "own_failure": "def test_it():\n    post('/echo')\n    assert 1 == 2, 'the tests own failure message'\n",
    "clean_no_database": "def test_it():\n    assert post('/quiet').status_code == 200\n",
    "database_leak": (
        "@pytest.mark.django_db\n"
        "def test_it():\n"
        "    from apps.festival.models import Campus\n"
        "    post('/quiet')\n"
        "    Campus.objects.create(name=f'Campus {SECRET}')\n"
    ),
    "generic_override": (
        "from django.test import Client as _C\n_C.generic = lambda self, *a, **k: None\n"
        "def test_it():\n    pass\n"
    ),
}


def run_inner(pytester, monkeypatch, case: str):
    """One inner pytest session (a subprocess) running a single tiny test under the project's own fixtures
    and verdict hook (`-p tests.conftest`) with the test settings; its own database name, never used."""
    monkeypatch.setenv("PYTHONPATH", str(BACKEND))
    monkeypatch.setenv("TF_TEST_DB_SUFFIX", f"{os.environ.get('TF_TEST_DB_SUFFIX') or 'x'}_inner")
    pytester.makeconftest('pytest_plugins = ["tests.conftest"]\n')
    pytester.makepyfile(echo_urls=INNER_URLS)
    pytester.makepyfile(test_inner=INNER_HEAD + INNER_CASES[case])
    return pytester.runpytest_subprocess("--ds=config.settings.test", "-p", "no:cacheprovider", "-rA")


VERDICT = "*credential sweep found a credential outside its allowed places*"


@pytest.mark.parametrize(
    ("case", "line"),
    [
        ("body", "*response to POST /echo: a credential of length 25 appears*"),
        ("header", "*response header X-Echo of POST /header: a credential of length 25 appears*"),
        ("stream", "*response to POST /stream: a credential of length 25 appears*"),
        ("apiclient", "*response to POST /echo: a credential of length 25 appears*"),
    ],
)
def test_a_non_exempt_test_that_leaks_through_the_client_fails_with_the_sweep_verdict(
    pytester, monkeypatch, case, line
):
    """S1: the verdict hook really fails a leaking test (the leak: a submitted password echoed back in a body,
    a header, a streamed body, or through DRF's APIClient). A streamed body is still readable by the test
    (its own assertion on the body does not fail)."""
    result = run_inner(pytester, monkeypatch, case)
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines([VERDICT, line])
    result.stdout.no_fnmatch_line("*AssertionError*")  # the failure is the verdict, not the test's own check
    assert "an inner leaking password" not in result.stdout.str()  # the report never carries the credential


def test_a_test_that_already_fails_keeps_its_own_failure_and_gets_no_sweep_verdict(pytester, monkeypatch):
    result = run_inner(pytester, monkeypatch, "own_failure")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*the tests own failure message*"])
    result.stdout.no_fnmatch_line(VERDICT)


def test_a_database_row_holding_a_credential_fails_a_test_that_has_database_access(pytester, monkeypatch):
    """The database part of the verdict is not silently off: a test with `django_db` that stores the submitted
    password in a row of any model (here a campus name) fails with the sweep verdict."""
    result = run_inner(pytester, monkeypatch, "database_leak")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines([VERDICT, "*Campus[[]*].name: a credential of length 25 appears*"])


def test_an_exempt_test_that_leaks_on_purpose_passes(pytester, monkeypatch):
    run_inner(pytester, monkeypatch, "exempt").assert_outcomes(passed=1)


def test_a_test_without_database_access_that_tracked_a_credential_does_not_error(pytester, monkeypatch):
    """N4: the database part of the verdict is judged only when the test has database access."""
    run_inner(pytester, monkeypatch, "clean_no_database").assert_outcomes(passed=1)


def test_the_sweep_refuses_to_replace_a_generic_that_the_django_client_starts_defining(pytester, monkeypatch):
    """N6: no silent replacement (raising=False) of a real override."""
    result = run_inner(pytester, monkeypatch, "generic_override")
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["*django.test.Client now defines generic()*"])
