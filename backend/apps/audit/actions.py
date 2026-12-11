"""The audit action catalogue (FR-AUD-1; FR-AUD-2 "Action: enumerated action code").

Codes are ``<module>.<verb>``. The module prefix is stored separately for FR-AUD-4 filtering. Phase 2 covers
the identity, access, configuration and audit categories; later phases add their own modules' codes here.
"""

from __future__ import annotations

from enum import StrEnum


class AuditAction(StrEnum):
    # Identity (FR-AUD-1 "Identity"; FR-RBAC-14m; FR-TEAM-14; FR-TEAM-15m)
    SIGNUP = "identity.signup"
    OTP_ISSUED = "identity.otp_issued"
    OTP_VERIFIED = "identity.otp_verified"
    OTP_FAILED = "identity.otp_failed"
    APPROVAL_REQUESTED = "identity.approval_requested"
    APPROVED = "identity.approved"
    REJECTED = "identity.rejected"
    LOGIN = "identity.login"
    LOGIN_FAILED = "identity.login_failed"
    LOGOUT = "identity.logout"
    RESET_REQUESTED = "identity.reset_requested"
    RESET_VERIFY_ATTEMPT = "identity.reset_verify_attempt"
    PASSWORD_CHANGED = "identity.password_changed"  # noqa: S105  (an action code, not a credential)
    SETUP_LINK_ISSUED = "identity.setup_link_issued"
    SETUP_LINK_CONSUMED = "identity.setup_link_consumed"
    TEMPORARY_PASSWORD_ISSUED = "identity.temporary_password_issued"  # noqa: S105  (an action code)
    SECURITY_STATE_SET = "identity.security_state_set"
    SECURITY_STATE_CLEARED = "identity.security_state_cleared"
    FORCED_RESET = "identity.forced_reset"
    PROFILE_CHANGED = "identity.profile_changed"
    ACCOUNT_CREATED = "identity.account_created"
    ACCOUNT_SUSPENDED = "identity.account_suspended"
    ACCOUNT_REINSTATED = "identity.account_reinstated"
    # 4.15a retention (NFR-PRIV-3, SD-90, SD-92): written by the scheduled jobs, actor SYSTEM, no reason
    PENDING_CHANGES_DELETED = "identity.pending_changes_deleted"
    ID_DOCUMENTS_DELETED = "identity.id_documents_deleted"

    # Access (FR-AUD-1 "Access")
    ROLE_ASSIGNED = "access.role_assigned"
    PERMISSION_GRANTED = "access.permission_granted"
    PERMISSION_REVOKED = "access.permission_revoked"
    PERMISSION_EXPIRED = "access.permission_expired"
    EVENT_ASSIGNED = "access.event_assigned"  # 4.3 (E-20): a staff assignment to an event
    EVENT_UNASSIGNED = "access.event_unassigned"

    # Configuration (FR-AUD-1 "Configuration"; FR-CFG-13)
    CONFIG_CHANGED = "config.changed"
    EXHIBIT_CHANGED = "config.exhibit_changed"  # 4.3 (E-20)
    EVENT_CHANGED = "config.event_changed"
    EVENT_STATE_CHANGED = "config.event_state_changed"
    EMAIL_TEMPLATE_CHANGED = "config.email_template_changed"  # 4.7a (ET-12): an Admin edit or reset

    # Content (FR-AUD-1 "Content": sponsor change, speaker change, FAQ change); 4.2a CS-20. None needs a
    # reason: the reason is optional, and required on a delete by the service (OQ-2 replaced by CS-25).
    SPONSOR_TIER_CHANGED = "content.sponsor_tier_changed"
    SPONSOR_CHANGED = "content.sponsor_changed"
    SPEAKER_CHANGED = "content.speaker_changed"
    FAQ_CHANGED = "content.faq_changed"

    # Coins (FR-AUD-1 "Coins: every ledger entry"; 4.4a LG-20): one row per new entry, never on a replay.
    # The reason is the entry's own, required by type in the engine, not through REASON_REQUIRED.
    COINS_ENTRY_WRITTEN = "coins.entry_written"
    # 4.4b (AJ-17; FR-RBAC-4, FR-LDG-16): a manual adjustment or a reversal is requested, approved,
    # rejected or cancelled. Every request is audited, including one applied at once. Reasons are required
    # where the request or the decision states one (REASON_REQUIRED below).
    COINS_ADJUSTMENT_REQUESTED = "coins.adjustment_requested"
    COINS_ADJUSTMENT_APPROVED = "coins.adjustment_approved"
    COINS_ADJUSTMENT_REJECTED = "coins.adjustment_rejected"
    COINS_ADJUSTMENT_CANCELLED = "coins.adjustment_cancelled"
    COINS_REVERSAL_REQUESTED = "coins.reversal_requested"
    COINS_REVERSAL_APPROVED = "coins.reversal_approved"
    COINS_REVERSAL_REJECTED = "coins.reversal_rejected"
    COINS_REVERSAL_CANCELLED = "coins.reversal_cancelled"

    # Accommodation (FR-AUD-1 "Accommodation"; 4.13a plan section 10). Metadata is refs and counts only: never a
    # person's gender, identity, name, email, mobile, college or stay dates (SD-88, FR-ACM-9).
    ACCOMMODATION_SUBMITTED = "accommodation.submitted"
    ACCOMMODATION_SUBMISSION_REFUSED = "accommodation.submission_refused"
    ACCOMMODATION_GENDER_RECORDED = "accommodation.gender_recorded"
    ACCOMMODATION_GENDER_CORRECTED = "accommodation.gender_corrected"
    ACCOMMODATION_PAYMENT_STARTED = "accommodation.payment_started"
    ACCOMMODATION_PAYMENT_RETURNED = "accommodation.payment_returned"
    ACCOMMODATION_PAID = "accommodation.paid"
    ACCOMMODATION_CONFIRMED = "accommodation.confirmed"
    ACCOMMODATION_REJECTED = "accommodation.rejected"
    ACCOMMODATION_EXPIRED = "accommodation.expired"
    ACCOMMODATION_SETTINGS_CHANGED = "accommodation.settings_changed"
    ACCOMMODATION_GENDER_OPTION_CREATED = "accommodation.gender_option_created"
    ACCOMMODATION_GENDER_OPTION_CHANGED = "accommodation.gender_option_changed"

    # The audit log itself (TB-33 export; TB-49 corrections by compensating entries, §2.2.1)
    EXPORTED = "audit.exported"
    CORRECTION = "audit.correction"


# Actions whose record must carry a reason (FR-AUD-2 "Reason: mandatory where the action requires one").
REASON_REQUIRED: frozenset[AuditAction] = frozenset(
    {
        AuditAction.APPROVED,  # I-12: approve and reject both need a reason
        AuditAction.REJECTED,
        AuditAction.FORCED_RESET,
        AuditAction.ACCOUNT_SUSPENDED,
        AuditAction.ACCOUNT_REINSTATED,  # OD-29
        AuditAction.ROLE_ASSIGNED,
        AuditAction.CONFIG_CHANGED,
        AuditAction.EVENT_STATE_CHANGED,  # 4.3, SD-106 (6): every lifecycle transition needs a reason
        AuditAction.EMAIL_TEMPLATE_CHANGED,  # 4.7a, ET-12: every template edit or reset needs a reason
        AuditAction.CORRECTION,
        # 4.13a: a settings change, a rejection and an Admin's gender correction each state a reason.
        AuditAction.ACCOMMODATION_SETTINGS_CHANGED,
        AuditAction.ACCOMMODATION_REJECTED,
        AuditAction.ACCOMMODATION_GENDER_CORRECTED,
        # 4.4b (AJ-17): the requester's reason, and the reason of a rejection or a cancellation. An approval
        # note is optional.
        AuditAction.COINS_ADJUSTMENT_REQUESTED,
        AuditAction.COINS_ADJUSTMENT_REJECTED,
        AuditAction.COINS_ADJUSTMENT_CANCELLED,
        AuditAction.COINS_REVERSAL_REQUESTED,
        AuditAction.COINS_REVERSAL_REJECTED,
        AuditAction.COINS_REVERSAL_CANCELLED,
    }
)
