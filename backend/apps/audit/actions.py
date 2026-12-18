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
    ACCOUNT_RECOVERED = "identity.account_recovered"  # ED-C4: an Admin restored a taken-over account
    # 4.15a retention (NFR-PRIV-3, SD-90, SD-92): written by the scheduled jobs, actor SYSTEM, no reason
    PENDING_CHANGES_DELETED = "identity.pending_changes_deleted"
    ID_DOCUMENTS_DELETED = "identity.id_documents_deleted"
    SIGNUP_EXPIRED = "identity.signup_expired"  # N-5: a never-verified signup was pseudonymised; SYSTEM
    # Audit finding 8 (2026-12-11): an Admin opened an applicant's ID document; ids only, no reason.
    ID_DOCUMENT_VIEWED = "identity.id_document_viewed"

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
    # 4.6d1 (ED-10, RL-17): an Admin cancels an event (the terminal marker; metadata is refs and counts only).
    EVENT_CANCELLED = "config.event_cancelled"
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
    # 4.11b (FR-TOP-20b, ED-C6): an Admin cohort is created, an expiry run starts (a cohort apply with
    # its reason
    # and dry run, or the scheduled global sweep) and ends. Metadata is refs, criteria, counts and totals.
    COINS_EXPIRY_COHORT_CREATED = "coins.expiry_cohort_created"
    COINS_EXPIRY_RUN_STARTED = "coins.expiry_run_started"
    COINS_EXPIRY_RUN_COMPLETED = "coins.expiry_run_completed"

    # Registration (FR-AUD-1 "Registration: Creation"; 4.6a1 CK-21, SD-88): an order, its registrations
    # and the
    # lapse of an unpaid hold. The expiry rows are SYSTEM's and carry the fixed reason below.
    REGISTRATION_ORDER_CREATED = "registration.order_created"
    REGISTRATION_CREATED = "registration.created"
    REGISTRATION_ORDER_EXPIRED = "registration.order_expired"
    REGISTRATION_VOIDED = "registration.voided"
    # Teams and invitations (FR-AUD-1 "Registration: invitation, acceptance, rejection, roster change"; 4.6c1
    # TM-22). Refs and counts only: never a SAP ID, a Unique User ID, a name or the team's free-text name.
    REGISTRATION_TEAM_CREATED = "registration.team_created"
    REGISTRATION_TEAM_MEMBER_INVITED = "registration.team_member_invited"
    REGISTRATION_INVITATION_BOUND = "registration.invitation_bound"
    REGISTRATION_INVITATION_ACCEPTED = "registration.invitation_accepted"
    REGISTRATION_INVITATION_DECLINED = "registration.invitation_declined"
    REGISTRATION_TEAM_MEMBER_REMOVED = "registration.team_member_removed"
    REGISTRATION_TEAM_ENDED = "registration.team_ended"
    REGISTRATION_TEAM_CONFIRMED = "registration.team_confirmed"
    REGISTRATION_TEAM_DEMOTED = "registration.team_demoted"  # ED-C19 (c): a confirmed team below its minimum
    # 4.6d1 (RL-17; FR-AUD-1 "Registration ... cancellation"): an Admin's cancellation of one registration, by
    # a direct cancel or by the event-cancellation cascade; and the cascade's end.
    REGISTRATION_CANCELLED = "registration.cancelled"
    EVENT_CANCELLATION_COMPLETED = "config.event_cancellation_completed"
    # 4.6d2 (RL-17; FR-AUD-1 "Registration: roster change, lock, ... cancellation"): lock pass and Admin team
    # interventions.
    REGISTRATION_TEAM_LOCKED = "registration.team_locked"
    REGISTRATION_TEAM_CANCELLED = "registration.team_cancelled"
    REGISTRATION_TEAM_LEADER_TRANSFERRED = "registration.team_leader_transferred"
    # 4.6c2 (FR-TEAM-51): a profile change fails eligibility on a CONFIRMED registration; flagged for Admin
    # review and resolved with a reason. Refs and field names only (SD-88).
    REGISTRATION_REVIEW_FLAGGED = "registration.review_flagged"
    REGISTRATION_REVIEW_FLAG_RESOLVED = "registration.review_flag_resolved"
    # 4.6b1 CF-19: payment confirmation. Never a name, e-mail, SAP ID, QR token or payload.
    REGISTRATION_ORDER_PAID = "registration.order_paid"
    REGISTRATION_CONFIRMED = "registration.confirmed"
    REGISTRATION_CONFIRMATION_HELD = "registration.confirmation_held"
    REGISTRATION_ORDER_FAILED = "registration.order_failed"
    # 4.6e CI-8, section 8: a check-in. Never the payload, the token, the typed key or a name.
    ATTENDANCE_CHECKED_IN = "attendance.checked_in"
    ATTENDANCE_MANUAL_CHECKIN = "attendance.manual_checkin"
    # 4.6f RF-5, RF-7, RF-11, section 8: results submission, finalisation (with its `WINNER_REWARD`
    # entries) and
    # its reversal. Public refs and counts only: never a name, e-mail or SAP ID.
    RESULTS_SUBMITTED = "results.submitted"
    RESULTS_FINALISED = "results.finalised"
    RESULTS_FINALISATION_REVERSED = "results.finalisation_reversed"
    # 4.14a1 (AN-7, AN-7a): a checkout refused for a blocking reason, written after the rollback. Event refs
    # and blocking codes only; de-duplicated and capped per participant by the limiter.
    REGISTRATION_CHECKOUT_BLOCKED = "registration.checkout_blocked"
    # Accommodation (FR-AUD-1 "Accommodation"; 4.13a plan section 10). Metadata is refs and counts only:
    # never a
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
    ACCOMMODATION_WELFARE_VIEWED = "accommodation.welfare_viewed"  # ED-33: ids only
    ACCOMMODATION_WELFARE_CORRECTED = "accommodation.welfare_corrected"
    ACCOMMODATION_WELFARE_PURGED = "accommodation.welfare_purged"
    ACCOMMODATION_WELFARE_DISCLOSED = "accommodation.welfare_disclosed"  # audit-only note of a disclosure
    ACCOMMODATION_GENDER_OPTION_CREATED = "accommodation.gender_option_created"
    ACCOMMODATION_GENDER_OPTION_CHANGED = "accommodation.gender_option_changed"
    # 4.13b (FR-ACM-23, FR-ANL-22): a warden export left the system. Ids, counts and the file's hash only.
    ACCOMMODATION_WARDEN_EXPORTED = "accommodation.warden_exported"
    ACCOMMODATION_EMERGENCY_SHEET_DOWNLOADED = "accommodation.emergency_sheet_downloaded"  # 4.13d: counts
    ACCOMMODATION_COMPLETED = "accommodation.completed"
    ACCOMMODATION_CASH_RECORDED = "accommodation.cash_recorded"  # 4.13e (ED-C51): a warden collection
    ACCOMMODATION_CASH_COLLECTED = "accommodation.cash_collected"
    ACCOMMODATION_CASH_CANCELLED = "accommodation.cash_cancelled"
    ACCOMMODATION_CASH_REFUNDED = "accommodation.cash_refunded"
    # Redemption, inventory and vendors (FR-AUD-1 "Redemption"; 4.12a RD-19). Metadata holds references only,
    # never the QR token, the redemption code, or a personal value (SD-88).
    REDEMPTION_QR_SCANNED = "redemption.qr_scanned"
    REDEMPTION_STARTED = "redemption.started"
    REDEMPTION_START_REFUSED = "redemption.start_refused"
    REDEMPTION_CONFIRMED = "redemption.confirmed"
    REDEMPTION_CANCELLED = "redemption.cancelled"
    REDEMPTION_EXPIRED = "redemption.expired"
    REDEMPTION_VENDOR_CREATED = "redemption.vendor_created"
    REDEMPTION_VENDOR_CHANGED = "redemption.vendor_changed"
    REDEMPTION_VENDOR_SUSPENDED = "redemption.vendor_suspended"
    REDEMPTION_VENDOR_REINSTATED = "redemption.vendor_reinstated"
    REDEMPTION_QR_ROTATED = "redemption.qr_rotated"
    REDEMPTION_ITEM_CREATED = "redemption.item_created"
    REDEMPTION_ITEM_CHANGED = "redemption.item_changed"
    REDEMPTION_ITEM_VENDORS_CHANGED = "redemption.item_vendors_changed"
    REDEMPTION_STOCK_ADJUSTED = "redemption.stock_adjusted"
    REDEMPTION_SETTLEMENT_EXPORTED = "redemption.settlement_exported"  # 4.12b1 (FR-RDM-28, FR-ANL-22)
    REDEMPTION_INVENTORY_EXPORTED = "redemption.inventory_exported"
    REDEMPTION_OPERATOR_ASSIGNED = "redemption.operator_assigned"  # 4.12b2 (ED-C16, O-2)
    REDEMPTION_OPERATOR_ENDED = "redemption.operator_ended"
    # Hostel accommodation requests
    ACCOMMODATION_REQUESTED = "accommodation.requested"
    ACCOMMODATION_UPDATED = "accommodation.updated"
    ACCOMMODATION_WITHDRAWN = "accommodation.withdrawn"
    ACCOMMODATION_DECIDED = "accommodation.decided"
    # Payments (FR-AUD-1 "Payment"; 4.5 PY-19, SD-88): ids, states and counts only, never a name, an email, a
    # card or UPI value, a raw payload or a signature. `payments.webhook_rejected` is written by the system
    # for an
    # anonymous gateway caller (actor SYSTEM, source address recorded).
    PAYMENT_INITIATED = "payments.initiated"
    PAYMENT_STATE_CHANGED = "payments.state_changed"
    PAYMENT_WEBHOOK_RECEIVED = "payments.webhook_received"
    PAYMENT_WEBHOOK_REJECTED = "payments.webhook_rejected"
    PAYMENT_RECEIPT_DECIDED = "payments.receipt_decided"  # a receipt that did not move a payment (late, ...)
    PAYMENT_RECONCILIATION_RUN = "payments.reconciliation_run"
    PAYMENT_RECONCILIATION_APPLIED = "payments.reconciliation_applied"  # an Admin applied a missed capture
    # Predictions (FR-AUD-1 "Predictions"; 4.10 PR-22). Reasons: an Admin close, a void and an edit outside
    # DRAFT need one (the service enforces those; the close by SYSTEM and a DRAFT edit have none).
    PREDICTIONS_MARKET_CREATED = "predictions.market_created"
    PREDICTIONS_MARKET_UPDATED = "predictions.market_updated"
    PREDICTIONS_MARKET_OPENED = "predictions.market_opened"
    PREDICTIONS_MARKET_CLOSED = "predictions.market_closed"
    PREDICTIONS_STAKE_PLACED = "predictions.stake_placed"
    PREDICTIONS_MARKET_SETTLED = "predictions.market_settled"
    PREDICTIONS_MARKET_VOIDED = "predictions.market_voided"
    PREDICTIONS_RESOLUTION_APPLIED = "predictions.resolution_applied"

    # Top-ups (FR-AUD-1 "Top-up"; 4.11a TU-23, SD-88): references, states and counts only, never a name, an
    # email, a mobile number, a SAP ID or a campus. None needs a reason.
    TOPUPS_INITIATED = "topups.initiated"
    TOPUPS_CREDITED = "topups.credited"
    TOPUPS_CLOSED = "topups.closed"
    # Announcements (FR-AUD-1 "Content: announcement publication"; 4.7b1 plan section 10). Metadata is ids,
    # enums and counts only: never a title, a body or an address (SD-88).
    ANNOUNCEMENT_CREATED = "content.announcement_created"
    ANNOUNCEMENT_PUBLISHED = "content.announcement_published"
    ANNOUNCEMENT_CHANGED = "content.announcement_changed"
    ANNOUNCEMENT_UNPUBLISHED = "content.announcement_unpublished"  # a reason is required
    ANNOUNCEMENT_EMAIL_STARTED = "content.announcement_email_started"
    ANNOUNCEMENT_EMAIL_QUEUED = "content.announcement_email_queued"
    ANNOUNCEMENT_EMAIL_CANCELLED = "content.announcement_email_cancelled"
    NOTIFICATION_PREFERENCE_CHANGED = "notifications.preference_changed"  # a participant's own (AN-15)

    # SideQuest lab operations (FR-AUD-1 "SideQuest"; 4.8a plan A.4, SD-88, FR-RBAC-10). Metadata is refs,
    # ids,
    # enums and counts only: never a name, a SAP ID, a Unique User ID or a handle. `lookup` and
    # `checkin_refused` carry the refusal code and the key TYPE, never its value.
    SIDEQUEST_SETTINGS_CHANGED = "sidequest.settings_changed"
    SIDEQUEST_ACTIVITY_SAVED = "sidequest.activity_saved"
    SIDEQUEST_TIER_SAVED = "sidequest.tier_saved"
    SIDEQUEST_TERMINAL_SAVED = "sidequest.terminal_saved"
    SIDEQUEST_WINDOW_SET = "sidequest.window_set"
    SIDEQUEST_LIMIT_PROPOSED = "sidequest.limit_proposed"
    SIDEQUEST_LIMIT_DECIDED = "sidequest.limit_decided"  # a reason is required
    SIDEQUEST_OVERRIDE_REQUESTED = "sidequest.override_requested"  # a reason is required (FR-SQ-10)
    SIDEQUEST_OVERRIDE_DECIDED = "sidequest.override_decided"  # a reason is required
    SIDEQUEST_HANDLE_SET = "sidequest.handle_set"
    SIDEQUEST_SESSION_OPENED = "sidequest.session_opened"
    SIDEQUEST_SESSION_CLOSED = "sidequest.session_closed"
    SIDEQUEST_LOOKUP = "sidequest.lookup"
    SIDEQUEST_CHECKIN = "sidequest.checkin"
    SIDEQUEST_CHECKIN_REFUSED = "sidequest.checkin_refused"  # a refused check-in or start (metadata `stage`)
    SIDEQUEST_ATTEMPT_STARTED = "sidequest.attempt_started"
    SIDEQUEST_ATTEMPT_FINISHED = "sidequest.attempt_finished"
    SIDEQUEST_ATTEMPT_RETROSPECTIVE = "sidequest.attempt_retrospective"  # a reason is required (FR-SYS-11)
    # Reconciliation, close-out and exports (FR-AUD-1 "Payment", FR-ANL-20, FR-ANL-22; 4.14b1 B.5.9). Metadata
    # is refs, codes and counts only (SD-88): never a name, an email or a value from an exported file. A
    # run's own audit row is `payments.reconciliation_run` (4.5's code, now with an Admin actor).
    RECONCILIATION_RUN_REQUESTED = "reconciliation.run_requested"
    RECONCILIATION_ACKNOWLEDGED = "reconciliation.acknowledged"  # a reason is required
    RECONCILIATION_CLOSEOUT_PREVIEWED = "reconciliation.closeout_previewed"
    RECONCILIATION_CLOSED = "reconciliation.closed"  # a reason is required
    RECONCILIATION_REOPENED = "reconciliation.reopened"  # a reason is required
    RECONCILIATION_EXPORTED = "reconciliation.exported"
    # 4.15b personal-data export and purge (NFR-PRIV-3). Metadata is ids, counts and codes only.
    PRIVACY_PURGE_PREVIEWED = "privacy.purge_previewed"
    PRIVACY_EXPORT_CREATED = "privacy.export_created"  # a reason is required
    PRIVACY_EXPORT_DOWNLOADED = "privacy.export_downloaded"
    PRIVACY_EXPORT_DELETED = "privacy.export_deleted"
    PRIVACY_ATTESTATION_RECORDED = "privacy.attestation_recorded"  # a reason is required
    PRIVACY_INSTITUTIONAL_APPROVAL_RECORDED = "privacy.institutional_approval_recorded"  # a reason
    PRIVACY_PURGE_STARTED = "privacy.purge_started"
    PRIVACY_PURGE_BEGUN = "privacy.purge_begun"
    PRIVACY_PURGE_BATCH = "privacy.purge_batch"
    PRIVACY_PURGE_HALTED = "privacy.purge_halted"
    PRIVACY_PURGE_RESUMED = "privacy.purge_resumed"  # a reason is required
    PRIVACY_PURGE_CANCELLED = "privacy.purge_cancelled"  # a reason is required
    PRIVACY_PURGE_CLOSED = "privacy.purge_closed"  # a reason is required
    PRIVACY_ATTESTATION_REVOKED = "privacy.attestation_revoked"  # a reason is required
    PRIVACY_PURGE_PASSWORD_REFUSED = "privacy.purge_password_refused"  # noqa: S105
    PRIVACY_PURGE_COMPLETED = "privacy.purge_completed"
    # 4.14d (FR-ANL-23): the Coordinator's event export, prepared then downloaded. Counts only.
    EVENT_ROSTER_EXPORT_CREATED = "events.roster_export_created"
    EVENT_ROSTER_EXPORTED = "events.roster_exported"
    # 4.8b (plan B.4): result import. Refs and counts only, never a name or an identifier.
    SIDEQUEST_RESULTS_UPLOADED = "sidequest.results_uploaded"  # metadata `stage`: stored, then processed
    SIDEQUEST_RESULTS_FILE_REFUSED = "sidequest.results_file_refused"  # reason code, size and hash only
    SIDEQUEST_RESULT_APPLIED = "sidequest.result_applied"  # one per attempt a row changed
    SIDEQUEST_RESULT_ROW_BOUND = "sidequest.result_row_bound"  # a reason is required (FR-SQ-35d)
    SIDEQUEST_RESULTS_DOWNLOADED = "sidequest.results_downloaded"
    # 4.8c (plan C.4): flags, review decisions, evidence, rewards and reversals due (SD-88: refs/ids only).
    SIDEQUEST_FLAG_RAISED = "sidequest.flag_raised"  # a reason is required (FR-SQ-39)
    SIDEQUEST_POST_REWARD_FLAG_RAISED = "sidequest.post_reward_flag_raised"  # a reason is required (FR-SQ-47)
    SIDEQUEST_FLAG_RESOLVED = "sidequest.flag_resolved"  # a reason is required (SQB-19)
    SIDEQUEST_NOTE_ADDED = "sidequest.note_added"
    SIDEQUEST_EVIDENCE_ADDED = "sidequest.evidence_added"
    SIDEQUEST_EVIDENCE_VIEWED = "sidequest.evidence_viewed"
    SIDEQUEST_ATTEMPT_APPROVED = "sidequest.attempt_approved"
    SIDEQUEST_ATTEMPT_REJECTED = "sidequest.attempt_rejected"  # a reason is required
    SIDEQUEST_ATTEMPT_DISQUALIFIED = "sidequest.attempt_disqualified"  # a reason is required
    SIDEQUEST_ATTEMPT_ESCALATED = "sidequest.attempt_escalated"
    SIDEQUEST_ATTEMPT_FORCE_SETTLED = "sidequest.attempt_force_settled"  # a reason is required (FR-SQ-46)
    SIDEQUEST_REVERSAL_DUE_RAISED = "sidequest.reversal_due_raised"
    SIDEQUEST_REVERSAL_DUE_FILED = "sidequest.reversal_due_filed"
    SIDEQUEST_REVERSAL_DUE_WAIVED = "sidequest.reversal_due_waived"  # a reason is required
    SIDEQUEST_FLAG_REVERSAL_REQUESTED = "sidequest.flag_reversal_requested"  # a reason is required
    # 4.8d: leaderboards & day settlement
    SIDEQUEST_LEADERBOARD_CONFIGURED = "sidequest.leaderboard_configured"  # a reason is required
    SIDEQUEST_DAY_SETTLED = "sidequest.day_settled"
    SIDEQUEST_DAY_SETTLEMENT_REFUSED = "sidequest.day_settlement_refused"
    # 4.8e (plan §2.4): Mystery Quest configuration lifecycle & completions (never log answers!)
    MYSTERY_CONFIG_CREATED = "sidequest.mystery_config_created"
    MYSTERY_CONFIG_EDITED = "sidequest.mystery_config_edited"  # reason required once APPROVED/ACTIVE
    MYSTERY_CONFIG_SUBMITTED = "sidequest.mystery_config_submitted"
    MYSTERY_CONFIG_APPROVED = "sidequest.mystery_config_approved"
    MYSTERY_CONFIG_REJECTED = "sidequest.mystery_config_rejected"  # a reason is required
    MYSTERY_CONFIG_ACTIVATED = "sidequest.mystery_config_activated"
    MYSTERY_CONFIG_RETIRED = "sidequest.mystery_config_retired"
    MYSTERY_ANSWER_SUBMITTED = "sidequest.mystery_answer_submitted"
    MYSTERY_PHOTO_SUBMITTED = "sidequest.mystery_photo_submitted"
    MYSTERY_COMPLETION_VERIFIED = "sidequest.mystery_completion_verified"  # a reason is required
    # 4.9a challenge pools (FR-AUD-1 Challenges).
    CHALLENGE_POOL_CREATED = "challenges.pool_created"
    CHALLENGE_POOL_EDITED = "challenges.pool_edited"
    CHALLENGE_POOL_SUBMITTED = "challenges.pool_submitted"
    CHALLENGE_POOL_APPROVED = "challenges.pool_approved"
    CHALLENGE_POOL_REJECTED = "challenges.pool_rejected"  # a reason is required
    CHALLENGE_POOL_ACTIVATED = "challenges.pool_activated"
    CHALLENGE_POOL_RETIRED = "challenges.pool_retired"
    # 4.9b challenge assignments.
    CHALLENGE_ASSIGNED = "challenges.assigned"
    CHALLENGE_ASSIGNMENT_SKIPPED = "challenges.assignment_skipped"
    CHALLENGE_ACCEPTED = "challenges.accepted"
    CHALLENGE_REJECTED = "challenges.rejected"  # the participant's own: no reason asked (FR-CHL-16)
    CHALLENGE_EXPIRED = "challenges.expired"
    CHALLENGE_FAILED = "challenges.failed"
    # 4.9c conditions, evidence, verification and reward (FR-CHL-19 to 27).
    CHALLENGE_PAYMENT_CONFIRMED = "challenges.payment_confirmed"
    CHALLENGE_EVIDENCE_SUBMITTED = "challenges.evidence_submitted"
    CHALLENGE_EVIDENCE_VIEWED = "challenges.evidence_viewed"
    CHALLENGE_VERIFIED = "challenges.verified"  # a reason is required
    CHALLENGE_COMPLETED = "challenges.completed"
    CHALLENGE_REWARD_BLOCKED = "challenges.reward_blocked"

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
        AuditAction.ACCOUNT_RECOVERED,  # ED-C4: the Admin's written reason
        AuditAction.ROLE_ASSIGNED,
        AuditAction.PERMISSION_GRANTED,  # ED-C17 (SD-123): both carry a reason
        AuditAction.PERMISSION_REVOKED,
        AuditAction.CONFIG_CHANGED,
        AuditAction.EVENT_STATE_CHANGED,  # 4.3, SD-106 (6): every lifecycle transition needs a reason
        AuditAction.EVENT_CANCELLED,  # 4.6d1, ED-10: the marker states why the event was cancelled
        AuditAction.EMAIL_TEMPLATE_CHANGED,  # 4.7a, ET-12: every template edit or reset needs a reason
        AuditAction.CORRECTION,
        AuditAction.REGISTRATION_ORDER_EXPIRED,  # 4.6a1 CK-21: "The unpaid registration hold lapsed."
        AuditAction.REGISTRATION_VOIDED,
        AuditAction.REGISTRATION_CANCELLED,  # 4.6d1 FR-REG-35: the Admin's reason
        AuditAction.REGISTRATION_REVIEW_FLAG_RESOLVED,  # 4.6c2 FR-TEAM-51: the Admin's resolution reason
        AuditAction.REGISTRATION_ORDER_FAILED,  # 4.6b1 CF-19
        # 4.13a: a settings change, a rejection and an Admin's gender correction each state a reason.
        AuditAction.ACCOMMODATION_SETTINGS_CHANGED,
        AuditAction.ACCOMMODATION_REJECTED,
        AuditAction.ACCOMMODATION_GENDER_CORRECTED,
        AuditAction.ACCOMMODATION_DECIDED,  # 4.13a: PR #4 robustness fix, a decision states its reason
        AuditAction.ACCOMMODATION_WARDEN_EXPORTED,  # 4.13b WX-11: personal data leaving the system
        AuditAction.ACCOMMODATION_EMERGENCY_SHEET_DOWNLOADED,  # 4.13d: welfare data leaving the system
        AuditAction.ACCOMMODATION_COMPLETED,  # 4.13b WX-18: post-festival application completion
        AuditAction.ACCOMMODATION_CASH_CANCELLED,  # 4.13e: a cancelled cash record states why
        AuditAction.ACCOMMODATION_CASH_REFUNDED,  # 4.13e: a cash refund states why
        # 4.4b (AJ-17): the requester's reason, and the reason of a rejection or a cancellation. An approval
        # note is optional.
        AuditAction.COINS_ADJUSTMENT_REQUESTED,
        AuditAction.COINS_ADJUSTMENT_REJECTED,
        AuditAction.COINS_ADJUSTMENT_CANCELLED,
        AuditAction.COINS_REVERSAL_REQUESTED,
        AuditAction.COINS_REVERSAL_REJECTED,
        AuditAction.COINS_REVERSAL_CANCELLED,
        AuditAction.COINS_EXPIRY_RUN_STARTED,  # 4.11b: an expiry states its reason (FR-TOP-20b)
        # 4.12a (RD-19): a stall's suspension, reinstatement and QR rotation, and every stock adjustment.
        AuditAction.REDEMPTION_VENDOR_SUSPENDED,
        AuditAction.REDEMPTION_VENDOR_REINSTATED,
        AuditAction.REDEMPTION_QR_ROTATED,
        AuditAction.REDEMPTION_STOCK_ADJUSTED,
        # 4.12b2 (ED-C16, §D.5): assigning or ending a Volunteer stall operator always states why.
        AuditAction.REDEMPTION_OPERATOR_ASSIGNED,
        AuditAction.REDEMPTION_OPERATOR_ENDED,
        # 4.5 (OQ-P1 (a)): an Admin applying a missed capture states why.
        AuditAction.PAYMENT_RECONCILIATION_APPLIED,
        AuditAction.PREDICTIONS_MARKET_VOIDED,  # 4.10 FR-PRD-7: the reason a market was voided
        AuditAction.ANNOUNCEMENT_UNPUBLISHED,  # 4.7b1 FR-CNT-10: the reason an announcement was withdrawn
        AuditAction.ATTENDANCE_MANUAL_CHECKIN,  # 4.6e FR-REG-32: a manual check-in states its reason
        AuditAction.RESULTS_SUBMITTED,  # 4.6f RF-5, SD-106 (6): every revision states why
        AuditAction.RESULTS_FINALISED,  # 4.6f: finalising is a lifecycle move, so it states why
        AuditAction.RESULTS_FINALISATION_REVERSED,  # 4.6f RF-11, FR-REG-43: the Admin's reason
        # 4.8a (plan A.4): a limit decision, an override and its decision, and a retrospective entry state
        # why.
        AuditAction.SIDEQUEST_LIMIT_DECIDED,
        AuditAction.SIDEQUEST_OVERRIDE_REQUESTED,
        AuditAction.SIDEQUEST_OVERRIDE_DECIDED,
        AuditAction.SIDEQUEST_ATTEMPT_RETROSPECTIVE,
        # 4.14b1 (B-7, RC-8): a discrepancy explained, a close and a reopen each state a reason.
        AuditAction.RECONCILIATION_ACKNOWLEDGED,
        AuditAction.RECONCILIATION_CLOSED,
        AuditAction.RECONCILIATION_REOPENED,
        # 4.15b: every Admin decision about the export or the purge states why.
        AuditAction.PRIVACY_EXPORT_CREATED,
        AuditAction.PRIVACY_ATTESTATION_RECORDED,
        AuditAction.PRIVACY_INSTITUTIONAL_APPROVAL_RECORDED,
        AuditAction.PRIVACY_PURGE_RESUMED,
        AuditAction.PRIVACY_PURGE_CANCELLED,
        AuditAction.PRIVACY_PURGE_CLOSED,
        AuditAction.PRIVACY_ATTESTATION_REVOKED,
        AuditAction.SIDEQUEST_RESULT_ROW_BOUND,  # 4.8b: a manual bind states why (FR-SQ-35d)
        # 4.8c (plan C.4): flag actions, rejections, disqualifications, force-settle and reversal waits.
        AuditAction.SIDEQUEST_FLAG_RAISED,
        AuditAction.SIDEQUEST_POST_REWARD_FLAG_RAISED,
        AuditAction.SIDEQUEST_FLAG_RESOLVED,
        AuditAction.SIDEQUEST_ATTEMPT_FORCE_SETTLED,
        AuditAction.SIDEQUEST_ATTEMPT_DISQUALIFIED,
        AuditAction.SIDEQUEST_ATTEMPT_REJECTED,
        AuditAction.SIDEQUEST_REVERSAL_DUE_WAIVED,
        AuditAction.SIDEQUEST_FLAG_REVERSAL_REQUESTED,
        AuditAction.SIDEQUEST_LEADERBOARD_CONFIGURED,
        AuditAction.MYSTERY_CONFIG_REJECTED,
        AuditAction.MYSTERY_COMPLETION_VERIFIED,
        AuditAction.CHALLENGE_POOL_REJECTED,
        AuditAction.CHALLENGE_VERIFIED,
    }
)
