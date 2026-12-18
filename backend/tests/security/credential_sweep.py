"""Suite-wide credential sweep (AT-SEC-08 partial, NFR-SEC-4 partial; infrastructure scope).

Every test under `tests/` runs with a `Sweep` active (the autouse fixture and the call-phase hook in
`tests/conftest.py`). The sweep gathers the plaintext credentials the test uses, then looks for them where
they must never be:

Collected (the "secret set")
  * SENT: every credential-bearing key of a JSON request body made through the Django test client
    (`password`, `current`, `next`, `new_password`, `new_password_confirm`, `otp`, `setup_token`,
    `reset_token`; nested too), so temporary passwords used to log in are included.
  * MINTED: the return value of the real issuing functions in `apps.accounts.credentials` (`issue_otp`,
    `issue_setup_token`, `issue_reset_token`, `new_temporary_password`), wrapped for the test's duration; and
    the codes and tokens parsed out of the Django mail outbox (belt and braces for a direct import).

Swept
  (a) the log output AFTER redaction: a handler on the root logger with the project's own filter
      (`RedactSecretsFilter`) and the formatter from `settings.LOGGING`, so the text checked is the text the
      real console handler would print;
  (b) every HTTP response body seen by the test client (JSON leaves, or the raw text of a non-JSON body);
  (c) every response header (all of `response.items()`, so Location and Content-Disposition too) and every
      Set-Cookie value;
  (d) after the test body and before its database rolls back: every text/JSON column of EVERY project model
      (the classification table `CLASSIFICATION` below; `tests/security/test_credential_sweep.py` fails when a
      model gains a text column that is not classified). Credential tables (EmailOtp, CredentialSetupToken,
      PasswordResetToken) hold HMACs only: a value that is a 64-digit lowercase hex string is a proven
      HMAC and is skipped; any other value in such a column is swept as an ordinary fixed column, so a
      plaintext there is caught. `AccountSession.session_data` is decoded through the project's session
      store and its leaves are swept; `PlatformSettingsHistory.before/after` and `AuditLog.metadata` are JSON
      leaves.

Known gaps (recorded, not covered): a request built through `RequestFactory` / `APIRequestFactory` and handed
straight to a view (no response passes the client); `AsyncClient` (it has its own `generic`); responses read
from a live server. A streaming response (FileResponse, StreamingHttpResponse) made through the sync client IS
swept: its body is read once and put back so the test can still iterate it. When the outer transaction is
already aborted (`needs_rollback`) the database cannot be read: that is reported as a violation (never
skipped silently). A test with no database access (no `django_db`) is not swept in the database part, and the
verdict hook knows that (`Sweep.violations(database=False)`).

Allowlisted places (a credential may legitimately appear only here)
  * a `reset_token` in the response of POST /api/auth/password/reset/verify;
  * a `temporary_password` in the response of POST /api/admin/accounts/<id>/credential-setup;
  * the bodies in the mail outbox (that is the delivery channel; the outbox is never swept).

Matching rules (so that short credentials cannot make the sweep noisy, and it cannot be made vacuous)
  * A secret of 16 or more characters is looked for by containment anywhere.
  * A shorter one (the six-digit OTP, a short password) is matched as a whole token: not preceded or
    followed by a letter, digit or underscore, not preceded by `.` or `-`, and not followed by `.<digit>`,
    so a microsecond in a timestamp, a `TF26-000123` id or a longer number cannot match. JSON leaves (and only
    JSON leaves, never a free-text column, a log line or a non-JSON body) that look like an ISO timestamp are
    skipped for short secrets.
  * In fixed-vocabulary columns (action, target type, ids, refs, statuses, template) a short secret is
    compared by equality only; in free text (`reason`, metadata, `recipient`, `last_error`, log lines,
    response text) as a whole token.
  * Sent values shorter than MIN_TRACKED (8) characters are not tracked, except six-digit `otp` values:
    below that length an ordinary word ("short", "password") would match prose in error messages. The
    sweep's strength against short passwords is therefore limited; see the test file for the self-tests
    proving that the tracked kinds and every column are covered.
  * Columns that cannot hold user text (ids, foreign keys, timestamps, the IP address, the correlation uuid)
    are not read: the columns are discovered from the model, and `tests/security/test_credential_sweep.py`
    fails if a new text column appears that is not classified below.
"""

from __future__ import annotations

import functools
import json
import logging
import re
from dataclasses import dataclass, field

from django.conf import settings
from django.db import connection, models

from apps.core.logging import RedactSecretsFilter

LONG = 16  # at least this long: containment; shorter: whole-token matching
MIN_TRACKED = 8  # sent values shorter than this are not tracked (except a six-digit otp)

# Request-body keys that carry a credential, and the kind they are tracked as.
SENT_KEYS = {
    "password": "password",
    "current": "password",
    "next": "password",
    "new_password": "password",
    "new_password_confirm": "password",
    "otp": "otp",
    "setup_token": "setup_token",
    "reset_token": "reset_token",
}

# Where a kind of credential may be returned in a response body: (kind, "METHOD", path regex).
RESPONSE_ALLOWLIST = (
    ("reset_token", "POST", re.compile(r"^/api/auth/password/reset/verify/?$")),
    ("temporary_password", "POST", re.compile(r"^/api/admin/accounts/[^/]+/credential-setup/?$")),
)

# --- Column classification --------------------------------------------------------------------------------
# FIXED   a vocabulary or an identifier (a short secret must EQUAL the value; a long one may not be contained)
# FREE    free text (whole-token matching; no timestamp skipping)
# JSON    a JSON document: every key and scalar leaf is checked (ISO-timestamp leaves skipped if short)
# HMAC    a credential hash column: a 64-digit hex value is a proven HMAC and skipped; anything else is FIXED
# SESSION a session payload: decoded through the project's session store, then checked as JSON
FIXED, FREE, JSON, HMAC, SESSION = "fixed", "free", "json", "hmac", "session"
HEX64 = re.compile(r"[0-9a-f]{64}")

AUDIT_FIXED = (
    "target_type",
    "target_id",
    "actor_role",
    "actor_permission",
    "event_ref",
    "terminal_ref",
    "action",
    "module",
)
AUDIT_FREE = ("reason", "previous_status", "new_status")  # plus the metadata JSON
EMAIL_FIXED = ("template", "trigger", "purpose", "state")
EMAIL_FREE = ("recipient", "last_error")

# Every project model with a text/JSON column, keyed `app_label.ModelName`. The self-test compares this table
# with the models themselves, both ways: a new text column, or a stale entry, fails it.
CLASSIFICATION: dict[str, dict[str, str]] = {
    "accounts.Account": {
        "password": FIXED,  # the password hash: a plaintext password stored here would equal the secret
        "unique_user_id": FIXED,
        "role": FIXED,
        "participant_type": FIXED,
        "state": FIXED,
        "full_name": FREE,
        "email": FREE,
        "sap_id": FIXED,
        "mobile": FREE,
        "institution_name": FREE,
        "city": FREE,
        "campus_other": FREE,  # OD-14: the campus name a student typed with "Other"
        "programme": FREE,
        "year_of_study": FIXED,
        "security_state": FIXED,
        "approval_reason": FREE,
        "id_document_ref": FREE,
        "consent_version": FIXED,
    },
    "accounts.AccountSession": {"session_key": FIXED, "session_data": SESSION, "kind": FIXED},
    "accounts.EmailOtp": {"purpose": FIXED, "code_hash": HMAC},
    "accounts.CredentialSetupToken": {"kind": FIXED, "token_hash": HMAC},
    "accounts.PasswordResetToken": {"token_hash": HMAC},
    "accounts.PendingProfileChange": {"field": FIXED, "new_value": FREE},
    "access.PermissionGrant": {"permission": FIXED},
    "audit.AuditLog": {
        **dict.fromkeys(AUDIT_FIXED, FIXED),
        **dict.fromkeys(AUDIT_FREE, FREE),
        "metadata": JSON,
    },
    "festival.Campus": {"name": FREE},
    "festival.PlatformSettingsHistory": {"reason": FREE, "before": JSON, "after": JSON},
    # Slice 4.1 (deliberate addition, TD-38): the festival information columns, day labels and category
    # names are Admin-entered free text, the social links a JSON list, the contact email free text (as
    # Account.email).
    "festival.PlatformSettings": {
        **dict.fromkeys(
            ("festival_name", "edition", "theme", "tagline", "former_name", "host", "city", "contact_email"),
            FREE,
        ),
        "social_links": JSON,
        "leaderboard_name_display": FIXED,
    },
    "festival.FestivalDay": {"label": FREE},
    "festival.EventCategory": {"name": FREE},
    # Slice 4.3 (deliberate addition, 4.3, TD-38 pattern): the event catalogue's text and JSON columns.
    # Titles, descriptions, venues, notes, option titles and reasons are Admin-entered free text; refs,
    # slugs, states, modes and kinds are fixed-vocabulary or format-checked values; the configuration
    # snapshot is JSON. (The two eligibility arrays are ArrayFields, which the sweep's column scan skips.)
    "events.ParentExhibit": {"title": FREE, "slug": FIXED, "description": FREE},
    "events.RegisterableEvent": {
        "ref": FIXED,
        "title": FREE,
        "slug": FIXED,
        "organising_club": FREE,
        "description": FREE,
        "participation_mode": FIXED,
        "fee_type": FIXED,
        "state": FIXED,
        "cancel_reason": FREE,  # 4.6d1: the Admin's reason for cancelling (staff text, 500 characters)
    },
    "events.EventConfigVersion": {"snapshot": JSON, "reason": FREE},
    "events.EventOption": {"title": FREE},
    "events.ScheduleSlot": {"venue": FREE, "note": FREE},
    "events.EventStaffAssignment": {"kind": FIXED},
    "events.EventSlugAlias": {"slug": FIXED},
    "notifications.EmailLog": {**dict.fromkeys(EMAIL_FIXED, FIXED), **dict.fromkeys(EMAIL_FREE, FREE)},
    # 4.7a (deliberate addition, plan §12.1): the template text columns. A version holds placeholders, never a
    # rendered email, so a minted credential must not appear in any of them (FR-DATA-25, FR-DATA-29).
    "notifications.EmailTemplateVersion": {
        "template_key": FIXED,
        "subject": FREE,
        "body": FREE,
        "reason": FREE,
    },
    # 4.2a (deliberate addition, plan §12.1): the content tables. Names, titles, biographies, questions,
    # answers, categories, links and tier descriptions are Admin-entered free text; `kind`, the generated
    # image name, its content type and its SHA-256 are fixed-vocabulary or format-checked values; the keyword
    # list is JSON. The image bytes (`data`) are a BinaryField: not text, so not swept.
    "content.SponsorTier": {"name": FREE, "description": FREE},
    "content.Sponsor": {"name": FREE, "website_url": FREE},
    "content.Speaker": {
        "kind": FIXED,
        "name": FREE,
        "title": FREE,
        "organisation": FREE,
        "biography": FREE,
        "session_title": FREE,
    },
    "content.FaqEntry": {"question": FREE, "answer": FREE, "keywords": JSON, "category": FREE},
    "content.ContentImage": {"name": FIXED, "content_type": FIXED, "sha256": FIXED},
    # 4.4a (deliberate addition, plan §12.2): the ledger's text columns. References, types, directions, the
    # idempotency key, source references, actor type, kind and state are fixed-vocabulary or format-checked
    # values (CHECK constraints); only the staff reason is free text.
    "ledger.LedgerEntry": {
        "ref": FIXED,
        "type": FIXED,
        "direction": FIXED,
        "idempotency_key": FIXED,
        "source_type": FIXED,
        "source_id": FIXED,
        "actor_type": FIXED,
        "reason": FREE,
    },
    # 4.6a1 (deliberate addition, plan section 14.3): the registration records. Every text column is a
    # reference, a state, a code or a format-checked key (CHECK constraints); none holds free text.
    "registrations.RegistrationOrder": {
        "ref": FIXED,
        "state": FIXED,
        "request_key": FIXED,
        "request_hash": FIXED,
    },
    "registrations.CapacityReservation": {"state": FIXED, "release_reason": FIXED},
    # Deliberate change (4.6c1 plan 13.4): `held_reason` is a CHECK-bound code; `Team.name` is the
    # leader's free text; a slot's `held_sap_id` is a personal key (digits only, purged at every terminal
    # state) and is swept as free text so a planted value found anywhere else is caught.
    # Deliberate change (4.6b1a, plan 13.4): + qr_token (a 26-character Crockford token a CHECK fixes; the
    # payload is signed and never stored).
    "registrations.Registration": {
        "ref": FIXED,
        "state": FIXED,
        "void_reason": FIXED,
        "held_reason": FIXED,
        "qr_token": FIXED,
        "cancellation_reason": FREE,  # 4.6d1: the Admin's reason (staff text, 500 characters)
    },
    "registrations.Team": {"ref": FIXED, "name": FREE, "participant_type": FIXED},
    "registrations.TeamMembership": {
        "ref": FIXED,
        "role": FIXED,
        "state": FIXED,
        "held_sap_id": FREE,
        "expire_reason": FIXED,
    },
    "registrations.OrderLineItem": {"participation_mode": FIXED},
    "registrations.RegistrationReviewFlag": {
        "ref": FIXED,
        "changed_fields": FIXED,
        "reasons": FREE,
        "state": FIXED,
        "resolution_reason": FREE,
    },
    # 4.6e (deliberate addition, plan section 12): the attendance record. The reference, method, key reason
    # and session hash are CHECK-bound fixed values; `reason` is the staff member's own free text (ED-C1),
    # `device_label` the desk's own label.
    "attendance.AttendanceRecord": {
        "ref": FIXED,
        "method": FIXED,
        "key_reason": FIXED,
        "reason": FREE,
        "staff_session_id": FIXED,
        "device_label": FREE,
    },
    # 4.6f (deliberate addition, plan section 12): results. References, the mode, the rewarded positions
    # and the
    # reason strings: the reasons and notes are the staff member's own free text (ED-C1, no personal data).
    "results.EventResult": {"ref": FIXED, "participation_mode": FIXED, "notes": FREE, "reason": FREE},
    "results.EventFinalisation": {
        "ref": FIXED,
        "rewarded_positions": FIXED,
        "reason": FREE,
        "reversal_reason": FREE,
    },
    "registrations.OrderPayment": {"target_type": FIXED},  # the order-payment link (a CHECK fixes it)
    "registrations.OrderStateChange": {
        "from_state": FIXED,
        "to_state": FIXED,
        "cause": FIXED,
        "actor_type": FIXED,
    },
    "ledger.Hold": {"ref": FIXED, "kind": FIXED, "state": FIXED, "source_type": FIXED, "source_id": FIXED},
    # 4.4b (deliberate addition, plan section 11.3): the two request tables. References, kinds, directions,
    # states, the role at request, the Idempotency-Key and its hash are fixed-vocabulary or format-checked
    # values (CHECK constraints); the staff reason and the decision reason are free text.
    "ledger.AdjustmentRequest": {
        "ref": FIXED,
        "kind": FIXED,
        "direction": FIXED,
        "state": FIXED,
        "requested_role": FIXED,
        "request_key": FIXED,
        "request_hash": FIXED,
        "reason": FREE,
        "decision_reason": FREE,
    },
    # 4.11b (deliberate addition, plan section 2): the expiry cohorts and runs. References, the participant
    # type, kinds, states, the Idempotency-Key and its hash are fixed-vocabulary or format-checked
    # values (CHECK
    # constraints); a cohort name and the Admin's reason are free text.
    "ledger.ExpiryCohort": {"ref": FIXED, "name": FREE, "participant_type": FIXED},
    "ledger.ExpiryRun": {
        "ref": FIXED,
        "kind": FIXED,
        "state": FIXED,
        "reason": FREE,
        "request_key": FIXED,
        "request_hash": FIXED,
    },
    "ledger.ReversalRequest": {
        "ref": FIXED,
        "state": FIXED,
        "requested_role": FIXED,
        "request_key": FIXED,
        "request_hash": FIXED,
        "reason": FREE,
        "decision_reason": FREE,
        "gateway_reason": FIXED,
        "evidence_ref": FIXED,
    },
    # 4.12a (deliberate addition, plan section 13.2): the redemption tables. References, states, kinds, the
    # redemption code, the QR token, keys and hashes are fixed-vocabulary or format-checked values (CHECK
    # constraints); names, places, hours, descriptions and staff reasons are free text.
    "redemption.Vendor": {
        "ref": FIXED,
        "stall_name": FREE,
        "location": FREE,
        "operating_hours": FREE,
        "state": FIXED,
        "qr_token": FIXED,
    },
    "redemption.InventoryItem": {
        "ref": FIXED,
        "name": FREE,
        "description": FREE,
        "category": FIXED,
        "stock_scope": FIXED,
    },
    "redemption.Allocation": {"item_scope": FIXED},
    "redemption.Redemption": {
        "ref": FIXED,
        "code": FIXED,
        "state": FIXED,
        "confirm_method": FIXED,
        "start_key": FIXED,
        "start_hash": FIXED,
        "confirm_key": FIXED,
    },
    "redemption.StockMovement": {
        "ref": FIXED,
        "item_scope": FIXED,
        "kind": FIXED,
        "direction": FIXED,
        "reason": FREE,
        "actor_type": FIXED,
        "request_key": FIXED,
        "request_hash": FIXED,
    },
    "redemption.StallOperator": {
        "ref": FIXED,
        "assign_reason": FREE,
        "end_reason": FREE,
    },
    # 4.5 (deliberate addition, plan section 12.2, TD-38 pattern): the payment tables. Every text column is a
    # vocabulary, a format-checked reference or a gateway identifier (CHECK constraints): none is free
    # text, and
    # a gateway id or the webhook's signature header is not a credential of ours. The history `reason` is a
    # code (`^[A-Z_]*$`). The raw payload is a BinaryField, which the column scan does not read.
    "payments.Payment": {
        "ref": FIXED,
        "flow": FIXED,
        "target_type": FIXED,
        "currency": FIXED,
        "state": FIXED,
        "provider": FIXED,
        "gateway_order_id": FIXED,
        "gateway_payment_id": FIXED,
        "gateway_signature": FIXED,
        "deadline_source": FIXED,
        "terminal_reason": FIXED,
        "applied_outcome": FIXED,
        "applied_reason": FIXED,
    },
    "payments.PaymentHistory": {"from_state": FIXED, "to_state": FIXED, "source": FIXED, "reason": FIXED},
    "payments.WebhookReceipt": {
        "provider": FIXED,
        "event_key": FIXED,
        "event_kind": FIXED,
        "gateway_order_id": FIXED,
        "gateway_payment_id": FIXED,
        "payment_ref": FIXED,
        "currency": FIXED,
        "body_sha256": FIXED,
        "signature": FIXED,
        "source": FIXED,
        "outcome": FIXED,
    },
    "idempotency.IdempotencyRecord": {
        "scope": FIXED,
        "key": FIXED,
        "request_hash": FIXED,
        "state": FIXED,
        "resource_ref": FIXED,
        "response": JSON,
    },
    # 4.10 (deliberate addition, plan section 11.3): the prediction tables. References, states, the resolution
    # kind, the Idempotency-Key and its hash are fixed-vocabulary or format-checked
    # values (CHECK
    # constraints);
    # the Admin's question, description, outcome labels and resolution reason are free text.
    "predictions.Market": {
        "ref": FIXED,
        "state": FIXED,
        "resolution": FIXED,
        "question": FREE,
        "description": FREE,
        "resolution_reason": FREE,
    },
    "predictions.Outcome": {"label": FREE},
    "predictions.Stake": {"ref": FIXED, "state": FIXED, "request_key": FIXED, "request_hash": FIXED},
    # 4.13a (deliberate addition, plan section 13.3; TD-38 pattern): the accommodation tables. References,
    # states,
    # codes, kinds and answers are fixed-vocabulary or format-checked values; labels, instructions, reasons
    # and
    # the welfare declaration (names, relationships, numbers, descriptions) are free text. PR #4's hostel
    # request joins the sweep with the app.
    "accommodation.HostelRequest": {
        "gender": FIXED,
        "room_type": FIXED,
        "arrival": FIXED,
        "travel_mode": FIXED,
        "travelling_from": FREE,
        "emergency_name": FREE,
        "emergency_relation": FREE,
        "emergency_phone": FREE,
        "food": FIXED,
        "medical": FREE,
        "accessibility": FREE,
        "roommates": FREE,
        "status": FIXED,
        "decision_note": FREE,
    },
    "accommodation.Settings": {
        "intake_mode": FIXED,
        "instructions": FREE,
        "privacy_approval_ref": FREE,
        "eligible_campus_ids": JSON,  # 4.13d: campus ids
    },
    "accommodation.GenderOption": {"code": FIXED, "label": FREE},
    "accommodation.ParticipantGender": {"source": FIXED},
    "accommodation.AccommodationPreference": {"answer": FIXED},
    "accommodation.Application": {"ref": FIXED, "state": FIXED, "rejection_reason": FREE},
    "accommodation.Occupant": {"gender_code": FIXED, "identity_kind": FIXED},
    "accommodation.ApplicationPayment": {"target_type": FIXED},
    "accommodation.WelfareAccessNote": {"note": FREE},  # review M-4: a short free-text reason
    # 4.13e (ED-C51): the cash record. `reason` and the two names are short free text typed by an Admin.
    "accommodation.CashEntry": {
        "ref": FIXED,
        "kind": FIXED,
        "status": FIXED,
        "warden_name": FREE,
        "responsible_name": FREE,
        "reason": FREE,
    },
    "accommodation.CashEvent": {"event": FIXED, "reason": FREE},
    "accommodation.OccupantWelfare": {
        "medical_status": FIXED,
        "medical_description": FREE,
        "accessibility_status": FIXED,
        "accessibility_description": FREE,
        "contact_name": FREE,
        "contact_relationship": FREE,
        "contact_phone": FREE,
        "travelling_from": FREE,
    },
    # 4.11a (deliberate addition, plan section 13.3, TD-38 pattern): the top-up tables. Every text column is a
    # format-checked reference or a fixed vocabulary (CHECK constraints): none is free text.
    "topups.TopUp": {"ref": FIXED, "state": FIXED, "close_reason": FIXED},
    "topups.TopUpPayment": {"target_type": FIXED},
    # 4.7b1 (deliberate addition, plan 12): announcements and their one dispatch. The reference, severity,
    # audience and state are fixed vocabulary or format-checked values; the Admin's title, body and unpublish
    # reason are free text (the dispatch's snapshot copies title and body).
    "content.Announcement": {
        "ref": FIXED,
        "title": FREE,
        "body": FREE,
        "severity": FIXED,
        "unpublish_reason": FREE,
    },
    "content.AnnouncementDispatch": {
        "title": FREE,
        "body": FREE,
        "severity": FIXED,
        "audience": FIXED,
        "state": FIXED,
    },
    # 4.8a (deliberate addition, plan A.12, TD-38 pattern): the SideQuest tables. References, states and
    # codes are format-checked or fixed vocabulary; titles, labels, reasons and the external platform handle
    # are staff-typed free text (a handle is a platform username, never a credential); the snapshot is JSON
    # of changed settings.
    "sidequest.ConfigVersion": {"area": FIXED, "snapshot": FREE},
    "challenges.ChallengePool": {"ref": FIXED, "name": FREE, "state": FIXED, "rejection_reason": FREE},
    "challenges.ChallengeDefinition": {
        "ref": FIXED,
        "name": FREE,
        "description": FREE,
        "failure_conditions": FREE,
        "eligibility_rules": FREE,
        "verification_method": FIXED,
    },
    "challenges.ChallengePoolVersion": {"snapshot": FREE},
    "sidequest.QuestActivity": {"quest_type": FIXED, "title": FREE},
    "sidequest.DifficultyTier": {"code": FIXED, "label": FREE},
    "sidequest.Terminal": {"code": FREE, "label": FREE, "status": FIXED},
    "sidequest.LabSession": {"ref": FIXED, "label": FREE},
    "sidequest.AttemptLimitRule": {
        "dimension": FIXED,
        "state": FIXED,
        "proposal_reason": FREE,
        "decision_reason": FREE,
    },
    "sidequest.AttemptOverride": {"state": FIXED, "reason": FREE, "decision_reason": FREE},
    "sidequest.ExternalHandle": {"handle": FREE},
    "sidequest.LabCheckIn": {"ref": FIXED},
    "sidequest.Attempt": {
        "ref": FIXED,
        "state": FIXED,
        "external_handle": FREE,
        "retro_reason": FREE,
        # 4.8b: the terminal the file reported and the platform's own result id come from a staff-prepared
        # file (free text); the review reasons are fixed codes (`THRESHOLD_NOT_MET:<field>` included).
        "terminal_reported": FREE,
        "external_result_id": FREE,
        "review_reason": FIXED,
        "review_reasons": FIXED,
        # 4.8c: review decision is fixed vocabulary; review notes are staff free text.
        "review_decision": FIXED,
        "review_notes": FREE,
        # 4.8e: Mystery Quest fields on Attempt (`answer_submitted` is an HMAC hex digest).
        "activity_kind": FIXED,
        "verification_method": FIXED,
        "answer_submitted": FIXED,
    },
    # 4.8c (deliberate addition, plan C.2, TD-38 pattern): review, flags, notes, reversals due. Refs,
    # observations, kinds and decisions are fixed-vocabulary or format-checked; staff reasons/notes are FREE.
    "sidequest.ProctorFlag": {
        "ref": FIXED,
        "observation": FIXED,
        "reason": FREE,
        "recommended_outcome": FIXED,
        "terminal_code": FREE,
    },
    "sidequest.FlagResolution": {"kind": FIXED, "decision": FIXED, "reason": FREE},
    "sidequest.ReversalDue": {
        "ref": FIXED,
        "reason": FREE,
        "reversal_request_ref": FIXED,
        "waive_reason": FREE,
    },
    "sidequest.ReversalRejectionWaiver": {"request_ref": FIXED, "reason": FREE},  # 4.14c
    "sidequest.AttemptNote": {"kind": FIXED, "text": FREE},
    "sidequest.ReviewDecision": {
        "decision": FIXED,
        "reason_code": FIXED,
        "notes": FREE,
        "threshold_unmet": FIXED,
    },
    # 4.8b (deliberate addition, plan B.12, TD-38 pattern): the stored file and the result import tables. The
    # references, purposes, hashes, outcomes and check codes are format-checked or fixed vocabulary; the
    # storage name is system generated; every value copied from a staff-prepared workbook (handle,
    # identifiers, event, tier, terminal, platform result id) and the display file name and the bind
    # reason are free text.
    "files.StoredFile": {
        "ref": FIXED,
        "purpose": FIXED,
        "storage_name": FIXED,
        "detected_type": FIXED,
        "sha256": FIXED,
    },
    "sidequest.ResultFile": {
        "ref": FIXED,
        "sha256": FIXED,
        "source_kind": FIXED,
        "original_filename_display": FREE,
    },
    "sidequest.ResultRow": {
        "outcome": FIXED,
        "check_failed": FIXED,
        "message": FIXED,
        "unique_user_id": FREE,
        "sap_id": FREE,
        "handle": FREE,
        "event_ref": FREE,
        "tier_code": FREE,
        "external_result_id": FREE,
        "terminal_code": FREE,
        "bind_reason": FREE,
    },
    # 4.8d (deliberate addition, plan §1.12, TD-38 pattern): leaderboard configs, day settlements, standings.
    "sidequest.LeaderboardConfig": {
        "ref": FIXED,
        "scope": FIXED,
        "tie_breaker": FIXED,
        "tie_payout": FIXED,
    },
    "sidequest.DaySettlement": {
        "ref": FIXED,
        "settled_mode": FIXED,
        "reason": FREE,
        "config_snapshot": JSON,
    },
    "sidequest.BoardStanding": {
        "scope": FIXED,
    },
    # 4.9b: the challenge outbox and the assignment. `terms_snapshot` is a copy of the Admin's definition.
    "challenges.ChallengeTrigger": {"state": FIXED, "skip_reason": FIXED},
    "challenges.ChallengeAssignment": {
        "ref": FIXED,
        "state": FIXED,
        "terms_snapshot": JSON,
        "failure_reason": FIXED,
        "reward_blocked_reason": FIXED,
        "evidence_ref": FIXED,
        "verification_reason": FREE,
    },
    # 4.9c: the condition signal holds codes only.
    "challenges.ChallengeConditionSignal": {"cause": FIXED, "state": FIXED},
    # 4.8e (deliberate addition, plan §2.12, TD-38 pattern): Mystery Quest configs & immutable snapshots.
    "sidequest.MysteryQuestConfig": {
        "ref": FIXED,
        "title": FREE,
        "description": FREE,
        "eligibility_rules": JSON,
        "completion_rules": JSON,
        "evidence_constraints": JSON,
        "activity_kind": FIXED,
        "verification_method": FIXED,
        "expected_answer_digest": FIXED,
        "state": FIXED,
        "rejection_reason": FREE,
    },
    "sidequest.MysteryQuestConfigVersion": {
        "snapshot": JSON,
    },
}
# 4.3, TD-38 pattern: "events" joins the swept apps; 4.2a (plan §12.1): so does "content".
# 4.4a (plan §12.2): so does "ledger".
PROJECT_APP_LABELS = (
    "core",
    "accounts",
    "audit",
    "festival",
    "events",
    "content",
    "access",
    "notifications",
    "ledger",
    "registrations",
    "attendance",  # 4.6e (plan section 12)
    "results",  # 4.6f (plan section 12)
    "redemption",  # 4.12a (plan section 13.2)
    "sidequest",  # 4.8a (plan A.12)
    "files",  # 4.8b (plan B.12)
    "payments",
    "idempotency",
    "predictions",
    "accommodation",  # 4.13a (plan section 13.3)
    "topups",  # 4.11a (deliberate addition, plan section 13.3)
    "challenges",  # 4.9a
)
LABEL_COLUMN = {"audit.AuditLog": "action", "notifications.EmailLog": "template"}  # row label in a report

TEXT_FIELD_TYPES = (
    models.CharField,
    models.TextField,
    models.JSONField,
    models.FileField,
    models.FilePathField,
)

ISO_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]")
CODE_IN_EMAIL = re.compile(r"code is: (\d{6})")
TOKEN_IN_EMAIL = re.compile(r"[?&]token=([A-Za-z0-9_-]+)")


@functools.lru_cache(maxsize=512)
def _word(secret: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![0-9A-Za-z_.\-]){re.escape(secret)}(?![0-9A-Za-z_])(?!\.\d)")


def contains(secret: str, text: str) -> bool:
    """Whether `secret` appears in free `text` under the matching rules in the module docstring."""
    if len(secret) >= LONG:
        return secret in text
    return bool(_word(secret).search(text))


def leaves(value) -> list[str]:
    """Every key and scalar value of a JSON structure as a string."""
    if isinstance(value, dict):
        return [leaf for k, v in value.items() for leaf in (*leaves(k), *leaves(v))]
    if isinstance(value, list | tuple):
        return [leaf for v in value for leaf in leaves(v)]
    return [str(value)]


def free_text_hits(secret: str, texts, *, json_leaves: bool = False) -> bool:
    """Free text: containment for a long secret, whole-token for a short one. Only when the texts are JSON
    leaves (`json_leaves=True`) is a value that looks like an ISO timestamp skipped for a short secret."""
    for text in texts:
        if len(secret) >= LONG:
            if secret in text:
                return True
        elif not (json_leaves and ISO_TIMESTAMP.match(text)) and contains(secret, text):
            return True
    return False


def column_hits(secret: str, kind: str, value) -> bool:
    """Whether `secret` appears in one stored value of a column of the given classification."""
    if value is None:
        return False
    if kind in (JSON, SESSION):
        found = leaves(value)
        return free_text_hits(secret, found, json_leaves=True) or any(leaf == secret for leaf in found)
    text = str(value)
    if kind == HMAC and HEX64.fullmatch(text) and text != secret:
        return False  # a proven HMAC (it cannot equal the plaintext it was made from)
    if kind in (FIXED, HMAC):
        return secret in text if len(secret) >= LONG else text == secret
    return free_text_hits(secret, [text])


def row_hits(secrets, label: str, row: dict, kinds: dict[str, str]) -> list[str]:
    """Credential leaks in one database row (`row`: column -> value; `kinds`: column -> class). Messages never
    contain the secret."""
    return [
        f"{label}.{column}: a credential of length {len(secret)} appears"
        for secret in sorted(secrets)
        for column, kind in kinds.items()
        if column in row and column_hits(secret, kind, row[column])
    ]


def model_label(model) -> str:
    return f"{model._meta.app_label}.{model.__name__}"


def decoded_session_rows(rows: list[dict]) -> list[dict]:
    """`session_data` replaced by the decoded payload (through the session engine's own serializer)."""
    from apps.accounts.models import AccountSession

    store = AccountSession.get_session_store_class()()
    return [{**row, "session_data": store.decode(row["session_data"])} for row in rows]


def model_hits(secrets, model) -> list[str]:
    """Credential leaks across every row of one classified model."""
    label = model_label(model)
    kinds = CLASSIFICATION[label]
    rows = list(model.objects.values("pk", *kinds))
    if label == "accounts.AccountSession":
        rows = decoded_session_rows(rows)
    column = LABEL_COLUMN.get(label, "pk")
    hits = []
    for row in rows:
        hits += row_hits(secrets, f"{model.__name__}[{row[column]}]", row, kinds)
    return hits


def classified_models() -> list:
    """The model classes the sweep reads (every project model that has a classification)."""
    from django.apps import apps

    return [m for m in apps.get_models() if model_label(m) in CLASSIFICATION]


def all_model_hits(secrets) -> list[str]:
    return [hit for model in classified_models() for hit in model_hits(secrets, model)]


def audit_hits(secrets) -> list[str]:
    """Credential leaks across every AuditLog row (FR-RBAC-14m)."""
    from apps.audit.models import AuditLog

    return model_hits(secrets, AuditLog)


def email_hits(secrets) -> list[str]:
    from apps.notifications.models import EmailLog

    return model_hits(secrets, EmailLog)


def text_columns(model) -> set[str]:
    """The text/JSON columns of a model (what the sweep must classify)."""
    return {
        f.name
        for f in model._meta.concrete_fields
        if isinstance(getattr(f, "output_field", f), TEXT_FIELD_TYPES)
    }


def project_models() -> list:
    from django.apps import apps

    return [m for m in apps.get_models() if m._meta.app_label in PROJECT_APP_LABELS]


def classification_problems(table: dict[str, dict[str, str]] | None = None) -> list[str]:
    """Every disagreement between the classification table and the project's models: a text/JSON column that
    is not classified, a classified column the model no longer has, a classified model that does not exist,
    or an unknown classification kind. Empty when the sweep reads exactly what the models store."""
    table = CLASSIFICATION if table is None else table
    found = {model_label(m): text_columns(m) for m in project_models()}
    problems = []
    for label, columns in found.items():
        classified = set(table.get(label, {}))
        problems += [
            f"{label}.{c}: a text column the sweep does not classify" for c in sorted(columns - classified)
        ]
        problems += [
            f"{label}.{c}: classified, but the model has no such text column"
            for c in sorted(classified - columns)
        ]
    problems += [f"{label}: classified, but no such project model" for label in table if label not in found]
    problems += [
        f"{label}.{column}: unknown kind {kind!r}"
        for label, kinds in table.items()
        for column, kind in kinds.items()
        if kind not in (FIXED, FREE, JSON, HMAC, SESSION)
    ]
    return problems


class _ListHandler(logging.Handler):
    def __init__(self, sink: list[str]) -> None:
        super().__init__()
        self.sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        self.sink.append(self.format(record))


@dataclass
class Sweep:
    secrets: dict[str, set[str]] = field(default_factory=dict)  # value -> kinds
    exchanges: list[tuple[str, str, str]] = field(default_factory=list)  # (method, path, body text)
    headers: list[tuple[str, str, str, str]] = field(default_factory=list)  # (method, path, what, value)
    log_lines: list[str] = field(default_factory=list)
    _outbox_seen: int = 0
    _handler: logging.Handler | None = None

    # --- collection ------------------------------------------------------------------------------
    def add(self, value, kind: str) -> None:
        if isinstance(value, str) and value:
            self.secrets.setdefault(value, set()).add(kind)

    def note_request(self, body) -> None:
        """A JSON request body (bytes, str, dict) the test is sending."""
        try:
            data = json.loads(body) if isinstance(body, bytes | str) else body
        except (ValueError, TypeError):
            return
        self._collect_sent(data)

    def _collect_sent(self, data) -> None:
        if isinstance(data, dict):
            for key, value in data.items():
                kind = SENT_KEYS.get(key)
                if kind and isinstance(value, str):
                    if (kind == "otp" and re.fullmatch(r"\d{6}", value)) or (
                        kind != "otp" and len(value) >= MIN_TRACKED
                    ):
                        self.add(value, kind)
                else:
                    self._collect_sent(value)
        elif isinstance(data, list):
            for item in data:
                self._collect_sent(item)

    def note_exchange(self, method: str, path: str, content: bytes) -> None:
        self.exchanges.append((method.upper(), path, content.decode("utf-8", "replace")))

    def note_response(self, method: str, path: str, response) -> None:
        """A whole response from the test client: the body (a streaming body is read once and put back, so the
        test can still iterate it), every header, and every cookie value."""
        if getattr(response, "streaming", False):
            chunks = list(response.streaming_content)
            response.streaming_content = chunks
            self.note_exchange(method, path, b"".join(chunks))
        elif hasattr(response, "content"):
            self.note_exchange(method, path, response.content)
        for name, value in response.items():
            self.headers.append((method.upper(), path, f"header {name}", str(value)))
        for name, morsel in response.cookies.items():
            self.headers.append((method.upper(), path, f"cookie {name}", morsel.value))

    def scan_outbox(self) -> None:
        from django.core import mail

        for message in mail.outbox[self._outbox_seen :]:
            for code in CODE_IN_EMAIL.findall(message.body):
                self.add(code, "otp")
            for token in TOKEN_IN_EMAIL.findall(message.body):
                self.add(token, "setup_token")
        self._outbox_seen = len(mail.outbox)

    # --- logging ---------------------------------------------------------------------------------
    def attach_logging(self) -> None:
        handler = _ListHandler(self.log_lines)
        handler.addFilter(RedactSecretsFilter())  # the project's real redaction, then its real format
        handler.setFormatter(logging.Formatter(settings.LOGGING["formatters"]["plain"]["format"]))
        logging.getLogger().addHandler(handler)
        self._handler = handler

    def detach_logging(self) -> None:
        if self._handler is not None:
            logging.getLogger().removeHandler(self._handler)
            self._handler = None

    # --- checks ----------------------------------------------------------------------------------
    def _allowed(self, secret: str, method: str, path: str) -> bool:
        kinds = self.secrets[secret]
        return any(k in kinds and m == method and rx.match(path) for k, m, rx in RESPONSE_ALLOWLIST)

    def log_violations(self) -> list[str]:
        return [
            f"log line {i}: a credential of length {len(secret)} appears after redaction"
            for i, line in enumerate(self.log_lines)
            for secret in sorted(self.secrets)
            if contains(secret, line)
        ]

    def response_violations(self) -> list[str]:
        hits = []
        for method, path, text in self.exchanges:
            try:
                texts, as_json = leaves(json.loads(text)), True
            except ValueError:
                texts, as_json = [text], False
            for secret in sorted(self.secrets):
                if free_text_hits(secret, texts, json_leaves=as_json) and not self._allowed(
                    secret, method, path
                ):
                    hits.append(f"response to {method} {path}: a credential of length {len(secret)} appears")
        for method, path, what, value in self.headers:  # no header or cookie may carry a credential
            hits += [
                f"response {what} of {method} {path}: a credential of length {len(secret)} appears"
                for secret in sorted(self.secrets)
                if free_text_hits(secret, [value])
            ]
        return hits

    def database_violations(self) -> list[str]:
        if not self.secrets:
            return []
        if connection.in_atomic_block and connection.needs_rollback:
            return [
                "database not swept: the test's transaction is aborted (needs_rollback), so it cannot be read"
            ]
        return all_model_hits(self.secrets)

    def violations(self, *, database: bool = True) -> list[str]:
        self.scan_outbox()
        found = self.log_violations() + self.response_violations()
        return found + (self.database_violations() if database else [])
