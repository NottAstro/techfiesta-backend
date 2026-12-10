"""Profile-change audit rows hold field names, never personal values (P-7 as decided after the audit, AUD-01).

NFR-PRIV-3 (personal data is purgeable; the audit log is immutable, so it must not hold it), FR-TEAM-52
(profile changes "must be audited"), FR-AUD-2 and FR-AUD-3 (each record names who, what, when and where). The
record says that `name` and `phone` changed, not what they were or became. `PendingProfileChange` is a mutable
table and still holds the pending value (see the Task 12 retention note); this test is about the audit log.
"""

from __future__ import annotations

import json

import pytest
from django.core import mail
from django.core.cache import cache
from django.db.models import Q

from apps.accounts.models import Account, OtpPurpose
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, last_code
from tests.accounts.profile_api import VERIFY, campus_named, patch, signed_in, student

pytestmark = pytest.mark.django_db
OTHER_CAMPUS = "Test Campus South"
NEW_VALUES = {
    "name": "Asha V. Verma",
    "phone": "9123456789",
    "program": "MBA",
    "campus": OTHER_CAMPUS,
}
NEW_SAP, NEWER_SAP = "70099998888", "70077776666"
NEW_EMAIL, NEWER_EMAIL = "fresh.address@example.com", "another.address@example.com"


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _account_rows(person: Account) -> list[AuditLog]:
    return list(
        AuditLog.objects.filter(
            Q(actor=person) | Q(participant=person) | Q(target_type="account", target_id=str(person.pk))
        ).order_by("id")
    )


def _text(row: AuditLog) -> str:
    """Every column of an audit row, and its metadata JSON, as one string."""
    columns = " ".join(str(getattr(row, column.name)) for column in AuditLog._meta.concrete_fields)
    return columns + " " + json.dumps(row.metadata)


def _ask(api: Api, sent, **fields):
    response = sent(lambda: patch(api, {"current": PASSWORD, **fields}))
    assert response.status_code == 200, response.content
    return response


def _confirm(api: Api, purpose: str) -> None:
    response = api.post(VERIFY, {"purpose": purpose, "otp": last_code()})
    assert response.status_code == 200, response.content


@pytest.mark.srs("NFR-PRIV-3", "FR-TEAM-52", "FR-AUD-2", "FR-AUD-3", scope="infrastructure")
def test_no_old_or_new_personal_value_appears_anywhere_in_the_accounts_audit_rows(sent):
    person = student()
    old_values = [person.full_name, person.mobile, person.programme, person.campus.name, person.email]
    old_values.append(person.sap_id)
    campus_named(OTHER_CAMPUS)
    api = signed_in(person)

    assert patch(api, {**NEW_VALUES, "year": "3"}).status_code == 200  # direct fields
    # Exactly three code requests follow: the default per-account OTP request limit (3 per window). A fourth
    # held change needs that limit raised in this test first (TQ-7), or the request is refused with 429.
    _ask(api, sent, sap=NEW_SAP)  # a held SAP ID change, confirmed
    _confirm(api, OtpPurpose.SAP_CHANGE)
    _ask(api, sent, sap=NEWER_SAP)  # a second SAP ID change, retired when the email changes (P-5)
    _ask(api, sent, email=NEW_EMAIL)  # a held email change, confirmed
    _confirm(api, OtpPurpose.EMAIL_CHANGE)
    # Since DR-4 the OTP-request unit is reserved before the current-password check (no store call under the
    # row lock), so with the three requests above spent a fourth answers 429 before 401. This step is about
    # the wrong-current audit row, so start a fresh request window for it.
    cache.clear()
    wrong = patch(api, {"current": "not the password", "name": "Not Applied", "email": NEWER_EMAIL})
    assert wrong.status_code == 401  # the wrong-current audit row carries no value either
    assert mail.outbox  # the worker ran: codes were sent, none of them recorded

    person.refresh_from_db()
    assert (person.sap_id, person.email) == (NEW_SAP, NEW_EMAIL)
    rows = _account_rows(person)
    changed = [row for row in rows if row.action == AuditAction.PROFILE_CHANGED]
    assert len(changed) == 3  # the direct fields, the SAP ID, the email: one record each
    assert set(changed[0].metadata["fields"]) == {"name", "phone", "program", "year", "campus"}
    assert [row.metadata["fields"] for row in changed[1:]] == [["sap"], ["email"]]
    assert all("changes" not in row.metadata for row in rows)
    assert any("retired_pending_change_ids" in row.metadata for row in changed)

    forbidden = [
        *old_values,
        *NEW_VALUES.values(),
        NEW_SAP,
        NEWER_SAP,
        NEW_EMAIL,
        NEWER_EMAIL,
        "Not Applied",
        PASSWORD,
    ]
    for row in rows:
        text = _text(row)
        for value in forbidden:
            assert value not in text, f"{value!r} found in {row.action} audit row {row.pk}"


@pytest.mark.srs("NFR-PRIV-3", "FR-TEAM-52", scope="infrastructure")
def test_a_value_taken_confirmation_records_no_value_either(sent):
    person, other = student(), student(sap="70055554444")
    api = signed_in(person)
    _ask(api, sent, email=NEW_EMAIL)
    Account.objects.filter(pk=other.pk).update(email=NEW_EMAIL)  # the address is taken before it is confirmed
    response = api.post(VERIFY, {"purpose": OtpPurpose.EMAIL_CHANGE, "otp": last_code()})
    assert response.status_code == 400, response.content
    (verified,) = [r for r in _account_rows(person) if r.action == AuditAction.OTP_VERIFIED]
    assert verified.metadata["outcome"] == "value_taken"
    assert all(NEW_EMAIL not in _text(row) for row in _account_rows(person))
