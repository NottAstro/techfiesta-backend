# Phase 2 — Task 9 Implementation Plan: Password Change, Reset, Setup, Credential Issue and Forced Reset

**Status:** **accepted at the Task 9 final review (owner, 2026-12-08; `OPEN_DECISIONS.md` SD-65 to SD-69).** Uncommitted. Task 10 not started.
**Origin:** written 2026-12-08 under the owner's Task 9 authorisation (Task 9 only). No separate CP-0 was requested; implementation decisions not already approved are listed as IMP-17 onward for the owner's review, as in Tasks 4–8.
**Branch:** `phase-2/identity-security` (HEAD `f8bd108`; Tasks 4–8 accepted, uncommitted, SD-45).
**Parent plan:** Phase 2 master plan §5.2, §5.7, §7.1 rows 9–15, §8 Task 9. **Decisions:** OD-30 b, OD-32 a, TB-45, TB-46, TB-41, TB-38, TB-67, I-2, I-6, I-10, I-11, SD-62 (D-1), SD-45–SD-64.

## 1. Order of work

1. **SD-62 / D-1 first.** OTP verification counts failures for an identifier that names no account under an identifier-keyed lock (hashed, per purpose), exactly as an account's failures are counted, and every credential verification is limited per source address. Tests prove known and unknown identifiers behave identically.
2. The remaining Task 9 endpoints, all built on the accepted Task 6 services (`write_password` stays the only password writer).

## 2. Endpoints (SRS §15.2; master plan §7.1)

| # | Endpoint | Access | Behaviour |
|---|---|---|---|
| 9 | `POST /api/auth/password/change` `{current, next}` | Signed in (allowlisted) | OD-30 b: `FORCE_PASSWORD_RESET` → 403 `PASSWORD_CHANGE_REQUIRED` (use the reset). Wrong `current` → 401 `INVALID_CREDENTIALS` on `field: "current"`, counted per account. Success: `write_password(CHANGE)` clears `MUST_CHANGE_PASSWORD`, ends **all** sessions (TB-45) |
| 10 | `POST /api/auth/password/reset/request` `{id}` | Public / allowlisted | Identical 200 body for every identifier, at least 500 ms (TB-46). OTP only to the registered email of an `ACTIVE` account (FR-TEAM-15c, 15n, I-2). Limited per account and per address (FR-TEAM-15l). Audited with outcome (FR-TEAM-15m) |
| 11 | `POST /api/auth/password/reset/verify` `{id, otp}` | Public / allowlisted | `{ok, reset_token, expires_at}`; the OTP is **not** consumed (OD-32 a). OTP errors, cooling-off lock, per-address limit; every attempt audited |
| 12 | `POST /api/auth/password/reset/complete` `{reset_token, new_password, new_password_confirm}` | Public / allowlisted | Mismatch → `PASSWORD_MISMATCH` on `new_password_confirm`, nothing consumed (FR-TEAM-15d). Success: `write_password(RESET)` consumes the token and the reset OTP in one transaction, clears any state (incl. `FORCE_PASSWORD_RESET`), ends every session; no sign-in (FR-TEAM-15f, 15g) |
| 13 | `POST /api/auth/password/setup` `{setup_token, new_password, new_password_confirm}` | Public | Same validation; `write_password(SETUP)` consumes the link; audited `setup_link_consumed`; no sign-in (I-11) |
| 14 | `POST /api/admin/accounts/:id/credential-setup` `{mechanism}` | Admin; staff targets (I-6) | `SETUP_LINK`: `PENDING_PASSWORD_SETUP` (FR-RBAC-14d), previous links invalidated at once (14c), sessions end, link emailed by the worker (TB-47). `TEMPORARY_PASSWORD`: returned once with `Cache-Control: no-store` (14h) |
| 15 | `POST /api/admin/accounts/:id/force-password-reset` `{reason}` | Admin; staff targets | `FORCE_PASSWORD_RESET`, sessions invalidated (14l), audited `forced_reset` with reason. Allowed on the last Admin (TB-69 as amended) |

All unsafe requests need the CSRF token. Errors on `/api/auth/*` keep the TB-38 union shape.

## 3. Implementation decisions (IMP-17 onward; accepted with Task 9, SD-65; IMP-20 and IMP-23 amended by SD-66 and SD-67)

| # | Decision | Basis |
|---|---|---|
| IMP-17 | The per-address limit on credential verification failures (signup and reset OTPs, reset and setup tokens) is its own counter, sized by `login_failures_per_ip` / `login_failure_window_minutes` | SD-62 requires the limit; a new Admin setting would need a migration; failed verification is failed authentication (FR-RBAC-15) |
| IMP-18 | An OTP check for an identifier that names no account runs the same lock as an account's (`OtpLockout`, keyed by the hashed, normalised identifier and the purpose) and answers `OTP_INVALID` | SD-62 |
| IMP-19 | A reset request also counts against the per-account OTP-request limit (TB-54), silently: when it is exhausted no OTP is sent, but the response is unchanged | FR-TEAM-15i (identical responses) with NFR-SEC-9 |
| IMP-20 | A reset is available to any `ACTIVE` account whatever its security state (the SRS refuses by account state only, FR-TEAM-15n); it is the only way to clear `FORCE_PASSWORD_RESET` (OD-30 b) | FR-TEAM-15n, FR-RBAC-14k, OD-30 b |
| IMP-21 | A wrong `current` password is audited as `identity.login_failed` (outcome `wrong_current_password`) and counted per account with the login-failure numbers; over the limit → 429 | FR-RBAC-15 (failed authentication limited and audited); no new audit code |
| IMP-22 | `credential-setup` `SETUP_LINK` invalidates previous setup credentials in the request transaction; because the worker mints the link (TB-47), the response gives `validity_hours` and `expires_at: null` | FR-RBAC-14c, TB-47 |
| IMP-23 | `credential-setup` and `force-password-reset` accept only `ACTIVE` staff accounts: a participant or suspended target → 400 `VALIDATION_FAILED`; unknown id → 404 | I-6; a suspended account cannot sign in (OD-12) |
| IMP-24 | `credential-setup` refuses any field other than `mechanism`, so an Admin cannot supply a password | FR-RBAC-14e ("must not be able to choose or type it") |
| IMP-25 | Reset completion and setup check the confirmation and password rules before looking up the token | FR-TEAM-15d (a mismatch consumes nothing) |
| IMP-26 | Completing a reset or setup for an account that is no longer `ACTIVE` is refused as an invalid token, writing nothing | FR-TEAM-15n (a suspended account is not recoverable) |

## 4. Tests

D-1 enumeration (known vs unknown identifiers, lock, per-address limit, fail-closed); password change (OD-30 b, I-10, TB-45, wrong current, limit); reset request (identical responses, ≥ 500 ms, comparable timing, registered email only, ineligible states, limits, audit); reset verify and complete (AT-ACC-23–30, OD-32 a, purpose mismatch, replay, expiry, lock); setup (AT-ACC-38–41); credential issue and forced reset (AT-ACC-42–44, 52, 53, 55; I-6); session invalidation and credential retirement; audit content without secrets; a two-connection race on reset-token consumption; regression of Tasks 1–8; Team A error shape.

## 5. Out of scope

Staff account creation and the first Admin (Task 10), grants (Task 11), profile changes and the OD-28 `purpose` on `otp/verify` (Task 12). No migration is expected; if one becomes necessary, work stops for approval.

## 6. Results (2026-12-08)

**D-1 / SD-62: resolved, pending the owner's review.** `credentials.check_otp` counts an identifier that names no account under its own hashed lock and applies the per-address verification limit to every OTP check (signup and reset); reset and setup token failures count against the same address limit. `tests/accounts/test_otp_enumeration.py` (6 tests) proves known and unknown emails get identical statuses, bodies and `Retry-After` attempt by attempt, the same lock, the same per-address limit and the same 503 when the store is down. With the fix reverted, 4 of the 6 fail.

| Item | Delivered |
|---|---|
| Services | `apps/accounts/services/password.py` (change, reset request / verify / complete, setup), `services/staff_credentials.py` (credential issue, forced reset) |
| Changes to Task 4–8 code | `throttles.py`: two scopes, identifier-keyed `OtpLockout`; `credentials.py`: `check_otp`, `retire_setup_credentials`, token-owner lookups; `services/signup.py`: signup verification uses `check_otp`; `serializers.py`, `views.py`, `urls.py`: the seven endpoints |
| Tests | `test_otp_enumeration.py` (6), `test_password_reset.py` (26), `test_password_change_and_staff_credentials.py` (29, including a two-connection race on reset-token consumption). Full suite **716 passed** |
| Mutation probes | 12 mutants of Task 9 controls, all killed; sources restored and verified |
| Checks | Ruff check and format clean; `manage.py check` clean; `makemigrations --check`: no changes (**no migration**); `srs_trace check` OK |

**Traceability:** Tested now includes all of FR-TEAM-15a–15o, AT-ACC-21–34, 38–45, 48, 51–53, 55, FR-RBAC-14b, c, e–i, k, l, p, s, t, NFR-SEC-9, FR-DATA-27, 28, 30. Partial: NFR-SEC-2 (role change, revocation, suspension: Tasks 10–11), NFR-SEC-8 (later endpoints), FR-RBAC-14a, 14d and AT-ACC-36 (staff account creation: Task 10), FR-RBAC-14j, 14n, 14o, 14r and AT-ACC-46, 47, 50 (unchanged since Task 3). FR-RBAC-14m is **held at Partial** (see §7) until Task 10 audits account creation.

**Decisions:** IMP-17 to IMP-26 were re-checked in §7.1 and accepted with Task 9 (SD-65).

## 7. Task 9 review (2026-12-08)

### 7.1 IMP-17 to IMP-26 re-checked

| # | Justification | Conflict with an approved decision or contract? |
|---|---|---|
| IMP-17 | SD-62 requires a per-address verification limit but sets no number; TB-54's per-address failure numbers already govern failed authentication (FR-RBAC-15); a new setting needs a migration | None. Adds 429 to the verify, reset-complete and setup endpoints (TB-41 status, additive) |
| IMP-18 | SD-62, literally | None |
| IMP-19 | TB-54 counts reset among OTP requests; FR-TEAM-15i requires an unchanged response | None |
| IMP-20 | FR-TEAM-15n refuses resets by account state only; OD-30 b makes the reset the only way to clear `FORCE_PASSWORD_RESET` | **Possible conflict with FR-RBAC-14d**: an `ACTIVE` staff account still `PENDING_PASSWORD_SETUP` can set its password through the reset (it proves control of the registered email, as the link does), so the state can end without "the link [being] used". Options: (a) accept as an email-proven equivalent; (b) treat `PENDING_PASSWORD_SETUP` as not eligible for a reset (identical response, no OTP) and have the Admin reissue the link. **Recommended: (b)**, the literal reading. Not changed: owner decision |
| IMP-21 | Plan §7.1 row 9 (`INVALID_CREDENTIALS`, `field: "current"`, limited per account); FR-RBAC-15 | None. The audit code `identity.login_failed` (outcome `wrong_current_password`) is reused rather than a new code |
| IMP-22 | FR-RBAC-14c (a reissue invalidates the previous link at once); TB-47 (the worker mints the link) | **Contract variance** from plan §7.1 row 14: see §7.2 |
| IMP-23 | I-6 (staff only); a suspended account cannot sign in (OD-12) | **Conflict with FR-RBAC-14l** ("force a password reset on **any** staff account"): a suspended staff account is refused. **Recommended:** allow the forced reset for suspended staff (it sets the state; they hold no session), and keep refusing credential issue to them. Not changed: owner decision |
| IMP-24 | FR-RBAC-14e (an Admin must not be able to choose or type the password) | None. Unknown fields are refused, as on `PATCH /api/admin/config` |
| IMP-25 | FR-TEAM-15d (a mismatch consumes nothing) | None. With an invalid token and a mismatch, `PASSWORD_MISMATCH` is reported; nothing is revealed |
| IMP-26 | FR-TEAM-15n (a suspended account must not be recoverable) | None |

### 7.2 The `SETUP_LINK` response contract

- **Plan §7.1 row 14:** `200 {ok, mechanism, expires_at, temporary_password?}`.
- **Implemented:** `SETUP_LINK` → `{"ok": true, "mechanism": "SETUP_LINK", "expires_at": null, "validity_hours": 24}`; `TEMPORARY_PASSWORD` → `{"ok": true, "mechanism": "TEMPORARY_PASSWORD", "expires_at": "<ISO 8601>", "temporary_password": "<16 characters>"}`; both `Cache-Control: no-store`.
- **Why `null`:** under TB-47 the email worker mints the link when it sends it; the expiry starts then. At request time the link does not exist, and if every delivery attempt fails it never will. Any timestamp returned now would be a guess (the true expiry is later by the queue and retry delay).
- **Consumers:** none today. The endpoint is Admin-only; the Admin Portal is Phase 3, and the Team A handoff lists the Admin endpoints as Admin-Portal only. A future client that formats `expires_at` must handle `null`.
- **Alternatives:** an approximate `now + validity` (misleading; undefined if the email never leaves); minting synchronously (contradicts TB-47); a `delivery` field (unneeded).
- **Contract (accepted by the owner, §8):** keep the implemented shape. `expires_at` is always present, a timestamp for `TEMPORARY_PASSWORD` and `null` for `SETUP_LINK`; `validity_hours` is present only for `SETUP_LINK` and gives the window that starts when the email is sent. Compatibility: additive to the plan's shape (one nullable value, one extra field).

### 7.3 FR-RBAC-14m

Held at **Partial** through an explicit list in `scripts/srs_trace.py` (`HELD_PARTIAL`, owner decision at this review): its only SRS acceptance test, AT-ACC-44, passes, but auditing account creation arrives with Task 10. The matrix shows the reason; an entry naming an unknown ID fails `check`. Tested by `tests/traceability/test_srs_trace_held.py`.

### 7.4 Concurrent password change: defect found and fixed

`tests/accounts/test_password_change_concurrency.py` (two connections, disposable test database; the worker's transaction is rolled back on purpose, so no audit row is committed; probe rows deleted in `finally`) exposed a **check-then-write race** in `change_password`: `current` was verified before the account row was locked, so a change could wait for a concurrent reset to commit and then overwrite the newly reset password with a value checked against the old one. **Fixed in Task 9:** the account row is locked first, and `FORCE_PASSWORD_RESET` and `current` are checked under that lock; a wrong `current` is still counted and audited outside the lock's transaction. Before the fix the first test fails (`changed` instead of `INVALID_CREDENTIALS`); after it both pass. The second test proves the winning change ends every committed session and writes exactly one `password_changed` record.

**Verification after the review:** full suite **720 passed**; Ruff check and format clean; `manage.py check` clean; `makemigrations --check` no changes; `srs_trace check` OK; SRS sha256 unchanged.

## 8. Owner decisions at the Task 9 final review (2026-12-08), implemented

| Item | Decision | Implementation |
|---|---|---|
| IMP-20 (amended) | A password reset is refused for an account in `PENDING_PASSWORD_SETUP` (FR-RBAC-14d); the Admin reissues the setup link | `services/password.py` `reset_eligible()` (`ACTIVE` and not `PENDING_PASSWORD_SETUP`) is applied at request (same response, no OTP, audited `not_eligible`), at verify (no token) and at completion (`RESET_TOKEN_INVALID`), so a reset OTP or token issued before the setup link stops working |
| IMP-23 (amended) | A forced reset is allowed on **any** staff account, suspended ones included (FR-RBAC-14l); suspension is unchanged | `services/staff_credentials.py` `force_reset` accepts `ACTIVE` or `SUSPENDED` staff; credential issue still requires `ACTIVE`. A suspended account still gets `ACCOUNT_NOT_ACTIVE` at login and no reset (FR-TEAM-15n) |
| `SETUP_LINK` contract | Accepted as in §7.2. **Clients must handle a nullable `expires_at`** | Documented on `CredentialSetupView`; no speculative expiry is generated; TB-47 send-time minting unchanged |
| `HELD_PARTIAL` | Accepted; FR-RBAC-14m stays Partial until Task 10 audits account creation | `scripts/srs_trace.py`, unchanged since §7.3; checked by `tests/traceability/test_srs_trace_held.py` |

**Tests:** `tests/accounts/test_task9_review_decisions.py` (5); the suspended-staff case in `test_password_change_and_staff_credentials.py` is split: credentials are still refused (2 parametrised cases), the forced reset is now covered by the new file. Reverting either decision, or letting a forced reset lift a suspension, fails the tests (3 mutants, all killed).

Entered in `OPEN_DECISIONS.md` §D at Task 9's acceptance: SD-66 (IMP-20), SD-67 (IMP-23), SD-68 (`SETUP_LINK` contract), SD-69 (`HELD_PARTIAL`); the task itself is SD-65.

