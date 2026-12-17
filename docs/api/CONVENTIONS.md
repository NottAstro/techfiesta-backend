# API Conventions — Integration Contract v1 DRAFT

**Status: v1 DRAFT (2026-12-09) — not yet shared with Team A; the owner shares it. Cookie domain, SameSite in production, CORS and origins remain OPEN (OD-04).**

**For:** Team A (participant site), the Admin Portal (same-origin SPA, Phase 3) and anyone integrating with the Techfiesta '26 API.
**Source of truth:** SRS v1.4 §15 (`docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md`) and the code in `backend/apps/*`. This page restates what the SRS fixes, documents what the code does today, and marks what is not final.

**Status key**
- **LIVE** = implemented and tested; the owner has accepted it.
- **LIVE-PENDING** = implemented, but the decision behind it is not yet ratified by the owner (SD-81..SD-87, Task 10 acceptance, and the committee decisions C-1..C-16 of the 2026-12-09 autonomous run; see 12). It may still change.
- **INTERIM** = implemented as a provisional choice while a named owner decision is open (the profile rules P-2 and P-3 of OD-38). Treat the behaviour as likely to change.
- **OPEN** = depends on a decision not yet made (OD-04, OD-14, OD-37, OD-41, OD-42).
- **PLANNED** = specified, built later (13).

A **committee decision** (C-n) was made by the engineering committee under the owner's delegation. It is not an owner decision and is **not** owner-ratified until 12 says so. Nothing in this draft has been shared with Team A.

## 1. Basics — LIVE
- **Base path:** JSON over HTTPS under `/api`, exactly as SRS §15 lists, no version prefix (FR-API-1). Requests and responses are JSON, except `POST /api/auth/signup/external` (multipart) and `GET /api/admin/accounts/:id/id-document` (file). Any other content type returns 415 `VALIDATION_FAILED`; malformed JSON returns 400 `VALIDATION_FAILED`.
- **HTTPS:** in production a plain-HTTP request is refused with 403 `FORBIDDEN`, not redirected (NFR-SEC-5).
- **Unknown path** under `/api`: 404 `NOT_FOUND`. Wrong method: 405 `METHOD_NOT_ALLOWED`.
- **Health:** `GET /api/health`, public, no data. 200 `{"ok": true, "checks": {"database": "ok", "broker": "ok"}}`; if a check fails, 503 `SERVER_ERROR` envelope plus `checks` (`"unavailable"`).
- **Names:** request fields use Team A's names (`phone`, `program`, `sap`, `campusOther`), not the internal column names. Response timestamps are ISO 8601 with offset.

## 2. Session and CSRF — LIVE (production cookie settings OPEN, OD-04)
1. **Bootstrap.** Call `GET /api/auth/me` first. It always sets the CSRF cookie (`csrftoken`), even when it answers 401 to an anonymous caller.
2. **Credentials.** Send every request with cookies included (`fetch(..., {credentials: "include"})`). The session cookie (`sessionid`) is `HttpOnly`; in production both cookies are `Secure`. Cookie names are Django's defaults; they are not configured.
3. **Unsafe requests** (`POST`, `PATCH`, `PUT`, `DELETE`) must send the cookie's value in the `X-CSRFToken` header — **anonymous ones included** (login, signup, OTP, reset). A missing or wrong token is 403 `FORBIDDEN` with message "CSRF verification failed."
4. **Login rotates both the session key and the CSRF token.** A token read before signing in is refused (403) afterwards. Read `csrftoken` fresh from the cookie before every unsafe request; never cache it across a login.
5. **Sessions end server-side** (NFR-SEC-2). Each of these deletes the session record, so a replayed cookie is refused:
   - **inactivity** (staff and participant timeouts are Admin-configured);
   - **logout**: ends **the current session only**; the account's other sessions stay;
   - **password change** and **password reset** (every session of the account, the current one included), and completing a **password setup**;
   - **suspension**;
   - **role change**;
   - **permission revocation** (9a): every session of the holder, not the revoking Admin's. A permission **grant** and a grant's **expiry** end no session (C-1; owner ratification pending). The next request is simply judged against the grants then in force;
   - any Admin **security-state change** on the account (setup-link issue, temporary-password issue, forced reset).

   A request on an ended session is anonymous: 401 `AUTHENTICATION_REQUIRED`. A profile change (6.7) ends no session. Every trigger above is exercised through its real endpoint, with a replayed cookie, in `backend/tests/security/test_session_trigger_walk.py`.
6. **OPEN (OD-04):** cookie domain, `SameSite` (Lax today; the production value depends on the hosting layout), CORS and allowed origins are not decided. Nothing in this draft fixes them.

## 3. Response envelopes — LIVE
**Success** starts with `"ok": true` followed by named data (FR-API-20 style): `{"ok": true, "account": {...}}`.

**Error** (every error, whatever produced it; FR-API-4, FR-API-5):

```json
{"ok": false, "message": "The request is invalid.", "code": "VALIDATION_FAILED",
 "errors": {"sap": "That SAP ID already has an account."}}
```

- **`code`** is machine-readable: branch on `code` (and the HTTP status), never on `message`.
- **`message`** is human-readable and safe to show. Wording may change.
- **`errors`** is always present (`{}` when no field is at fault), keyed by the field paths of your own payload (`.` for nesting, `[i]` for list items).
- **`/api/auth/*` only** adds Team A's `error` and `field` (FR-API-11): `field` is the first key of `errors` (or `null`) and `error` is that field's message (or `message` when `field` is `null`). Admin endpoints (`/api/admin/*`) do **not** carry them.
- **Server errors** never include internals.
- **Lists:** `{"ok": true, "count": 137, "next": "<url|null>", "previous": "<url|null>", "results": [...]}`; query `page`, `page_size` (default 50, maximum 200); a page past the end is 404 `NOT_FOUND`.

### 3.1 Status map
| Status | Used for |
|---|---|
| 200 / 201 | Success / created (signups, staff account creation) |
| 202 | Accepted: a coin request waits for an Admin (section 9f), or a prediction market's settlement or void was accepted and is being applied (section 9g) |
| 400 | Invalid input and refused credentials (`VALIDATION_FAILED`, `OTP_*`, `*_TOKEN_*`, `PASSWORD_MISMATCH`) |
| 401 | Not signed in (`AUTHENTICATION_REQUIRED`, header `WWW-Authenticate: Session`); and the sign-in-time refusals `INVALID_CREDENTIALS`, `PASSWORD_SETUP_PENDING`, `TEMPORARY_PASSWORD_EXPIRED`. **A 401 does not always mean "session expired"** — read `code` |
| 403 | Signed in but refused (`FORBIDDEN`, `ACCOUNT_NOT_ACTIVE`, `APPROVAL_PENDING`, `APPROVAL_REJECTED`, `PASSWORD_CHANGE_REQUIRED`) and CSRF failure (`FORBIDDEN`) |
| 404 | `NOT_FOUND`, including an unknown or rotated stall QR (`errors.token`), an item not offered at the stall (`errors.item`) and an unknown redemption code at this stall (`errors.code`) |
| 405 | `METHOD_NOT_ALLOWED` |
| 409 | Conflict, always carried by `VALIDATION_FAILED` (the catalogue has no conflict code; IMP-01): stale config `version`, or "would leave no active Admin" (`errors.account`). From the first coin-spending route (slice 4.6b onward): `INSUFFICIENT_COINS` (`errors.amount`) and `COIN_SPENDING_CLOSED`. Redemption (slice 4.12a, 9g): `OUT_OF_STOCK` and `INSUFFICIENT_COINS` on `errors.item` (a start has no amount), `VENDOR_SUSPENDED`, `COIN_SPENDING_CLOSED`. On `POST /api/predictions/markets/<id>/stake` (slice 4.10, section 9j): `MARKET_CLOSED`, `STAKE_LIMIT_EXCEEDED` (`errors.amount`), `ELIGIBILITY_FAILED` (`errors.market`), `INSUFFICIENT_COINS` and `COIN_SPENDING_CLOSED`, as well as `VALIDATION_FAILED` with `errors.outcome`, `errors.basis_version` or `errors.idempotency_key`. On `POST /api/topups/initiate` (slice 4.11a1a, section 9m): top-ups not open (`errors.topups`), terms or rate changed since shown (`errors.terms_version`, `errors.coin_expiry_at`, `errors.expected_coins`), over the per-participant maximum (`errors.amount_paise`), and `COIN_SPENDING_CLOSED` once coin spending has closed (coins are no longer sold). On `POST /api/admin/coins/reversals` for a `TOPUP_CREDIT` target (slice 4.11a2, section 9m.1): `errors.evidence_payment` when the payment reference is not a `SUCCESS` payment of that top-up |
| 415 | Unsupported content type, `VALIDATION_FAILED` |
| 429 | `RATE_LIMITED`, with a `Retry-After` header (seconds left in the current window or lock) |
| 500 | `SERVER_ERROR` (unexpected fault; includes any unmapped database integrity error) |
| 503 | `SERVER_ERROR` when the rate-limit store (Redis) is unavailable: the request is refused, never allowed (fail closed). Also `/api/health` when a dependency is down. Also when the server gave up waiting for a lock or a statement (a database timeout), or a conflict persisted after retries (slice 4.4a, TD-22): retry after `Retry-After` seconds; nothing was written. Also (slice 4.5) payment initiation when the payment gateway could not be reached: retry with the same `Idempotency-Key` (the payment resumes), and a payment webhook whose payable is not ready (the gateway retries) |

**Slice 4.6a1 (registration checkout; section 9k).** 409 `CHECKOUT_BLOCKED` carries `errors` keyed `events[i]` (a path such as `events[1].option` when a field is at fault) **and** a top-level `blocking: [{event, code, field, message}]`. 409 `VALIDATION_FAILED` also covers `errors.idempotency_key` and `errors.expected_total_amount` on the registration routes. 429 `RATE_LIMITED` (with `Retry-After`) on `POST /api/registrations` once an account has created too many orders in a window; the limit fails closed.

The SRS fixes only 409 for `CHECKOUT_BLOCKED` (FR-API-20a); the rest of this map is the implemented behaviour and TB-41 is an unapproved proposal, so treat statuses as secondary to `code`.

### 3.2 Error-code catalogue
Catalogue = SRS §15.5 (47 codes) + TB-37 (4) + TB-67 (1) = 52. `backend/apps/core/errors.py` lists them and a test checks it against the SRS. Codes marked "(Phase 4+)" exist but no live endpoint returns them yet.

| Code | Meaning | Where it appears today |
|---|---|---|
| `VALIDATION_FAILED` | Invalid or missing field, refused value, stale `version` (409), last-Admin guard (409) | most endpoints; check `errors` |
| `AUTHENTICATION_REQUIRED` | No signed-in session (401) | any authenticated endpoint |
| `INVALID_CREDENTIALS` | Wrong login id/password (`field: password`), or wrong current password on change (`field: current`) | login, password change |
| `FORBIDDEN` | Role or scope not allowed; CSRF failure; plain HTTP in production | admin endpoints, any unsafe request |
| `NOT_FOUND` / `METHOD_NOT_ALLOWED` | No such route or resource / wrong method | any |
| `RATE_LIMITED` | Too many attempts, or an OTP cooling-off lock | login, signup, OTP, reset, password change/setup |
| `SERVER_ERROR` | Unexpected failure (500) or store unavailable (503) | any |
| `ACCOUNT_NOT_ACTIVE` | Suspended account, or a `PENDING_OTP` account outside its allowlist | login, gate, password change |
| `APPROVAL_PENDING` / `APPROVAL_REJECTED` | External account awaiting approval / rejected, outside its allowlist | gate |
| `PASSWORD_CHANGE_REQUIRED` | Account must change its password (or an Admin forced a reset); only the restricted-session routes work | gate, password change |
| `PASSWORD_SETUP_PENDING` | Staff account has not set its password yet; use the setup link (401) | login, gate, password change |
| `TEMPORARY_PASSWORD_EXPIRED` | The temporary password expired or was replaced (401) | login |
| `OTP_INVALID` / `OTP_EXPIRED` / `OTP_PURPOSE_MISMATCH` | Wrong code / right code too late / code issued for another purpose (`errors.otp`) | otp/verify, reset/verify |
| `RESET_TOKEN_INVALID` / `RESET_TOKEN_EXPIRED` | `errors.reset_token` | reset/complete |
| `SETUP_TOKEN_INVALID` / `SETUP_TOKEN_EXPIRED` | `errors.setup_token` | password/setup |
| `PASSWORD_MISMATCH` | `new_password` and `new_password_confirm` differ (`errors.new_password_confirm`) | reset/complete, password/setup |
| `MARKET_CLOSED`, `STAKE_LIMIT_EXCEEDED`, `ELIGIBILITY_FAILED` | A stake on a market that is not open (409); the participant's total on the market would pass its maximum (409, `errors.amount` says what is still allowed); a participant registered for the event staking where the market forbids it (409, `errors.market`) | `POST /api/predictions/markets/<id>/stake` (slice 4.10) |
| `DUPLICATE_REGISTRATION`, `EVENT_FULL`, `CHECKOUT_BLOCKED`, `RESERVATION_EXPIRED`, `ORDER_ALREADY_PAID`, `REGISTRATION_CLOSED`, `TEAM_SIZE_INVALID`, `MEMBER_NOT_FOUND`, `MEMBER_NOT_ACTIVE`, `MEMBER_ALREADY_ON_TEAM`, `TEAM_TYPE_MISMATCH`, `ROSTER_LOCKED`, `NOT_TEAM_LEADER`, `PAYMENT_REQUIRED`, `PAYMENT_NOT_CONFIRMED`, `INSUFFICIENT_COINS`, `COIN_SPENDING_CLOSED`, `OUT_OF_STOCK`, `VENDOR_SUSPENDED`, `ATTEMPT_LIMIT_REACHED`, `OUTSIDE_OPERATING_WINDOW`, `TERMINAL_MISMATCH`, `DUPLICATE_SUBMISSION`, `CHALLENGE_DEADLINE_PASSED`, `CHALLENGE_ALREADY_RESOLVED`, `ALREADY_ACCOMMODATED`, `GENDER_MIX_NOT_ALLOWED` | Reserved by SRS §15.5 (Phase 4+); no live endpoint returns them |

## 4. Account states and client routing — LIVE (allowlists: OD-37 decided, ED-01 / TD-56)
`GET /api/auth/me` returns the account (see 6.1). Route the user from `state` and `security_state`.

| State | Meaning |
|---|---|
| `state` | `PENDING_OTP`, `PENDING_APPROVAL`, `ACTIVE`, `REJECTED`, `SUSPENDED` |
| `security_state` | `NONE`, `PENDING_PASSWORD_SETUP`, `MUST_CHANGE_PASSWORD`, `FORCE_PASSWORD_RESET` |
| `role` | `ADMIN`, `COIN_MANAGER`, `SIDEQUEST_MANAGER`, `EVENT_COORDINATOR`, `VOLUNTEER`, `VENDOR`, `PARTICIPANT` |
| `participant_type` | `NMIMS`, `EXTERNAL`, `STAFF` |

| Condition (from `/me` or a gate refusal) | Send the user to |
|---|---|
| 401 on `/me` | Sign-in page |
| `security_state = MUST_CHANGE_PASSWORD` | Change-password screen (`password/change`); then sign in again |
| `security_state = FORCE_PASSWORD_RESET` | Reset flow (`password/reset/request`, `verify`, `complete`); **not** `password/change` (it is refused) |
| `security_state = PENDING_PASSWORD_SETUP` | A session never persists in this state: `/me` and login return 401 `PASSWORD_SETUP_PENDING`. Tell the user to use the emailed setup link (`password/setup`) |
| `state = PENDING_OTP` | Verify-email screen; a signed-in session may call `otp/verify` and `otp/resend` for its own email (4.1) |
| `state = PENDING_APPROVAL` | "Awaiting approval" screen |
| `state = REJECTED` | "Not approved" screen; the applicant may resubmit external signup with the same email and current password (4.1) |
| `state = SUSPENDED` | A suspended account holds no session: any session found is deleted and the call is refused `ACCOUNT_NOT_ACTIVE` (403) |
| otherwise | Normal application |

### 4.1 The gate (deny by default; every route, every method, signed-in callers only)
Evaluated in this order on each request from a signed-in session (anonymous requests skip it and meet the view's own permission):

1. `security_state = PENDING_PASSWORD_SETUP`: session deleted, **401 `PASSWORD_SETUP_PENDING`**.
2. `state = SUSPENDED`: session deleted.
3. `security_state` is `MUST_CHANGE_PASSWORD` or `FORCE_PASSWORD_RESET` and the route is not in the **restricted-session allowlist**: **403 `PASSWORD_CHANGE_REQUIRED`**.
4. Suspended: **403 `ACCOUNT_NOT_ACTIVE`**.
5. `state` is `PENDING_OTP` / `PENDING_APPROVAL` / `REJECTED` and the route is not in the **pending-state allowlist**: **403** `ACCOUNT_NOT_ACTIVE` / `APPROVAL_PENDING` / `APPROVAL_REJECTED` respectively.

| Allowlist | Routes |
|---|---|
| Restricted session (`MUST_CHANGE_PASSWORD`, `FORCE_PASSWORD_RESET`) — FR-RBAC-14p | `GET /auth/me`, `POST /auth/password/change`, `POST /auth/password/reset/request`, `.../verify`, `.../complete`, `POST /auth/logout` |
| Pending state (`PENDING_OTP`, `PENDING_APPROVAL`, `REJECTED`) — OD-12, SD-26 | eight route names: the six above, plus `POST /auth/password/setup`, plus `PATCH /auth/profile` (the route now exists, 6.7; in these states it changes direct fields only, and only for the states the profile rules allow) |
| Per-state extras (OD-37, ED-01) | `PENDING_OTP`: `POST /auth/otp/verify` and `POST /auth/otp/resend`. `REJECTED`: `POST /auth/signup/external` (reapplication). `PENDING_APPROVAL`: none. `auth-login` is on no list. A restricted security state keeps exactly its six routes (the security-state step runs first) |

Two consequences clients must handle:
- A caller **holding a restricted or pending session cookie** is gated on **every** route, including `login` and the signup/OTP endpoints. To sign in as someone else, call `POST /api/auth/logout` first.
- **Pending routes for a signed-in applicant (OD-37, decided 2026-12-11 under delegated authority, AI-recommended, pending owner review: ED-01, TD-56).** A signed-in `PENDING_OTP` caller may use `otp/verify` and `otp/resend`, and a signed-in `REJECTED` applicant may resubmit `signup/external`, **only for their own email** (compared normalised). Any other email gets that state's own gate refusal (403 `ACCOUNT_NOT_ACTIVE` or `APPROVAL_REJECTED`), the same whether or not the other email exists, and nothing is counted, audited or stored. `PENDING_APPROVAL` is refused on all three. A signed-in non-`ACTIVE` caller sending `purpose` `EMAIL_CHANGE` or `SAP_CHANGE` to `otp/verify` gets the state's refusal and the signup code is not spent. On a successful signup verification **the calling session ends** (cookie deleted, the next `/me` is 401), for NMIMS and external applicants alike; the response body is unchanged, so the client signs in again. A reapplication still needs the account's current password and is counted and audited like a login failure; a session never replaces the password. `login` stays refused for any signed-in pending or restricted session, so call `POST /api/auth/logout` first to sign in as someone else. Related, OPEN (OD-41, low, recorded as debt): an anonymous OTP verification that activates a `PENDING_OTP` account does not end that account's other pending sessions.

### 4.2 Public routes (committee ruling C-17; pinned by test)
These are the only routes an anonymous caller may use. Every other route answers an anonymous caller 401 `AUTHENTICATION_REQUIRED`. The exception is the `/api` catch-all, which answers any unknown path 404 `NOT_FOUND`. The list is SRS §15.2 "Public" access plus the Phase 1 health check; the owner has not ratified it as a rule, it pins today's behaviour.

`GET /api/health`, `GET /api/auth/me` (only to obtain the CSRF cookie: it then answers 401), `POST /api/auth/login`, `POST /api/auth/signup/nmims`, `POST /api/auth/signup/external`, `POST /api/auth/otp/verify`, `POST /api/auth/otp/resend`, `POST /api/auth/password/reset/request`, `.../reset/verify`, `.../reset/complete`, `POST /api/auth/password/setup`, (Phase 4.1) `GET /api/fest`, and (Phase 4.2a) `GET /api/sponsors`, `GET /api/speakers`, `GET /api/faq` and `GET /api/content/images/:name` (9d), and (Phase 4.2b) `GET /api/events`, `GET /api/events/:slug` and `GET /api/schedule` (9b.1).

`GET /api/fest` is answered for a signed-in `PENDING_OTP`, `PENDING_APPROVAL` or `REJECTED` session exactly as for an anonymous caller (SD-103 O-1; the SD-26 set of eight names is unchanged); an account in a security state (`MUST_CHANGE_PASSWORD`, `FORCE_PASSWORD_RESET`) is still refused `PASSWORD_CHANGE_REQUIRED`. The same applies to every public content route of 9d and 9b.1 (GET and HEAD only); they share the public rate limits of 11.

`POST /api/auth/otp/verify` is public only for the signup purpose; its profile purposes need a session (6.8). The whole inventory is 74 route entries (the URL names plus the `/api` catch-all; slice 4.2b), each with its approved methods; a new route fails `backend/tests/security/test_route_registry.py` until it is added there deliberately. An unsafe request without a CSRF token is refused 403 on every route, anonymous or not, except the `/api` catch-all (404, nothing to protect) (`backend/tests/security/test_api_authentication.py`).

## 5. Values — LIVE
| Kind | Rule | SRS |
|---|---|---|
| Timestamps | ISO 8601 **with offset**; operational timezone Asia/Kolkata, e.g. `2027-02-10T18:45:00+05:30` | FR-API-8 |
| Money | Integer **paise** (₹600 → `60000`); floats, decimals and numeric strings are rejected | FR-API-9 |
| Coins | Integer whole coins; same strict rule | FR-API-9 |
| Open-ended slots | `end: null` (and `ends_at: null`) means "onwards" (LIVE-PENDING, 9b.1) | FR-API-14 |
| Config values | JSON integers only; floats, numeric strings and booleans are refused | — |

Common field rules (checked again server-side): `phone` 10-digit Indian mobile starting 6–9 (a leading `91` or `0` is dropped); `sap` 8–12 digits; `year` one of `"1"`..`"5"`, `"PG"`; password at least 8 characters, no other rule; emails are lower-cased.

## 6. Authentication endpoints (`/api/auth/*`) — LIVE
Every error here carries `error` and `field` as well (3). "Anon" = no session needed; the CSRF header is still required on every `POST`.

### 6.1 `GET /api/auth/me`
Access: anonymous allowed (sets the CSRF cookie). Success 200:

```json
{"ok": true, "account": {"unique_user_id": "…", "role": "PARTICIPANT", "permissions": [{"permission": "…", "expires_at": null, "scope": null}],
 "state": "ACTIVE", "security_state": "NONE", "participant_type": "NMIMS", "name": "…", "email": "…",
 "sap": "…", "phone": "…", "campus": "…", "campusOther": "", "institution": null, "city": null, "program": "…", "year": "2"}}
```

`permissions` lists the **effective** grants only (`expires_at` null = no expiry; `scope` null = platform-wide, else the event, 9a.1): not revoked, not expired, the holder `ACTIVE`, the holder's current role allowed to hold it, and a Volunteer's security state `NONE` (9a). It is read afresh on every request and is empty for most accounts. It does not include the `pending` list of 6.7. Fields not applicable to the account are `null`/empty (staff have no campus). Errors: 401 `AUTHENTICATION_REQUIRED` (anonymous, with a fresh CSRF cookie), 401 `PASSWORD_SETUP_PENDING`, 403 gate codes cannot occur (`/me` is on every allowlist).

### 6.2 Signup and verification
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /api/auth/signup/nmims` (anon) | JSON `name, email, sap, phone, campus, campusOther?, program?, year, password, consent` — `consent` must be the JSON value `true` | 201 `{"account": {"state": "PENDING_OTP", "email"}}`; a 6-digit code is emailed | 400 `VALIDATION_FAILED` with per-field `errors` (`email` or `sap` taken, `campus` not on the list, `consent`, …); 429 per source address; 503 |
| `POST /api/auth/signup/external` (anon) | **multipart/form-data**: `name, email, phone, institution, city, year, program?, password, consent` (text `"true"`), `id_document` (file: JPEG, PNG or PDF by content, not empty, at most the configured size, default 5 MB) | 201 `{"account": {"state": "PENDING_OTP", "email"}}` | 400 `VALIDATION_FAILED` (`errors.id_document`, `errors.email`, …); 415 if sent as JSON; 429; 503 |
| `POST /api/auth/otp/verify` (anon) | `email, otp`, optional `purpose` (`SIGNUP_VERIFICATION` is the default; `EMAIL_CHANGE` and `SAP_CHANGE` switch to the signed-in call of 6.8, whose body differs) | 200 `{"account": {"state", "unique_user_id"}}`: NMIMS becomes `ACTIVE` with a Unique User ID; external becomes `PENDING_APPROVAL` with `unique_user_id: null`. **No session is started** | 400 `OTP_INVALID`, `OTP_EXPIRED`, `OTP_PURPOSE_MISMATCH` (`errors.otp`); 429 (cooling-off lock or per-address limit); 503 |
| `POST /api/auth/otp/resend` (anon) | `email` | 200 `{"message": "…"}` — **the same answer for every email**, known or not | 429; 503 |

Notes:
- **Campus (OD-14, decided 2026-12-10, SD-119):** `campus` is either an active campus on the Admin-maintained list (case-insensitive) or `"Other"` (any case), which is always available and never a list entry. With `"Other"`, `campusOther` is the campus name the student typed: required, trimmed, 2 to 100 characters, no control characters; otherwise 400 on `campusOther` ("Type your campus name."). A typed name equal to an active listed campus files the student under that campus. With a listed campus, `campusOther` is ignored. Any other name is refused on `campus`. `/me` answers `campus: "Other"` plus `campusOther` for such a student, and `campusOther: ""` otherwise. The production list is the owner's (SD-119), loaded by an Admin; tests use test-only names (SD-13).
- **External applicants** (institution, city, ID document) are field names the code defines; Team A's existing names for them have not been compared (13, OPEN question).
- **Rejected applicants** resubmit `signup/external` with the same email **and the account's current password**; anyone else with a taken email gets the ordinary `errors.email` refusal (nothing leaks). Earlier documents are kept.
- **Concurrent duplicate (SD-87, LIVE-PENDING):** two simultaneous signups for the same email or SAP ID return the same field error (`errors.email` / `errors.sap`, 400) as a sequential duplicate. Any other database integrity error is **not** reported as a taken field: it is 500 `SERVER_ERROR`.
- **Reapplication guesses are counted (OD-40, C-12 / C-12a; committee decision, provisional):** every refused external signup with an already-taken email counts toward the per-account login-failure limit and is audited, so repeated guesses end in 429 `RATE_LIMITED` whatever state the account is in.
- **Known gap (C-19): the resend is not timing-equalised.** `otp/resend` answers every email identically in status and body, but an unknown address returns faster than a known one. The SRS does not require a floor and none was built (the reset request does have a 500 ms floor, 6.5). Do not rely on resend timing being uniform.

### 6.3 Login and logout
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /api/auth/login` (anon) | `id` (college email, SAP ID or Unique User ID), `password` | 200 `{"account": <same as /me>}`; a new session cookie. Pending, rejected and restricted accounts **do** sign in; use `state`/`security_state` to route (4) | 401 `INVALID_CREDENTIALS` (`field: password`; identical for an unknown id and a wrong password); 401 `PASSWORD_SETUP_PENDING`; 403 `ACCOUNT_NOT_ACTIVE` (suspended); 401 `TEMPORARY_PASSWORD_EXPIRED` (see below); 429 (per address and per account); 503 |
| `POST /api/auth/logout` | empty body | 200 `{"ok": true}`; ends the current session only | 401 `AUTHENTICATION_REQUIRED` |

- `TEMPORARY_PASSWORD_EXPIRED` (SD-83, LIVE-PENDING): returned for an issued temporary password that expired or was replaced, **whatever the account's security state**. It applies only while the account's password is still that issued one; a password the user later chose is never refused.
- Order on login: limits, then pending-setup, then password check, then suspended, then temporary-password expiry.

### 6.4 Password change (signed in)
`POST /api/auth/password/change` — body `current`, `next`. Success 200 `{"message": "Password changed. Sign in again with the new password."}`. **Every session of the account ends, the current one included**; the client must sign in again.

Error matrix (SD-84, LIVE-PENDING; the first three are checked under the account lock):

| Situation | Status, code | Field |
|---|---|---|
| Not signed in | 401 `AUTHENTICATION_REQUIRED` | — |
| `PENDING_PASSWORD_SETUP` | 401 `PASSWORD_SETUP_PENDING` | — |
| Suspended | 403 `ACCOUNT_NOT_ACTIVE` | — |
| `FORCE_PASSWORD_RESET` (use the emailed reset instead) | 403 `PASSWORD_CHANGE_REQUIRED` | — |
| Wrong `current` | 401 `INVALID_CREDENTIALS` | `current` |
| `MUST_CHANGE_PASSWORD` and `next` equals the temporary password | 400 `VALIDATION_FAILED` | `next` |
| `next` shorter than 8 characters | 400 `VALIDATION_FAILED` | `next` |
| Too many wrong `current` attempts | 429 `RATE_LIMITED` | — |

A 401 `INVALID_CREDENTIALS` here is **not** a session expiry; do not log the user out of the UI.

### 6.5 Forgotten password (anonymous)
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /api/auth/password/reset/request` | `id` | 200 `{"message": "…"}` — identical for every identifier and every outcome, never faster than 500 ms. The code goes only to the registered email of an `ACTIVE` account that is not pending setup | 400 (missing `id`); 429; 503 |
| `POST /api/auth/password/reset/verify` | `id`, `otp` | 200 `{"reset_token", "expires_at"}` (`Cache-Control: no-store`); the code is not consumed here | 400 `OTP_INVALID`, `OTP_EXPIRED`, `OTP_PURPOSE_MISMATCH` (`errors.otp`); 429; 503 |
| `POST /api/auth/password/reset/complete` | `reset_token`, `new_password`, `new_password_confirm` | 200 `{"message": "…"}`; **no sign-in** | 400 `PASSWORD_MISMATCH` (`errors.new_password_confirm`); 400 `VALIDATION_FAILED` (`errors.new_password`); 400 `RESET_TOKEN_INVALID` / `RESET_TOKEN_EXPIRED` (`errors.reset_token`); 429; 503 |

The mismatch and strength checks run **before** the token is touched, so a mismatch never consumes it. On success every session of the account ends.

### 6.6 Staff password setup (anonymous)
`POST /api/auth/password/setup` — body `setup_token`, `new_password`, `new_password_confirm`. Success 200 `{"message": "Password set. Sign in with the new password."}`; **no sign-in**. Errors: 400 `PASSWORD_MISMATCH`, 400 `VALIDATION_FAILED` (`errors.new_password`), 400 `SETUP_TOKEN_INVALID` / `SETUP_TOKEN_EXPIRED` (`errors.setup_token`; a link used on an account no longer pending setup is "invalid"), 429, 503. The link works once and only while the account is `PENDING_PASSWORD_SETUP`.

### 6.7 Own profile: `PATCH /api/auth/profile` — LIVE-PENDING / INTERIM (OD-38; committee decision C-13; owner decisions P-2, P-3 open; P-7 decided)
Signed in, **participants only** (P-1): a staff account gets 403 `FORBIDDEN`. Other methods: 405. CSRF header required. JSON body; send only the fields to change. The response keeps Team A's field names. Proved by `backend/tests/accounts/test_profile.py`, `test_profile_reverification.py` and `backend/tests_committed/test_profile_concurrency.py`.

| Field | Rule | Effect |
|---|---|---|
| `name`, `phone`, `program`, `year` | same rules as signup (5); `program` may be blank; `year` is `"1"`..`"5"` or `"PG"` | **Direct:** applied at once. A value equal to the current one is not a change |
| `campus` | NMIMS students only; an active campus on the Admin list, or `"Other"` with `campusOther` (OD-14) | Direct |
| `campusOther` | the typed campus name, used only with `campus: "Other"` and then required; send it together with `campus`, as alone it is dropped | Direct (audited as `campus`) |
| `email` | valid, lower-cased; not already taken (case-insensitive); not your current one | **Held** until the code sent to the **new** address is verified (6.8) |
| `sap` | NMIMS students only; 8 to 12 digits; not taken; not your current one | **Held** until the code sent to your **registered** (current) email address is verified (6.8; OD-28) |
| `current` | your current password | required **exactly when** `email` or `sap` is present (P-4, provisional); refused on its own |

- **Not self-editable (P-3, INTERIM):** `institution` and `city` (external applicants), and anything not listed, including `consent`, `role`, `state`, `unique_user_id`. Each is refused 400 `VALIDATION_FAILED`, `errors.<field>` = "This field is not accepted." An external participant that sends `campus` or `sap` gets the same refusal. The Unique User ID never changes.
- **Who may change what (P-2, INTERIM):** an `ACTIVE` account with security state `NONE` may change anything above. An account in `PENDING_OTP`, `PENDING_APPROVAL` or `REJECTED` may change **direct fields only**; asking for an `email` or `sap` change there is refused 403 `ACCOUNT_NOT_ACTIVE`, `APPROVAL_PENDING` or `APPROVAL_REJECTED` and **nothing in that request is applied**. A restricted security state or a suspended account is refused by the gate (4.1). Whether pending accounts should edit at all (FR-TEAM-11 says details are under Admin review) is the owner's decision.
- **All or nothing.** If any field is refused, nothing in the request is applied. A request that changes nothing is 400 `VALIDATION_FAILED` ("Change at least one detail.").
- **Success 200:** `{"ok": true, "account": <same as /me>, "pending": [...]}`. `account.email` and `account.sap` still show the **old** values until the change is confirmed.
- **`pending` is always present** (`[]` when empty). Each entry: `{"field": "email" | "sap", "purpose": "EMAIL_CHANGE" | "SAP_CHANGE", "value": "<requested new value>", "expires_at": "<ISO 8601>" | null}`. `expires_at` is **`null` until the code has been sent**: the email worker mints the code when it sends (TB-47), so no expiry exists before that, and none is guessed. Once the code is live it is that code's expiry. An entry whose code expired, was used, was cancelled (for example by a suspension) or whose email failed is not listed. `pending` appears in this response and in the verify response; **`/me` does not carry it**, so a client that reloads has no read call for it (see the open questions in 13).
- **Superseding (P-6):** a second request for the same field replaces the first, and a code sent for the earlier value can no longer confirm the later one. Only the **latest** email works.
- **Errors:**

| Situation | Status, code | Field |
|---|---|---|
| Not signed in | 401 `AUTHENTICATION_REQUIRED` | — |
| Staff role | 403 `FORBIDDEN` | — |
| Unknown, inapplicable or non-self-editable field; `current` without `email`/`sap`; body not a JSON object | 400 `VALIDATION_FAILED` | the field |
| Missing `current` with `email`/`sap` | 400 `VALIDATION_FAILED` | `current` |
| Wrong `current` | 401 `INVALID_CREDENTIALS` | `current` (counted against the password-change limit and the per-address credential limit; audited as a failed login). Not a session expiry |
| `email` or `sap` equal to your current one | 400 `VALIDATION_FAILED` | `email` / `sap` ("That is already your email address." / "That is already your SAP ID.") |
| `email` or `sap` already taken | 400 `VALIDATION_FAILED` | `email` / `sap` (the same message as at signup; counted against the request allowance, so probing spends it) |
| Pending-state account asking for `email`/`sap` | 403 `ACCOUNT_NOT_ACTIVE` / `APPROVAL_PENDING` / `APPROVAL_REJECTED` | — |
| Too many wrong passwords, too many code requests (own allowance, separate from the password-reset one), or the per-address limit | 429 `RATE_LIMITED` with `Retry-After` | — |
| Limit store unavailable | 503 `SERVER_ERROR` | — |

- **Audit (P-7, owner decision 2026-12-09, SD-88):** each applied change is one `identity.profile_changed` record naming the changed fields (`metadata.fields`); no value, old or new, is ever recorded (NFR-PRIV-3). Records of a held email or SAP ID change carry the pending-change id. Codes and passwords are never recorded. The profile and verify responses are unchanged; in the Admin audit list and export (13a), a profile record's `metadata` carries field names, not values.
- **Known gap (OD-42, medium, OPEN):** no notice is sent to the **old** address when an email change is confirmed, and no session ends. The current password is required and credential emails to the old address are cancelled, but a hijacked session plus the password could move the email silently. A notice needs a new email template, so the owner decides.

### 6.8 Signed-in `POST /api/auth/otp/verify` for a profile change — LIVE-PENDING (OD-28, P-10)
The same route as the signup verification (6.2); the explicit `purpose` selects the signed-in call. **The anonymous path is unchanged** (`purpose` absent or `SIGNUP_VERIFICATION`, body `email` + `otp`, no session started).

- **Request:** `{"purpose": "EMAIL_CHANGE" | "SAP_CHANGE", "otp": "<6-digit code>"}`. The account comes from the session. **Any other field, `email` included, is refused** 400 `VALIDATION_FAILED` ("This field is not accepted."). CSRF header required.
- **Where the code goes:** `EMAIL_CHANGE`: to the **new** address. `SAP_CHANGE`: to the **registered** address. If the email changes first, a still-pending SAP ID change is retired (its code went to the old address) and must be requested again (P-5).
- **Success 200:** `{"ok": true, "account": <same as /me, with the new value>, "pending": [...]}`. **No session ends; no new session starts.** Confirming an email change also cancels queued credential emails to the old address and retires the live reset code and reset token (P-5).
- **Errors:**

| Situation | Status, code |
|---|---|
| Not signed in | 401 `AUTHENTICATION_REQUIRED` |
| Wrong code, **or no change pending** (the same answer for both), or the code predates the request | 400 `OTP_INVALID` (`errors.otp`) |
| Right code, too late | 400 `OTP_EXPIRED` |
| The code belongs to another purpose (a signup or reset code, or the other profile purpose) | 400 `OTP_PURPOSE_MISMATCH` |
| The new value was taken by someone else after the request | 400 `VALIDATION_FAILED` (`errors.email` / `errors.sap`); the change is retired and the code is spent: request again |
| Cooling-off lock after repeated wrong codes, or the per-address limit | 429 `RATE_LIMITED` with `Retry-After` |
| Restricted or suspended account | 403 from the gate (4.1) |

A signed-in pending-state account that sends a profile `purpose` here is refused with its state's gate refusal before any code is checked (4.1, OD-37): only `ACTIVE` accounts can hold a held change, and the signup code is not spent.

**Notice to the old address (OD-42, decided 2026-12-11 under delegated authority, AI-recommended, pending owner review: ED-02, TD-57).** When an `EMAIL_CHANGE` is confirmed, one plain email goes to the **previous** address (template `email_changed`): it gives the time of the change, says messages now go to the new address, and tells the reader to contact the organisers immediately if they did not make the change. It has no greeting or name, no link, no code and no part of either address. It is not sent for a taken value, a wrong, expired or superseded code, or a `SAP_CHANGE`. Audit records are unchanged.

## 7. Admin configuration — LIVE
`GET /api/admin/config` and `PATCH /api/admin/config`. Access: **Admin only** (anonymous 401; any other role 403 `FORBIDDEN`).

- `GET` 200 `{"config": {<the settings>}, "version": <int>}`. Integer settings (23 after slice 4.4a; the later additions are listed in this section's slice notes): `otp_validity_minutes`, `otp_max_failed_verifications`, `otp_cooldown_minutes`, `otp_requests_per_window`, `otp_request_window_minutes`, `setup_link_validity_hours`, `temporary_password_validity_hours`, `reset_token_validity_minutes`, `session_inactivity_staff_minutes`, `session_inactivity_participant_minutes`, `login_failures_per_account`, `login_failures_per_ip`, `login_failure_window_minutes`, `reset_requests_per_account`, `reset_requests_per_ip`, `reset_request_window_minutes`, `signups_per_ip`, `signup_window_minutes`, `id_document_max_bytes`, and (slice 4.2a) `public_reads_per_ip`, `public_image_reads_per_ip`, `public_read_window_minutes` (at most 60), and (slice 4.4a) `redemption_hold_expiry_minutes`, and (slice 4.5) `payment_pending_timeout_minutes` (5 to 1,440, default 30), and (slice 4.6a1) `registration_hold_minutes` (how long places stay reserved for an unpaid order; whole minutes from 5 to 1,440; default 20; a reason is required and the change is recorded with before and after values). Slice 4.12a adds four redemption limits (section 9h); slice 4.13a adds `accommodation_submissions_per_account` and `accommodation_submission_window_minutes` (section 9l); slice 4.11a1a adds `topup_initiations_per_participant` (default 10) and `topup_initiation_window_minutes` (default 60; section 9m); slice 4.7b1 adds `announcement_emails_per_minute` (1 to 100, default 60; section 9n); 34 integer settings in all.
- `PATCH` body: `version` (the one you loaded), `reason` (mandatory), and any subset of the settings. Success 200, same body as `GET` with the new `version`.
- Errors: 400 `VALIDATION_FAILED` (unknown field "Not an editable setting.", non-integer value, value out of range, staff inactivity not shorter than participant, a change of nothing); **409 `VALIDATION_FAILED` with `errors.version`** when the `version` is stale (reload and retry).

**Phase 4.1 additions (festival configuration; additive).**
- `GET`/`PATCH /api/admin/config`: `config` also carries `festival_start_date`, `festival_end_date` (`"YYYY-MM-DD"` or null), `provisional_timings` (boolean), `festival_name`, `edition`, `theme`, `tagline`, `former_name`, `host`, `city`, `contact_email` (string or null), `social_links` (list of `{label, url}`, https only, at most 12) and `day_labels` (one string-or-null per day). The response also has a derived read-only `days` list of `{day, date, label}`; sending `days` is refused. `day_labels`, when sent, is the full list for the day count the request results in; omitted, labels of remaining days are kept. A span of more than 31 days, an end date without a start date, or a shrink that removes a day a schedule slot references is refused on `festival_end_date`.
- `GET /api/fest` (public): `{"ok": true, "fest": {name, edition, theme, tagline, former_name, host, city, email, socials, campuses, start, end, provisional, day_count, days}}`. `campuses` is a list of `{id, name}` (active only, display order, name, id): **a list of objects, not of strings**. Signup still matches the campus by name (ignoring case). `days` is `[{day, label, date}]`; with the dates unset `start`, `end` and `day_count` are null and `days` is `[]`. Strong `ETag` from the body, `Cache-Control: no-cache`, 304 on a matching `If-None-Match`.
- `GET`/`POST /api/admin/campuses`, `PATCH /api/admin/campuses/:id` and the same under `/api/admin/event-categories` (response key `category`): Admin only; no `DELETE` (deactivate with `is_active: false`); `reason` required on every change; a duplicate name (ignoring case) is a 400 on `name`; a campus may not be named `Other` (any case; OD-14), a 400 on `name`; an unknown id is 404 `NOT_FOUND`. Lists are paginated (FR-API-7) with an optional `active=true|false` filter.
- **Slice 4.4a (coins; additive).** `config` also carries `coin_expiry_at` (ISO 8601 with an offset, or null meaning no expiry; a naive time is refused) and `redemption_hold_expiry_minutes` (1 to 525,600, default 10). A change is audited with before and after values (FR-TOP-20b); saving a past instant closes coin spending at once.
- **Challenge go-live (ED-C32; additive).** `config` also carries `challenges_live_since`: ISO 8601 with an offset (returned in `+05:30`), or null (the default). While null no challenge is issued; otherwise only attempts approved at or after it get one. A new value more than 5 minutes in the past is a 400 on `challenges_live_since`; null is always accepted.
- **Slice 4.4b (coins; additive).** `config` also carries `manual_adjustment_approval_threshold`: whole coins from 0 to 1,000,000,000, or null. A JSON integer only (a boolean, float or string is refused). Null means every Coin Manager adjustment waits for an Admin (fail-safe, SD-114 (3)). The value is never shown to a Coin Manager; they learn the outcome from 201 or 202 (section 9f).
- **Slice 4.11a1a (top-ups; additive).** `config` also carries three nullable top-up settings, each a JSON integer or null (a boolean, float or string is refused): `topup_coins_per_rupee` (whole coins per rupee, 1 to 10,000; **null means unset and top-ups are closed**, FR-TOP-3), `topup_min_amount_paise` and `topup_max_total_paise` (paise, whole rupees only, 100 to 1,000,000,000; null means no minimum or no maximum; the minimum may not exceed the maximum, a 400 on `topup_min_amount_paise`). Nothing is seeded: an Admin sets each, with a reason. Changing the rate does not revalue coins already issued. A Coin Manager gets 403 on every one of them (section 2.4: Admin only).
- The `PATCH /api/admin/config` response is the configuration as committed when the response is read (one consistent read, TD-36). It may therefore already include a change another Admin committed just after yours; send its `version` with your next change.
- **What the API guarantees for published text, and what a consumer must still do (TD-35).**
  - *Guaranteed:* every text value (information fields, day labels, campus and category names, link labels) is trimmed, length-bounded, never blank, and free of control and format characters (the zero-width joiner and non-joiner excepted, for Indic scripts and emoji sequences) and of line or paragraph separators. Every social-link `url` is an absolute `https://` URL made only of RFC 3986 characters, without the apostrophe: no quotes, `<`, `>`, backslash, backtick or non-ASCII (an internationalised host is given in its `xn--` form), with a DNS host name, a valid port and no credentials.
  - *Still the consumer's job:* HTML-escape every text value, campus names and labels included; attribute-encode URLs and open external links with `rel="noopener noreferrer"`; escape `<` when embedding the JSON in an inline `<script>`. The guarantees above reduce risk; they are not output encoding.

## 8. Admin accounts — LIVE-PENDING (committee-accepted, C-15, 2026-12-09; owner ratification of SD-81..SD-87 pending)
Access: **Admin only** (ED-C16, SD-122, 2026-12-11: the President and Vice President have exclusive control of staff accounts; this supersedes OD-11, under which an Event Coordinator managed Volunteers). Anonymous 401; every other role, the Event Coordinator included, 403 `FORBIDDEN` ("Only an Admin may do this.") before anything is read or written, except the lookup row below. Account summary (allowlist, never credentials):

`{"id", "name", "email", "phone", "role", "participant_type", "state", "security_state", "unique_user_id", "created_at", "is_self"}`

`is_self` is computed by the server (the row is the caller's own account) and is present on the admin account rows only; clients must not infer it.

Reasons (suspend, reinstate, role change, force reset, decisions) must be concise and factual and contain no credentials or unnecessary personal information. This is guidance only, not enforced by validation (owner decision SD-93).

| Endpoint | Access | Request | Success | Errors |
|---|---|---|---|---|
| `GET /api/admin/accounts` | Admin only | query `role`, `state`, `q` (name, email, SAP, Unique User ID), `page`, `page_size` | 200 list of summaries, oldest first | 400 invalid filter value |
| `GET /api/admin/accounts/lookup` | Admin, SideQuest Manager, Event Coordinator (the roles that may grant `PROCTOR`); each sees only accounts in its own authority that could be granted `PROCTOR` right now (active; a Volunteer only once approved, OD-31); never the caller | query `q`, required, trimmed, 2 to 100 characters; case-insensitive contains match on name or email, `%` and `_` match literally | 200 `{"ok": true, "results": [{"id", "name", "role", "email"}], "truncated": <bool>}`; ordered by name then id; at most 20 results, `truncated` is true when more matched | 400 `errors.q` missing, too short or too long; 403 `FORBIDDEN` any other role ("Only Admins, SideQuest Managers and Event Coordinators can look up staff accounts."); 401 anonymous |
| `POST /api/admin/accounts` | Admin only: any staff role (at most two Admins, SD-121) | `name, email, role, phone?` and nothing else (extra fields refused; no password or state can be sent) | 201 `{"account": <summary>}`; the account is `ACTIVE` + `PENDING_PASSWORD_SETUP` and a setup link is emailed | 400 (`errors.email` taken, bad `role`, unknown field); 403 role not creatable by the caller |
| `POST /api/admin/accounts/:id/suspend` | Admin only | `reason` (mandatory) | 200 `{"account": <summary>}`; ends the target's sessions and revokes its issued credentials | 404; 400 `errors.account` unless `ACTIVE`; 409 `errors.account` last active Admin |
| `POST /api/admin/accounts/:id/reinstate` | as suspend | `reason` | 200 `{"account"}`; state only, security state and credentials untouched | 404; 400 `errors.account` unless `SUSPENDED` |
| `POST /api/admin/accounts/:id/role` | **Admin only** | `role` (a staff role), `reason` | 200 `{"account"}`; the target's sessions end, so the role applies from next sign-in. Live permission grants the **new** role cannot hold are revoked in the same transaction (9a, C-3) | 404; 400 (`errors.role` same role or invalid; `errors.account` not a staff account); 409 last active Admin |
| `POST /api/admin/accounts/:id/credential-setup` | Admin only | `mechanism`: `SETUP_LINK` or `TEMPORARY_PASSWORD` (nothing else accepted) | see 8.1 | 403 (any other role); 404; 400 not a staff account or not `ACTIVE`; 409 last active Admin (`SETUP_LINK` on the only one) |
| `POST /api/admin/accounts/:id/force-password-reset` | **Admin only** | `reason` | 200 `{"account": {"id", "security_state": "FORCE_PASSWORD_RESET"}}`; all sessions end | 404; 400 not a staff account or neither `ACTIVE` nor `SUSPENDED`; **400 `VALIDATION_FAILED` `errors.account`** for an account still `PENDING_PASSWORD_SETUP` (SD-82, LIVE-PENDING: reissue its setup link instead) |
| `POST /api/admin/accounts/:id/recover` | **Admin only** (`RECOVER_PARTICIPANT_ACCOUNT`; ED-C4) | `email`, `identity_document` (`NMIMS_ID_CARD` for NMIMS, `GOVERNMENT_PHOTO_ID` for external), `reason` | 200 `{"account"}` with `security_state: FORCE_PASSWORD_RESET`; see 8.2 | 403 (other roles, or own account); 404; 400 `errors.account` (not an `ACTIVE` participant, or personal data removed), `errors.email`, `errors.identity_document`, `errors.reason`; 429 (10 attempts per Admin per hour); 503 |

**Admin cap (SD-121, owner policy 2026-12-11).** At most two Admin accounts may exist (the President and the Vice President). Every Admin not `SUSPENDED` counts, including one still pending password setup. Creating an Admin, promoting an account to Admin and reinstating a suspended Admin that would make a third are refused **409 `VALIDATION_FAILED`** with `errors.role` = "At most two Admin accounts may exist (owner policy: President and Vice President only).", decided under the active-Admin lock before anything is written, emailed or ended. The limit is a code constant, not a setting. Proved by `backend/tests/accounts/test_admin_cap.py` and `backend/tests_committed/test_admin_cap_races.py`.

### 8.1 `credential-setup` response contract (SD-68; accepted at Task 9 review)
Top-level fields, not nested under `account`; the response is `Cache-Control: no-store`.
- `SETUP_LINK` → `{"ok": true, "mechanism": "SETUP_LINK", "expires_at": null, "validity_hours": <int>}`. **`expires_at` is null by design:** the email worker mints the link when it sends it, so its expiry starts then. `validity_hours` is the window from sending. Clients must handle a nullable `expires_at`.
- `TEMPORARY_PASSWORD` → `{"ok": true, "mechanism": "TEMPORARY_PASSWORD", "expires_at": "<ISO 8601>", "temporary_password": "<value>"}`. The value is shown **in this response only**.
- **OD-35 (committee decision C-9, provisional interpretation; owner has not ratified):** `TEMPORARY_PASSWORD` is allowed on an account still pending setup, supersedes the setup link (a queued link email is cancelled) and moves the account to `MUST_CHANGE_PASSWORD`. It departs from the literal wording of FR-RBAC-14d.

### 8.2 Restoring a taken-over participant account (ED-C4, owner decision of 17 December 2026) — LIVE-PENDING
- **Before calling:** one Admin checks the person's identity in person (NMIMS: college ID card; external: government photo ID matched to the registration). Only the document **type** is sent and recorded, never its number or an image.
- **One transaction:** the new `email` is set (NMIMS: college domain only; unique platform-wide, the refusal names no account); every session ends; the password is made unusable; codes, reset tokens, queued credential emails and pending email or SAP ID changes are ended; `FORCE_PASSWORD_RESET` is set; one `identity.account_recovered` audit row carries the reason, the document type and no address.
- **Emails:** a password reset code to the **new** address; the `email_changed` notice to the **old** one.
- **The person then** uses the forgotten-password flow (6.5) with the new address. The Admin never sees a password, code or token.
- **Not changed:** name, phone, SAP ID, Unique User ID, registrations, coins. A `SUSPENDED` account is reinstated first (FR-TEAM-15n). Calling it again corrects a mistyped address. Staff accounts are out of scope.

## 9. External approval queue — LIVE (Admin only; anonymous 401, other roles 403)
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `GET /api/admin/accounts/external` | `page`, `page_size` | 200 list, oldest first, **only email-verified applications** (`PENDING_APPROVAL`). Entry: `{"id", "name", "email", "phone", "institution", "city", "year", "program", "state", "submitted_at", "id_document"}`; `id_document` is the download path or `null` | — |
| `GET /api/admin/accounts/:id/id-document` | — | The file as an attachment (`Content-Type` from the file's own signature, `nosniff`, `no-store`, sandboxed CSP). Not JSON; use a normal authenticated download. Each download is audited (`identity.id_document_viewed`: the acting Admin, the applicant and the time, ids only) before the file is returned | 404 `NOT_FOUND` (no such external account or no document; also once the retention rule has deleted it, 89 days after the latest Admin decision, SD-92 / SD-109) |
| `POST /api/admin/accounts/external/:id/decision` | `decision` (`APPROVE` or `REJECT`), `reason` (mandatory for both) | 200 `{"account": {"id", "state", "unique_user_id"}}`; approval issues the Unique User ID and activates; the applicant is emailed | 404 `NOT_FOUND`; 400 `errors.decision` when the application is not awaiting a decision (decided or reapplied meanwhile) |

## 9a. Permission grants (Task 11) — LIVE-PENDING (committee decisions C-1..C-8; owner ratification of OD-33 and OD-34 pending)
Named permissions are held by staff accounts through grants. SRS §15.4a, FR-RBAC-3a, FR-RBAC-8, FR-RBAC-9. **ED-C17 (SD-123, 2026-12-11): Admin only.** Only the President and Vice President (Admin) grant, revoke, list or look up permissions; this supersedes the earlier delegation of `PROCTOR` to the SideQuest Manager and the Event Coordinator, whose rows and scope rules below are kept as history (they are unreachable now). Anonymous 401; every role other than Admin 403 `FORBIDDEN` before the body is read or anything is written. A grant and a revoke both need a **`reason`** (required, at most 2000 characters; 400 `errors.reason` when missing or blank), recorded in the audit row with the acting Admin, the holder, the timestamp and the reason. The routes are not on any gate allowlist, so a restricted-session or pending-state account gets the gate's 403. Proved by `backend/tests/access/` (`test_grants.py`, `test_grant_scope.py`, `test_grant_scope_schema.py`, `test_revocation_sessions.py`, `test_capabilities.py`, `test_grant_expiry.py`) and `backend/tests_committed/test_grant_concurrency.py` and `test_grant_scope_races.py`.

**Catalogue (C-2):** `PROCTOR`, `SIDEQUEST_MANAGE`, `SIDEQUEST_REVIEW`. `EVENT_MANAGE` is implicit in the Event Coordinator role and is never stored or accepted. Unknown values are refused on `permission`.

| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /api/admin/permissions/grant` | `account_id` (integer), `permission`, optional `expires_at` (ISO 8601 with offset, strictly in the future; `null` or absent = no expiry), optional `scope` (9a.1). `reason` (required). Nothing else: any other field is refused 400 "This field is not accepted." | **201** `{"ok": true, "grant": {...}}` | below |
| `POST /api/admin/permissions/revoke` | `grant_id` (integer), `reason` (required, at most 2000 characters) | **200** `{"ok": true, "grant": {...}}` with `status: "REVOKED"` | below |
| `GET /api/admin/accounts/:id/grants` | query `page`, `page_size` | 200 paginated list (3) of grants, live ones first, then newest first; every status is included | 404 no such account; 403 target outside the caller's authority |

**The `grant` object:** `{"id", "account_id", "permission", "scope", "granted_by", "granted_at", "expires_at", "revoked_by", "revoked_at", "status"}`. `status` is `ACTIVE`, `EXPIRED` or `REVOKED`, computed from the grant row alone. `scope` is `null` or an event (9a.1; the lab-session scope arrives with 4.8, so FR-RBAC-3c stays Partial). `expires_at` is returned in UTC. The grant response is where a non-Admin grantor gets the `id` to revoke with.

**Who may call, and on whom (C-2, C-6; provisional where marked):**

| Caller | May grant and revoke | On which accounts | May list grants of |
|---|---|---|---|
| Admin | every permission | any account that may hold it | any account, every permission |
| SideQuest Manager | `PROCTOR` only | SideQuest Managers, Event Coordinators and Volunteers | those accounts, `PROCTOR` grants only |
| Event Coordinator | `PROCTOR` only, **always scoped to one of their own events** (9a.1) | **Volunteers only** (provisional) | Volunteers, `PROCTOR` grants only; unscoped grants and grants on their own events |

Who may **hold** a permission: `PROCTOR` goes to a SideQuest Manager, Event Coordinator or Volunteer; `SIDEQUEST_MANAGE` and `SIDEQUEST_REVIEW` go to Event Coordinators only. The holder must be `ACTIVE`; a Volunteer must also have security state `NONE` (OD-31). **No one may grant or revoke their own permissions** (provisional). The acting account must itself be `ACTIVE` with security state `NONE`.

**Errors** (existing codes only; the grant and revoke routes check in this order):

| Situation | Status, code, field |
|---|---|
| Not signed in | 401 `AUTHENTICATION_REQUIRED` |
| Caller's role may not manage permissions | 403 `FORBIDDEN` |
| Permission not the caller's to grant; own account; target role outside the caller's authority; caller not `ACTIVE` / security state not `NONE` | 403 `FORBIDDEN` |
| Unknown or non-integer field value, unknown `permission`, `expires_at` not in the future or not a date-time, a field not accepted | 400 `VALIDATION_FAILED` on that field |
| Target role cannot hold the permission, target not `ACTIVE`, Volunteer not yet approved | 400 `VALIDATION_FAILED`, `errors.account_id` |
| Target already holds a live grant of that permission (**one live grant per account and permission**, C-4) | 400 `VALIDATION_FAILED`, `errors.permission` |
| Unknown `account_id` (grant, after the caller's own checks) or unknown `grant_id` (revoke) or unknown account in the grants view | 404 `NOT_FOUND` |
| The grant is already revoked or has expired | 400 `VALIDATION_FAILED`, `errors.grant_id` |

A non-Admin caller can tell, from 404 versus 403, whether an account or grant exists and its role class (recorded, not changed: it follows from C-6 and the earlier Admin-account precedent).

**Sessions (C-1; OD-33, owner ratification pending):**
- **Revoking ends every session of the holder** in the same transaction, so the holder's next request is 401 and a replayed cookie is refused. The revoking account's own sessions are untouched.
- **Granting ends no session**, and **a grant's expiry ends none**: the grant simply stops counting at `expires_at`.
- A **role change** revokes, in its own transaction, every live grant the new role cannot hold (audited as `access.permission_revoked`); the role change already ends the sessions.
- For awareness: revoking a grant just made works as a forced sign-out of the holder; and a grant held by a suspended account counts again after reinstatement.

**What counts as held (C-3).** `permissions` on `/me` (6.1) and every server-side check read the same selector on every request, never cached in the session: not revoked, `expires_at` null or later than now, the holder's current role may hold it, the holder `ACTIVE`, and (Volunteer) security state `NONE`. The grants view's `status` is looser (it shows `ACTIVE` for a grant whose holder is suspended); use `/me` for what the signed-in account may do.

**Audit (FR-AUD-1):** `access.permission_granted`, `access.permission_revoked`, and `access.permission_expired` (written by a background sweep about once a minute, actor `SYSTEM`; a lapsed grant is refused at `expires_at` whether or not the sweep has run).

### 9a.1 Grant scope (slice 4.3 CP-6; FR-RBAC-3c; SD-106 (5); plan 4.3 sections 3.9 and 6.4)
**Request.** `scope` is `null` or absent (platform-wide), or `{"type": "EVENT", "event_id": <positive integer>}`. Nothing else is accepted inside it: an unknown key is 400 `errors["scope.<key>"]` "This field is not accepted.". `type` other than `EVENT` (for example `LAB_SESSION`) is 400 `errors["scope.type"]` "Lab-session scope arrives with SideQuest.". An `event_id` that is not a positive integer is 400 `errors["scope.event_id"]`.

**Response and `/me`.** `grant.scope` and each entry of `/api/auth/me` `permissions[]` (additive) are `null`, or `{"type": "EVENT", "event_id": 12, "event_ref": "EV-…", "title": "…"}`. The grants list carries `scope` too. A grant scoped to an **archived** event confers nothing: it is left out of `/me`, and the grants view still lists it with its status and `effective: false`.

**Rules.**
- The event must exist, must not be archived and must have SideQuest linkage (`requires_sidequest_linkage`): otherwise 400 `errors["scope.event_id"]` ("There is no such event.", "This event is archived.", "This event does not use SideQuest, so a Proctor scope on it means nothing.").
- The one-live-grant rule (C-4) is per (account, permission, scope): `errors.permission` "This account already holds this permission." when that exact scope is held. An unscoped grant and one or more scoped grants of the same permission may coexist. The database backs the rule with an exclusion constraint, so two concurrent identical grants give one 201 and one 400 with the same message.
- **An Event Coordinator's `PROCTOR` grant must be scoped to an event the Coordinator is effectively assigned to.** Without a scope: 400 `errors.scope` "Name one of your events: an Event Coordinator's Proctor grants are always for a single event.". An Admin may grant unscoped or scoped; the SideQuest Manager's rule is unchanged (scoped or unscoped, any event).
- **Foreign events reveal nothing.** The assignment is checked before anything about the event is read. For any event id the Coordinator is not assigned to (live, draft, archived, non-SideQuest or unknown) the response is the same 403 `FORBIDDEN` with the fixed message "You may grant Proctor only on your own events.", byte-identical, with no title or reference.
- **Revoking.** An Event Coordinator revokes only a `PROCTOR` grant scoped to an event they are assigned to. A grant scoped to any other event, **and an unscoped grant**, is 403 `FORBIDDEN` "You may revoke Proctor grants only on your own events." (an Admin or SideQuest Manager revokes those). An unknown `grant_id` stays 404. Grants an Event Coordinator made unscoped before 4.3 stay valid.
- **Who sees what.** The grants list for an Event Coordinator viewer holds unscoped grants and grants scoped to the viewer's own events only; an Admin or SideQuest Manager sees all.
- **Audit.** `access.permission_granted`, `_revoked` and `_expired` rows of a scoped grant carry the event's `ref` in `event_ref` and a `metadata.scope` of `{"type", "event_id", "event_ref"}`; an unscoped grant's rows have no `scope` key and an empty `event_ref`.

**For server code (not an API).** A grant is read through two selectors: `listed_grants` lists (the grants view and `/me`) and never authorises; `has_permission(account, permission, *, context)` decides, and `context` is required: `NO_CONTEXT` counts only unscoped grants, and an `EventContext` built by `events.scope.grant_context(event)` from an event row read under the caller's lock also counts grants scoped to that event while it is not archived. A request field is never a context.

## 9b. Events (slice 4.3)
The event endpoints are documented with the slice (plan `docs/phase-4/4.3-EVENTS-CP0-PLAN.md` section 6). One client rule is fixed here (owner decision SD-108 (2)): an event's `description` is **Markdown source**, never HTML, at most 10,000 characters. Clients render it with **raw HTML disabled** (and must not insert it into the page as HTML), so a description cannot carry script. It is stored and returned exactly as sent (line breaks and tabs kept; other control characters refused).

### 9b.1 Public event feed and schedule (slice 4.2b) — LIVE-PENDING (TD-50; SD-113)
Anonymous, `GET` and `HEAD` only, through the same caching and rate limits as 9d. Plan `docs/phase-4/4.2b-EVENT-FEED-CP0-PLAN.md` section 4.

| Route | Body (after `ok`) |
|---|---|
| `GET /api/events` | Paged list (`count, next, previous, results`; 500 per page by default and at most) of event objects, plus `exhibits: [{slug, title, description}]` |
| `GET /api/events/:slug` | `{event}`. A retired slug answers with the same event and its current `slug` |
| `GET /api/schedule` | `{provisional, days: [{day, label, date, slots: [{start, end, starts_at, ends_at, venue, note, event: {id, slug, title, category}}]}]}`, the days exactly as in `GET /api/fest` |

- **Event object.**
  - **Identity:** `id` (the event reference `EV-XXXXXXXX`), `slug`, `parent_exhibit` (`{slug, title}` or null).
  - **Description:** `title`, `organising_club`, `category`, `description`.
  - **Participation:** `participation_mode`, `min_team_size`, `max_team_size`.
  - **Cost and size:** `fee_type`, `fee_amount` (integer paise), `capacity`, `places_remaining`, `base_coin_reward`.
  - **Options (slice 4.6a1, additive):** `option_required` (boolean) and `options` (`[{title}]`, active options by display order, then title). A registration names an option by its title, ignoring case.
  - **Schedule:** `slots` (`[{day, date, start, end, starts_at, ends_at, venue, note}]`).
  - **Eligibility and registration:** `eligibility` (`{participant_types, years, campuses, programmes, prior_events}`), `registration_state`, `registration_open`, `registration_opens_at`, `registration_closes_at`, `roster_lock_at`.
- **`id`** is stable and never reused. Merge your own editorial content by `slug` (FR-API-18); a slug changes only with an Admin's confirmation (FR-API-19).
- **Which events.** Only publicly visible events appear (PUBLISHED through SETTLED, not archived). Any other slug is 404, exactly like an unknown one.
- **Registration.** Use `registration_open` for a "Register" button; `registration_state` says why it is closed. The server decides at submission (FR-CFG-18; slice 4.6a).
- **Capacity.** `capacity` and `places_remaining` count teams for TEAM events; `places_remaining: 0` means full and null means uncapped. From slice 4.6a1 `places_remaining` also subtracts the places held by unpaid orders (live reservations); a lapsed hold stops counting at its expiry and the figure is refreshed within a minute.
- **Times.** `start` and `end` are festival-local `HH:MM`; `end: null` means "onwards". `starts_at`, `ends_at` and every timestamp are ISO 8601 with `+05:30`.
- **Markdown.** An event's and an exhibit's `description` are Markdown source (SD-108 (2), SD-113): render with raw HTML disabled. Links are `https` or `mailto`, and there are no images. Every other text field is plain text.
- **Eligibility.** Every listed constraint applies; an empty list or null means no restriction of that kind. `prior_events` lists only announced events, so it can be shorter than the real requirement.
- **Speakers** of an event come from `GET /api/speakers?event=<slug>` (9d).
- **Parameters.** Only `page` and `page_size` are read. `format` and `Accept` are answered by the framework before the view (an unknown format is 404, an unacceptable `Accept` 406).

## 9c. Email templates and the email log (slice 4.7a) — LIVE-PENDING (TD-46; SD-110, SD-111)
Admin only (`CONFIGURE_PLATFORM` for templates, `VIEW_FULL_AUDIT` for the log); anonymous 401, every other role 403. Not part of Team A's contract. Plan `docs/phase-4/4.7a-EMAIL-TEMPLATES-CP0-PLAN.md` section 6.

| Route | Notes |
|---|---|
| `GET /api/admin/email-templates` | Every registered template, in registry order: `key, label, trigger, kind (CREDENTIAL, SECURITY or NOTICE), version, source (BUILT_IN, ADMIN or RESET), valid, changed_at, changed_by` |
| `GET /api/admin/email-templates/:key` | Placeholders, `rules` (text lines), `built_in {subject, body}`, and `current {version, source, subject, body, valid, problems, changed_at, changed_by, reason}`. `current` always carries the effective text; `problems` is `{field: message}` |
| `PUT /api/admin/email-templates/:key` | `{version, subject, body, reason}`; a stale `version` or a lost race is `409 VALIDATION_FAILED` with `errors.version`; an unchanged text is `400` "The request changes nothing." |
| `POST /api/admin/email-templates/:key/reset` | `{version, reason}`: back to the built-in text, as a new version. A template already on its built-in text refuses it as a no-op |
| `POST /api/admin/email-templates/:key/preview` | `{subject, body}`: the same checks as a save (same `400` errors), rendered with fixed sample values. Writes nothing, sends nothing, mints nothing |
| `GET /api/admin/email-templates/:key/versions` | The history, newest first; versions are never changed or deleted |
| `GET /api/admin/email-log` | Every email, newest first. Filters: `template`, `state` (`PENDING`, `SENT`, `FAILED`), `trigger`, `recipient` (exact, ignoring case), `account`, `correlation_id`, `from`, `to` (as in 13a). Rows carry `template_version` (null: the built-in text, or never rendered). No body is ever stored |

- **Template language.** `{{ name }}` only, one pass, from each template's placeholder list; nothing is evaluated, and HTML is sent as typed in a plain-text email (SD-110 (2)).
- **Guards.** Credential templates (the three code emails and the staff setup link) need their code or link exactly once, in the body only; credential and security templates (the password-changed alert) refuse links, domain names, `@` signs and IP addresses; credential templates refuse runs of four or more digits. A stored name holding a link or such a digit run is left out of every email.
- **Fixed security text (N-7).** `temporary_password_notice` (sent to an Admin whom the other Admin issued a temporary password) always carries a code-owned statement above the body (when it happened, and the issuing Admin's name, sign-in email and account number) and the prefix `[Temporary password issued]` before the subject. An edit, a reset or a later version cannot change or remove them; the editable subject and body follow them. The preview shows both (with sample values) and `rules` says so; `built_in` and `current` hold only the editable text.
- **Fallback.** If a stored text fails the running release's checks, the built-in text is sent and the template shows `valid: false`.

## 9d. Public content: sponsors, speakers, FAQ (slice 4.2a); events and schedule (slice 4.2b, 9b.1) — LIVE-PENDING (TD-48, TD-50; SD-112, SD-113)
Anonymous, `GET` and `HEAD` only; only active sponsors and speakers and published FAQ entries are ever returned. Public payloads carry no internal ids. Plan `docs/phase-4/4.2a-CONTENT-CP0-PLAN.md` section 6.2.

| Route | Body (after `ok`) |
|---|---|
| `GET /api/sponsors` | `tiers: [{name, description, sponsors: [{name, website_url, logo}]}]`, tiers and sponsors in the Admin's display order; empty tiers omitted |
| `GET /api/speakers?kind=SPEAKER\|JUDGE&event=<slug>` | Paged list (`count, next, previous, results`; 500 per page by default and at most): `{kind, name, title, organisation, biography, photo, event: {slug, title} \| null, session_title, session_time}`. The event and session fields are null unless the linked event is publicly visible |
| `GET /api/faq?category=` | Paged list as above: `{question, answer, keywords, category}` in display order; `keywords` keep their stored order |
| `GET /api/content/images/:name` | The image bytes (`image/png` or `image/jpeg`); `logo` and `photo` above are `{url, width, height}` or null, with `url` a path on this API |

- **Markdown.** A FAQ `answer` and a speaker `biography` are **Markdown source** (SD-112 (1), SD-108 (2) rules): render with **raw HTML disabled**, never insert as HTML. Links are `https` or `mailto` only. Every other text field (names, titles, a tier description, a FAQ question and category, keywords) is **plain text**: show it as text, never as Markdown or HTML.
- **Caching.** Every JSON response has a strong `ETag` and `Cache-Control: no-cache`: send `If-None-Match` and a `304` means unchanged. Images are `public, max-age=3600` with an ETag, so a removed image can stay in a browser for up to an hour. A response that sets a cookie is always `private, no-store`.
- **Images** are re-encoded from PNG or JPEG with metadata removed; they carry `X-Content-Type-Options: nosniff` and a sandbox Content-Security-Policy, and may be used cross-origin in `<img>`.

## 9e. Coins: a participant's own balance and history (slice 4.4a) — LIVE-PENDING (TD-52; SD-114, SD-115)
Signed-in participants only (`VIEW_OWN_COINS`); anonymous 401; any other role 403 `FORBIDDEN`; GET only. Each route answers only about the caller: neither takes an id. Plan `docs/phase-4/4.4-LEDGER-CP0-PLAN.md` section 7.

| Route | Body (after `ok`) |
|---|---|
| `GET /api/coins/balance` | `confirmed_balance`, `active_holds`, `available_balance`, `coin_expiry_at` (ISO 8601 with `+05:30`, or null), `spending_closed` (boolean). A participant with no coins yet gets zeros |
| `GET /api/coins/history?page=&page_size=` | Paged list (50 a page by default, at most 200), newest first: `{transaction_id, type, effect, amount, balance_change, balance_after, available_after, shortfall, linked_transaction_id, source_type, created_at}` |

- **Spend only what is available.** Offer `available_balance` for spending, never `confirmed_balance`: coins under an active hold (a pending prediction stake or redemption) are part of the balance but cannot be spent (SD-114 (1)).
- **Expiry.** Show `coin_expiry_at` when it is not null (FR-TOP-21). When `spending_closed` is true, new spending is refused; holds placed before the cut-off still complete (SD-114 (2)).
- **`effect`** is one of `CREDIT`, `DEBIT`, `HOLD`, `SETTLE`, `RELEASE`, `NONE`. A `HOLD` reserves coins without moving the balance; `SETTLE` spends them; `RELEASE` returns them. Amounts are whole coins.
- **No internal ids, keys or actors** appear. Vendor settlement records are not shown. A `reason` field may be added later (additive, section 14).
- **`reason`** (since slice 4.4b, SD-116): on a manual credit or debit, an adjustment, a reversal or a top-up reversal, the text staff wrote for the participant; null on every other row. Display it as plain text (escape it). A rejection or cancellation note, or an Admin comment, never appears.
- **Account state.** A participant who is not ACTIVE keeps their balance and can read it; while not active they cannot spend or earn rewards for their own actions, though batch payouts and staff corrections still arrive (SD-115).

## 9f. Coins: staff adjustments, approvals and reversals (slice 4.4b) — LIVE-PENDING (TD-54; SD-114, SD-116)
Staff only: anonymous 401; a role without the route's capability 403 `FORBIDDEN`, judged before any lookup, so an unknown reference also answers 403. Capabilities: `VIEW_COIN_LEDGER` and `ADJUST_COINS` are Admin and Coin Manager; `APPROVE_COIN_ADJUSTMENTS` is Admin only. Plan `docs/phase-4/4.4b-ADJUSTMENTS-CP0-PLAN.md` section 6. No rate limit, as for the other staff routes.

| Route | Capability | Body | Success |
|---|---|---|---|
| `POST /api/admin/coins/adjust` | `ADJUST_COINS` | `unique_user_id`, `kind` (`MANUAL_CREDIT`, `MANUAL_DEBIT` or `ADJUSTMENT`), `amount` (whole coins), `reason`, `direction` (`CREDIT` or `DEBIT`, `ADJUSTMENT` only), `linked_transaction_id` (`ADJUSTMENT` only: the entry it corrects) | **201** applied at once; **202** waiting for an Admin. Body `{request, replayed}` |
| `GET /api/admin/coins/adjustments?state=&kind=&page=&page_size=` | `ADJUST_COINS` | — | Paged request rows, newest first |
| `GET`/`POST /api/admin/coins/reversals` | `ADJUST_COINS` | POST: `transaction_id` (the entry to reverse), `reason` | GET: paged request rows (`?state=`). POST: 201 or 202 as above |
| `POST /api/admin/coins/{adjustments,reversals}/:id/approve` | `APPROVE_COIN_ADJUSTMENTS` | `note` (optional, staff only) | 200 `{request, replayed}`; the entry is posted |
| `POST /api/admin/coins/{adjustments,reversals}/:id/reject` | `APPROVE_COIN_ADJUSTMENTS` | `reason` (staff only) | 200 |
| `POST /api/admin/coins/{adjustments,reversals}/:id/cancel` | `ADJUST_COINS`, the requester only | `reason` (staff only) | 200 |
| `GET /api/admin/coins/participants/:unique_user_id` | `VIEW_COIN_LEDGER` | — | `{participant, balance, holds, open_requests}` |
| `GET /api/admin/coins/participants/:unique_user_id/history` | `VIEW_COIN_LEDGER` | — | Paged staff history rows, newest first |
| `GET /api/admin/coins/entries/:transaction_id` | `VIEW_COIN_LEDGER` | — | One staff history row plus `participant`, `reversible`, `not_reversible_because`, `reversal_request`, `preview` (informational; approval judges again) |

- **Idempotency.** Every `adjust` and reversal `POST` needs an `Idempotency-Key` header: 8 to 64 letters, digits, hyphens or underscores. Retrying the same body with the same key returns the original request with `replayed: true` and its original status; the same key with a different body is 409 `VALIDATION_FAILED` with `errors.idempotency_key`.
- **Unknown fields are refused** (400 `VALIDATION_FAILED`, "Not a field of this request."), so a misspelt field never silently does nothing.
- **Approval (SD-114 (3)).** Only a Coin Manager's requests wait for an Admin (202): every reversal, and an adjustment whose amount is above the Admin-set threshold or when no threshold is set. An Admin's own adjustment or reversal applies at once (201). Nobody decides their own request (403), and only the requester may cancel one (403 otherwise).
- **Request row** (`request`): `{id, kind, participant {unique_user_id, full_name, state}, amount, direction, linked_transaction_id, target_transaction_id, reason, state (PENDING_APPROVAL, APPLIED, REJECTED, CANCELLED), approval_required, requested_by {name, role_at_request, still_permitted}, created_at, decided_by, decided_at, decision_reason, transaction_id, shortfall}`. `still_permitted` false flags a requester who was demoted or suspended since; an Admin can still decide the request.
- **Staff history row:** the participant's 9e row plus `direction`, `held_after`, `reason`, `actor {type, name}`, `correlation_id`, `hold`, `reversed_by`, `request`. Public references only: no idempotency key, raw source id or threshold ever appears.
- **Reversal clamp (SD-114 (5)).** Reversing a credit the participant has partly spent takes what is available and records the rest as `shortfall`; the balance never goes negative.
- **Errors.** 400 `VALIDATION_FAILED` (a field missing or malformed; `errors` per field). 404 `NOT_FOUND` (unknown participant, entry or request). **409** with `errors.state` when the request is no longer PENDING_APPROVAL (refetch the list); with `errors.transaction_id` when the entry cannot be reversed (a reversal, a top-up or expiry entry, an entry that moved no coins, already reversed, or a reversal already waiting); with `errors.linked_transaction_id` when the linked entry belongs to someone else or moved no coins; and `INSUFFICIENT_COINS` (`errors.amount`) for a debit larger than the available balance. 503 with `Retry-After` on a database timeout.
- **Reasons.** The request's `reason` is the text the participant sees on the entry in their coin history (SD-116); show staff "The participant sees this reason" beside the field. Rejection and cancellation reasons and approval notes are staff-only.

## 9k. Registration checkout (slice 4.6a1) — LIVE-PENDING (plan `docs/phase-4/4.6a-CHECKOUT-CP0-PLAN.md`; CP-0 adoption `docs/phase-4/4.5-4.6a-CP0-ADOPTION.md`)
Participant routes. Anonymous 401; a signed-in account that is not an ACTIVE participant is refused at the gate as in section 4 (`ACCOUNT_NOT_ACTIVE`, `APPROVAL_PENDING`, `APPROVAL_REJECTED`, `PASSWORD_CHANGE_REQUIRED`) and any staff role gets 403 `FORBIDDEN`, judged before any lookup. Capabilities `REGISTER_FOR_EVENTS` and `VIEW_OWN_REGISTRATIONS` (Participant only).

| Route | Body or query | Success |
|---|---|---|
| `POST /api/registrations/validate` | `{events: [{event, option?}], expected_total_amount?}` | 200 `{ok, checkout_allowed, total_amount, line_items, blocking}` |
| `POST /api/registrations` | the same, with `expected_total_amount` **required**, and an `Idempotency-Key` header | 201 `{ok, replayed, order}` |
| `GET /api/registrations?page=&page_size=` | — | Paged own registrations, newest first |
| `GET /api/registrations/:RG-ref` | — | `{ok, registration}` |
| `GET /api/orders?page=&page_size=` | — | Paged own orders, newest first |
| `GET /api/orders/:OR-ref` | — | `{ok, order}` with `created_at`, `expired_at` and `state_history` |

- **Selection.** `event` is the event's slug (a retired slug works); `option` is an option title (see 9b.1), required when the event has `option_required`. One to 20 events; the same event twice is 400 on `events[j].event`. The profile (year, campus, programme, participant type) comes from the signed-in account, never from the body; an unknown key is 400 "This field is not accepted.".
- **Dry run.** Call `validate` on the review step: it takes no lock and writes nothing, and it is advisory. The submit decides. `blocking` has one item per event that cannot be registered, with `code` one of `NOT_FOUND`, `REGISTRATION_CLOSED`, `DUPLICATE_REGISTRATION`, `VALIDATION_FAILED` (the option), `ELIGIBILITY_FAILED` or `EVENT_FULL`, and `field` the payload path. An unknown, draft or archived event is `NOT_FOUND`, worded identically ("This event is not available."), so a hidden event cannot be told from a missing one. An unmet prerequisite names only announced events and says "an event not yet announced" for the rest.
- **Submit.** One order holds one registration, one reservation and one line item per event, created `PENDING_PAYMENT`; every place is held until `reservation_expires_at` (now plus `registration_hold_minutes`). If any event is blocked the whole submit is 409 `CHECKOUT_BLOCKED` and nothing is stored or reserved. A prerequisite chosen in the same checkout does not satisfy its dependent: the prerequisite must already be a confirmed registration.
- **The order.** `{order_id: "OR-…", state, total_amount (paise), reservation_expires_at, payment, line_items: [{event (slug), registration_id: "RG-…", fee_amount, mode, option, registration_state}]}`. **`payment` is null in this slice:** checkout writes no payment, and the payments slice reads and writes it. Pay with `POST /api/payments/initiate` and the order id once that route is available.
- **`Idempotency-Key`** (FR-API-6) is required: 8 to 64 letters, digits, hyphens or underscores. Reuse one key to retry the same body; use a new key after any change. A replay returns **the same order in its current state** (a replay after expiry shows EXPIRED) with `replayed: true` and status 201; the same key with a different body is 409 `VALIDATION_FAILED` on `errors.idempotency_key`. Only a created order uses up a key: a blocked or refused submission stores nothing, so the key can be used again.
- **Expiry.** An order that is not paid by `reservation_expires_at` expires within about a minute: its places return, its registrations become `VOID` with `void_reason` `ORDER_EXPIRED`, and no email is sent. An order cannot be paid at or after `reservation_expires_at`, even while it still reads AWAITING_PAYMENT. After a lapse the same participant may register again at once.
- **INTERIM refusals.** Team events (and any team key) are 400 "Team registration opens with a later release." until team registration is built. An order whose total is 0 (every selected event free) is **no longer refused** (slice 4.6b1, section 9p): it is PAID in the 201 itself.
- **Totals.** If `expected_total_amount` differs from the total the server computes now, the submit is 409 `VALIDATION_FAILED` on `errors.expected_total_amount` and nothing is stored: show the new total and ask again.
- **Limits.** At most a small number of orders per account per window (429 `RATE_LIMITED` with `Retry-After`; sized by the sign-in failure settings). A database timeout is 503 with `Retry-After`; nothing was written.
- **Own data only.** Another participant's reference answers 404 exactly like an unknown one; a malformed reference is the generic 404.
- **No email** is sent for an order's creation or expiry.

### 9k.1 Staff registration reads (slice 4.6a2) — LIVE-PENDING
Read only, no audit. Capability `VIEW_EVENTS` (Admin and Event Coordinator; no other staff role and no participant: 403 `FORBIDDEN`, judged before any lookup; anonymous 401). Scope (ED-35, ED-C16; FR-RBAC-6): an Admin sees every event; an Event Coordinator only the events it is effectively assigned to, judged on the account as stored now.

| Route | Success | Refusals |
|---|---|---|
| `GET /api/admin/events/:id/registrations?state=&q=&page=&page_size=` | Paged `{ok, count, next, previous, results, event}`, newest first. `results[]` is `{registration_id, participant {name, unique_user_id}, state, option, is_paid, void_reason, order_id, created_at}`; `event` is `{id, ref, slug, title, capacity_limit, places_taken, places_reserved, places_remaining}` (`places_remaining` null when there is no limit) | 404 unknown event; **403** a Coordinator on an event it is not assigned to; 400 `errors.state` (not one of the six registration states, exact case) or `errors.q` (over 100 characters or a control character, so a NUL is a 400); 404 for a page past the end |
| `GET /api/admin/registrations/:RG-ref` | `{ok, registration}` with the list fields plus `event {id, ref, slug, title}`, `fee_amount`, `mode`, `paid_at`, `voided_at` and `order {order_id, state, reservation_expires_at, created_at, expired_at, payment {payment_id, state} or null, state_history [{from, to, at}]}` | **404** for an unknown reference **and** for a Coordinator's foreign one (the same body, so a reference cannot be probed) |

- `q` matches the participant's name or Unique User ID, case-insensitively, as a literal substring (`%` and `_` are not wildcards).
- **Personal data (NFR-PRIV-1, ED-35).** The participant appears by name and Unique User ID only: never email, mobile, SAP ID, year, campus, gender, welfare or emergency data. The order is shown only as far as this registration concerns it: its other line items (other events) and its total are left out.
- Each response is one consistent snapshot. `POST`, `PUT`, `PATCH` and `DELETE` are 405.

## 9p. Payment confirmation, Base Coins and the registration QR (slice 4.6b1) — LIVE-PENDING (plan `docs/phase-4/4.6b-PAYMENT-CONFIRMATION-CP0-PLAN.md`; adoption `docs/phase-4/4.6b-4.11a-CP0-ADOPTION.md`; ED-21, ED-22)
No new route. The registration and order reads of 9k gain fields (additive, section 14). Nothing here is a payment path of its own: the registration order is confirmed only by the payments core's verified webhook (9i) or by an Admin applying a missed capture.
- **Poll, never trust a redirect.** After paying, poll `GET /api/orders/<OR-ref>` until `state` is `PAID`, `FAILED` or `EXPIRED`. A client-side success page is not payment (FR-PAY-5).
- **A PAID order.** Its registrations are `CONFIRMED` (with `confirmed_at`, `base_coins_awarded` and a `qr`), or `PENDING_TEAM_CONFIRMATION` when the account was not active when the payment arrived (`is_paid` true, no coins, `qr` null; ED-21). Places move from reserved to taken. The order gains `paid_at` and `failed_at`; `state_history` gains the PAID or FAILED row.
- **Base Coins.** The event's reward at the moment of confirmation (an Admin's later change never alters coins already issued) is credited once per registration as a ledger entry of type `REGISTRATION_REWARD`; a reward of 0 credits nothing. Amounts are Admin event fields; nothing is fixed in code.
- **A FAILED order cannot be paid again** (no retry): `POST /api/payments/initiate` answers 409 `RESERVATION_EXPIRED`. Submit a new registration (capacity is checked again). A payment that times out before the hold (an Admin setting below the hold, ED-22) also fails the order.
- **An all-free selection** (`expected_total_amount: 0`) is PAID in the 201: `state: "PAID"`, `payment: null`, line items `CONFIRMED`; a replay of its key returns the order as it is now. Initiating payment for it is 409 `ORDER_ALREADY_PAID`. **The 4.6a1 INTERIM refusal of all-free selections is removed.**
- **The registration.** `{..., is_paid, void_reason, paid_at, confirmed_at, base_coins_awarded, qr: {payload} | null, ...}`. `qr` is present only while the state is `CONFIRMED` or `CHECKED_IN`; `confirmed_at` and `base_coins_awarded` are null until then.
- **The QR.** Encode `qr.payload` byte for byte as a QR code (byte mode, error correction M or higher). Treat it like a ticket: never log, cache or send it to analytics; do not display or store it beyond the screen. It is computed per read and signed; each `registration_confirmed` email also attaches it as a PNG (`qr-<RG-ref>.png`, error M, generated by `segno`; 4.6b2). Only the owner can read it (another participant's ref is 404).
- **Webhook.** Unchanged (9i): 200 for every verified delivery, 503 for a transient failure (the gateway retries). Late captures are recorded, never applied (SD-120 B3).
- **Confirmation emails (4.6b2).** Payment capture confirms each eligible registration and queues one `registration_confirmed` email per child (to that child's participant, with the `qr-<RG-ref>.png` attachment) plus one `registration_payment_confirmed` email per paid order (`total_amount > 0`). All-free orders (`total_amount: 0`) queue `registration_confirmed` with no payment email.

## 9s. Check-in and attendance (slice 4.6e) — LIVE-PENDING (plan `docs/phase-4/4.6e-CHECKIN-CP0-PLAN.md`; CI-1 to CI-17, B-1 to B-5; ED-35, ED-C16)
Staff routes, all `Cache-Control: private, no-store`, all errors the usual envelope. Capabilities (no named permission confers any): `CHECK_IN_PARTICIPANTS` (Admin, Event Coordinator, Volunteer), `RECORD_MANUAL_CHECKIN` and `VIEW_ATTENDANCE` (Admin, Event Coordinator). Scope is the caller's assigned events (a Volunteer: assignments of kind VOLUNTEER), judged on the account as stored now: outside it 403 `FORBIDDEN` before anything about a participant is read, an unknown event 404.
- **`GET /api/staff/checkin/events`**: `{ok, results: [{event_id, ref, title, state}]}`. LIVE events in scope (a caller who may enter a manual check-in also sees RESULTS_PENDING). An event with the cancellation marker is omitted.
- **`POST /api/staff/checkin/lookup`** `{event_id, key}`: `key` is a SAP ID (8 to 12 digits) or a Unique User ID; anything else is 400. POST so the key never enters a URL. Read-only. `{ok, outcome: null, reason: null, card}` or `{outcome: "REFUSED", reason: "NOT_REGISTERED", card: null}` (the same answer for every miss). 30 per staff account per 5 minutes, then 429.
- **`POST /api/staff/checkin/scan`** `{event_id, payload}` (QR) or `{event_id, registration: "RG-...", key_reason}` (key; `key_reason` is `CAMERA_UNAVAILABLE`, `QR_UNREADABLE` or `NO_QR_PRESENTED`), optional `device_label` (at most 40 characters). Any Volunteer may check in by key (B-1). 240 per staff account per minute, then 429.
- **`POST /api/staff/checkin/manual`** `{event_id, registration, reason, attended_at?}`: Admin, or a Coordinator on an assigned event; a Volunteer is 403. `reason` is required (at most 500 characters). `attended_at` is optional: a time with a zone, not in the future, after the event went LIVE and within 72 hours. Open while the event is LIVE or RESULTS_PENDING.
- **The outcome envelope (CI-6).** A scan or manual entry that reaches a registration answers **200** `{ok: true, outcome, reason, card, ...}` with `outcome` `CHECKED_IN` (plus `method`, `record`, `attended_at`), `ALREADY_CHECKED_IN` (nothing written; `card.attendance` holds the first record) or `REFUSED` with `reason` one of `UNPAID`, `AWAITING_TEAM_CONFIRMATION`, `CANCELLED`, `VOID`, `WRONG_EVENT` (never names the other event), `QR_INVALID`, `NOT_REGISTERED`, `ACCOUNT_RESTRICTED`, `ROSTER_NOT_LOCKED`. No error code was added. A malformed or tampered payload is `REFUSED QR_INVALID`, never an error; a malformed request is 400.
- **Event state.** Scan, key check-in and lookup need the event LIVE; otherwise 409 `errors.event`. A cancelled event is 409 "This event has been cancelled." (CI-17; needs slice 4.6d1's `cancelled_at`: until it is integrated no event reads as cancelled).
- **The card (FR-REG-29).** `{name, unique_user_id, event: {ref, title}, registration: {ref, state}, account_flag, team, attendance}`: the scanned participant's own flag and state only. Never email, mobile, SAP ID, the QR token or payload. `team` is `null` or `{name, members: [{name, unique_user_id}]}`: the `ACCEPTED` members only, the current leader first, and nothing else about a teammate. It is `null` for a solo registration and when the scanned registration is not the one held by the participant's `ACCEPTED` slot (removed, or an earlier cancelled registration of a member who joined again).
- **`GET /api/admin/events/<id>/attendance[?method=QR|KEY|MANUAL&page=n]`** (Admin, or a Coordinator on the event): the usual page envelope plus `event` and `counts` `{registered, paid, confirmed, checked_in, checked_in_by_method: {QR, KEY, MANUAL}}`. Rows: `{ref, participant_name, unique_user_id, method, key_reason, attended_at, staff_name}`. An attendance read of a cancelled event still works.
- **Check-in awards nothing** (FR-REG-27) and has no undo in v1 (B-5).
## 9y. Results, finalisation and settlement (slice 4.6f) — LIVE-PENDING (plan `docs/phase-4/4.6f-RESULTS-CP0-PLAN.md`; RF-1 to RF-22; ED-11, ED-C26; C-1 and C-2 are the owner's). Admin Portal only, not Team A (RF-20: there is no participant or public results route)
Six staff routes, all `Cache-Control: private, no-store`, all errors the usual envelope `{ok, message, code, errors}`. Capabilities (no named permission confers either): `SUBMIT_EVENT_RESULTS` (Admin, Event Coordinator on the events they are effectively assigned to, judged under the assignment lock) and `FINALISE_EVENTS` (Admin only: finalise, unfinalise, settle, unsettle; §2.2.4 "cannot finalise winners"). The capability is checked before the body is read; a Volunteer, Participant, Vendor, Coin Manager or SideQuest Manager is 403 on every route and a Coordinator is 403 on the four Admin routes and on an event outside their scope. An unknown event is 404. **A plan error name travels as a top-level `reason` beside a catalogue `code`** (the SRS 15.5 catalogue gained no code): `reason` is one of `STALE_REVISION`, `REWARD_CHANGED`, `RESULTS_CHANGED`, `EVENT_STATE`, `EVENT_SETTLED`, `EVENT_CANCELLED`, `EVENT_ARCHIVED`, `PLACEMENT_NOT_LIVE`, `REVERSAL_PENDING`, `REVERSAL_UNAVAILABLE`, `BLOCKED`. A participant condition (a placed registration or team that is not confirmed) is `ELIGIBILITY_FAILED` with `reason` `PLACEMENT_NOT_LIVE` and `errors["placements[i].registration"]` (or `errors["placements[i].team"]`), never a caller-account code. Business refusals are 409 with `errors.<field>`; a malformed body is 400 `VALIDATION_FAILED` at its field path; blockers are 400 (transition/finalise/settle gate) or 409 (`PLACEMENT_NOT_LIVE` on finalise) with `blockers: [{kind, count, message, refs, link}]` (at most 50 public refs; no personal data); a provider fault is 500 `SERVER_ERROR` and nothing is written.
- **`GET /api/admin/events/<id>/results`** (`VIEW_EVENTS`): `{event, current, history, finalisation, reversed_finalisations, recipients_preview, total_preview, settled_markets}`. `current` is the current revision with its `placements`: SOLO entries carry `{position, registration, participant: {name, unique_user_id}, registration_state, still_live, checked_in, checked_in_at_submission}`, and TEAM entries carry `{position, team, team_name, leader: {name, unique_user_id}, registration_state, member_count, members: [{registration, participant: {name, unique_user_id}, state, checked_in}], still_live, checked_in, checked_in_at_submission}` (a "not checked in" badge is a warning only, C-2). No email, mobile, SAP ID, gender, medical, accessibility or emergency-contact value appears anywhere.
- **`POST /api/admin/events/<id>/results`** `{expected_revision, placements: [{position, registration: "RG-..."}] | [{position, team: "TM-..."}], notes?, reason}` (`SUBMIT_EVENT_RESULTS`): **201** `{result: {ref, revision}, event: {id, ref, state, version}}`. `expected_revision` is 0 for the first submission. Positions are unique and run 1, 2, 3 with no gap (no ties, B-1); at most 50; an entrant once; SOLO placements use confirmed/checked-in registrations of the event and TEAM placements use live confirmed/checked-in teams of the event (anchor row via `OrderLineItem` still live, with no `PENDING_TEAM_CONFIRMATION` member row; mismatched entrant keys vs `event.participation_mode` are 400 `VALIDATION_FAILED`). An empty list is allowed with a `notes` text (B-2). **`reason` is required on every revision**, the first included (it is the LIVE to RESULTS_PENDING move, SD-106 (6)). From LIVE it moves the event to RESULTS_PENDING in the same transaction (open markets close and `registrations.void_held_at_end` voids any remaining `HELD` / `PENDING_TEAM_CONFIRMATION` rows; no coin moves; an order with a payment in progress or held rows with kept rewards refuses via blockers); from RESULTS_PENDING it supersedes the current revision.
- **`GET /api/admin/events/<id>/results/candidates?q=&page=`** (`SUBMIT_EVENT_RESULTS`): the event's live entrants for the picker, 25 per page. SOLO rows: `{registration, participant: {name, unique_user_id}, state, checked_in}`. TEAM rows: `{team, team_name, participant: {name, unique_user_id} (current team leader), member_count, members: [{registration, participant: {name, unique_user_id}, state, checked_in}], state (anchor registration state), checked_in}`. `q` (at most 100 characters, no control character) matches participant name, Unique User ID, or `RG-` ref on SOLO events, and `team_name`, `TM-` ref, leader name/Unique User ID, or live member name/Unique User ID on TEAM events.
- **`POST /api/admin/events/<id>/finalize`** `{expected_revision, expected_reward, reason}` (`FINALISE_EVENTS`): **200** `{replayed, finalisation: {ref, reward, config_version, reversed}, total_issued, event}`. Show the Admin the recipients and shares from the Results read first; `expected_reward` is the winner reward they saw (a different live value is 409 `REWARD_CHANGED` and nothing is written). First place only (C-1, interim) receives `WINNER_REWARD`, one entry per live member under one correlation id; for a TEAM win of `n` live members, total reward `R` splits via the ED-C26 equal-split helper (`floor(R / n)` + 1 coin to each of the first `R mod n` members ordered by ascending `registration.id`, capping total team payout at `R`); a reward of 0 records the award as 0 and posts nothing. The same revision finalised again while ADMIN_FINALIZED answers 200 `replayed: true`.
- **`POST /api/admin/events/<id>/unfinalize`** `{reason}` (`FINALISE_EVENTS`): **200** `{finalisation, reversals: [{position, amount, recovered, shortfall, already_reversed}], shortfall_total, settled_markets: [PM-...], event}`. Only from ADMIN_FINALIZED (SETTLED is 409 `EVENT_SETTLED`: unsettle first). Every award entry is reversed by a linked `REVERSAL` (the unspent part; the rest is the recorded shortfall); a pending 4.4b reversal request on a winner entry is 409 `REVERSAL_PENDING` and nothing changes. Settled prediction markets stand and are listed: an Admin corrects each entry through the coin routes (9f). No email is sent.
- **`POST /api/admin/events/<id>/settle`** and **`/unsettle`** `{reason}` (`FINALISE_EVENTS`): **200** `{event}`. Settle refuses with the blockers of `GET /api/admin/events/<id>/blockers?target=SETTLED` (`predictions.unresolved_markets`, `registrations.pending_confirmations`, `results.winner_rewards_incomplete`, `results.base_coins_missing`, `results.event_holds_active`, `results.pending_event_corrections`, plus the ADMIN_FINALIZED set). After SETTLED a reversal request, its approval or an adjustment linked to one of the event's entries is 409 `EVENT_SETTLED` until an Admin unsettles. Nothing moves on a timer.
- **The generic `POST /api/admin/events/<id>/transition`** refuses every edge from LIVE onward with 400 `errors.to` naming the endpoint to use.
- **Email:** `event_winner` (FR-CNT-13, "Winner notification on finalisation") is queued with the finalisation, one per recipient above 0.

## 9g. Redemption: participant routes (slice 4.12a) — LIVE-PENDING (TD-55; SD-114, SD-120)
Participants only (`REDEEM_COINS`): anonymous 401, other roles 403. The QR a participant's device scans is a signed payload (`<26 characters>:<signature>`); post it unchanged as `token` and never rebuild or cache it. A rotated, tampered or unknown payload is 404 `NOT_FOUND` with `errors.token`.

| Route | Body | Success |
|---|---|---|
| `POST /api/redemptions/scan` | `token` | 200 `{stall {ref, stall_name, location, operating_hours}, items [{ref, name, description, category, price_coins, in_stock}]}`. `in_stock` only, never counts. A suspended stall is 409 `VENDOR_SUSPENDED` |
| `POST /api/redemptions` | `token`, `item` (an `IT-` reference). **`Idempotency-Key` required** (8 to 64 letters, digits, `-`, `_`); reuse it to retry the same body | 201 `{redemption, replayed}`. 409 `OUT_OF_STOCK`, `INSUFFICIENT_COINS` (both `errors.item`), `COIN_SPENDING_CLOSED`, `VENDOR_SUSPENDED`; 409 `errors.item` when 5 redemptions already wait; 403 `ACCOUNT_NOT_ACTIVE`; another body under the same key is 409 `errors.idempotency_key` |
| `GET /api/redemptions`, `GET /api/redemptions/:ref` | — | Own redemptions, newest first (paged); the detail is `{redemption, replayed: false}` |
| `DELETE /api/redemptions/:ref` | — | 200 `{redemption (CANCELLED), replayed}`; a second cancel replays; a confirmed or expired redemption is 409 `errors.state`; another participant's ref is 404 |

`redemption` is `{ref, state (PENDING, CONFIRMED, CANCELLED, EXPIRED), code, stall, item, price_coins, created_at, expires_at, confirmed_at, cancelled_at, expired_at, transaction_id}`. Show `code` and a countdown to `expires_at` only while `code` is not null (PENDING and unexpired), then poll the detail for `CONFIRMED`. The coins are held, not spent, until the stall confirms (OD-05 (a)); a hold that is not confirmed in time returns on its own. Never retry offline (A-66). Limits per participant (scans, starts) answer 429 `RATE_LIMITED` with `Retry-After`; an unavailable limit store is 503.

## 9h. Stalls and inventory (slice 4.12a) — LIVE-PENDING (TD-55; SD-120)
Stall routes (`OPERATE_STALL`, a Vendor account with a stall) and staff routes (`MANAGE_INVENTORY`: Coin Manager and Admin; `MANAGE_VENDORS`: Admin). A stall sees a participant's name and the item only. Every success has `ok: true`; lists are `{ok, count, next, previous, results}` except the stall's own two, which are `{ok, results}`.

| Route | Capability | Notes |
|---|---|---|
| `GET /api/vendor/stall`, `GET /api/vendor/stall/qr.svg` | `OPERATE_STALL` | The SVG is `image/svg+xml`, `no-store`, `nosniff`, and works as a plain `<img src>` with the session cookie. The token never appears in JSON |
| `GET /api/vendor/holds` | `OPERATE_STALL` | Waiting redemptions `{redemption, participant_name, item {ref, name, category}, price_coins, created_at, expires_at}`; never the code |
| `POST /api/vendor/redemptions/lookup` `{code}` | `OPERATE_STALL` | Flat `{redemption, participant_name, item, price_coins, created_at, expires_at}`; writes nothing. A code not at this stall is 404 `errors.code`; used, cancelled or expired is 409 `errors.code` |
| `POST /api/vendor/redemptions/confirm` `{redemption, code?}` | `OPERATE_STALL` | `Idempotency-Key` required. 200 `{redemption {ref, state, confirmed_at, method}, replayed}`. A wrong typed code, or a code that is used or expired, is 409 `errors.code`. A client time is refused (400) |
| `GET /api/vendor/inventory` | `OPERATE_STALL` | `{item, scope, stock_remaining, reserved, low_stock, out_of_stock}` per item |
| `GET`, `POST /api/admin/vendors`; `GET`, `PATCH /api/admin/vendors/:ref` (with `version`); `POST …/state` `{state, reason}`; `POST …/qr/rotate` `{reason}` | `MANAGE_INVENTORY` reads, `MANAGE_VENDORS` writes | `{vendor {ref, stall_name, location, operating_hours, state, account {id, full_name, state}, item_count, qr_rotated_at, version}}`. Create takes the `account_id` of a Vendor account with no stall (409 `errors.account_id`); `page_size` up to 200 |
| `GET`, `POST /api/admin/inventory/items`; `GET`, `PATCH …/items/:ref` (with `version`; `archived` with a `reason`); `PUT …/items/:ref/vendors` `{vendors [VN-…], reason?}` | `MANAGE_INVENTORY`; scope, threshold and assignments need `MANAGE_VENDORS` | `{item {ref, name, description, category, price_coins, stock_scope, low_stock_threshold, stock_total, stock_remaining, reserved, dispensed, vendors, archived, version}}`. A Coin Manager sending `stock_scope` or `low_stock_threshold` is 403 (`errors.<field>`); a scope change after the first stock movement is 409 `errors.stock_scope`; unassigning a stall that holds stock is 409 `errors.vendors` |
| `GET`, `POST …/items/:ref/adjustments` `{kind (RESTOCK, WRITE_OFF, CORRECTION), quantity, direction? (UP, DOWN; CORRECTION only), vendor? (per-stall items), reason}` | `MANAGE_INVENTORY` | `Idempotency-Key` required; 201 `{movement, item, replayed: false}`, a replay 200. More than the free units is 409 `errors.quantity`; a reason is required |
| `GET /api/admin/inventory/stock?low=&out=&archived=&vendor=&category=&page=` | `MANAGE_INVENTORY` | One row per pool `{item, scope, vendor, stock_remaining, reserved, low_stock_threshold, low_stock, out_of_stock}` plus `summary {low_stock, out_of_stock}`; a bad filter is 400 `errors.<name>` |

Stock is `stock_remaining` (free), `reserved` (under a waiting redemption) and `dispensed`. Settlement, reconciliation and exports (slice 4.12b1) are in section 9q; the shift operator is planned for slice 4.12b2.
## 9i. Payments (slice 4.5) — LIVE-PENDING (4.5 plan, adoption of 11 December; owner decisions SD-120)

Payment initiation and detail are live for a registered payable only; **the top-up payable (`TOPUP`, section 9m) is registered from slice 4.11a1a, and no other until slice 4.6a**, so initiation answers 404 for every other target today. The gateway is the signed fake (OD-01); no live key exists.

- **`POST /api/payments/initiate`** (participant only; staff 403, anonymous 401). Body exactly `{"target_type": "REGISTRATION_ORDER", "target_id": "<the order's public ref>"}`; any other field (`coins`, `payment_method`, card fields) is a 400 and is not echoed. **`Idempotency-Key` is required** (8 to 64 letters, digits, hyphens or underscores); reuse it to retry the same body: a replay returns the same payment in its current state with `replayed: true`; the same key with another body is 409 `errors.idempotency_key`; a key still being processed is 409 on `idempotency_key` (retry shortly). 201 `{"ok": true, "payment": {"id": "PY-…", "flow", "target": {"type", "id"}, "state", "amount_paise", "currency", "expires_at", "history": [{"state", "at"}], "confirmed"}, "checkout": {"provider", "gateway_order_id", "key_id"}, "replayed"}`. The amount is the target's own quote, never the client's. `checkout` holds publishable values only and is null unless the state is `PENDING`. The deadline is the earlier of now plus the payment pending timeout and the target's own deadline.
- **Errors.** 404 `NOT_FOUND` for an unknown, malformed, foreign or unregistered target; 403 `ACCOUNT_NOT_ACTIVE`; 409 `RESERVATION_EXPIRED` or `ORDER_ALREADY_PAID` (the target's own refusal, with nothing written); 409 `VALIDATION_FAILED` with `errors.target` (a payment is already in progress; its `PY-` id is given) or `errors.idempotency_key`; 429 (gateway orders are limited per payer, fail closed); 503 `SERVER_ERROR` with `Retry-After` when the gateway could not be reached (retry with the same key).
- **`GET /api/payments/<PY-ref>`** (the payer only; another payer's payment, an unknown or a malformed ref is 404). Same `payment` and `checkout` as above. **Never treat a redirect or a client-side success page as payment: poll this route until `confirmed` is true or the state is `FAILED`, `CANCELLED` or `EXPIRED` (FR-PAY-5).** `SUCCESS` is terminal, with `confirmed: true`; the raw payload, the signature and internal ids never reach a participant.
- **`POST /api/webhooks/payment`** is for the payment gateway only: no session, no CSRF token, verified by signature (FR-PAY-6). An unverified request is 400 `VALIDATION_FAILED` ("Webhook rejected.", no detail) and 429 past the per-address limit; a verified delivery is 200 whatever it decides (a duplicate included); 503 `Retry-After: 2` when the payable is not ready or a lock timed out (the gateway retries). No client calls it.
- **Payment pending timeout** (Admin configuration, section 7): `payment_pending_timeout_minutes`, 5 to 1,440, default 30, an Admin change needs a reason. A payment still `INITIATED` or `PENDING` past its deadline becomes `EXPIRED` (FR-PAY-11); a capture that arrives after that is recorded as `LATE_CAPTURE` and never applied (owner decision OQ-P2 (a)); there is no refund path.
## 9j. Predictions (slice 4.10) — LIVE-PENDING (TD-58; SD-120)
Plan `docs/phase-4/4.10-PREDICTIONS-CP0-PLAN.md`, as adopted by `docs/phase-4/4.10-CP0-ADOPTION.md`. Participant routes need `PLACE_PREDICTIONS` (a participant; own data only); Admin routes need `MANAGE_PREDICTIONS` (Admin only: a Coin Manager is refused 403, judged before any lookup). Anonymous 401. A market's public `id` is `PM-XXXXXXXX`; a stake's is `PS-XXXXXXXX`; an event's is its `EV-` reference.

| Route | Body or query | Success |
|---|---|---|
| `GET /api/predictions/markets?page=&page_size=` | — | Paged, soonest closing first: the OPEN markets inside their window, of a live (PUBLISHED to LIVE) event, that the participant may stake on |
| `POST /api/predictions/markets/<id>/stake` | `{outcome, amount, basis_version}`, header `Idempotency-Key` (required) | **201** `{replayed, stake, market: {id, mine}}` |
| `GET /api/predictions/mine?state=active\|settled\|all&page=&page_size=` | — | Paged, newest first: the participant's own stakes |
| `GET`/`POST /api/admin/predictions/markets` | GET `?state=&event=&unresolved=`; POST every market field | 200 paged rows / **201** `{market}` (DRAFT) |
| `GET`/`PATCH /api/admin/predictions/markets/<id>` | PATCH the changed fields plus `revision` (and `reason` outside DRAFT) | 200 `{market}` |
| `POST /api/admin/predictions/markets/<id>/open`, `/close` | `{revision}`; close also `{reason}` | 200 `{market}` |
| `POST /api/admin/predictions/markets/<id>/settle`, `/void` | `{revision, winning_outcome, note?}`; `{revision, reason}` | **202** `{market, progress}` while applied; 200 for a replay or a market with no stake |

- **Participant market:** `{id, event {id, title}, question, description, outcomes [{outcome, label, bonus_rate, total_staked}], min_stake, max_stake, opens_at, closes_at, multiple_outcomes, basis_version, mine {total_staked, remaining, outcomes}}`. `bonus_rate` is a decimal STRING with two places (`"1.50"`), never a number (OD-07; SD-120 C1): a winning stake comes back in full plus a bonus of its total stake on the market times the rate, rounded up (C2). `total_staked` is null unless the market shows totals (FR-PRD-22). Offer only `mine.remaining` and your available balance.
- **Stake.** Send the market's current `basis_version` (409 `errors.basis_version` if its rates changed: reload). `Idempotency-Key` (8 to 64 letters, digits, hyphen, underscore) is required: reuse it only to retry the SAME stake (same market, outcome, amount and version; a replay is 201 with `replayed: true`), and use a new one for each new stake. A stake can never be withdrawn or amended: no other method exists on the route.
- **Errors.** 400 `VALIDATION_FAILED` (a field; `errors.idempotency_key` when the key is missing or malformed; `errors.amount` below the minimum). 404 for an unknown or malformed `<id>` or a DRAFT market. 409: `MARKET_CLOSED` (not open, outside its window, or its event is no longer live), `STAKE_LIMIT_EXCEEDED`, `ELIGIBILITY_FAILED` (`errors.market`), `INSUFFICIENT_COINS` (`errors.amount`), `COIN_SPENDING_CLOSED`, and `VALIDATION_FAILED` with `errors.outcome` (one outcome only on this market), `errors.basis_version` or `errors.idempotency_key`. 403 `ACCOUNT_NOT_ACTIVE` for an inactive participant. 503 with `Retry-After` when the server gave up waiting for a lock: nothing was written.
- **Stake row** (`mine`): `{id, market {id, question, state, event}, outcome, outcome_label, amount, bonus_rate, basis_version, state (ACTIVE, WON, LOST, RETURNED), placed_at, resolved_at, result {returned, bonus, lost}, transactions {hold, resolution, bonus}}`. `result` shows what settlement did; a later reversal appears in the coin history (9e), not here. The bonus is one entry per participant and market, shown on the participant's first winning stake; the others show 0.
- **Settlement is not instant.** After an Admin settles or voids, the market stays `CLOSED` while stakes resolve one participant at a time (a few seconds): read each stake's own `state`. The market becomes `SETTLED` or `VOIDED` only when none is `ACTIVE`. A market settles only once its event is `ADMIN_FINALIZED` (409 `errors.event` otherwise); a void has no event condition.
- **Coin history (9e).** A prediction row's `source_type` is `prediction_stake`, and a `PREDICTION_BONUS` row now has a `linked_transaction_id` (additive): the hold it follows, like the `PREDICTION_RETURN` beside it.
- **Admin market:** every field, plus `event {id, ref, title, state}`, `exclude_registered` (true by default: a participant registered for the event may not stake, FR-PRD-14), `revision`, `has_stakes`, `progress {stakes, active}`, `resolution {kind, winning_outcome, reason, by, at}`, and per outcome `stakes`, `participants`, `total_staked` and `if_wins {winners, bonus_total}` (the settle preview). Rates may change only before the first stake (FR-PRD-4); an OPEN market changes only `closes_at` and its rates, with a reason.

## 9l. Accommodation: the booking (slice 4.13a; free since 4.13d, `docs/phase-4/4.13d-FREE-ACCOMMODATION-RECORD.md`) — LIVE-PENDING (4.13a plan and adoption, ED-27, ED-32, ED-33, ED-34; owner ACC-1 to ACC-3)
Plan `docs/phase-4/4.13-ACCOMMODATION-CP0-PLAN.md`, as adopted by `docs/phase-4/4.13a-CP0-ADOPTION.md`; design `docs/phase-4/4.13-ACCOMMODATION-PRODUCT-DESIGN.md`. Participant routes need `APPLY_ACCOMMODATION` (a participant, own data only); Admin routes need `MANAGE_ACCOMMODATION` (Admin only, ED-C13). PR #4's free hostel request (`/api/accommodation/request`, 9k is 4.6a1's) is a different flow.

**No money (4.13d, owner 17 December 2026; supersedes the SRS v1.4 paid booking).** The portal takes no accommodation payment from anyone and computes no amount. External participants pay the hostel warden in cash, and the warden decides the fee; NMIMS students from the campuses an Admin chose stay free. Nothing about money is recorded.

**Intake mode (ED-34).** An Admin setting `intake_mode` is `CLOSED` (default), `REQUESTS` (PR #4's request flow) or `BOOKING` (this section). The writes of each flow answer only in its own mode (409 `errors.accommodation` with `errors.closed_reason: NOT_OPEN` otherwise); the participant reads of the booking (config, `me`, own applications, own welfare) always answer, so a confirmed booking and its receipt stay visible. `GET /api/accommodation/config` always says which mode is active. **BOOKING cannot open** while any of `NO_GENDER_OPTIONS`, `PRIVACY_APPROVAL_UNSET`, `RETENTION_UNSET`, `NIGHTS_UNSET`, `WINDOW_UNSET`, `CAPACITY_UNSET` (an offered gender with no limit of people) holds: nothing is invented, the institution supplies each value.

### 9l.1 Participant routes
| Route | Body or query | Success |
|---|---|---|
| `GET /api/accommodation/config` | — | `{accommodation: {intake_mode, open, closed_reason (NOT_OPEN, NOT_YET_OPEN, CLOSED, FULL, or null), eligible, eligibility {external, nmims, campuses [name]}, covered {first_night, last_night, nights}, arrival {earliest, latest}, departure {earliest, latest}, opens_at, closes_at, places_left (both genders together), max_people, fee_notice (for the caller), terms_text, campus_entry_notice, instructions, gender_options [{code, label, full}], privacy_notice {version, text}, welfare_notice {version, text, attestation}, welfare_retention_days}}` |
| `GET`/`PUT /api/accommodation/preference` | PUT `{preference: "YES"\|"NO"}` | `{preference: "YES"\|"NO"\|null}`. Never creates an application. NO is refused (409 `errors.answer`) while on an active application; YES is refused (409 `ELIGIBILITY_FAILED`) when not eligible |
| ~~`GET /api/accommodation/quote`~~ | — | Removed (4.13d): 404 |
| `GET /api/accommodation/me` | — | `{accommodation: {state, preference, eligible, intake_mode, closed_reason, can_choose_yes, gender_on_file, application}}` |
| `GET /api/accommodation/applications` | — | `{results: [application]}`, newest first, including applications where the caller is an occupant |
| `POST /api/accommodation/applications` | header `Idempotency-Key` (required); body below | **201** `{application, replayed: false}`; a replay of the same key and body is **200** `replayed: true` |
| `GET /api/accommodation/applications/<AC-ref>` | — | `{application}` plus `receipt` once CONFIRMED (the applicant's printable confirmation, built from stored records) |
| `GET`/`PUT /api/accommodation/applications/<AC-ref>/welfare/mine` | PUT the welfare shape | `{welfare}` (the caller's OWN declaration only; `Cache-Control: no-store`; a correction is audited) |

- **My accommodation state** (`accommodation.state`): `NOT_REQUESTED`, `NOT_NEEDED`, `INTERESTED`, `UNDER_REVIEW` (sent, waiting for the organisers when review is on; the stored state is SUBMITTED). `AWAITING_PAYMENT` and `PAYMENT_VERIFICATION_PENDING` can appear only for a row made before 4.13d; show no pay button, `CONFIRMED`, `PAYMENT_NOT_COMPLETED` (the hold lapsed), `REJECTED` (with the reason; **no refund wording**). `UNDER_REVIEW` is an addition to the design's list. `application.state` is the stored state (SUBMITTED, PAID, CONFIRMED, REJECTED, EXPIRED, COMPLETED); PENDING_PAYMENT is not stored.
- **Submit body** (exactly these keys): `{others: [{identity, welfare}] (0 to 3), applicant: {welfare}, gender, arrival_date, arrival_time, departure_date, departure_time, days?, consent: true, terms_accepted: true, notice_version, welfare_attestation: true}`. `identity` is a SAP ID or a Unique User ID, never a name. `gender` is a group choice from `gender_options` and may be omitted when the applicant already has one on their profile; a person's own recorded gender must equal it (409 `GENDER_MIX_NOT_ALLOWED` on `errors.gender`, naming nobody); a gender chosen for someone else is never written to their profile (ED-32). There is no price: `expected_total_paise` is an unknown field (400). `notice_version` is `privacy_notice.version` (currently 3: the approved `terms_text` is part of what is accepted). **Stay (4.13c A1, A2):** `arrival_time` and `departure_time` are required, `HH:MM` 00:00 to 23:59, festival local time. Departure must be after arrival: a same-day stay is allowed only with a later `departure_time` (400 `errors.departure_time`), so `departure.earliest` in the config is the first covered night. The server counts `days` as calendar days with both ends included (`nights` + 1); a client may send `days`, and any other value is 400 `errors.days`. Show `terms_text` and `campus_entry_notice` on the form; nothing new is uploaded.
- **Welfare shape** (required for every person, ED-33): `{medical: {status: "NONE"\|"DECLARED", description}, accessibility: {status, description}, emergency_contact: {name (2 to 100), relationship (1 to 50), phone}, travelling_from}`. `travelling_from` (4.13c A3) is the city that person travels from, 2 to 100 characters, required; it is stored, read, corrected and purged with the declaration, and is in no list, export or audit row (null only on declarations made before it was asked). `description` is 1 to 500 characters when DECLARED and absent when NONE. `phone` is an Indian mobile, 10 digits starting 6 to 9, after removing spaces, hyphens and a leading +91; it may not be the person's own registered mobile. Errors are keyed by payload path, for example `welfare[1].emergency_contact.phone` or `welfare.medical.description` (own correction).
- **Application** (`GET`, 201): `{ref, state, my_state, role (APPLICANT, OCCUPANT), people [{name, is_applicant}], occupant_count, charge_per_person_paise, total_paise, currency (the two amounts are null since 4.13d), fee_notice, arrival_date, arrival_time, departure_date, departure_time, days, nights, covered {first_night, last_night, nights}, hold_expires_at (while unpaid), payment {ref, state} or null (applicant only), created_at, paid_at, confirmed_at, rejected_at, rejection_reason (applicant only), expired_at, next_step (UNDER_REVIEW or null; PAYMENT_IN_PROGRESS only on a row from before 4.13d)}`. **No gender, identity key, email, mobile, college or welfare of anyone** (FR-ACM-9).
- **There is no payment step (4.13d).** A submitted application is CONFIRMED at once, or waits as UNDER_REVIEW when review is on. `POST /api/payments/initiate` with `target_type: "ACCOMMODATION_APPLICATION"` is always refused (409 `RESERVATION_EXPIRED`). Do not offer it.
- **There is no cancel or withdraw route**, and the UI must not offer or imply one (FR-ACM-19). Do not mention payments or returning money.
- **Errors.** 400 `VALIDATION_FAILED` (a field, `errors.idempotency_key` for a missing or malformed key, `errors.consent`, `errors.terms_accepted`, `errors.welfare_attestation`, `errors.arrival_date`, `errors.arrival_time`, `errors.departure_date`, `errors.departure_time`, `errors.days`, `errors.others`, `errors.gender`); 409 `VALIDATION_FAILED` on `errors.accommodation` (not open; `errors.closed_reason`), `errors.capacity` (the limit of that gender is reached), `errors.idempotency_key` (the key was used with another body), `errors.notice_version`; 409 `VALIDATION_FAILED` on `errors.others[i]` (**ED-35**: an unknown, inactive, ineligible, already-accommodated or gender-mismatched person named in `others` all give this ONE refusal, "This person cannot be added to your group. Ask them to check their account and accommodation status."; the reason is only in the audit); about the applicant themselves: 409 `ELIGIBILITY_FAILED` or `ALREADY_ACCOMMODATED` on `errors.applicant`, and 409 `GENDER_MIX_NOT_ALLOWED` on `errors.gender` when the applicant's own recorded gender differs from the group's; 403 `ACCOUNT_NOT_ACTIVE`; 429 `RATE_LIMITED` with `Retry-After` (`accommodation_submissions_per_account`, fails closed, 503 when the store is down). The 201 response names the people the applicant named (their names only), as FR-TEAM-25 and ED-07 allow.

### 9l.2 Admin routes (staff only)
| Route | Body or query | Success |
|---|---|---|
| `GET`/`PATCH /api/admin/accommodation/settings` | PATCH `{version, reason, ...changed keys}`: `intake_mode`, `privacy_approval_ref`, `welfare_retention_days`, `first_night`, `last_night`, `opens_at`, `closes_at`, `nmims_eligible`, `eligible_campus_ids` (campus ids; at most 100; each must exist), `instructions`, `review_required` | `{settings}`: those fields plus `version`, `campuses [{id, name, is_active}]`, `places_held`, `capacity_summary {capacity, booked, held, free}`, `active_gender_options`, `booking_blockers`. 409 `errors.version` when stale; 409 `errors.intake_mode` when BOOKING is requested with blockers. NMIMS students are eligible only when `nmims_eligible` is on **and** their campus is listed |
| `GET`/`POST /api/admin/accommodation/gender-options`, `PATCH .../gender-options/<code>` | POST `{code, label, display_order, capacity?}`; PATCH `{version, label?, display_order?, active?, capacity?, reason?}` (`reason` required when the capacity changes) | `{results}` (unpaged) / **201** `{option}` / `{option}`: `code, label, display_order, active, version, capacity` (people, 0 to 100000, null accepts nobody), `held`, `free`. A limit below the people already held is 409 `errors.capacity`; while BOOKING is open every offered option needs a limit. `MALE` and `FEMALE` exist after migration (4.13c A4). At most 20 options; never deleted; the last active option stays while BOOKING is open (409 `errors.active`) |
| `GET /api/admin/accommodation/applications?q=&state=&payment_state=&page=&page_size=` | `q` matches a name, a Unique User ID, an email prefix or an `AC-` ref; `state` is an application state; `payment_state` is `NONE`, `INITIATED`, `PENDING`, `SUCCESS`, `FAILED`, `CANCELLED` or `EXPIRED`; there is no gender filter | the standard page plus `capacity {capacity, booked, held, free}` (totals; `capacity` and `free` null while an offered gender has no limit). A row carries no gender (only the detail does). A control character in `q` is 400 `errors.q` |
| `GET /api/admin/accommodation/applications/<AC-ref>` | — | `{application}`: the list row (which carries `arrival_time`, `departure_time` and `days` beside the dates) plus `gender {code, label}`, `people [{account_id, full_name, unique_user_id, sap_id, participant_type, college, mobile, email, is_applicant, identity_kind, recorded_gender_source (SELF, ADMIN or DECLARED_ON_APPLICATION), id_document {available} (EXTERNAL only)}]`, `charge_per_person_paise`, `nights`, `covered`, `settings_version`, `consent {notice_version, consented_at}`, `payments`, `confirmed_by`, `rejection {reason, by, at}`, `review_required`, `expired_at`, `completed_at`. Welfare is **not** here |
| `POST /api/admin/accommodation/applications/<AC-ref>/welfare` | body `{purpose, note}`: `purpose` is required, `EMERGENCY` or `ACCOMMODATION_OPERATIONS` (400 `errors.purpose` otherwise); `note` is optional free text of at most **120** characters (the portal shows "Do not enter health details in this note"; the note is stored apart from the audit log and purged with the retention, never copied into it). A POST so the reason never travels in a URL (access logs); CSRF applies. Every welfare read (this one, the lookup and PR #4's per-record read) shares one per-Admin limit of 30 per 15 minutes (429; 503 when the limiter is down) | `{welfare: [{account_id, medical {status, description}, accessibility {status, description}, emergency_contact {name, relationship, phone}, travelling_from}]}`; `Cache-Control: no-store`; **every call is audited** (`accommodation.welfare_viewed`: ids, the purpose and the note, never a welfare value) |
| `POST /api/admin/accommodation/welfare/lookup` | body `{uid, purpose, note}`: exactly one Unique User ID; same `purpose` and `note` | `{welfare: [{application_ref, application_state, account_id, medical, accessibility, emergency_contact, travelling_from}]}`: that person's current declaration(s) from their active applications only (no list, no export). Limited to 30 lookups per Admin in 15 minutes (429; 503 when the store is down: fails closed). Audited like the read above |
| `POST /api/admin/accommodation/welfare/disclosures` | `{subject_uid, purpose, disclosed_to (1 to 200 characters, free text), note?}` | **201** `{ok}`. An audit-only record (`accommodation.welfare_disclosed`: actor, subject id, purpose, recipient description) that information was shared outside the system, for example with a Hostel Warden. Nothing sensitive is stored |
| `POST .../applications/<AC-ref>/confirm` | `{}` | `{ok}` (200, `replayed: true` when already CONFIRMED). An application awaiting review (SUBMITTED with no amount; PAID on a row from before 4.13d): 409 `errors.state` otherwise |
| `POST .../applications/<AC-ref>/reject` | `{reason}` (required; refund wording is refused, 400 `errors.reason`) | `{ok}` (`replayed: true` when already REJECTED). Awaiting review or CONFIRMED only (409 `errors.state`). Releases the places and the people, emails the applicant, **writes nothing in payments, promises nothing** |
| `POST /api/admin/accommodation/emergency-sheet` | `{reason}` (5 to 500 characters). Capability `DOWNLOAD_ACCOMMODATION_EMERGENCY_SHEET` (Admin only); CSRF; 5 per Admin per hour (429; 503 when the limiter is down) | **200, the `.xlsx` file itself** (`Cache-Control: no-store`). The offline copy of owner decision D5: a first line with the download time, the Admin's name and "delete after 180 days", then one row per person of a CONFIRMED or COMPLETED application whose declaration has not been purged: application, name, Unique User ID, gender, mobile, stay dates and times, emergency contact, medical and accessibility declarations. Audited before release (`accommodation.emergency_sheet_downloaded`: reason and counts only); 503 and no file if the audit fails |
| `POST /api/admin/accommodation/participants/<account_id>/gender` | `{gender, reason}` | Corrects a recorded gender (ED-32); audited without the value; 409 `errors.state` while the person is on an active application |

- **PR #4's Admin routes** (`/api/admin/accommodation/requests`, `/summary`, `PATCH .../requests/<id>`) are unchanged except that a decision now needs a reason in `note` (400 `errors.note`), a control character in a text field or `q` is a 400, and the stay dates stay inside the festival period once an Admin has set it. **CADO-05:** the list and a decision no longer carry `gender`, `medical`, `accessibility`, `emergency_name`, `emergency_relation` `emergency_phone` or `travelling_from` (4.13d, security review I-1; the search does not match it either); `POST /api/admin/accommodation/requests/<id>/welfare` with `{purpose, note}` (the same purpose rules) returns `{request: {id, gender, medical, accessibility, emergency_name, emergency_relation, emergency_phone, travelling_from}}` with `Cache-Control: no-store`, and every call is audited (`accommodation.welfare_viewed`, ids, purpose and note). **CADO-06:** `intake_mode` `REQUESTS` is refused (409 `errors.intake_mode`) while `privacy_approval_ref` or `welfare_retention_days` is unset (`settings.requests_blockers`), and the same retention purge blanks those text fields after the stay plus `welfare_retention_days`, with one audit row each.
- **Welfare data (ED-33)** is in no list, no email, no log line and no audit metadata; the only readers are the audited Admin endpoints (one application, one person, the emergency sheet) and the occupant's own `welfare/mine`. It is deleted `welfare_retention_days` after the covered period ends (a scheduled job, one audit row per application) and, at once, when an application expires unpaid.

## 9m. Top-ups: buying coins (slice 4.11a1a) — LIVE-PENDING (4.11a plan and adoption of 11 December; CADO-02)
Plan `docs/phase-4/4.11a-TOPUPS-CP0-PLAN.md`, as amended by `docs/phase-4/4.6b-4.11a-CP0-ADOPTION.md`. The three routes need `MAKE_PAYMENTS` (a participant; own data only); staff get 403 before any lookup, anonymous 401. A top-up's public `id` is `TU-XXXXXXXX`. The money is moved by the payments core (section 9i): **the only thing that credits coins is the gateway's verified capture**, never a client call. There is no refund, payout, conversion or cash-out route (FR-TOP-13, FR-TOP-14), and no list route.

| Route | Body | Success |
|---|---|---|
| `GET /api/topups/terms` | — | 200 `{"topups": {open, closed_reason, rate, amount_step_paise, min_amount_paise, max_total_paise, remaining_allowance_paise, coin_expiry_at, terms}}` |
| `POST /api/topups/initiate` | exactly `{amount_paise, expected_coins, terms_version, terms_accepted, coin_expiry_at}`, header `Idempotency-Key` (required) | **201** `{"topup": {...}, "replayed"}` |
| `GET /api/topups/<id>` | — | 200 `{"topup": {...}}` (the payer's own; another's, an unknown and a malformed id are 404) |

**The flow (follow it in this order).**
1. `GET /api/topups/terms`. Show the rate (`rate`: `{rupees: 1, coins: N}`) and **every statement of `terms.statements` verbatim**, with a checkbox to accept them (FR-TOP-22, FR-TOP-23). Do not offer amounts while `open` is false; `closed_reason` is `RATE_UNSET` (an Admin has not set the rate), `SPENDING_CLOSED` (the coin expiry has passed: coins are no longer sold) or `CLOSED_BY_ADMIN` (an Admin has closed top-ups for now, slice 4.11b2, FR-TOP-6c; initiation then answers 409 `errors.topups`). Amounts are whole rupees (`amount_step_paise` is 100). `min_amount_paise` and `max_total_paise` are null when there is no limit; `remaining_allowance_paise` is informational.
2. `POST /api/topups/initiate` with an `Idempotency-Key`, `terms_accepted: true`, and `terms_version`, `coin_expiry_at` (as received, or null) and `expected_coins` (amount over 100 times the rate) **exactly as shown**. A replay of the same key and body returns the same top-up with `replayed: true`; the same key with another body is 409 `errors.idempotency_key`. 201 returns the top-up in state `AWAITING_PAYMENT` with `payment: null` and the acknowledged `terms`. A started top-up writes a `TOPUP_PENDING` history row with effect `NONE`; it never changes the balance.
3. `POST /api/payments/initiate` with `{"target_type": "TOPUP", "target_id": "<TU- id>"}` and its own `Idempotency-Key` (section 9i).
4. Open the gateway checkout. **Never treat a redirect as payment.** Poll `GET /api/topups/<TU- id>` until `state` is `CREDITED` (then read `transaction_id` and `GET /api/coins/balance`) or `UNFULFILLED`. Poll the top-up, not the payment's `confirmed`: a captured payment can still leave the top-up `UNFULFILLED` (see below).

**Top-up object:** `{id, state, close_reason, amount_paise, coins, rate: {rupees, coins}, expires_at, created_at, resolved_at, transaction_id, payment, terms}`. `state` is `AWAITING_PAYMENT`, then exactly once `CREDITED` or `UNFULFILLED`; `close_reason` (when `UNFULFILLED`) is `PAYMENT_FAILED`, `PAYMENT_CANCELLED`, `EXPIRED` or `SPENDING_CLOSED`. `coins` and `rate` are those of the moment you started: a later rate change never changes them (FR-TOP-4, FR-TOP-11). `transaction_id` is the `TX-` reference of the credit once `CREDITED`. `payment` (detail) is `{id: "PY-…", state, confirmed}` for the newest payment, or null. `terms` is the text that was acknowledged.

- **A top-up can be paid once.** After a failed, cancelled or expired payment, the top-up is closed: start a new one. A paid top-up answers `ORDER_ALREADY_PAID` and a closed or lapsed one `RESERVATION_EXPIRED` on `POST /api/payments/initiate`; a top-up also cannot be paid after the coin expiry moved earlier than the one you showed, after the terms changed, or while top-ups are closed (including by an Admin; it can be paid again if they reopen before the top-up expires). A payment already started before the close can still complete and is credited.
- **The manual close (Admin).** `topup_closed` (boolean, default `false`) on `GET`/`PATCH /api/admin/config`, with the usual `version` and `reason`; Admin only. It keeps the rate. Once the change has committed, no top-up and no payment attempt starts.
- **The stock guard (FR-TOP-6b; off by default).** `topup_stock_guard_margin_coins` (whole coins 0 to 1,000,000,000, or `null` = off) on `GET`/`PATCH /api/admin/config`, with the usual `version` and `reason`; Admin only. While set, top-ups are closed when spendable coins (balances less holds) minus the coin value of free stock is at least the margin, with the figures of the circulation report; nothing is stored, so they reopen when that is no longer so. `GET /api/topups/terms` then answers `open: false`, `closed_reason: "CLOSED"` (a new value; the reason is not told), and initiation is 409 `errors.topups` "Top-ups are closed.". A top-up already started can still be paid and is credited. The guard is approximate: coins being bought are not counted until credited, so top-ups admitted before the margin is reached may pass it together.
- **`GET /api/admin/topups/availability`** (Admin only): `{topups: {open, closed_reason, stock_guard: {margin_coins, spendable_coins, stock_value_coins}}}`; `closed_reason` is `RATE_UNSET`, `SPENDING_CLOSED`, `CLOSED_BY_ADMIN`, `STOCK_GUARD` or `null`.
- **A payment completed after the top-up expired, or after the coin expiry, is not credited automatically**: the organisers follow it up (it is listed for reconciliation). Show the participant that they will be contacted. Where the payment was captured in time and only the coin cut-off prevents the credit, the participant is also emailed that it will be refunded outside the system (ED-C10).
- **Per-participant maximum (`errors.amount_paise`, 409).** Credited and still-awaiting top-ups count; one that is closed unfulfilled does not. The message names the rupees that remain.
- **Errors.** 400 `VALIDATION_FAILED` (a malformed, missing or unknown field, which is never echoed; an amount that is not whole rupees or is below the minimum; `terms_accepted` anything but `true`; a missing or malformed `Idempotency-Key`). 403 `ACCOUNT_NOT_ACTIVE`. 404 for an unknown, foreign or malformed id. 409 as in section 3.1 (`errors.topups`, `errors.expected_coins`, `errors.terms_version`, `errors.coin_expiry_at`, `errors.amount_paise`, `errors.idempotency_key`; `COIN_SPENDING_CLOSED`). 429 `RATE_LIMITED` with `Retry-After`; 503 when the limit store is unavailable (fail closed) or a database wait timed out (nothing was written; retry).
- **The history.** `GET /api/coins/history` (9e) shows `TOPUP_PENDING` (effect `NONE`) when a top-up starts and `TOPUP_CREDIT` when it is credited. Purchased coins spend exactly like earned ones.
- **The confirmation email** ("Top-up confirmed", FR-CNT-13) carries the amount, coins, rate, the `TX-` transaction id and the four statements; the expiry statement shows the coin expiry in force when it is sent.

## 9m.1. Top-up exceptions and reversals (slice 4.11a2) — LIVE-PENDING
The exceptions routes require `VIEW_COIN_LEDGER` (`ADMIN`, `COIN_MANAGER`). Participants are identified by `unique_user_id` only (`full_name`, email, mobile, SAP ID and gateway ids are never exposed; X-9). Top-up reversals use 4.4b's `POST /api/admin/coins/reversals` (with `ADJUST_COINS`) and `POST /api/admin/coins/reversals/:id/approve` (with `APPROVE_COIN_ADJUSTMENTS`).

| Route | Query / Body | Success |
|---|---|---|
| `GET /api/admin/topups` | `?state=&exception=&participant=<Unique User ID>&page=&page_size=`; `exception` is one of `SUCCESS_NOT_APPLIED`, `LATE_CAPTURE`, `DUPLICATE_CAPTURE`, `REFUNDED`, `DISPUTED`, `AMOUNT_MISMATCH`, `ORDER_MISMATCH`, `REVERSED`, `SHORTFALL` | 200 paged `{ref, participant: {unique_user_id}, state, close_reason, amount_paise, coins, created_at, resolved_at, exceptions, reversal: {ref, state, amount, recovered, shortfall} \| null}` |
| `GET /api/admin/topups/<TU-ref>` | — | 200 `{topup: {...list_fields, transaction_id, payments: [{ref, state, terminal_reason, applied_outcome, amount_paise, receipt_outcomes}]}}` |
| `POST /api/admin/coins/reversals` | For `TOPUP_CREDIT` targets: `{transaction_id, reason, gateway_reason, evidence_payment}` where `gateway_reason` is `DUPLICATE_CHARGE`, `CHARGEBACK` or `GATEWAY_REVERSAL` and `evidence_payment` is a `PY-` ref of a `SUCCESS` payment of that top-up (both rejected with 400 `NOT_ACCEPTED` on non-top-up targets) | 202 (Coin Manager, waits for Admin) / 201 (Admin, applied at once posting `TOPUP_REVERSAL`, clamped to available balance with `shortfall`, leaving held coins untouched) |

## 9n. Announcements and notification preferences (slice 4.7b1) — LIVE-PENDING (plan `docs/phase-4/4.7b1-ANNOUNCEMENTS-CP0-PLAN.md`; CADO-02)
Admin routes need `MANAGE_ANNOUNCEMENTS` (Admin only: every other role, staff included, is 403 `FORBIDDEN`, judged before any lookup; SRS 2.4 "Publish announcements", ED-35, ED-C16). The dashboard feed and the preferences need `MANAGE_OWN_NOTIFICATIONS` (a participant; staff and Admin are 403). An announcement's public `id` is `AN-XXXXXXXX`; a malformed reference is 404.

| Route | Body or query | Success |
|---|---|---|
| `GET /api/announcements?event=<slug>&severity=&page=&page_size=` (public) | `event`: a slug; a hidden or unknown one gives an empty list | 200, paged (50 by default, at most 200), pinned first then newest; strong `ETag`, `Cache-Control: no-cache` |
| `GET /api/dashboard/announcements?mine=&page=` | `mine`: `true` or `false` (default false) | 200, the same set plus `email` and `for_my_events`; `Cache-Control: private, no-store` |
| `GET`/`PUT /api/notifications/preferences` | PUT `{announcement_email: boolean}` | 200 `{preferences: {announcement_email}, always_sent, cancelled_pending?}` |
| `GET`/`POST /api/admin/announcements` | GET `?state=&severity=&event_id=&page=`; POST `{title, body, severity, event_id?, published_at?, expires_at?, is_pinned?, email_dispatch?, acknowledge_email_irrevocable?}` | 200 paged / **201** `{announcement, email_warning?}` |
| `GET`/`PATCH /api/admin/announcements/<id>` | PATCH the changed fields plus `version` (and an optional `reason`) | 200 `{announcement, email_warning?, email_notice?}` |
| `POST /api/admin/announcements/<id>/unpublish` | `{version, reason}` | 200 `{announcement, replayed, email_notice?}` |
| `GET /api/admin/announcements/<id>/deliveries?state=&page=` | `state`: `PENDING`, `SENT` or `FAILED` | 200 paged `{recipient {full_name, unique_user_id, email}, state, attempts, last_error, sent_at, next_attempt_at}` |

- **Public item:** `{id, title, body, severity (INFO, IMPORTANT, URGENT), event {slug, title} or null, published_at, expires_at, is_pinned}`. `title` is plain text; **`body` is Markdown source: render it with raw HTML disabled, as for FAQ answers (9d)**. Show `URGENT` prominently. An announcement for an event that is not public yet never appears. Timestamps are ISO 8601 in Asia/Kolkata.
- **Dashboard item:** the public item plus `email` (`SENT`, `PENDING`, `NOT_SENT`, `SUPPRESSED` or null) and `for_my_events` (boolean: true when the item's event has the caller's `CONFIRMED` or `CHECKED_IN` registration; slice 4.7b2). Only the caller's own status is shown.
- **Admin item:** the public fields, `event {id, slug, title}`, `state` (`DRAFT`, `SCHEDULED`, `LIVE`, `EXPIRED`, `UNPUBLISHED`; derived), `email_dispatch`, `email` (`{state (WAITING, FANNING_OUT, QUEUED, CANCELLED), audience (ALL_PARTICIPANTS, EVENT_CONFIRMED), recipients, suppressed, sent, pending, failed, cancelled, started_at, fanned_out_at, rate_per_minute}` or null), `created_by {name}`, `created_at`, `updated_at`, `unpublished_at`, `unpublish_reason`, `version`.
- **Lifecycle.** Unpublish is terminal (409 `errors.announcement`); publish again by creating a new one. A publication time at or before now is stored as now; at most 90 days ahead. The expiry is after the publication time and at most 180 days after it. A published announcement cannot return to a draft or move. At most 200 announcements that are not unpublished and 10 pinned at once (409). `version` is optimistic (409 `errors.version`).
- **Email.** `email_dispatch: true` needs `acknowledge_email_irrevocable: true` (400 otherwise). Show before saving: "Email cannot be recalled once sent. Editing or unpublishing later will not change emails already delivered." Platform-wide announcements email every ACTIVE participant who has not opted out; event-scoped announcements (slice 4.7b2) email only ACTIVE participants with a `CONFIRMED` or `CHECKED_IN` registration for that event who have not opted out (`audience: EVENT_CONFIRMED`). Dispatch starts once the announcement (and its event, when scoped) is live/publicly visible, paced by `announcement_emails_per_minute`. Edits after that change only the web text (the PATCH answer carries `email_notice`); an unpublish cancels unsent emails and reports how many were sent (cannot be recalled) and cancelled.
- **Preference.** It turns off **announcement** email only. Account, sign-in code, registration and payment emails are always sent. No row means receive. Turning it off also cancels the caller's own unsent announcement emails (`cancelled_pending`).
- **Errors.** 400 `VALIDATION_FAILED` (a field), 401 anonymous on non-public routes, 403 `FORBIDDEN`, 404, 409 `errors.version`, `errors.announcement`, `errors.email_dispatch`, `errors.event_id`, `errors.is_pinned`, `errors.published_at`; 429 on the public limit; 503 when a lock timed out.
- **Setting (section 7).** `announcement_emails_per_minute`, 1 to 100, default 60, Admin only, a reason is required.

## 9o. Accommodation: the warden export (slice 4.13b) — LIVE-PENDING (plan `docs/phase-4/4.13b-WARDEN-EXPORT-CP0-PLAN.md`; FR-ACM-20 to FR-ACM-25; ED-33, ED-35; CADO-13). Admin Portal only, not Team A
One route, `MANAGE_ACCOMMODATION` (Admin only; no other role, no participant, no warden account or role exists, ED-35).

| Route | Body | Success |
|---|---|---|
| `POST /api/admin/accommodation/exports` | `{scope: "FULL" or "DELTA", since?, reason}`. `since` is required for DELTA and refused for FULL: ISO 8601 **with an offset**, within the last 365 days and not in the future. `reason` is 5 to 500 characters, no control characters. Unknown keys are 400 | **200, the `.xlsx` file itself** (`Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, `Content-Disposition: attachment; filename="warden-export-{full or delta}-{YYYYMMDD-HHMM}.xlsx"` with no personal data in the name, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Content-Length`) |

- **A POST on purpose:** it writes an audit row and moves personal data out, so CSRF applies, a browser never prefetches it and no date travels in a URL. There is no GET route, no link, no emailed copy and no stored copy. Errors stay JSON (`{ok, message, code, errors}`).
- **Errors.** 400 `VALIDATION_FAILED` on `errors.scope`, `errors.since`, `errors.reason` or an unknown key; 401 anonymous; 403 every non-Admin (checked before the body is read); 503 `SERVER_ERROR` when the audit row could not be written (no file is returned).
- **The audit row is committed before the file is released** (`accommodation.warden_exported`: actor, time, reason, target `accommodation_export`, metadata `scope`, `since`, `snapshot_at`, `applications`, `rows`, `removed`, `sha256`, `filename`; never a name, contact, gender, college or welfare value). Every export also queues a plain security notice (`accommodation_export_notice`) to each OTHER active Admin: who, which kind, how many people, when.
- **Sheet 1, "Warden export"** (header row bold, frozen and autofiltered; one row per person; sorted by gender label, then group number, then position, so the warden can sort and group by gender and group), exactly these 15 columns in this order (4.13d: the two money columns of FR-ACM-21 are gone; category and times are new): `Application ID`, `Group number`, `Participant name`, `Unique User ID`, `Gender`, `Category` (`University campus` or `External`), `College / institution`, `Mobile number`, `Email`, `Arrival date`, `Arrival time`, `Departure date`, `Departure time`, `Nights`, `Applicant / group leader`. Gender is the label the Admin entered, never the code. Dates are real spreadsheet dates (`yyyy-mm-dd`); times are `HH:MM` text; the last column is "Yes" or "No". **Never** a medical, accessibility or emergency-contact column or value, never a SAP ID, never an internal id.
- **Sheet 2, "Export details":** the time, scope, `since`, counts and the handling warning. **Sheet 3, "Removed since"** (a DELTA only): the Application ID, group number and rejection date of applications confirmed earlier and rejected since the date, and nothing else.
- **Selection.** FULL: every `CONFIRMED` or `COMPLETED` application (applications awaiting review, `REJECTED` and `EXPIRED` are never listed). DELTA: those with `confirmed_at` on or after `since` (inclusive). The portal pre-fills `since` with the last export's `snapshot_at` minus 10 minutes, because a confirmation can commit just after an export's snapshot while carrying an earlier time; an overlapping row is harmless (Application ID and group number identify it).
- **Group number.** Permanent: assigned once, by the database, when an application first enters `CONFIRMED` (migration `accommodation.0007_group_number`; existing confirmed rows are numbered in confirmation order), never changed, never reused (a rejection keeps it), may skip. The Admin application detail gains `group_no` (null until confirmed). Full and delta files therefore agree on every group's number.
- **Recent exports** are read from `GET /api/admin/audit?action=accommodation.warden_exported` (13a). The writer is the standard library only (no new dependency).
- **Mark festival complete (WX-18):** `POST /api/admin/accommodation/complete` with `{reason}` (5–500 chars) returns `200 {ok: true, completed, left_paid}` and moves every `CONFIRMED` application to `COMPLETED` in batches of 200 after `festival_end_date` (409 `errors.festival` earlier; applications awaiting review left untouched and counted as `left_paid`; idempotent replay returns `completed: 0`). Each transition writes `accommodation.completed`.

## 9t. Event cancellation (slice 4.6d1) — LIVE-PENDING (plan `docs/phase-4/4.6d-ROSTER-LOCK-CP0-PLAN.md`; ED-10). Admin Portal only, plus one additive public field

An Admin can cancel an event from PUBLISHED up to LIVE. Cancellation is a terminal marker, not a ninth state: the eight lifecycle states are unchanged and the marker can never be undone.

- `POST /api/admin/events/<id>/cancel` (Admin only). Body `{reason, confirm, expected_version, dry_run}`; unknown keys are 400 `NOT_ACCEPTED`. `dry_run: true` returns 200 `{ok, dry_run: true, event: {id, slug, state, version}, counts}` and writes nothing (reason and confirm are optional then). Otherwise `reason` (1 to 500 characters, one line), `confirm` (the event's own slug, typed back; a mismatch is 400 on `confirm`) and `expected_version` are required: 202 `{ok, replayed: false, cancellation}`; the same cancellation again is 200 with `replayed: true`; another reason is 409 on `event`. A stale version, a DRAFT, archived or RESULTS_PENDING-or-later event is 409 on `event`.
- `GET /api/admin/events/<id>/cancellation` (Admin only): 200 `{ok, cancellation}`, `null` until cancelled, then `{cancelled_at, cancelled_by, reason, completed_at, remaining: {open_orders, registrations, teams}, blocked: [{ref, code, message}], markets_voided}`. Poll it until `completed_at` is set.
- The Admin event reads gain `cancelled_at`, `cancel_reason`, `cancellation_completed_at` (the list gains `cancelled_at`).
- A cancelled event refuses every lifecycle move, edit and archive (400 on `event`, "This event has been cancelled."), refuses every checkout line (409 `CHECKOUT_BLOCKED`, blocking code `REGISTRATION_CLOSED`, same message) and refuses new or opened prediction markets (409 on `event`). Its open and closed prediction markets are voided in the same transaction and the stakes are returned in full.
- **Public (Team A):** the public event object gains `cancelled: true|false`. A cancelled event stays listed: hide the register button (`registration_open` is `false`) and keep the page. The reason is never public.
- No refund exists anywhere (FR-REG-34): nothing here, and no participant route, cancels a registration.
- After the marker, the server ends every registration and unpaid order of the event (a background job, retried every minute): each live registration becomes `CANCELLED` (its Base Coins reversed once, the place returned, the participant emailed with the reason), each unpaid order becomes `FAILED` (its payment cancelled; the payer's other events in that order are voided, so they can check out again), and for `TEAM` events every team's live rows cancel together returning one place per team and expiring slots `TEAM_CANCELLED` (`4.6d2`). `remaining` falls to zero (`teams` included) and `completed_at` is set. A row or team the job cannot finish yet is listed in `blocked` with a `code` (`REVERSAL_PENDING`, `AUTHORITY_INACTIVE`) and retried. A payment that lands after the cancellation is kept (SUCCESS, never refunded) and its registration is cancelled.
- `POST /api/admin/registrations/<RG-ref>/cancel` (Admin only, `CANCEL_REGISTRATIONS`): body `{reason, scope?}` (`reason` 1 to 500 characters; `scope` `REGISTRATION` or `TEAM`). 200 `{ok, replayed, registration, reversal, place_returned}`; `reversal` is `{reversal_id, amount, recovered, shortfall}` or `null` when the registration had no reward. The same reason again is 200 `replayed: true`; another reason, an unpaid or ended registration, a final event, or a waiting coin-reversal request is 409 on `errors.registration`. A team row without `scope: "TEAM"` returns 409 naming the team ref and live member count; passing `scope: "TEAM"` cancels the whole team (`4.6d2`).
- **Admin team interventions (slice 4.6d2, Admin only):**
  - `POST /api/admin/teams/<TM-ref>/cancel` (`CANCEL_REGISTRATIONS`): body `{reason}` (1..500). 200 `{ok, replayed, team, reversal, place_returned}`. Cancels all live team rows, reverses coins, returns one place, expires slots `TEAM_CANCELLED`.
  - `POST /api/admin/teams/<TM-ref>/members/<IV-ref>/remove` (`MANAGE_TEAM_ROSTERS`): body `{reason}` (1..500). 200 `{ok, replayed, team}`. Cancels a bound member's registration and reverses their coins (`MEMBER_REMOVED_BY_ADMIN`), purges held keys, notifies members (`team_changed_by_admin`); 409 if dropping a confirmed team below minimum, if the member is the current leader (`"Transfer leadership first."`), if the member is the founding payer (`"The paying member holds the team's place; cancel the team instead."`), or once `RESULTS_PENDING` or later.
  - `POST /api/admin/teams/<TM-ref>/leader` (`MANAGE_TEAM_ROSTERS`): body `{member_id, reason}` (`IV-...`, 1..500). 200 `{ok, replayed, team}`. Transfers `Team.leader_id` to an `ACCEPTED` member advancing `leader_changed_at`, preserving payer vs leader split (`order_id` to payer only, `blocking` to leader only); 409 from `RESULTS_PENDING` onward.
- **Participant registration and team reads (additive):** registration detail includes `cancelled_at` and `cancellation_reason` (show the reason to the participant); `qr` is `null` once invalidated; `team.role` reflects `Team.leader_id`. Team detail includes `roster_locked_at`; `order_id` is exposed only to the order payer and `blocking` only to the current leader (`H-d`). No participant route cancels or refunds anything. `TEAM_CHECKOUT_ENABLED` remains `False` until explicit owner authorization.

## 9u. Reconciliation, close-out and exports (slice 4.14b1) — LIVE-PENDING (plan `docs/phase-4/4.14-ANALYTICS-CLOSEOUT-CP0-PLAN.md` section 4.14b; FR-ANL-16 to 22; ED-35, ED-C16). Admin Portal only, not Team A
Every route is Admin only: `MANAGE_RECONCILIATION` (reconciliation and close-out routes) or `EXPORT_FESTIVAL_DATA` (exports); no other role, no named permission. Every answer is `Cache-Control: no-store`. Every write needs the CSRF token. `apply`, `acknowledge`, `close` and `reopen` also need an `Idempotency-Key` (8 to 64 of `A-Za-z0-9_-`): a retry with the same key and body returns the first success; the same key with another body is 409 (`detail_code` `KEY_REUSED`). Refusals are not stored, so a refused request may be sent again.

**Refusal names.** The error catalogue has no conflict codes, so the plan's names travel as an additive top-level `detail_code` on a 409 `VALIDATION_FAILED` (the field at fault is in `errors`): `RUN_ACTIVE`, `ALREADY_ACKNOWLEDGED`, `NOT_SUPERSEDABLE`, `CHECKS_FAILED` (also `checks`: the failing checks), `REPORT_CHANGED`, `ALREADY_CLOSED`, `NOT_CLOSED`, `PURGE_STARTED`, `KEY_REUSED`, and on a 400 `TOO_MANY_ROWS`.

| Route | Body or query | Success |
|---|---|---|
| `GET /api/admin/reconciliation/summary` | none | Per flow the latest run, the last completed run and the unexplained count; order-check and shortfall counts; the close-out state |
| `POST /api/admin/reconciliation/runs` | `{flow: REGISTRATION or TOPUP or ACCOMMODATION, scope: FULL or WINDOW, hours?}` (`hours` 1 to 744, WINDOW only) | 202 `{run}` in state `QUEUED`; a background task runs it. 409 `RUN_ACTIVE` while one is queued or running for the flow |
| `GET /api/admin/reconciliation/runs?flow=&page=` and `GET .../runs/<RR-ref>?class=&page=` | none | Runs; one run with its items (100 per page), each item with its `subject_key` and its acknowledgement |
| `GET /api/admin/reconciliation/orders?check=&after=` | `check` one of six; `after` the last `subject_key` | The FR-ANL-16a rows (100 per page) with `next` |
| `GET /api/admin/reconciliation/shortfalls?after=` | `after` a `TX-` ref | The FR-ANL-19 rows (100 per page), `next`, `entries`, `coins` |
| `POST /api/admin/reconciliation/payments/<PY-ref>/apply` | `{reason}` (10 to 500 characters) | 200 `{payment, outcome, payment_state}`: the audited 4.5 `apply_missed` unchanged; its 404 and 409 answers pass through |
| `POST /api/admin/reconciliation/acknowledgements` | `{subject_key, disposition: RESOLVED_OUTSIDE or REFUND_OUTSIDE_SYSTEM or ACCEPTED_LOSS or EXPLAINED, reason}` | 201. 400 on a key that is not outstanding; 409 `ALREADY_ACKNOWLEDGED`; 409 `NOT_SUPERSEDABLE` for a `...#n` key while closed, without its previous row or twice |
| `POST /api/admin/reconciliation/closeout/preview` | none | 200 `{report, report_sha256, checks, can_close}`; writes only its audit row |
| `POST /api/admin/reconciliation/closeout/close` | `{reason, confirm: "CLOSE RECONCILIATION", report_sha256}` | 201 `{event}`. 409 `CHECKS_FAILED`, `REPORT_CHANGED`, `ALREADY_CLOSED` |
| `POST /api/admin/reconciliation/closeout/reopen` | `{reason, confirm: "REOPEN RECONCILIATION"}` | 201 `{event}`. 409 `NOT_CLOSED`, `PURGE_STARTED` |
| `GET /api/admin/reconciliation/closeout` | none | `{state, closed_at, integrity_ok, events, drift, required_checks}` |
| `GET /api/admin/exports/<kind>?...` | kinds `registrations` (`event`, `state`), `participants` (`participant_type`, `state`), `payments` (`flow`, `from`, `to`), `ledger` (`from`, `to`, `type`), `predictions` (`event`); `from` and `to` are required, Asia/Kolkata dates, at most 31 days | `text/csv` attachment `tf-<kind>-<yyyymmdd-hhmm>.csv` (UTF-8 BOM, CRLF, every cell quoted, formula-safe). Unknown parameter 400; unknown kind 404 |

- **Subject keys** (stable across runs): `PAYMENT:<class>:<PY-ref or gateway payment id>`, `ORDER:<check>:<OR-ref>`, `SHORTFALL:<TX-ref>`. A wrong note is replaced only after a reopen, by `<key>#2`, `#3`, ... ; the effective note is the highest. Notes are immutable.
- **The close needs every required check to PASS.** Checks that are not built answer `NOT_BUILT` and block; a circulation imbalance (L-1) and an integrity problem (I-1) can never be explained away. Every check is built since 4.14b2 (section 9ae).
- **Close-out is a signed report, not a lock:** webhooks and corrections still arrive; `GET .../closeout` shows the drift. The report holds refs, codes and counts only. Reopening is refused once personal data has been purged (the database refuses it too).
- **Exports** audit `reconciliation.exported` (kind, filters, row count, columns version; never a file value) in the same transaction that reads the rows, refuse above 100 000 rows (400 `TOO_MANY_ROWS`, no audit row, no file), and carry no mobile, SAP ID, year, gender, ID document, welfare value, gateway signature or raw body. Standard library only.
- **Emails.** Closing and reopening queue the security notice `reconciliation_closeout_notice` to each OTHER active Admin.
- **Migrations.** `reconciliation.0001_initial` (five tables, CHECKs, guard triggers) and `ledger.0007_shortfall_idx`.
## 9r. Coins: expiry sweep and cohort expiry (slice 4.11b) — LIVE-PENDING (plan `docs/phase-4/4.11b-EXPIRY-CP0-PLAN.md`; ED-12, ED-C6, ED-C1)
Admin only (`MANAGE_COIN_EXPIRY`; Coin Manager, every other role and every participant 403 `FORBIDDEN`, judged before any lookup, so an unknown reference also answers 403; anonymous 401). No participant route changes: an expired balance is an `EXPIRY` entry in the participant's history (`type: "EXPIRY"`, a fixed reason, no Admin text).

| Route | Body or query | Success |
|---|---|---|
| `GET`/`POST /api/admin/coins/expiry/cohorts` | POST `{name, participant_type?, campus_id?}`: a cohort is defined by stored attributes only (`participant_type` `NMIMS` or `EXTERNAL`, and for NMIMS a `campus_id`), at least one; never a list of people | GET: paged `{id, name, participant_type, campus_id, created_at}`. POST: 201 `{cohort}`; 409 for a duplicate name |
| `GET /api/admin/coins/expiry/cohorts/<XC-ref>/dry-run` | — | `{cohort, dry_run: {count, total}}`: the participants who would lose coins now and how many coins (balance minus active holds). Writes nothing. **409** `errors.cohort` when the cohort has fewer than 10 participants (ED-C25; also on apply) |
| `POST /api/admin/coins/expiry/cohorts/<XC-ref>/apply` | header `Idempotency-Key` (required); `{reason, confirm_count, confirm_total}` | **202** `{run}` (state `RUNNING`; the worker processes it); a replay of the same key and body is 200. **409** `VALIDATION_FAILED` with `dry_run: {count, total}` when the confirmed figures no longer match (repeat the dry run), or when nothing would expire |
| `GET /api/admin/coins/expiry/runs`, `GET .../runs/<XR-ref>` | — | `{run: {id, kind (GLOBAL, COHORT), state (RUNNING, DONE, SUPERSEDED), expiry_at, cohort_id, reason, dry_run_count, dry_run_total, affected_count, total_expired, created_at, completed_at}}`; `affected_count` and `total_expired` are set when the run ends |

- **What expires.** Balance minus active holds (ED-12). A later release, stake return or bonus from a hold that was active at the sweep is expired too, as one linked `EXPIRY` (`EXPIRY:after:<entry>`); a staff correction is never re-expired. Restoring expired coins is by a compensating credit through the existing adjustment routes (9f), never by deleting an entry.
- **The scheduled sweep** (`GLOBAL` run) starts by itself once the Admin-set `coin_expiry_at` is reached (the same instant as the `COIN_SPENDING_CLOSED` cut-off). Extending the timestamp before it runs means no run; mid-run it ends `SUPERSEDED`.
- **Reason and audit.** The apply `reason` is mandatory (staff text, not shown to participants) and audited with the dry-run figures (`coins.expiry_run_started`, `coins.expiry_cohort_created`, `coins.expiry_run_completed`).

## 9w. Analytics: the Admin dashboard and reports (slice 4.14a1) — LIVE-PENDING (plan `docs/phase-4/4.14-ANALYTICS-CLOSEOUT-CP0-PLAN.md` section 4.14a; ED-35, ED-C16). Admin Portal only, not Team A
Read-only routes (the reports below and the record listings), **Admin only** (`VIEW_ANALYTICS`; no other role, no named permission). GET only; every answer carries `Cache-Control: no-store`, `ok`, and `computed_at` (the database instant of one REPEATABLE READ, READ ONLY snapshot, so every figure of a response is from the same moment). Nothing is cached: "refresh" asks again. A non-Admin gets `403 FORBIDDEN` before anything is looked up.

| Route | Query | Answer |
|---|---|---|
| `GET /api/admin/analytics/dashboard/<group>` | — | `{group, computed_at, figures[], available}`; `group` is `registrations`, `orders`, `revenue`, `coins` (adds `balanced`), `predictions`, `vendors`, `accommodation`, `accounts`, `health`, `teams`, `attendance`, `sidequest` (9ad) or `challenges` (4.14c: `challenges.assigned`, `.accepted`, `.rejected`, `.expired`, `.completed`, `.failed`, `.completion_rate`, `.fee_coins`). Any other name is `404` |
| `GET /api/admin/analytics/redemptions` | `vendor` (`VN-`), `item` (`IT-`), `from`, `to`, `page`, `page_size` | The records behind "Total redemptions" (see **Record listings** below). Also needs `MANAGE_INVENTORY` |
| `GET /api/admin/analytics/issued-coins` | `line` (an issued circulation line), `from`, `to`, `page`, `page_size` | The records behind "Total coins issued". Also needs `VIEW_COIN_LEDGER` |
| `GET /api/admin/analytics/records/<dataset>` | the dataset's own filters, `page`, `page_size` | The records behind every other figure (see **Record lists** below). Also needs the dataset's capability |
| `GET /api/admin/analytics/funnel` | `event=EV-…` optional | Per event: `stages` (registered, paid, confirmed, checked_in, each with `count` and `available`) and `drop_off` (`count`, `percent`, null when the earlier stage is 0). `404` for an unknown event |
| `GET /api/admin/analytics/circulation` | — | The lines (issued, removed, zero), `issued_total`, `removed_total`, `in_circulation`, `held`, `spendable`, `purchased`, `earned`, `balanced`, the three `checks`, `differences`, `unmapped`, `inventory_value`, `circulation_exceeds_inventory`, `rounding_surplus` |
| `GET /api/admin/analytics/holds` | `kind`, `older_than_minutes`, `after` | Active holds oldest first, 100 per page (`next_after` is the cursor), with `totals` by kind and age bucket and `unresolved_markets` |
| `GET /api/admin/analytics/staff-activity` | `from`, `to`, `actor` (account id) | Per staff member: action counts by code |
| `GET /api/admin/analytics/coin-managers` | `from`, `to` | Per Coin Manager (and Admin, separately): manual credits and debits applied (count, value), approvals requested, granted, refused; and the decisions each Admin made |
| `GET /api/admin/analytics/indicators` | `kind`, `threshold` (needs `kind`), `from`, `to` | FR-SEC-2 indicators (the other three: 9ad); each result has `status` (`OK` or `NOT_AVAILABLE`), the applied and default thresholds, and rows |

- **A figure** is `{key, label, value, unit, available, drill}`. `unit` is `count`, `coins`, `paise`, `ratio` or `percent`. `available: false` means the source module is not built (no data yet): the value is 0 and is not a measurement. `drill` is `{route, params}` naming the portal record page and the filters that narrow it; it is `null` only for the accommodation gender cells, for `accommodation.housed` when that split is suppressed, and for a figure that is not `available`.
- **Record listings (FR-ANL-3, AT-ANL-06).** The list envelope of FR-API-7 (`count`, `next`, `previous`, `results`; 50 per page, at most 200) with `computed_at` and `total_coins`, the coins of **every** matching record, not of the page. Unfiltered, `redemptions` has `count` = `vendors.redemptions` and `total_coins` = `vendors.coins`; `issued-coins` has `total_coins` = `coins.issued`, and with `line=<key>` = `coins.issued.<key>`. Newest first.
  - `redemptions` rows (`CONFIRMED` only): `{ref, unique_user_id, stall: {ref, name}, item: {ref, name}, coins, confirm_method, confirmed_at, transaction_id}` (`transaction_id` is the debit entry).
  - `issued-coins` rows: `{transaction_id, unique_user_id, type, line, line_label, coins, source_type, created_at}`. The entries are those the circulation report puts on an issued line (manual, adjustment and reversal **credits** included). No reason, actor or name: `GET /api/admin/coins/entries/<transaction_id>` shows one entry in full.
  - `from` and `to` are optional inclusive Asia/Kolkata dates (by confirmation time, or entry time) with **no default and no 31-day limit**, so an unfiltered list matches its all-time figure. A bad reference, line or date is `400 VALIDATION_FAILED` keyed by the parameter; a page past the end is `404`. There is no participant filter: no personal data goes in a URL.
  - **Drill links** that open these: `coins.issued`, `coins.issued.<line>` (`/reports/issued-coins`), `vendors.redemptions`, `vendors.coins`, `vendors.stall.<ref>.*`, `vendors.item.<ref>` (`/reports/redemptions`), and `predictions.payouts` (`/reports/issued-coins`).
- **Record lists (`records/<dataset>`).** Every other drill is `/reports/records/<dataset>` with the list's filters. The answer is the list envelope with `dataset`, `title`, `computed_at`, `columns` (`{key, label, unit}`; `unit` is `text`, `count`, `coins`, `paise`, `time` or `flag`), `total` with `total_column`, and `matched` with `matched_column` (null where unused). `results` rows are keyed by the columns. A list reconciles with its figure by the figure's unit: `count` = the list's `count`; `coins` and `paise` = `total`; `percent` = `matched / count`; `ratio` = `total / count`. A live platform can move between the dashboard and the list; `computed_at` states each instant. An unknown dataset is `404`; an unknown, misspelt or missing required filter is `400 VALIDATION_FAILED` keyed by its name.

| Dataset | Also needs | Filters | Drilled from |
|---|---|---|---|
| `registrations` | `VIEW_EVENTS` | `state`, `set=confirmed`, `mode`, `event` | `registrations.*`, `attendance.confirmed`, attendance rates (`matched` = checked in) |
| `orders` | `VIEW_EVENTS` | `state`, `set=paid\|with_events` | `orders.created`, `.awaiting_payment`, `.paid`, `.expired`, `.failed`, `.average_events` |
| `blocked-checkouts` | `VIEW_FULL_AUDIT` | `event`, `code` | `orders.blocked_*` |
| `reservations` | `VIEW_EVENTS` | `bucket` with `as_of` | `orders.reservations.*` |
| `payments` | `MANAGE_RECONCILIATION` | `flow`, `status=success\|pending\|failed` | `revenue.total`, `revenue.<flow>`, `payments.*`, `accommodation.revenue` |
| `event-fees` | `MANAGE_RECONCILIATION` | `event` | `revenue.event.*` |
| `ledger` | `VIEW_COIN_LEDGER` | `line` or `set=removed\|purchased\|earned` | `coins.removed`, `.redeemed`, `.purchased`, `.earned` |
| `balances` | `VIEW_COIN_LEDGER` | `measure=balance\|held\|spendable` (required) | `coins.in_circulation`, `.held`, `.spendable` |
| `holds` | `VIEW_COIN_LEDGER` | `kind`, `bucket` with `as_of` | `predictions.active_holds`, `.held_coins`, `health.holds.*` |
| `requests` | `ADJUST_COINS` | `kind=adjustment\|reversal` (required) | `health.pending_*` |
| `stock` | `MANAGE_INVENTORY` | `set=low\|out` | `coins.inventory_value`, `vendors.low_stock`, `.out_of_stock` |
| `markets` | `MANAGE_PREDICTIONS` | `set=open\|unresolved\|settled` | `predictions.open`, `.unresolved`, `.settled` |
| `stakes` | `MANAGE_PREDICTIONS` | none | `predictions.staked` |
| `applications` | `MANAGE_ACCOMMODATION` | `state` | `accommodation.<state>` |
| `housed` | `MANAGE_ACCOMMODATION` | none | `accommodation.housed` |
| `accounts` | `CREATE_STAFF_ACCOUNT` | `group`, `role`, `state`, `type`, `security=set` | `accounts.*` |
| `failed-emails` | `VIEW_FULL_AUDIT` | none (no recipient address is listed) | `health.failed_emails` |
| `webhooks` | `MANAGE_RECONCILIATION` | `as_of` (required) | `health.unprocessed_webhooks` |
| `indicator` | `VIEW_ANALYTICS` | `kind`, `from`, `to` (required) | `health.indicator.*` (every row, not the report's first 100) |
| `teams` | `VIEW_TEAM_ROSTERS` | `set=live\|confirmed\|at_risk` (`at_risk` with `as_of`) | `teams.*` |
| `invitations` | `VIEW_TEAM_ROSTERS` | none | `teams.invitations_outstanding` |
| `check-ins` | `VIEW_ATTENDANCE` | `event`, `method` | `attendance.checked_in`, `.method.*`, `.event.<ref>` |
| `attempts` | `VIEW_ATTEMPTS` | `tier`, `measure=approved\|flagged\|disqualified` | `sidequest.attempts`, `.tier.*`, the three shares (`matched`) |
| `participant-days` | `VIEW_ATTEMPTS` | `day` | `sidequest.active.*`, `.attempts_per_participant_day` |
| `unresolved-flags` | `VIEW_ATTEMPTS` | none | `sidequest.unresolved_flags` |
| `first-completions` | `VIEW_ATTEMPTS` | none | `sidequest.first_completions` |
| `challenge-assignments` | `VIEW_CHALLENGE_ASSIGNMENTS` | `state`, `set=accepted\|completed` | `challenges.*` except the fee figure; `challenges.completion_rate` is `set=accepted` with `matched` = completed. `challenges.fee_coins` is `ledger?line=challenge_fee` (`VIEW_COIN_LEDGER`; the fees collected, a returned fee is on the reversals line) |

  Participants are named by Unique User ID only, staff by name. No contact detail, SAP ID, gender, free-text reason or evidence is listed, and filters are states, references, flags and dates only.
- **Windows** (`from`, `to`) are inclusive Asia/Kolkata dates, at most 31 days; the default is the last 7 days. A bad date or a longer period is `400 VALIDATION_FAILED` keyed by the parameter.
- **Privacy.** The reports are aggregates only. The holds report, the record listings and the indicators name a participant by Unique User ID (and a stall by `VN-` ref); the staff reports name staff. The accommodation gender split shows `"<5"` for a count of 1 to 4 and for its complement; those cells carry no drill. No welfare data is read.
- **Blocked checkouts** are counted from the new audit action `registration.checkout_blocked` (event refs and blocking codes only), de-duplicated per participant per 10 minutes and capped at 20 per participant per hour, so the figure is "blocked checkouts, de-duplicated".

## 9v. SideQuest lab operations (slice 4.8a) — LIVE-PENDING (plan `docs/phase-4/4.8a-c-SIDEQUEST-CP0-PLAN.md` A.3; FR-SQ-2 to 27, FR-SYS-9 to 11; ED-15 to ED-18, ED-C16, ED-C17). Admin Portal only
Capabilities: `CONFIGURE_SIDEQUEST` (Admin, SideQuest Manager; an Event Coordinator **only while holding a live unscoped `SIDEQUEST_MANAGE`**), `APPROVE_SIDEQUEST_LIMITS` (Admin), `OPERATE_LAB` (Admin, SideQuest Manager; an Event Coordinator or a Volunteer **only while holding a live `PROCTOR` that counts for the session**), `RECORD_RETROSPECTIVE_ATTEMPT` (Admin, SideQuest Manager). A Coin Manager, a Vendor and a participant are refused every route (403, before the body is read). `PROCTOR` is granted by an Admin only (ED-C17); a grant may be scoped to a lab session (`scope: {type: "LAB_SESSION", session_ref}`), and then counts only for that session, while it is open and for `result_upload_window_minutes` after it closes.

**Errors use the catalogue (3.2); the plan's own name is in the top-level `reason`.** `ATTEMPT_LIMIT_REACHED` carries `details.limit` (`DAY`, `ACTIVITY`, `TIER`, `TIER_DAILY`, `FESTIVAL_TOTAL`). `OUTSIDE_OPERATING_WINDOW`, `ELIGIBILITY_FAILED` (`reason` `NOT_REGISTERED`), `ELIGIBILITY_FAILED` with `reason` `ACCOUNT_NOT_ACTIVE` for a suspended or restricted participant (never the `ACCOUNT_NOT_ACTIVE` code, which signs the CALLER out). 409 `VALIDATION_FAILED` with `reason`: `HANDLE_MISMATCH`, `EVENT_UNAVAILABLE`, `TERMINAL_IN_USE`, `TERMINAL_OUT_OF_SERVICE`, `SESSION_CLOSED`, `ATTEMPT_IN_PROGRESS`, `EVENT_SETTLED`, `DAY_SETTLED`, `DAY_CHANGED`, `STALE_VERSION`, `HANDLE_TAKEN`, `ACTIVITY_EXISTS`, `ALREADY_DECIDED`, `ATTEMPTS_IN_PROGRESS`, `ATTEMPT_NOT_STARTED`. **A refusal never carries a name, a SAP ID, a Unique User ID or a handle**: an unknown identifier, a staff account and an unregistered participant all answer `NOT_REGISTERED`. Lookups are rate limited per operator and fail closed (429; 503 when the store is down).

| Route | Capability | Body and success |
|---|---|---|
| `GET/PATCH /api/admin/sidequest/settings` | configure; **Admin only** for `default_daily_limit`, `festival_total_cap`, `result_upload_window_minutes`, `lookup_limit_per_window` and `lookup_window_minutes` (limits, Proctor authority and the lookup rate; SQB-5, ED-C17, SQ-8): a Manager and a Coordinator with `SIDEQUEST_MANAGE` change the file limits only | PATCH `{version, default_daily_limit?, festival_total_cap?, result_upload_window_minutes?, lookup_limit_per_window?, lookup_window_minutes?, result_file_max_bytes?, result_file_max_rows?, evidence_max_bytes?}` |
| `GET/POST /api/admin/sidequest/activities`, `PATCH .../:id` | configure | `{quest_type: "TYPING", event_id, title}`; PATCH `{version, title?, active?, event_id?}`; the event must require SideQuest linkage |
| `GET/POST /api/admin/sidequest/tiers`, `PATCH .../:id` | configure | `{activity_id, code, label, sort?, daily_limit?, active?}`; `reward_coins`, `min_score`, `min_speed`, `min_accuracy` and `daily_limit` are **Admin only** (a Manager's tier starts at reward 0 with no tier limit; a Manager proposes a `TIER` limit rule instead) |
| `GET/POST /api/admin/sidequest/terminals`, `PATCH .../:id` | configure | `{code, label?}`; PATCH `{version, code?, label?, status?}`; `OUT_OF_SERVICE` on an occupied terminal is 409 |
| `GET /api/admin/sidequest/windows`, `GET/PUT .../windows/:day` | configure | PUT `{opens_local, closes_local, version?}` (HH:MM, Asia/Kolkata); no row means the lab is closed that day |
| `GET/POST /api/admin/sidequest/limits` | configure; propose by Manager or Admin only | `{dimension: DAY, ACTIVITY, TIER or FESTIVAL_TOTAL, activity_id?, tier_id?, day_number?, limit, reason}`; an Admin's rule applies at once, a Manager's waits |
| `POST /api/admin/sidequest/limits/:id/approve`, `.../reject` | Admin | `{reason}` |
| `GET/POST /api/admin/sidequest/overrides`; `POST .../:id/approve`, `.../reject` | as limits | `{sap_id` or `unique_user_id, activity_id, day_number, extra_attempts: 1 to 3, reason}`; an approved override adds its attempts to every per-day dimension and never to `FESTIVAL_TOTAL` |
| `PUT /api/admin/sidequest/handles/:unique_user_id` | configure | `{external_handle}`, 1 to 64 printable characters, case-insensitively unique |
| `GET/POST /api/staff/sidequest/sessions`; `POST .../:ref/close` | list: operate; open and close: configure | `{activity_id, day_number, label}`; a session with `STARTED` attempts does not close |
| `GET /api/staff/sidequest/sessions/:ref/board` | operate | the terminal grid: free, or in use (attempt ref, tier, start time); no participant names |
| `POST /api/staff/sidequest/lookup` | operate | `{session, sap_id` or `unique_user_id}` (`qr` is 400 until 4.6b1a): the FR-SQ-14 card, or a refusal |
| `POST /api/staff/sidequest/checkin` | operate | the same body; 201 new, 200 already checked in: `{checkin: {ref, created}, card}` |
| `POST /api/staff/sidequest/attempts` | operate; `Idempotency-Key` required | `{checkin, terminal (code), tier (code), external_handle?}` (pre-filled from the mapping; a handle that differs from the mapping on file is 409 `HANDLE_MISMATCH`, and only a Manager's or Admin's `PUT /handles` changes it) -> 201 `{attempt, replayed}` |
| `POST /api/staff/sidequest/attempts/:ref/finish` | operate | `STARTED` -> `RESULT_PENDING`, `completed_at` set once |
| `POST /api/staff/sidequest/attempts/retrospective` | Admin, Manager | `{sap_id` or `unique_user_id, tier_id, terminal, external_handle?, started_at, completed_at, reason, session?}` (offsets required): `is_retrospective`, `RESULT_PENDING`, review-required |

- **Not gated on LIVE** (SD-103 O-3): a start is refused only once the SideQuest event is `SETTLED` (`EVENT_SETTLED`). The day is the IST date mapped to a festival day, read from the database clock; no window row for the day means closed.
- **Every configuration write** increments one global configuration version and appends one snapshot; an attempt stores the version it started under. The card, board and every payload carry no medical, accessibility, gender or emergency-contact data.

## 9x. SideQuest result import and matching (slice 4.8b) — LIVE-PENDING (plan `docs/phase-4/4.8a-c-SIDEQUEST-CP0-PLAN.md` B; FR-SQ-28 to 38, 51c, 52; FR-SEC-1; ED-15, ED-16; ED-C16, ED-C17). Admin Portal only
Capabilities: `UPLOAD_RESULTS` (Admin, SideQuest Manager; an Event Coordinator or a Volunteer **only while a live `PROCTOR` counts for the session**, and an Event Coordinator also with an effective assignment to the SideQuest event), `BIND_RESULT_ROWS` (Admin, SideQuest Manager), `VIEW_RESULT_FILES` (Admin, SideQuest Manager; an Event Coordinator **only** with a live `SIDEQUEST_REVIEW` for the event or an effective assignment to it). Every one is a role gate that runs before the body is read; a participant, a Coin Manager and a Vendor are refused 403 before any parser or upload handler runs, and so is a Volunteer or Coordinator who holds no grant that could count. The session-scoped `PROCTOR` counts while the session is open and for `result_upload_window_minutes` after it closes (SQB-18); an unscoped or event-scoped one always. The authority is judged again under locks on every row of an import (a revoked Proctor stops at the next row).

**Errors use the catalogue (3.2); the plan's own name is in the top-level `reason`.** 400 `VALIDATION_FAILED`: `reason` `FILE_TYPE_REFUSED` (`details.refusal` one of `NOT_XLSX`, `MACRO`, `EMBEDDED_OBJECT`, `ACTIVEX`, `CONNECTION`, `EXTERNAL_LINK`, `OLE_OBJECT`, `NESTED_ARCHIVE`, `EXTERNAL_RELATIONSHIP`, `DTD_OR_ENTITY`, `BAD_ENCODING`, `DDE_FORMULA`, `DECOMPRESSION_LIMIT`, `COMPRESSION_RATIO`, `BAD_ARCHIVE`, `BAD_ENTRY_NAME`, `DUPLICATE_ENTRY`, `ENCRYPTED_ENTRY`, `TOO_MANY_ENTRIES`, `MISSING_PART`, `BAD_SHEET_TARGET`, `BAD_CELL_REF`, `XML_INVALID`, `EMPTY_SHEET`), `FILE_TOO_LARGE` (a sheet over the row, column or string cap; 413 when the upload itself is over `result_file_max_bytes`), `MISSING_COLUMNS` (`details.columns` names each; `errors["columns[<name>]"]`), `AMBIGUOUS_COLUMN`, `UPLOAD_SHAPE`. 409 `VALIDATION_FAILED`: `ROW_NOT_UNMATCHED`, `ATTEMPT_NOT_IN_SESSION`, `ATTEMPT_NOT_OPEN`, `DAY_SETTLED`. 409 `DUPLICATE_SUBMISSION` (`reason` `ATTEMPT_HAS_RESULT`): a bind to an attempt that already has a result. A refused file leaves nothing behind (no stored file, no result file; one audit row with the reason, size and SHA-256). A valid workbook that fails later (a missing column) is **kept** as a file record.

| Route | Capability | Body and success |
|---|---|---|
| `POST /api/staff/sidequest/results/import` | upload; **`Idempotency-Key` required** | multipart: exactly one `file` part and one `session` (`LS-` ref); the CSRF token must be in the `X-CSRFToken` header (a form-field token is not read, so the body is never parsed first). 201 `{result_file, replayed: false, rows, limitation_notice}`; 200 with `replayed: true` for bytes already uploaded to the session (nothing is stored or applied twice) |
| `GET /api/staff/sidequest/results`, `.../:ref` | view | the files the caller may see with row counts per outcome; the per-row report. A row carries `{id, row_number, outcome, check_failed, message, attempt_ref, bound}`; the external handle (and attempt number, tier, accuracy, time) only on an unmatched row |
| `GET /api/staff/sidequest/results/:ref/download` | view | the raw file, exactly as uploaded, as `attachment; filename="result-<ref>.xlsx"` with `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'; sandbox`, `Cache-Control: private, no-store`; audited; never served when its size or SHA-256 no longer matches |
| `GET /api/staff/sidequest/results/unmatched` | view | `{results, open_attempts}`: unmatched rows and, for a caller who may bind, each session's open attempts (refs and numbers, never a name) |
| `POST /api/staff/sidequest/results/rows/:id/bind` | bind | `{attempt, reason}`: the attempt must be of the row's session, `STARTED` or `RESULT_PENDING`, with no result; it goes to `UNDER_REVIEW` with `review_reason` `MANUAL_BIND`; audited with the reason |

- **Columns** (header matched ignoring case and spacing, by an alias list in code): required `External Handle`, `Unique User ID`, `Participant Name` (present, never stored or compared), `Event ID`, `Festival Day`, `Attempt Number`, `Difficulty Level`, `Accuracy`, `Time Taken`; optional `SAP ID`, `Terminal ID`, `Score`, `Typing Speed`, `Error Count`, `Result ID`. Accuracy is 0 to 100; time is in seconds (or `mm:ss`, `hh:mm:ss`; a column headed in milliseconds is read as such) and below 24 hours; the day is a day number, an ISO date or an Excel date serial.
- **Routing** (ED-15, ED-16; nothing is ever `APPROVED`): a clean row -> `SUBMITTED`; a row failing a consistency check -> `UNDER_REVIEW` with the checks as `review_reasons` (`IDENTITY_MISMATCH`, `SESSION_MISMATCH`, `DATE_MISMATCH`, `ATTEMPT_NUMBER_MISMATCH`, `TIER_MISMATCH`, `LIMIT_EXCEEDED`, `TERMINAL_MISMATCH`, `LATE_UPLOAD`, `RETROSPECTIVE`, `THRESHOLD_UNCHECKABLE:<field>`), the first as `review_reason`; a clean row below a configured tier threshold -> `REJECTED` with `THRESHOLD_NOT_MET:<field>` (it still counts against the daily limit); a malformed row -> row outcome `REJECTED_ROW` and the attempt is untouched; a handle that matches no open attempt -> `UNMATCHED` (`NO_MATCH`, or `AMBIGUOUS_HANDLE` when two open attempts share it and the attempt number does not pick one); an attempt that already has a result -> `DUPLICATE`, unchanged. Matching is by external handle (case-insensitive) within the session, never by name; a participant is never guessed.
- **Rows are independent**: one transaction per row, so a bad row never rolls back a good one, and an interrupted import resumes only the unfinished rows when the same bytes are uploaded again. The integrity limitation of FR-SQ-34 is returned with every report and shown by the portal.

## 9ab. SideQuest Mystery Quest (slice 4.8e) — LIVE-PENDING (plan `docs/phase-4/4.8d-e-4.9-CP0-PLAN.md` §2; ED-41, ED-42, ED-C27)

One quest is offered per festival day. Participant role only (`PLAY_MYSTERY_QUEST`); anonymous 401, other roles 403. Writes need the CSRF header.

| Route | Request | Response |
|---|---|---|
| `GET /api/sidequest/mystery/today` | none | `{ok, available: false}`, or `{ok, available: true, quest}`. `quest`: `ref`, `festival_day`, `title`, `description`, `level {code, label}`, `opens_local`, `closes_local`, `activity_kind`, `verification_method`, `coin_reward`, `evidence_required`, `max_photo_bytes` (PHOTO only), `completion_rules`, `target_event_ref`, `attempts_used_today`, `attempts_remaining`, `attempts[] {ref, state, activity_kind, created_at, completed_at, rewarded}`. |
| `POST /api/sidequest/mystery/answer` | JSON `{answer}` (1 to 200 characters) | 201 `{attempt_ref, state, matched, rewarded, reward_coins, reward_entry_ref, first_completion_entry_ref}`. A wrong answer is 201 with `matched: false`. |
| `POST /api/sidequest/mystery/photo` | multipart, exactly one file part `photo` (JPEG or PNG) | 201 `{attempt_ref, state, photo_ref}`. The photo is reviewed by staff before any coins. |

- `{available: false}` is identical whether no quest exists, it is unapproved, retired, outside its hours, or the caller is not eligible.
- Refusals: 409 `MYSTERY_NOT_AVAILABLE` (same cases), 409 `MYSTERY_ALREADY_SUBMITTED` (a quest pays once), `ATTEMPT_LIMIT_REACHED`, 400 (wrong kind of quest, bad field), 413 `FILE_TOO_LARGE`, 400 `FILE_TYPE_REFUSED`, 429 `RATE_LIMITED` (photo: 10 an hour), 503 when the rate-limit store is unavailable.
- Admin Portal only: `admin/sidequest/mystery*`, `staff/sidequest/mystery/verify`, `staff/sidequest/mystery/<ref>/import` (needs `Idempotency-Key`).

## 10. Emails — what users experience
- **Only the latest** setup link or code works (SD-81, LIVE-PENDING). Requesting a new signup code, reset code or setup link, setting a password, changing security state, or suspending the account makes any earlier, still-unsent or already-sent credential for that purpose stop working. Clients should tell users to use the **newest** email and not to request repeatedly.
- Codes and links are minted when the email is sent, not when requested, so an email may arrive a moment after the `200`. Two credential emails in quick succession may be delayed by up to one sweep interval (SD-86, operational).
- A reset code is sent only to the registered address of an `ACTIVE` account that is not pending setup. A code issued before an account was suspended or moved to pending setup stops working.
- A reset request is re-checked under the account lock before its code is queued, so a request that races a suspension sends nothing (OD-36 closed by committee decision C-10, 2026-12-09; LIVE-PENDING).
- An Admin can change the wording of any email (FR-CNT-15). An edit applies at **send** time, so an email queued before the edit is sent with the new text; the email log records which version was used (4.7a ET-15).

## 11. Rate limits and availability — LIVE
- Limits are Admin-configurable (7) and fixed-window; `Retry-After` is the seconds left. Scopes: login failures (per address and per account), signups (per address), signup/reset code requests (per account), reset requests (per address and per account), failed code/token checks (per address), wrong current password (per account; also on a profile email/SAP change, 6.7), profile code requests (per account, their own allowance), and a cooling-off lock after repeated wrong codes (per account and purpose; an unknown identifier is locked the same way, so a lock never reveals whether an account exists).
- Top-up initiation (slice 4.11a1a, 9m) adds one scope: initiations per participant, Admin-configurable (`topup_initiations_per_participant` over `topup_initiation_window_minutes`) and failing closed. A replay of the same `Idempotency-Key` is not counted.
- Redemption (slice 4.12a, 9g) adds three scopes, all Admin-configurable and failing closed: scans per participant, starts per participant and wrong redemption codes per stall, over one shared window.
- Result-file upload (9x, ED-43): 30 uploads per staff account per 10 minutes, a code constant, failing closed; counted before the body is read.
- If the limit store is unavailable the endpoint answers **503 `SERVER_ERROR`**; it never silently allows the request. Retry later.
- **Public content (9d, and the event feed of 9b.1) is the one exception (SD-112 (3)).** Its reads are limited per address in two scopes, JSON reads and images (Admin-configurable; IPv6 counted per /64). If the limit store is unavailable, public reads are **served without counting** rather than refused; every other scope stays as above.
- **"Per address"** means the caller's network address as seen by the platform's own trusted proxies (`TF_TRUSTED_PROXY_COUNT`, AUD-02); an `X-Forwarded-For` value sent by the client is never trusted. If your site relays API calls through its own server, every user shares that server's address and its per-address allowance (OD-04 note). Until OD-04 is decided, the API assumes browsers call it directly; a server-side relay needs an owner decision (OD-04).

## 12. Items not final (decision dependencies)
| Item | Decision | State |
|---|---|---|
| Stale credential emails; only the latest works (10) | SD-81 | Implemented; owner acceptance pending |
| Force reset refused for pending-setup accounts (8) | SD-82 | Implemented; owner acceptance pending |
| `TEMPORARY_PASSWORD_EXPIRED` under any security state (6.3) | SD-83 | Implemented; owner acceptance pending |
| Change-password matrix incl. `PASSWORD_SETUP_PENDING`, `ACCOUNT_NOT_ACTIVE`, `errors.next` (6.4) | SD-84 | Implemented; owner confirmation pending |
| Concurrent duplicate → field error; other integrity faults → 500 (6.2) | SD-87 | Implemented; owner acceptance pending |
| Admin accounts endpoints (8) and suspension/role/last-Admin behaviour | SD-70..SD-80, Task 10 | Decided at CP-0; committee-accepted (C-15, 2026-12-09); owner ratification pending |
| Campus list and free-text "Other" (6.2) | OD-14, SD-54 | OPEN (interim) |
| Cookie domain, production `SameSite`, CORS, origins (2) | OD-04 | OPEN |
| Permission revocation and open sessions: an explicit revocation ends the target's sessions; a grant or an expiry does not (2, 9a) | OD-33 | Committee decision C-1 (2026-12-09); owner ratification pending (grant and revoke fully supported by the SRS; expiry provisional) |
| Permission catalogue (`PROCTOR`, `SIDEQUEST_*`), who grants and holds, one live grant per account and permission, no self-grant, Event Coordinator limited to Volunteers (9a) | OD-34, C-2, C-4 | Committee decisions (2026-12-09); owner ratification pending. The Event Coordinator limit, the self-grant ban and the one-live-grant rule are provisional. Consequence: extending a shift means revoke then grant again, and the revoke signs the holder out |
| Grant endpoint shapes and the grants view open to SideQuest Managers and Event Coordinators for `PROCTOR` (9a) | C-6 | Committee decision; fully supported by the SRS and the CP-0 plan |
| Effective-permission rule and revocation on role change (9a) | C-3 | Committee decision, provisional (defence in depth) |
| Temporary password on a pending-setup account (8.1): allowed; it supersedes the setup link | OD-35 | Committee decision C-9, provisional interpretation (2026-12-09) |
| Reset code after suspension/reinstatement (10) | OD-36 | Closed by a code fix (C-10, 2026-12-09) |
| Pending-state allowlist omits OTP verify/resend and external resubmission (4.1): unchanged; log out first | OD-37 | **OPEN.** Owner decision required for any change (C-11); the security auditor's per-state alternative is recorded |
| Activating OTP verification leaves the account's other pending sessions alive (4.1) | OD-41 | OPEN; low; debt, not implemented |
| Profile P-1, P-4..P-6, P-8..P-10 (6.7, 6.8) | OD-38, C-13 | Committee decisions; owner ratification pending |
| Profile P-2 (who may change email/SAP; pending states edit direct fields), P-3 (`institution` and `city` not self-editable) | OD-38 | **INTERIM; owner decision required.** Each may change; P-3 narrows FR-TEAM-50 |
| Profile P-7: the audit names the changed fields, never their values (6.7) | OD-38, SD-88 | **Owner decision (2026-12-09)**, after audit finding AUD-01 |
| No notice to the old address when an email change is confirmed (6.7) | OD-42 | **OPEN**; medium; owner decides (new email template) |
| Audit read endpoint decisions P-1..P-8 (13a), incl. a date-only `to` covering the whole Kolkata day (C-16) | OD-39, C-14, C-16 | Committee decisions; owner ratification pending. The Tested status of FR-AUD-4/5 rests on committee, not owner, resolutions |
| Per-account limit on reapplication password checks (6.2): a refused resubmission with a taken email counts as a failed login for that account | OD-40 | Committee decision C-12 / C-12a (2026-12-09); C-12a provisional |
| Approved public-route list (4.2) | C-17 | Committee ruling; pins existing behaviour |
| Resend answer time not equalised (6.2) | C-19 | Known gap; no floor built; not an SRS requirement |
| Validation-bypass test (AT-SEC-02) | C-20 | Deferred |

## 13. Planned — not available yet (no shapes are promised)
The auth, Admin account, approval, configuration, permission-grant (9a), profile (6.7, 6.8) and audit-reading (13a) endpoints are built and are described above. Only the items below are not.

| Area | Status |
|---|---|
| Confirmation emails and the QR image (4.6b2), coin spending other than redemption and prediction stakes (balance and history are 9e; redemption 9g; predictions 9j), teams, results and every other SRS §15 endpoint not described above (registration checkout and own reads are 9k; top-ups are 9m) | Phase 4+ |
| `Idempotency-Key` on result import (FR-API-6); registration submission (9k), payment initiation (9i), redemption and prediction stakes (9j) and top-up initiation (9m) are live | Phase 4 |
| `CHECKOUT_BLOCKED` extra field `blocking: [{event, code, message}]` (FR-API-20a) | Phase 4 |

**Open questions for Team A integration:**
- The external-signup field names (`institution`, `city`, `id_document`) and the campus list need comparing with Team A's form.
- Whether Team A's UI can route on `state` and `security_state` as in 4.
- How the site will complete OTP verification before sign-in (OD-37).
- Whether the profile screen needs a way to **re-read** the `pending` list after a reload; today only the `PATCH` and verify responses carry it (6.7). No endpoint is promised.
- The profile rules marked INTERIM (6.7) and OD-42 may change.

**Team A critical path (SRS §15.7 items 10 and 11; FR-API-31 names items 1, 2, 3 and 10 as the launch-critical set).** Work in this order; everything below is LIVE or LIVE-PENDING except where marked:
1. `GET /api/auth/me` on load (CSRF cookie, then session state), with `credentials: "include"` and `X-CSRFToken` on every `POST` (2).
2. **Item 10, two signup paths:** `signup/nmims` (JSON) or `signup/external` (multipart with `id_document`), then `otp/verify` **before** signing in, then `login` (6.2, 6.3). Handle `PENDING_APPROVAL` for external applicants (4).
3. **Item 11, authentication:** `login`, `logout`, the password-change and the forgotten-password flow (6.3 to 6.5); the `{ok, error, field}` shape is preserved on `/api/auth/*` (3), so `src/lib/auth.js` stays a single-file change.
4. After that: the profile screen (6.7, 6.8; INTERIM). Registration, teams, payments and the other items (1, 2, 3) wait on Phase 4 endpoints that do not exist yet (this list is not a promise of their shapes).

## 13a. Audit reading (Task 13) — LIVE-PENDING (OD-39, C-14, C-16)
| Route | Who | Notes |
|---|---|---|
| `GET /api/admin/audit` | Admin | Full history, paged newest first (`created_at`, then id). Filters: `actor` (account id, `SYSTEM` or `ANONYMOUS`), `participant`, `action`, `module`, `correlation_id`, `from`, `to` |
| `GET /api/admin/audit/export` | Admin | Same filters; CSV (UTF-8 with BOM, every field quoted, oldest first). Each export is itself audited (`audit.exported`) |
| `GET /api/audit/mine` | Every role | Own actions only; `from`, `to` and paging only. No metadata or source address; no internal account ids; a target id is withheld unless its type is allowlisted (none in Phase 2) |

- **Dates.** `from` and `to` take an ISO 8601 date (an Asia/Kolkata day) or a datetime with an offset. A date-only `from` is 00:00 Kolkata of that day, inclusive. A date-only `to` means **through the end of that Kolkata day**. `from=D&to=D` is all of day D, and date chunks (`to=D`, then `from=D+1`) neither overlap nor leave a gap. A datetime `to` is an exclusive instant. In a URL a `+` in an offset must be percent-encoded as `%2B` (a bare `+` is read as a space and refused with a message that names `%2B`), or write `Z`. A `from` later than `to` is refused on `from`. Response timestamps (`created_at`) carry the Asia/Kolkata offset.
- **Strict parameters.** An unknown parameter is refused "This field is not accepted.", and any parameter sent more than once is refused "Send this parameter only once.", each `400 VALIDATION_FAILED` keyed by that parameter. `page` and `page_size` are always allowed. `/api/audit/mine` accepts only `from`, `to` and paging.
- **Row shape.** `/api/admin/audit`: `audit_id, created_at, actor {id, role, permission}, participant {id, unique_user_id} | null, event_ref, target {type, id} | null, terminal_ref, action, module, reason, previous_status, new_status, correlation_id, source_address, metadata`. `/api/audit/mine`: the same without `metadata`, `source_address`, `actor.id` or `participant.id` (the participant appears by Unique User ID); `target.id` is `null` for every target type in Phase 2.
- **CSV safety.** Cells that would start a spreadsheet formula (after leading whitespace and invisible format characters, and allowing full-width or small-form variants of `= + - @`) are prefixed with `'`.
- **Export cap.** An export over the row cap is refused (`400`; narrow `from`/`to`). Known limitation: rows sharing one timestamp cannot be split by a date range, so more same-timestamp rows than the cap cannot be exported.
- Debt, not built: the export is a plain `GET` with no rate limit; `created_at` is trusted as stored.

## 9q. Vendor settlement, reconciliation and exports (slice 4.12b1) — LIVE-PENDING (plan `docs/phase-4/4.12b1-SETTLEMENT-CP0-PLAN.md`; CADO-10)
Read-only reports over the redemption data; nothing here changes stock or coins. Every success has `ok: true`. A stall sees only its own figures (the stall comes from the session; no stall or participant parameter is accepted). Figures are all-time, in whole coins and whole units. The shift operator (FR-RDM-5, 12d) is slice 4.12b2: until then the stall account alone is recorded.

| Route | Capability | Notes |
|---|---|---|
| `GET /api/vendor/settlement` | `OPERATE_STALL` | `{settlement {stall {ref, stall_name}, redemptions_completed, coins_redeemed, coins_reversed, items_dispensed {total, by_category [{category, units}], by_item [{item {ref, name}, units}]}, stock [{item, scope, stock_remaining, reserved, low_stock, out_of_stock}]}}`. No participant value. A suspended stall may still read it |
| `GET /api/admin/redemption/settlement` | `MANAGE_INVENTORY` (Admin, Coin Manager) | `{results [{stall {ref, stall_name, state}, …the same figures}], totals}` |
| `GET /api/admin/redemption/reconciliation?divergent=&vendor=` | `MANAGE_INVENTORY` | `{results [{stall, item, redemptions_completed, coins_redeemed, coins_debited, coins_reversed, coins_net, units_dispensed, expected_coins, difference_coins, written_off_units, corrected_down_units, corrected_up_units, flags, divergent, adjusted}], summary {stalls, rows, divergent_rows, adjusted_rows, unattributed_debits}}`. `stall` is null for adjustments of a shared pool. `flags`: `COINS_WITHOUT_STOCK`, `STOCK_WITHOUT_COINS`, `AMOUNT_MISMATCH` (each makes the row `divergent`; tolerance zero) and `STOCK_ADJUSTED` (listed and flagged, not divergent). `divergent` is `true` or `false`, `vendor` a `VN-` reference; anything else is 400 `errors.<name>`. The summary counts all rows whatever the filters say |
| `GET /api/admin/redemption/export/settlement`, `GET /api/admin/redemption/export/inventory` | `MANAGE_VENDORS` (Admin only) | A CSV attachment (`text/csv; charset=utf-8`, UTF-8 with a byte-order mark, every field quoted, spreadsheet formulas neutralised), `Cache-Control: no-store`, `nosniff`. Each download is audited (`redemption.settlement_exported`, `redemption.inventory_exported`). A failure is the JSON envelope |

Anonymous 401; any other role 403 before any lookup.

### 9q.1. Stall operator assignments and redemptions history (slice 4.12b2) — LIVE-PENDING (plan `docs/phase-4/SMALL-SLICES-4.6b2-4.7b2-4.11a2-4.12b2-CP0-PLAN.md` §D; ED-C16, O-1..O-9)
| Route | Who / Capability | Notes |
|---|---|---|
| `GET`, `POST /api/admin/vendors/<ref>/operators` | `MANAGE_VENDORS` (Admin only) | Lists live & ended `SO-` assignments newest first (`ended_at` null when live); `POST {account_id, reason}` assigns a non-deleted `VOLUNTEER` (max one live stall per Volunteer; audited `redemption.operator_assigned`). |
| `POST /api/admin/vendors/<ref>/operators/<op>/end` | `MANAGE_VENDORS` (Admin only) | `{reason}`; ends live assignment immediately (replay `200 replayed: true`; audited `redemption.operator_ended` with `cause: "admin"`). |
| `GET /api/vendor/redemptions?state=&method=&page=` | `OPERATE_STALL` (Vendor) or `OPERATE_ASSIGNED_STALL` (assigned Volunteer) | Participant name & item only (`AT-RDM-11`, `FR-RDM-17`; no email, phone, SAP ID, UID or balance). Vendor sees full stall history + `operator.name`; assigned Volunteer sees ONLY own `CONFIRMED` rows since current `assigned_at` (`state` other than `CONFIRMED` -> `400 NOT_ACCEPTED`, `operator` omitted). |
| `GET /api/vendor/stall`, `/vendor/holds`, `/vendor/inventory`, `POST /vendor/redemptions/lookup`, `/vendor/redemptions/confirm` | Vendor or assigned Volunteer | Volunteer sees stall without `qr_rotated_at`; confirmations record `confirmed_by = vendor.account` and `operator_account = caller`. `GET /api/vendor/stall/qr.svg` & `GET /api/vendor/settlement` remain Vendor-only (`403` for Volunteers). |

## 9z. SideQuest flags, review and rewards (slice 4.8c) — LIVE-PENDING (plan `docs/phase-4/4.8a-c-SIDEQUEST-CP0-PLAN.md` §C)
| Route | Who / Capability | Notes |
|---|---|---|
| `POST /api/staff/sidequest/attempts/{ref}/flag` | `FLAG_ATTEMPT` (Proctor within session window, EC via `PROCTOR`/`SIDEQUEST_REVIEW`/event assignment, Admin) | JSON or multipart (`evidence` up to 3 files, JPG/PNG/PDF, `<= evidence_max_bytes`); `{observation, reason, recommended_outcome?}`. Undecided attempts move to `FLAGGED`; decided attempts keep state and raise a post-decided `ProctorFlag`. EC `SIDEQUEST_MANAGE` only -> `403`. |
| `POST /api/staff/sidequest/attempts/{ref}/notes` | `FLAG_ATTEMPT` | JSON or multipart (`evidence` up to 3 files); `{kind, text}`. Appends `AttemptNote` (`NOTE`, `EVIDENCE`, `REASON_CODE`, `TERMINAL_INFO`, `OBSERVED_BEHAVIOUR`). |
| `GET /api/staff/sidequest/attempts/{ref}` | `VIEW_ATTEMPTS` | Attempt detail (`{attempt}` + `ETag`). Full depth (`participant` ref/SAP/name, reviewer) for `SIDEQUEST_REVIEW` / `VIEW_EVIDENCE` (Admin, SQM, `SIDEQUEST_REVIEW` EC); limited depth (no PII, own notes only) for Proctor / assigned EC. |
| `GET /api/staff/sidequest/review` | `REVIEW_ATTEMPTS` | Queue of undecided/flagged attempts (`state`, `review_reason`, `day`, `session`, `flagged`), excluding participant names. |
| `POST /api/staff/sidequest/attempts/{ref}/review` | `REVIEW_ATTEMPTS` | Optimistic lock (`version` or `If-Match` -> `409 VERSION_CONFLICT`). `decision`: `APPROVE` \| `REJECT` \| `DISQUALIFY` \| `ESCALATE`, `{reason_code, notes}`. `APPROVE` posts linked `QUEST_REWARD` (`quest_attempt`) and one-time `quest_first` bonus sharing one `correlation_id` (if threshold passes, else turns into `REJECTED`); `REJECT`/`DISQUALIFY` require reason_code or notes. |
| `POST /api/staff/sidequest/review/bulk-approve` | `REVIEW_ATTEMPTS` | `{attempts: [ref...], notes?}` (`<= 50`), one transaction per attempt; skips flagged/non-SUBMITTED attempts cleanly. |
| `POST /api/staff/sidequest/attempts/{ref}/force-settle` | `FORCE_SETTLE_FLAGS` (Admin only) | `{outcome: "APPROVE" \| "DENY", reason}` on `FLAGGED` attempts, closing open flags (`FORCE_SETTLED`). |
| `GET /api/staff/sidequest/flags/unresolved`, `GET /api/staff/sidequest/flags/decided` | `REVIEW_ATTEMPTS` | Unresolved flags across undecided attempts (`?day=`) and open flags on decided attempts backing `sidequest.unresolved_flags`. |
| `POST /api/staff/sidequest/flags/{ref}/resolve` | `REVIEW_ATTEMPTS` | `{resolution: "DISMISS" \| "DISQUALIFY", reason}` on post-decided `ProctorFlag`. `DISQUALIFY` on `REWARDED` leaves original ledger entries intact and opens one `ReversalDue` row per entry. |
| `GET /api/staff/sidequest/reversals-due`, `POST /api/staff/sidequest/reversals-due/{ref}/file` | `ADJUST_COINS` (Admin, CM) | Lists open (or `?all=true`) `ReversalDue` items; files 4.4b `ReversalRequest` (`202 PENDING_APPROVAL` for CM, `201 APPLIED` for Admin; requires `reason`). |
| `POST /api/staff/sidequest/reversals-due/{ref}/waive` | `FORCE_SETTLE_FLAGS` (Admin only) | `{reason}`; waives open `ReversalDue` without ledger mutation. |
| `GET /api/staff/sidequest/evidence/{ref}` | `VIEW_EVIDENCE` (Admin, SQM, `SIDEQUEST_REVIEW` EC) | Streams stored evidence with `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'; sandbox`, `Cache-Control: private, no-store`, audited via `sidequest.evidence_viewed`. |

Anonymous 401; disallowed roles 403 before payload lookup.

## 9aa. SideQuest leaderboards and day settlement (slice 4.8d) — LIVE-PENDING (plan `docs/phase-4/4.8d-e-4.9-CP0-PLAN.md` §1)
| Route | Who / Capability | Notes |
|---|---|---|
| `GET /api/sidequest/leaderboard` | `VIEW_SIDEQUEST_LEADERBOARD` (Participant) | `?day=&activity_id=&tier_id=`. Live APPROVED/REWARDED boards or settled `BoardStanding` rows; `display_name` respects `leaderboard_name_display` (`NONE` / `FIRST_NAME_INITIAL`), never exposes SAP ID, UUID, email, or terminal. |
| `GET /api/staff/sidequest/leaderboards` | `VIEW_SIDEQUEST_BOARDS` (Admin, SQM, granted EC `SIDEQUEST_MANAGE` or `SIDEQUEST_REVIEW`) | Includes `provisional_entries` (ranking `APPROVED`, `REWARDED`, and `SUBMITTED`) on unsettled days and `late_results` on settled days. |
| `GET /api/admin/sidequest/leaderboards/config` | `SETTLE_SIDEQUEST_DAY` (Admin, SQM) | Configured boards + unconfigured active tiers (default no-prize rules). |
| `PUT /api/admin/sidequest/leaderboards/config/save` | `CONFIGURE_LEADERBOARD_REWARDS` (Admin only) | `{activity_id, scope, tier_id?, prizes_enabled, rewards, tie_breaker, tie_payout, min_participation, settlement_local_time?, reason, version?, day?}`; optimistic `version` -> `409 STALE_VERSION`; refused `409 DAY_SETTLED` if day already settled. |
| `GET /api/staff/sidequest/days/{day}/settlement` | `SETTLE_SIDEQUEST_DAY` (Admin, SQM) | Dry run: blockers (`unresolved_flags`, `flagged_attempts`, `unreviewed_submitted`, `recent_incomplete`), non-blocking `held` / `excluded_incomplete`, board summaries, and projected `totals.payout_coins`. |
| `POST /api/staff/sidequest/days/{day}/settle` | `SETTLE_SIDEQUEST_DAY` (Admin, SQM) | `{confirm_total, reason?}`. Refused `409` on blockers or stale `confirm_total` (`SETTLEMENT_PREVIEW_STALE`). Atomically writes `DaySettlement`, `BoardStanding`, and `LEADERBOARD_REWARD` (`leaderboard_rank`) entries; replay is idempotent (`200`, `replayed: true`). |
| `GET /api/staff/sidequest/days/{day}/amendments` | `SETTLE_SIDEQUEST_DAY` (Admin, SQM) | Derived read-time amendments (`DISQUALIFIED_AFTER_SETTLEMENT`, `REWARD_REVERSED`, `LATE_FLAG_APPROVED`, `LATE_RESULT`) without mutating published standings. |

Anonymous 401; disallowed roles 403 before payload lookup.

## 9ac. Challenge pools (slice 4.9a) — LIVE-PENDING (plan `docs/phase-4/4.8d-e-4.9-CP0-PLAN.md` §3; SRS §8.2 to §8.4)

Staff only, under `/api/admin/sidequest/pools`. A pool is addressed as `CP-XXXXXXXX`, a challenge as `CD-XXXXXXXX`.

| Route | Who |
|---|---|
| `GET`, `POST /pools`; `GET`, `PATCH /pools/{ref}` | Admin, SideQuest Manager, Coin Manager |
| `POST /pools/{ref}/definitions`, `PATCH .../definitions/{ref}`, `POST .../apply-fee`, `POST .../submit` | the same |
| `POST /pools/{ref}/approve`, `.../reject` (`reason` required) | Admin |
| `POST /pools/{ref}/activate`, `.../retire` | Admin, SideQuest Manager |

- Every write to an existing pool sends `version`, the pool's version as last read; a different stored version is 409 `STALE_VERSION`. Every change to the pool's name, day or challenges raises it (submit, approve, reject, activate and retire do not). An edit that changes nothing is 400 and leaves the pool as it was.
- A change to an `APPROVED` or `ACTIVE` pool returns it to `PENDING_APPROVAL` (FR-CHL-7b; applied to every term, not only the fee).
- `is_free: true` stores a fee of 0; `is_free: false` needs a fee of at least 1 whole coin. Leaving `is_free` unset is allowed in a draft and blocks approval (400, `errors["definitions.{ref}"]` names the challenge).
- One `ACTIVE` pool per festival day (409 `ALREADY_ACTIVE`).
- `GET /pools/{ref}` returns every challenge, `problems` (what blocks approval), `last_approved` (the snapshot of the last approval) and `changes` (what differs from it, in words). Each challenge carries `described`, every participant-facing term as `[label, text]`.

The participant routes are section 9af.

## 9ad. Analytics completion (slice 4.14a2) — LIVE-PENDING (plan `docs/phase-4/4.14-ANALYTICS-CLOSEOUT-CP0-PLAN.md` section 4.14a; FR-ANL-2, 5 to 7, 9, 10; FR-AUD-6; FR-SEC-2). Admin Portal only
Same rules as 9w (`VIEW_ANALYTICS`, Admin only, GET, `no-store`, `computed_at`).

- **Dashboard groups** `teams`, `attendance`, `sidequest`. The `challenges` group followed in 4.14c (9w).
- **Funnel:** each event adds `teams` (null for a solo event): `{paid, confirmed, waiting, voided, reasons: {invitations_outstanding, accounts_not_activated, below_minimum, other}, unconfirmed: [{team, status: WAITING|VOIDED, reasons[]}]}`. `unconfirmed` holds at most 200 rows, by team ref only; a team may carry several reasons. Both statuses include a team that had confirmed and fell back (ED-C19 (c)); a voided team's reason comes from its roster-lock void only.
- **Circulation:** `rounding_surplus` is `{available: true, coins, teams}`: what teams hold above their event's configured reward. Expected 0 under ED-C26.
- **`GET /api/admin/analytics/oversight?from&to`:** `{window, minimum_volume: 20, medians: {flag_rate, approval_rate}, results: [{actor: {id, name, role}, started, handled, decided, approved, flagged, flag_rate, approval_rate, outlier[]}]}`. Each row also has `proctored`, `lab_flagged` (lab attempts only) and `verified`. The dashboard's `sidequest.approved_share` (of all attempts) is not this approval rate. Staff only; flag rate = lab_flagged / proctored, approval rate = approved / decided, in percent, null on a zero denominator. At most 200 rows, outliers first.
- **Indicators** add `terminal_mismatch` (default and lowest threshold 1), `lookup_keys` (distinct key types in a day; default 2) and `proctor_outliers` (`threshold` = minimum attempts per rate, default 20; `count` stays attempts handled; rows add `actor`, `flag_rate`, `approval_rate`, `deviates`, and `unique_user_id` is null). `period` may be `period` (the whole window).

## 9ae. Close-out checks E-1, S-1, V-1, X-1 and the new exports (slice 4.14b2) — LIVE-PENDING (plan `docs/phase-4/4.14b2-PLAN.md`; FR-ANL-18, 20, 21, 22; ED-35). Adds to section 9u; Admin Portal only

| Route | Body or query | Success |
|---|---|---|
| `GET /api/admin/reconciliation/vendors?after=` | `after` the last `subject_key` | `{results, next, counts}`: the divergent (stall, item) rows and the unattributed debits (100 per page, key order), each with `subject_key`, `class`, `stall`, `item`, `entry`, `flags`, `coins_net`, `expected_coins`, `difference_coins`, `units_dispensed` and `acknowledgement`. `MANAGE_RECONCILIATION`; refs and figures only |
| `GET /api/admin/exports/attendance?event=` | `event` (`EV-` ref) required | One event's check-ins: registration ref, Unique User ID, name, checked-in at, method |
| `GET /api/admin/exports/attempts?from=&to=&activity=` | `from`, `to` required (31 days at most); `activity` an activity id | Attempt ref, Unique User ID, activity, tier, state, reviewer Unique User ID, flag count, created at. No answer, photograph, handle, evidence or note |
| `GET /api/admin/exports/challenges?from=&to=` | assignment dates, at most 31 days (4.14c) | Challenge assignments: refs, Unique User ID, challenge, day, state, fee charged, reward paid, times |
| `GET /api/admin/exports/closeout_report?seq=` | `seq` of a `CLOSED` event (400 otherwise; a reopened close stays exportable) | The stored report as `Section, Item, Field, Value`; refs, codes and counts only |

- **Vendor subject keys** (this amends RC-3): `VENDOR:<VN-ref>:<IT-ref>:<fp>` and `VENDOR:UNATTRIBUTED:<TX-ref>`, accepted by the acknowledgement route of 9u. `fp` covers the row's figures and flags, so **any** later movement on the same stall and item gives a new key that needs a new note.
- **Checks.** E-1: every event `SETTLED`, or cancelled with its cascade finished, or archived with no registration. S-1: no unresolved proctor flag. V-1: every row above is explained. X-1: no expiry set, or the time has passed, the global sweep for it is `DONE` and no expiry run is `RUNNING`. L-4 now also fails for a SideQuest reversal that is neither filed nor waived. I-1 now also runs the attendance, sidequest and results verifiers.
- **Report.** It gains a `vendors` section (counts); the vendor keys appear in `outstanding` and in the drift.
- **Rejected SideQuest reversals (4.14c, owner decision 13 of 17 December 2026).** `POST /api/staff/sidequest/reversals-due/{ref}/waive` (Admin, `reason` required) also accepts a row whose filed reversal request ended `REJECTED` (row status `REJECTED`, listed by default); 403 for that request's requester, 409 when it is not rejected, already waived, already reversed or another reversal is waiting. Until waived or reversed the row blocks close-out (I-1). The close-out report lists the waivers in `reversal_waivers` (refs, coins, time).
- **Still to come:** the `challenges` export (slice 4.9).

## 9ah. Personal-data export and purge (slice 4.15b) — LIVE-PENDING (plan `docs/phase-4/4.15b-PLAN-REFRESH.md`)

Every route is Admin only (`PURGE_PERSONAL_DATA`, never grantable), answers `Cache-Control: no-store`, and CSRF applies to every POST. The purge is **off by default** (`TF_PRIVACY_PURGE_ENABLED`): with it off the dry run, the reads, cancel, halt and close work, and nothing can be exported, downloaded, started or purged. No export or purge happens without both statements. A statement counts for one run: create needs statements naming no run, given since the last run was created; download, start, the end of the wait, resume and every batch need statements naming that run. The latest statement or withdrawal of a kind wins. A refusal's plan name is `detail_code`; a gate refusal also lists every failing code in `gates`.

| Route | Body and answer |
|---|---|
| `POST /api/admin/privacy/purge/preview` | `{}` -> `{enabled, gates [{id, code, ok, message}], population, records, files, held [{item, columns, count}], blockers [{kind, count, participants}], due_on}`. Counts and Unique User IDs only |
| `GET /api/admin/privacy/attestations` | `{attestations, purge_enabled, held}` |
| `POST /api/admin/privacy/attestations` | `{reason, kind?, approval_reference?, run_ref?, revokes?}` -> 201. `kind`: `SD92_NO_INSTITUTIONAL_HOLD` (default), `INSTITUTIONAL_PURGE_APPROVAL` (reference required) or `REVOCATION` (`revokes` names one of the other two). `run_ref` must be an active run. Append-only |
| `GET /api/admin/privacy/purge-runs` | Paged, 50 per page |
| `POST /api/admin/privacy/purge-runs` | `{reason}` with `Idempotency-Key` -> 201 `{run, replayed}`, state `EXPORTED` |
| `GET /api/admin/privacy/purge-runs/{ref}` | `{run}`; `ref` is `PG-` and 8 characters |
| `POST …/{ref}/export` | `{}` -> CSV attachment `personal-data-export-{ref}.csv` (UTF-8 with BOM, formulas neutralised). Audited before the first byte. 410 `EXPORT_EXPIRED` after 30 days or deletion |
| `POST …/{ref}/start` | `{confirmation: "PURGE {ref}", expected_participants, password}` -> 202, `COOLING_OFF` for 24 hours. 400 `CONFIRMATION_MISMATCH`, 403 `PASSWORD_INVALID` (rate limited), 409 `STALE_COUNT` (`current`), `NO_EXPORT`, `EXPORT_STALE`, `BLOCKERS` |
| `POST …/{ref}/cancel` | `{reason}`; `EXPORTED` or `COOLING_OFF`. Deletes the export |
| `POST …/{ref}/halt` | `{reason}`; `COOLING_OFF` or `PURGING`; either Admin |
| `POST …/{ref}/resume` | `{reason, password}`; `HALTED`; only an Admin other than the starter (`RESUME_NEEDS_OTHER_ADMIN`). 403 `PASSWORD_INVALID` (same limit as start), 409 `NO_EXPORT` |
| `POST …/{ref}/close` | `{reason}`; `HALTED` -> `CLOSED_INCOMPLETE` |

A run halts `NO_EXPORT` when its export is deleted, expired or altered while people remain, and `BATCH_ERRORS` after five failed batches in a row. A record that differs from its row in the export is not purged (`CHANGED_SINCE_EXPORT`).

A request that writes to a purged account is refused 409 `ACCOUNT_PURGED` (a notice email to a purged person is recorded unsent instead, so the business operation succeeds); a purged account's session ends with 401; a deleted result-evidence file answers 410 (`FILE_PURGED`) and a deleted challenge-evidence file 404. The blocker `OPEN_CHALLENGE` counts a participant with an accepted challenge that has no outcome, or a completed one whose reward can still be posted; an offer not accepted does not count. State routes are idempotent on their target state.

## 14. Change policy
- **Paths and the envelope are fixed by the SRS.** Changes are additive: new fields, new endpoints, new codes.
- **A breaking change needs an SRS change** and is announced to Team A first. Anything marked LIVE-PENDING or OPEN above may change before it is final; the owner decides when this draft is shared.

## 9af. Participant challenges (slice 4.9b) — LIVE-PENDING (SRS §15.4.3, §8.5, §8.6; plan §3)
For a signed-in participant (any other role is 403 `FORBIDDEN`). Only the caller's own challenges exist here.

| Route | Meaning |
|---|---|
| `GET /api/challenges/current` | `{"challenges": [...]}`: today's festival day, plus any still open from an earlier day, oldest first. Empty before one is assigned. |
| `POST /api/challenges/{challenge_id}/accept` | Body `{}`. Debits the acceptance fee, if any, and returns `{"challenge": {...}}`. |
| `POST /api/challenges/{challenge_id}/reject` | Body `{}`. Gives the challenge up, before or after accepting. Final. |

One challenge: `challenge_id` (`CA-...`), `festival_day`, `state`, `name`, `description`, `failure_conditions`, `requires_registration`, `requires_payment`, `requires_evidence`, `required_event` (`{slug, title}` or null), `verification_method`, `is_free`, `acceptance_fee`, `reward_coins`, `assigned_at`, `acceptance_deadline`, `completion_deadline`, `accepted_at` (IST with offset), `rejected_after_accept`, `past_deadline`, `can_accept`, `can_reject`, `unmet` (codes `REGISTRATION`, `PAYMENT`, `EVIDENCE`, `VERIFICATION`). The values are the terms frozen at assignment.

- States: `ASSIGNED`, `PAYMENT_PENDING`, `COMPLETION_PENDING`, `UNDER_REVIEW`, `COMPLETED`, `REWARDED`, `REJECTED`, `EXPIRED`, `FAILED`. Slice 4.9b produces `ASSIGNED`, `PAYMENT_PENDING`, `COMPLETION_PENDING`, `REJECTED`, `EXPIRED` and `FAILED`; the others come with 4.9c.
- A challenge is assigned after a person approves the participant's first SideQuest attempt of the day; it may appear a little after the approval. Read `current` again, do not assume.
- The fee is never refunded: not on rejection after accepting, and not on failure.
- `past_deadline: true` can show before the state changes to `EXPIRED` or `FAILED`; use `can_accept` and `can_reject` to offer actions.
- Refusals: 404 `NOT_FOUND` (unknown or not the caller's); 409 `CHALLENGE_DEADLINE_PASSED`; 409 `CHALLENGE_ALREADY_RESOLVED`; on accept, 409 `VALIDATION_FAILED` with `reason` `NO_LONGER_COMPLETABLE` (the required event can no longer be joined, or the participant's registration is one whose payment could never count; no fee is taken); 409 `INSUFFICIENT_COINS` (and the other wallet refusals of a debit); 403 `ACCOUNT_NOT_ACTIVE`; 400 for any body field.
- Evidence submission and the states `UNDER_REVIEW`, `COMPLETED` and `REWARDED`: section 9ag.

## 9ag. Challenge evidence, review and monitor (slice 4.9c) — LIVE-PENDING (SRS §15.4.3, §15.4a, §8.6)

**Participant.** `POST /api/challenges/{challenge_id}/evidence`, `multipart/form-data`, 1 to 3 file parts named `evidence` and no other field, `X-CSRFToken` header. JPEG or PNG only; each at most the configured evidence limit (5 MiB at most), 10 MiB together after metadata is removed. 201 `{"challenge": {...}}` in state `UNDER_REVIEW`. One submission per challenge.

Refusals: 400 (no file, more than 3, another field, not a JPEG or PNG); 413 `FILE_TOO_LARGE`; 404 (unknown or not the caller's); 409 `CHALLENGE_DEADLINE_PASSED`; 409 `CHALLENGE_ALREADY_RESOLVED` (already sent or closed); 409 `VALIDATION_FAILED` with `reason` `NO_EVIDENCE_NEEDED` or `CONDITIONS_UNMET` (pay first); 403 `ACCOUNT_NOT_ACTIVE`; 429 and 503 from the upload limit.

A registration or payment condition needs no request: the challenge updates a little after the registration is confirmed. Read `current` again.

**Staff** (Admin Portal only).

| Route | Who | Meaning |
|---|---|---|
| `GET /api/staff/challenges/assignments` | Admin, SideQuest Manager, Coin Manager; Event Coordinator within a `SIDEQUEST_REVIEW` grant | Paged. Filters `state`, `day`, `participant` (Unique User ID), `blocked=true`, `deferred=true` (held over 30 minutes). `counts.states`, and `counts.skipped` for the first three roles. `state=UNDER_REVIEW` is the review queue, oldest first. |
| `GET /api/staff/challenges/assignments/{ref}` | as above | One assignment. `evidence` and the reviewer's reason only for a reviewer. |
| `POST /api/staff/challenges/assignments/{ref}/verify` | Admin, SideQuest Manager, Event Coordinator within a grant | `{"decision": "COMPLETE" or "FAIL", "reason": "..."}`. 409 `reason` `CONDITIONS_UNMET` or `AUTOMATIC`; 409 `CHALLENGE_DEADLINE_PASSED` or `CHALLENGE_ALREADY_RESOLVED`. 404 outside a coordinator's grants (also on the evidence route). An evidence challenge can be failed only from `UNDER_REVIEW`. |
| `GET /api/staff/challenges/assignments/{ref}/evidence/{file_ref}` | as verify | The image as an attachment. Every view is audited. |

## 9ai. Scoped staff dashboard and the Coordinator's export (slice 4.14d) — LIVE-PENDING (FR-ANL-1, FR-ANL-23; ED-35, ED-C16). Admin Portal only

| Route | Who | Meaning |
|---|---|---|
| `GET /api/admin/staff-dashboard` | Coin Manager, SideQuest Manager, Event Coordinator, Vendor | `{role, computed_at, figures[], events[]}`. The scope is the account's own; there is no parameter. `figures` has the shape of 9w. `events` (Coordinator only, else empty): `{ref, title, state, registered, confirmed, checked_in}` of assigned events. A Vendor with no stall: empty `figures`. |
| `POST /api/admin/event-exports/{ref}` | Event Coordinator of that event | Empty body. 201 `{export: {token, expires_in, row_count}}`. 403 not assigned, 404 unknown event, 400 `TOO_MANY_ROWS`. |
| `POST /api/admin/event-exports/{ref}/download` | the same account | `{token}`. CSV: `Unique User ID, Name, Registration state, Checked in`. The assignment is checked again; 403 if it has ended, 400 `token` if expired (600 s), already used (one token, one download), altered, or another account's or event's; 503 if the token store is unavailable. A malformed `{ref}` is 404 on both routes. |

Every other role, the Admin included, gets 403 on all three. All are `no-store`, limited per account, and the export steps are audited (`events.roster_export_created`, `events.roster_exported`).
