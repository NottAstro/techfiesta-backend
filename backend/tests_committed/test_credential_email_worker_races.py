# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""The credential-email worker against business operations, on two connections (Milestone A, F1; R1-R4).

`notifications.service.deliver` locks the account row (`FOR NO KEY UPDATE SKIP LOCKED`) before it claims a
credential email, and mints inside its send savepoint; business operations lock the account (`FOR UPDATE`)
before they cancel pending credential emails and queue a new one. Each test runs the two real services on
their own connections, both committing, pauses `first` while it holds its row lock, and asserts the exact end
state. A worker that finds the account busy returns `None` and leaves the row `PENDING` (no attempt); a
business operation waits for the worker (observed through `pg_blocking_pids`). The same-email creation race
(first Admin against a concurrently created account) is at the end.

Queued emails are never dispatched on commit here (the test settings run Celery eagerly): the tests call
`deliver` themselves. Audit queries are scoped by `target_type` and `target_id`.
Run as its own session: `pytest tests_committed`.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.core.mail.backends import locmem
from django.db import transaction
from django.utils import timezone

from apps.accounts import credentials, passwords
from apps.accounts.models import (
    Account,
    AccountState,
    CredentialKind,
    CredentialSetupToken,
    Role,
    SecurityState,
)
from apps.accounts.serializers import EMAIL_TAKEN
from apps.accounts.services import first_admin, staff_accounts, staff_credentials
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications import service
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
from tests.accounts.auth_api import Api
from tests_committed.race import active_admin, audit_actions, committed, new_staff, pause_race, suspend

pytestmark = [
    pytest.mark.django_db,
    # Cited at infrastructure scope (a race proves the ordering, not the requirement's full behaviour).
    # `scripts/srs_trace.py` scans `backend/tests` only, so these markers are not read by it today.
    pytest.mark.srs("NFR-SEC-2", "FR-RBAC-14c", "FR-RBAC-14d", "FR-CNT-14", scope="infrastructure"),
]
NEW = "a brand new password"
SETUP = "/api/auth/password/setup"
FIRST_ADMIN_TAKEN = "That email address is already in use; nothing was changed."


@pytest.fixture(autouse=True)
def _no_dispatch_on_commit(monkeypatch):
    """Committing a queued email must not run the worker by itself (Celery is eager in the test settings)."""
    monkeypatch.setattr(service, "_dispatch", lambda email_id: None)


# --- fixtures of state ----------


def _pending_volunteer() -> tuple[int, int]:
    """A committed Volunteer pending password setup with its setup-link email queued (PENDING); ids."""

    def make():
        account = Account.objects.create_staff_account(
            f"worker-{uuid.uuid4().hex[:10]}@example.com", full_name="Race", role=Role.VOLUNTEER
        )
        with transaction.atomic():
            row = queue_email(
                Template.STAFF_SETUP_LINK,
                account=account,
                trigger="race.setup",
                correlation_id=audit.new_correlation_id(),
            )
        return account.pk, row.pk

    pk, row_pk = committed(make)
    account = Account.objects.get(pk=pk)
    assert (account.state, account.security_state) == (
        AccountState.ACTIVE,
        SecurityState.PENDING_PASSWORD_SETUP,
    )
    assert _row(row_pk) == (EmailState.PENDING, 0, "")
    return pk, row_pk


def _row(row_pk: int) -> tuple[str, int, str]:
    return EmailLog.objects.values_list("state", "attempts", "last_error").get(pk=row_pk)


def _deliver(row_pk: int):
    """`service.deliver` one second ahead of the process clock: a row is due from the database's `now()`."""
    return lambda: service.deliver(row_pk, now=timezone.now() + timedelta(seconds=1))


def _deliver_now(row_pk: int):
    return committed(_deliver(row_pk))


def _setup_tokens(account_pk: int, *, live: bool | None = None):
    tokens = CredentialSetupToken.objects.filter(account_id=account_pk, kind=CredentialKind.SETUP_LINK)
    if live:
        tokens = tokens.filter(consumed_at__isnull=True, superseded_at__isnull=True)
    return tokens


def _temporary_records(account_pk: int, *, live: bool):
    records = CredentialSetupToken.objects.filter(
        account_id=account_pk, kind=CredentialKind.TEMPORARY_PASSWORD
    )
    return records.filter(consumed_at__isnull=True, superseded_at__isnull=True) if live else records


def _link_token(index: int = -1) -> str:
    return re.search(r"\?token=([A-Za-z0-9_-]+)", mail.outbox[index].body).group(1)


def _setup_status(token: str) -> tuple[int, str | None]:
    """POST the setup endpoint (CSRF enforced) from a fresh connection; (HTTP status, error code)."""

    def post():
        response = Api().post(SETUP, {"setup_token": token, "new_password": NEW, "new_password_confirm": NEW})
        return response.status_code, response.json().get("code")

    return committed(post)


def _login_status(email: str, password: str) -> int:
    return committed(lambda: Api().login(email, password).status_code)


def _admin_actor(pk: int) -> Account:
    return Account.objects.get(pk=pk)


def _issue(target_pk: int, mechanism: str, actor_pk: int):
    return lambda: staff_credentials.issue_credentials(
        target_pk, mechanism, actor=_admin_actor(actor_pk), source_address=None
    )


def _temporary_password(target_pk: int, actor_pk: int):
    return lambda: _issue(target_pk, "TEMPORARY_PASSWORD", actor_pk)()["temporary_password"]


def _busy_then_state(row_pk: int):
    """A worker run while its account is locked: `deliver`'s result and the row as the worker sees it."""
    return lambda: (service.deliver(row_pk, now=timezone.now() + timedelta(seconds=1)), _row(row_pk))


def _suspended_with_nothing_live(staff: int) -> None:
    assert Account.objects.get(pk=staff).state == AccountState.SUSPENDED
    assert not _setup_tokens(staff, live=True).exists()
    assert not _temporary_records(staff, live=True).exists()


# --- (a) worker first, suspension second ----------


def test_a_suspension_waits_for_a_worker_holding_the_account_and_then_revokes_the_link_it_minted(
    monkeypatch, observer
):
    admin = active_admin()
    staff, email = _pending_volunteer()
    results = pause_race(
        monkeypatch,
        observer,
        _deliver(email),
        suspend(staff, admin),
        owner=locmem.EmailBackend,
        name="send_messages",  # `first` stops inside the send, minted and holding the account lock
    )
    assert results["first"] == ("ok", EmailState.SENT)
    assert results["second"] == ("ok", staff)  # it waited, then ran on top of the committed send
    assert _row(email) == (EmailState.SENT, 1, "")
    assert len(mail.outbox) == 1
    minted = _setup_tokens(staff).get()  # exactly one link was minted, by the worker...
    assert minted.superseded_at is not None and minted.consumed_at is None  # ...and the suspension revoked it
    assert minted.token_hash == credentials.token_hash("setup", _link_token())
    suspended = AuditLog.objects.get(
        target_type="account", target_id=str(staff), action=AuditAction.ACCOUNT_SUSPENDED
    )
    assert suspended.metadata["revoked"] == ["setup_link"]
    assert audit_actions(staff) == [AuditAction.ACCOUNT_SUSPENDED]
    _suspended_with_nothing_live(staff)
    assert _setup_status(_link_token()) == (400, "SETUP_TOKEN_INVALID")
    assert not Account.objects.get(pk=staff).has_usable_password()


# --- the worker's lock is weak enough not to stall foreign-key inserts (R1) ----------


def test_a_worker_holding_the_account_during_the_send_does_not_block_rows_that_reference_it(
    monkeypatch, observer
):
    """`FOR NO KEY UPDATE` lets other transactions insert rows that reference the account (an `EmailLog`,
    an audit row, a session) while the slow SMTP send runs; a plain `FOR UPDATE` would stall each of them."""
    staff, email = _pending_volunteer()

    def queue_another():
        with transaction.atomic():
            return queue_email(
                Template.PASSWORD_CHANGED,
                account=Account.objects.get(pk=staff),
                trigger="race.fk",
                correlation_id=audit.new_correlation_id(),
            ).pk

    results = pause_race(
        monkeypatch,
        observer,
        _deliver(email),
        queue_another,
        owner=locmem.EmailBackend,
        name="send_messages",
        second_blocks=False,  # it must finish while the worker is still inside the send
    )
    assert results["first"] == ("ok", EmailState.SENT)
    assert results["second"][0] == "ok" and _row(results["second"][1]) == (EmailState.PENDING, 0, "")


# --- (b) suspension first, worker second ----------


# Where `first` stops while it holds the account lock: before it has touched the email row (the lock alone
# must keep the worker away) and after it cancelled it (the row lock would stop the worker as well).
SUSPENSION_PAUSES = [
    pytest.param(passwords, "cancel_pending_credential_emails", True, id="before-the-cancel"),
    pytest.param(passwords, "revoke_issued_credentials", False, id="after-the-revoke"),
]


@pytest.mark.parametrize(("owner", "name", "before"), SUSPENSION_PAUSES)
def test_a_worker_meeting_a_suspension_in_flight_skips_the_busy_account_and_nothing_is_ever_minted(
    monkeypatch, observer, owner, name, before
):
    admin = active_admin()
    staff, email = _pending_volunteer()
    results = pause_race(
        monkeypatch,
        observer,
        suspend(staff, admin),
        _busy_then_state(email),
        owner=owner,
        name=name,
        before=before,
        second_blocks=False,  # SKIP LOCKED: the worker must not wait
    )
    assert results["first"] == ("ok", staff)
    assert results["second"] == (
        "ok",
        (None, (EmailState.PENDING, 0, "")),  # nothing claimed, no attempt, row untouched
    )
    assert mail.outbox == [] and not _setup_tokens(staff).exists()
    # After the commit the suspension has cancelled the email at the source.
    assert _row(email) == (EmailState.FAILED, 0, service.CANCELLED)
    assert _deliver_now(email) is None  # the worker no longer sees it
    # Reinstatement makes the account eligible again; the dead email still sends nothing.
    committed(
        lambda: staff_accounts.reinstate(staff, reason="back", actor=_admin_actor(admin), source_address=None)
    )
    account = Account.objects.get(pk=staff)
    assert (account.state, account.security_state) == (
        AccountState.ACTIVE,
        SecurityState.PENDING_PASSWORD_SETUP,
    )
    assert _deliver_now(email) is None
    assert mail.outbox == [] and not _setup_tokens(staff).exists()
    assert _row(email) == (EmailState.FAILED, 0, service.CANCELLED)
    assert audit_actions(staff) == [AuditAction.ACCOUNT_SUSPENDED, AuditAction.ACCOUNT_REINSTATED]


# --- (c) worker against issue_temporary_password ----------


TEMPORARY_PASSWORD_PAUSES = [
    pytest.param(passwords, "cancel_pending_credential_emails", True, id="before-the-cancel"),
    pytest.param(credentials, "record_temporary_password", False, id="after-the-record"),
]


@pytest.mark.parametrize(("owner", "name", "before"), TEMPORARY_PASSWORD_PAUSES)
def test_a_temporary_password_first_cancels_the_setup_email_and_the_worker_never_mints_over_it(
    monkeypatch, observer, owner, name, before
):
    admin = active_admin()
    staff, email = _pending_volunteer()
    results = pause_race(
        monkeypatch,
        observer,
        _temporary_password(staff, admin),
        _busy_then_state(email),
        owner=owner,
        name=name,
        before=before,
        second_blocks=False,
    )
    temporary = results["first"][1]
    assert results["second"] == ("ok", (None, (EmailState.PENDING, 0, "")))  # busy account: skipped
    assert _row(email) == (EmailState.FAILED, 0, service.CANCELLED)
    assert _deliver_now(email) is None
    assert mail.outbox == [] and not _setup_tokens(staff).exists()  # no SETUP_LINK was ever minted
    record = _temporary_records(staff, live=True).get()  # the TEMPORARY_PASSWORD record stays live
    assert record.token_hash == credentials.token_hash("temporary", temporary)
    account = Account.objects.get(pk=staff)
    assert (account.state, account.security_state) == (
        AccountState.ACTIVE,
        SecurityState.MUST_CHANGE_PASSWORD,
    )
    assert audit_actions(staff) == [AuditAction.TEMPORARY_PASSWORD_ISSUED]
    assert _login_status(account.email, temporary) == 200
    assert _temporary_records(staff, live=True).count() == 1  # signing in does not use it up


def test_a_worker_first_mints_a_link_that_the_waiting_temporary_password_then_supersedes(
    monkeypatch, observer
):
    admin = active_admin()
    staff, email = _pending_volunteer()
    results = pause_race(
        monkeypatch,
        observer,
        _deliver(email),
        _temporary_password(staff, admin),
        owner=locmem.EmailBackend,
        name="send_messages",
    )
    temporary = results["second"][1]
    assert results["first"] == ("ok", EmailState.SENT)
    assert _row(email) == (EmailState.SENT, 1, "") and len(mail.outbox) == 1
    minted = _setup_tokens(staff).get()
    assert minted.superseded_at is not None  # the temporary password retired the link the worker minted
    assert minted.token_hash == credentials.token_hash("setup", _link_token())
    assert _setup_status(_link_token()) == (400, "SETUP_TOKEN_INVALID")
    record = _temporary_records(staff, live=True).get()
    assert record.token_hash == credentials.token_hash("temporary", temporary)
    account = Account.objects.get(pk=staff)
    assert account.security_state == SecurityState.MUST_CHANGE_PASSWORD
    assert audit_actions(staff) == [AuditAction.TEMPORARY_PASSWORD_ISSUED]
    assert _login_status(account.email, temporary) == 200
    assert _temporary_records(staff, live=True).count() == 1


# --- (d) a delayed row against a setup-link reissue ----------


def test_a_worker_on_the_old_row_first_then_the_reissue_leaves_one_live_link_after_the_newest_is_sent(
    monkeypatch, observer
):
    admin = active_admin()
    staff, old = _pending_volunteer()
    results = pause_race(
        monkeypatch,
        observer,
        _deliver(old),
        _issue(staff, "SETUP_LINK", admin),
        owner=locmem.EmailBackend,
        name="send_messages",
    )
    assert results["first"] == ("ok", EmailState.SENT)
    assert results["second"][0] == "ok" and results["second"][1]["mechanism"] == "SETUP_LINK"
    old_link = _link_token()
    assert _row(old) == (EmailState.SENT, 1, "")  # it left before the reissue
    assert not _setup_tokens(staff, live=True).exists()  # the reissue retired its link; the new one is unsent
    new = EmailLog.objects.filter(account_id=staff, template=Template.STAFF_SETUP_LINK).latest("pk")
    assert new.pk > old and _row(new.pk) == (EmailState.PENDING, 0, "")
    assert _deliver_now(new.pk) == EmailState.SENT
    live = _setup_tokens(staff, live=True).get()  # exactly one live link, the newest email's
    assert live.token_hash == credentials.token_hash("setup", _link_token())
    assert _setup_tokens(staff).count() == 2 and len(mail.outbox) == 2
    assert _setup_status(old_link) == (400, "SETUP_TOKEN_INVALID")
    assert _setup_status(_link_token()) == (200, None)
    assert Account.objects.get(pk=staff).security_state == SecurityState.NONE


def test_a_reissue_first_cancels_the_old_row_and_the_worker_skips_then_only_the_newest_email_mints(
    monkeypatch, observer
):
    admin = active_admin()
    staff, old = _pending_volunteer()
    results = pause_race(
        monkeypatch,
        observer,
        _issue(staff, "SETUP_LINK", admin),
        _busy_then_state(old),
        owner=staff_credentials,
        name="queue_email",  # `first` stops after queueing the new email, before it commits
        second_blocks=False,
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("ok", (None, (EmailState.PENDING, 0, "")))
    assert _row(old) == (EmailState.FAILED, 0, service.CANCELLED)  # the old row is dead after the commit
    assert _deliver_now(old) is None
    assert mail.outbox == [] and not _setup_tokens(staff).exists()
    new = EmailLog.objects.filter(account_id=staff, template=Template.STAFF_SETUP_LINK).latest("pk")
    assert new.pk > old and _row(new.pk) == (EmailState.PENDING, 0, "")
    assert _deliver_now(new.pk) == EmailState.SENT
    live = _setup_tokens(staff, live=True).get()
    assert live.token_hash == credentials.token_hash("setup", _link_token())
    assert _setup_tokens(staff).count() == 1 and len(mail.outbox) == 1
    assert audit_actions(staff) == [AuditAction.SETUP_LINK_ISSUED]


# --- (e) first Admin against a concurrent creation with the same email ----------


def _coordinator() -> int:
    """A committed active staff account that is not an Admin (the audit actor of the creation below)."""
    return new_staff(Role.EVENT_COORDINATOR, security_state=SecurityState.NONE)


def _create_volunteer(email: str, actor_pk: int):
    """Deliberate change, ED-C16 (SD-122): a Coordinator may no longer create Volunteers through the service,
    and no Admin exists while the first-Admin command runs. These races concern the shared email uniqueness
    and the command's own records, so the creation runs the service's body (`create_account_with_setup_link`
    in one transaction, the unique-email mapping included) with the non-Admin account as the audit actor."""

    def run() -> int:
        from django.db import IntegrityError

        from apps.accounts.integrity import violated_fields
        from apps.core.errors import ApiError, ErrorCode

        try:
            with transaction.atomic():
                return staff_accounts.create_account_with_setup_link(
                    email,
                    "Volunteer Race",
                    Role.VOLUNTEER,
                    "",
                    actor=_admin_actor(actor_pk),
                    source_address=None,
                    trigger="staff.created",
                ).pk
        except IntegrityError as exc:
            if "email" not in violated_fields(exc):
                raise
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                "The request is invalid.",
                status=400,
                errors={"email": EMAIL_TAKEN},
            ) from exc

    return run


def _first_admin(email: str):
    return lambda: first_admin.create_first_admin(email, "First Admin").pk


def _accounts_with(email: str) -> list[Account]:
    return list(Account.objects.filter(email__iexact=email))


def _assert_one_volunteer_no_admin_and_only_its_own_records(email: str) -> Account:
    accounts = _accounts_with(email)
    assert len(accounts) == 1 and accounts[0].role == Role.VOLUNTEER
    assert not Account.objects.filter(role=Role.ADMIN).exists()
    # only the creator's records: created + setup link issued, and the one queued email
    assert audit_actions(accounts[0].pk) == [AuditAction.ACCOUNT_CREATED, AuditAction.SETUP_LINK_ISSUED]
    assert EmailLog.objects.filter(recipient__iexact=email).count() == 1
    return accounts[0]


@pytest.mark.parametrize("variant", ["exact", "case-variant"])
def test_a_first_admin_waiting_on_a_concurrent_same_email_creation_is_refused_with_nothing_written(
    monkeypatch, observer, variant
):
    coordinator = _coordinator()
    tag = uuid.uuid4().hex[:8]
    # The command lower-cases the address. "exact": the volunteer holds exactly that address. "case-variant":
    # it holds the same address with capitals (Django keeps a local part's case), so only the
    # case-insensitive unique index can stop the command.
    stored, wanted = (f"race-{tag}@example.com",) * 2
    if variant == "case-variant":
        stored = f"Race-{tag}@example.com"
    results = pause_race(
        monkeypatch,
        observer,
        _create_volunteer(stored, coordinator),
        _first_admin(wanted),
        owner=audit,
        name="record",  # `first` stops right after its INSERT (before its audit rows), uncommitted
        before=True,
    )
    volunteer = Account.objects.get(email__iexact=stored)
    assert volunteer.email == stored and (variant == "exact") == (stored == wanted)
    assert results["first"] == ("ok", volunteer.pk)
    assert results["second"] == ("refused", FIRST_ADMIN_TAKEN)  # mapped from the unique index, not a crash
    _assert_one_volunteer_no_admin_and_only_its_own_records(stored)


def test_a_concurrent_same_email_creation_waiting_on_a_first_admin_gets_the_email_field_error(
    monkeypatch, observer
):
    coordinator = _coordinator()
    email = f"first-{uuid.uuid4().hex[:8]}@example.com"
    results = pause_race(
        monkeypatch,
        observer,
        _first_admin(email),
        _create_volunteer(email, coordinator),
        owner=audit,
        name="record",  # `first` (the command) stops after its INSERT, holding the advisory lock
        before=True,
    )
    admin = Account.objects.get(email__iexact=email)
    assert results["first"] == ("ok", admin.pk) and admin.role == Role.ADMIN
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"email": EMAIL_TAKEN}
    assert len(_accounts_with(email)) == 1
    assert audit_actions(admin.pk) == [AuditAction.ACCOUNT_CREATED, AuditAction.SETUP_LINK_ISSUED]
    assert EmailLog.objects.filter(recipient__iexact=email).count() == 1


def test_a_case_variant_creation_waiting_on_a_first_admin_is_refused_by_the_case_insensitive_index(
    monkeypatch, observer
):
    coordinator = _coordinator()
    email = f"first-{uuid.uuid4().hex[:8]}@example.com"  # the command stores it lower-case
    variant = email.replace("first-", "First-")
    results = pause_race(
        monkeypatch,
        observer,
        _first_admin(email),
        _create_volunteer(variant, coordinator),
        owner=audit,
        name="record",
        before=True,
    )
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"email": EMAIL_TAKEN}
    accounts = _accounts_with(email)
    assert [(a.email, a.role) for a in accounts] == [(email, Role.ADMIN)]
