# Comprehensive codebase audit: NMIMS TechFiesta'27 Admin Portal

**Date:** 2026-12-09 (11:11–11:40 IST)
**Type:** read-only, multi-agent, independent audit of the working tree on branch `phase-2/identity-security`. Most of the code under review is uncommitted.
**Companion report:** `docs/reviews/PROJECT-OWNER-ACCEPTANCE-PACKAGE.md`, which uses these findings.

> **Remediation update (2026-12-09, after this audit):** you decided P-7 and authorised AUD-02 to AUD-08. All eight (with AUD-22) are remediated and independently reviewed in two rounds; see **§21**. The backend tests written for them have **not been executed** (no database access was authorised). **Update (2026-12-09):** they have since been executed on isolated disposable services and pass (§21 note; acceptance package §17, re-confirmed by the final regression run in §18). **CP-Z is not accepted.** The findings below are kept as the audit recorded them, with a dated note on each remediated entry.

**Line-number convention:** line numbers are those the reviewing agent cited from the working tree. Uncommitted files may shift by a few lines. Symbols are given alongside so each finding can be located.

---

## 1. Executive summary

**Result: no CRITICAL defect was found.** The core security design holds under independent line-by-line review by eight specialists:
- a single deny-by-default security-state gate, proven by walks over the real URL resolver;
- CSRF enforced before authentication on every unsafe request, anonymous ones included;
- account-bound server-side sessions that are deleted, not hidden, on every trigger;
- HMAC-only credential storage, with credentials minted in the email worker;
- per-request evaluation of permission grants;
- an append-only audit log, enforced by both privileges and triggers;
- the active-Admin advisory lock, taken first at every membership-changing call site.

**Findings:** 1 HIGH, 7 MEDIUM, 40 LOW and 14 INFORMATIONAL, 62 in all (§17, §18).

**The HIGH finding (AUD-01):**
- Profile-change audit rows store before and after personal data (name, phone, email, SAP ID, campus) in an append-only table whose rows can never be updated.
- That conflicts with SRS NFR-PRIV-3, which requires audit records to be left pseudonymised when personal data is purged.
- It also contradicts the project's own `docs/design/SECURITY_ARCHITECTURE.md`.
- It is an interim committee choice (C-13, P-7) awaiting an owner decision. It becomes irreversible on the first production write.

**The MEDIUM findings:**

| ID | Finding |
|---|---|
| AUD-02 | Per-address rate limits use `REMOTE_ADDR`, so behind a load balancer they become one global bucket |
| AUD-03 | The Celery worker defaults to development settings, so emails are silently "sent" to the console with credentials in plain text |
| AUD-04 | Failure limits are checked before an attempt and counted after it, so concurrent requests exceed them |
| AUD-05 | The temporary-password dialog can be dismissed while its request is in flight, losing the one-time value |
| AUD-06 | Paged lists lose keyboard focus on page change (WCAG 2.4.3) |
| AUD-07 | The two-connection race suite is never run automatically |
| AUD-08 | Four traceability statuses are over-claimed as Tested |

**Execution evidence in this audit:**
- **Passed:** frontend tests 451/451; TypeScript typecheck; production build; `npm audit --omit=dev` (0); ruff; `manage.py check`; deploy check (W021 only); traceability check.
- **Not re-run, for safety:** the backend test suites (main and `tests_committed`). Both create a throwaway database on the shared PostgreSQL server, which this audit's rules forbid. The historical claims of 1691 and 59 passing are **NOT VERIFIED** here.

**Verdicts:** ACCEPT WITH CONDITIONS in every area (§19). No area receives a plain ACCEPT while AUD-01 is unresolved.

---

## 2. Repository state (verified 11:11 IST)

| Check | Result |
|---|---|
| Branch | `phase-2/identity-security` |
| HEAD | `f8bd108` (feat(auth): complete Phase 2 Task 3 session and security foundation) |
| Staged / modified / untracked / stashes | 0 / 24 / 222 / 0 (matches the historical claim) |
| Remote | `origin/main` only; nothing pushed from this branch |
| SRS sha256 | `4647b82694aec0b9712951711b60cbb397491d37de37a331dd07a7d7d8d6520e`, **matches** the baseline |
| Custom agents | 8 definitions in `.claude/agents/`, all invoked |
| Untracked, by area | `admin-portal/src` 94, `backend/apps` 45, `backend/tests` 45, `backend/tests_committed` 8, `docs/phase-2` 8, `.claude/agents` 8, `docs/phase-3` 1, `docs/phase-4` 1, `docs/reviews` 1, plus `admin-portal` configuration files |
| Modified (tracked) | `.env.example`, `docker-compose.yml`, `scripts/srs_trace.py`, settings (base/prod/test), `config/urls.py`, `core` (errors, exception_handler, views), `accounts` (managers, middleware), 5 test files, 6 docs including `docs/traceability/map.toml` |
| Ignored generated files | `.env`, `.remember/`, `.claude/settings.local.json`, `admin-portal/{dist,node_modules}/`, `backend/{.venv,.pytest_cache,.ruff_cache}/`, `__pycache__/` |
| Stray temporary or backup files | none found |
| Secrets in source | none found. `.env` is ignored and untracked; `.env.example` holds placeholders only (`TF_CREDENTIAL_HMAC_KEY=replace-me-…`); test settings use a labelled test-only HMAC key |
| Files that should be ignored | `.claude/agents/*.md` are untracked but **not** git-ignored, so they could be staged by accident (INFO AUD-52) |
| Path discrepancies in the audit brief | `docs/SECURITY_ARCHITECTURE.md` is actually `docs/design/SECURITY_ARCHITECTURE.md`; `api/CONVENTIONS.md` is actually `docs/api/CONVENTIONS.md` |
| Leftover per-run test databases (`test_techfiesta_<suffix>`) | **NOT VERIFIABLE**: checking needs database access |

---

## 3. Audit scope

**In scope:** everything implemented to date in the working tree.
- **Backend** (`backend/apps/{accounts,access,audit,core,festival,notifications}`, `backend/config`):
  - models, migrations (static), services, views, serializers, permissions, authentication, middleware, Celery tasks, management commands, settings;
  - the main suite under `backend/tests/` and the race suite under `backend/tests_committed/`.
- **Frontend:** the whole of `admin-portal/` (source, tests, Vite, TypeScript and npm configuration).
- **Docs:** API conventions, security architecture, the traceability tool and matrix, and the decision records.

**Out of scope:**
- Team A's repository: not read.
- Production systems: none exist.
- Any database: forbidden.

---

## 4. Methodology

1. **Integrity check.** Orchestrator: git state, SRS hash, agent registry, secrets grep, ignored and stray files.
2. **Wave 1 (parallel, independent).** Ten specialist reviews, each restricted to read-only inspection: no edits, no tests, no database, no network.
3. **Orchestrator verification.** I re-read the code for every finding rated MEDIUM or higher, and for selected LOW ones, before accepting it:
   - verified directly: ORCH-1, BE-1, BE-2, ARC-1, ARC-9, SEC-3, DB-1 (precondition) and the email-index finding.
4. **Wave 2 (challenge).** The code reviewer independently challenged the architect's conclusions and verified 11 MEDIUM findings from other reviewers. It confirmed 15 items, partly confirmed 4, and disputed 1 (INT-1). Severities were adjusted where the evidence warranted it.
5. **Safe execution only.** Only commands whose behaviour could be shown not to touch a database were run:
   - `manage.py check`: the custom checks and `AppConfig.ready()` were read first; none opens a connection.
   - The deploy check used placeholder, non-secret environment values on the command line only.
   - The frontend build wrote to a scratch directory outside the repository.
   - `npm audit` queries the registry; it installs nothing.
6. **Disagreements are preserved, not averaged** (§17 notes).

---

## 5. Agent assignments

| Agent | Model | Scope | Output IDs |
|---|---|---|---|
| security-auditor | Opus | Full backend and frontend security: authentication, authorization, web security, data protection, the 10 required questions, security-sensitive rulings | SEC-1..5 |
| database-engineer | Opus | Static database and concurrency: lock-order table across every service, constraints, idempotency, audit writes, race tests | DB-1..4 |
| backend-engineer | Sonnet | Django implementation, business logic, ORM, performance, Python dependencies and configuration | BE-1..7 |
| frontend-engineer | Sonnet | All of `admin-portal/` | FE-1..10 |
| qa-engineer | Sonnet | Test quality, isolation, flakiness, historical-defect regression guards, over-claiming markers | QA-1..10 |
| integration-engineer | Sonnet | Endpoint matrix: backend vs CONVENTIONS vs SRS §15 vs frontend consumers | INT-1..8 |
| code-reviewer | Opus | Wave 1: independent line-by-line review of the highest-risk paths. Wave 2: challenge of the architect and verification of MEDIUM findings | CR-1..6, PR-1..8 |
| architect (×3) | Opus | (A) architecture and traceability verification (35-item sample); (B) committee-ruling register; (C) open-decision register and Phase 4 graph | ARC-1..9, decision register, OD register |

The B and C outputs feed the acceptance package.

---

## 6. Files and modules inspected

**Backend, read in full by at least one agent:**
- `config/{settings/*,urls,celery,wsgi,asgi,env}.py`
- `apps/core/{errors,exception_handler,views,middleware,cache,pagination,logging,checks,responses}.py`
- every module in `apps/accounts/`:
  - `models`, `managers`, `middleware`, `authentication`, `sessions`, `session_store`, `throttles`, `identifiers`, `admin_set`, `credentials`, `passwords`, `storage`, `integrity`, `serializers`, `views`, `urls`
  - all of `services/*`
  - the `create_first_admin` command
- `apps/access/*`
- `apps/audit/{models,service,actions,selectors,serializers,export,csv_export,views}.py` and the migration that creates the audit trigger
- `apps/notifications/{service,models,templates,tasks}.py`
- `apps/festival/{models,service,serializers,views}.py`
- migrations for accounts (0002, 0003), audit, core, festival, access and notifications, read as source

**Backend tests:**
- `tests/conftest.py`
- `tests/security/*`: credential sweep, enumeration, route registry, session trigger walk, gate, API authentication
- selected files in `tests/accounts`, `tests/access`, `tests/audit`, `tests/festival`, `tests/core`
- `tests_committed/{race,conftest,test_credential_email_worker_races,test_grant_concurrency}.py`, plus every test name in `tests_committed`

**Frontend, read in full:**
- `src/App.tsx`, `main.tsx`
- `src/auth/*`, `src/api/*`
- every component and hook
- every page: Login, Home, MyActivity, accounts, approvals, audit, permissions, settings, public, restricted, dev
- the scanner components and CSS
- `package.json`, `.npmrc`, `vite.config.ts`, `tsconfig*.json`, `index.html`, `README.md`, `scripts/check-bundle.mjs`, `src/test/setup.ts`
- selected tests: security scan, `safeNext`, `App`, credentials, grants, `fetchMock`

**Docs and tooling:**
- `docs/api/CONVENTIONS.md`, `docs/design/SECURITY_ARCHITECTURE.md`, `docs/ARCHITECTURE.md`
- `docs/OPEN_DECISIONS.md`, `docs/REQUIREMENT_TRACEABILITY.md`, `scripts/srs_trace.py`
- `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md`
- the plans for Phase 2 Tasks 10–13, Phase 3 and Phase 4.1
- SRS sections §2, §6, §15, the NFR sections, and the acceptance-test rows

**NOT REVIEWED:**

| Area | Status |
|---|---|
| Body of each of the ~221 frontend test cases | Counted and executed; only selected files read |
| Most of `tests/accounts`, `tests/notifications`, `tests/core` bodies | Spot-checked only |
| Remaining `tests_committed` bodies (`test_first_admin_concurrency`, `test_admin_set_concurrency`, `test_force_reset_races`, `test_profile_concurrency`) | Names only |
| SQL of the privilege-reconciliation helper (`core/db/privileges.py`) | Not reviewed |
| `docker/`, `Dockerfile.dev` | Not reviewed |
| Real-browser behaviour, camera, responsive layout | Not possible statically |
| Runtime behaviour of the backend | Not possible: no database |

---

## 7. Backend findings

Full entries are in the defect register (§17). Summary:

**Confirmed:**
- **AUD-03 (MEDIUM):** the Celery application defaults to development settings.
- **AUD-04 (MEDIUM):** failure limits are checked before the attempt and counted after it.
- **AUD-16 (LOW):** expiry-sweep cost grows with history.
- **AUD-17 (LOW):** a missing ID-document file returns 500, not 404.
- **AUD-18 (LOW):** `issue_unique_user_id` ignores the conditional update's row count.
- **AUD-19 (LOW):** side effects inside serializer validation.
- **AUD-20 (LOW):** approval and rejection emails render state at send time.
- **AUD-21 (LOW):** settings values can overflow `datetime`.

**Strengths verified:**
- **Thin views:** no view holds a transaction or an ORM write. Services own transactions and write audit rows inside them.
- **Single password writer:** `passwords.py`, plus the tested account-creation exception.
- **Consistent expiry boundaries:** an item is expired when `expires_at <= now`; a session is live when `now - last_activity < timeout`.
- **Integrity mapping by constraint name:** constraint names match the migrations.

**Maintainability:**
- **Dead code** (INFO AUD-56): `Capability.CREATE_STAFF_ACCOUNT`, `credentials.temporary_password_expired` and `live_temporary_password` (tests still exercise them, so FR-RBAC-14g appears covered by a path no endpoint uses), `audit.service.record_correction` (no caller), and `sessions.kind_for`.
- **Duplicated helpers:** `_valid` twice, `_subject` three times.
- **Inconsistent permission classes:** `IsAdmin` remains on two views while everything else uses capabilities.

---

## 8. Frontend findings

**Confirmed:**
- **AUD-05 (MEDIUM):** the temporary-password dialog can be dismissed while its request is in flight.
- **AUD-06 (MEDIUM):** paged lists lose focus on page change.
- **LOW:**
  - AUD-22: Esc discards the shown temporary password.
  - AUD-23: `Retry-After` parsing edge cases; the countdown is duplicated in Login.
  - AUD-24: self-targeting actions are shown, e.g. an Admin suspending themselves.
  - AUD-25: the current-password field is cleared on every failure.
  - AUD-26: toast timers are not cleaned up.
  - AUD-27: no fetch timeout, so a hung request shows "Loading…" forever.

**Verified sound:**
- The `AuthProvider` generation counter.
- Object-URL revocation.
- `QrScanner`: a session counter; tracks stopped on unmount, when the page is hidden and on `onended`; correct handling of a late permission resolution.
- CSRF read fresh from the cookie, with no web storage.
- Type assertions are limited to guarded casts.
- No `any`, no `dangerouslySetInnerHTML`, no non-null `!`.

**Configuration:**
- Exact pins, `ignore-scripts`, all 214 lockfile URLs on `registry.npmjs.org`.
- Loopback-only dev server, with `fs.allow` widened only in test mode.
- `check:bundle` does not rebuild first, so it can pass on a stale `dist/` (INFO AUD-53).
- No ESLint or `react-hooks` lint (INFO AUD-54).
- Test types are included in the app's tsconfig scope (INFO).

---

## 9. Security findings

**Answers to the ten required questions (security auditor, cross-checked by the code reviewer and database engineer):**

| # | Question | Answer |
|---|---|---|
| 1 | Can a lower-privileged user reach an Admin operation? | **No** under normal sequencing. Capability classes plus scope checks in services (Event Coordinator: Volunteers only and setup links only; the grant matrix). Exception: an in-flight request after the actor's demotion (AUD-30) |
| 2 | Can permission revocation leave access active? | **No** for later requests: revocation deletes the holder's sessions and grants are evaluated per request. An in-flight request can complete (AUD-30). Grants revive on reinstatement (AUD-43, an owner question) |
| 3 | Can expired grants authorize requests? | **No.** `selectors.live_q` requires `expires_at > now` |
| 4 | Can revoked credentials be reused? | **Generally no:** credentials are superseded, consumed or invalidated. Exception: the reset-token race (AUD-28) can leave a live reset token after a reset |
| 5 | Can forced password change be bypassed? | **The gate cannot.** But a `MUST_CHANGE_PASSWORD` user can use the emailed reset to keep the Admin-known temporary password (AUD-29) |
| 6 | Can account existence be inferred? | Signup: yes, by design (FR-TEAM-7). Login: only pending-setup staff (AT-ACC-37), plus linking of identifiers through the shared per-account limiter keys (AUD-44). Resend: by timing only (recorded gap C-19). Reset: no (500 ms floor). Profile: yes, for a signed-in participant who knows the password (P-8). Setup: no. Account ids: grantors can tell from 404 vs 403 (AUD-45) |
| 7 | Can CSRF protection be bypassed? | **No path found.** Enforced before authentication on every unsafe request; walk-tested with no-side-effect assertions. The GET audit export is a known side-effecting GET (AUD-49, recorded debt) |
| 8 | Can an open redirect be exploited? | **No.** `safeNext` survived repeated bypass attempts (dot segments, encodings, backslashes, Unicode); the backend issues no redirects |
| 9 | Can concurrent requests bypass invariants? | **Last Admin:** holds (advisory lock plus a fresh count). **One live grant:** holds (target row lock), but has no race test (AUD-37). **OTP single use:** holds (conditional updates). **Rate limits:** can be exceeded (AUD-04) |
| 10 | Can credentials leak through logs or errors? | **None found.** The temporary password and reset token are returned once with `no-store`; a redaction filter covers logging handlers; audit metadata refuses credential-like keys; 500s are generic; `EmailLog` stores no bodies. **Exception:** a production worker on development settings prints emails, credentials included, to stdout, bypassing the redaction filter (AUD-03) |

**Confirmed security findings:**

| Severity | IDs |
|---|---|
| MEDIUM | AUD-02, AUD-04 |
| LOW | AUD-28 (reset-token race), AUD-29 (forced change kept through reset), AUD-30 (stale actor authority), AUD-31 (no `WWW-Authenticate` on the gate's 401) |

The privacy design defect **AUD-01 (HIGH)** is listed under SRS compliance (§15), because its root is a conflict with NFR-PRIV-3.

**Recorded security debt, verified in code** (severity agreed):
- OD-41: activation does not end other sessions.
- OD-42: no notice to the old address.
- C-19: resend timing.
- The GET export has no rate limit.
- Audit `created_at` is trusted.
- Credential-sweep blind spots (`RequestFactory`, `AsyncClient`, secrets under 8 characters).

**Potential risks** (owner decisions or deployment; §17 "risks"):
- NMIMS signup is self-declared, allowing SAP-ID squatting.
- Unverified accounts never expire.
- Multipart bodies are parsed before the size limit.
- The admin set can be left with no usable Admin: an Admin whose temporary password has expired still counts as active.
- The setup token travels in the query string.
- `SECURE_PROXY_SSL_HEADER` trusts the client unless the load balancer overwrites it.
- Admin-to-Admin temporary-password takeover is inherent in FR-RBAC-14e.
- Resend has no per-address limit.

---

## 10. Database and concurrency findings

**Lock-order table:** by the database engineer, summarised. Full table in the agent output.

| Operation | Lock order |
|---|---|
| Changes to the active-Admin set | Advisory lock → account `FOR UPDATE` → tokens / EmailLog → audit |
| Grant and revoke | Both accounts in primary-key order (target `FOR UPDATE`, actor `FOR SHARE`) → grants → sessions → audit |
| Expiry sweep | Its own advisory lock → holders `FOR KEY SHARE SKIP LOCKED` → grants `SKIP LOCKED` → audit |
| Email worker | Account `FOR NO KEY UPDATE SKIP LOCKED` → EmailLog → credential mint; SMTP is sent inside the transaction (SD-86, known) |
| **Exceptions** | `force_reset` takes no advisory lock (AUD-32). `verify_reset` locks the token before the account (AUD-28) |

Pairwise analysis found exactly two cycles: AUD-32 and AUD-28 (c). Both fail safe: PostgreSQL detects the deadlock, the transaction rolls back cleanly, and the user gets a 500.

**Confirmed (LOW):**

| ID | Finding |
|---|---|
| AUD-32 | Cross-Admin force-reset deadlock |
| AUD-28 | Reset-token race: post-reset live token; double-submit 500; deadlock |
| AUD-30 | Actor not re-read under lock |
| AUD-33 | `EmailOtp.attempt_count` is incremented but never read, so there is no database backstop to the Redis lockout |
| AUD-34 | Case-insensitive email lookups cannot use the case-insensitive unique index (performance) |

On AUD-34: the unique index is on `LOWER(email)`, but the nine `email__iexact` lookups compile to `UPPER(email::text)`.

**Verified with no gap:**
- The last-Admin invariant.
- Every credential mint happens under the account lock, except the reset token.
- Partial unique indexes match the supersede paths.
- The audit log is append-only: trigger, REVOKE in the migration, and post-migrate reconciliation.
- Integrity constraint names.

**Known:**
- SMTP sent inside a row lock (SD-64/86).
- TB-66 (lock and statement timeouts, 40P01 retry) is unapproved.

---

## 11. API integration findings

**Verified sound:**
- **Routes:** 30 named routes plus the `/api` catch-all; every SRS §15.2 and §15.4a endpoint within Phase 2 scope exists.
- **Error codes:** the 52 codes match across `core/errors.py`, `docs/api/CONVENTIONS.md` §3.2 and the frontend's `errors.ts`.
- **Settings:** the 19 configuration keys match.
- **CSRF:** the `csrftoken` cookie, the `X-CSRFToken` header, the `/me` bootstrap and the failure message agree on both sides.

**Confirmed:**

| Severity | ID | Finding |
|---|---|---|
| LOW | AUD-35 | Some errors on `/api/auth/*` lack `error` / `field`: HTTPS refusal, `bad_request`, `server_error` |
| LOW | AUD-36 | Dead 409 branch in the frontend's `presentError` |
| LOW | AUD-38 | Input strictness differs between endpoints (naive datetime accepted for grants; numeric strings accepted for ids; unknown list filters ignored on accounts but refused on audit) |
| LOW | AUD-39 | A SideQuest Manager has `GRANT_PROCTOR` but no account-lookup route; becomes MEDIUM when Proctor goes live in 4.8 |
| INFO | AUD-57 | The timestamp offset differs by endpoint (UTC vs Asia/Kolkata). Both are documented, and FR-API-8 only requires an offset. The integration engineer rated it MEDIUM; the code reviewer disputed it |
| INFO | AUD-58 | `WWW-Authenticate` is on every 401 except the gate's (pairs with AUD-31) |
| INFO | AUD-59 | Pagination edge behaviour is undocumented |
| INFO | AUD-60 | Implemented staff endpoints not listed in SRS §15.4a; Team B shapes, not owner-ratified |

**NOT VERIFIED:** live integration against a running backend. No live run happened in any session; this is owner-only.

---

## 12. Test quality findings

**Historical-defect regression guards:**

| Defect | Guarded? | Evidence |
|---|---|---|
| CSS security scan reading empty text | **Guarded** | `vite.config.ts` `test.css.include`; `security.scan.test.ts` asserts every stylesheet is non-empty. No planted-`url(` positive control |
| Credential sweep silently skipping the database | **Guarded** | `conftest.py` hook; `pytester` cases `database_leak` and `clean_no_database`; column-classification drift test |
| Resend account enumeration | **Guarded** | `test_enumeration.py`: 8 states, plus real-signup cases (resend only) |
| Email worker races | **Guarded, manual run only** | `tests_committed/test_credential_email_worker_races.py` (deterministic pauses) |
| Grant-handling deadlocks | **Guarded, manual run only** | `test_grant_concurrency.py`: deterministic barrier tests plus probabilistic free-run tests |
| Time-zone-dependent grant expiry | **Partial** (AUD-40) | The time zone is not pinned in Vitest, so a local-offset regression passes on an IST machine |
| Open redirect via `next` | **Guarded** | 38 `safeNext` cases plus 11 hostile values through the real login flow |
| Setup-token scrubbing | **Guarded** | A layout-effect spy records the URL on every commit; StrictMode, case and trailing-slash variants |
| Audit 500 (`OverflowError`) | **Partial** (AUD-41) | A weak `(200, 400)` assertion on `from`; no offset variants |

**Confirmed test defects:**
- **MEDIUM**
  - AUD-07: `tests_committed` is never run automatically; no CI configuration found.
- **LOW**
  - AUD-40, AUD-41 (above).
  - AUD-42: AT-ACC-16's "not monotonic" assertion is vacuous (`or` should be `and`).
  - AUD-46: committing multi-connection tests live in `tests/` instead of `tests_committed/`.
  - AUD-47: AT-ACC-22 is a wall-clock timing test, plus a source-text assertion.
  - AUD-48: the credential sweep is not active in `tests_committed`.
  - AUD-50: a Redis integration test needs `TF_REDIS_URL` and uses the developer's Redis database 1.
  - AUD-51: AT-SEC-01 and AT-ACC-14 (NFR-SEC-1) markers over-claim on unit-level evidence.
- **INFO**
  - `fetchMock` does not check that a declared route was actually called.

**Not verified here:** whether the backend suites pass today. They were not executed in this audit.

---

## 13. Performance findings

| ID | Severity | Finding |
|---|---|---|
| AUD-16 | LOW | The expiry sweep rescans every historical lapsed grant each minute, with no `(target_type, target_id)` audit index. Row counts are small today (staff-only grants) |
| AUD-34 | LOW | Email lookups (login, resolve, signup, profile) cannot use the case-insensitive unique index, so they scan sequentially |
| ARC-6 / BE | INFO | Each signed-in request reads the session, settings and account, and updates the session; `current_settings()` runs about six times per login. Recommendation: memoise per request |
| ARC-7 | INFO | The audit export holds up to 50,001 rows plus the CSV in memory, synchronously. The audit list runs `COUNT(*)` per page. No archival plan. Revisit before Phase 4.4 |
| Frontend | INFO | Bundle is 302.75 kB of JavaScript (94.61 kB gzip) with no code splitting. Acceptable at this size |

---

## 14. Dependency and configuration findings

**Python:**
- `pyproject.toml` has lower bounds only, but `uv.lock` pins Django 5.2.20, DRF 3.18.3, Celery 5.7.0, redis 8.2.0, psycopg 3.3.9 and argon2-cffi 25.1.0.
- `redis` is imported directly but declared only transitively (INFO).
- No `pip-audit` or equivalent: Python dependency vulnerability status is **NOT VERIFIED**.

**Node:**
- Exact pins (react 19.2.9, react-router 7.18.7, vite 7.3.8, vitest 3.2.7, TypeScript 5.9.3).
- `npm audit --omit=dev`: **0**.
- `npm audit` including dev dependencies: **3 advisories (2 critical, 1 moderate)** in the Vitest toolchain (tinypool, `@vitest/mocker`). These are dev-only and accepted under ruling C-23, but its "revisit at P3-E" condition has no recorded outcome.

**Configuration:**
- **AUD-03:** `config/celery.py` defaults to `config.settings.dev`, while WSGI and ASGI default to prod.
- **AUD-02:** client address comes from `REMOTE_ADDR` only.
- Prod settings require `TF_CACHE_URL`, `TF_CREDENTIAL_HMAC_KEY`, `TF_SETUP_LINK_BASE_URL` and `TF_PRIVATE_MEDIA_ROOT`, and set HSTS, Secure cookies and the proxy SSL header.
- Deploy check: only W021 (HSTS preload, OD-04).

**Deployment gaps** (risks, Phase 7):
- No production WSGI server, static-file handling or production Dockerfile.
- `env.py` does not validate the strength of `DJANGO_SECRET_KEY` or that `DJANGO_ALLOWED_HOSTS` is non-empty.
- No request-body size limit before the multipart parse.
- A plain-HTTP health probe is refused by `RejectInsecureRequestMiddleware` unless the load balancer sets `X-Forwarded-Proto`.
- No production logging override.

---

## 15. SRS compliance findings

| ID | Severity | Finding | Requirement |
|---|---|---|---|
| AUD-01 | **HIGH** | Personal data is stored in immutable audit metadata (profile changes) | NFR-PRIV-3, FR-AUD-3 |
| AUD-08 | MEDIUM | Four over-claimed statuses (§16, traceability) | Matrix accuracy |
| AUD-29 | LOW | A forced password change can be satisfied with the same Admin-known password via reset | FR-RBAC-14i |
| PR-1 (owner question, N-2) | — | Admin credential issue moves an account out of `FORCE_PASSWORD_RESET`, although OD-30 says only the reset flow clears it | OD-30 |
| PR-2 (owner question, N-3) | — | An expired temporary password: FR-RBAC-14g requires "fresh issuance", but self-service reset is allowed | FR-RBAC-14g vs 14k |
| Interpretations not owner-ratified | — | C-9 (departs from the literal FR-RBAC-14d); OD-30 (b) narrows FR-RBAC-14p; OD-11 extends FR-RBAC-2 | Errata list (OD-24) |
| SRS gaps needing owner rules | — | NMIMS "college email" has no domain rule (N-4); no expiry for unverified accounts (N-5) | FR-TEAM-3, NFR-PRIV-3 |

---

## 16. Documentation findings

- **AUD-08, traceability over-claims (MEDIUM).** Confirmed by the architect and the code reviewer:

  | Item | Matrix | Correct | Why |
  |---|---|---|---|
  | FR-TEAM-3 | Tested | Partial | Only AT-ACC-08 (SAP ID digits) counts; the Admin-maintained campus list does not exist until 4.1 |
  | FR-TEAM-18 | Tested | Partial | Only AT-ACC-15 (stable after an email change); "displayed on the dashboard" and "safe to share" are unproven |
  | AT-RBAC-20 | Tested | Partial | The test asserts `scope is None`; the AT requires "with scope" |
  | AT-SEC-07 | Tested | Note | Its own test says "ID documents only". Disputed: the code reviewer would note rather than downgrade |

- **The tool that produced them** (ARC-4, LOW):
  - a `test_AT_*` name counts as full scope even under an infrastructure marker;
  - `HELD_PARTIAL` cannot hold an acceptance test;
  - `tests_committed` is never scanned;
  - non-SRS-shaped marker ids such as `"OD-28"` are ignored silently.

  Claim (c), that unknown SRS-shaped ids are dropped, was **disputed and found false** by the code reviewer: they are reported.
- **The traceability sample** (35 items) otherwise held. 30 justified; 8 statuses rest on committee rulings the owner has not ratified (listed in the acceptance package §11).
- **Doc–code drift** (AUD-55, LOW):
  - `docs/ARCHITECTURE.md` §4 dependency table is contradicted by the actual imports (ARC-2): no runtime defect, but update §4.
  - `docs/ARCHITECTURE.md` header still says "Phase 1".
  - `SECURITY_ARCHITECTURE.md` §3 claims a test proves AT-AUD-03; no test cites it.
  - `SECURITY_ARCHITECTURE.md` L75/L83 are contradicted by AUD-01.
  - Ruling-text mismatches M-1 to M-7 (acceptance package §3.1).
  - `PHASE-2-CLOSE-REPORT.md` §5 omits C-25 from the ratification list.
  - The master plan (`~/.claude/plans/…`) is not in the repository, so CP-0 decisions are checkable only through `OPEN_DECISIONS.md`.
- **Accurate:** `CONVENTIONS.md` matches the code for every endpoint the integration engineer compared (apart from AUD-35 and AUD-58). The admin-portal README matches its configuration.

---

## 17. Complete defect register

**Format:** ID | severity | component | location | evidence → failure scenario → impact | SRS | existing tests | recommended correction | phase blocked | reviewers | confidence.

**Original IDs:**

| Prefix | Reviewer |
|---|---|
| SEC | security-auditor |
| DB | database-engineer |
| BE | backend-engineer |
| FE | frontend-engineer |
| QA | qa-engineer |
| INT | integration-engineer |
| CR / PR | code-reviewer |
| ARC | architect |
| ORCH | orchestrator |

### HIGH

**AUD-01 | HIGH | audit / accounts (privacy)**
- **Remediated 2026-12-09 (§21.2):** your decision P-7 (b), field names only (SD-88). Profile audit rows hold no personal value, old or new. Backend tests written, not yet executed.
- **Location:** `backend/apps/accounts/services/profile.py`: `_apply_direct` (about L157–201) and the email/SAP confirmation (about L345–351).
- **Evidence:** profile-change audit metadata holds `{"field","before","after"}` for name, phone, programme, year, campus, email and SAP ID.
- **Failure scenario:**
  - The audit table is append-only for every role (FR-AUD-3; TB-49 trigger).
  - When NFR-PRIV-3 purges a participant ("audit records intact in pseudonymised form … personal fields cleared"), these values cannot be cleared.
  - They also flow into the admin CSV export.
- **Impact:** guaranteed non-compliance with NFR-PRIV-3 for every participant who edits a profile. It contradicts `docs/design/SECURITY_ARCHITECTURE.md` L75 ("IDs and non-personal facts only") and L83. It is irreversible once real data is written.
- **Status:** KNOWN as committee interim C-13 P-7 / OD-38. The committee's rationale cited NFR-PRIV-1 and missed NFR-PRIV-3.
- **Other writers:** no other `record(metadata=…)` call site writes personal data (verified by the code reviewer). Two related policy items:
  - free-text `reason` columns may contain Admin-entered personal data;
  - `previous_document` is a storage reference that the purge design must cover.
- **SRS:** NFR-PRIV-3, FR-AUD-3, FR-TEAM-52.
- **Tests:** the profile tests assert the values are present (they pin the defect).
- **Correction (owner decides P-7):** (b) field names only, or (c, a proposal) values kept in a purgeable side table referenced by id. Decide **before the first production write**.
- **Blocks:** CP-Z, and production go-live.
- **Reviewers:** architect (HIGH); code reviewer (wave 2: HIGH, as a pre-production gate); orchestrator verified.
- **Confidence:** high.

### MEDIUM

**AUD-02 | MEDIUM | rate limiting / audit (deployment)**
- **Remediated 2026-12-09 (§21.3):** `TF_TRUSTED_PROXY_COUNT`, right-most-N `X-Forwarded-For`, required in production (SD-89). Backend tests written, not yet executed.
- **Location:** `backend/apps/audit/service.py:54-56` `client_address` returns `REMOTE_ADDR`; `config/settings/prod.py` assumes a TLS-terminating load balancer.
- **Failure scenario:** behind the load balancer, every client shares one address, so the per-address limits become global:
  - 100 failed logins in 15 minutes locks sign-in for everyone;
  - 30 reset requests blocks resets for everyone;
  - 50 signups per hour blocks all signups during the festival surge.
- **Impact:** availability, and FR-AUD-2's `source_address` records the balancer's address.
- **Status:** KNOWN-planned only in master plan §5.9 and `TASK-4-IMPLEMENTATION-PLAN.md:72` (OD-22); absent from the OPEN_DECISIONS debt list.
- **SRS:** FR-RBAC-15, FR-TEAM-15l, NFR-SEC-8, FR-AUD-2.
- **Tests:** `tests/audit/test_audit_service.py` asserts `REMOTE_ADDR` only.
- **Correction:** a trusted-proxy hop count, parsing `X-Forwarded-For` from the right; never trust the raw header.
- **Blocks:** Phase 7 go-live.
- **Reviewers:** SEC-1, BE-1, CR PR-3; orchestrator verified.
- **Confidence:** high (impact depends on the deployment).

**AUD-03 | MEDIUM | configuration / email**
- **Remediated 2026-12-09 (§21.3):** no settings default; WSGI, ASGI, worker and beat fail at startup without `DJANGO_SETTINGS_MODULE`. `manage.py` default remains a runbook item. Backend tests written, not yet executed.
- **Location:** `backend/config/celery.py:12-13` `os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")`. `wsgi.py` and `asgi.py` default to prod; the email backend in `base.py` is the console backend.
- **Failure scenario:** a production worker or beat process started without the variable:
  - runs development settings (`DEBUG=True`);
  - the console backend's `send()` succeeds, so `EmailLog` rows are marked SENT although nothing is delivered;
  - OTPs and setup links are written to stdout, outside the logging redaction filter.
- **Impact:** a silent total email outage, plus credentials in process output (NFR-SEC-4).
- **SRS:** FR-CNT-12/14, NFR-SEC-4.
- **Tests:** `tests/core/test_celery.py` does not cover the default.
- **Correction:** require the variable explicitly (fail if it is missing) or default to prod.
- **Blocks:** Phase 7.
- **Reviewers:** BE-2; code reviewer confirmed; orchestrator verified.
- **Confidence:** high.

**AUD-04 | MEDIUM | rate limiting / OTP lockout**
- **Remediated 2026-12-09 (§21.3):** atomic reservation at every call site; lock re-checked after counting. The `attempt_count` backstop (with AUD-33) was **not** authorised and remains open. Backend tests written, not yet executed.
- **Location:**
  - `services/login.py` (check at about L59-63, count after the Argon2 check);
  - `credentials.verify_otp` (`lockout.enforce()` before the row lock, `record_failure()` after commit);
  - `check_otp`, `password.change_password`, `profile.update_profile`, `approval.reapplication_candidate`;
  - `throttles.AttemptLimiter.check` is a plain read;
  - `EmailOtp.attempt_count` is incremented but never read.
- **Failure scenario:** N concurrent wrong-password or wrong-OTP requests all pass the check before any failure is counted. Guesses per window ≈ max(limit, server concurrency). Redis eviction silently lifts lockouts, with no database backstop.
- **Impact:** the FR-RBAC-15 per-account limit and the NFR-SEC-9 cooling-off are soft.
- **SRS:** FR-RBAC-15, NFR-SEC-8, NFR-SEC-9, FR-TEAM-15l.
- **Tests:** `test_throttles.py::test_concurrent_increments_are_counted_exactly` (atomic increments only); no burst test.
- **Correction:** reserve the attempt first (atomic increment, refund on success); enforce `attempt_count` under the OTP row lock; add a two-thread test. **Required before Phase 4 adds brute-forceable codes** (4.12 redemption code, 4.6 team lookup).
- **Reviewers:** CR-1 (MEDIUM), BE-3 (MEDIUM), SEC-2 (LOW), DB-4 (LOW). **Severity disagreement preserved:** the security and database reviewers rated it LOW because the excess is bounded by concurrency.
- **Confidence:** high on the mechanism.

**AUD-05 | MEDIUM | frontend / credential handling**
- **Remediated 2026-12-09 (§21.3), with AUD-22:** busy-guarded dialog; Esc and backdrop refused while busy or while the password is shown; re-open on a forced native close. Frontend tests executed (470/470). A manual Chrome check is outstanding.
- **Location:**
  - `admin-portal/src/pages/accounts/StaffAccounts.tsx` (`onClose={closeDialogue}`; `secretShown` false until the result arrives);
  - `AccountForms.tsx` (Cancel never disabled while busy);
  - `Dialog.tsx` (Escape closes unconditionally).
- **Failure scenario:** the Admin issues a temporary password, then presses Esc, Cancel or the backdrop while the POST is in flight. The server rotates the password, ends the target's sessions and sets `MUST_CHANGE_PASSWORD`, but the one-time value is never shown. The same applies to suspend, role change and force reset (row state goes stale; repeat actions likely).
- **Impact:** the credential is lost and must be reissued (FR-RBAC-14h, shown once).
- **SRS:** FR-RBAC-14h.
- **Tests:** none for dismissal while busy.
- **Correction:** lift `busy` up and guard `onClose` as `DecisionForm` already does; disable Cancel while busy.
- **Blocks:** Phase 3 acceptance.
- **Reviewers:** FE-1; code reviewer confirmed (MEDIUM for the credential dialog, LOW for the others).
- **Confidence:** high.

**AUD-06 | MEDIUM | frontend accessibility**
- **Remediated 2026-12-09 (§21.3):** quiet paging in all five lists; focus to "Page N of M" at the first and last page. Frontend tests executed (470/470). A manual browser and screen-reader check is outstanding.
- **Location:** `StaffAccounts.tsx` (`onPage` sets `quiet=false` → loading state unmounts `DataTable` and `Pagination`); the same pattern per the frontend engineer in `AuditLog.tsx`, `MyActivity.tsx`, `ExternalApprovals.tsx`, `Grants.tsx`.
- **Failure scenario:** a keyboard or screen-reader user presses Next; focus falls to `<body>`.
- **Impact:** fails WCAG 2.4.3; the plan targets WCAG 2.2 AA (plan §9).
- **Tests:** none.
- **Correction:** keep the table mounted on page change (the `quiet` path), or focus the caption or heading after load.
- **Blocks:** Phase 3 acceptance.
- **Reviewers:** FE-2; code reviewer confirmed for StaffAccounts (rated LOW–MEDIUM); the other lists were not re-verified.
- **Confidence:** high.

**AUD-07 | MEDIUM | test process**
- **Remediated 2026-12-09 (§21.3):** `.github/workflows/ci.yml` runs both suites, with the race suite as its own step. **Not verified:** it has never run (needs a push).
- **Location:** `backend/pyproject.toml` `testpaths=["tests"]`; no CI configuration in the repository.
- **Evidence:** `tests_committed` (the email-worker, grant-deadlock, first-Admin and admin-set races) is excluded from the default run, and nothing runs it automatically.
- **Failure scenario:** a race regression ships while `pytest` stays green.
- **SRS:** NFR-SEC-2, FR-RBAC-14c/14d (guards).
- **Correction:** a mandatory second command in a gate script or CI; the race suite as part of acceptance.
- **Blocks:** CP-Z evidence quality.
- **Reviewer:** QA-2.
- **Confidence:** high that no automation exists in the repository (an external pipeline was not visible).

**AUD-08 | MEDIUM | traceability accuracy**
- **Remediated 2026-12-09 (§21.3):** FR-TEAM-3, FR-TEAM-18 and AT-RBAC-20 held at Partial; `srs_trace check` executed: OK, 82 / 44 / 526. The infrastructure-marker override (ARC-4) was not done.
- **Location:** `docs/REQUIREMENT_TRACEABILITY.md` (generated); `scripts/srs_trace.py` status rules (about L543-549, L571, L606-611).
- **Evidence:** FR-TEAM-3, FR-TEAM-18 and AT-RBAC-20 are over-claimed as Tested; AT-SEC-07 is borderline (see §16).
- **Impact:** acceptance decisions rest on a matrix that overstates coverage by four items. The historical "84 Tested" should be about **81**.
- **Correction:** add FR-TEAM-3 and FR-TEAM-18 to `HELD_PARTIAL` with reasons; let the tool hold acceptance tests (AT-RBAC-20); let infrastructure markers override `test_AT_*` names.
- **Blocks:** CP-Z.
- **Reviewers:** architect, with the code reviewer agreeing on three of four.
- **Confidence:** high.

### LOW

| ID | Component / location | Evidence → impact | SRS | Tests | Correction | Reviewers |
|---|---|---|---|---|---|---|
| AUD-16 | `access/services.record_expired_grants` | Rescans all historical lapsed grants each run; no `(target_type, target_id)` audit index → cost grows with history | FR-RBAC-9 | sweep tests only | Watermark column (migration) or partial index plus batching | BE-4 (MED), CR (LOW) |
| AUD-17 | `accounts/views.py:198-217` `IdDocumentView` | `storage.open_id_document` without `FileNotFoundError` handling → 500 instead of 404 when the file is missing | FR-SEC-1 | none | Catch `OSError`, raise `NotFound` | ORCH-1, BE-5, INT R-1 |
| AUD-18 | `accounts/identifiers.issue_unique_user_id` | Row count of the conditional update ignored; in-memory id can differ from the stored one (latent; callers hold the lock). Also retries on any `IntegrityError` | FR-TEAM-17 | — | Check the row count; narrow the retry to the uid constraint | BE-6, DB P6 |
| AUD-19 | `accounts/serializers.py:175-194` `ExternalSignupSerializer.validate` | Writes limiter counters and `login_failed` audit rows during validation, outside a transaction, and skips them if an earlier field fails. Breaks `ARCHITECTURE.md` §5 | FR-RBAC-15 | reapplication-limit tests | Move into the `signup_external` service | BE-7, ARC-3, CR |
| AUD-20 | `notifications/templates.py:92-99` | Approval and rejection emails render the account's state at send time. A delayed rejection after reapplication sends a blank or wrong reason; an approval email can go out after a suspension | FR-TEAM-12/13 | none | Currency check for non-credential templates, or bind the decision when the email is queued | CR-3 |
| AUD-21 | `festival/service.py:91` | `*_validity_hours` accept up to 2,147,483,647; `now + timedelta` overflows → setup-link emails FAIL ×5; temporary-password issue returns 500 | FR-CFG-12 | none | Per-setting upper bounds | CR-5 |
| AUD-22 | `admin-portal` `Dialog` / `StaffAccounts` | While the temporary password is shown, Esc and Close discard it (only backdrop clicks are blocked) | FR-RBAC-14h | none for Esc | Ignore Esc, or confirm before closing. **Remediated 2026-12-09 with AUD-05 (§21.3).** | FE-3 |
| AUD-23 | `client.ts` `parseRetryAfter`, `Login.tsx` | HTTP-date gives a 60 s default; `0` gives "0 seconds" with no countdown; no cap; Login duplicates the countdown hook | — | integer case only | Parse dates, floor at 1, cap, reuse `useRetryAfter` | FE-4 |
| AUD-24 | `auth/accountActions.ts` `actionsFor` | Self-targeting actions offered (an Admin suspending or force-resetting themselves); `/me` has no id | — | — | Hide or confirm self-actions (contract question: id in `/me`) | FE-5 |
| AUD-25 | `ChangePassword.tsx` | Current-password field cleared after every failure, including policy errors on the new one | — | — | Clear only on `INVALID_CREDENTIALS` | FE-6 |
| AUD-26 | toast `setTimeout`s in several pages | No cleanup; quick calls can interleave | — | — | A `useToast` hook with cleanup | FE-7 |
| AUD-27 | `client.ts` `send` / `download` | No timeout or abort; a hung connection shows "Loading…" forever | — | — | `AbortSignal.timeout` surfacing `NETWORK_ERROR` | FE-8 |
| AUD-28 | `services/password.py` `verify_reset` (about L176-204); `credentials.issue_reset_token` | OTP checked in a separate committed transaction; token deleted and inserted without the account lock or an OTP re-check. (a) A live reset token can exist after a completed reset or a password change. (b) Two concurrent verifies → unhandled `IntegrityError`, 500. (c) A deadlock with `complete_reset`, suspension or email-change confirmation | FR-DATA-27, NFR-SEC-9 | none | One transaction: lock the account, re-check eligibility, re-select the OTP `FOR UPDATE`, replace the token | DB-2, SEC-4, CR-2 |
| AUD-29 | `services/password.complete_reset` → `passwords.write_password` | `change_password` refuses new == temporary (L80); the reset path does not. A `MUST_CHANGE_PASSWORD` user keeps the Admin-known password and the state clears | FR-RBAC-14i | change path only | In `write_password`, refuse a password matching the live temporary hash when the prior state is `MUST_CHANGE_PASSWORD` | SEC-3; CR confirmed; ORCH verified |
| AUD-30 | `staff_accounts._locked_target`/`change_role`, `staff_credentials`, `approval.decide`, `festival.update_settings` | Actor loaded at request start, never re-read after locks. A demoted or suspended Admin's queued request completes with old authority, and the audit `actor_role` is stale (queueing on the advisory lock stretches the window) | FR-RBAC-16, FR-AUD-2 | `test_admin_set_concurrency` uses 2 Admins | Re-read the actor under lock, as `access.services._require_actor` does | SEC-5, DB-3, CR-4 |
| AUD-31 | `accounts/middleware.py` `_refuse` | The gate's 401 `PASSWORD_SETUP_PENDING` omits `WWW-Authenticate`, unlike every other 401 (TB-41) | — | — | Set the header for 401s | CR-6 |
| AUD-32 | `staff_credentials.force_reset` (about L95-118) | Takes no advisory lock; locks the target, then needs `KEY SHARE` on the actor. A cross-Admin interleaving with suspend, role change or credential issue → deadlock → 500 (clean rollback) | FR-RBAC-14l | same-target races only | `lock_admin_set()` first, plus a cross-Admin race test | DB-1; CR confirmed; ORCH verified precondition |
| AUD-33 | `credentials.verify_otp` | `EmailOtp.attempt_count` incremented but never read → no database backstop if Redis keys are evicted | NFR-SEC-9 | — | Enforce under the row lock (part of the AUD-04 fix) | DB-4, CR-1 |
| AUD-34 | 9 `email__iexact` uses vs `Lower("email")` unique index | `UPPER(email::text)` cannot use the `LOWER` index → sequential scans on login, resolve, signup and profile checks | NFR performance | — | Use `Lower()` lookups, or add a matching index (migration) | DB P2; ORCH verified |
| AUD-35 | `core/middleware.py:21` HTTPS refusal; `core/views.py` `bad_request`, `server_error` | No `with_auth_shape` → `/api/auth/*` errors lack `error` / `field` (`csrf_failure` is unreachable on auth routes) | FR-API-11 | — | Apply `with_auth_shape` | INT-4; CR partly |
| AUD-36 | `admin-portal/src/api/messages.ts:40` | The `VALIDATION_FAILED` case returns before the 409 branch, so the 409 message is dead code | — | — | Branch on 409 first, or remove the branch | INT-2 |
| AUD-37 | grants service | "One live grant" has no two-connection duplicate-grant race test (ruling-text mismatch M-3) | FR-RBAC-8 | sequential only | Add a committed race test | architect (register) |
| AUD-38 | `access/serializers.py`; accounts list filters | Grant `expires_at` accepts a naive datetime (read as IST) while audit refuses one; `"12"` accepted for ids; unknown or repeated list filters ignored on `/admin/accounts` but refused on audit | API consistency | — | Strict fields, or document the leniency | INT-5 |
| AUD-39 | `access/capabilities.py:38`; no lookup route | A SideQuest Manager holds `GRANT_PROCTOR` but cannot find account ids | FR-RBAC-8 | — | Owner decision on a minimal lookup (N-8) | INT-6 (MED); CR (LOW now, MEDIUM at 4.8) |
| AUD-40 | `admin-portal` grant time-zone tests | Time zone not pinned; a local-offset regression passes on an IST machine; display test asserts only `/IST/` | FR-RBAC-9 display | partial | Run Vitest with a non-IST `TZ`, assert exact text | QA-1 (MED), CR (LOW) |
| AUD-41 | `tests/audit/test_audit_reading.py:171-174` | `from=9999-12-31` accepts `(200, 400)`; no offset or boundary variants | FR-AUD-4 | partial | Pin the expected status; add variants | QA-6 |
| AUD-42 | `tests/accounts/test_signup_nmims.py:274` | `sorted(v)!=v or sorted(v,reverse=True)!=v` is always true → AT-ACC-16's "not monotonic" proof is vacuous | FR-TEAM-19 | — | `or` → `and` | ARC-9; ORCH verified |
| AUD-43 | grants vs suspension | Suspension leaves grants; reinstatement revives them silently | FR-RBAC-16 | — | Owner decision N-6 | CR PR-6, SEC (C-3) |
| AUD-44 | throttles key design | Per-account keys shared across email, SAP ID and Unique User ID → a 429 links identifiers of one account (reset, login, OTP lockout) | B-62 intent | — | Recorded debt; consider per-identifier keys | SEC, CR PR-4 |
| AUD-45 | `_staff_target`, `_locked_target`, `AccountGrantsView` | Event Coordinators and SideQuest Managers can probe account ids and Volunteer status from 404 vs 403 (C-6 L-1, accepted precedent) | — | — | Owner accepts or unifies to 404 | SEC, CR PR-5 |
| AUD-46 | `tests/festival/test_config_service.py:432-497` and others | Committing multi-connection tests in `tests/`; restore in `finally` by hard-coding `version = 1` → a killed run leaves the reused test database dirty | — | — | Move to `tests_committed` | QA-5; CR confirmed |
| AUD-47 | `tests/accounts/test_password_reset.py:89-102` | AT-ACC-22 compares wall-clock medians (3 samples) → flaky under load; plus an `inspect.getsource` text assertion | FR-TEAM-15i | — | Rely on the deterministic floor test; drop the source check | QA-4 |
| AUD-48 | `tests_committed/conftest.py` | Credential sweep not loaded → leaks only on race paths are unseen | AT-SEC-08 | — | Load the sweep fixture, or document the gap | QA-3 |
| AUD-49 | audit export | GET with a side effect and no rate limit; SameSite=Lax lets a cross-site top-level navigation trigger exports (no data leak) | FR-AUD-4 | — | KNOWN debt (C-14): POST with CSRF, plus a rate limit | SEC, INT |
| AUD-50 | `tests/accounts/test_throttles.py:223-240` | Needs `TF_REDIS_URL` (`KeyError` if unset); uses the developer's Redis database 1 with a random prefix (not a throwaway) | — | — | Skip cleanly or use a dedicated database | QA-9 |
| AUD-51 | `test_AT_SEC_01_…`; AT-ACC-14 | A middleware unit test counted as full AT-SEC-01 / NFR-SEC-5; AT-ACC-14 (NFR-SEC-1) proven at model level under an override only, while real paths run MD5 in tests | NFR-SEC-1, NFR-SEC-5 | — | Infrastructure scope, or a prod-settings test | QA-7, QA-8 |
| AUD-55 | docs | Doc–code drift listed in §16 (`ARCHITECTURE.md` §4 and header; `SECURITY_ARCHITECTURE` §3 claims AT-AUD-03 and L75/L83; ruling mismatches M-1..M-7; close report omits C-25) | — | — | Correct the docs (owner-approved edit) | ARC-2/8, architect (register) |
| AUD-61 | `approval._reapply:170` | A full `save()` rewrites `password` and `security_state` from outside the single writer (correct values today, as the row is locked) | FR-RBAC-14s | AT-ACC-51 scan | `update_fields` | CR |
| AUD-62 | `throttles._store` | Logs ERROR "store unavailable" on the recoverable `ValueError` path → false alarms | — | — | Lower the level, or separate the paths | CR |
| AUD-63 | audit `participant` semantics | Grant rows record the staff holder in `participant`; accounts flows record `None` for staff → inconsistent append-only data | FR-AUD-2 | — | Engineering ruling before production (N-9) | CR |

### INFORMATIONAL

| ID | Item |
|---|---|
| AUD-52 | `.claude/agents/*.md` untracked and not git-ignored (accidental-staging risk) |
| AUD-53 | `check:bundle` does not rebuild first (can pass on a stale `dist/`); no sourcemap check |
| AUD-54 | No ESLint / `react-hooks` lint in the frontend; several effects deliberately omit dependencies |
| AUD-56 | Dead code: `Capability.CREATE_STAFF_ACCOUNT`, `credentials.temporary_password_expired` / `live_temporary_password` (test-only), `audit.record_correction` (no caller), `sessions.kind_for`; duplicated `_valid` / `_subject` helpers |
| AUD-57 | Timestamp offsets differ by endpoint (UTC vs Asia/Kolkata), both documented (INT-1 MEDIUM vs CR dispute: kept as INFO) |
| AUD-58 | `WWW-Authenticate: Session` is sent on every 401 except the gate's; CONVENTIONS §3.1 names only `AUTHENTICATION_REQUIRED` |
| AUD-59 | Pagination edge behaviour undocumented (`page=0` → 404; invalid `page_size` → 50; above 200 clamped) |
| AUD-60 | Staff endpoints implemented but not listed in SRS §15.4a (Team B shapes; not owner-ratified) |
| AUD-64 | Dev-only npm advisories: 2 critical, 1 moderate (Vitest toolchain; accepted C-23; revisit outcome not recorded) |
| AUD-65 | Python dependency vulnerability scan not available (no `pip-audit`); `redis` only a transitive dependency |
| AUD-66 | Django's `check_password` may re-hash and save outside `passwords.py` if Argon2 parameters change (ends other sessions through the auth hash; invisible to the AT-ACC-51 scan) |
| AUD-67 | The worker holds an account row lock during SMTP (SD-86); a login's `update_last_login` can stall behind it |
| AUD-68 | Per-request database reads (session, settings ×N, account); memoise settings per request |
| AUD-69 | Frontend `fetchMock` lacks a "declared route was called" check |

**Potential risks (not confirmed defects; owner or deployment items):**
- NMIMS self-declaration and SAP-ID squatting (N-4).
- Unverified `PENDING_OTP` accounts never expire, and consumed credential rows are never cleaned up (N-5).
- Multipart bodies are parsed before the size check (needs a proxy body limit).
- The health probe is refused over plain HTTP.
- An Admin with an expired temporary password counts as active, so no usable Admin may remain while `create_first_admin` refuses.
- The setup token travels in the URL query string.
- `SECURE_PROXY_SSL_HEADER` is trusted unless the load balancer overwrites it.
- Admin-to-Admin temporary-password takeover (N-7).
- Resend has no per-address limit.
- A commit failure after an SMTP send re-sends a dead code.
- The worker clock vs the database clock on `next_attempt_at`.
- Temporary-password double-submit has no idempotency key.
- Mobile table cards (`display:block`) may lose table semantics in Safari / VoiceOver.

---

## 18. Severity distribution

| Severity | Count | IDs |
|---|---|---|
| CRITICAL | 0 | — |
| HIGH | 1 | AUD-01 |
| MEDIUM | 7 | AUD-02 to AUD-08 |
| LOW | 40 | AUD-16 to AUD-51 (36), AUD-55, AUD-61, AUD-62, AUD-63 |
| INFORMATIONAL | 14 | AUD-52 to AUD-54, AUD-56 to AUD-60, AUD-64 to AUD-69 |

IDs AUD-09 to AUD-15 are intentionally unused (reserved during consolidation).

**By reviewer:** most findings were independently corroborated. AUD-04 was found by four reviewers; AUD-28 by three; AUD-30 by three; AUD-02 by three.

**Severity disagreements, preserved:**

| Finding | Ratings | Kept as |
|---|---|---|
| AUD-04 | MEDIUM (CR, BE) vs LOW (SEC, DB) | MEDIUM |
| AUD-16 | MEDIUM (BE) vs LOW (CR) | LOW |
| AUD-39 | MEDIUM (INT) vs LOW (CR) | LOW |
| AUD-40 | MEDIUM (QA) vs LOW (CR) | LOW |
| AUD-57 | MEDIUM (INT) vs INFO (CR) | INFO |
| AUD-01 | HIGH (ARC, CR); not raised by SEC | HIGH |

---

## 19. Phase acceptance verdicts

**Rule applied:** no plain ACCEPT while an unresolved HIGH (AUD-01) exists. Committee acceptance is not treated as evidence.

| Area | Verdict | Basis | Conditions |
|---|---|---|---|
| Backend foundation (Phase 1 + core, config, audit, privileges) | **ACCEPT WITH CONDITIONS** | Append-only audit (trigger, REVOKE, reconcile) verified; role separation; error envelope; checks clean | AUD-03 and AUD-02 before deployment; AUD-35 |
| Phase 2 backend | **ACCEPT WITH CONDITIONS** | No CRITICAL; core identity, session, gate, grant and credential logic sound under three independent line-by-line reviews | Owner decides P-7 (AUD-01) before any production write; fix AUD-04, AUD-29, AUD-28, AUD-30, AUD-32 (small, test-backed); correct AUD-08; run the backend suites, which this audit could not |
| Phase 3 frontend | **ACCEPT WITH CONDITIONS** | 451/451 tests, typecheck and build verified here; strong CSRF, redirect, token-scrub and blob handling | Fix AUD-05 and AUD-06; live backend login, the seven-role exit demo and real-device checks are **NOT VERIFIED** (owner) |
| Security architecture | **ACCEPT WITH CONDITIONS** | The 10 questions answered with code evidence; no CRITICAL or HIGH security defect | AUD-02, AUD-03, AUD-04 before deployment and before Phase 4 brute-forceable endpoints; AUD-01 privacy decision |
| Database and concurrency design | **ACCEPT WITH CONDITIONS** | Lock order sound apart from two fail-safe cycles; invariants hold | AUD-32, AUD-28, AUD-30, AUD-33; run `tests_committed` routinely (AUD-07) |
| Test quality | **ACCEPT WITH CONDITIONS** | Strong walks, sweeps, races and mutation-proven guards | AUD-07, AUD-40, AUD-42, AUD-46, AUD-47; backend execution **NOT VERIFIED** in this audit |
| API integration | **ACCEPT WITH CONDITIONS** | Endpoint, code, CSRF and config contracts consistent | AUD-35, AUD-39 (owner); live integration **NOT VERIFIED** |
| Documentation | **ACCEPT WITH CONDITIONS** | CONVENTIONS accurate to the code | AUD-55 drift and ruling mismatches; `SECURITY_ARCHITECTURE` vs AUD-01 |
| SRS compliance | **ACCEPT WITH CONDITIONS** | 30/35 sampled statuses justified | AUD-01 (NFR-PRIV-3); AUD-08 over-claims; owner rulings N-2 and N-3 on SRS tensions |

---

## 20. Recommended remediation priority

**P0, before CP-Z sign-off and before any real participant data:**
1. **AUD-01:** the owner decides OD-38 P-7 (field names only, or a purgeable side table). Then implement it and update `SECURITY_ARCHITECTURE.md`.
2. **AUD-08:** correct the four over-claimed statuses (`HELD_PARTIAL` plus tool changes).
3. **Run both backend suites** on an isolated test database (owner-authorised) to re-establish the 1691 / 59 evidence this audit could not verify.

**P1, small test-backed fixes before Phase 2 close:**
- AUD-04: limiter atomicity plus the `attempt_count` backstop (with AUD-33).
- AUD-29: refuse the temporary password on reset.
- AUD-28: reset-token transaction.
- AUD-30: re-read the actor under lock.
- AUD-32: advisory lock in force reset.
- AUD-21: settings bounds.
- AUD-20: email currency check.
- AUD-17: missing file returns 404.
- AUD-42: vacuous assertion.
- AUD-07: race suite in the gate.
- AUD-46, AUD-47: test hygiene.

**P1, frontend before Phase 3 acceptance:**
- AUD-05: busy-guarded dialogs.
- AUD-06: focus on paging.
- AUD-22: Esc on the temporary-password dialog.
- AUD-40: pinned `TZ` in tests.
- AUD-27: fetch timeout.

**P2, before any deployment (Phase 7):**
- AUD-02: trusted proxy (with OD-04 / OD-22).
- AUD-03: Celery settings module.
- A request-body size limit.
- Health probe over HTTPS, or a header from the load balancer.
- Validate `ALLOWED_HOSTS` and `SECRET_KEY` strength.
- AUD-35: auth error shape on the remaining paths.

**P3, before Phase 4 volume:**
- AUD-16: sweep watermark or index.
- AUD-34: email index.
- AUD-68: memoise settings per request.
- Stream the audit export (ARC-7).
- AUD-49: export rate limit.

**P4, hygiene:**
- AUD-19 and the layering issues (ARC-3).
- `ARCHITECTURE.md` §4 (ARC-2).
- Traceability tool improvements (ARC-4).
- Dead code (AUD-56).
- Lint configuration (AUD-54).
- `.claude/agents` in `.gitignore` (AUD-52).
- `check:bundle` rebuild (AUD-53).

---

## 21. Remediation round (owner authorisation, 2026-12-09)

**Status: remediation and independent review are complete. CP-Z is NOT accepted.** No backend test has been executed in this round. Database testing, CP-Z sign-off, Phase 4 implementation and every Git operation wait for your explicit authorisation.

### 21.1 Authorisation and rules observed

- **Authorised:**
  - P-7 / AUD-01, with your decision: a privacy-minimal audit design;
  - AUD-02 to AUD-08, the medium findings;
  - AUD-22, as part of AUD-05.
- **Rules kept:**
  - no database or Redis connection of any kind;
  - the backend suites were not run;
  - no migration, migration check or privilege check;
  - the SRS is unchanged (sha256 `4647b82694aec0b9712951711b60cbb397491d37de37a331dd07a7d7d8d6520e`, re-checked after the last edit);
  - no `.env` change;
  - no Git operation;
  - no unrelated functionality changed;
  - every existing uncommitted change preserved. The manifest diff shows no file removed, and every changed file is listed in 21.7.
- **Agents:**
  - **Implementation:**
    - backend engineer ×2 (P-7 and AUD-04; AUD-02 and AUD-03);
    - frontend engineer (AUD-05, AUD-06, AUD-22);
    - integration engineer (AUD-07);
    - QA engineer (AUD-08).
  - **Independent review (read-only):** code reviewer, security auditor, database engineer (static only), QA engineer, architect.
  - Every reviewer was asked to inspect the files themselves, not the implementers' reports. Each reviewed twice: once after implementation, and again after the fix round.

### 21.2 P-7 / AUD-01 (HIGH): your decision and its implementation

- **Decision (owner, 2026-12-09):** the interim design is rejected. It stored old and new personal values in immutable audit rows. No old or new value of a name, phone number, email address, SAP ID or campus detail is persisted in any audit record. The record keeps the changed field names, actor, subject, timestamp, event type, verification outcome and the metadata needed for accountability. Passwords, OTPs, setup tokens and reset tokens are never recorded. It is recorded as OD-38 P-7 / **SD-88**.
- **Root cause:** committee ruling C-13 P-7 chose before-and-after values on NFR-PRIV-1 grounds. It missed NFR-PRIV-3: a purge must leave audit rows "intact in pseudonymised form". Rows in the append-only audit log (FR-AUD-3, the TB-49 trigger) can never be cleared.
- **Implementation** (`backend/apps/accounts/services/profile.py`):
  - A directly applied change (name, phone, programme, year, campus) writes one `identity.profile_changed` row with `metadata = {"fields": [...]}`, listing the changed field names only.
  - A confirmed email or SAP ID change writes `{"fields": ["email"] or ["sap"], "pending_change_id": <id>}`. It adds `"retired_pending_change_ids": [...]` when P-5 retires earlier pending changes.
  - `otp_issued`, `otp_verified` and the wrong-current-password `login_failed` rows carry no value.
  - Actor, participant, timestamp, correlation id, source address and status columns are unchanged.
  - **No API response or serializer changed.** The profile response still shows a pending value to the account holder (P-10); that is the user's own data in a response, not an audit record.
- **Regression tests:**
  - **`tests/accounts/test_profile_audit_privacy.py`** (new, 2 tests): after a direct change and after an email and a SAP ID confirmation, every audit column and the whole metadata document are searched for each old and new value. The test asserts the exact metadata shape.
  - **`test_profile.py` and `test_profile_reverification.py`:** the assertions that pinned the old values now assert the exact new dicts.
- **Documentation updated:**
  - `docs/OPEN_DECISIONS.md` (OD-38, SD-88);
  - `docs/api/CONVENTIONS.md` §6.7 and §12;
  - `docs/design/SECURITY_ARCHITECTURE.md` §1, §3.1, §3.2 and §7;
  - `docs/phase-2/TASK-12-IMPLEMENTATION-PLAN.md` (status line, the §6 P-7 row, a new retention note);
  - dated "superseded" annotations in `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` and `docs/phase-2/PHASE-2-CLOSE-REPORT.md`.
- **No retention or deletion policy was introduced.** The policy implications are listed in 21.8 for your decision.

### 21.3 AUD-02 to AUD-08 (MEDIUM), AUD-22 (LOW): root cause, fix, tests

**AUD-02 | MEDIUM | client address behind proxies (FR-RBAC-15, NFR-SEC-8, FR-AUD-2)**
- **Root cause:** `client_address` returned `REMOTE_ADDR` only. Behind the TLS-terminating load balancer that production assumes, every client shares the balancer's address, so every per-address limit became one global bucket and every audit `source_address` was wrong. Trusting `X-Forwarded-For` blindly would have let any client choose its own address.
- **Fix:**
  - New setting `TF_TRUSTED_PROXY_COUNT` (N). It defaults to 0 outside production. **Production refuses to start without it**: there is no default, so the operator must state the count.
  - With N ≥ 1, the client address is the Nth `X-Forwarded-For` entry from the right; entries further left, which the client supplied, are ignored. A port is stripped only when unambiguous.
  - IPv6 zone ids are refused, since `inet` cannot store them. IPv4-mapped IPv6 is normalised to IPv4.
  - A missing, short or unparsable header falls back to `REMOTE_ADDR`, with one warning that never quotes the header.
  - One function, `apps.audit.service.client_address`, serves both the limiters and the audit.
  - Files: `apps/audit/service.py`, `config/settings/base.py`, `config/settings/prod.py`, `.env.example`.
- **Tests:**
  - `tests/core/test_client_address.py` (44 collected), covering parsing, spoofing, positions, IPv6, zone ids, mapped addresses and the warning;
  - production settings refusing a missing or invalid count, in subprocesses;
  - an end-to-end login: the spoofed left-most value is ignored by both the limiter key and the audit row (`django_db`);
  - an autouse fixture in `tests/conftest.py` pins the count at 0, so a developer's `.env` cannot change test behaviour.
- **Not changed:** the correct N depends on the hosting shape (OD-22), and is recorded in SD-89 and the OD-22 note.

**AUD-03 | MEDIUM | settings module of the worker and web processes**
- **Root cause:**
  - `config/__init__.py` imports the Celery app, and `config/celery.py` ran `os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")`. Every process importing `config` therefore defaulted to **development** settings when the variable was missing.
  - That covered the worker, and also WSGI and ASGI, whose own `setdefault(... prod)` ran too late to apply. The result was DEBUG on and console email with credentials in clear text.
  - The audit saw this for the worker; the remediation found it also applied to WSGI and ASGI.
- **Fix:** `config/celery.py` raises `ImproperlyConfigured` when the variable is unset or empty: no default. The dead `setdefault` lines in `config/wsgi.py` and `config/asgi.py` were removed, and their docstrings say the variable is required. `.env.example`, README step 4 and `ARCHITECTURE.md` §14 updated.
- **Tests:** `tests/core/test_celery_settings_guard.py` (5, subprocesses, no database):
  - the Celery app fails closed when the variable is unset and when it is empty, and starts when it is set;
  - WSGI and ASGI fail closed without it.
- **Residual:** `manage.py` still defaults to the development settings, and the console email backend is still the default in `base.py`. Both are runbook items for Phase 7 (SD-89), not fixed (SR-6).

**AUD-04 | MEDIUM | attempt limits under concurrency (FR-RBAC-15, NFR-SEC-8, NFR-SEC-9)**
- **Root cause:** check-then-count. Each limit was read before the attempt and the failure counted after it, so N parallel requests all passed the check before any was counted, and got more guesses than the limit. This affected sign-in, OTP verification, password change, the reset and setup token steps, the profile current-password check and reapplication.
- **Fix: reservation.**
  - Each attempt first atomically counts one unit. Over the limit it undoes the count and is refused (429 with the same `Retry-After` as before).
  - A failed comparison keeps the unit at once. Any other outcome gives it back (refund, once; never below zero; a store fault on refund is logged, not raised).
  - The OTP lockout reads its lock again after counting, so a request racing the lock cannot slip in (DR-1).
  - A counter re-created after expiry gets its lifetime again (`touch`, DR-3).
  - The failure reset after a successful code runs after the database transaction, never under a row lock (DR-4).
  - A database or store fault after a wrong code still records the failure and still sets the lock at the maximum (DR-5, DR-6).
  - A refund that finds its counter already expired is not logged as an error; every other store fault is (N-1).
  - Sequential behaviour is unchanged: the same attempt is refused, the lock is set on the same failure, and an expired code is not counted.
  - Files: `apps/accounts/throttles.py`, `credentials.py`, `services/{login,password,profile,approval}.py`.
- **Tests:** `tests/accounts/test_limiter_reservation.py` (34):
  - unit tests;
  - two 40-thread races;
  - a forced-interleaving cache that makes every thread read before any writes. Its self-check proves the **old** check-then-count pattern lets 10 of 10 through, while `reserve()` admits exactly the limit;
  - the DR-1, DR-3, DR-5, DR-6, N-1 and expired-refund cases;
  - refund-and-keep tests through every affected service.
- **Residual:**
  - Lockouts live only in the cache, and `EmailOtp.attempt_count` is never read, so a cache eviction lifts a lock (AUD-33, not authorised).
  - A refund that lands after the counter was reset can lower the next round's count by at most the requests in flight (DR-2).
  - No real-Redis test of `reserve`/`refund`/`touch` and no service-level race test exist (TQ-3; both need a store or a database).

**AUD-05 (+ AUD-22) | MEDIUM (+ LOW) | the one-time temporary password (FR-RBAC-14h)**
- **Root cause:** the dialog showing the temporary password could be closed by Esc, a backdrop click or Cancel, both while the request was in flight and after the password appeared. The password is shown once and never again, so it was lost.
- **Found in review:** in Chromium (close-watcher rules), a second Esc fires a non-cancelable `cancel`, so even a blocked Esc closed the native dialog while React still thought it was open. The page's dialogs were then dead until a reload (SR-1 / RV-1).
- **Fix:**
  - The forms report busy (`useReportBusy`), and Cancel is disabled while busy.
  - Esc and backdrop are refused while busy or while the password is shown, with a status note saying "Use Close".
  - `Dialog` now prevents the Escape keydown itself, and re-opens if the browser closes it while the page still holds it open.
  - The external-approval decision dialog uses the same props.
  - Files: `admin-portal/src/components/Dialog.tsx`, `pages/accounts/{AccountForms,StaffAccounts}.tsx`, `pages/approvals/ExternalApprovals.tsx`.
- **Tests:**
  - `src/pages/accounts/dismissal.test.tsx` (9): busy and secret states, Esc keydown default-prevented, and a non-cancelable `cancel` followed by a native close re-opens the dialog with the password still shown;
  - one existing test in `accounts.test.tsx` changed: Esc no longer closes the dialog.
- **Not verified:** the real Chrome behaviour. jsdom only simulates the events, and a manual Chrome check is required.

**AUD-06 | MEDIUM | keyboard focus after paging (WCAG 2.4.3)**
- **Root cause:** a page change set a loading state that unmounted the table and the pager, so keyboard focus fell to the page body. It also fell there at the first and last page, where the pressed button becomes disabled (found in review).
- **Fix:**
  - "Quiet" paging keeps the table and pager mounted, with `aria-busy` while loading.
  - "Page N of M" has `role="status"`.
  - On reaching the first or last page, focus moves to that status text.
  - My activity now uses the shared `Pagination`.
  - Applied to all five paged lists.
  - Files: `components/{DataTable,Pagination}.tsx`, `pages/{MyActivity,audit/AuditLog,permissions/Grants,accounts/StaffAccounts,approvals/ExternalApprovals}.tsx`.
- **Tests:** `src/pagingFocus.test.tsx` (10: 2 tests × 5 lists). Each list's next page is gated; the test asserts the table and pager stay mounted, focus stays on Next, `aria-busy` is set and `role=status`. Focus lands on the status at the last page and at page 1.

**AUD-07 | MEDIUM | the race suite never ran automatically**
- **Root cause:** `backend/pyproject.toml` collects `tests/` only, and the repository had no CI. The two-connection race suite in `tests_committed/` ran only if someone remembered a second command.
- **Fix:** `.github/workflows/ci.yml` (new). It runs on every push and pull request, with a read-only token and no secrets.
  - **Backend job:**
    - PostgreSQL 17 and Redis 7 service containers;
    - roles created by the same `docker/postgres/init/01-roles.sql` as locally;
    - ruff, `manage.py check`, the main suite;
    - **the race suite as its own step with its own throwaway database, run even when the main suite failed**;
    - `srs_trace check`.
  - **Frontend job:** typecheck, tests, build, bundle check, `npm audit`.
  - Runner pinned to `ubuntu-24.04`.
- **Not verified:** the workflow has never run. That needs a push, and Git is not authorised.
- **Before making it a required check:**
  - pin the three actions to commit SHAs;
  - confirm the runner's psql is 15 or later;
  - consider whether `npm audit` should block, since its results change without code changes.

**AUD-08 | MEDIUM | over-claimed traceability statuses**
- **Root cause:** the status rules counted evidence that does not cover the whole requirement:
  - FR-TEAM-3: the campus from the Admin-maintained list, and the gender field, are unproven;
  - FR-TEAM-18: its only evidence proves the Unique User ID is stable through an email change, not that it is displayed on the dashboard;
  - AT-RBAC-20 requires "with scope", and scope does not exist yet.
- **Fix:** `scripts/srs_trace.py`:
  - FR-TEAM-3 and FR-TEAM-18 are added to `HELD_PARTIAL` with evidence-based reasons;
  - a new `HELD_PARTIAL_ATS` holds AT-RBAC-20, capping the test and every requirement citing it at Partial;
  - `check` refuses unknown held IDs;
  - AT-SEC-07 is kept Tested, with a recorded rule for future upload paths.
- **Tests:** `tests/traceability/test_srs_trace_held.py` (6; 3 new).
- **Not done:** the tool still lets a `test_AT_*` name count as full scope under an infrastructure marker (ARC-4). No current status is affected.

### 21.4 Independent review

**How the review ran:**
- Five independent reviewers inspected the working tree themselves, read-only.
- **Round 1** followed implementation. **Round 2** followed the consolidated fix round.
- **Round 3** was a narrow check of the last three fixes (DR-5, DR-6, N-1), each by the reviewer who raised it or by the code reviewer.
- No reviewer ran a backend test, so every backend verdict rests on reading the code.

| Reviewer | Round 1 findings | Round 2 result | Round 3 |
|---|---|---|---|
| **Code reviewer** | Approve with changes. RV-1 (MED, Chromium double-Esc loses the password); RV-2 (LOW-MED, an OTP request racing the lock gets a guess); RV-3 (docs still said P-7 interim); RV-4 (stale `.env.example`, dead wsgi/asgi default); RV-5, RV-6 (nits). Uncertain: focus at the first and last page; the Grants busy guard | RV-1 to RV-6 closed. New **N-1** (LOW): the log downgrade for an expected miss applied to every store operation | N-1 **FIXED**; DR-6 **FIXED**; DR-5 checked; **no new defect** |
| **Security auditor** | Accept with conditions for all. **SR-1** (MED) = RV-1; SR-2 = DR-1; SR-3 (AUD-33, Redis `noeviction`); SR-4 (keep the count as soon as a comparison fails); SR-5 (`X-Forwarded-Proto` trusted at count 0); SR-6 (`manage.py` and console email defaults); SR-7 (IPv6 zone ids, mapped addresses, silent fallback, /64); SR-8 (Grants busy, `beforeunload`); SR-9 (OD-38 still listed P-7 as open) | SR-1 **FIXED in code**, manual Chrome check outstanding; SR-2 **FIXED**; SR-4 **FIXED** with one gap, closed in round 3; SR-7 **PARTIAL**: /64 grouping not built and sent to you. New **SR-10** (LOW-MED, pre-existing: self-issued temporary password lost) and **SR-11** (INFO: a hung request keeps the dialog open). Agreed with deferring SR-5, SR-6, SR-8, and SR-3 as a hard gate | — |
| **Database engineer** (static only) | AUD-04 accept with conditions. **DR-1** (MED, lock bypass); DR-2 (refund lands on the next round); DR-3 (Redis re-creates an expired key without a lifetime); DR-4 (cache call under a row lock). No migration or schema change | DR-1, DR-3, DR-4 **FIXED**; DR-2 accepted residual. New **DR-5** (LOW, introduced by SR-4: a database fault after a wrong code skipped the lock). Pre-existing: three `consume()` calls inside transactions | DR-5 **FIXED**. New **DR-6** (LOW: a store fault after a wrong code refunded the address unit), fixed and verified by the code reviewer |
| **QA engineer** | Adequate with gaps. **TQ-1** (MED, the race test could pass against the old bug); TQ-2 (MED, refund masked); TQ-3 (MED, no real-Redis test); TQ-4 to TQ-8 (LOW, service refunds, end-to-end address, wsgi/asgi, privacy-test fragility, paging coverage) | TQ-1, 2, 4, 5, 6, 8 and the CI step **FIXED**; TQ-3 **PARTIAL** (needs Redis); TQ-7 made explicit in the test. No first-run failure predicted with confidence; the riskiest are the end-to-end address test and the profile refund test | — |
| **Architect** | P-7, AUD-08, AUD-02, AUD-03 **ACCEPT**; AUD-07 design ACCEPT, **NOT VERIFIED**. 14 documentation corrections, the policy questions in 21.8, and deployment notes | All 11 accuracy corrections applied. Matrix: no status should move; `srs_trace check` confirmed it when run | — |

**Final verdicts:**

| Fix | Verdict | Condition |
|---|---|---|
| AUD-01 (P-7) | **ACCEPT** | The policy decisions D-1 to D-6 remain open (21.8) |
| AUD-02 | **ACCEPT** | The correct proxy count depends on OD-22; SR-5 needs your decision |
| AUD-03 | **ACCEPT** | `manage.py` default is a runbook item (SD-89) |
| AUD-04 | **ACCEPT** | AUD-33 database backstop is a hard gate before Phase 4 adds guessable codes |
| AUD-05 + AUD-22 | **ACCEPT WITH CONDITIONS** | Manual check in Chrome 120 or later: Esc twice with the password shown, and Esc while busy with focus on the page body |
| AUD-06 | **ACCEPT WITH CONDITIONS** | Manual browser and screen-reader check at the first and last page |
| AUD-07 | **ACCEPT WITH CONDITIONS** | One real green run of both jobs; pin the actions to commit SHAs before making CI a required check |
| AUD-08 | **ACCEPT** | Tool gap ARC-4 recorded |

**Every backend verdict depends on the first execution of the backend suites.**

> **Update (2026-12-09, Option B run, owner-authorised):** both suites were executed on disposable test-only services: main **1779 passed**, race **59 passed**, 0 failed, 0 skipped, 0 errors, the 88 remediation tests included. The execution condition is met for AUD-01, AUD-02, AUD-03, AUD-04 and AUD-08. AUD-05/22 and AUD-06 still need the manual browser checks, and AUD-07 still needs the first CI run. Evidence: `PROJECT-OWNER-ACCEPTANCE-PACKAGE.md` §17.

### 21.5 Traceability counts

- **Before the remediation:** 84 Tested, 41 Partial, 527 Pending (652 requirements).
- **After:** **82 Tested, 44 Partial, 526 Pending**. `srs_trace render` and `check` were executed; the result is OK.
- **What moved:**
  - FR-TEAM-3 and FR-TEAM-18 moved from Tested to Partial (AUD-08 holds).
  - NFR-PRIV-3 moved from Pending to Partial. Its only evidence is the new infrastructure-scope markers of the privacy test, which prove only that profile audit rows hold no values. This is **not** progress on the NFR-PRIV-3 export or purge, which are not designed.
  - Holding AT-RBAC-20 changed only the acceptance-test index, because FR-RBAC-3d was already held.
  - The fix-round tests changed no status.
- **AT-SEC-07** stays Tested; the only upload path today is the ID document. Every upload path added in Phase 4 must cite it, or it is held. This rule is recorded in `scripts/srs_trace.py`.

### 21.6 Verification executed, and what was not run

**Executed in this round (final state; results as printed):**

| Check | How | Result |
|---|---|---|
| Lint | `uv run ruff check .`, `uv run ruff format --check .` (from `backend/`) | All checks passed; 189 files already formatted |
| Traceability | `uv run python ../scripts/srs_trace.py render`, then `check` | `check: OK`; 82 Tested, 44 Partial, 526 Pending |
| SRS integrity | `sha256sum docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md` | `4647b826…d8d6520e`, unchanged |
| Django system check | `manage.py check` in a sandbox: no `.env`, fake credentials, database port 1 and Redis port 1, so no connection is possible | No issues |
| Test collection (**not execution**) | `pytest --collect-only` in the same sandbox | Main suite 1779, of which **88 are new** (85 in four new files, 3 in `test_srs_trace_held.py`); `tests_committed` 59 |
| Frontend typecheck | `npx tsc -b` (in `admin-portal/`) | Clean |
| Frontend tests | `npx vitest run` | **23 files, 470 passed** (451 before; 19 new) |
| Frontend build | `npx vite build`, output to the session scratchpad | Built; JS 304.05 kB (95.06 kB gzip); no development-only route strings in the bundle |
| Dependency audit | `npm audit --omit=dev` | 0 vulnerabilities |

**Not executed, and why:**
- **Both backend suites** (main 1779, `tests_committed` 59). Your authorisation forbids running them and forbids any database access. So **no new or changed backend test has ever run**. That includes the subprocess tests and the cache-only tests that need no database: they belong to the backend suite, and the rule was applied to the whole suite. Every backend "fixed" verdict in this section comes from reading the code.
- **Migrations, migration checks and privilege checks:** forbidden, and not needed. There is no schema change; the static database review confirms it.
- **The CI workflow:** it runs only after a push, and Git is not authorised.
- **Manual browser checks** (the Chrome close-watcher case, focus at the first and last page, a screen reader): they need a running backend and a browser session.
- **Real-Redis tests of the reservation:** they need Redis.

### 21.7 Exact files changed (against the pre-remediation snapshot)

Compared by sha256 against the manifest taken before the remediation began: **40 files changed, 7 added, none removed.** The 40 include this report and the acceptance package, updated last. Nothing outside this list was modified. `.env`, the SRS and every Git object are untouched.

**Added (7):**
- `.github/workflows/ci.yml`
- `admin-portal/src/pages/accounts/dismissal.test.tsx`
- `admin-portal/src/pagingFocus.test.tsx`
- `backend/tests/accounts/test_limiter_reservation.py`
- `backend/tests/accounts/test_profile_audit_privacy.py`
- `backend/tests/core/test_celery_settings_guard.py`
- `backend/tests/core/test_client_address.py`

**Changed: backend code (12):**
- `backend/apps/accounts/credentials.py`
- `backend/apps/accounts/throttles.py`
- `backend/apps/accounts/services/approval.py`
- `backend/apps/accounts/services/login.py`
- `backend/apps/accounts/services/password.py`
- `backend/apps/accounts/services/profile.py`
- `backend/apps/audit/service.py`
- `backend/config/asgi.py`
- `backend/config/celery.py`
- `backend/config/wsgi.py`
- `backend/config/settings/base.py`
- `backend/config/settings/prod.py`

**Changed: backend tests (4):**
- `backend/tests/conftest.py`
- `backend/tests/accounts/test_profile.py`
- `backend/tests/accounts/test_profile_reverification.py`
- `backend/tests/traceability/test_srs_trace_held.py`

**Changed: frontend (10):**
- `admin-portal/src/components/DataTable.tsx`
- `admin-portal/src/components/Dialog.tsx`
- `admin-portal/src/components/Pagination.tsx`
- `admin-portal/src/pages/MyActivity.tsx`
- `admin-portal/src/pages/accounts/AccountForms.tsx`
- `admin-portal/src/pages/accounts/StaffAccounts.tsx`
- `admin-portal/src/pages/accounts/accounts.test.tsx`
- `admin-portal/src/pages/approvals/ExternalApprovals.tsx`
- `admin-portal/src/pages/audit/AuditLog.tsx`
- `admin-portal/src/pages/permissions/Grants.tsx`

**Changed: tooling, configuration and documentation (14):**
- `scripts/srs_trace.py`
- `.env.example`
- `README.md`
- `docs/ARCHITECTURE.md`
- `docs/OPEN_DECISIONS.md`
- `docs/REQUIREMENT_TRACEABILITY.md` (regenerated)
- `docs/api/CONVENTIONS.md`
- `docs/design/SECURITY_ARCHITECTURE.md`
- `docs/phase-2/PHASE-2-CLOSE-REPORT.md` (dated annotation)
- `docs/phase-2/TASK-12-IMPLEMENTATION-PLAN.md`
- `docs/phase-2/TASK-4-IMPLEMENTATION-PLAN.md` (dated annotation)
- `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` (dated annotations)
- `docs/reviews/COMPREHENSIVE-CODEBASE-AUDIT.md` (this section; dated notes on AUD-01 to AUD-08)
- `docs/reviews/PROJECT-OWNER-ACCEPTANCE-PACKAGE.md` (§15; dated notes)

**Outside the change set:** `admin-portal/dist/`, git-ignored build output, was rewritten at 11:48 by an implementation-round build. Every later build wrote to the session scratchpad.

### 21.8 Remaining risks and decisions for you

**Owner decisions (policy; nothing decided or introduced by this round):**

| # | Decision | Why it is needed |
|---|---|---|
| D-1 | **Retention of `PendingProfileChange.new_value`.** Keep it for a set period, delete it when consumed, or keep it as the account-takeover trail (tied to OD-42) | It holds requested emails and SAP IDs in clear text and is never removed, including values never applied and, when the value was taken, someone else's address |
| D-2 | **`EmailLog.recipient` under a purge** | FR-CNT-14 says every email is recorded with its recipient; NFR-PRIV-3 says personal data is purgeable |
| D-3 | **ID-document retention**, including earlier documents kept under SD-53 and the `previous_document` reference on `approval_requested` audit rows | After a purge that reference points at a deleted file |
| D-4 | **Free-text `reason`:** accept that staff text is immutable, or issue guidance. No filter is proposed | Staff may type personal details into an append-only column |
| D-5 | **Scope of the NFR-PRIV-3 export and purge**, the "Personal data retention period" setting (SRS L1057, Admin-defined, not built), and whether the audit `source_address` counts as personal data | None of these exist; TB-36 (purge endpoint) is not approved |
| D-6 | **What evidence lifts the FR-TEAM-18 hold.** "Displayed on the participant's dashboard" is Team A's screen | Otherwise it is held for good |

**Security and deployment items, to settle before any internet-facing deployment:**

| # | Item | Status |
|---|---|---|
| R-1 | **SR-5:** with `TF_TRUSTED_PROXY_COUNT=0`, `prod.py` still trusts a client-sent `X-Forwarded-Proto: https`. This predates the remediation | Proposal recorded in SD-89 (3). Options: refuse 0 in production, or set the header only when N ≥ 1. Needs your approval |
| R-2 | **SR-6:** `manage.py` defaults to the development settings; the console email backend is the default in `base.py` | Runbook items (SD-89) |
| R-3 | **AUD-33 / SR-3:** lockouts live only in the cache. `EmailOtp.attempt_count` is written but never read, although the SRS data model says it "drives the cooling-off lock" (SRS L3499) | Not authorised in this round. **A hard gate before Phase 4 adds guessable codes.** Until then, Redis must run with `maxmemory-policy noeviction` |
| R-4 | **The correct proxy count** depends on the hosting shape (OD-22) and must be measured. A server-side relay by Team A would merge every participant into one address (OD-04 note) | Open (OD-22, OD-04) |
| R-5 | **IPv6 /64 grouping:** anyone holding a /64 can rotate addresses and get round per-address limits (SR-7) | Recommendation only; not built |
| R-6 | **Campus NAT sizing:** with real client addresses, a campus behind one NAT address shares one per-address allowance (100 failed logins per 15 minutes) | Admin-editable (TB-54); to be sized before the festival |
| R-7 | **SR-10 (new, pre-existing):** an Admin who issues a temporary password to **their own** account loses it. Their sessions end, the page unmounts on the 401, and the old password no longer works, so only the emailed reset gets them back in | To decide with AUD-24 (self-targeted actions). Refusing self-targeted credential actions on the server is the cleanest option |
| R-8 | **SR-8:** the Grants revoke dialog has no busy guard; there is no `beforeunload` guard while a password is shown | Deferred; outside AUD-05 |
| R-9 | **SR-11:** a request that never returns now leaves the guarded dialog undismissable until a reload | Bounded once AUD-27 (client fetch timeout) is fixed |

**Residual engineering risks (recorded, accepted for now):**
- **DR-2:** a refund that lands after the `otp-fail` counter was reset can lower the next round's count by at most the requests in flight. Recorded in the `Reservation` docstring.
- **DR-3 gaps:** a Redis fault between INCR and EXPIRE can leave a counter without a lifetime, and the decrement path can re-create an expired key at 0 without one. Both are rare and fail strict for the limit.
- **DR-1:** relies on reading and writing one Redis instance. Replica reads would reopen the gap.
- **Locks held across Redis calls (pre-existing, Low):** three `consume()` calls run inside database transactions while a row lock is held (`services/profile.py` code-request limit, `services/signup.py`, `services/approval.py`). A slow Redis then holds the lock for up to a few seconds.
- **Untested combinations:**
  - no real-Redis test of `reserve`, `refund` and `touch`;
  - no service-level concurrency test (TQ-3, TQ-4); both need Redis or a database;
  - a manual Chrome check of the double-Esc case and of focus at the first and last page is still required.
- **CI** has never run. Actions are pinned to tags, not commit SHAs, and `npm audit` blocks on advisories published after the code was written.
- **Traceability tool gaps (ARC-4):**
  - a `test_AT_*` name counts as full scope even under an infrastructure marker;
  - `tests_committed` is not scanned;
  - marker IDs that are not SRS IDs are ignored.
  No current status is affected.
- **Pre-existing documentation drift, not in scope:** `SECURITY_ARCHITECTURE.md` §3 cites AT-AUD-03 as proven (AUD-55), and its §1 says the AT-SEC-08 sweep is "not yet done", but `tests/security/credential_sweep.py` exists.
- **`admin-portal/dist/`** (git-ignored build output) was rewritten at 11:48 by an implementation-round build. It is not part of the change set. All later builds wrote to the scratchpad.

### 21.9 Recommended next action

1. **Authorise the first execution of both backend suites** on an isolated, throwaway test database, never the development database. This produces the first evidence for the 88 new and the changed backend tests. QA predicted no failure with confidence; the end-to-end address test and the profile refund test are the riskiest.
2. **Run the manual browser checks** for AUD-05/22 and AUD-06 (Chrome 120 or later, with a running backend):
   - press Esc twice with a temporary password shown;
   - press Esc while busy, with focus on the page body;
   - keyboard paging to the first and last page.
3. **Decide D-1 to D-6** (privacy policy) and **R-1, R-3 and R-7** (21.8). R-3 is a hard gate before Phase 4 adds guessable codes.
4. **Then review CP-Z** with its §5.3 conditions. Commits, a push and the first CI run follow only on your authorisation. Pin the CI actions to commit SHAs before making CI a required check.

**CP-Z is not accepted.** No database test, CP-Z sign-off, Phase 4 work or Git operation happens without your explicit authorisation.
