"""`manage.py create_first_admin` (Phase 2 Task 10, checkpoint T10-D; TB-52, D-6, plan §13).

The command runs as a server operator would run it (`call_command`), on the test database. The two-connection
races are in `backend/tests_committed/test_first_admin_concurrency.py`.
"""

from __future__ import annotations

import io
import json
import re

import pytest
from django.core import mail
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction

from apps.accounts import admin_set
from apps.accounts.models import (
    Account,
    AccountState,
    CredentialKind,
    CredentialSetupToken,
    ParticipantType,
    Role,
    SecurityState,
)
from apps.accounts.services import first_admin
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from tests.accounts.auth_api import Api, account

pytestmark = pytest.mark.django_db
NEW = "the first admin's own password"


@pytest.fixture
def run(django_capture_on_commit_callbacks):
    """Run the command; on success the queued email is sent (Celery is eager in tests). Returns stdout."""

    def call(*args, **options):
        out = io.StringIO()
        with django_capture_on_commit_callbacks(execute=True):
            call_command("create_first_admin", *args, stdout=out, stderr=io.StringIO(), **options)
        return out.getvalue()

    return call


def _link() -> str:
    return re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)


def _writes() -> tuple:
    return (
        Account.objects.count(),
        AuditLog.objects.count(),
        EmailLog.objects.count(),
        CredentialSetupToken.objects.count(),
    )


def _refused(run, message: str, **options) -> None:
    before = _writes()
    with pytest.raises(CommandError, match=re.escape(message)):
        run(**options)
    assert _writes() == before  # nothing written


# --- Creating the first Admin -------------------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-2", "FR-RBAC-14a", "FR-RBAC-14d", scope="infrastructure")
def test_the_first_admin_is_created_pending_setup_and_emailed_a_link(run, caplog):
    out = run(email="  First.Admin@NMIMS.in ", name="Priya Sharma")
    admin = Account.objects.get()
    assert (
        out.strip()
        == f"Account {admin.pk}: The first Admin was created; a setup link has been queued for its email address."  # noqa: E501
    )  # noqa: E501
    assert (admin.email, admin.full_name, admin.role, admin.participant_type) == (
        "first.admin@nmims.in",
        "Priya Sharma",
        Role.ADMIN,
        ParticipantType.STAFF,
    )
    assert (admin.state, admin.security_state) == (AccountState.ACTIVE, SecurityState.PENDING_PASSWORD_SETUP)
    assert not admin.has_usable_password() and not admin_set.is_active_admin(admin)
    actions = list(AuditLog.objects.filter(target_type="account", target_id=str(admin.pk)).order_by("id"))
    assert [e.action for e in actions] == [AuditAction.ACCOUNT_CREATED, AuditAction.SETUP_LINK_ISSUED]
    assert all(e.actor is None and e.actor_role == "SYSTEM" for e in actions)
    assert actions[0].metadata == {"role": "ADMIN", "mechanism": "setup_link"}
    email = EmailLog.objects.get()
    assert (email.recipient, email.trigger, email.correlation_id) == (
        admin.email,
        "first_admin.created",
        actions[0].correlation_id,
    )
    token = _link()
    assert CredentialSetupToken.objects.get().issued_by is None  # SYSTEM
    for text in [out, caplog.text, json.dumps(list(AuditLog.objects.values()), default=str)]:
        assert token not in text
    # The Admin sets its own password through the link and becomes the active Admin.
    setup = {"setup_token": token, "new_password": NEW, "new_password_confirm": NEW}
    assert Api().post("/api/auth/password/setup", setup).status_code == 200
    admin.refresh_from_db()
    assert admin_set.is_active_admin(admin) and Api().login(admin.email, NEW).status_code == 200


@pytest.mark.parametrize(
    "state",
    [
        {},
        {"state": AccountState.SUSPENDED},
        {"security": SecurityState.PENDING_PASSWORD_SETUP},
        {"security": SecurityState.FORCE_PASSWORD_RESET},
    ],
)
def test_creation_is_refused_while_any_admin_account_exists(run, state):
    account(role=Role.ADMIN, **state)
    _refused(
        run,
        "An Admin account already exists; nothing was changed.",
        email="second@nmims.in",
        name="Second Admin",
    )


def test_creation_is_refused_for_an_email_that_is_already_taken(run):
    taken = account(role=Role.VOLUNTEER)
    taken.email = f"taken{taken.pk}@nmims.in"  # D2: the address must be a college one to reach this check
    taken.save(update_fields=["email"])
    _refused(
        run, "That email address already belongs to an account", email=taken.email.upper(), name="Someone"
    )


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"email": "not-an-email", "name": "Priya Sharma"}, "The email address is not valid."),
        ({"email": "a@nmims.in", "name": "P"}, "The name must have at least 2 characters."),
        ({"email": "a@nmims.in"}, "--name is required to create the first Admin."),
    ],
)
def test_invalid_input_is_refused_without_writing(run, options, message):
    _refused(run, message, **options)


def test_the_command_accepts_no_password_argument(run):
    with pytest.raises(TypeError):  # call_command rejects options the command does not define
        run(email="a@nmims.in", name="Priya Sharma", password="chosen")
    assert not Account.objects.exists()


@pytest.mark.parametrize(
    "failing",
    [
        "apps.accounts.services.staff_accounts.audit.record",
        "apps.accounts.services.staff_accounts.queue_email",
    ],
)  # noqa: E501
def test_a_failure_in_audit_or_email_queueing_rolls_everything_back(run, monkeypatch, failing):
    def broken(*args, **kwargs):
        raise RuntimeError("store down")

    monkeypatch.setattr(failing, broken)
    before = _writes()
    with pytest.raises(RuntimeError):
        run(email="a@nmims.in", name="Priya Sharma")
    assert _writes() == before


# --- --reissue-setup-link (D-6) -----------------------------------------------------------------------------


def test_the_sole_pending_admin_gets_a_new_link_and_the_old_one_stops_working(run):
    run(email="first@nmims.in", name="Priya Sharma")
    admin = Account.objects.get()
    old = _link()
    out = run("--reissue-setup-link", email="  FIRST@NMIMS.IN ")
    assert (
        out.strip() == f"Account {admin.pk}: A new setup link has been queued; earlier links no longer work."
    )
    assert Account.objects.count() == 1  # no account created
    admin.refresh_from_db()
    assert (admin.role, admin.state, admin.security_state) == (
        Role.ADMIN,
        AccountState.ACTIVE,
        SecurityState.PENDING_PASSWORD_SETUP,
    )  # noqa: E501
    entry = AuditLog.objects.filter(action=AuditAction.SETUP_LINK_ISSUED).order_by("id").last()
    assert entry.metadata == {"reissue": True} and entry.actor_role == "SYSTEM"
    email = EmailLog.objects.order_by("id").last()
    assert (email.trigger, email.correlation_id) == ("first_admin.reissue", entry.correlation_id)
    new = _link()
    assert new != old and new not in out
    refused = Api().post(
        "/api/auth/password/setup", {"setup_token": old, "new_password": NEW, "new_password_confirm": NEW}
    )
    assert refused.json()["code"] == "SETUP_TOKEN_INVALID"
    assert (
        Api()
        .post(
            "/api/auth/password/setup", {"setup_token": new, "new_password": NEW, "new_password_confirm": NEW}
        )
        .status_code
        == 200
    )  # noqa: E501


def test_reissue_is_refused_with_no_admin(run):
    _refused(run, "A reissue needs exactly one Admin account", reissue_setup_link=True, email="x@nmims.in")


def test_reissue_is_refused_with_two_admins(run):
    first = account(role=Role.ADMIN, security=SecurityState.PENDING_PASSWORD_SETUP)
    account(role=Role.ADMIN, security=SecurityState.PENDING_PASSWORD_SETUP)
    _refused(run, "A reissue needs exactly one Admin account", reissue_setup_link=True, email=first.email)


@pytest.mark.parametrize(
    ("state", "message"),
    [
        (
            {"state": AccountState.SUSPENDED, "security": SecurityState.PENDING_PASSWORD_SETUP},
            "is not an active staff account",
        ),
        ({"security": SecurityState.NONE}, "is not awaiting password setup"),
        ({"security": SecurityState.MUST_CHANGE_PASSWORD}, "is not awaiting password setup"),
        ({"security": SecurityState.FORCE_PASSWORD_RESET}, "is not awaiting password setup"),
    ],
)
def test_reissue_is_refused_for_an_ineligible_admin(run, state, message):
    admin = account(role=Role.ADMIN, **state)
    _refused(run, message, reissue_setup_link=True, email=admin.email)
    assert Account.objects.get(pk=admin.pk).security_state == state["security"]


def test_reissue_is_refused_for_a_different_email(run):
    account(role=Role.ADMIN, security=SecurityState.PENDING_PASSWORD_SETUP)
    _refused(
        run, "The email does not match the Admin account", reissue_setup_link=True, email="other@nmims.in"
    )


def test_an_admin_role_on_a_non_staff_account_cannot_exist():
    # D-6 condition 2 ("a staff account") is checked in code too, but the database already forbids the case.
    person = account()
    with pytest.raises(IntegrityError), transaction.atomic():
        Account.objects.filter(pk=person.pk).update(role=Role.ADMIN)


def test_reissue_never_touches_credentials_other_than_setup_links(run):
    run(email="first@nmims.in", name="Priya Sharma")
    admin = Account.objects.get()
    run("--reissue-setup-link", email="first@nmims.in")
    assert not CredentialSetupToken.objects.filter(kind=CredentialKind.TEMPORARY_PASSWORD).exists()
    live = CredentialSetupToken.objects.filter(
        account=admin, consumed_at__isnull=True, superseded_at__isnull=True
    )
    assert live.count() == 1


# --- The shared lock (D-2) ----------------------------------------------------------------------------------


@pytest.mark.parametrize("reissue", [False, True])
def test_both_modes_take_the_shared_lock_before_any_admin_row(run, monkeypatch, reissue):
    order = []
    monkeypatch.setattr(admin_set, "after_lock", lambda: order.append("advisory lock"))
    real = first_admin._lock_admin_rows

    def recording():
        order.append("admin rows")
        return real()

    monkeypatch.setattr(first_admin, "_lock_admin_rows", recording)
    if reissue:
        account(role=Role.ADMIN, security=SecurityState.PENDING_PASSWORD_SETUP, password="unused")
        admin = Account.objects.get(role=Role.ADMIN)
        run("--reissue-setup-link", email=admin.email)
    else:
        run(email="first@nmims.in", name="Priya Sharma")
    assert order == ["advisory lock", "admin rows"]


def test_a_reissue_retires_the_old_link_at_once_even_before_the_new_email_is_sent(run):
    run(email="first@nmims.in", name="Priya Sharma")
    old = _link()
    call_command("create_first_admin", "--reissue-setup-link", email="first@nmims.in", stdout=io.StringIO())
    assert (
        EmailLog.objects.filter(trigger="first_admin.reissue", state="PENDING").count() == 1
    )  # not sent yet
    body = {"setup_token": old, "new_password": NEW, "new_password_confirm": NEW}
    assert Api().post("/api/auth/password/setup", body).json()["code"] == "SETUP_TOKEN_INVALID"
