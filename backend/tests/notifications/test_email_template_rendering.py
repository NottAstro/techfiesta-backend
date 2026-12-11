# ruff: noqa: S101  (test assertions)
"""How a template becomes an email (4.7a plan §5, §12; ET-3, 5, 8, 13, 14, 21; review M-1, L-1).

Everything goes through the real worker (`service.deliver`) into Django's in-memory outbox.
"""

from __future__ import annotations

import dataclasses
import logging
import re
import smtplib
from datetime import timedelta

import pytest
from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone

from apps.accounts.models import Account, AccountState, EmailOtp, OtpPurpose, Role
from apps.festival.service import current_settings
from apps.notifications import service, templates
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.templates import REGISTRY, Placeholder
from tests.notifications.template_helpers import (
    admin,
    deliver,
    person,
    queue,
    ready_row,
    save_version,
)

pytestmark = pytest.mark.django_db

CODE = re.compile(r"code is: (\d{6})")
LINK = re.compile(r"(\S+\?token=\S+)")


def _phase2(key: str, name: str, row, body: str) -> tuple[str, str]:
    """The Phase 2 output, copied from the code as it was before 4.7a (apps/notifications/templates.py at
    4fcc9d8), with the values the worker minted read back from the sent email."""
    greeting = f"Hello {name}," if name else "Hello,"
    settings_row = current_settings()
    if key in ("signup_otp", "reset_otp", "profile_otp"):
        heading, use = {
            "signup_otp": ("verify your email", "email verification"),
            "reset_otp": ("password reset code", "password reset"),
            "profile_otp": ("confirm your profile change", "profile change confirmation"),
        }[key]
        code = CODE.search(body).group(1)
        minutes = settings_row.otp_validity_minutes
        return f"Techfiesta '26: {heading}", (
            f"{greeting}\n\n"
            f"Your Techfiesta '26 {use} code is: {code}\n\n"
            f"It is valid for {minutes} minutes and can be used once. "
            "If you did not ask for it, ignore this email.\n"
        )
    if key == "staff_setup_link":
        link = LINK.search(body).group(1)
        hours = settings_row.setup_link_validity_hours
        return "Techfiesta '26: set up your staff account", (
            f"{greeting}\n\n"
            "A Techfiesta '26 staff account has been created for you. Set your password here:\n\n"
            f"{link}\n\n"
            f"The link works once and expires in {hours} hours. "
            "If you were not expecting it, ignore this email.\n"
        )
    if key == "external_approved":
        return "Techfiesta '26: your account is approved", (
            f"{greeting}\n\n"
            "Your Techfiesta '26 account has been approved. You can now sign in.\n\n"
            f"Your Unique User ID is {row.account.unique_user_id}.\n"
        )
    if key == "external_rejected":
        return "Techfiesta '26: your account application", (
            f"{greeting}\n\n"
            "Your Techfiesta '26 account application was not approved.\n\n"
            f"Reason: {row.account.approval_reason}\n\n"
            "You may reapply with corrected details.\n"
        )
    if key == "email_changed":  # OD-42 (ED-02): added with the notice; no greeting, no name, no address
        when = timezone.localtime(row.created_at).strftime("%d %b %Y, %H:%M %Z")
        return "Techfiesta '26: your email address was changed", (
            f"The email address of your Techfiesta '26 account was changed on {when}.\n\n"
            "Messages for the account now go to the new address.\n\n"
            "If you did not make this change, contact the organisers immediately.\n"
        )
    if key.startswith("accommodation_"):  # 4.13a: new texts, written out here line by line
        member = name if name else "A named person"
        ref = row.purpose
        nl = chr(10)
        if key == "accommodation_confirmed":
            return "Techfiesta: your accommodation is confirmed", nl.join(
                [
                    greeting,
                    "",
                    f"Your Techfiesta accommodation booking {ref} is confirmed.",
                    "",
                    "Covered nights: 10 Feb 2027 to 12 Feb 2027 (3 nights).",
                    "Your stay: arrival 10 Feb 2027, departure 13 Feb 2027.",
                    "Amount paid: Rs 1,000.",
                    f"Group: {member}.",
                    "",
                ]
            )
        if key == "accommodation_rejected":
            return "Techfiesta: your accommodation application", nl.join(
                [
                    greeting,
                    "",
                    f"The organisers did not accept your accommodation application {ref}.",
                    "",
                    "Reason: Test reason.",
                    "",
                ]
            )
        return "Techfiesta: accommodation payment received", nl.join(
            [
                greeting,
                "",
                f"Your payment for accommodation application {ref} has been received. "
                "The organisers will review it, and you will be emailed when it is decided.",
                "",
            ]
        )
    if key == "topup_confirmed":  # 4.11a plan section 8.3: the wording as the plan states it
        from apps.ledger.models import LedgerEntry
        from apps.topups.models import TopUp

        topup = TopUp.objects.get(confirmation_email_id=row.pk)
        transaction_id = LedgerEntry.objects.get(pk=topup.credit_entry_id).ref
        return "Techfiesta '26: your coin top-up is confirmed", (
            f"{greeting}\n\n"
            f"Your top-up {topup.ref} is confirmed.\n\n"
            f"Amount paid: Rs {topup.amount_paise // 100}\n"
            f"Coins credited: {topup.coins}\n"
            f"Rate applied: 1 rupee = {topup.rate_coins_per_rupee} coins\n"
            f"Transaction ID: {transaction_id}\n\n"
            "Please note:\n"
            "No expiry has been set yet. The organisers may set one, and coins have no value after it.\n"
            "Top-ups are non-refundable.\n"
            "Coins cannot be converted back into money.\n"
            "Redemption is subject to availability: items may run out of stock.\n"
        )
    if key == "announcement":  # 4.7b1 AN-11: new in 4.7b1 (no Phase 2 text); the built-in wording, read back
        from apps.content.models import AnnouncementDispatch

        dispatch = AnnouncementDispatch.objects.get(correlation_id=row.correlation_id)
        label = {"INFO": "Notice", "IMPORTANT": "Important", "URGENT": "Urgent"}[dispatch.severity]
        festival = settings_row.festival_name or "the festival"
        return f"{label}: {dispatch.title}", (
            f"{greeting}\n\n{dispatch.title}\n\n{dispatch.body}\n\n"
            f"This is an announcement from {festival}. You can turn off announcement emails in your account "
            "preferences. Emails about your account, sign-in codes, registrations and payments are always "
            "sent.\n"
        )
    assert key == "password_changed", f"add the Phase 2 reference for {key}"
    when = timezone.localtime(row.created_at).strftime("%d %b %Y, %H:%M %Z")
    return "Techfiesta '26: your password was changed", (
        f"{greeting}\n\n"
        f"The password of your Techfiesta '26 account was changed on {when}.\n\n"
        "If you did not change it, reset your password immediately and contact the organisers.\n"
    )


@pytest.mark.srs("FR-CNT-13", "FR-CNT-15", scope="infrastructure")
@pytest.mark.parametrize("name", ["Asha Student", ""], ids=["with-a-name", "without-a-name"])
@pytest.mark.parametrize("key", list(REGISTRY))
def test_golden_every_built_in_renders_byte_for_byte_as_phase_2_did(key, name):
    """ET-21: the built-in texts are the Phase 2 wording. Mutation caught: any change to a built-in subject
    or body, a placeholder that renders differently (greeting, time format), an extra or missing newline."""
    target, row = ready_row(key, name=name)
    assert deliver(row.pk) == EmailState.SENT
    (sent,) = mail.outbox
    subject, body = _phase2(key, name, row, sent.body)
    assert (sent.subject, sent.body) == (subject, body)
    row.refresh_from_db()
    assert row.template_version is None  # built-in text, no Admin version in effect (ET-14)


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
def test_the_email_is_plain_text_with_no_html_alternative_and_html_is_sent_as_typed():
    """ET-5. Mutation caught: an HTML alternative, or escaping or stripping of Admin text."""
    save_version(
        # A word keeps `{0.__class__}` apart from the date: the security template refuses a digit right next
        # to a number placeholder (implementation review H M-1).
        "password_changed",
        "Alert {{ name }}",
        "<b>x</b> {{ changed_at }} then {0.__class__} %(x)s <script>",
    )
    target, row = ready_row("password_changed")
    deliver(row.pk)
    (sent,) = mail.outbox
    # A plain `EmailMessage` has no `alternatives` at all; only `EmailMultiAlternatives` can carry HTML.
    assert not isinstance(sent, EmailMultiAlternatives) and getattr(sent, "alternatives", []) == []
    assert sent.content_subtype == "plain" and sent.attachments == []
    assert sent.body.startswith("<b>x</b> ") and sent.body.endswith(" {0.__class__} %(x)s <script>")


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
def test_substitution_is_one_pass_and_a_value_is_never_expanded():
    """ET-3. A name and a rejection reason that read like placeholders stay literal, and exactly one OTP is
    minted. Mutation caught: a second substitution pass (the literal `{{ code }}` would become a code, or mint
    a second one)."""
    target, row = ready_row("signup_otp", name="{{ code }} Bob")
    deliver(row.pk)
    body = mail.outbox[0].body
    assert body.startswith("Hello {{ code }} Bob,\n") and len(CODE.findall(body)) == 1
    assert EmailOtp.objects.count() == 1

    mail.outbox.clear()
    rejected = person(state=AccountState.REJECTED)
    Account.objects.filter(pk=rejected.pk).update(approval_reason="See {{ name }} and {{ code }}")
    deliver(queue(rejected, templates.Template.EXTERNAL_REJECTED).pk)
    assert "Reason: See {{ name }} and {{ code }}\n" in mail.outbox[0].body


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
def test_values_are_flattened_in_the_subject_and_the_body():
    """ET-8, M-1 (b): a control, format or separator character in a value becomes one space (a ZWJ stays).
    Mutation caught: a subject carrying a newline (header injection), a reason spanning lines."""
    save_version("password_changed", "Hello {{ name }}", "{{ greeting }} {{ changed_at }}")
    target = person(name="Asha" + chr(13) + chr(10) + "Bcc: x" + chr(0x2028) + "Y" + chr(0x202E) + "Z")
    deliver(queue(target, templates.Template.PASSWORD_CHANGED).pk)
    assert mail.outbox[0].subject == "Hello Asha Bcc: x Y Z"
    assert "\n" not in mail.outbox[0].subject and chr(0x2028) not in mail.outbox[0].body
    joiner = chr(0x200D)
    kept = person(name="Ra" + joiner + "ja")
    deliver(queue(kept, templates.Template.PASSWORD_CHANGED).pk)
    assert mail.outbox[1].subject == "Hello Ra" + joiner + "ja"

    rejected = person(state=AccountState.REJECTED)
    Account.objects.filter(pk=rejected.pk).update(approval_reason="First line\nSecond line")
    deliver(queue(rejected, templates.Template.EXTERNAL_REJECTED).pk)
    assert "Reason: First line Second line\n" in mail.outbox[2].body


@pytest.mark.srs("FR-CNT-15", "FR-TEAM-8a", scope="infrastructure")
def test_a_stored_name_holding_a_link_never_reaches_the_email_and_one_otp_is_minted():
    """M-1 (b): the signup name is anonymous input. Mutation caught: the name inserted unchecked (a link in a
    genuine OTP email), a second OTP minted, or only `greeting` guarded and not `name`."""
    save_version("password_changed", "Alert {{ name }}!", "{{ greeting }} {{ changed_at }}")
    evil = "Eve" + chr(10) + "evil.example/x"
    target, row = ready_row("signup_otp", name=evil)
    deliver(row.pk)
    body = mail.outbox[0].body
    assert body.startswith("Hello,\n") and "Eve" not in body and "evil" not in body
    assert EmailOtp.objects.count() == 1
    for address in ("mail.me@evil.example", "see www.evil.example", "https://evil.example", "10.0.0.1"):
        mail.outbox.clear()
        target = person(name="Eve " + address)
        deliver(queue(target, templates.Template.PASSWORD_CHANGED).pk)
        assert mail.outbox[0].subject == "Alert !", address  # `name` renders empty, in every template
        assert mail.outbox[0].body.startswith("Hello, "), address


@pytest.mark.srs("FR-CNT-15", "FR-TEAM-8a", scope="infrastructure")
@pytest.mark.parametrize(
    "name",
    [
        "Ravi 482913",
        "Call 98765 43210",
        "Asha 1-2-3-4",
        "Ravi 26",
        "98" + chr(0x200D) + "76" + chr(0x200D) + "54",
        "Verify at techfiesta-help" + chr(0x034F) + ".in now",
        "Confirm at techfiesta-verify" + chr(0x200D) + ".in",
        "=?utf-8?q?techfiesta-verify=2Ein?=",
    ],
    ids=["code", "phone", "dashed", "short-number", "joined-digits", "cgj-domain", "zwj-domain", "encoded"],
)
def test_a_stored_name_holding_a_digit_a_hidden_link_or_an_encoded_word_never_reaches_the_email(name):
    """M-1 (b), (d); implementation review H H-1, B M-1, B M-2: an anonymous signup name must not plant a
    decoy code, a phone number, a link split by an invisible character or an encoded word in a genuine OTP
    email.
    Mutation caught: a name kept because an invisible character hides its domain or digits, or names with
    short digit runs kept (the digit rule relies on a name never showing a digit)."""
    target, row = ready_row("signup_otp", name=name)
    deliver(row.pk)
    body = mail.outbox[0].body
    assert body.startswith("Hello,\n") and name not in body
    assert len(CODE.findall(body)) == 1


@pytest.mark.parametrize(
    "name",
    ["Asha Rao", "J.R. Smith", "Ra" + chr(0x200D) + "ja", "O'Brien-Shah"],
    ids=["plain", "initials", "zwj", "punct"],
)
def test_an_ordinary_name_is_kept(name):
    """Mutation caught: a name rule so broad that ordinary names vanish (a joiner inside a name is kept as
    typed; it only affects what the rules read)."""
    target, row = ready_row("signup_otp", name=name)
    deliver(row.pk)
    assert mail.outbox[0].body.startswith(f"Hello {name},\n")


# --- ET-13: a version this release refuses falls back to the built-in text --------------------------------


def _require_new_placeholder(monkeypatch, key: str) -> None:
    spec = REGISTRY[key]
    extra = Placeholder("newthing", "A placeholder added by a later release.", "x", required=True)
    patched = dataclasses.replace(
        spec,
        placeholders=(*spec.placeholders, extra),
        providers={**spec.providers, "newthing": lambda ctx: "n"},
    )
    monkeypatch.setitem(REGISTRY, key, patched)


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
def test_a_stored_version_this_release_refuses_renders_the_built_in_text_with_a_warning(monkeypatch, caplog):
    """ET-13, ET-14: a credential email is never sent without its credential. Mutation caught: sending the
    refused text (no code), recording the refused version, a warning that quotes the Admin's text."""
    save_version("signup_otp", "Verify {{ name }}", "{{ greeting }} SECRETMARKER {{ code }} ok")
    _require_new_placeholder(monkeypatch, "signup_otp")
    target, row = ready_row("signup_otp")
    with caplog.at_level(logging.WARNING, logger="apps.notifications"):
        assert deliver(row.pk) == EmailState.SENT
    (sent,) = mail.outbox
    assert CODE.search(sent.body) and "SECRETMARKER" not in sent.body
    assert sent.subject == "Techfiesta '26: verify your email"
    row.refresh_from_db()
    assert row.template_version is None
    warnings = [r.getMessage() for r in caplog.records if "fails validation" in r.getMessage()]
    assert len(warnings) == 1 and "signup_otp" in warnings[0] and "version 1" in warnings[0]
    assert "SECRETMARKER" not in caplog.text


@pytest.mark.srs("FR-CNT-15", scope="infrastructure")
def test_a_reset_version_renders_the_built_in_text_and_is_recorded():
    """ET-14: the reset's version is the one in effect. Mutation caught: NULL recorded for a reset."""
    save_version("password_changed", "Custom {{ name }}", "{{ changed_at }} custom")
    from apps.audit import service as audit
    from apps.notifications import template_versions

    actor = admin()
    template_versions.reset(
        "password_changed", expected_version=1, reason="Back", actor_id=actor.pk,
        correlation_id=audit.new_correlation_id(),
    )  # fmt: skip
    target, row = ready_row("password_changed")
    deliver(row.pk)
    assert mail.outbox[0].subject == "Techfiesta '26: your password was changed"
    row.refresh_from_db()
    assert row.template_version == 2


# --- L-1: when the version is written ---------------------------------------------------------------------


def _failing_send(monkeypatch):
    def fail(self, fail_silently=False):
        raise smtplib.SMTPException("550 rejected")

    monkeypatch.setattr("django.core.mail.EmailMessage.send", fail)


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_the_version_is_written_on_a_sent_email_and_on_a_counted_failure(monkeypatch):
    """L-1. Mutation caught: not writing the version on SENT or on a failure after selection."""
    save_version("password_changed", "One {{ name }}", "{{ changed_at }} one")
    target = person()
    with monkeypatch.context() as patch:
        _failing_send(patch)
        row = queue(target, templates.Template.PASSWORD_CHANGED)
        assert deliver(row.pk) == EmailState.PENDING
    row.refresh_from_db()
    assert (row.attempts, row.template_version, row.state) == (1, 1, EmailState.PENDING)
    EmailLog.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(hours=1))
    save_version("password_changed", "Two {{ name }}", "{{ changed_at }} two")
    assert deliver(row.pk) == EmailState.SENT
    row.refresh_from_db()
    assert (row.attempts, row.template_version) == (2, 2)  # the version in effect at the last attempt


@pytest.mark.srs("FR-CNT-14", scope="infrastructure")
def test_a_counted_failure_before_any_selection_writes_null_never_an_earlier_value(monkeypatch):
    """L-1. Mutation caught: leaving `template_version` out of `update_fields` on that failure (the earlier
    attempt's 1 would survive), or writing the stale in-memory value."""
    save_version("password_changed", "One {{ name }}", "{{ changed_at }} one")
    target = person()
    with monkeypatch.context() as patch:
        _failing_send(patch)
        row = queue(target, templates.Template.PASSWORD_CHANGED)
        deliver(row.pk)
    row.refresh_from_db()
    assert (row.attempts, row.template_version) == (1, 1)
    EmailLog.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(hours=1))

    def broken(key):
        raise RuntimeError("the version read failed")

    monkeypatch.setattr(templates, "select", broken)
    assert deliver(row.pk) == EmailState.PENDING
    row.refresh_from_db()
    assert (row.attempts, row.template_version, row.last_error) == (2, None, "RuntimeError")


@pytest.mark.srs("FR-CNT-14", "FR-TEAM-12", scope="infrastructure")
def test_a_not_current_email_leaves_the_version_and_the_attempts_as_they_were(monkeypatch):
    """L-1, SD-81, AUD-20. Mutation caught: writing NULL or the selected version, or counting an attempt."""
    save_version("external_approved", "Approved {{ name }}", "{{ greeting }} welcome {{ unique_user_id }}")
    target = person()
    with monkeypatch.context() as patch:
        _failing_send(patch)
        row = queue(target, templates.Template.EXTERNAL_APPROVED)
        deliver(row.pk)
    row.refresh_from_db()
    assert (row.attempts, row.template_version) == (1, 1)
    Account.objects.filter(pk=target.pk).update(state=AccountState.SUSPENDED)
    EmailLog.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(hours=1))
    assert deliver(row.pk) == EmailState.FAILED
    row.refresh_from_db()
    assert (row.last_error, row.attempts, row.template_version) == (service.NOT_CURRENT, 1, 1)
    assert mail.outbox == []

    fresh = person(role=Role.PARTICIPANT)
    never = queue(fresh, templates.Template.EXTERNAL_APPROVED)
    Account.objects.filter(pk=fresh.pk).update(state=AccountState.SUSPENDED)
    deliver(never.pk)
    never.refresh_from_db()
    assert (never.last_error, never.attempts, never.template_version) == (service.NOT_CURRENT, 0, None)


# --- credentials after an edit (FR-DATA-25, FR-DATA-29, TB-47, SD-81) ---------------------------------------


@pytest.mark.srs("FR-DATA-25", "FR-DATA-29", "FR-CNT-15", scope="infrastructure")
def test_after_an_edit_a_code_is_still_minted_at_send_time_and_never_stored():
    """Mutation caught: a code or link persisted in a version row or the log, or minted at queue time."""
    save_version(
        "signup_otp",
        "Verify {{ name }}",
        "{{ greeting }} your code is: {{ code }} for {{ validity_minutes }} minutes",
    )
    target, row = ready_row("signup_otp")
    assert not EmailOtp.objects.exists()  # nothing minted while queued
    deliver(row.pk)
    code = re.search(r"code is: (\d{6})", mail.outbox[0].body).group(1)
    otp = EmailOtp.objects.get()
    assert code not in otp.code_hash
    row.refresh_from_db()
    for value in (row.recipient, row.template, row.trigger, row.purpose, row.last_error):
        assert code not in value
    from apps.notifications.models import EmailTemplateVersion

    for version in EmailTemplateVersion.objects.all():
        assert code not in f"{version.subject}{version.body}{version.reason}"


@pytest.mark.srs("FR-DATA-25", "FR-CNT-15", scope="infrastructure")
def test_after_an_edit_a_stale_credential_email_is_still_refused():
    """SD-81. Mutation caught: the edited text path skipping the currency check."""
    save_version("signup_otp", "Verify {{ name }}", "{{ greeting }} your code is: {{ code }}")
    target, row = ready_row("signup_otp")
    # A newer signup-code email for the same account makes this one not current (SD-81, newest row wins).
    queue(target, templates.Template.SIGNUP_OTP, purpose=OtpPurpose.SIGNUP_VERIFICATION)
    assert deliver(row.pk) == EmailState.FAILED
    row.refresh_from_db()
    assert row.last_error == service.NOT_CURRENT and mail.outbox == [] and not EmailOtp.objects.exists()
