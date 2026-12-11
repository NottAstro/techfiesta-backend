"""A plain security notice to the OLD address when an email change is confirmed (OD-42, ED-02).

Queued by `confirm_change` in the confirmation transaction, only on the success branch of an EMAIL change:
nothing on a taken value, a wrong, expired or superseded code, or a SAP ID change. The template carries one
placeholder, `changed_at` (no greeting or name: the holder of the account can set the name), and no link, code
or address. It is no credential or decision template, so the retire step and a later suspension do not cancel
it, and the worker sends it without taking the account lock. Audit rows are unchanged (SD-88).
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.core import mail
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts import passwords
from apps.accounts.models import Account, AccountState, EmailOtp, OtpPurpose
from apps.audit.models import AuditLog
from apps.notifications import rendering, service
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.templates import (
    CREDENTIAL_TEMPLATES,
    DECISION_TEMPLATES,
    REGISTRY,
    Kind,
    Template,
)
from tests.accounts.auth_api import PASSWORD, Api, account, last_code
from tests.accounts.profile_api import VERIFY, patch, signed_in, student
from tests.notifications.template_helpers import deliver

pytestmark = pytest.mark.django_db
NEW_EMAIL = "fresh.address@example.com"
THIRD_EMAIL = "third.mailbox@example.net"
KEY = "email_changed"


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _ask(api: Api, sent, **fields):
    return sent(lambda: patch(api, {"current": PASSWORD, **fields}))


def _confirm(api: Api, sent, purpose=OtpPurpose.EMAIL_CHANGE, code=None):
    return sent(lambda: api.post(VERIFY, {"purpose": purpose, "otp": code or last_code()}))


def _notices() -> list[EmailLog]:
    return list(EmailLog.objects.filter(template=KEY).order_by("pk"))


def _change(api: Api, sent, new: str) -> None:
    assert _ask(api, sent, email=new).status_code == 200
    assert _confirm(api, sent).status_code == 200


# --- the template ----


@pytest.mark.srs("OD-42", scope="infrastructure")
def test_the_template_is_a_security_notice_with_one_required_placeholder_and_no_credential_role():
    spec = REGISTRY[KEY]
    assert Template.EMAIL_CHANGED == KEY and spec.kind == Kind.SECURITY
    assert spec.names == ("changed_at",) and spec.required_names == ("changed_at",)
    assert Template.EMAIL_CHANGED not in CREDENTIAL_TEMPLATES | DECISION_TEMPLATES
    assert "@" not in spec.subject + spec.body and "http" not in spec.body


@pytest.mark.srs("OD-42", scope="infrastructure")
def test_an_admin_edit_with_a_link_a_domain_or_an_unknown_placeholder_is_refused():
    spec = REGISTRY[KEY]
    ok = "Changed at {{ changed_at }}. Contact the organisers."
    assert rendering.validate(spec, "Techfiesta '26: changed", ok) == {}
    for body in (
        ok + " https://evil.example/login",
        ok + " write to a@evil.example",
        ok + " see evil.example",
    ):
        assert "body" in rendering.validate(spec, "Techfiesta '26: changed", body), body
    assert "body" in rendering.validate(spec, "Techfiesta '26: changed", "{{ greeting }} " + ok)
    assert "body" in rendering.validate(spec, "Techfiesta '26: changed", "{{ name }} " + ok)
    assert "body" in rendering.validate(spec, "Techfiesta '26: changed", "No time given.")  # required


# --- when it is sent ----


@pytest.mark.srs("OD-42", "FR-TEAM-50", scope="infrastructure")
def test_a_confirmed_email_change_queues_one_notice_to_the_old_address_with_the_shared_correlation_id(sent):
    person = student()
    old = person.email
    api = signed_in(person)
    _change(api, sent, NEW_EMAIL)
    (row,) = _notices()
    assert row.recipient == old and row.account_id == person.pk and row.trigger == "profile.email_changed"
    assert row.state == EmailState.SENT
    changed = AuditLog.objects.get(
        target_type="account", target_id=str(person.pk), action="identity.profile_changed"
    )
    assert row.correlation_id == changed.correlation_id
    (message,) = [m for m in mail.outbox if m.subject == "Techfiesta '26: your email address was changed"]
    assert message.to == [old]
    local = timezone.localtime(row.created_at).strftime("%d %b %Y, %H:%M %Z")
    assert local in message.body
    assert "@" not in message.body and "http" not in message.body.lower()
    for part in (NEW_EMAIL.split("@")[0], "example.com", old.split("@")[0]):
        assert part not in message.body and part not in message.subject
    assert "Test Person" not in message.body and "Hello" not in message.body  # no greeting, no name
    assert "contact the organisers immediately" in message.body


@pytest.mark.srs("OD-42", scope="infrastructure")
def test_a_to_b_to_c_sends_one_notice_to_a_and_then_one_to_b(sent):
    person = student()
    first = person.email
    api = signed_in(person)
    _change(api, sent, NEW_EMAIL)
    _change(api, sent, THIRD_EMAIL)
    assert [row.recipient for row in _notices()] == [first, NEW_EMAIL]
    assert [m.to for m in mail.outbox if m.subject.endswith("your email address was changed")] == [
        [first],
        [NEW_EMAIL],
    ]


@pytest.mark.srs("OD-42", scope="infrastructure")
def test_no_notice_for_a_value_taken_a_wrong_code_an_expired_code_or_a_superseded_code(sent):
    person = student()
    api = signed_in(person)
    # A wrong code.
    assert _ask(api, sent, email=NEW_EMAIL).status_code == 200
    code = last_code()
    wrong = "000000" if code != "000000" else "111111"
    assert _confirm(api, sent, code=wrong).status_code == 400
    # A superseded code: the second request retires the first.
    assert _ask(api, sent, email=THIRD_EMAIL).status_code == 200
    assert _confirm(api, sent, code=code).status_code == 400
    # An expired code.
    EmailOtp.objects.filter(account=person, consumed_at__isnull=True).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )
    assert _confirm(api, sent).status_code == 400
    # The value taken in between.
    assert _ask(api, sent, email=NEW_EMAIL).status_code == 200
    code = last_code()
    taker = account()
    Account.objects.filter(pk=taker.pk).update(email=NEW_EMAIL)
    assert _confirm(api, sent, code=code).status_code == 400
    assert _notices() == []
    assert Account.objects.get(pk=person.pk).email == person.email


@pytest.mark.srs("OD-42", scope="infrastructure")
def test_a_sap_id_change_sends_no_notice(sent):
    person = student()
    api = signed_in(person)
    assert _ask(api, sent, sap="70099998888").status_code == 200
    assert _confirm(api, sent, OtpPurpose.SAP_CHANGE).status_code == 200
    assert Account.objects.get(pk=person.pk).sap_id == "70099998888"
    assert _notices() == []


# --- delivery ----


@pytest.mark.srs("OD-42", scope="infrastructure")
def test_the_retire_step_and_a_later_suspension_do_not_cancel_the_notice(django_capture_on_commit_callbacks):
    person = student()
    api = signed_in(person)
    with django_capture_on_commit_callbacks(execute=False):  # nothing is dispatched: the row stays PENDING
        assert patch(api, {"current": PASSWORD, "email": NEW_EMAIL}).status_code == 200
    # The EMAIL_CHANGE code is minted by the worker; deliver the profile email to read it.
    for pending in EmailLog.objects.filter(template="profile_otp"):
        assert deliver(pending.pk) == EmailState.SENT
    with django_capture_on_commit_callbacks(execute=False):
        assert api.post(VERIFY, {"purpose": OtpPurpose.EMAIL_CHANGE, "otp": last_code()}).status_code == 200
    (row,) = _notices()
    assert row.state == EmailState.PENDING  # the retire step cancelled credential emails only
    with transaction.atomic():
        Account.objects.filter(pk=person.pk).update(state=AccountState.SUSPENDED)
        passwords.revoke_issued_credentials(Account.objects.get(pk=person.pk))
        service.cancel_pending_credential_emails(Account.objects.get(pk=person.pk))
    row.refresh_from_db()
    assert row.state == EmailState.PENDING
    assert deliver(row.pk) == EmailState.SENT
    assert mail.outbox[-1].to == [person.email]


@pytest.mark.srs("OD-42", scope="infrastructure")
def test_the_worker_sends_the_notice_without_taking_the_account_lock(django_capture_on_commit_callbacks):
    person = student()
    row = EmailLog.objects.create(
        recipient=person.email,
        template=KEY,
        trigger="profile.email_changed",
        account=person,
        correlation_id="00000000-0000-0000-0000-000000000042",
    )
    with CaptureQueriesContext(connection) as queries:
        assert deliver(row.pk) == EmailState.SENT
    locks = [q["sql"] for q in queries if 'FROM "accounts_account"' in q["sql"] and "FOR " in q["sql"]]
    assert locks == []
    assert mail.outbox[-1].to == [person.email]


@pytest.mark.srs("OD-42", "SD-88", scope="infrastructure")
def test_the_audit_rows_hold_neither_address(sent):
    person = student()
    old = person.email
    api = signed_in(person)
    _change(api, sent, NEW_EMAIL)
    dumped = " ".join(
        json.dumps(row.metadata)
        + " "
        + " ".join(str(getattr(row, c.name)) for c in AuditLog._meta.concrete_fields)
        for row in AuditLog.objects.filter(target_type="account", target_id=str(person.pk))
    )
    assert NEW_EMAIL not in dumped and old not in dumped
    # The notice adds no audit action: SD-88 rows are unchanged.
    assert not AuditLog.objects.filter(action__icontains="email_changed").exists()
