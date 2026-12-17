"""Restoring a taken-over participant account (ED-C4, owner decision of 17 December 2026).

`POST /api/admin/accounts/:id/recover`: one Admin, after checking an identity document in person, sets the
address the person chose, ends everything the previous holder had and forces a new password through the
emailed reset. Admin only, participants only, never self, with a written reason and one audit row.
"""

from __future__ import annotations

import hashlib
import hmac

import pytest
from django.core import mail
from django.db import transaction

from apps.accounts.models import (
    Account,
    AccountState,
    CredentialSetupToken,
    EmailOtp,
    OtpPurpose,
    PasswordResetToken,
    PendingProfileChange,
    Role,
    SecurityState,
)
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.templates import Template
from tests.accounts.auth_api import PASSWORD, Api, account, last_code, refused
from tests.accounts.profile_api import VERIFY, patch, signed_in
from tests.notifications.template_helpers import deliver

pytestmark = pytest.mark.django_db

NEW_COLLEGE = "restored.student@nmims.in"
NEW_OUTSIDE = "restored.person@example.org"
ATTACKER = "attacker.mailbox@nmims.in"
REASON = "Came to the help desk; says the account was taken over."


def url(target) -> str:
    return f"/api/admin/accounts/{target if isinstance(target, int) else target.pk}/recover"


def body(email: str = NEW_COLLEGE, document: str = "NMIMS_ID_CARD", reason: str = REASON) -> dict:
    return {"email": email, "identity_document": document, "reason": reason}


def admin_api() -> Api:
    return signed_in(account(role=Role.ADMIN))


def student() -> Account:
    return account(sap="70022233344")


def external() -> Account:
    return account()


def fresh(person) -> Account:
    return Account.objects.get(pk=person.pk)


def recoveries(person) -> list[AuditLog]:
    return list(AuditLog.objects.filter(action=AuditAction.ACCOUNT_RECOVERED, target_id=str(person.pk)))


def untouched(person) -> None:
    now = fresh(person)
    assert (now.email, now.password, now.security_state) == (person.email, person.password, "NONE")
    assert recoveries(person) == []


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


# --- success -----------------------------------------------------------------------------------------------


def test_the_admin_sets_the_new_address_and_the_old_password_and_sessions_stop_working(sent):
    person = student()
    holder = signed_in(person)
    response = sent(lambda: admin_api().post(url(person), body(email=f"  {NEW_COLLEGE.upper()} ")))
    assert response.status_code == 200, response.content
    summary = response.json()["account"]
    assert (summary["id"], summary["email"], summary["security_state"]) == (
        person.pk,
        NEW_COLLEGE,
        "FORCE_PASSWORD_RESET",
    )
    now = fresh(person)
    assert now.email == NEW_COLLEGE and not now.has_usable_password()
    assert (now.security_state, now.state) == (SecurityState.FORCE_PASSWORD_RESET, AccountState.ACTIVE)
    assert (now.unique_user_id, now.sap_id) == (person.unique_user_id, person.sap_id)  # FR-TEAM-18
    assert holder.get("/api/auth/me").status_code == 401
    for identifier in (person.email, NEW_COLLEGE, person.sap_id, person.unique_user_id):
        assert Api().login(identifier, PASSWORD).status_code == 401


def test_the_person_sets_a_new_password_with_the_code_sent_to_the_new_address_only(sent):
    person = student()
    response = sent(lambda: admin_api().post(url(person), body()))
    assert response.status_code == 200
    rows = {row.template: row for row in EmailLog.objects.filter(account_id=person.pk)}
    assert rows[Template.RESET_OTP].recipient == NEW_COLLEGE
    assert rows[Template.EMAIL_CHANGED].recipient == person.email  # the old address is told
    for row in rows.values():
        deliver(row.pk)
    by_recipient = {message.to[0]: message for message in mail.outbox}
    assert (
        NEW_COLLEGE not in by_recipient[person.email].body
        and "code is" not in by_recipient[person.email].body
    )
    code_mail = by_recipient[NEW_COLLEGE].body
    code = code_mail.split("code is: ")[1][:6]
    assert code not in response.content.decode()  # the Admin sees no code, password or token
    api = Api()
    verified = api.post("/api/auth/password/reset/verify", {"id": NEW_COLLEGE, "otp": code})
    assert verified.status_code == 200, verified.content
    done = api.post(
        "/api/auth/password/reset/complete",
        {
            "reset_token": verified.json()["reset_token"],
            "new_password": "a brand new password",
            "new_password_confirm": "a brand new password",
        },
    )
    assert done.status_code == 200, done.content
    assert Api().login(NEW_COLLEGE, "a brand new password").status_code == 200
    assert fresh(person).security_state == SecurityState.NONE


def test_pending_changes_codes_tokens_and_queued_credential_emails_are_all_ended(sent):
    person = student()
    holder = signed_in(person)
    assert sent(lambda: patch(holder, {"current": PASSWORD, "email": ATTACKER})).status_code == 200
    email_code = last_code()
    assert sent(lambda: patch(holder, {"current": PASSWORD, "sap": "70099988877"})).status_code == 200
    anonymous = Api()
    assert (
        sent(lambda: anonymous.post("/api/auth/password/reset/request", {"id": person.email})).status_code
        == 200
    )
    verified = anonymous.post("/api/auth/password/reset/verify", {"id": person.email, "otp": last_code()})
    token = verified.json()["reset_token"]
    with transaction.atomic():  # one more reset email, still queued for the old address
        EmailLog.objects.create(
            recipient=person.email,
            template=Template.RESET_OTP,
            trigger="reset.request",
            account=person,
            purpose=OtpPurpose.PASSWORD_RESET,
            correlation_id=EmailLog.objects.first().correlation_id,
        )

    assert sent(lambda: admin_api().post(url(person), body())).status_code == 200

    assert not PendingProfileChange.objects.filter(account_id=person.pk, consumed_at__isnull=True).exists()
    # The one live code is the recovery's own, minted when its email to the new address was sent.
    live = EmailOtp.objects.filter(account_id=person.pk, consumed_at__isnull=True)
    assert [code.purpose for code in live] == [OtpPurpose.PASSWORD_RESET]
    assert [m.to for m in mail.outbox if "code is" in m.body][-1] == [NEW_COLLEGE]
    assert not PasswordResetToken.objects.filter(account_id=person.pk, consumed_at__isnull=True).exists()
    assert not CredentialSetupToken.objects.filter(account_id=person.pk, consumed_at__isnull=True).exists()
    stale = EmailLog.objects.filter(account_id=person.pk, recipient__in=[person.email, ATTACKER])
    assert not stale.exclude(template=Template.EMAIL_CHANGED).filter(state=EmailState.PENDING).exists()
    completed = anonymous.post(
        "/api/auth/password/reset/complete",
        {
            "reset_token": token,
            "new_password": "attacker password",
            "new_password_confirm": "attacker password",
        },
    )
    assert completed.status_code == 400 and not fresh(person).has_usable_password()
    confirm = holder.post(VERIFY, {"purpose": "EMAIL_CHANGE", "otp": email_code})
    assert confirm.status_code == 401 and fresh(person).email == NEW_COLLEGE


def test_an_external_participant_is_restored_with_a_government_photo_id():
    person = external()
    response = admin_api().post(url(person), body(email=NEW_OUTSIDE, document="GOVERNMENT_PHOTO_ID"))
    assert response.status_code == 200, response.content
    assert fresh(person).email == NEW_OUTSIDE


def test_one_audit_row_records_the_admin_the_reason_and_the_document_type_but_no_address():
    person = student()
    admin = account(role=Role.ADMIN)
    assert signed_in(admin).post(url(person), body()).status_code == 200
    (row,) = recoveries(person)
    assert (row.actor_id, row.actor_role, row.participant_id) == (admin.pk, "ADMIN", person.pk)
    assert row.reason == REASON
    assert (row.previous_status, row.new_status) == ("NONE", "FORCE_PASSWORD_RESET")
    assert row.metadata["identity_document"] == "NMIMS_ID_CARD"
    assert "@" not in str(row.metadata)


def test_the_audit_row_carries_keyed_hashes_of_the_old_and_new_addresses(settings):
    """Mutation caught: a raw address, an unkeyed digest, or the two the same way round."""
    person = student()
    old = person.email
    assert admin_api().post(url(person), body()).status_code == 200
    (row,) = recoveries(person)

    def keyed(address: str) -> str:
        key = settings.CREDENTIAL_HMAC_KEY.encode()
        return hmac.new(key, f"audit-email:{address.lower()}".encode(), hashlib.sha256).hexdigest()

    assert row.metadata["old_email_hmac"] == keyed(old)
    assert row.metadata["new_email_hmac"] == keyed(NEW_COLLEGE)
    for address in (old, NEW_COLLEGE):
        assert address not in f"{row.metadata}{row.reason}"
        assert hashlib.sha256(address.encode()).hexdigest() not in str(row.metadata)


def test_an_account_already_restored_can_be_restored_again_to_correct_a_mistyped_address():
    person = student()
    api = admin_api()
    assert api.post(url(person), body(email="typo@nmims.in")).status_code == 200
    assert api.post(url(person), body()).status_code == 200
    assert fresh(person).email == NEW_COLLEGE and len(recoveries(person)) == 2


# --- refusals ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("role", [r for r in Role.values if r != Role.ADMIN])
def test_no_role_but_the_admin_may_restore_an_account(role):
    person = student()
    response = signed_in(account(role=role)).post(url(person), body())
    refused(response, 403, "FORBIDDEN")
    untouched(person)


def test_an_anonymous_caller_and_a_request_without_csrf_are_refused():
    person = student()
    refused(Api().post(url(person), body()), 401, "AUTHENTICATION_REQUIRED")
    assert admin_api().post(url(person), body(), csrf=False).status_code == 403
    untouched(person)


@pytest.mark.parametrize("role", [r for r in Role.values if r != Role.PARTICIPANT])
def test_a_staff_or_admin_target_is_refused(role):
    target = account(role=role)
    response = admin_api().post(url(target), body())
    assert "account" in refused(response, 400, "VALIDATION_FAILED")["errors"]
    untouched(target)


def test_the_admin_cannot_use_it_on_their_own_account():
    admin = account(role=Role.ADMIN)
    refused(signed_in(admin).post(url(admin), body()), 403, "FORBIDDEN")
    untouched(admin)


def test_an_unknown_account_is_not_found():
    refused(admin_api().post(url(999999), body()), 404, "NOT_FOUND")


@pytest.mark.parametrize(
    "state", [AccountState.SUSPENDED, AccountState.PENDING_OTP, AccountState.PENDING_APPROVAL, "REJECTED"]
)
def test_only_an_active_account_is_restored(state):
    """FR-TEAM-15n: a suspended account must not be recoverable; reinstate it first."""
    target = account(state=state)
    response = admin_api().post(url(target), body(email=NEW_OUTSIDE, document="GOVERNMENT_PHOTO_ID"))
    assert "account" in refused(response, 400, "VALIDATION_FAILED")["errors"]
    untouched(target)


@pytest.mark.parametrize("placeholder", ["expired-7@expired-signup.invalid", "purged-7@purged.invalid"])
def test_a_purged_or_expired_account_is_not_restored(placeholder):
    person = external()
    Account.objects.filter(pk=person.pk).update(email=placeholder)
    response = admin_api().post(url(person), body(email=NEW_OUTSIDE, document="GOVERNMENT_PHOTO_ID"))
    assert "account" in refused(response, 400, "VALIDATION_FAILED")["errors"]
    assert fresh(person).email == placeholder and recoveries(person) == []


@pytest.mark.parametrize(
    ("make", "document"), [(student, "GOVERNMENT_PHOTO_ID"), (external, "NMIMS_ID_CARD")]
)
def test_the_document_must_be_the_one_for_the_kind_of_participant(make, document):
    person = make()
    response = admin_api().post(url(person), body(document=document))
    assert "identity_document" in refused(response, 400, "VALIDATION_FAILED")["errors"]
    untouched(person)


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"email": "someone@gmail.com"}, "email"),
        ({"email": "not-an-address"}, "email"),
        ({"email": ""}, "email"),
        ({"identity_document": "PASSPORT_NUMBER_K1234567"}, "identity_document"),
        ({"identity_document": ""}, "identity_document"),
        ({"reason": "   "}, "reason"),
    ],
)
def test_the_input_is_checked_field_by_field(changes, field):
    person = student()
    response = admin_api().post(url(person), {**body(), **changes})
    assert field in refused(response, 400, "VALIDATION_FAILED")["errors"]
    untouched(person)


def test_a_reserved_undeliverable_address_is_refused_for_an_external_participant():
    person = external()
    response = admin_api().post(url(person), body(email="x@purged.invalid", document="GOVERNMENT_PHOTO_ID"))
    assert "email" in refused(response, 400, "VALIDATION_FAILED")["errors"]
    untouched(person)


def test_the_current_address_is_refused():
    person = student()
    Account.objects.filter(pk=person.pk).update(email=NEW_COLLEGE)
    response = admin_api().post(url(person), body(email=NEW_COLLEGE.upper()))
    assert "email" in refused(response, 400, "VALIDATION_FAILED")["errors"]
    assert recoveries(person) == []


def test_a_taken_address_is_refused_without_saying_whose_it_is():
    person, other = student(), account(role=Role.VOLUNTEER)
    Account.objects.filter(pk=other.pk).update(email=NEW_COLLEGE)
    response = admin_api().post(url(person), body(email=NEW_COLLEGE.upper()))
    payload = refused(response, 400, "VALIDATION_FAILED")
    assert payload["errors"] == {"email": "An account with this email already exists."}
    assert str(other.pk) not in payload["message"] and other.full_name not in response.content.decode()
    untouched(person)


def test_attempts_are_rate_limited_per_admin():
    api = admin_api()
    for _ in range(10):
        assert api.post(url(999999), body()).status_code == 404
    response = api.post(url(999999), body())
    refused(response, 429, "RATE_LIMITED")
    assert int(response["Retry-After"]) > 0
    person = student()
    assert admin_api().post(url(person), body()).status_code == 200  # another Admin's own allowance


def test_a_failure_part_way_leaves_everything_as_it_was(monkeypatch):
    person = student()
    api = admin_api()

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("apps.accounts.services.recovery.queue_email", broken)
    api.client.raise_request_exception = False
    assert api.post(url(person), body()).status_code == 500
    untouched(person)
