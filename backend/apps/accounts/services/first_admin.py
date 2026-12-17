"""Bootstrapping the first Admin (TB-52; Task 10 D-6; plan §13). Used by `manage.py create_first_admin`.

No Admin exists to create the first one (FR-RBAC-2), so a server operator runs a command. Both operations
run in one transaction that first takes the shared active-Admin advisory lock (D-2), then locks every `ADMIN`
row, so they are serialised with each other and with every suspension, role change, credential issue and
setup completion. Any refusal raises `FirstAdminRefused` before anything is written.

- **Create:** refused if any account holds role `ADMIN` (whatever its state) or if the email is taken.
  Otherwise the account is created exactly like an Admin-created staff account: `ACTIVE`, `STAFF`,
  `PENDING_PASSWORD_SETUP`, unusable password; audited `account_created` + `setup_link_issued` with actor
  `SYSTEM`; the setup-link email is queued, and the worker mints the link when it sends it (TB-47), so no
  token exists in this process.
- **Reissue (`--reissue-setup-link`):** only when exactly one `ADMIN` account exists and it is staff,
  `ACTIVE`, `PENDING_PASSWORD_SETUP`, with the supplied normalised email. Earlier setup links stop working
  (`retire_setup_credentials`, FR-RBAC-14c) and so do their pending emails (F1); a new link email is
  queued; audited `setup_link_issued`
  (`{"reissue": true}`). It never creates an account and never changes a role or state.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.notifications.service import cancel_pending_credential_emails, queue_email
from apps.notifications.templates import Template

from .. import credentials
from ..admin_set import lock_admin_set
from ..email_domain import college_email_required, is_college_email
from ..integrity import violated_fields
from ..models import Account, AccountState, ParticipantType, Role, SecurityState
from .staff_accounts import create_account_with_setup_link


class FirstAdminRefused(Exception):
    """A safe, specific refusal: nothing was written."""


def normalise_email(email: str) -> str:
    value = str(email or "").strip().lower()
    try:
        validate_email(value)
    except ValidationError as exc:
        raise FirstAdminRefused("The email address is not valid.") from exc
    return value


def _lock_admin_rows() -> list[Account]:
    """After the advisory lock: lock and return every account holding role `ADMIN`, in id order."""
    return list(Account.objects.select_for_update().filter(role=Role.ADMIN).order_by("pk"))


def create_first_admin(email: str, name: str) -> Account:
    email = normalise_email(email)
    if not is_college_email(email):  # D2 (owner decision of 17 December 2026)
        raise FirstAdminRefused(f"{college_email_required()} Nothing was changed.")
    name = str(name or "").strip()
    if len(name) < 2:
        raise FirstAdminRefused("The name must have at least 2 characters.")
    try:
        with transaction.atomic():
            lock_admin_set()  # D-2: the first lock of the transaction
            if _lock_admin_rows():
                raise FirstAdminRefused("An Admin account already exists; nothing was changed.")
            if Account.objects.filter(email__iexact=email).exists():
                raise FirstAdminRefused(
                    "That email address already belongs to an account; nothing was changed."
                )
            return create_account_with_setup_link(
                email,
                name,
                Role.ADMIN,
                "",
                actor=audit.SYSTEM,
                source_address=None,
                trigger="first_admin.created",
            )
    except IntegrityError as exc:  # a concurrent insert took the email after the check above
        if "email" not in violated_fields(exc):
            raise
        raise FirstAdminRefused("That email address is already in use; nothing was changed.") from exc


def reissue_setup_link(email: str) -> Account:
    email = normalise_email(email)
    with transaction.atomic():
        lock_admin_set()
        admins = _lock_admin_rows()
        if len(admins) != 1:
            raise FirstAdminRefused("A reissue needs exactly one Admin account; nothing was changed.")
        admin = admins[0]
        if admin.participant_type != ParticipantType.STAFF or admin.state != AccountState.ACTIVE:
            raise FirstAdminRefused("The Admin account is not an active staff account; nothing was changed.")
        if admin.security_state != SecurityState.PENDING_PASSWORD_SETUP:
            raise FirstAdminRefused("The Admin account is not awaiting password setup; nothing was changed.")
        if admin.email.strip().lower() != email:
            raise FirstAdminRefused("The email does not match the Admin account; nothing was changed.")
        correlation_id = audit.new_correlation_id()
        credentials.retire_setup_credentials(admin.pk)
        cancel_pending_credential_emails(admin, templates=(Template.STAFF_SETUP_LINK,))  # F1
        audit.record(
            AuditAction.SETUP_LINK_ISSUED,
            actor=audit.SYSTEM,
            correlation_id=correlation_id,
            target=("account", str(admin.pk)),
            new_status=SecurityState.PENDING_PASSWORD_SETUP,
            metadata={"reissue": True},
        )
        queue_email(
            Template.STAFF_SETUP_LINK,
            account=admin,
            trigger="first_admin.reissue",
            correlation_id=correlation_id,
        )
    return admin
