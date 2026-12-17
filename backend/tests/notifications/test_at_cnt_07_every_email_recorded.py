# ruff: noqa: S101  (test assertions)
"""AT-CNT-07 / FR-CNT-14: every email is recorded with recipient, template, trigger, timestamp and delivery
outcome, and is auditable (4.7a plan §12; ET-14, ET-18; review L-1, M-3).

Registry-parametrised: a template added by a later slice joins these tests automatically (its builder in
`template_helpers.ready_row`, and its stale case in `STALE` if it can go stale). The structural guard proves
that the only code that can send mail is `notifications/service.py`, so no email can bypass the log. FR-CNT-14
is Tested under the reading confirmed by SD-110 (1): "auditable" is the Admin-readable log, not an audit row.
"""

from __future__ import annotations

import ast
import smtplib
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.core import mail
from django.utils import timezone

from apps.accounts.models import Account, AccountState, OtpPurpose, PendingProfileChange, SecurityState
from apps.notifications import service
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.templates import CREDENTIAL_TEMPLATES, DECISION_TEMPLATES, REGISTRY, Template
from tests.festival.fest_helpers import admin_client
from tests.notifications.template_helpers import EMAIL_LOG, admin, deliver, queue, ready_row, save_version

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

BACKEND = Path(__file__).resolve().parents[2]
SCANNED = (BACKEND / "apps", BACKEND / "config")
THE_SENDER = BACKEND / "apps" / "notifications" / "service.py"
FORBIDDEN_MODULES = ("django.core.mail", "smtplib", "email.mime", "email.message")
DYNAMIC_IMPORTS = ("import_module", "__import__")
SMTP_HANDLER = "SMTPHandler"  # logging.handlers.SMTPHandler mails log records: a second sender


def _past(row) -> None:
    EmailLog.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(hours=1))


def _stale_profile(target):
    PendingProfileChange.objects.filter(account=target).update(consumed_at=timezone.now())


def _reject_application(target):
    from apps.accommodation.models import Application

    Application.objects.filter(applicant=target).update(
        state="REJECTED", rejected_at=timezone.now(), rejected_by=target, rejection_reason="Test."
    )


def _cancel_registration(target):
    from tests.registrations.helpers import planted

    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'CANCELLED', cancelled_at = now(), "
                "cancelled_by_id = participant_id, cancellation_reason = 'Test' WHERE participant_id = %s",
                [target.pk],
            )
        ]
    )


def _reverse_finalisation(target):
    from tests.results.world import reverse_finalisation_row

    reverse_finalisation_row(target)


def _reject_challenge(target):
    from apps.challenges import participation
    from apps.challenges.models import ChallengeAssignment

    row = ChallengeAssignment.objects.get(participant=target)
    participation.reject(account=target, ref=row.ref, correlation_id=uuid.uuid4())


# What makes a queued email of each template not current (SD-81, AUD-20); None: it can never be. A newer email
# for the same account, template and purpose supersedes it, which needs no account state a constraint guards.
STALE = {
    "signup_otp": lambda target: queue(target, Template.SIGNUP_OTP, purpose=OtpPurpose.SIGNUP_VERIFICATION),
    "reset_otp": lambda target: Account.objects.filter(pk=target.pk).update(state=AccountState.SUSPENDED),
    "profile_otp": _stale_profile,
    "staff_setup_link": lambda target: Account.objects.filter(pk=target.pk).update(
        security_state=SecurityState.NONE
    ),
    "external_approved": lambda target: Account.objects.filter(pk=target.pk).update(
        state=AccountState.SUSPENDED
    ),
    "external_rejected": lambda target: queue(target, Template.EXTERNAL_REJECTED),
    "password_changed": None,
    # 4.13a: a confirmation is stale once the application was rejected after it (adoption L-7); a rejection is
    # terminal and a payment-received notice stays true in every later state, so neither can go stale.
    "accommodation_confirmed": lambda target: _reject_application(target),
    "accommodation_rejected": None,
    "accommodation_paid": None,
    # 4.6b: a registration confirmation is stale once the registration is no longer CONFIRMED; the payment
    # notice stays true for a PAID order in every later state.
    "registration_confirmed": lambda target: _cancel_registration(target),
    "registration_payment_confirmed": None,
    "registration_cancelled": None,  # 4.6d1: CANCELLED is terminal, so the notice can never go stale
    "registration_voided": None,  # 4.6d2: VOID is terminal, so the notice can never go stale
    "team_changed_by_admin": None,  # 4.6d2: team admin change notice never goes stale
    # 4.6c2: team invitation becomes stale if no longer INVITED; response/removal stale if account suspended.
    "team_invited": lambda target: Account.objects.filter(pk=target.pk).update(state=AccountState.SUSPENDED),
    "team_invitation_responded": lambda target: Account.objects.filter(pk=target.pk).update(
        state=AccountState.SUSPENDED
    ),
    "team_member_removed": lambda target: Account.objects.filter(pk=target.pk).update(
        state=AccountState.SUSPENDED
    ),
    # 4.6f RF-17: the winner email is stale once its finalisation was reversed (`not-current`).
    "event_winner": lambda target: _reverse_finalisation(target),
    # 4.9b: both challenge notices are stale once the participant has given the challenge up.
    "challenge_assigned": lambda target: _reject_challenge(target),
    "challenge_deadline_reminder": lambda target: _reject_challenge(target),
    "email_changed": None,  # OD-42: never stale (not a credential or decision template)
    "topup_confirmed": None,  # 4.11a: a notice about a credited top-up; it never goes stale
    "topup_not_credited": None,  # ED-C10: what happened to a captured payment; it never goes stale
    # 4.7b1 AN-14: stale once the recipient is no longer ACTIVE (also: unpublished, expired, opted out).
    "announcement": lambda target: Account.objects.filter(pk=target.pk).update(state=AccountState.SUSPENDED),
    "accommodation_export_notice": None,  # 4.13b WX-15: a security notice, true in every later state
    "accommodation_sheet_notice": None,  # a security notice, true in every later state
    "accommodation_added": None,  # the details were entered: true whatever happens to the booking
    "temporary_password_notice": None,  # N-7: a security notice, true in every later state
    "reconciliation_closeout_notice": None,  # 4.14b1 RC-8: a security notice, true in every later state
    "privacy_purge_notice": None,  # 4.15b PG-20: a security notice, true in every later state
}


@pytest.mark.srs("AT-CNT-07", "FR-CNT-14")
@pytest.mark.parametrize("key", list(REGISTRY))
def test_at_cnt_07_a_sent_email_is_recorded_with_every_field_and_the_template_version(key):
    """Mutation caught: a field not recorded (recipient, template, trigger, either timestamp, state), the
    version missing after an edit, or a reset not recorded as the version in effect (ET-14)."""
    target, row = ready_row(key)
    assert (row.template, row.trigger, row.state, row.attempts) == (key, "test.template", "PENDING", 0)
    assert row.recipient and row.created_at is not None and row.sent_at is None
    assert row.template_version is None  # never rendered
    assert deliver(row.pk) == EmailState.SENT
    row.refresh_from_db()
    assert (row.state, row.attempts, row.last_error, row.template_version) == ("SENT", 1, "", None)
    assert row.sent_at is not None and row.recipient == mail.outbox[0].to[0]

    spec = REGISTRY[key]
    text = spec.body.rstrip()  # the built-in text, trimmed as an Admin save would store it
    save_version(key, spec.subject, text + " Thank you.")
    again_target, again = ready_row(key)
    assert deliver(again.pk) == EmailState.SENT
    again.refresh_from_db()
    assert again.template_version == 1
    assert mail.outbox[-1].body.rstrip().endswith("Thank you.")

    from apps.audit import service as audit
    from apps.notifications import template_versions

    template_versions.reset(
        key, expected_version=1, reason="Back", actor_id=admin().pk,
        correlation_id=audit.new_correlation_id(),
    )  # fmt: skip
    last_target, last = ready_row(key)
    deliver(last.pk)
    last.refresh_from_db()
    assert last.template_version == 2 and not mail.outbox[-1].body.rstrip().endswith("Thank you.")


@pytest.mark.srs("AT-CNT-07", "FR-CNT-14")
@pytest.mark.parametrize("key", list(REGISTRY))
def test_at_cnt_07_a_failed_send_goes_pending_then_failed_with_the_exception_type(key, monkeypatch):
    """Mutation caught: a failure not recorded, the delivery outcome lost, or a message (not a type) kept."""
    target, row = ready_row(key)

    def fail(self, fail_silently=False):
        raise smtplib.SMTPException("550 rejected for someone@example.com")

    monkeypatch.setattr("django.core.mail.EmailMessage.send", fail)
    for attempt in range(1, service.MAX_ATTEMPTS):
        assert deliver(row.pk) == EmailState.PENDING
        row.refresh_from_db()
        assert (row.attempts, row.last_error, row.sent_at) == (attempt, "SMTPException", None)
        _past(row)
    assert deliver(row.pk) == EmailState.FAILED
    row.refresh_from_db()
    assert (row.state, row.attempts, row.last_error) == ("FAILED", service.MAX_ATTEMPTS, "SMTPException")
    assert mail.outbox == []


@pytest.mark.srs("AT-CNT-07", "FR-CNT-14", "FR-DATA-25")
@pytest.mark.parametrize("key", list(REGISTRY))
def test_at_cnt_07_a_not_current_email_is_recorded_failed_with_no_attempt_and_no_version(key):
    """SD-81, AUD-20, L-1. Mutation caught: counting an attempt, or recording a version for an email that
    was never rendered into a send."""
    if key not in STALE:
        pytest.fail(f"say in STALE how an email of template {key!r} goes stale, or None if it never does")
    if STALE[key] is None:
        assert key not in CREDENTIAL_TEMPLATES and key not in DECISION_TEMPLATES
        return
    save_version(key, REGISTRY[key].subject, REGISTRY[key].body.rstrip() + " Edited.")
    target, row = ready_row(key)
    STALE[key](target)
    assert deliver(row.pk) == EmailState.FAILED
    row.refresh_from_db()
    assert (row.state, row.last_error, row.attempts, row.template_version, row.sent_at) == (
        "FAILED",
        service.NOT_CURRENT,
        0,
        None,
        None,
    )
    assert mail.outbox == []


@pytest.mark.srs("AT-CNT-07", "FR-CNT-14")
def test_at_cnt_07_the_admin_log_route_returns_the_recorded_row():
    """ET-18: the log is auditable by an Admin. Mutation caught: a row the route does not show."""
    target, row = ready_row("password_changed")
    save_version("password_changed", "Alert {{ name }}", "{{ changed_at }} alert")
    deliver(row.pk)
    admin = admin_client()
    listed = admin.get(EMAIL_LOG, {"template": "password_changed"}).json()
    assert listed["ok"] is True and listed["count"] == 1
    (shown,) = listed["results"]
    assert shown["id"] == row.pk and shown["recipient"] == target.email
    assert (shown["template"], shown["template_version"], shown["trigger"]) == (
        "password_changed",
        1,
        "test.template",
    )
    assert (shown["state"], shown["attempts"], shown["last_error"]) == ("SENT", 1, "")
    assert shown["created_at"] and shown["sent_at"] and shown["account_id"] == target.pk


# --- the single-sender guard (M-3) --------------------------------------------------------------------------


def _is_forbidden(name: str) -> bool:
    return any(name == module or name.startswith(module + ".") for module in FORBIDDEN_MODULES)


def _dotted(node: ast.AST) -> str:
    """`a.b.c` for an attribute chain ending in a name, else ""."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([node.id, *reversed(parts)])


def _reaches_forbidden(dotted: str) -> bool:
    """`dotted` names a forbidden module, or reaches one through a bound parent (`core.mail.send_mail` after
    `from django import core`): any tail of two or more segments of a forbidden name starts the chain."""
    if _is_forbidden(dotted):
        return True
    for module in FORBIDDEN_MODULES:
        segments = module.split(".")
        for start in range(1, len(segments) - 1):
            tail = ".".join(segments[start:])
            if dotted == tail or dotted.startswith(tail + "."):
                return True
    return False


def _parent_of_forbidden(name: str) -> bool:
    return "." in name and any(module.startswith(name + ".") for module in FORBIDDEN_MODULES)


def sender_hits(source: str) -> list[str]:
    """Every way `source` imports, or dynamically imports, a mail-sending API (module names only; a setting
    string such as EMAIL_BACKEND is not an import). Implementation review H L-4 added: a parent imported and
    its mail module reached by attribute, a keyword `import_module(name=...)`, and the logging SMTPHandler."""
    hits: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            hits += [f"import {a.name}" for a in node.names if _is_forbidden(a.name)]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            module = node.module or ""
            if _is_forbidden(module):
                hits.append(f"from {module} import ...")
            hits += [
                f"from {module} import {a.name}"
                for a in node.names
                if _is_forbidden(f"{module}.{a.name}")
                or _parent_of_forbidden(f"{module}.{a.name}")
                or a.name == SMTP_HANDLER
            ]
        elif isinstance(node, ast.Attribute):
            dotted = _dotted(node)
            if dotted and _reaches_forbidden(dotted):
                hits.append(dotted)
            if node.attr == SMTP_HANDLER:
                hits.append(f"... .{SMTP_HANDLER}")
        elif isinstance(node, ast.Name) and node.id == SMTP_HANDLER:
            hits.append(SMTP_HANDLER)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and SMTP_HANDLER in node.value:
            hits.append(repr(node.value))
        elif isinstance(node, ast.Call):
            callee = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if callee in DYNAMIC_IMPORTS:
                values = [*node.args, *(k.value for k in node.keywords if k.arg == "name")]
                named = [
                    a.value
                    for a in values
                    if isinstance(a, ast.Constant) and isinstance(a.value, str) and _is_forbidden(a.value)
                ]
                hits += [f"{callee}({name!r})" for name in named]
    return sorted(set(hits))


def _sources():
    for root in SCANNED:
        for path in sorted(root.rglob("*.py")):
            if ".venv" not in path.parts and "migrations" not in path.parts:
                yield path


@pytest.mark.srs("AT-CNT-07", "FR-CNT-14")
def test_at_cnt_07_only_the_notifications_service_can_send_mail():
    """M-3. Mutation caught: any module under apps/ or config/ that imports Django's mail API, smtplib or the
    email message classes (directly, by `from`, by submodule, or through importlib), so a send could skip the
    log. This is the structural half of FR-CNT-14."""
    offenders = {
        str(path.relative_to(BACKEND)): hits
        for path in _sources()
        if path != THE_SENDER and (hits := sender_hits(path.read_text(encoding="utf-8")))
    }
    assert offenders == {}
    assert sender_hits(THE_SENDER.read_text(encoding="utf-8")), "the sender really imports the mail API"


@pytest.mark.parametrize(
    "source",
    [
        "from django.core.mail import EmailMultiAlternatives",
        "from django.core.mail import send_mail",
        "from django.core import mail",
        "import django.core.mail",
        "import django.core.mail.backends.smtp as smtp",
        "from django.core.mail.backends import smtp",
        "import smtplib",
        "from smtplib import SMTP",
        "from email.mime.text import MIMEText",
        "from email import message",
        "import email.message",
        "import importlib\nimportlib.import_module('django.core.mail')",
        "from importlib import import_module\nimport_module('smtplib')",
        "__import__('email.mime.text')",
        # implementation review H L-4
        "from django import core\ncore.mail.send_mail('s', 'b', 'f', ['t'])",
        "import django.core\ndjango.core.mail.send_mail('s', 'b', 'f', ['t'])",
        "import importlib\nimportlib.import_module(name='smtplib')",
        "from logging.handlers import SMTPHandler",
        "import logging.handlers\nlogging.handlers.SMTPHandler('h', 'f', ['t'], 's')",
        "LOGGING = {'handlers': {'m': {'class': 'logging.handlers.SMTPHandler'}}}",
    ],
)
def test_the_single_sender_guard_flags_every_way_in(source):
    """The guard's self-test (it must be able to fail). Mutation caught: a guard that misses a form."""
    assert sender_hits(source), source


@pytest.mark.parametrize(
    "source",
    [
        "EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'",
        "import email.utils",
        "import json",
        "from django import forms",
        "import django.core.exceptions",
        "from django.core import signing",
    ],
)
def test_the_single_sender_guard_ignores_setting_strings_and_other_modules(source):
    assert sender_hits(source) == []


def test_no_administrator_mail_path_exists():
    """ADMINS and MANAGERS are empty and no log handler mails administrators (so Django's own error mail, a
    second sender, is off)."""
    assert settings.ADMINS == [] and settings.MANAGERS == []
    handlers = settings.LOGGING.get("handlers", {})
    assert not [
        name for name, handler in handlers.items() if "AdminEmailHandler" in str(handler.get("class"))
    ]
    assert "mail_admins" not in str(settings.LOGGING)
    assert SMTP_HANDLER not in str(settings.LOGGING)  # implementation review H L-4


def _deletes_the_log(source: str) -> list[str]:
    hits = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "delete":
            names = {n.id for n in ast.walk(node.func.value) if isinstance(n, ast.Name)}
            if "EmailLog" in names:
                hits.append("EmailLog ... .delete()")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            lowered = node.value.lower()
            if "notifications_emaillog" in lowered and ("delete" in lowered or "truncate" in lowered):
                hits.append("raw SQL on notifications_emaillog")
    return hits


@pytest.mark.srs("AT-CNT-07", "FR-CNT-14")
def test_at_cnt_07_no_code_deletes_email_log_rows():
    """Mutation caught: a delete path for the log (the record would no longer be a record)."""
    offenders = {
        str(path.relative_to(BACKEND)): hits
        for path in _sources()
        if (hits := _deletes_the_log(path.read_text(encoding="utf-8")))
    }
    assert offenders == {}
    assert _deletes_the_log("EmailLog.objects.filter(pk=1).delete()")
    assert _deletes_the_log("cursor.execute('DELETE FROM notifications_emaillog')")
