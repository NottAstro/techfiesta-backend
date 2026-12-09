# Phase 2 — Task 12 Implementation Plan: Profile (DRAFT for CP-0)

**Status:** **Draft, 2026-12-09. Not approved; nothing is implemented.** Prepared by the architect agent during the overnight mission. Implementation needs owner approval at CP-0 (decisions P-1 to P-10 below), and Task 10 acceptance first, because this task extends the SD-81 worker rule and the SD-87 integrity mapping.
**Committee status (2026-12-09, autonomous run; not owner-approved):** this draft was reviewed by the specialist committee. The resolutions are in `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3 (C-13, as amended in §3.2) and are summarised in §6 below. Implementation proceeds on them. P-2 and P-3 still need the owner (OD-38) and are built on the interim choices noted in §6. The owner decided P-7 on 2026-12-09, after audit finding AUD-01: field names only (SD-88).
**Labels:** [SRS] SRS v1.4 · [A: id] approved decision · [C] existing convention · [P] proposal needing the owner.

## 1. Scope
- **FR-TEAM-50 [SRS]:** a participant must be able to edit their own profile. Changes to email or SAP ID must require OTP re-verification before taking effect. AT-ACC-15: a participant changes their email, and the change needs fresh OTP verification before it takes effect. Target: **Tested**.
- **FR-TEAM-52 [SRS]:** name, campus, programme and year changes propagate to team rosters and staff lookups immediately, and are audited.
  - Staff lookups read `Account` live. Rosters arrive in Phase 4.6.
  - Target: **Partial**: its tests stay at infrastructure scope until rosters exist (P-9).
- **FR-TEAM-51:** stays **Pending**; it needs registrations, which arrive in Phase 4.6.
- **No migration:** `PendingProfileChange` (accounts 0003), `OtpPurpose.SAP_CHANGE` and the `PROFILE_OTP` template already exist [A: TB-29, OD-28].

## 2. API contract
**`PATCH /api/auth/profile`.** The URL name is `auth-profile` [A: SD-26]. Other methods get 405.

| Field (Team A name) | Who | How it applies |
|---|---|---|
| `name`, `phone`, `program`, `year` | participants | applied at once and audited [SRS FR-TEAM-52] |
| `campus` | NMIMS only | applied at once; active list only, "Other" refused [A: SD-54 interim; OD-14 open] |
| `email` | participants | held until an `EMAIL_CHANGE` OTP sent to the **new** address [A: OD-28] |
| `sap` | NMIMS only | held until a `SAP_CHANGE` OTP sent to the **registered** address [A: OD-28] |
| `institution`, `city` | external | **P-3** |
| anything else | — | refused "This field is not accepted." [C] |

- **Response:** 200 `{ok, account, pending: [{field, purpose, value}]}` (shape: P-10).
- **Errors:** existing codes only.
  - 400 `VALIDATION_FAILED`, including email or SAP already taken (FR-TEAM-7).
  - 401 / 403, including the gate's state codes.
  - 429 `RATE_LIMITED`, or 503 when the cache is unavailable.

**Confirmation: `POST /api/auth/otp/verify`** with `{purpose: EMAIL_CHANGE | SAP_CHANGE, otp}`, signed in [A: OD-28].
- The account comes from the session.
- Errors: `OTP_INVALID`, `OTP_EXPIRED`, `OTP_PURPOSE_MISMATCH`, `RATE_LIMITED`, or `VALIDATION_FAILED` when the value was taken meanwhile.

## 3. Design (new `backend/apps/accounts/services/profile.py`)
**`update_profile`**, one transaction:
1. Lock the account row and re-check its state.
2. Apply the direct fields, with one `identity.profile_changed` audit record.
3. For each held field:
   - supersede the live `PendingProfileChange`;
   - **consume the live OTP for that purpose** (security-required: an OTP already sent for an earlier value must not confirm a later one);
   - insert the pending change;
   - `queue_email(PROFILE_OTP, purpose, recipient)`;
   - write `identity.otp_issued` with no value.
- No advisory lock: this never changes active-Admin membership.
- Lock order: account → PendingProfileChange → EmailOtp → EmailLog → AuditLog.

**`confirm_change`:**
1. Check the OTP outside any transaction, so failures always count [SD-62 pattern].
2. Then one transaction:
   - lock the account and the pending change;
   - consume the OTP conditionally;
   - re-check uniqueness;
   - apply the value;
   - audit `otp_verified` and `profile_changed` under one correlation id.
3. An `IntegrityError` maps by constraint name [A: SD-87].

**Worker:** `PROFILE_OTP` becomes current only when all of these hold (replaces SD-81's "never"):
- the row is the newest for its purpose;
- the account is `ACTIVE` with security state `NONE`;
- a live `PendingProfileChange` exists;
- the recipient is the new address (email change) or the registered address (SAP change).

**Effects:**
- Sessions are not ended (NFR-SEC-2 does not list profile changes).
- Login and reset use the new email or SAP ID immediately after confirmation.
- The Unique User ID never changes (FR-TEAM-18).

## 4. Owner decisions needed at CP-0 [P]
| # | Gap | Options | Recommendation |
|---|---|---|---|
| P-1 | Staff profile editing (FR-TEAM-50 says "participant") | a) participants only, 403 for staff · b) staff edit name and phone · c) staff edit everything | a |
| P-2 | Email or SAP change while `PENDING_OTP` / `PENDING_APPROVAL` / `REJECTED` | a) `ACTIVE` only; pending states may change direct fields only · b) add `auth-otp-verify` to the OD-12 allowlist | a |
| P-3 | External `institution` / `city`, which the Admin checked against the ID card (FR-TEAM-11) | a) not self-editable · b) editable and audited | a |
| P-4 | A hijacked session changes the email and then resets the password | a) require the `current` password for email or SAP changes · b) also notify the old address (new template) · c) neither | a now; b later |
| P-5 | Credential emails queued for the old address after an email change | cancel them and retire the live reset OTP and token at confirmation (like SD-81) | yes |
| P-6 | Pending-change lifecycle | a second request supersedes the first; an expired OTP makes the pending change inert; suspension already consumes OTPs (SD-80) | as stated |
| P-7 | Audit content | a) before and after values (SD-36 shape) · b) field names only | a |
| P-8 | A no-op PATCH, a value equal to the current one, enumeration of taken values | refuse `VALIDATION_FAILED`; count the OTP request before the uniqueness check | yes |
| P-9 | FR-TEAM-52 has no SRS acceptance test | mark its tests `scope="infrastructure"` until Phase 4.6 rosters exist (no HELD_PARTIAL entry needed; code review N7) | yes |
| P-10 | Exact `pending` and confirmation shapes | as in §2 | yes |

Also confirm:
- Campus editing under the SD-54 interim, tested with test-only campuses (SD-13).
- Email and SAP may change in one request, each confirmed independently.

Related gap outside this task: OD-37.

## 5. Tests and checkpoints
| File | Cases | IDs |
|---|---|---|
| `tests/accounts/test_profile.py` | direct fields applied and audited; validation; unknown and read-only fields; NMIMS and external rules; P-1 / P-2 / P-3 access; gate states; no-op; CSRF | FR-TEAM-50, FR-TEAM-52 |
| `tests/accounts/test_profile_reverification.py` | AT-ACC-15 end to end; SAP OTP to the registered address; mismatch, expiry, lockout; supersession; value taken at request or at confirmation; sessions kept; P-4, P-5 | AT-ACC-15, FR-TEAM-50, FR-TEAM-15j, NFR-SEC-9 |
| `tests/notifications/test_stale_credential_emails.py` | `PROFILE_OTP` currency rules | SD-81 |
| `tests_committed/test_profile_concurrency.py` | two accounts confirming the same email; a request racing the worker | SD-87 |

| Checkpoint | Content |
|---|---|
| CP-0 | P-1 to P-10, approved by the owner |
| T12-A | direct fields |
| T12-B | pending requests, OTP supersession, worker rule |
| T12-C | confirmation through `otp/verify`, P-5, concurrency |
| T12-D | traceability, docs, verification; stop for acceptance |

Stop if a migration becomes necessary, an approved contract would change, or earlier tests regress.

## 6. Committee resolutions (2026-12-09; supersede §4 where they differ)

| P | Resolution | Status |
|---|---|---|
| P-1 | (a) Participants only. Staff accounts get 403 `FORBIDDEN` | Committee, provisional |
| P-2 | **Interim (a).** `PENDING_OTP`, `PENDING_APPROVAL` and `REJECTED` may change direct fields only, because OD-12 / SD-26 put `auth-profile` on their allowlist. Email and SAP changes are for `ACTIVE` accounts with security state `NONE` only | **Owner decision required** (OD-38), including FR-TEAM-11: should details reviewed by an Admin be frozen while `PENDING_APPROVAL`? |
| P-3 | **Interim (a).** `institution` and `city` are not self-editable | **Owner decision required** (narrows FR-TEAM-50) |
| P-4 | (a) An email or SAP change requires `current`. A wrong one returns 401 `INVALID_CREDENTIALS` on `current` and counts toward `PASSWORD_CHANGE_FAILURES_PER_ACCOUNT` and the address limit | Committee, provisional (beyond the SRS) |
| P-5 | **Extended.** At confirmation, under the account lock: cancel pending credential emails (SD-81 helper); retire the live reset OTP and reset token; retire any live `SAP_CHANGE` OTP and pending change addressed to the old email | Committee, fully supported |
| P-6 | As drafted | Committee |
| P-7 | **Owner decision (2026-12-09, after audit finding AUD-01): (b) field names only** (SD-88). `identity.profile_changed` carries `fields` and, for a held change, `pending_change_id` (and `retired_pending_change_ids` under P-5); no column holds a personal value, old or new. `otp_issued` never carries the OTP or the pending value. *Superseded interim:* (a) before and after values, which the audit found in conflict with NFR-PRIV-3, because audit rows can never be cleared | **Owner decided** |
| P-8 | As drafted | Committee |
| P-9 | As drafted | Committee |
| P-10 | As §2, plus three points: `pending` is always present (`[]` when nothing is pending); each entry is `{field, purpose, value, expires_at}`; `campusOther` is accepted and ignored, as at signup | Committee, provisional |

### Retention note (owner policy open; NFR-PRIV-3)

Recorded with the P-7 decision (2026-12-09). No retention or deletion rule exists, and none was introduced.

- `PendingProfileChange.new_value` holds the requested email or SAP ID in clear text. It is kept after the row is consumed: applied, superseded, retired or refused as taken. Over time it becomes a history of earlier and never-applied values, and sometimes of an address that belongs to someone else.
- `EmailLog.recipient` keeps every address an email was addressed to (FR-CNT-14 requires the recipient to be recorded).
- Both tables are mutable: the runtime role may DELETE from them; only the audit log and the settings history are append-only. `new_value` cannot be blanked (CHECK `accounts_ppc_new_value_not_empty`), so a purge would delete rows rather than clear them.
- The owner decides what the NFR-PRIV-3 purge covers and for how long each of these is kept, together with the stored ID documents and whether `source_address` counts as personal data.

### Confirmation contract (integration review)

`POST /api/auth/otp/verify` takes one of two paths, chosen by an explicit `purpose`.

| `purpose` | Behaviour |
|---|---|
| Absent or `SIGNUP_VERIFICATION` | The existing anonymous path, unchanged. `email` is required |
| `EMAIL_CHANGE` or `SAP_CHANGE` | Requires a signed-in session, otherwise 401 `AUTHENTICATION_REQUIRED`. The account is taken from the session, and an `email` in the body is refused ("This field is not accepted.") |

- **Success:** 200 `{ok, account, pending}`. Sessions are kept.
- **No pending change:** 400 `OTP_INVALID` on `otp`, so the response does not reveal whether a change is pending.

### Database must-haves (database review)

- Consume the OTP conditionally: `UPDATE … WHERE id=<checked> AND consumed_at IS NULL AND expires_at > now()`, with rowcount 1.
- Require `otp.created_at > pending.created_at`.
- Apply the new value inside a savepoint. An `IntegrityError` is then mapped by constraint name (SD-87), and the pending change can be retired cleanly.
