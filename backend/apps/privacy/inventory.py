"""The personal-data inventory as code (PG-3; plan refresh section 2).

EVERY concrete model of `apps.*` is classified here:

* `PURGE` - the purge clears or deletes something in it. Every concrete field is classified.
* `KEEP` - it refers to a person or holds staff text and is kept. Every concrete field is classified.
* `NOT_PERSONAL` - festival, catalogue or staff configuration; no participant value.

System check `privacy.E001` fails when a model, or a field of a `PURGE` or `KEEP` model, is unclassified, so a
later slice must classify its tables before it can merge. A `planned` entry may name a model that does not
exist yet.

Field sets: `clear` (emptied, replaced, or the row deleted), `held` (kept only because an owner
decision is open; counted and shown), `keep_text` (free text that survives the purge), `keep`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.apps import apps

PURGE, KEEP, NOT_PERSONAL = "PURGE", "KEEP", "NOT_PERSONAL"


@dataclass(frozen=True)
class Entry:
    kind: str
    reason: str = ""
    keep: frozenset[str] = frozenset()
    clear: frozenset[str] = frozenset()
    held: dict[str, str] = field(default_factory=dict)  # field -> open owner item
    keep_text: frozenset[str] = frozenset()
    delete_rows: bool = False
    planned: bool = False

    def classified(self) -> frozenset[str]:
        return self.keep | self.clear | frozenset(self.held) | self.keep_text


def _f(names: str) -> frozenset[str]:
    return frozenset(names.split())


def purge(*, clear="", keep="", held=None, keep_text="", reason="") -> Entry:
    return Entry(PURGE, reason, _f(keep), _f(clear), held or {}, _f(keep_text))


def delete_rows(fields: str, reason: str) -> Entry:
    return Entry(PURGE, reason, clear=_f(fields), delete_rows=True)


def kept(reason: str, *, keep="", held=None, keep_text="") -> Entry:
    return Entry(KEEP, reason, _f(keep), held=held or {}, keep_text=_f(keep_text))


def public(reason: str = "catalogue, configuration or staff data; no participant value") -> Entry:
    return Entry(NOT_PERSONAL, reason)


def group(app: str, names: str, entry: Entry) -> dict[str, Entry]:
    return {f"{app}.{name}": entry for name in names.split()}


_LEDGER = "financial record (NFR-PRIV-3: the ledger stays intact)"

INVENTORY: dict[str, Entry] = {
    # --- accounts -------------------------------------------------------------------------------------------
    "accounts.Account": purge(
        clear="password full_name email sap_id mobile institution_name city programme year_of_study campus "
        "campus_other id_document_ref approval_reason",
        keep="id last_login unique_user_id role participant_type state security_state security_state_set_at "
        "security_state_set_by password_changed_at approved_by approved_at consent_at consent_version "
        "created_at updated_at personal_data_purged_at",
        reason="pseudonymised in place; the row is never deleted (PG-2)",
    ),
    "accounts.AccountSession": delete_rows(
        "session_key session_data expire_date account kind created_at last_activity_at", "PG-16"
    ),
    "accounts.EmailOtp": delete_rows(
        "id account purpose code_hash expires_at consumed_at attempt_count last_failed_at created_at "
        "source_address",
        "derived copy, holds an address",
    ),
    "accounts.CredentialSetupToken": delete_rows(
        "id account kind token_hash issued_by expires_at consumed_at superseded_at created_at", "derived copy"
    ),
    "accounts.PasswordResetToken": delete_rows(
        "id account token_hash expires_at consumed_at created_at", "derived copy"
    ),
    "accounts.PendingProfileChange": delete_rows(
        "id account field new_value created_at consumed_at", "SD-90, SD-94"
    ),
    # --- notifications, idempotency, audit ------------------------------------------------------------------
    "notifications.EmailLog": purge(
        clear="recipient last_error",
        keep="id template trigger account purpose state attempts next_attempt_at correlation_id created_at "
        "sent_at template_version",
        reason="SD-91, TD-25",
    ),
    "notifications.NotificationPreference": delete_rows(
        "account announcement_email updated_at", "a participant preference"
    ),
    "notifications.EmailTemplateVersion": public(),
    "idempotency.IdempotencyRecord": delete_rows(
        "id account scope key request_hash state resource_ref status_code response created_at completed_at",
        "cached response bodies (PG-7)",
    ),
    "audit.AuditLog": kept(
        "append-only; ED-C1, TB-49, SD-88",
        keep="id audit_id actor actor_role actor_permission participant event_ref target_type target_id "
        "terminal_ref action module previous_status new_status correlation_id created_at metadata",
        keep_text="reason source_address",
    ),
    # --- accommodation --------------------------------------------------------------------------------------
    "accommodation.HostelRequest": purge(
        clear="gender travelling_from emergency_name emergency_relation emergency_phone food medical "
        "accessibility roommates arrival travel_mode decision_note",
        keep="id account room_type check_in check_out status decided_by decided_at created_at updated_at",
        reason="ED-36, B-4",
    ),
    "accommodation.ParticipantGender": delete_rows("account gender source set_by set_at", "4.13a reserved"),
    "accommodation.AccommodationPreference": delete_rows("account answer updated_at", "personal answer"),
    "accommodation.OccupantWelfare": delete_rows(
        "id occupant travelling_from medical_status medical_description accessibility_status "
        "accessibility_description "
        "contact_name contact_relationship contact_phone notice_version attested_by attested_at entered_by "
        "created_at updated_at",
        "ED-33",
    ),
    "accommodation.WelfareAccessNote": delete_rows("id audit_id note created_at", "ED-36"),
    "accommodation.Application": kept(
        "booking record; guards unchanged",
        keep="id ref applicant state occupant_count charge_per_person_paise total_paise arrival_date "
        "departure_date arrival_time departure_time nights covered_first_night covered_last_night "
        "settings_version hold_expires_at "
        "consent_notice_version consented_at paid_at confirmed_at confirmed_by rejected_at rejected_by "
        "expired_at completed_at group_no correlation_id created_at",
        held={"gender": "ED-C22"},
        keep_text="rejection_reason",
    ),
    "accommodation.Occupant": kept(
        "booking record; guards unchanged",
        keep="id application account position is_applicant identity_kind released_at created_at",
        held={"gender_code": "ED-C22"},
    ),
    "accommodation.ApplicationPayment": kept(
        _LEDGER, keep="id application payment_id target_type created_at"
    ),
    "accommodation.CashEntry": kept(
        "cash record of the warden's money; append-only (ED-C51, kept at least 180 days)",
        keep="id ref application account kind amount_paise status collection_date recorded_by recorded_at "
        "correlation_id corrects",
        keep_text="warden_name responsible_name reason",
    ),
    "accommodation.CashEvent": kept(
        "cash record events; append-only (ED-C51)",
        keep="id entry event collection_date by at correlation_id",
        keep_text="reason",
    ),
    **group("accommodation", "Settings GenderOption", public()),
    # --- files and sidequest --------------------------------------------------------------------------------
    "files.StoredFile": purge(
        keep="id ref purpose storage_name detected_type size_bytes sha256 owner_account created_at "
        "deleted_at",
        reason="the BYTES are deleted (deleted_at set once); SQ_RESULT at FINALISE (owner decision 30), only "
        "by the purge",
    ),
    "sidequest.ExternalHandle": delete_rows(
        "id participant handle set_by set_at version", "external platform handle (FR-SQ-35c)"
    ),
    "sidequest.Attempt": purge(
        reason="attempt record; only the copied external handle is cleared (owner decision 31)",
        clear="external_handle",
        keep="id ref participant activity event session checkin tier terminal_assigned operator "
        "attempt_number_for_day festival_day state started_at completed_at config_version is_retrospective "
        "retro_recorded_at created_at result_file result_row terminal_reported score speed accuracy "
        "time_taken_ms error_count external_result_id review_reasons submitted_at version reviewed_by "
        "reviewed_at review_decision reward_entry first_completion_entry is_first_completion escalated_at "
        "mystery_config mystery_config_version activity_kind verification_method answer_submitted "
        "mystery_photo",
        keep_text="retro_reason review_notes review_reason",
    ),
    "sidequest.ResultRow": purge(
        reason="imported row; only the participant ids are cleared (owner decision 30)",
        clear="unique_user_id sap_id handle",
        keep="id result_file row_number outcome check_failed attempt event_ref festival_day attempt_number "
        "tier_code accuracy time_taken_ms score speed error_count external_result_id terminal_code bound_by "
        "bound_at",
        keep_text="message bind_reason",
    ),
    "sidequest.ResultFile": purge(
        reason="append-only; the purge clears the file name and records the raw file as gone (decision 30)",
        clear="original_filename_display",
        keep="id ref stored_file sha256 session source_kind uploaded_by uploaded_at row_count raw_retained",
    ),
    "sidequest.ProctorFlag": kept(
        "staff text",
        keep="id ref attempt raised_by observation recommended_outcome terminal_code session is_post_reward "
        "created_at",
        keep_text="reason",
    ),
    "sidequest.FlagResolution": kept(
        "staff text", keep="id flag kind decision resolved_by resolved_at", keep_text="reason"
    ),
    "sidequest.AttemptNote": kept(
        "staff text; the evidence bytes are purged through files.StoredFile",
        keep="id attempt flag author kind stored_file created_at",
        keep_text="text",
    ),
    "sidequest.ReviewDecision": kept(
        "staff text",
        keep="id attempt decision reviewer reason_code decided_at forced threshold_unmet",
        keep_text="notes",
    ),
    "sidequest.ReversalDue": kept(
        "staff text",
        keep="id ref attempt flag entry raised_at reversal_request_ref filed_by filed_at waived_by waived_at",
        keep_text="reason waive_reason",
    ),
    "sidequest.ReversalRejectionWaiver": kept(
        "staff text", keep="id due request_ref waived_by waived_at", keep_text="reason"
    ),
    "sidequest.AttemptOverride": kept(
        "staff text",
        keep="id participant activity day extra_attempts state requested_by requested_at decided_by "
        "decided_at",
        keep_text="reason decision_reason",
    ),
    "sidequest.LabCheckIn": kept(
        "ids only", keep="id ref session participant registration operator checked_in_at"
    ),
    "sidequest.ParticipantLimitLock": kept("ids only", keep="participant"),
    "sidequest.FirstCompletion": kept("ids only", keep="participant attempt decided_at reward_posted"),
    "sidequest.BoardStanding": kept(
        "ids and scores",
        keep="id settlement day activity scope tier config config_version rank tied_count attempt "
        "participant "
        "accuracy time_taken_ms completed_at reward_coins reward_entry",
    ),
    **group(
        "sidequest",
        "SideQuestSettings ConfigCounter ConfigVersion QuestActivity DifficultyTier Terminal LabDayWindow "
        "LabSession AttemptLimitRule LeaderboardConfig LeaderboardReward DaySettlement MysteryQuestConfig "
        "MysteryQuestConfigVersion",
        public(),
    ),
    # --- attendance, registrations --------------------------------------------------------------------------
    "attendance.AttendanceRecord": kept(
        "append-only; no participant value (SD-88 pattern)",
        keep="id ref registration event participant staff method key_reason attended_at recorded_at "
        "staff_session_id device_label correlation_id",
        keep_text="reason",
    ),
    "registrations.TeamMembership": purge(
        reason="a live held SAP ID is cleared by expiring the slot (L-2); NULL at every terminal state",
        clear="held_sap_id",
        keep="id ref team event order role state account registration invited_by invited_at "
        "responded_at bound_at removed_by removed_at expired_at expire_reason",
    ),
    "registrations.Team": purge(
        reason="the participant-chosen name is replaced by a neutral one (owner decision 32)",
        clear="name",
        keep="id ref event order leader participant_type locked_at leader_changed_at created_at",
    ),
    "registrations.RegistrationReviewFlag": kept(
        "field names and staff text",
        keep="id ref registration event participant changed_fields reasons state created_at resolved_at "
        "resolved_by",
        keep_text="resolution_reason",
    ),
    "registrations.Registration": kept(
        "ids, states, amounts",
        keep="id ref event participant order capacity_reservation option state is_paid paid_at confirmed_at "
        "base_coins_awarded qr_token voided_at void_reason cancelled_at cancelled_by qr_invalidated_at "
        "event_config_version team held_reason held_at created_at updated_at",
        keep_text="cancellation_reason",
    ),
    "registrations.RegistrationOrder": kept(
        _LEDGER,
        keep="id ref payer state total_amount reservation_expires_at created_at paid_at expired_at failed_at "
        "completed_at settings_version request_key request_hash correlation_id",
    ),
    "registrations.CapacityReservation": kept(
        "ids and counts",
        keep="id event order state places expires_at created_at resolved_at release_reason",
    ),
    "registrations.OrderLineItem": kept(
        _LEDGER,
        keep="id order event registration position fee_amount participation_mode event_config_version team "
        "created_at",
    ),
    "registrations.OrderStateChange": kept(
        _LEDGER, keep="id order from_state to_state cause actor_type correlation_id created_at"
    ),
    "registrations.OrderPayment": kept(_LEDGER, keep="id order payment_id target_type created_at"),
    # --- money ----------------------------------------------------------------------------------------------
    "payments.Payment": kept(
        "pseudonymous gateway references",
        keep="id ref flow target_type target_id payer amount_paise currency state provider gateway_order_id "
        "gateway_payment_id gateway_signature decided_by_receipt_id expires_at deadline_source "
        "settings_version terminal_reason applied_outcome applied_reason order_lease_until correlation_id "
        "created_at state_changed_at",
    ),
    "payments.WebhookReceipt": kept(
        "raw verified payload (FR-PAY-9), guarded",
        keep="id provider event_key event_kind gateway_order_id gateway_payment_id payment_ref amount_paise "
        "currency payment body_sha256 body_bytes signature signed_at source outcome received_at processed_at",
        held={"raw_body": "C-9"},
    ),
    "payments.PaymentHistory": kept(
        _LEDGER,
        keep="id payment seq prev_seq from_state to_state source receipt_id actor correlation_id created_at",
        keep_text="reason",
    ),
    "topups.TopUp": kept(
        _LEDGER,
        keep="id ref payer amount_paise rate_coins_per_rupee coins settings_version terms_version "
        "disclosed_expiry_at state close_reason expires_at pending_entry_id credit_entry_id "
        "confirmation_email correlation_id created_at resolved_at",
    ),
    "topups.TopUpPayment": kept(_LEDGER, keep="id topup payment_id target_type created_at"),
    "ledger.LedgerEntry": kept(
        _LEDGER,
        keep="id ref participant seq prev_seq type direction amount shortfall balance_effect held_effect "
        "abs_effect balance_after held_after prev_balance_after prev_held_after idempotency_key "
        "correlation_id source_type source_id actor_type actor linked_entry reverses_id settings_version "
        "created_at",
        keep_text="reason",
    ),
    "ledger.Hold": kept(
        _LEDGER,
        keep="id ref participant kind amount state hold_entry resolution_entry source_type source_id "
        "expires_at created_at resolved_at",
    ),
    "ledger.AdjustmentRequest": kept(
        _LEDGER,
        keep="id ref participant amount state approval_required settings_version requested_role request_key "
        "request_hash correlation_id created_at decided_by decided_at applied_entry kind direction "
        "linked_entry threshold_seen requested_by",
        keep_text="reason decision_reason",
    ),
    "ledger.ReversalRequest": kept(
        _LEDGER,
        keep="id ref participant amount state approval_required settings_version requested_role request_key "
        "request_hash correlation_id created_at decided_by decided_at applied_entry target_entry "
        "requested_by evidence_ref",
        keep_text="reason decision_reason gateway_reason",
    ),
    "ledger.Balance": kept(_LEDGER, keep="participant balance held last_seq updated_at"),
    "ledger.HoldExpiryMark": kept("ids only", keep="id hold run created_at"),
    **group("ledger", "ExpiryRun ExpiryCohort", public()),
    "predictions.Stake": kept(
        _LEDGER,
        keep="id ref market participant outcome amount bonus_rate_x100 basis_version multiple_outcomes state "
        "hold_entry resolution_entry bonus_amount bonus_entry request_key request_hash correlation_id "
        "placed_at resolved_at",
    ),
    **group("predictions", "Market Outcome", public()),
    "redemption.Redemption": kept(
        _LEDGER,
        keep="id ref participant vendor item allocation price_coins code state hold hold_entry_id "
        "debit_entry_id settlement_entry_id return_entry_id operator_account confirmed_by confirm_method "
        "start_key start_hash confirm_key correlation_id confirmed_at cancelled_at expired_at created_at "
        "updated_at",
    ),
    "redemption.StockMovement": kept(
        _LEDGER,
        keep="id ref item item_scope vendor allocation redemption kind direction quantity d_total "
        "d_remaining "
        "d_reserved d_dispensed actor_type actor request_key request_hash correlation_id created_at",
        keep_text="reason",
    ),
    **group(
        "redemption", "Vendor InventoryItem Allocation StallOperator", public("catalogue or staff (C-2)")
    ),
    # --- results, reconciliation ----------------------------------------------------------------------------
    "results.EventResult": kept(
        "ids and staff text",
        keep="id ref event revision participation_mode submitted_by submitted_at superseded_at "
        "correlation_id",
        keep_text="notes reason",
    ),
    "results.ResultPlacement": kept(
        "ids", keep="id result event position registration team participant checked_in_at_submission"
    ),
    "results.EventFinalisation": kept(
        "ids and staff text",
        keep="id ref event result finalised_by finalised_at reward event_config_version rewarded_positions "
        "correlation_id reversed_at reversed_by reversal_correlation_id",
        keep_text="reason reversal_reason",
    ),
    "results.FinalisationAward": kept(
        _LEDGER,
        keep="id finalisation event position registration participant team_size share entry reversal_entry",
    ),
    "reconciliation.Item": kept(
        "gateway references and amounts",
        keep="id run klass payment_ref gateway_order_id gateway_payment_id system_amount_paise "
        "gateway_amount_paise subject_key created_at",
    ),
    "reconciliation.Acknowledgement": kept(
        "staff text",
        keep="id subject_key kind disposition actor created_at correlation_id",
        keep_text="reason",
    ),
    "reconciliation.CloseoutEvent": kept(
        "refs and counts only (RC-8)",
        keep="id seq kind actor report report_sha256 txid created_at correlation_id",
        keep_text="reason",
    ),
    **group("reconciliation", "Run CloseoutState", public()),
    # --- privacy's own --------------------------------------------------------------------------------------
    "privacy.PurgeRun": public("run progress: ids, counts and Admin reasons; no participant value"),
    "privacy.Attestation": public("an Admin's statement and the institution's reference"),
    # --- events, content, festival, access ------------------------------------------------------------------
    **group(
        "events",
        "ParentExhibit RegisterableEvent EventConfigVersion EventOption ScheduleSlot EventEligibleCampus "
        "EventPrerequisite EventSlugAlias EventGate EventStaffAssignment",
        public(),
    ),
    **group(
        "festival", "Campus PlatformSettings PlatformSettingsHistory FestivalDay EventCategory", public()
    ),
    **group(
        "content",
        "SponsorTier Sponsor Speaker FaqEntry ContentImage Announcement AnnouncementDispatch",
        public("public figures or staff text, not participants"),
    ),
    "access.PermissionGrant": public("staff (C-2)"),
    # --- challenges (4.9) -----------------------------------------------------------------------------------
    **group("challenges", "ChallengePool ChallengeDefinition ChallengePoolVersion", public()),
    "challenges.ChallengeTrigger": kept(
        "assignment outbox: ids and states",
        keep="id participant festival_day seq attempt state skip_reason created_at processed_at "
        "next_try_at tries errors",
    ),
    "challenges.ChallengeAssignment": purge(
        reason="challenge record; only the reviewer's free text is cleared (owner decision 33)",
        clear="verification_reason",
        keep="id ref participant definition pool_version definition_version trigger festival_day state "
        "terms_snapshot candidate_ids assigned_at acceptance_deadline completion_deadline accepted_at "
        "closed_at rejected_after_accept failure_reason acceptance_fee_entry assigned_email "
        "reminder_email reminded_at sweep_deferred_at registration payment payment_confirmed_at "
        "evidence_submitted_at completed_at verified_by reward_entry reward_blocked_reason "
        "registration_confirmed_at evidence_ref",
    ),
    "challenges.ChallengeConditionSignal": kept(
        "condition outbox: ids, times and codes",
        keep="id registration participant_id event_id registration_confirmed_at cause state processed_at "
        "created_at",
    ),
    "challenges.ChallengeEvidence": kept(
        "append-only link to a stored file; the BYTES are deleted",
        keep="id assignment stored_file position created_at",
    ),
}

# File stores, outside the database (plan refresh 2.2). PLANNED entries have no writer yet.
FILE_STORES = {
    "id-documents": "FILE per account",
    "MYSTERY_PHOTO": "FILE per account (MQ-C2 open for any earlier period)",
    "SQ_EVIDENCE": "FILE per account, through AttemptNote.attempt.participant, never by owner",
    "SQ_RESULT": "deleted at FINALISE once no row names an unpurged participant; only by the purge",
    "CHALLENGE_EVIDENCE": "FILE per account, through ChallengeEvidence.assignment.participant or the "
    "uploader, who is the participant",
    "privacy-exports": "deleted 30 days after creation",
}


def held_fields() -> dict[str, list[str]]:
    """item -> ["app.Model.field", ...]: what survives only because an owner decision is open."""
    result: dict[str, list[str]] = {}
    for label, entry in INVENTORY.items():
        for name, item in entry.held.items():
            result.setdefault(item, []).append(f"{label}.{name}")
    return result


def keep_text_columns() -> set[tuple[str, str]]:
    """(table, column) of every free-text or held column that may legitimately survive a purge."""
    result = set()
    for label, entry in INVENTORY.items():
        if not (entry.keep_text or entry.held):
            continue
        try:
            model = apps.get_model(label)
        except LookupError:
            continue
        for name in entry.keep_text | frozenset(entry.held):
            result.add((model._meta.db_table, model._meta.get_field(name).column))
    return result


def problems(models=None) -> list[str]:
    if models is None:
        models = [m for m in apps.get_models() if m.__module__.startswith("apps.")]
    found = []
    for model in models:
        label = model._meta.label
        entry = INVENTORY.get(label)
        if entry is None:
            found.append(f"{label}: not classified")
            continue
        if entry.kind == NOT_PERSONAL:
            continue
        fields = {f.name for f in model._meta.concrete_fields}
        missing = fields - entry.classified()
        extra = entry.classified() - fields
        if missing:
            found.append(f"{label}: unclassified fields {sorted(missing)}")
        if extra:
            found.append(f"{label}: classified fields that do not exist {sorted(extra)}")
    return found
