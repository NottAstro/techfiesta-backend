"""Participant profile editing and OTP re-verification (FR-TEAM-50, FR-TEAM-52; OD-28; Phase 2 Task 12).

- **Frozen while under review** (FR-TEAM-11; owner ruling 2026-12-09, SD-101, amending OD-38 P-2 interim): an
  account in `PENDING_APPROVAL` changes no profile field at all (403 `APPROVAL_PENDING`); see `_refuse_state`.
- **Direct fields** (`name`, `phone`, `program`, `year`, and `campus` for NMIMS students) apply at once and
  are audited as one `identity.profile_changed` record naming the changed fields and carrying no personal
  value, old or new (FR-TEAM-52, NFR-PRIV-3; P-7 as decided by the owner after the audit, AUD-01).
  Staff lookups read `Account` live; rosters arrive with Phase 4.6.
- **Email and SAP ID** are held in `PendingProfileChange` until a purpose-bound OTP is verified (FR-TEAM-50,
  AT-ACC-15). An email change sends its `EMAIL_CHANGE` OTP to the **new** address; a SAP ID change sends its
  `SAP_CHANGE` OTP to the **registered** address (OD-28). Only an `ACTIVE` account with security state `NONE`
  may ask (P-2 interim), and only with the current password (P-4): a wrong one is `INVALID_CREDENTIALS` on
  `current`, counted per account and per address and audited.
- **A second request supersedes the first** (P-6): the live pending change is retired (`consumed_at` set;
  the audit record, not that column, says whether a change was applied) and the live OTP of that purpose
  consumed, so a code sent for an earlier value can never confirm a later one. The OTP itself is minted by
  the email worker when it sends (TB-47), and the worker refuses a stale email (SD-81, `credentials`).
- **Profile OTP requests have their own allowance** (`profile:<id>`), so they never spend the account's
  password-reset allowance (security review L1).
- **Confirmation** (`confirm_change`): the OTP is checked outside any transaction so failures always count
  (SD-62 pattern); then, in one transaction, the OTP is consumed conditionally (`rowcount == 1`), it must
  have been minted after the pending change, uniqueness is checked again, and the value is applied in a
  savepoint whose `IntegrityError` is mapped by constraint name (SD-87). An email change also retires what
  was addressed to the old address (P-5). Sessions are kept (NFR-SEC-2 lists no profile change); the Unique
  User ID never changes (FR-TEAM-18).
- **Write order** (both operations lock the account row first, so they cannot deadlock each other):
  `update_profile` = account (lock) -> account (direct fields) -> audit -> per held field:
  PendingProfileChange (retire) -> EmailOtp (consume) -> PendingProfileChange (insert) -> EmailLog (insert)
  -> audit.
  `confirm_change` = account (lock) -> PendingProfileChange (lock) -> EmailOtp (consume) -> account (value) ->
  PendingProfileChange (confirm or retire) -> audit -> for an email change: EmailLog (cancel), reset token,
  EmailOtp, PendingProfileChange (retire). The email worker takes the account row first, too (SKIP LOCKED).
- **DR-4:** no rate-limiter (store) call runs while the account row is locked. `update_profile` reserves one
  OTP-request unit (`profile:<id>`) per held field **before** its transaction; a unit is settled (counted)
  exactly where it was consumed before (P-8: after the same-value refusal, before the uniqueness check) and
  every unit not settled is refunded in the `finally`, so a wrong password, a same-value refusal or an error
  spends none. An over-limit request is refused 429 before anything is written.
- No advisory lock: a profile change never alters active-Admin membership, and only participants edit here.
"""

from __future__ import annotations

import uuid

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.service import cancel_pending_credential_emails, queue_email
from apps.notifications.templates import Template

from .. import credentials, hooks, purge_hooks, throttles
from ..credentials import PROFILE_FIELD_OF_PURPOSE, CredentialError
from ..email_domain import college_email_required, is_college_email
from ..integrity import violated_fields
from ..models import (
    Account,
    AccountState,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    PasswordResetToken,
    PendingProfileChange,
    ProfileField,
    SecurityState,
)
from ..passwords import participant_of
from ..serializers import PROFILE_HELD_FIELDS
from .signup import taken_error

WRONG_CURRENT = "That isn't your current password."
NOTHING_TO_CHANGE = "Change at least one detail."
SAME_VALUE = {
    "email": "That is already your email address.",
    "sap": "That is already your SAP ID.",
}
# Account columns of the direct fields (the §16 names stay internal, C-24).
DIRECT_COLUMNS = {"name": "full_name", "phone": "mobile", "program": "programme", "year": "year_of_study"}
PURPOSE_OF_FIELD = {field: purpose for purpose, field in PROFILE_FIELD_OF_PURPOSE.items()}
API_FIELD = {ProfileField.EMAIL: "email", ProfileField.SAP: "sap"}


def _invalid(message: str) -> CredentialError:
    return CredentialError(ErrorCode.OTP_INVALID, message, field="otp")


def _refuse_state(account: Account, *, held: bool) -> None:
    """Re-check, under the account lock, what the gate checked on the unlocked row. Email and SAP changes need
    an `ACTIVE` account (P-2 interim): the other states get the refusal the gate gives them elsewhere.

    FR-TEAM-11, owner ruling 2026-12-09 (SD-101): an account `PENDING_APPROVAL` (an external applicant under
    Admin review) may change **nothing**, direct fields included, so an approval covers exactly what the Admin
    saw. It is refused `APPROVAL_PENDING` here, before any write, audit record or OTP-request unit (the units
    reserved by `update_profile` are refunded). `PENDING_OTP` and `REJECTED` keep the P-2 interim rule."""
    from ..middleware import ACCOUNT_STATE_REFUSALS  # lazy: the middleware imports the session machinery

    if account.security_state != SecurityState.NONE:
        raise ApiError(ErrorCode.PASSWORD_CHANGE_REQUIRED, "Change your password to continue.", status=403)
    if account.state == AccountState.SUSPENDED:
        raise ApiError(ErrorCode.ACCOUNT_NOT_ACTIVE, "This account is not active.", status=403)
    if account.state == AccountState.PENDING_APPROVAL:  # FR-TEAM-11 freeze, held or direct
        code, message = ACCOUNT_STATE_REFUSALS[account.state]
        raise ApiError(code, message, status=403)
    if held and account.state != AccountState.ACTIVE:
        code, message = ACCOUNT_STATE_REFUSALS[account.state]
        raise ApiError(code, message, status=403)


# --- Responses ---------------------------------------------------------------------------------------------


def pending_changes(account: Account) -> list[dict]:
    """The account's live pending changes, for the `pending` list of every profile response (P-10).

    A change is listed while it can still be confirmed:
    - its OTP is live and unexpired: `expires_at` is that OTP's expiry;
    - no OTP is live yet but its email is still queued (`PENDING`): `expires_at` is `null`, because the code
      is minted when the worker sends the email (TB-47), so no expiry is known and none is guessed.
    Otherwise it is inert (P-6) and hidden: the OTP expired, was consumed (suspension, SD-80), or its email
    failed, was cancelled or was refused as not current."""
    now = timezone.now()
    entries = []
    rows = PendingProfileChange.objects.filter(account_id=account.pk, consumed_at__isnull=True)
    for row in rows.order_by("created_at", "pk"):
        purpose = PURPOSE_OF_FIELD[row.field]
        otp = EmailOtp.objects.filter(
            account_id=account.pk, purpose=purpose, consumed_at__isnull=True
        ).first()
        if otp is not None and otp.expires_at <= now:
            continue
        if (
            otp is None
            and not EmailLog.objects.filter(
                account_id=account.pk,
                template=Template.PROFILE_OTP,
                purpose=purpose,
                state=EmailState.PENDING,
            ).exists()
        ):
            continue
        entries.append(
            {
                "field": API_FIELD[row.field],
                "purpose": str(purpose),
                "value": row.new_value,
                "expires_at": otp.expires_at.isoformat() if otp is not None else None,
            }
        )
    return entries


# --- PATCH /api/auth/profile -------------------------------------------------------------------------------


def update_profile(account: Account, data: dict, *, source_address: str | None) -> Account:
    """Apply the direct fields and start the held changes in one transaction (all or nothing)."""
    held = [name for name in PROFILE_HELD_FIELDS if name in data]
    key, where = f"account:{account.pk}", source_address or "unknown"
    reservations = throttles.Reservations()  # AUD-04: reserved before the password check, kept only if wrong
    otp_units = (
        throttles.Reservations()
    )  # DR-4: one OTP-request unit per held field, reserved before the lock
    unit_of: dict[str, throttles.Reservation] = {}
    try:
        if held:
            reservations.reserve(
                throttles.AttemptLimiter(throttles.PASSWORD_CHANGE_FAILURES_PER_ACCOUNT), key
            )
            reservations.reserve(throttles.AttemptLimiter(throttles.CREDENTIAL_FAILURES_PER_ADDRESS), where)
            for (
                name
            ) in held:  # P-8: a key of its own, never the password-reset allowance (security review L1)
                unit_of[name] = otp_units.reserve(
                    throttles.AttemptLimiter(throttles.OTP_REQUESTS_PER_ACCOUNT), f"profile:{account.pk}"
                )
        correlation_id = audit.new_correlation_id()
        wrong_current = False
        with transaction.atomic():
            locked = Account.objects.select_for_update().get(pk=account.pk)
            purge_hooks.refuse_if_purged(locked)  # 4.15b PG-25
            _refuse_state(locked, held=bool(held))
            if held and not locked.check_password(data["current"]):  # P-4; nothing has been written yet
                wrong_current = True
                reservations.keep()  # SR-4: counted per account and address whatever happens next
            else:
                fields = _apply_direct(locked, data)
                if fields:
                    audit.record(  # P-7: the field names only, never a before or after value (NFR-PRIV-3)
                        AuditAction.PROFILE_CHANGED,
                        actor=locked,
                        correlation_id=correlation_id,
                        participant=participant_of(locked),
                        target=("account", str(locked.pk)),
                        source_address=source_address,
                        metadata={"fields": fields},
                    )
                    eligibility_fields = [f for f in fields if f in ("year", "campus", "program")]
                    if eligibility_fields:
                        hooks.run_profile_changed(
                            account=locked,
                            changed_fields=eligibility_fields,
                            correlation_id=correlation_id,
                            source_address=source_address,
                        )
                for name in held:
                    _request_change(locked, name, data[name], correlation_id, source_address, unit_of[name])
                if not fields and not held:
                    raise ApiError(ErrorCode.VALIDATION_FAILED, NOTHING_TO_CHANGE, status=400)
    finally:
        reservations.refund()  # everything else: success, other refusals, errors
        otp_units.refund()  # every OTP-request unit not settled by `_request_change`
    if wrong_current:  # audited outside the lock's transaction, so the record always commits
        audit.record(
            AuditAction.LOGIN_FAILED,
            actor=account,
            correlation_id=correlation_id,
            participant=participant_of(account),
            target=("account", str(account.pk)),
            source_address=source_address,
            metadata={"outcome": "wrong_current_password", "context": "profile_change"},
        )
        raise ApiError(
            ErrorCode.INVALID_CREDENTIALS, WRONG_CURRENT, status=401, errors={"current": WRONG_CURRENT}
        )
    return locked


def _apply_direct(locked: Account, data: dict) -> list[str]:
    """Write the direct fields whose value changes; return their names, never their values (P-7: personal
    values do not go into the immutable audit log, NFR-PRIV-3). A field sent with its current value is not a
    change."""
    fields, columns = [], []
    for name, column in DIRECT_COLUMNS.items():
        if name in data and getattr(locked, column) != data[name]:
            fields.append(name)
            setattr(locked, column, data[name])
            columns.append(column)
    if (
        "campus" in data
    ):  # a listed campus, or none with a typed name (OD-14): one field, "campus", when audited
        new_campus, new_other = data["campus"], data.get("campus_other", "")
        if (new_campus.pk if new_campus else None, new_other) != (locked.campus_id, locked.campus_other):
            fields.append("campus")
            locked.campus, locked.campus_other = new_campus, new_other
            columns.extend(["campus", "campus_other"])
    if columns:
        locked.save(update_fields=[*columns, "updated_at"])
    return fields


def _request_change(
    locked: Account,
    name: str,
    value: str,
    correlation_id: uuid.UUID,
    source_address: str | None,
    unit: throttles.Reservation,
) -> None:
    """Hold `value` as the account's pending `name` change and queue its OTP (OD-28). `unit` is the
    OTP-request unit reserved before the transaction (DR-4); it is settled here, where it is counted (P-8)."""
    field = ProfileField.EMAIL if name == "email" else ProfileField.SAP
    purpose = PURPOSE_OF_FIELD[field]
    current = locked.email.casefold() if field == ProfileField.EMAIL else locked.sap_id
    if value.casefold() == (current or "").casefold():  # P-8: a value equal to the current one is refused
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The request is invalid.",
            status=400,
            errors={name: SAME_VALUE[name]},
        )
    # D1: an NMIMS participant changes only to a college address. Judged before the uniqueness check, so
    # the refusal says nothing about other accounts.
    is_nmims = locked.participant_type == ParticipantType.NMIMS
    if field == ProfileField.EMAIL and is_nmims and not is_college_email(value):
        message = college_email_required()
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, "The request is invalid.", status=400, errors={name: message}
        )
    # P-8: the request is counted before the uniqueness check, so probing taken values spends the allowance.
    # A key of its own: these requests must not spend the password-reset allowance (security review L1).
    unit.settle()  # no store call under the row lock (DR-4): the unit was reserved before the transaction
    if _is_taken(locked, field, value):
        raise taken_error({name})
    now = timezone.now()
    superseded = list(
        PendingProfileChange.objects.filter(
            account_id=locked.pk, field=field, consumed_at__isnull=True
        ).values_list("pk", flat=True)
    )
    PendingProfileChange.objects.filter(pk__in=superseded).update(consumed_at=now)  # retired, not applied
    EmailOtp.objects.filter(account_id=locked.pk, purpose=purpose, consumed_at__isnull=True).update(
        consumed_at=now  # a code sent for an earlier value must not confirm this one
    )
    pending = PendingProfileChange.objects.create(account=locked, field=field, new_value=value)
    queue_email(
        Template.PROFILE_OTP,
        account=locked,
        trigger=f"profile.{name}_change",
        purpose=purpose,
        recipient=value if field == ProfileField.EMAIL else locked.email,
        correlation_id=correlation_id,
    )
    audit.record(  # never the code and never the pending value (FR-RBAC-14m)
        AuditAction.OTP_ISSUED,
        actor=locked,
        correlation_id=correlation_id,
        participant=participant_of(locked),
        target=("account", str(locked.pk)),
        source_address=source_address,
        metadata={
            "purpose": str(purpose),
            "profile_field": name,
            "pending_change_id": pending.pk,
            "superseded_pending_change_ids": superseded,
        },
    )


def _is_taken(locked: Account, field: str, value: str) -> bool:
    others = Account.objects.exclude(pk=locked.pk)
    if field == ProfileField.EMAIL:
        return others.filter(email__iexact=value).exists()
    return others.filter(sap_id=value).exists()


# --- POST /api/auth/otp/verify (EMAIL_CHANGE, SAP_CHANGE) ---------------------------------------------


def confirm_change(account: Account, purpose: str, code: str, *, source_address: str | None) -> Account:
    """Verify a profile OTP for the signed-in account and apply the pending change."""
    purpose = OtpPurpose(purpose)
    field = PROFILE_FIELD_OF_PURPOSE[purpose]
    # Outside any transaction: a wrong code is counted and locked whatever follows (SD-62, NFR-SEC-9). With no
    # pending change there is normally no live code either, so that refusal is this same OTP_INVALID.
    otp = credentials.check_otp(
        account, account.email, purpose, code, source_address=source_address, consume=False
    )
    correlation_id = audit.new_correlation_id()
    taken_fields: set[str] = set()
    with transaction.atomic():
        locked = Account.objects.select_for_update().get(pk=account.pk)
        purge_hooks.refuse_if_purged(locked)  # 4.15b PG-25
        pending = (
            PendingProfileChange.objects.select_for_update()
            .filter(account_id=locked.pk, field=field, consumed_at__isnull=True)
            .first()
        )
        if (
            pending is None
            or locked.state != AccountState.ACTIVE
            or locked.security_state != SecurityState.NONE
        ):
            raise _invalid("The code is incorrect.")  # the same answer whether or not a change is pending
        now = timezone.now()
        consumed = EmailOtp.objects.filter(pk=otp.pk, consumed_at__isnull=True, expires_at__gt=now).update(
            consumed_at=now
        )
        if consumed != 1 or not otp.created_at > pending.created_at:
            raise _invalid(
                "The code is incorrect."
            )  # consumed or expired meanwhile, or issued for an older request
        name = API_FIELD[field]
        old_email = locked.email  # OD-42: the address the notice goes to, captured before the change
        if _is_taken(locked, field, pending.new_value):
            taken_fields = {name}
        else:
            try:
                with transaction.atomic():  # savepoint: a lost race leaves the outer transaction usable
                    if field == ProfileField.EMAIL:
                        locked.email = pending.new_value
                        locked.save(update_fields=["email", "updated_at"])
                    else:
                        locked.sap_id = pending.new_value
                        locked.save(update_fields=["sap_id", "updated_at"])
            except IntegrityError as exc:
                taken_fields = violated_fields(exc)
                if not taken_fields:
                    raise  # an unrelated database fault is not reported as a taken value (SD-87)
                locked.refresh_from_db()
        common = {
            "actor": locked,
            "correlation_id": correlation_id,
            "participant": participant_of(locked),
            "target": ("account", str(locked.pk)),
            "source_address": source_address,
        }
        if taken_fields:  # the value was taken meanwhile: the change is retired, the code stays spent
            PendingProfileChange.objects.filter(pk=pending.pk).update(consumed_at=now)  # retired, not applied
            audit.record(
                AuditAction.OTP_VERIFIED,
                metadata={"purpose": str(purpose), "outcome": "value_taken", "pending_change_id": pending.pk},
                **common,
            )
        else:
            PendingProfileChange.objects.filter(pk=pending.pk).update(consumed_at=now)
            details = {"pending_change_id": pending.pk}
            if field == ProfileField.EMAIL:
                retired = _retire_what_names_the_old_address(locked, now)
                # OD-42 (ED-02): a plain notice to the OLD address, queued after the retire step so that step
                # cannot cancel it (it is no credential template); no address in it, no audit change (SD-88).
                queue_email(
                    Template.EMAIL_CHANGED,
                    account=locked,
                    recipient=old_email,
                    trigger="profile.email_changed",
                    correlation_id=correlation_id,
                )
                if retired:  # P-5: the SAP ID change(s) retired because their code went to the old address
                    details["retired_pending_change_ids"] = retired
            audit.record(AuditAction.OTP_VERIFIED, metadata={"purpose": str(purpose), **details}, **common)
            audit.record(
                AuditAction.PROFILE_CHANGED,
                metadata={"fields": [name], **details},  # P-7: the field name only, no value
                **common,
            )
            if field == ProfileField.SAP:
                # 4.6c1 TM-17, B-4 (ED-07): a team slot holding the new SAP ID is bound in this transaction.
                hooks.run_sap_acquired(account=locked, correlation_id=correlation_id, cause=hooks.SAP_CHANGE)
    if taken_fields:
        raise taken_error(taken_fields)
    return locked


def _retire_what_names_the_old_address(locked: Account, now) -> list[int]:
    """P-5, under the account lock, in the confirmation transaction: nothing queued for, or issued to, the old
    address may complete after the address changed (SD-81 helper for the queued emails). Returns the ids
    of the pending changes it retired, for the audit record."""
    cancel_pending_credential_emails(locked)  # includes a SAP_CHANGE email still waiting for the old address
    PasswordResetToken.objects.filter(account_id=locked.pk, consumed_at__isnull=True).update(consumed_at=now)
    EmailOtp.objects.filter(
        account_id=locked.pk,
        purpose__in=[OtpPurpose.PASSWORD_RESET, OtpPurpose.SAP_CHANGE],
        consumed_at__isnull=True,
    ).update(consumed_at=now)
    # A SAP ID change confirms with a code sent to the address that has just been replaced.
    retired = list(
        PendingProfileChange.objects.filter(
            account_id=locked.pk, field=ProfileField.SAP, consumed_at__isnull=True
        ).values_list("pk", flat=True)
    )
    PendingProfileChange.objects.filter(pk__in=retired).update(consumed_at=now)
    return retired
