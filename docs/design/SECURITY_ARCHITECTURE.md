# Security Architecture — Design for Phase 2

**Status:** Phase 1 design document. Sections marked **IMPLEMENTED** describe code that exists on `phase-1/foundation`. Everything marked **DESIGN** is built in Phase 2 and only after the Phase 2 plan is approved.

**Labels:**
- `TB-xx` marks an engineering recommendation that is **not approved** unless stated (approved so far: TB-37, TB-50, TB-57).
- `OD-xx` marks an open owner decision.

SRS references are to `docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md` v1.4.

## 1. What has to be protected, and by what

| Threat | SRS requirement | Control | Status |
|---|---|---|---|
| The application role alters or deletes ledger and audit history | FR-DATA-6, FR-DATA-16, FR-LDG-12, FR-AUD-3, FR-RBAC-13 | Owner and runtime DB roles; REVOKE on append-only tables (§2) | **IMPLEMENTED** (role model); REVOKE applied when the tables exist |
| A stolen or old session keeps working after logout, password change or forced reset | NFR-SEC-2, NFR-SEC-2a, FR-RBAC-14l, FR-RBAC-14t, AT-ACC-52/54 | Server-side, account-linked sessions with destructive invalidation (§4) | DESIGN |
| An account that must set or change its password reaches other endpoints | FR-RBAC-14n–14t, FR-DATA-28, AT-ACC-46–53 | One deny-by-default middleware with a four-route allowlist (§5) | DESIGN |
| A credential Admin issues persists in chat, logs or the database | FR-RBAC-14a–14h, FR-RBAC-14m, FR-DATA-25, FR-DATA-29 | Setup links; hashed tokens and OTPs; temporary password shown once; log redaction (§6) | DESIGN; log redaction **IMPLEMENTED** |
| Account enumeration through reset or lookup | FR-TEAM-15i, NFR-SEC-10 | Identical responses; rate limits | DESIGN (Phase 2) |
| Cross-site request forgery | NFR-SEC-7, AT-SEC-05 | Django CSRF middleware; DRF SessionAuthentication enforces CSRF on authenticated requests | CSRF middleware **IMPLEMENTED**; session enforcement DESIGN |
| Plaintext transport | NFR-SEC-5, AT-SEC-01 | Rejection middleware first in production | **IMPLEMENTED** |
| Secrets in logs or source | NFR-SEC-4 | Environment-only secrets; redaction filter on every log handler | **IMPLEMENTED** |
| An action leaves no trace | FR-AUD-1, FR-AUD-2 | Audit log written inside the business transaction (§3) | DESIGN |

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
- **Optional, TB-49 (unapproved):** an additional row trigger that refuses UPDATE/DELETE even for the owner role.

**Production (Phase 7):** both roles are created by hand on the managed database. The runtime role gets no `CREATEDB`, and migrations run as the owner in the release step only.

## 3. Audit foundation — DESIGN (Phase 2)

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
| — | `metadata` | JSONB; IDs and non-personal facts only |

Indexes (FR-DATA-17): actor, participant, correlation_id, action, module, created_at.

### 3.2 Recording
- `audit.record(action, *, actor, correlation_id, participant=None, target=None, reason="", previous_status=None, new_status=None, source_address=None, metadata=None)` runs **inside the caller's transaction** (FR-LDG-8 pattern). If the business change rolls back, so does its audit row.
- **Failed logins and other refused actions** (FR-RBAC-15, FR-TEAM-15m) have no business transaction. They are recorded in their own short transaction.
- **Credentials are never recorded** (FR-RBAC-14m). `record()` rejects metadata whose keys match the same secret-key pattern the log redaction filter uses. It raises in dev and test, so a mistake fails a test rather than leaking.
- **Personal data stays in Account**, and audit rows reference it by FK. The NFR-PRIV-3 purge clears personal fields on Account, while audit rows stay intact and pseudonymised.

### 3.3 Decision to confirm in the Phase 2 plan
FR-DATA-24 prefers real foreign keys.
- **Proposed:** FKs for participant, actor and event, plus a typed `(target_type, target_id)` reference for entities from later phases (attempt, challenge, registration, payment). The audit table then needs no migration each time a module arrives, and never blocks a business row's soft deletion.
- **Alternative:** one nullable FK per entity type, added by migration as each module lands.

### 3.4 Correlation IDs
FR-AUD-2 and FR-LDG-3 require a correlation ID that groups everything arising from one business event.
- **Without TB-56 (current):** every service that starts a business event creates a correlation ID and passes it explicitly to `audit.record()` and to ledger writes.
- **With TB-56 (unapproved):** the request ID would be the default.

### 3.5 Tests to write in Phase 2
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

### 4.1 Requirements
| Requirement | Consequence for the design |
|---|---|
| NFR-SEC-2a | Invalidation must delete or disable the server record; a replayed cookie must be rejected (AT-ACC-54). **Rules out** signed-cookie sessions and stateless JWTs, which cannot be revoked server-side |
| NFR-SEC-2, FR-RBAC-14t, FR-TEAM-15f | Sessions are invalidated on password change, password reset, role change, permission revocation, security-state change, suspension and logout. All of an account's sessions must be findable in one query |
| NFR-SEC-2, NFR-SEC-3 | Inactivity timeout, Admin-configurable, shorter for staff than for participants |
| FR-RBAC-16, FR-DATA-28 | Role, permissions and security state take effect on the next request, so they are never cached in the session |

### 4.2 Design
- **Session model:** Django's documented custom database session engine (verified for 5.2): `AccountSession(AbstractBaseSession)`.
  - It adds `account` (FK → Account, indexed; set in `SessionStore.create_model_instance()` from `_auth_user_id`), `kind` (`STAFF`/`PARTICIPANT`), `created_at`, `last_activity_at`, and `ip`/`user_agent` for the account's own session list.
- **Invalidation:** `invalidate_sessions(account, *, keep=None, reason)` deletes rows.

  | Call site | Trigger | `keep` |
  |---|---|---|
  | `password/change` | NFR-SEC-2 | none (TB-45, unapproved, proposes ending the current session too; the alternative keeps it) |
  | `password/reset/complete` | FR-TEAM-15f | none |
  | `password/setup` | FR-RBAC-14s/14t (state cleared) | none |
  | Admin forced reset | FR-RBAC-14l | none |
  | Role change; permission revocation | NFR-SEC-2 | none |
  | Account suspended | NFR-SEC-2 | none |
  | `logout` | NFR-SEC-2 | only the current session is deleted |

  Every call is audited.
- **Defence in depth:** Django's session-auth-hash check also invalidates sessions whose password hash changed. Deletion remains the mechanism the SRS requires.
- **Inactivity timeouts:** a middleware compares `last_activity_at` with the per-kind timeout and deletes expired rows. The timeout must be Admin-configurable (NFR-SEC-2).
  - The configuration store is TB-02 (unapproved). The Phase 2 plan must either seek TB-02's approval or propose the minimal SRS-required settings record.
- **Cookies:** `HttpOnly`; `Secure` in production; `SameSite=Lax` by default. The final value depends on where Team A's site lives (OD-04).
- **CSRF:** DRF `SessionAuthentication` enforces CSRF on authenticated unsafe requests.
  - **The token cookie is set by `GET /api/auth/me`** (`ensure_csrf_cookie`). That is an SRS endpoint, so the CSRF bootstrap endpoint TB-31 is not needed.
- **Per-request truth:** Django's `AuthenticationMiddleware` lazily loads the Account from the database on each request, and permission grants are read per request too.

### 4.3 Tests to write in Phase 2
- AT-ACC-54: save the cookie, invalidate server-side, replay it verbatim, expect refusal.
- AT-ACC-52 / AT-ACC-53: forced reset ends a live session on its next call.
- AT-RBAC-10: revocation takes effect without re-login.
- Inactivity expiry per kind (NFR-SEC-3).
- Logout deletes only the current session.

## 5. Security-state middleware — IMPLEMENTED (Phase 2 Task 3, T3-D; FR-RBAC-14n–14t)

> **Status (2026-12-08):** implemented as `SecurityStateGateMiddleware` (Phase 2 Task 3, T3-D); the exact rules are in `docs/phase-2/TASK-3-IMPLEMENTATION-PLAN.md` §3, "Gate rules". Additions to the design below: FR-RBAC-14p's four rows are **six** URL names (I-4); the same gate enforces the OD-12 account states with an **eight**-name allowlist (SD-26); the security state is enforced first (SD-25); a `SUSPENDED` account's session is deleted on sight; the URL walk also proves that an allowlisted name used by a second route is caught.

### 5.1 Behaviour
For every request: if the authenticated account's `security_state` is not `NONE`, and the resolved route is not one of the four allowlisted routes, respond 403 with the envelope code `PASSWORD_CHANGE_REQUIRED`.

| Allowlisted route (FR-RBAC-14p) | URL name |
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

### 5.4 Failure modes guarded against
| Failure | Guard |
|---|---|
| Middleware ordered before authentication (so it sees an anonymous user) | Settings test asserts the order |
| Allowlist widened by prefix | Exact URL names; test asserts the allowlist has exactly the SRS routes |
| State cached across requests | No caching; AT-ACC-53 |
| Frontend redirect treated as enforcement | AT-ACC-50 calls the API directly |

## 6. Credential handling — DESIGN (Phase 2)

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

## 7. Phase 2 build order and dependencies

1. Audit model and service; register it as append-only; AT-RBAC-15.
2. Account-linked session engine and authentication; the security-state middleware with the URL-walk test; inactivity timeouts. **Before any auth endpoint exists.**
3. Rate limiting (NFR-SEC-8/9, FR-RBAC-15).
4. Credential services (OTP, setup link, reset token, temporary password).
5. The §15.2 endpoints, then Admin account and approval endpoints.

**Owner decisions needed:**

| Decision | Needed for |
|---|---|
| OD-11 | Who may create Volunteers |
| OD-12 | Sign-in by account state; reapplication |
| OD-04 | Cookie domain |
| OD-02 | Email provider |
| OD-03 | ID-document storage |
| OD-14 / OD-15 | Deferred Account fields |

**Proposals that change Phase 2's scope if approved:** TB-02, TB-10, TB-47, TB-49, TB-51, TB-52, TB-65. Unapproved, Phase 2 builds the SRS minimum.
