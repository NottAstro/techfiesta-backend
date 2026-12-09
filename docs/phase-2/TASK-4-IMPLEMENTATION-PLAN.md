# Phase 2 — Task 4 Implementation Plan: Configuration and Rate Limiting

**Status:** approved at Task-4 CP-0 on 2026-12-08 (decisions D-1 to D-11, recorded as SD-34 to SD-44). T4-A was reviewed checkpoint by checkpoint; T4-B to T4-D were then implemented under the owner's milestone authorisation for Tasks 4–8 (2026-12-08), recorded in `PROGRESS-LOG-TASKS-4-8.md`. **Accepted at the milestone review (2026-12-08; `OPEN_DECISIONS.md` SD-45).**
**Branch:** `phase-2/identity-security` at `f8bd108` (Task 3 committed).
**Parent plan:** the Phase 2 Implementation Plan (approved at Phase-2 CP-0, 2026-12-06), Task 4 ("Configuration and rate limiting"), §5.9 and §5.12. The parent plan is not part of this repository and is not changed by this task (SD-34).
**Corroborated by:** `docs/phase-2/TASK-2-IMPLEMENTATION-PLAN.md` (the settings update service and the rate limiter are Task 4); `docs/IMPLEMENTATION_ROADMAP.md` (Phase 2: rate limiting; Phase 4.1: the full configuration module); `docs/design/SECURITY_ARCHITECTURE.md` §7 (build step 3: rate limiting).
**Decisions:** `docs/OPEN_DECISIONS.md` TB-02 (approved, Phase 2 subset), TB-54 (approved initial values; decision 1.12: Admin-editable and validated), TB-41 (status map), SD-23–SD-33 (Task 3, preserved), and SD-34–SD-44 (this task).

## Checkpoints

| Checkpoint | Meaning |
|---|---|
| CP-0 | This plan and decisions D-1 to D-11 (approved 2026-12-08) |
| CP-1 | **Not expected.** Task 4 changes no table or column. If a migration ever becomes necessary, work stops and CP-1 is requested separately with its SQL |
| T4-A … T4-D | Implementation checkpoints; each ends with a report and waits for approval before the next |
| CP-2 | Task complete; the commit is authorised |

## Approved Task-4 decisions (2026-12-08)

| # | Decision | Recorded as |
|---|---|---|
| D-1 | This plan lives at `docs/phase-2/TASK-4-IMPLEMENTATION-PLAN.md`; the Phase 2 master plan is neither committed nor modified | SD-34 |
| D-2 | A minimal Admin-role permission class authorises the configuration endpoints, with an easily replaced interface; no capability table or capability management (Task 11) | SD-35 |
| D-3 | Audit metadata `{"settings_version": n, "changes": [{"field", "before", "after"}]}`; the credential-key guard is not weakened, bypassed or modified; all 19 settings are proven auditable | SD-36 |
| D-4 | Each change writes one append-only history row with full 19-setting before and after snapshots | SD-37 |
| D-5 | `PATCH` must carry the expected `version`; a stale version is refused with HTTP 409 in the standard envelope | SD-38 |
| D-6 | Fixed windows aligned to the clock, atomic increments, correct `Retry-After` | SD-39 |
| D-7 | Rate-limit store unavailable: fail closed with HTTP 503 `SERVER_ERROR`; no in-memory fallback outside tests | SD-40 |
| D-8 | Identifiers in rate-limit and lockout keys are normalised and HMAC-hashed with `salted_hmac`; never raw | SD-41 |
| D-9 | `TF_CACHE_URL` (Redis database 1, required in production); in-memory cache in tests; only the documented tracked configuration files change; the owner adds the line to the local `.env` | SD-42 |
| D-10 | A `PATCH` that changes no value is refused `VALIDATION_FAILED`, with no version increment, history row or audit record | SD-43 |
| D-11 | AT-RBAC-01 and FR-RBAC-3 become Tested only when their complete acceptance tests pass; the others stay Partial until their dependent tasks | SD-44 |

## 1. Scope

**Objective.** An Admin-only, versioned and audited editor for the 19 Phase 2 security settings of `PlatformSettings` (`GET` / `PATCH /api/admin/config`, SRS §15.4a: "Admin only — audited with before/after"), and the rate-limiting and lockout infrastructure that the authentication, OTP and reset endpoints of Tasks 6, 7 and 9 will use.

| SRS ID | Requirement (abridged; text verified in the SRS) | Delivered in Task 4 | Expected status after Task 4 |
|---|---|---|---|
| FR-RBAC-3 / AT-RBAC-01 | Every authorisation decision enforced server-side / a Participant calling an Admin configuration endpoint directly gets `FORBIDDEN` | The real `/api/admin/config`, Admin-only | Tested, once the complete acceptance tests pass (SD-44) |
| FR-CFG-12 | Admin configures platform settings | The 19 TB-54 security settings, including FR-CFG-12's "OTP validity window" | Partial (the rest of FR-CFG-12 is Phase 4.1) |
| FR-CFG-13 / AT-CFG-07 | Every configuration change audited with before and after values and the acting Admin | One `config.changed` record per change (SD-36) | Partial ("any configuration change" includes Phase 4.1 settings) |
| FR-DATA-18 | Configuration versioned | Version increment and append-only history snapshots (SD-37) | Partial (the settled-record half, FR-CFG-15, is Phase 4) |
| FR-RBAC-15 / AT-RBAC-17 | Failed authentication rate-limited per account and per source address, and audited | Per-identifier and per-address limiter | Partial (login and its audit: Task 7) |
| NFR-SEC-8 | Rate limits on authentication, OTP and other listed endpoints | The limiter and its authentication and OTP scopes | Partial |
| NFR-SEC-9 | OTP request frequency limited; repeated failed verification locks for a cooling-off period | Request-frequency counter and the lockout primitive per (account, purpose) | Partial (OTPs: Task 6) |
| FR-TEAM-15l | Reset requests and verification rate-limited per account and per address | The reset scopes | Partial (Task 9) |

**Not in Task 4:** the rest of FR-CFG-12 (festival dates, coin rates and the other Phase 4.1 settings); FR-CFG-14 and FR-CFG-15 (settled records keep their configuration version; Phase 4); the endpoints that consume the limiter (Tasks 6, 7, 9); TB-46's 500 ms reset minimum (Task 9); Task 11's capability table (SD-35).

## 2. Existing foundations used (unchanged)

- `PlatformSettings` (Task 2): singleton (`CHECK id = 1`), `version >= 1`, every value `> 0`, staff inactivity shorter than participant inactivity (CHECKs); `updated_at`, `updated_by`.
- `PlatformSettingsHistory` (Task 2): `UNIQUE(version)`, reason not empty, append-only for the runtime role (SD-14).
- The audit service and its `config.changed` action (Task 1); its credential-key guard rejects metadata keys that look like credentials, and seven of the 19 setting names would trip it if used as keys (SD-36).
- Task 3: session authentication with CSRF, 401 for anonymous callers, the security-state gate, and the resolver-driven CSRF and URL walks, which cover the new route without changes.
- The error envelope and codes `VALIDATION_FAILED`, `FORBIDDEN`, `RATE_LIMITED`, `SERVER_ERROR`; DRF's `Throttled` already maps to 429 `RATE_LIMITED`. `apps.core.fields.StrictIntegerField` for integer input.
- The runtime role already has `UPDATE` on `festival_platformsettings` and `INSERT` (only) on the history table: no privilege change and no migration.

## 3. Architecture

| Part | Responsibility |
|---|---|
| `apps/festival/service.py` (T4-A) | `current_settings()`: one read of the singleton per call, no cross-request cache. `update_settings(changes, *, expected_version, actor, reason, correlation_id)`: in one transaction, lock the singleton (`SELECT … FOR UPDATE`), refuse a stale `expected_version` (SD-38) or a no-op (SD-43), validate (every value a positive integer; staff inactivity shorter than participant inactivity), apply the changes, increment `version`, set `updated_by` and `updated_at`, write one history row with full before and after snapshots (SD-37) and one `config.changed` audit record (SD-36), all committing or rolling back together |
| `apps/festival/serializers.py` (T4-B) | The `PATCH` payload: `version` (required), `reason` (required, not empty), any subset of the 19 settings as strict integers; unknown fields refused |
| `apps/festival/views.py`, `apps/festival/urls.py` (T4-B) | `GET` and `PATCH /api/admin/config`; `GET` returns `{ok, config, version}` |
| The Admin-role permission class (T4-B) | A minimal DRF permission: the signed-in account's role is Admin, read fresh per request; easily replaced by Task 11 (SD-35) |
| `apps/accounts/throttles.py` (T4-C) | `AttemptLimiter`: per-scope limits read from current settings; fixed windows aligned to the clock; atomic increments; `Retry-After` = seconds left in the window (SD-39); keys built from normalised, `salted_hmac`-hashed identifiers and client addresses (SD-41); 429 `RATE_LIMITED` with `Retry-After`; the store unavailable means 503 `SERVER_ERROR` (SD-40). The OTP request-frequency counter and the cooling-off lock per (account, purpose), independent of any OTP row so a resend cannot reset them (NFR-SEC-9) |
| Settings (T4-C) | `CACHES["default"]`: Redis from `TF_CACHE_URL` (database 1), required in production; tests use Django's in-memory cache (SD-42) |
| `config/urls.py` (T4-B) | The configuration routes included before the `/api` catch-all |

**Client address.** `REMOTE_ADDR` only, until the deployment's trusted-proxy configuration (OD-22, Phase 7). *Superseded 2026-12-09 by SD-89 (audit finding AUD-02): the trusted-proxy count `TF_TRUSTED_PROXY_COUNT` now selects the client address.*

## 4. Security threats and mitigations

| # | Threat | Mitigation | Test |
|---|---|---|---|
| T1 | A non-Admin changes configuration | Admin-role permission on both methods; the server decides (FR-RBAC-3) | AT-RBAC-01: Participant 403; every staff role 403; anonymous 401 |
| T2 | A change is not audited, or the audit is refused | One transaction for settings, history and audit; metadata shaped for the credential guard (SD-36) | All 19 settings audited; a forced failure leaves nothing written |
| T3 | Two Admins overwrite each other unseen | Row lock plus the expected `version` (SD-38) | Stale version → 409, nothing written; concurrent updates on two connections serialise |
| T4 | Settings that break the platform | Server validation plus the database CHECKs as a backstop | Non-positive values and staff ≥ participant refused; no upper bound is invented |
| T5 | Brute force of login, OTP or reset | Per-identifier and per-address limits; OTP cooling-off lock | Limits trip at the configured count; the lock survives an OTP resend |
| T6 | Personal data in the rate-limit store | Hashed keys (SD-41) | No raw email, SAP ID or Unique User ID in any key |
| T7 | Rate-limit store outage opens the gate | Fail closed with 503 (SD-40) | An unreachable Redis is refused, not allowed |
| T8 | A rate-limit counter race lets extra attempts through | Atomic increments | Concurrent increments counted exactly |

## 5. Checkpoints

| CP | Content | Tests and review gate |
|---|---|---|
| T4-A | The settings service (`current_settings`, `update_settings`); no HTTP | Version, history (full snapshots) and audit written together; rollback leaves nothing; validation and the database CHECKs; all 19 settings auditable under the unchanged credential guard; stale version and no-op refused with nothing written; concurrent updates serialise on two connections; runs as the runtime role. **Stop for review** |
| T4-B | The Admin configuration API, the Admin-role permission class, the route | AT-RBAC-01 against the real endpoint; every staff role refused; anonymous 401; Admin `GET` and `PATCH`; reason and version required; unknown and non-integer fields refused; 409 envelope for a stale version; CSRF and gate walks pass with the new route; a shortened session timeout applies at once (I-14). **Stop for review** |
| T4-C | Cache configuration, `AttemptLimiter`, the OTP request-frequency counter and cooling-off lock, fail-closed behaviour; the exact `.env` line for `TF_CACHE_URL` is given to the owner | Trips at the configured limit; resets in the next window; correct `Retry-After`; a changed limit applies immediately; the lock survives an OTP resend; normalised and hashed keys; atomic concurrent increments; Redis unavailable → 503; one integration test against the local Redis. **Stop for review** |
| T4-D | Documentation, final traceability and commit readiness | Full validation; file inventory; privacy review. **Stop for commit authorisation** |

## 6. Acceptance criteria

- Every Task 4 test passes on PostgreSQL 17 and the existing suite stays green; Ruff and formatting are clean; `makemigrations --check` reports no changes; `manage.py check` is clean; `srs_trace check` is OK.
- AT-RBAC-01 and FR-RBAC-3 are Tested only when their complete acceptance tests pass; FR-CFG-12, FR-CFG-13, AT-CFG-07, FR-DATA-18, FR-RBAC-15, AT-RBAC-17, NFR-SEC-8, NFR-SEC-9 and FR-TEAM-15l stay Partial (SD-44).

## 7. Files expected to change

| Kind | Files |
|---|---|
| New, production | `backend/apps/festival/service.py`, `serializers.py`, `views.py`, `urls.py`; `backend/apps/accounts/throttles.py`; the Admin-role permission class |
| Modified tracked configuration (SD-42) | `backend/config/urls.py`, `backend/config/settings/base.py`, `backend/config/settings/test.py`, `.env.example` |
| New, tests | `backend/tests/festival/test_config_service.py`, `backend/tests/festival/test_config_api.py`, `backend/tests/accounts/test_throttles.py` |
| Documentation | this plan; `docs/OPEN_DECISIONS.md`; `docs/REQUIREMENT_TRACEABILITY.md` (regenerated) |

## 8. What must not change

The SRS; Phase 0 documents; `phase-1/foundation` and `main`; the database roles and `core.0001`; every migration (none is added); the audit app and its credential-key guard; the `PlatformSettings` and `PlatformSettingsHistory` schemas and privileges; Task 3's session engine, authentication class, CSRF enforcement, gate, allowlists and decisions SD-23–SD-33; the Phase 2 master plan; the owner's local `.env`.
