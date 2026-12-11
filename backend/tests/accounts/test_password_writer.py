"""The single password writer and the security-state setter (Phase 2 Task 6).

FR-RBAC-14s / AT-ACC-51 (a restriction clears only with a new password hash, in one transaction),
FR-RBAC-14b / FR-DATA-27 (tokens consumed in the transaction that writes the hash), FR-RBAC-14t / NFR-SEC-2 /
TB-45 (every session ends), FR-RBAC-14h (a temporary password is never stored, logged or audited),
FR-TEAM-15h (email).
"""

from __future__ import annotations

import ast
import json
import uuid
from pathlib import Path

import pytest
from django.conf import settings
from django.db import transaction

from apps.accounts import credentials, passwords
from apps.accounts.models import (
    Account,
    AccountSession,
    AccountState,
    CredentialSetupToken,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    PasswordResetToken,
    Role,
    SecurityState,
    SessionKind,
)
from apps.accounts.passwords import CredentialAlreadyUsed, Mechanism
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.notifications.models import EmailLog

pytestmark = pytest.mark.django_db
CID = uuid.UUID(int=12)
APPS = Path(settings.BASE_DIR) / "apps"


def _account(email="staff@example.com", role=Role.VOLUNTEER, **extra) -> Account:
    participant = role == Role.PARTICIPANT
    return Account.objects.create_account(
        email,
        password="old password value",
        full_name="Test Person",
        role=role,
        participant_type=ParticipantType.EXTERNAL if participant else ParticipantType.STAFF,
        state=AccountState.ACTIVE,
        unique_user_id="TF26-0000000A" if participant else None,
        **extra,
    )


def _session(account: Account, key: str) -> None:
    from django.utils import timezone

    AccountSession.objects.create(
        session_key=key,
        session_data="",
        expire_date=timezone.now() + timezone.timedelta(hours=1),
        account=account,
        kind=SessionKind.STAFF,
    )


# --- AT-ACC-51: nothing else can clear (or set) the state ---------------------------------------------------


WRITER_MODULES = ("passwords.py", "managers.py")  # the only modules that may write a hash (FR-RBAC-14s)
# Writing any of these outside the writer modules would set, clear or fake a restriction or a password.
WATCHED_ATTRIBUTES = {
    "password",
    "password_changed_at",
    "security_state",
    "security_state_set_at",
    "security_state_set_by",
}
QUERYSET_WRITERS = {"update", "bulk_update", "update_or_create", "get_or_create"}
# `**changes` the scan cannot read: only where it was reviewed and its model has none of the watched fields
# (the session store updates `AccountSession` rows).
DYNAMIC_ALLOWED = {
    ("accounts", "session_store.py"),
    # Deliberate change (4.5 plan section 12.2): the payments state writer and the receipt decision pass a
    # `**changes` dict for `Payment` and `WebhookReceipt` rows, which have none of the watched fields.
    ("payments", "state.py"),
    ("payments", "processing.py"),
    # Deliberate change (4.13a plan section 13.3): the accommodation settings and gender-option writers pass a
    # reviewed `**changes` dict for `Settings` and `GenderOption` rows, which have none of the watched fields.
    ("accommodation", "configuration.py"),
    ("accommodation", "genders.py"),
    ("accommodation", "welfare.py"),  # blanks a hostel request's text fields (no watched field)
}
VALUE_CONTAINERS = {"defaults", "create_defaults"}  # update_or_create / get_or_create value dictionaries


def _dict_keys(node: ast.AST) -> set[str]:
    """The constant keys of a dict literal or a `dict(...)` call; empty for anything else."""
    if isinstance(node, ast.Dict):
        return {k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dict":
        return {k.arg for k in node.keywords if k.arg}
    return set()


def _writer_hits(call: ast.Call) -> list[str]:
    """Watched names a queryset writer would write, plus `<dynamic>` for a `**` it cannot see through."""
    hits: set[str] = set()
    for keyword in call.keywords:
        if keyword.arg in WATCHED_ATTRIBUTES:
            hits.add(keyword.arg)
        elif keyword.arg in VALUE_CONTAINERS:
            hits |= _dict_keys(keyword.value) & WATCHED_ATTRIBUTES
        elif keyword.arg is None:  # **{...}, **dict(...) or **something
            keys = _dict_keys(keyword.value)
            if isinstance(keyword.value, ast.Dict | ast.Call) and (
                keys or isinstance(keyword.value, ast.Dict)
            ):
                hits |= keys & WATCHED_ATTRIBUTES
                for key, value in zip(
                    getattr(keyword.value, "keys", []), getattr(keyword.value, "values", []), strict=False
                ):
                    if key is None:  # a nested ** inside the literal
                        hits.add("<dynamic>")
                    elif isinstance(key, ast.Constant) and key.value in VALUE_CONTAINERS:
                        hits |= _dict_keys(value) & WATCHED_ATTRIBUTES
            else:
                hits.add("<dynamic>")
    field_lists = [*call.args, *(k.value for k in call.keywords if k.arg and k.arg not in VALUE_CONTAINERS)]
    for arg in field_lists:  # bulk_update(objs, ["security_state"]) / fields=[...]: the field names
        for node in ast.walk(arg):
            if isinstance(node, ast.Constant) and node.value in WATCHED_ATTRIBUTES:
                hits.add(node.value)
    return sorted(hits)


def _offences(source: str) -> list[str]:
    """Every way a module could change a password or a security state outside the writer modules: assigning
    a watched attribute or `setattr(x, "<watched>", ...)`; `set_password(` / `set_unusable_password(`; and,
    for `.update(`, `.bulk_update(`, `.update_or_create(` and `.get_or_create(`, a watched field given as a
    keyword, in `defaults=` / `create_defaults=`, in `**{...}` / `**dict(...)`, or named in a field list (a
    `**` the scan cannot read is flagged too). Creating an account with `create_account(password=...)` is
    not an offence."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            found += [
                t.attr for t in targets if isinstance(t, ast.Attribute) and t.attr in WATCHED_ATTRIBUTES
            ]
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name in {"set_password", "set_unusable_password"}:
                found.append(f"{name}()")
            elif (
                name == "setattr"
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and node.args[1].value in WATCHED_ATTRIBUTES
            ):
                found.append(f"setattr({node.args[1].value})")
            elif name in QUERYSET_WRITERS and isinstance(func, ast.Attribute):
                found += [f"{name}({hit})" for hit in _writer_hits(node)]
    return found


@pytest.mark.srs("FR-RBAC-14s", "AT-ACC-51", scope="infrastructure")
def test_only_the_password_module_assigns_security_state_or_writes_a_password():
    offenders = []
    for path in APPS.rglob("*.py"):
        if "migrations" in path.parts or path.name in WRITER_MODULES and path.parent.name == "accounts":
            continue
        allowed_dynamic = path.parts[-2:] in DYNAMIC_ALLOWED
        offenders += [
            f"{path.relative_to(APPS)}: {name}"
            for name in _offences(path.read_text("utf-8"))
            if not (allowed_dynamic and name.endswith("(<dynamic>)"))
        ]
    assert offenders == []  # models.py is scanned too


@pytest.mark.srs("FR-RBAC-14s", "AT-ACC-51", scope="infrastructure")
@pytest.mark.parametrize(
    "stray",
    [
        "account.set_password(raw)",
        "account.set_unusable_password()",
        "set_unusable_password()",
        "Account.objects.filter(pk=1).update(password=hashed)",
        "Account.objects.filter(pk=1).update(security_state='NONE')",
        "Account.objects.filter(pk=1).update(security_state_set_at=None)",
        "Account.objects.filter(pk=1).update(security_state_set_by=None)",
        "Account.objects.filter(pk=1).update(password_changed_at=now)",
        "Account.objects.filter(pk=1).update(**{'password': hashed, 'state': 'ACTIVE'})",
        "Account.objects.filter(pk=1).update(**{'security_state': 'NONE'})",
        "Account.objects.filter(pk=1).update(**dict(security_state='NONE'))",
        "Account.objects.filter(pk=1).update(**changes)",
        "Account.objects.bulk_update(rows, ['password'])",
        "Account.objects.bulk_update(rows, fields=['state', 'security_state'])",
        "Account.objects.bulk_update(rows, ('security_state_set_at',))",
        "Account.objects.update_or_create(pk=1, defaults={'security_state': 'NONE'})",
        "Account.objects.update_or_create(pk=1, defaults=dict(password=hashed))",
        "Account.objects.update_or_create(pk=1, create_defaults={'security_state': 'NONE'}, defaults={})",
        "Account.objects.update_or_create(pk=1, defaults={}, password=hashed)",
        "Account.objects.update_or_create(pk=1, **{'defaults': {'security_state': 'NONE'}})",
        "Account.objects.get_or_create(pk=1, defaults={'security_state': 'NONE'})",
        "Account.objects.get_or_create(email=e, password=hashed)",
        "setattr(account, 'security_state', 'NONE')",
        "setattr(account, 'password', hashed)",
        "account.password = hashed",
        "account.security_state = 'NONE'",
        "account.security_state += x",
        "account.security_state_set_by = admin",
    ],
)
def test_the_writer_scan_catches_a_stray_password_or_state_write(stray):
    assert _offences(f"def f(account):\n    {stray}\n") != []


@pytest.mark.srs("FR-RBAC-14s", "AT-ACC-51", scope="infrastructure")
@pytest.mark.parametrize(
    "fine",
    [
        "Account.objects.create_account(email, password=raw, full_name='x')",
        "Account.objects.filter(pk=1).update(state='ACTIVE')",
        "Account.objects.filter(password=x, security_state='NONE').update(state='ACTIVE')",  # lookups only
        "Account.objects.bulk_update(rows, ['state'])",
        "Account.objects.update_or_create(pk=1, defaults={'state': 'ACTIVE'})",
        "Account.objects.get_or_create(email=e, defaults={'full_name': 'x'})",
        "Account.objects.filter(pk=1).update(**{'state': 'ACTIVE'})",
        "setattr(account, field, value)",
        "setattr(account, 'state', value)",
        "flag = account.has_usable_password()",
        "check = account.check_password(raw)",
        "state = account.security_state",
    ],
)
def test_the_writer_scan_does_not_flag_account_creation_or_reads(fine):
    assert _offences(f"def f(account):\n    {fine}\n") == []


@pytest.mark.srs("FR-RBAC-14s", "AT-ACC-51", scope="infrastructure")
def test_a_restriction_cannot_be_cleared_without_a_password():
    account = _account(security_state=SecurityState.MUST_CHANGE_PASSWORD)
    with pytest.raises(ValueError):
        passwords.set_security_state(
            account, SecurityState.NONE, actor=account, reason="x", correlation_id=CID
        )
    account.refresh_from_db()
    assert account.security_state == SecurityState.MUST_CHANGE_PASSWORD


@pytest.mark.srs("FR-RBAC-14s", scope="infrastructure")
def test_the_state_clears_only_together_with_the_new_hash():
    account = _account(security_state=SecurityState.FORCE_PASSWORD_RESET)

    def explode(*args, **kwargs):
        raise RuntimeError("audit store down")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(passwords.audit, "record", explode)
        with pytest.raises(RuntimeError):
            passwords.write_password(
                account, "brand new password", mechanism=Mechanism.RESET, actor=account, correlation_id=CID
            )
    account.refresh_from_db()
    assert account.security_state == SecurityState.FORCE_PASSWORD_RESET and account.check_password(
        "old password value"
    )


# --- write_password -----------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14t", "NFR-SEC-2", "FR-TEAM-15h", scope="infrastructure")
def test_a_password_write_clears_the_state_ends_every_session_audits_and_emails():
    account = _account(security_state=SecurityState.MUST_CHANGE_PASSWORD)
    _session(account, "a" * 32)
    _session(account, "b" * 32)
    passwords.write_password(
        account, "brand new password", mechanism=Mechanism.CHANGE, actor=account, correlation_id=CID
    )
    account.refresh_from_db()
    assert account.check_password("brand new password") and not account.check_password("old password value")
    assert account.security_state == SecurityState.NONE and account.password_changed_at is not None
    assert not AccountSession.objects.filter(account=account).exists()  # TB-45: the current one too
    actions = list(AuditLog.objects.filter(correlation_id=CID).values_list("action", flat=True))
    assert sorted(actions) == sorted([AuditAction.PASSWORD_CHANGED, AuditAction.SECURITY_STATE_CLEARED])
    email = EmailLog.objects.get(correlation_id=CID)
    assert (email.template, email.trigger) == ("password_changed", "password.change")


@pytest.mark.srs("FR-RBAC-14b", "FR-DATA-27", scope="infrastructure")
def test_tokens_are_consumed_in_the_same_transaction_and_work_exactly_once():
    account = _account(security_state=SecurityState.PENDING_PASSWORD_SETUP)
    token, _ = credentials.issue_setup_token(account)
    with transaction.atomic():
        row = credentials.find_setup_token(token)
        passwords.write_password(
            account,
            "first password",
            mechanism=Mechanism.SETUP,
            actor=account,
            consume=[row],
            correlation_id=CID,
        )
    assert CredentialSetupToken.objects.get().consumed_at is not None
    with pytest.raises(credentials.CredentialError):
        credentials.find_setup_token(token)
    with pytest.raises(CredentialAlreadyUsed):  # a concurrent second use of the same row
        passwords.write_password(
            account,
            "second password",
            mechanism=Mechanism.SETUP,
            actor=account,
            consume=[row],
            correlation_id=CID,
        )
    account.refresh_from_db()
    assert account.check_password("first password")


def test_a_password_write_retires_every_outstanding_credential():
    account = _account(role=Role.PARTICIPANT)
    credentials.issue_otp(account, OtpPurpose.PASSWORD_RESET)
    credentials.issue_reset_token(account)
    passwords.write_password(
        account, "brand new password", mechanism=Mechanism.CHANGE, actor=account, correlation_id=CID
    )
    assert not EmailOtp.objects.filter(purpose=OtpPurpose.PASSWORD_RESET, consumed_at__isnull=True).exists()
    assert not PasswordResetToken.objects.filter(consumed_at__isnull=True).exists()


@pytest.mark.parametrize("raw", ["", "short", "1234567", None, 12345678])
def test_a_password_shorter_than_eight_characters_is_refused(raw):
    account = _account()
    with pytest.raises(ApiError) as refused:
        passwords.write_password(account, raw, mechanism=Mechanism.CHANGE, actor=account, correlation_id=CID)
    assert refused.value.code == "VALIDATION_FAILED"
    account.refresh_from_db()
    assert account.check_password("old password value")


def test_the_password_writer_runs_as_the_runtime_role(as_runtime_role):
    account = _account(security_state=SecurityState.FORCE_PASSWORD_RESET)
    credentials.issue_reset_token(account)
    with as_runtime_role():
        passwords.write_password(
            account, "brand new password", mechanism=Mechanism.RESET, actor=account, correlation_id=CID
        )
    account.refresh_from_db()
    assert account.security_state == SecurityState.NONE


# --- set_security_state -------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14t", "FR-RBAC-14l", scope="infrastructure")
def test_setting_a_restriction_ends_every_session_and_is_audited_with_its_reason():
    admin, staff = _account("admin@example.com", Role.ADMIN), _account()
    _session(staff, "c" * 32)
    passwords.set_security_state(
        staff,
        SecurityState.FORCE_PASSWORD_RESET,
        actor=admin,
        reason="Suspected compromise",
        correlation_id=CID,
    )
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.FORCE_PASSWORD_RESET and staff.security_state_set_by == admin
    assert not AccountSession.objects.filter(account=staff).exists()
    entry = AuditLog.objects.get(correlation_id=CID)
    assert (entry.action, entry.reason, entry.new_status) == (
        AuditAction.SECURITY_STATE_SET,
        "Suspected compromise",
        SecurityState.FORCE_PASSWORD_RESET,
    )


# --- Temporary passwords (FR-RBAC-14h, 14i, 14t) ------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-14h", "FR-RBAC-14i", "FR-RBAC-14m", scope="infrastructure")
def test_a_temporary_password_sets_must_change_ends_sessions_and_is_never_recorded(caplog):
    admin, staff = _account("admin@example.com", Role.ADMIN), _account()
    _session(staff, "d" * 32)
    value, _ = passwords.issue_temporary_password(staff, issued_by=admin, correlation_id=CID)
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.MUST_CHANGE_PASSWORD and staff.check_password(value)
    assert not AccountSession.objects.filter(account=staff).exists()
    audit_text = json.dumps(list(AuditLog.objects.values()), default=str)
    assert value not in audit_text and value not in caplog.text
    assert not EmailLog.objects.exists()  # never emailed (FR-RBAC-14h)


# --- An account awaiting setup leaves that state only through its setup link (FR-RBAC-14d) ---------------


@pytest.mark.srs("FR-RBAC-14d", "FR-RBAC-14s", scope="infrastructure")
@pytest.mark.parametrize("mechanism", [Mechanism.CHANGE, Mechanism.RESET])
def test_write_password_refuses_to_release_a_pending_setup_account_by_any_other_mechanism(mechanism):
    from apps.notifications.service import queue_email
    from apps.notifications.templates import Template

    account = _account(security_state=SecurityState.PENDING_PASSWORD_SETUP)
    with transaction.atomic():
        pending = queue_email(Template.STAFF_SETUP_LINK, account=account, trigger="t", correlation_id=CID)
    audits = AuditLog.objects.count()
    with pytest.raises(ValueError):
        passwords.write_password(
            account, "brand new password", mechanism=mechanism, actor=account, correlation_id=CID
        )
    account.refresh_from_db()
    assert account.security_state == SecurityState.PENDING_PASSWORD_SETUP and account.check_password(
        "old password value"
    )
    assert account.password_changed_at is None and AuditLog.objects.count() == audits
    pending.refresh_from_db()
    assert pending.state == "PENDING"  # nothing was cancelled by the refused write


@pytest.mark.srs("FR-RBAC-14d", "FR-RBAC-14s", scope="infrastructure")
def test_write_password_releases_a_pending_setup_account_through_the_setup_mechanism():
    account = _account(security_state=SecurityState.PENDING_PASSWORD_SETUP)
    passwords.write_password(
        account, "brand new password", mechanism=Mechanism.SETUP, actor=account, correlation_id=CID
    )
    account.refresh_from_db()
    assert account.security_state == SecurityState.NONE and account.check_password("brand new password")


@pytest.mark.srs("FR-RBAC-14d", "FR-RBAC-14s", scope="infrastructure")
@pytest.mark.parametrize("target", [SecurityState.MUST_CHANGE_PASSWORD, SecurityState.FORCE_PASSWORD_RESET])
def test_set_security_state_refuses_to_move_a_pending_setup_account_to_another_restriction(target):
    account = _account(security_state=SecurityState.PENDING_PASSWORD_SETUP)
    audits = AuditLog.objects.count()
    with pytest.raises(ValueError):
        passwords.set_security_state(account, target, actor=account, reason="x", correlation_id=CID)
    account.refresh_from_db()
    assert (
        account.security_state == SecurityState.PENDING_PASSWORD_SETUP and AuditLog.objects.count() == audits
    )


@pytest.mark.srs("FR-RBAC-14d", "FR-RBAC-14c", scope="infrastructure")
def test_set_security_state_still_enters_and_renews_pending_setup():
    account = _account(security_state=SecurityState.MUST_CHANGE_PASSWORD)
    for _ in range(2):  # entering it, then reissuing the link (the same state again)
        passwords.set_security_state(
            account, SecurityState.PENDING_PASSWORD_SETUP, actor=account, reason="", correlation_id=CID
        )
    account.refresh_from_db()
    assert account.security_state == SecurityState.PENDING_PASSWORD_SETUP


# --- issue_temporary_password retries only a repeated value (FR-RBAC-14f, Milestone A) ----------------------


def _draws(monkeypatch, values: list[str]) -> list[str]:
    drawn: list[str] = []

    def fake():
        drawn.append(values[min(len(drawn), len(values) - 1)])
        return drawn[-1]

    monkeypatch.setattr(credentials, "new_temporary_password", fake)
    return drawn


@pytest.mark.srs("FR-RBAC-14f", scope="infrastructure")
def test_a_repeated_temporary_value_is_drawn_again_and_only_the_fresh_one_is_recorded(monkeypatch):
    admin, first, second = (
        _account("admin@example.com", Role.ADMIN),
        _account("a@example.com"),
        _account("b@example.com"),
    )
    drawn = _draws(monkeypatch, ["ABCDEFGHJKLMNPQR", "ABCDEFGHJKLMNPQR", "STUVWXYZabcdefgh"])
    passwords.issue_temporary_password(first, issued_by=admin, correlation_id=CID)
    value, record = passwords.issue_temporary_password(second, issued_by=admin, correlation_id=uuid.uuid4())
    assert value == "STUVWXYZabcdefgh" and len(drawn) == 3  # the second account's first draw collided
    second.refresh_from_db()
    assert second.check_password(value) and second.security_state == SecurityState.MUST_CHANGE_PASSWORD
    assert CredentialSetupToken.objects.filter(account=second).get() == record  # no half-written duplicate
    issued = AuditLog.objects.filter(
        action=AuditAction.TEMPORARY_PASSWORD_ISSUED, target_type="account", target_id=str(second.pk)
    )
    assert issued.count() == 1  # the failed attempt rolled back with its savepoint


@pytest.mark.srs("FR-RBAC-14f", scope="infrastructure")
def test_a_value_that_keeps_repeating_gives_up_after_three_draws(monkeypatch):
    admin, first, second = (
        _account("admin@example.com", Role.ADMIN),
        _account("a@example.com"),
        _account("b@example.com"),
    )
    drawn = _draws(monkeypatch, ["ABCDEFGHJKLMNPQR"])  # always the same
    passwords.issue_temporary_password(first, issued_by=admin, correlation_id=CID)
    drawn.clear()
    with pytest.raises(RuntimeError, match="unique temporary password"):
        passwords.issue_temporary_password(second, issued_by=admin, correlation_id=uuid.uuid4())
    assert len(drawn) == 3
    second.refresh_from_db()
    assert second.security_state == SecurityState.NONE and not CredentialSetupToken.objects.filter(
        account=second
    )


class _Cause(Exception):
    def __init__(self, name):
        super().__init__("driver error")
        self.diag = type("Diag", (), {"constraint_name": name})()


@pytest.mark.srs("FR-RBAC-14f", scope="infrastructure")
@pytest.mark.parametrize("name", ["accounts_account_email_key", "some_check_constraint", None])
def test_any_other_integrity_error_is_raised_at_once_without_a_retry(monkeypatch, name):
    from django.db import IntegrityError

    admin, staff = _account("admin@example.com", Role.ADMIN), _account("a@example.com")
    drawn = _draws(monkeypatch, ["ABCDEFGHJKLMNPQR", "STUVWXYZabcdefgh"])

    def broken(*args, **kwargs):
        error = IntegrityError("not a repeated value")
        error.__cause__ = _Cause(name)
        raise error

    monkeypatch.setattr(credentials, "record_temporary_password", broken)
    with pytest.raises(IntegrityError):
        passwords.issue_temporary_password(staff, issued_by=admin, correlation_id=CID)
    assert len(drawn) == 1  # no second draw
    staff.refresh_from_db()
    assert staff.security_state == SecurityState.NONE and staff.check_password("old password value")
