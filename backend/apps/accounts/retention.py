"""Retention jobs (NFR-PRIV-3; SD-90 pending profile changes, SD-92 ID documents; plan
`docs/phase-4/4.15a-RETENTION-CP0-PLAN.md`, RT-1 to RT-15 and "Review round 1").

- **SD-90** (`delete_due_pending_changes`): every `PendingProfileChange` 29 days old or more, counted from
  `created_at` and whether or not it was consumed, is deleted (RT-4). One transaction per account: the account
  row `FOR NO KEY UPDATE SKIP LOCKED` (G1, it conflicts with the `FOR UPDATE` that `update_profile` and
  `confirm_change` take, so the job and they serialise at G1 and cannot deadlock, plan 6.2), then the due rows
  `FOR UPDATE SKIP LOCKED` ascending id (G2), the delete, and one audit row (G12).
- **SD-92** (`delete_due_id_documents`): an `EXTERNAL` account that is `ACTIVE` or `REJECTED` (never a
  `SUSPENDED` one, SD-109 (5), and never a `PENDING_*` one) whose latest `identity.approved` or
  `identity.rejected` audit row is 89 days old or more loses every ID document (the current reference and the
  `previous_document` of its reapplications) and its reference is cleared to `''` (RT-6 to RT-9). One
  transaction per account: lock `FOR NO KEY UPDATE SKIP LOCKED`, re-check eligibility on the locked row, clear
  the reference, write the audit row, `SET CONSTRAINTS ALL IMMEDIATE` (every deferred database check passes
  before the irreversible step), **then** delete the files, then commit. A storage error rolls that account
  back (the reference is kept) and the next run retries it (plan 4.3).
- **N-5** (`expire_unverified_signups`, owner decision of 17 December 2026): a `PENDING_OTP` signup older
  than `PENDING_SIGNUP_EXPIRY_DAYS` that nothing else refers to is expired. The row cannot be deleted,
  because its signup audit records are append-only and refer to it, so it is **pseudonymised**: a placeholder
  email, no SAP ID, name, phone, institution or ID document, no password, no live code or session. The email
  and SAP ID are free for a new signup. The row stays `PENDING_OTP` and the placeholder domain marks it done.
- Each account runs in its own `try`: one account's error never starves the later ones (finding 2). An error
  is counted and logged with the account id only, never its text or a path (RT-15).
- Nothing here ever waits for a lock (`SKIP LOCKED` throughout), so neither job can be in a wait cycle (R3).
- Both periods are fixed constants (RT-2); a record is due one day early (`DUE_MARGIN`) so that "no more
  than 30 / 90 days" survives scheduling jitter and clock skew (RT-3).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.db import connection, transaction
from django.db.models import CharField, OuterRef, Subquery
from django.db.models.functions import Cast
from django.utils import timezone

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog

from . import storage
from .models import Account, AccountState, ParticipantType, PendingProfileChange
from .passwords import discard_password, participant_of, revoke_issued_credentials
from .sessions import invalidate_account_sessions

logger = logging.getLogger(__name__)

PENDING_CHANGE_MAX_AGE = timedelta(days=30)  # SD-90
ID_DOCUMENT_MAX_AGE = timedelta(days=90)  # SD-92
DUE_MARGIN = timedelta(days=1)  # RT-3
DEFAULT_LIMIT = 500  # accounts per run and job

# SD-92 (SD-109 (5)): a suspended account's documents are held, so SUSPENDED is deliberately absent.
ID_DOCUMENT_STATES = (AccountState.ACTIVE, AccountState.REJECTED)
DECISION_ACTIONS = (AuditAction.APPROVED, AuditAction.REJECTED)


def after_pending_rows_locked() -> None:
    """Called after the SD-90 job holds the account (G1) and its due rows (G2), before it deletes them. A
    no-op; the race tests replace it to pause the job here (plan 6.3 race 1)."""


def after_files_deleted() -> None:
    """Called after the SD-92 job has deleted the files and before its transaction commits. A no-op; tests
    replace it to simulate a crash in that window (plan 4.3)."""


# --- SD-90 --------------------------------------------------------------------------------------------------


def delete_due_pending_changes(*, now: datetime | None = None, limit: int = DEFAULT_LIMIT) -> int:
    """Delete every pending profile change that is due; return the number of rows deleted."""
    now = now or timezone.now()
    cutoff = now - (PENDING_CHANGE_MAX_AGE - DUE_MARGIN)
    account_ids = list(
        PendingProfileChange.objects.filter(created_at__lte=cutoff)
        .order_by("account_id")
        .values_list("account_id", flat=True)
        .distinct()[:limit]
    )
    deleted = busy = errors = 0
    for account_id in account_ids:
        try:
            with transaction.atomic():
                done = _delete_pending_of(account_id, cutoff)
        except Exception:  # noqa: BLE001  (isolated per account; logged by id only, RT-15)
            errors += 1
            logger.error("Retention (SD-90): account %s failed and was rolled back.", account_id)
            continue
        if done is None:
            busy += 1
        else:
            deleted += done
    logger.info(
        "Retention (SD-90): accounts due=%d, rows deleted=%d, skipped as busy=%d, errors=%d.",
        len(account_ids),
        deleted,
        busy,
        errors,
    )
    return deleted


def _lock_account(account_id: int) -> Account | None:
    """The account row `FOR NO KEY UPDATE SKIP LOCKED`, read after the lock; None if busy or gone."""
    return Account.objects.select_for_update(skip_locked=True, no_key=True).filter(pk=account_id).first()


def _delete_pending_of(account_id: int, cutoff: datetime) -> int | None:
    """One account's due rows, in the caller's transaction. None means the account was busy (skipped)."""
    account = _lock_account(account_id)  # G1
    if account is None:
        return None
    ids = list(  # G2: new statement after the account lock; rows locked by someone else are skipped
        PendingProfileChange.objects.select_for_update(skip_locked=True)
        .filter(account_id=account_id, created_at__lte=cutoff)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    after_pending_rows_locked()
    if not ids:
        return 0
    PendingProfileChange.objects.filter(pk__in=ids).delete()
    audit.record(  # G12; no value of any deleted change is recorded (SD-88)
        AuditAction.PENDING_CHANGES_DELETED,
        actor=audit.SYSTEM,
        correlation_id=audit.new_correlation_id(),
        participant=participant_of(account),
        target=("account", str(account.pk)),
        metadata={
            "pending_change_ids": ids,
            "rule": "SD-90",
            "max_age_days": PENDING_CHANGE_MAX_AGE.days,
        },
    )
    return len(ids)


# --- N-5 ----------------------------------------------------------------------------------------------------

EXPIRED_SIGNUP_DOMAIN = "@expired-signup.invalid"  # RFC 2606: can never receive mail
# The account's own sign-in material and history. A row anywhere else that refers to the account (ledger,
# payment, registration, team, accommodation, ...) means it is not expired: every relation not listed here
# counts, so a module added later is protected without a change here.
OWN_RELATIONS = frozenset(
    {
        ("accounts.AccountSession", "account"),
        ("accounts.EmailOtp", "account"),
        ("accounts.CredentialSetupToken", "account"),
        ("accounts.PasswordResetToken", "account"),
        ("accounts.PendingProfileChange", "account"),
        ("audit.AuditLog", "actor"),
        ("audit.AuditLog", "participant"),
        ("notifications.EmailLog", "account"),
    }
)


def _has_dependents(account: Account) -> bool:
    for relation in Account._meta._get_fields(forward=False, reverse=True, include_hidden=True):
        model, field = relation.related_model, relation.field.name
        if (model._meta.label, field) in OWN_RELATIONS:
            continue
        if model._base_manager.filter(**{field: account.pk}).exists():
            return True
    return False


def expire_unverified_signups(*, now: datetime | None = None, limit: int = DEFAULT_LIMIT) -> int:
    """Expire every never-verified signup that is due; return the number of accounts expired."""
    now = now or timezone.now()
    cutoff = now - timedelta(days=settings.PENDING_SIGNUP_EXPIRY_DAYS)
    candidates = list(
        Account.objects.filter(state=AccountState.PENDING_OTP, created_at__lte=cutoff)
        .exclude(participant_type=ParticipantType.STAFF)
        .exclude(email__endswith=EXPIRED_SIGNUP_DOMAIN)
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    )
    expired = errors = 0
    for account_id in candidates:
        try:
            with transaction.atomic():
                expired += _expire_signup(account_id, cutoff, now)
        except Exception:  # noqa: BLE001  (isolated per account; logged by id only, RT-15)
            errors += 1
            logger.error("Retention (N-5): account %s failed and was rolled back.", account_id)
    logger.info("Retention (N-5): signups due=%d, expired=%d, errors=%d.", len(candidates), expired, errors)
    return expired


def _expire_signup(account_id: int, cutoff: datetime, now: datetime) -> bool:
    account = _lock_account(account_id)  # G1: a verification takes the same row, so one of the two wins
    if (
        account is None
        or account.state != AccountState.PENDING_OTP
        or account.created_at > cutoff
        or account.email.endswith(EXPIRED_SIGNUP_DOMAIN)
        or _has_dependents(account)
    ):
        return False
    documents = _documents_of(account) if account.id_document_ref else []
    if documents and not storage.id_document_root_present():
        raise storage.IdDocumentStorageMissing("The ID-document directory is not visible to this process.")
    revoke_issued_credentials(account, now=now)  # codes consumed, pending code emails cancelled
    discard_password(account)
    invalidate_account_sessions(account)
    placeholder = f"expired-{account.pk}{EXPIRED_SIGNUP_DOMAIN}"
    EmailLog.objects.filter(account_id=account.pk).update(recipient=placeholder)
    account.email = placeholder
    account.sap_id = None
    account.campus = None
    for name in ("full_name", "mobile", "institution_name", "city", "programme", "year_of_study",
                 "campus_other", "id_document_ref"):  # fmt: skip
        setattr(account, name, "")
    account.save()
    audit.record(
        AuditAction.SIGNUP_EXPIRED,
        actor=audit.SYSTEM,
        correlation_id=audit.new_correlation_id(),
        participant=participant_of(account),
        target=("account", str(account.pk)),
        metadata={"rule": "N-5", "max_age_days": settings.PENDING_SIGNUP_EXPIRY_DAYS},
    )
    if documents:
        delete_id_documents(account, documents)  # last: the files cannot be rolled back
    return True


# --- SD-92 --------------------------------------------------------------------------------------------------


def _latest_decision_at(account_id: int) -> datetime | None:
    """When verification last closed: the newest approve or reject audit row of the account, or None."""
    return (
        AuditLog.objects.filter(target_type="account", target_id=str(account_id), action__in=DECISION_ACTIONS)
        .order_by("-created_at", "-pk")
        .values_list("created_at", flat=True)
        .first()
    )


def _documents_of(account: Account) -> list[str]:
    """The current reference plus every earlier reapplication document, de-duplicated, in order (RT-7)."""
    names = [account.id_document_ref]
    earlier = AuditLog.objects.filter(
        target_type="account", target_id=str(account.pk), action=AuditAction.APPROVAL_REQUESTED
    ).order_by("pk")
    for metadata in earlier.values_list("metadata", flat=True):
        previous = metadata.get("previous_document") if isinstance(metadata, dict) else None
        if isinstance(previous, str) and previous:
            names.append(previous)
    return list(dict.fromkeys(names))


def delete_id_documents(locked_account: Account, names: list[str]) -> list[str]:
    """Delete these stored ID documents; return the names that were already absent (reusable by 4.15b).

    Must run in the caller's transaction with `locked_account` locked, **after** every database write of the
    operation (the file deletion cannot be rolled back). Every name must be a generated name (FR-SEC-1,
    FR-DATA-23); one that is not refuses the whole call before any file is touched. A missing file is not an
    error; every other storage error is raised so that the caller's transaction rolls back."""
    if not connection.in_atomic_block:
        raise RuntimeError("ID documents must be deleted inside the caller's transaction.")
    if locked_account.pk is None:
        raise ValueError("delete_id_documents needs a saved, locked account.")
    refused = [name for name in names if not storage.is_generated_name(name)]
    if refused:
        raise ValueError(
            f"Account {locked_account.pk}: {len(refused)} stored name(s) are not generated names."
        )
    with connection.cursor() as cursor:
        # Every deferred check of the caller's writes (the audit row's foreign keys) passes before the
        # irreversible step (4.15a review finding 9; in the helper so 4.15b cannot skip it, review H-3).
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    return [name for name in names if not storage.delete_generated_id_document(name)]


def delete_due_id_documents(*, now: datetime | None = None, limit: int = DEFAULT_LIMIT) -> int:
    """Delete the ID documents of every account whose verification closed long enough ago; return the number
    of accounts cleared."""
    now = now or timezone.now()
    cutoff = now - (ID_DOCUMENT_MAX_AGE - DUE_MARGIN)
    latest = (
        AuditLog.objects.filter(
            target_type="account",
            target_id=Cast(OuterRef("pk"), CharField()),
            action__in=DECISION_ACTIONS,
        )
        .order_by("-created_at", "-pk")
        .values("created_at")[:1]
    )
    candidates = list(
        Account.objects.filter(participant_type=ParticipantType.EXTERNAL, state__in=ID_DOCUMENT_STATES)
        .exclude(id_document_ref="")
        .annotate(closed_at=Subquery(latest))
        .filter(closed_at__lte=cutoff)  # no decision row: NULL never qualifies, so the account is kept
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    )
    if candidates and not storage.id_document_root_present():
        # 4.15a review H-1: fail closed. Without the directory every file would look "already absent" and
        # references would be cleared while the files remain elsewhere. Nothing is touched; the task fails.
        logger.error("Retention (SD-92): the ID-document directory is not visible; nothing was changed.")
        raise storage.IdDocumentStorageMissing("The ID-document directory is not visible to this process.")
    cleared = busy = refused = errors = 0
    for account_id in candidates:
        try:
            with transaction.atomic():
                outcome = _delete_documents_of(account_id, cutoff, now)
        except Exception:  # noqa: BLE001  (isolated per account; logged by id only, RT-15)
            errors += 1
            logger.error("Retention (SD-92): account %s failed and was rolled back.", account_id)
            continue
        if outcome == "cleared":
            cleared += 1
        elif outcome == "busy":
            busy += 1
        elif outcome == "refused":
            refused += 1
            logger.error(
                "Retention (SD-92): account %s holds a name that is not a generated name.", account_id
            )
    logger.info(
        "Retention (SD-92): accounts due=%d, cleared=%d, skipped as busy=%d, refused names=%d, errors=%d.",
        len(candidates),
        cleared,
        busy,
        refused,
        errors,
    )
    return cleared


def _delete_documents_of(account_id: int, cutoff: datetime, now: datetime) -> str:
    """One account, in the caller's transaction. Returns `cleared`, `busy`, `ineligible` or `refused`."""
    account = _lock_account(account_id)  # G1
    if account is None:
        return "busy"
    closed_at = _latest_decision_at(account_id)  # a new statement under the lock (RT-8 re-check)
    if (
        account.participant_type != ParticipantType.EXTERNAL
        or account.state not in ID_DOCUMENT_STATES
        or not account.id_document_ref
        or closed_at is None
        or closed_at > cutoff
    ):
        return "ineligible"
    names = _documents_of(account)
    if not all(storage.is_generated_name(name) for name in names):
        return "refused"  # nothing is touched
    absent = [name for name in names if not storage.generated_name_exists(name)]
    Account.objects.filter(pk=account.pk).update(id_document_ref="", updated_at=now)
    audit.record(
        AuditAction.ID_DOCUMENTS_DELETED,
        actor=audit.SYSTEM,
        correlation_id=audit.new_correlation_id(),
        participant=participant_of(account),
        target=("account", str(account.pk)),
        metadata={
            "documents": names,
            "already_absent": absent,
            "verification_closed_at": closed_at.isoformat(),
            "rule": "SD-92",
            "max_age_days": ID_DOCUMENT_MAX_AGE.days,
        },
    )
    gone = delete_id_documents(account, names)  # runs SET CONSTRAINTS ALL IMMEDIATE first (finding 9)
    if sorted(gone) != sorted(absent):  # 4.15a review H-4: a file changed during the run; harmless, noted
        logger.warning(
            "Retention (SD-92): account %s: files changed between the check and the deletion.", account.pk
        )
    after_files_deleted()
    return "cleared"
