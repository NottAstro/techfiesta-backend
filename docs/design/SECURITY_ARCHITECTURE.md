# Security Architecture — Design for Phase 2

**Status (updated 2026-12-09, Phase 2 Task 14):** a Phase 1 design document, kept as the design record. Sections marked **IMPLEMENTED** describe code that exists on the working branch `phase-2/identity-security` (uncommitted at the time of writing), each with a pointer to the tests that prove it (paths are under `backend/`). Where the implementation departs from the original design text, a status note at the top of the section says so and the implementation prevails. **DESIGN** marks only what is not built. Acceptance of the Phase 2 tasks is by the engineering committee; owner ratification of the committee decisions (C-1 to C-21, `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3) is still pending where stated.

**Labels:**
- `TB-xx` marks an engineering recommendation that is **not approved** unless stated (approved so far: TB-37, TB-50, TB-57).
- `OD-xx` marks an open owner decision.

SRS references are to `docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md` v1.4.

## 1. What has to be protected, and by what

| Threat | SRS requirement | Control | Status |
|---|---|---|---|
| The application role alters or deletes ledger and audit history | FR-DATA-6, FR-DATA-16, FR-LDG-12, FR-AUD-3, FR-RBAC-13 | Owner and runtime DB roles; REVOKE on append-only tables (§2) | **IMPLEMENTED** (role model, and the audit table's REVOKE plus row and truncate triggers; the ledger tables arrive in Phase 4.4) |
| A stolen or old session keeps working after logout, password change or forced reset | NFR-SEC-2, NFR-SEC-2a, FR-RBAC-14l, FR-RBAC-14t, AT-ACC-52/54 | Server-side, account-linked sessions with destructive invalidation (§4) | **IMPLEMENTED** (`tests/security/test_session_trigger_walk.py`, `tests/accounts/test_session_store.py`, `test_session_lifecycle.py`) |
| An account that must set or change its password reaches other endpoints | FR-RBAC-14n–14t, FR-DATA-28, AT-ACC-46–53 | One deny-by-default middleware; six-route restricted-session allowlist (I-4) and eight-route pending-state allowlist (§5) | **IMPLEMENTED** (`tests/security/test_security_gate.py`) |
| A credential Admin issues persists in chat, logs or the database | FR-RBAC-14a–14h, FR-RBAC-14m, FR-DATA-25, FR-DATA-29 | Setup links; hashed tokens and OTPs; temporary password shown once; log redaction (§6) | **IMPLEMENTED** (`tests/accounts/test_credentials.py`, `test_credential_audit_trail.py`, `tests/core/test_logging_redaction.py`) |
| Account enumeration through reset or lookup | FR-TEAM-15i, NFR-SEC-10 | Identical responses; rate limits | **IMPLEMENTED**, with one recorded gap (resend timing, C-19) (`tests/security/test_enumeration.py`, `tests/accounts/test_otp_enumeration.py`, `test_throttles.py`) |
| Cross-site request forgery | NFR-SEC-7, AT-SEC-05 | Django CSRF middleware, plus `CsrfEnforcingSessionAuthentication` enforcing CSRF on every unsafe API request, anonymous ones included (§4) | **IMPLEMENTED** (`tests/security/test_api_authentication.py`, including the real-route CSRF walk, AT-SEC-05) |
| Plaintext transport | NFR-SEC-5, AT-SEC-01 | Rejection middleware first in production | **IMPLEMENTED** (`tests/core/test_api_contract.py`, `test_settings.py`) |
| Secrets in logs or source | NFR-SEC-4 | Environment-only secrets; redaction filter on every log handler | **IMPLEMENTED** (`tests/core/test_logging_redaction.py`; the sweep of every suite's output for credentials, AT-SEC-08, is Task 14 item 4 and not yet done) |
| A revoked, expired or ineligible permission keeps working, or one account grants itself more than it may | FR-RBAC-3a, FR-RBAC-8, FR-RBAC-9, FR-RBAC-16, NFR-SEC-2 | One per-request effective-permission selector, grant and revoke services with fixed lock order, revocation ends the holder's sessions (§4.4) | **IMPLEMENTED** (`tests/access/`, `tests_committed/test_grant_concurrency.py`); committee decisions C-1 to C-8, owner ratification pending |
| An action leaves no trace | FR-AUD-1, FR-AUD-2 | Audit log written inside the business transaction (§3) | **IMPLEMENTED** (`tests/audit/`) |
| Personal data is kept for ever in the immutable audit log | NFR-PRIV-3, FR-AUD-3 | Audit metadata holds ids and field names, never a personal value (OD-38 P-7, SD-88); staff-written `reason` text is not filtered (§3.2) | **IMPLEMENTED 2026-12-09; backend tests written, not yet run at first; since executed and passing (2026-12-09, Option B: acceptance package §17, re-confirmed §18)** (`tests/accounts/test_profile_audit_privacy.py`). The NFR-PRIV-3 export and purge are not designed |
| Parallel requests get more guesses than an attempt limit allows | FR-RBAC-15, NFR-SEC-8, NFR-SEC-9 | Atomic reservation: count first, refuse over the limit, give the unit back unless the attempt is a counted failure (audit finding AUD-04) | **IMPLEMENTED 2026-12-09; backend tests written, not yet run at first; since executed and passing (2026-12-09, Option B: acceptance package §17, re-confirmed §18)** (`tests/accounts/test_limiter_reservation.py`). Lockouts lived only in the cache (AUD-33); since 2026-12-09 the durable lock on the OTP row survives a cache loss (SD-98, TD-07, migration `accounts/0004`) |
| Per-address limits are spoofed through `X-Forwarded-For`, or merge every client into one bucket behind a proxy | FR-RBAC-15, NFR-SEC-8, FR-AUD-2 (source address) | One client-address function: the Nth `X-Forwarded-For` entry from the right for `TF_TRUSTED_PROXY_COUNT` = N (required in production), otherwise `REMOTE_ADDR` (AUD-02, SD-89) | **IMPLEMENTED 2026-12-09; backend tests written, not yet run at first; since executed and passing (2026-12-09, Option B: acceptance package §17, re-confirmed §18)** (`tests/core/test_client_address.py`). The right N depends on OD-22 |
| A production process runs with the development settings | NFR-SEC-4, FR-CNT-12, FR-CNT-14 (worker: console email marks mail sent and prints codes); NFR-SEC-5 (web: the HTTPS rejection is production-only) | No settings default for the WSGI, ASGI, Celery worker or beat processes: importing `config` without `DJANGO_SETTINGS_MODULE` fails at startup (AUD-03, SD-89) | **IMPLEMENTED 2026-12-09; backend tests written, not yet run at first; since executed and passing (2026-12-09, Option B: acceptance package §17, re-confirmed §18)** (`tests/core/test_celery_settings_guard.py`). `manage.py` still defaults to the development settings (runbook item) |

## 2. Database roles and privileges — IMPLEMENTED (TB-50, approved)

| Role | Owns | Can | Cannot |
|---|---|---|---|
| `techfiesta_owner` | The database, schema `public`, every table | Run migrations; `CREATEDB` locally only, to build the test database | — (never used by the running application) |
| `techfiesta_app` (runtime) | Nothing | SELECT/INSERT/UPDATE/DELETE on ordinary tables; USAGE/SELECT on sequences | CREATE in the schema; ALTER/DROP/TRUNCATE any table; grant itself anything; UPDATE/DELETE/TRUNCATE append-only tables |

**Mechanism**
- **`core.0001_runtime_role_privileges`** sets the default privileges. It runs first, so every later table is granted automatically.
- **`reconcile_privileges()`** runs on `post_migrate`. It re-grants on every table, which covers tables created before `core.0001` (for example `django_migrations`), then revokes `UPDATE, DELETE, TRUNCATE` on the tables in `APPEND_ONLY_TABLES`.
  - Django emits `post_migrate` only for apps with a models module, so `apps/core/models.py` must exist. This was found and fixed during Phase 1.
- **`check_db_privileges`** verifies the whole model. Deploy check `core.E001` refuses running the application as the owner role.
- **Tests prove all of this as the real runtime role** (`SET LOCAL ROLE`), returning SQLSTATE 42501 for every forbidden statement (`backend/tests/core/test_db_privileges.py`).

**Append-only tables (Phase 2 audit, Phase 4.4 ledger)**
- Each owning app calls `register_append_only("<table>")` in its `AppConfig.ready()`. The next `migrate` reconciles, and AT-RBAC-14/15 become testable.
- **Required by the SRS:** privilege revocation, which already holds for any registered table.
- **TB-49 (approved with a condition, 2026-12-06): built for the audit table only.** `audit.0002_append_only_trigger` adds a row trigger that refuses UPDATE and DELETE and a truncate trigger, for every role including the owner (`tests/audit/test_audit_append_only.py`). Corrections are new `audit.correction` rows (`record_correction`). The REVOKE remains the SRS-required control.
- **Proof for the audit table:** `tests/audit/test_audit_append_only.py` (AT-RBAC-15 as the runtime role), `test_audit_migration_privileges.py`.

**Production (Phase 7):** both roles are created by hand on the managed database. The runtime role gets no `CREATEDB`, and migrations run as the owner in the release step only.

## 3. Audit foundation — IMPLEMENTED (Phase 2 Task 1; reading endpoints Task 13)

> **Status (2026-12-09):** built in `backend/apps/audit/` (`service.py`, `models.py`, `actions.py`). Proof: `tests/audit/test_audit_service.py` (AT-AUD-02, record shape, rollback with the caller's transaction, credential-key refusal, corrections), `test_audit_append_only.py` (AT-RBAC-15, triggers), `test_audit_references.py`, `test_audit_reading.py` (AT-AUD-03/04, FR-AUD-4/5, the export chunking proof). Differences from the design below, where the implementation prevails:
> - There is no `is_system` column. A system or unidentified actor is `actor` null with `actor_role` `SYSTEM` or `ANONYMOUS`, enforced by a CHECK constraint.
> - `event_ref` and `terminal_ref` are short text columns, not foreign keys (the event and terminal tables do not exist yet); the typed `(target_type, target_id)` reference of 3.3 is used, and a target needs both parts.
> - `module` is a database-generated column derived from `action` (indexed).
> - The correlation ID is passed explicitly (no TB-56).
> - Reading: `GET /api/admin/audit` and `/export` (Admin), `GET /api/audit/mine` (every role, a reduced row without metadata or source address). The contract is `docs/api/CONVENTIONS.md` 13a.

### 3.1 Schema: FR-AUD-2 field to column

| FR-AUD-2 field | Column | Type and rule |
|---|---|---|
| Audit ID | `id` (internal) + `audit_id` | Public opaque ID, unique |
| Actor ID | `actor` | FK → Account, nullable; null with `is_system = true` for scheduled jobs (`SYSTEM`) |
| Actor type | `actor_role`, `actor_permission` | Role at the time of acting; permission exercised, if any |
| Participant ID | `participant` | FK → Account, nullable, `PROTECT` |
| Event ID | `event` | FK → RegisterableEvent, nullable; added when events exist (Phase 4.3) |
| Attempt / challenge / registration / payment ID | `target_type`, `target_id` | Typed reference by public ID (see 3.3) |
| Terminal ID | `terminal_id` | Nullable; FK once terminals exist (Phase 4.8) |
| Action | `action` | Enumerated code, `<module>.<verb>` (e.g. `identity.login_failed`) |
| — (for FR-AUD-4 filtering by module) | `module` | Derived from the action; indexed |
| Reason | `reason` | Required for actions that require one, enforced by the recording service |
| Previous / new status | `previous_status`, `new_status` | Nullable |
| Correlation ID | `correlation_id` | Required (see 3.4) |
| Timestamp | `created_at` | DB default `now()`, timezone-aware |
| Source address | `source_address` | Nullable inet |
| — | `metadata` | JSONB; IDs and non-personal facts only, never a personal value, old or new (OD-38 P-7, NFR-PRIV-3; `tests/accounts/test_profile_audit_privacy.py`) |

Indexes (FR-DATA-17): actor, participant, correlation_id, action, module, created_at.

### 3.2 Recording
- `audit.record(action, *, actor, correlation_id, participant=None, target=None, reason="", previous_status=None, new_status=None, source_address=None, metadata=None)` runs **inside the caller's transaction** (FR-LDG-8 pattern). If the business change rolls back, so does its audit row.
- **Failed logins and other refused actions** (FR-RBAC-15, FR-TEAM-15m) have no business transaction. They are recorded in their own short transaction.
- **Credentials are never recorded** (FR-RBAC-14m). `record()` rejects metadata whose keys match the same secret-key pattern the log redaction filter uses. It raises in dev and test, so a mistake fails a test rather than leaking.
- **Personal data stays out of the audit log.** Audit rows reference people by FK and records by id; a profile change records field names only (OD-38 P-7, SD-88). Personal data also sits in mutable tables: `Account`, `PendingProfileChange.new_value`, `EmailLog.recipient` and the stored ID documents (earlier ones kept under SD-53). The NFR-PRIV-3 export and purge are not designed yet; audit rows must stay intact and pseudonymised. Free-text `reason` values are written by staff and are not filtered.

### 3.3 Decision to confirm in the Phase 2 plan
FR-DATA-24 prefers real foreign keys.
- **Proposed:** FKs for participant, actor and event, plus a typed `(target_type, target_id)` reference for entities from later phases (attempt, challenge, registration, payment). The audit table then needs no migration each time a module arrives, and never blocks a business row's soft deletion.
- **Alternative:** one nullable FK per entity type, added by migration as each module lands.

### 3.4 Correlation IDs
FR-AUD-2 and FR-LDG-3 require a correlation ID that groups everything arising from one business event.
- **Without TB-56 (current):** every service that starts a business event creates a correlation ID and passes it explicitly to `audit.record()` and to ledger writes.
- **With TB-56 (unapproved):** the request ID would be the default.

### 3.5 Tests (written; see the status note above)
- AT-AUD-01: every FR-AUD-1 category that exists by Phase 2 (identity, access).
- AT-AUD-02: field completeness.
- AT-AUD-03: retrieval by correlation ID.
- AT-AUD-04: own history.
- AT-RBAC-15: delete refused at the privilege level, proven as the runtime role.

## 4. Server-side sessions — IMPLEMENTED (Phase 2 Task 3; TB-10 trimmed, TB-51 approved)

> **Status (2026-12-08):** implemented in Phase 2 Task 3 (T3-A to T3-C). The authoritative description is `docs/phase-2/TASK-3-IMPLEMENTATION-PLAN.md` §2–§3 and `OPEN_DECISIONS.md` SD-23–SD-33. Where the design below differs, the implementation and those decisions prevail:
> - No `ip` / `user_agent` columns (TB-10 approved trimmed).
> - A password change ends all of the account's sessions, the current one included (TB-45).
> - CSRF is enforced by `CsrfEnforcingSessionAuthentication` on every unsafe request, anonymous ones included (I-3), not by DRF's `SessionAuthentication`, which checks authenticated requests only; an unauthenticated API request gets 401 `AUTHENTICATION_REQUIRED` (TB-41).
> - An anonymous session is never stored (SD-24); expiry slides from the account kind's timeout (SD-23).
> - The inactivity timeout is exact: activity is recorded on every signed-in request by one conditional, forward-only update that never revives a deleted or expired session (SD-32).
> - The invalidation helper and inactivity expiry write no audit record of their own; the triggering business action is audited (SD-27).
>
> **Proof (2026-12-09):** `tests/accounts/test_session_store.py`, `test_session_lifecycle.py`, `tests/security/test_api_authentication.py` (cookie replay AT-ACC-54, CSRF, expiry), and the walk of every NFR-SEC-2 trigger through its real endpoint, `tests/security/test_session_trigger_walk.py` (§4.5).

### 4.1 Requirements
| Requirement | Consequence for the design |
|---|---|
| NFR-SEC-2a | Invalidation must delete or disable the server record; a replayed cookie must be rejected (AT-ACC-54). **Rules out** signed-cookie sessions and stateless JWTs, which cannot be revoked server-side |
| NFR-SEC-2, FR-RBAC-14t, FR-TEAM-15f | Sessions are invalidated on password change, password reset, role change, permission revocation, security-state change, suspension and logout. All of an account's sessions must be findable in one query |
| NFR-SEC-2, NFR-SEC-3 | Inactivity timeout, Admin-configurable, shorter for staff than for participants |
| FR-RBAC-16, FR-DATA-28 | Role, permissions and security state take effect on the next request, so they are never cached in the session |

### 4.2 Design
- **Session model:** Django's documented custom database session engine (verified for 5.2): `AccountSession(AbstractBaseSession)`.
  - It adds `account` (FK → Account, indexed; set in `SessionStore.create_model_instance()` from `_auth_user_id`), `kind` (`STAFF`/`PARTICIPANT`), `created_at` and `last_activity_at` (TB-10 as approved, trimmed: no `ip`/`user_agent` columns).
- **Invalidation:** `invalidate_account_sessions(account, *, except_key=None)` (`apps/accounts/sessions.py`) deletes rows in the caller's transaction. (The design's `invalidate_sessions(..., keep, reason)` name and its "every call is audited" rule were superseded by SD-27: the helper audits nothing; the triggering action does.)

  | Call site | Trigger | `keep` |
  |---|---|---|
  | `password/change` | NFR-SEC-2 | none (TB-45, approved 2026-12-06: the current session ends too) |
  | `password/reset/complete` | FR-TEAM-15f | none |
  | `password/setup` | FR-RBAC-14s/14t (state cleared) | none |
  | Admin forced reset | FR-RBAC-14l | none |
  | Temporary password issued (`credential-setup` `TEMPORARY_PASSWORD`) | FR-RBAC-14i/14t (security state set) | none |
  | Setup-link reissue (`credential-setup` `SETUP_LINK`; back to `PENDING_PASSWORD_SETUP`) | FR-RBAC-14d/14t | none |
  | Role change | NFR-SEC-2 | none |
  | Permission revocation (`permissions/revoke`) | NFR-SEC-2 | none: all of the holder's sessions end; the revoking account's own are untouched (C-1, OD-33; committee decision, owner ratification pending) |
  | Permission **grant**; grant **expiry** | — | **no session ends** (C-1). A grant is read per request; an expired grant stops counting at `expires_at` |
  | Account suspended | NFR-SEC-2 | none |
  | `logout` | NFR-SEC-2 | only the current session is deleted |

  The business action that triggers each call is audited (SD-27). Every row is proven end to end through its real endpoint, including a replayed old cookie, by `backend/tests/security/test_session_trigger_walk.py`. Setup appears there as a planted session row, because the gate deletes the sessions of a pending-setup account.
- **Defence in depth:** Django's session-auth-hash check also invalidates sessions whose password hash changed. Deletion remains the mechanism the SRS requires.
- **Inactivity timeouts:** a middleware compares `last_activity_at` with the per-kind timeout and deletes expired rows. The timeout must be Admin-configurable (NFR-SEC-2).
  - The configuration store is TB-02 (unapproved). The Phase 2 plan must either seek TB-02's approval or propose the minimal SRS-required settings record.
- **Cookies:** `HttpOnly`; `Secure` in production; `SameSite=Lax` by default. The final value depends on where Team A's site lives (OD-04).
- **CSRF:** `CsrfEnforcingSessionAuthentication` (`apps/accounts/authentication.py`, the only DRF authentication class) enforces CSRF on every unsafe request before it looks at the user, so anonymous login, signup, OTP and reset need a token too (I-3). DRF's own `SessionAuthentication` checks authenticated requests only and is not used.
  - **The token cookie is set by `GET /api/auth/me`** (`ensure_csrf_cookie`). That is an SRS endpoint, so the CSRF bootstrap endpoint TB-31 is not needed.
- **Per-request truth:** Django's `AuthenticationMiddleware` lazily loads the Account from the database on each request, and permission grants are read per request too.

### 4.3 Tests (written)
- AT-ACC-54: save the cookie, invalidate server-side, replay it verbatim, expect refusal.
- AT-ACC-52 / AT-ACC-53: forced reset ends a live session on its next call.
- AT-RBAC-10: revocation takes effect without re-login (`tests/access/test_revocation_sessions.py`; held Partial until Phase 4.8 adds a real Proctor-gated endpoint, so today the probe view stands in).
- Inactivity expiry per kind (NFR-SEC-3).
- Logout deletes only the current session.

### 4.4 Permission grants — IMPLEMENTED (Phase 2 Task 11; committee decisions C-1 to C-8, owner ratification pending)
Contract: `docs/api/CONVENTIONS.md` 9a. Code: `backend/apps/access/` (`selectors.py`, `services.py`, `capabilities.py`, `permissions.py`, `views.py`, `tasks.py`). Proof: `tests/access/test_grants.py`, `test_capabilities.py`, `test_revocation_sessions.py`, `test_grant_expiry.py`, and the two-connection race tests `tests_committed/test_grant_concurrency.py`.

- **One selector decides (C-3).** `selectors.effective_grants` is the only place that says which grants count: not revoked; `expires_at` null or in the future; the holder's **current** role may hold the permission; the holder `ACTIVE`; a Volunteer holder with security state `NONE` (OD-31). The permission class, `GET /api/auth/me` and the grants view all read it on every request. Nothing is cached in the session, so a revocation, expiry, suspension or role change applies to the next request (FR-RBAC-16, FR-DATA-28).
- **Capabilities, not scattered role checks (C-8).** `capabilities.py` encodes the Phase 2 rows of SRS §2.4. `HasCapability` replaced the old `IsAdmin` / `IsAdminOrEventCoordinator` with no behaviour change; the route tests pin it. Who may hold and who may grant each permission is in the same module.
- **Revocation ends sessions; grant and expiry do not (C-1).** `revoke_permission` deletes every session of the holder in the revoking transaction, so the next request is 401 and a replayed cookie is refused. A role change revokes the grants the new role cannot hold (C-3).
- **Lock order (C-5), one transaction:** actor and target rows in ascending primary-key order (target `FOR UPDATE`, actor `FOR SHARE`), then re-check state and authority, then the grant rows `FOR UPDATE`, then write, delete sessions (revoke) and audit. Refusals the actor's stored role can never succeed at are made **before** any lock (L-3), so a request that can only fail never queues behind another operation. No advisory lock: grants never change the active-Admin set. The race tests prove no deadlock between mutual grants, grant against suspension, and Admin-to-Admin grants.
- **Expiry sweep (C-7).** A Celery beat task about once a minute records `access.permission_expired` once per lapsed, unrevoked grant, serialised by its own advisory lock, holders locked before grants (the same order as revoke). The sweep never touches sessions; access ends at `expires_at` by the selector, not by the sweep.
- **Residual, recorded and not changed:** a non-Admin grantor can tell from 404 versus 403 whether an account or grant exists and its role class (L-1); a grant-then-revoke works as a forced sign-out (I-1); grants count again after reinstatement (I-2). FR-RBAC-3c (scope) and AT-RBAC-10 / FR-RBAC-16 remain Partial until the event modules exist.

### 4.5 The session-trigger walk — IMPLEMENTED (Phase 2 Task 14, ruling C-18)
`tests/security/test_session_trigger_walk.py` runs each NFR-SEC-2 / NFR-SEC-3 trigger through its **real endpoint**, with CSRF enforced and real cookies, and asserts for the account whose session must end: its live sessions answer 401 on the next call; a cookie saved before the action and replayed from a fresh browser is refused; the session rows are deleted, not hidden; the actor's and a bystander's sessions survive (except password change, where the actor is the target, TB-45); and the business action's own audit row exists. The twelve triggers: password change (from a normal state and from `MUST_CHANGE_PASSWORD`), password reset completion, forced reset, temporary-password issue, setup-link reissue, role change, suspension (by an Admin and by an Event Coordinator), permission revocation, logout (current session only), and inactivity after the staff timeout is lowered. Two further tests prove a new sign-in works after each password trigger and that a refused password change ends nothing. Password **setup** cannot show a prior session ending through a real sign-in (the account is refused every sign-in while `PENDING_PASSWORD_SETUP`); a separate test plants a session row and shows the setup completion deleting it. This walk is why NFR-SEC-2 was lifted from held-Partial to Tested (C-18, a committee decision with evidence, not owner ratification).

## 5. Security-state middleware — IMPLEMENTED (Phase 2 Task 3, T3-D; FR-RBAC-14n–14t)

> **Status (2026-12-08):** implemented as `SecurityStateGateMiddleware` (Phase 2 Task 3, T3-D); the exact rules are in `docs/phase-2/TASK-3-IMPLEMENTATION-PLAN.md` §3, "Gate rules". Additions to the design below: FR-RBAC-14p's four rows are **six** URL names (I-4); the same gate enforces the OD-12 account states with an **eight**-name allowlist (SD-26); the security state is enforced first (SD-25); a `SUSPENDED` account's session is deleted on sight; the URL walk also proves that an allowlisted name used by a second route is caught.
>
> **Allowlists as built** (`apps/accounts/middleware.py`): `SECURITY_STATE_ALLOWED_VIEWS` = six names (`auth-me`, `auth-password-change`, `auth-password-reset-request`, `-verify`, `-complete`, `auth-logout`); `ACCOUNT_STATE_ALLOWED_VIEWS` = eight (those six, `auth-password-setup`, and `auth-profile`, which is now a real route, `PATCH /api/auth/profile`). Proof: `tests/security/test_security_gate.py` (exact names, every method, every role, both allowlists, middleware order), the probe routes in `tests/security/gate_probe_urls.py` and the resolver-driven walk `tests/security/routes.py`. The routes added in Tasks 11 to 13 are covered by the walk automatically, because it reads the resolver. Open: the pending-state allowlist omits `otp/verify`, `otp/resend` and `signup/external` (OD-37, owner decision; the workaround is to log out first).

### 5.1 Behaviour
For every request: if the authenticated account's `security_state` is not `NONE`, and the resolved route is not one of the six allowlisted routes (I-4), respond 403 with the envelope code `PASSWORD_CHANGE_REQUIRED`.

| Allowlisted route (FR-RBAC-14p; six names, I-4) | URL name |
|---|---|
| `GET /api/auth/me` | `auth-me` |
| `POST /api/auth/password/change` | `auth-password-change` |
| `POST /api/auth/password/reset/request`, `/verify`, `/complete` | `auth-password-reset-request`, `-verify`, `-complete` |
| `POST /api/auth/logout` | `auth-logout` |

### 5.2 Why this shape
- **Placement:** after `SessionMiddleware` and `AuthenticationMiddleware`, before any view. It runs for **every** URL whatever the view declares, so a new endpoint is protected without opting in (FR-RBAC-14q). A permission class would depend on each view keeping it.
- **Exact route names, not path prefixes:** a prefix match such as `/api/auth/` would silently widen the allowlist.
- **Per-request truth:** the account is read from the database on every request, so an Admin-forced reset applies to the target's next call (FR-DATA-28, AT-ACC-53).
- **`PENDING_PASSWORD_SETUP`:** such an account cannot authenticate at all (FR-RBAC-14d); login refuses with `PASSWORD_SETUP_PENDING`. If a session somehow exists for one, the middleware deletes it and refuses.
- **Clearing the state** happens only inside the password-writing service, in the same transaction as the new hash (FR-RBAC-14s). No endpoint sets it.

### 5.3 The URL-walk test (AT-ACC-49)
Iterate every registered URL pattern, including a test-only view added with no annotation, and call each as a restricted account. Every non-allowlisted route must return `PASSWORD_CHANGE_REQUIRED`, and each allowlisted route must not. This is what makes "a newly added endpoint is blocked by default" a tested property rather than a convention.
- The walk includes the `/api/` catch-all (`api-not-found`), the route that gives unrouted paths the `NOT_FOUND` envelope even when `DEBUG` is on. It is not allowlisted, so a restricted account gets `PASSWORD_CHANGE_REQUIRED` there too. That is expected, not a bug.

### 5.3a The route registry (Task 14, C-17) — IMPLEMENTED
`tests/security/test_route_registry.py` pins the whole API surface: the exact inventory of 31 route entries (30 URL names plus the `/api` catch-all) with the methods each answers; the **approved public set** read from each view's own permission classes (`auth-me`, `auth-login`, both signups, `auth-otp-verify`, `auth-otp-resend`, the three reset routes, `auth-password-setup`, `health`); and a behaviour walk in which an anonymous caller holding a valid CSRF token sends every method to every route and gets 401 `AUTHENTICATION_REQUIRED` everywhere but the public set. A route added later, or made public by a slip, fails these tests until it is registered deliberately. The public list is a committee ruling that pins existing behaviour; the owner has not ratified it as a rule.

### 5.4 Failure modes guarded against
| Failure | Guard |
|---|---|
| Middleware ordered before authentication (so it sees an anonymous user) | Settings test asserts the order |
| Allowlist widened by prefix | Exact URL names; test asserts the allowlist has exactly the approved routes (`test_the_allowlists_are_exactly_the_approved_names`) |
| State cached across requests | No caching; AT-ACC-53 |
| Frontend redirect treated as enforcement | AT-ACC-50 calls the API directly |

## 6. Credential handling — IMPLEMENTED (Phase 2 Tasks 5 to 12)

> **Status (2026-12-09):** built in `apps/accounts/credentials.py`, `passwords.py`, `throttles.py` and the email worker. Proof: `tests/accounts/test_credentials.py`, `test_credential_audit_trail.py`, `test_password_writer.py`, `test_otp_enumeration.py`, `test_throttles.py`, `test_password_reset.py`, `test_password_change_and_staff_credentials.py`, `tests/security/test_enumeration.py` (resend and reset over every account state), and the races in `tests_committed/test_credential_email_worker_races.py`. **Option chosen in the table below:** TB-47 (approved 2026-12-06): codes, setup links and reset tokens are minted inside the email worker and only their hashes are stored. Only the latest credential of a purpose works (SD-81).
> - Signed-in profile changes add two OTP purposes, `EMAIL_CHANGE` (code to the **new** address) and `SAP_CHANGE` (code to the registered address). They are confirmed through the signed-in `otp/verify` (`tests/accounts/test_profile_reverification.py`), have their own request allowance (`profile:<id>`, so they never spend the password-reset allowance), and the worker refuses a stale email.
> - Known gaps, recorded: the resend answer is not timing-equalised (C-19); no notice reaches the old address when an email change is confirmed (OD-42, owner decision); an activating anonymous OTP verification does not end the account's other pending sessions (OD-41).

- **OTPs** (FR-DATA-25, FR-DATA-26, NFR-SEC-9, FR-TEAM-15j):
  - Stored as an HMAC-SHA256 of the code, keyed with a server secret, so a database read cannot be brute-forced offline.
  - Every OTP has a `purpose`, and verification checks it.
  - At most one live OTP per (account, purpose) via a partial unique constraint; a new request supersedes the old one.
  - Attempt counting with a cooling-off lock; comparison in constant time.
- **Setup links and reset tokens** (FR-RBAC-14a–14c, FR-DATA-27, FR-DATA-29, FR-DATA-30): high-entropy random tokens; only their hashes are stored; single use; consumed in the same transaction as the password write.
- **Temporary passwords** (FR-RBAC-14e–14h):
  - Generated with `secrets` (cryptographically secure) and unique per issuance.
  - Returned once in the issuing response with `Cache-Control: no-store`.
  - Never logged, audited or retrievable.
- **Where the plaintext lives before it is emailed — decide in the Phase 2 plan:**

  | Option | Plaintext stored anywhere? | Notes |
  |---|---|---|
  | Generate in the request, send the email after commit (`transaction.on_commit`) | No (memory only) | Email lost if the process dies after commit and before sending; user can request a new code |
  | TB-47 (unapproved): generate inside the email worker | No | Survives retries; the request only enqueues "send an OTP to account X" |
  | Outbox row carrying the code | **Yes, forbidden** by FR-DATA-25/29 | If the outbox (TB-65) is approved, credential messages must use TB-47's approach |

## 7. Phase 2 build order and dependencies — status 2026-12-09

1. Audit model and service; register it as append-only; AT-RBAC-15. **Done** (Task 1).
2. Account-linked session engine and authentication; the security-state middleware with the URL-walk test; inactivity timeouts. **Done** (Task 3, before any auth endpoint).
3. Rate limiting (NFR-SEC-8/9, FR-RBAC-15). **Done** (`throttles.py`).
4. Credential services (OTP, setup link, reset token, temporary password). **Done**.
5. The §15.2 endpoints, then Admin account and approval endpoints. **Done** (Tasks 6 to 10; Task 10 is committee-accepted, C-15, owner ratification of SD-81 to SD-87 pending).
6. Permission grants (Task 11), profile (Task 12), audit reading (Task 13). **Done**, committee-accepted with conditions.
7. Security regression and the Team A contract (Task 14): route registry, CSRF real-route walk, session-trigger walk, enumeration walk **done**; the suite-wide credential sweep (AT-SEC-08, item 4) and this documentation in progress; the validation-bypass test (AT-SEC-02) deferred (C-20).

**Owner decisions** (status as of 2026-12-09; the committee's provisional resolutions are in `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3 and `docs/OPEN_DECISIONS.md`):

| Decision | Needed for |
|---|---|
| OD-11 | Who may create Volunteers |
| OD-12 | Sign-in by account state; reapplication |
| OD-04 | Cookie domain |
| OD-02 | Email provider |
| OD-03 | ID-document storage |
| OD-14 / OD-15 | Deferred Account fields |
| OD-33, OD-34 | Permission revocation and the permission catalogue: committee decisions C-1, C-2, ratification pending |
| OD-37 | Pending-state allowlist and the OTP and resubmission routes |
| OD-38 (P-2, P-3; P-7 decided 2026-12-09), OD-42 | Profile rules and the old-address notice |
| OD-39 | Audit reading: committee decisions C-14 and C-16, ratification pending |

**Proposals that change Phase 2's scope if approved:** the design recorded TB-02, TB-10, TB-47, TB-49, TB-51, TB-52 and TB-65. All seven are approved in `docs/OPEN_DECISIONS.md` (TB-10 trimmed, TB-02 as a Phase 2 subset, TB-65 narrowed to `EmailLog`) and built.
