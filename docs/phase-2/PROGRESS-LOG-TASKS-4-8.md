# Phase 2 — Progress Log: Tasks 4 to 8 (milestone execution)

**Status:** Tasks 4–8 **accepted** at the consolidated milestone review (owner, 2026-12-08; `OPEN_DECISIONS.md` SD-45). Uncommitted. Task 9 **NOT STARTED**.
**Authorisation (2026-12-08):** the owner authorised Tasks 4, 5, 6, 7 and 8 to be implemented in sequence, followed by one milestone review. Nothing is staged, committed, pushed or deployed. The SRS and the local `.env` are not modified.
**Sources followed:** SRS v1.4, the approved Phase 2 master plan (§5, §7, §8 Tasks 4–8), the Task 4 plan (`TASK-4-IMPLEMENTATION-PLAN.md`), and decisions SD-01–SD-44, TB approvals (§C.0) and interpretations I-1–I-16 in `docs/OPEN_DECISIONS.md`.

## Provenance labels

| Label | Meaning |
|---|---|
| **SRS** | Required by the SRS text |
| **SD / TB / I / OD** | An owner-approved decision recorded in `docs/OPEN_DECISIONS.md` |
| **IMP-xx** | An implementation decision taken during this milestone under the routine-detail rule. All sixteen were accepted at the milestone review (2026-12-08) and are recorded in `OPEN_DECISIONS.md` §D as SD-46 to SD-61; the IMP labels remain valid references |

## Implementation decisions taken during the milestone (accepted 2026-12-08: SD-46 to SD-61)

| # | Decision | Why it is routine, and its basis | Task |
|---|---|---|---|
| IMP-01 | A stale `version` on `PATCH /api/admin/config` is answered with HTTP 409 and the existing code `VALIDATION_FAILED`, with `errors.version` naming the current version | SD-38 fixes the status (409) and the envelope. The catalogue has no conflict code, and adding one would be a new Team-A-visible code; reusing `VALIDATION_FAILED` adds nothing to the catalogue. `ApiError` lets the raiser choose the status | 4 |
| IMP-02 | Without `TF_CACHE_URL` outside production, the cache is a backend that refuses every operation (`apps.core.cache.UnavailableCache`), so rate-limited endpoints answer 503 instead of running unlimited | Applies SD-40 (fail closed; no in-memory fallback outside tests) to local development before the owner adds the `.env` line | 4 |
| IMP-03 | The OTP failure counter (NFR-SEC-9) counts failures within one cooling-off period: `otp_max_failed_verifications` failures within `otp_cooldown_minutes` set the lock for `otp_cooldown_minutes` | TB-54 gives the count (5) and the lock length (15 min) but no counting window; the cooling-off length is the only configured period that fits | 4 |
| IMP-04 | `tests/conftest.py` defaults `TF_CACHE_URL` to the local cache URL so that tests importing production settings in-process still load them; a subprocess test proves production refuses to start without it | Test bootstrap only; the test settings use an in-memory cache and never connect to it. No existing test was edited | 4 |
| IMP-05 | `update_settings` gained an optional `source_address`, recorded on the `config.changed` audit row | FR-AUD-2 lists "Source address"; the endpoint knows it, the service did not | 4 |
| IMP-06 | Setup-link tokens minted by the email worker (TB-47) carry no `issued_by`; the issuing Admin is on the audit record sharing the email's correlation id | The worker sees only the `EmailLog` row; `issued_by` NULL already means "not recorded on the row" | 6 |
| IMP-07 | The OTP request counter is keyed by account; a resend for an email with no pending account consumes a counter keyed by that email, so known and unknown emails behave identically (429 after the same count) | NFR-SEC-9 limit per account (TB-54) plus FR-TEAM-15i-style enumeration resistance | 7 |
| IMP-08 | On reapplication (OD-12 b) the earlier ID document file is kept, not deleted; its reference is on the `approval_requested` audit record | Deleting evidence behind an Admin decision is irreversible; retention belongs to NFR-PRIV-3 (later) | 8 |
| IMP-09 | A campus not on the active `Campus` list, including "Other" with `campusOther` free text, is refused on `campus` | FR-TEAM-3 ("from the Admin-maintained campus list"); storing free text needs a column (migration) and OD-14's answer | 7 |
| IMP-10 | Consent notice version is the code constant `CONSENT_NOTICE_VERSION = "2026-12-v1"`, stored with `consent_at` | TB-64 approved storing the version; the notice text is Team A's, so the constant must be raised when it changes | 7 |
| IMP-11 | `write_password` also retires every other outstanding credential of the account (live setup links and temporary passwords superseded, live reset tokens and reset OTPs consumed) | Nothing issued before a password change keeps working (FR-RBAC-14b/14c spirit, FR-DATA-27); invisible to the API | 6 |
| IMP-12 | Email retry policy: 5 attempts, backing off 1, 2, 4 and 8 minutes; then `FAILED`. Only the exception type is stored as the error | TB-65/TB-68 approved a retry sweep without numbers; the error text could carry addresses or codes | 5 |
| IMP-13 | A login refused for `PENDING_PASSWORD_SETUP`, `SUSPENDED` or an expired temporary password is audited as `login_failed` (with its outcome) and counts towards the failure limits | FR-RBAC-15 ("failed authentication attempts … audited"); I-5 says the setup check is rate-limited | 7 |
| IMP-14 | A rejection records `approval_reason` and the audit record but leaves `approved_by` / `approved_at` empty | The §16.2 columns are named for approval; the audit record holds who rejected and when (FR-TEAM-14) | 8 |
| IMP-15 | Production now also requires `TF_CREDENTIAL_HMAC_KEY`, `TF_SETUP_LINK_BASE_URL` and `TF_PRIVATE_MEDIA_ROOT` (fail fast at startup); `TF_EMAIL_*` stay optional until OD-02 | NFR-SEC-4 (secrets from the environment), plan §5.7 ("production startup fails fast without it") | 6, 8 |
| IMP-16 | Password and identifier inputs are capped at 4096 / 254 characters | Bounds hashing work per request; not a complexity rule (I-9 unchanged) | 7 |

## Changes to earlier approved code and tests (accepted 2026-12-08 with SD-45; C-1 to C-7 in the acceptance report)

| File | Change | Why |
|---|---|---|
| `backend/tests/core/test_api_contract.py` (**Phase 1 test**) | The catalogue assertion now reads `srs_codes \| TB37_CODES \| TB67_CODES` and pins `TB67_CODES == {"INVALID_CREDENTIALS"}` | TB-67 (approved) adds `INVALID_CREDENTIALS`; the test pinned the catalogue to SRS + TB-37 only. Expectation update only |
| `backend/apps/accounts/middleware.py` (Task 3) | Gate refusals pass through `with_auth_shape`, so on `/api/auth/*` they also carry `error` and `field` | FR-API-11 / TB-38: every error on the auth endpoints has Team A's shape. Status codes, codes and decisions unchanged |
| `backend/apps/core/exception_handler.py` (Phase 1) | Same auth shape on `/api/auth/*`; an `ApiError` with 401 adds `WWW-Authenticate: Session` | TB-38; TB-41 (401 semantics, as DRF already does for its own 401) |
| `backend/tests/security/gate_probe_urls.py` (Task 3 test) | The real URLconf is included minus routes whose names a probe stands in for | Task 7 made `auth-me` and `auth-logout` real; each allowlisted name must belong to exactly one route |
| `backend/tests/security/routes.py` (Task 3 test helper) | `gate_violations` also accepts a factory returning a freshly signed-in client | The real `POST /api/auth/logout` ends the walking session |
| `backend/tests/security/test_security_gate.py` (Task 3 test) | The real-routes walk uses `tests.security.probe_urls` and a fresh session per request | As above; the assertions are unchanged |
| `backend/tests/conftest.py` (shared fixtures) | Defaults for the production-only variables for in-process imports (IMP-04, IMP-15); an autouse fixture empties the cache around every test | Rate-limit counters must not leak between tests |

## Task 5 — Email pipeline

| Item | Status | Delivered |
|---|---|---|
| Outbox `queue_email` (in-transaction, dispatch on commit, broker failure tolerated) | Done | `apps/notifications/service.py` |
| Worker `deliver` (`SKIP LOCKED`, savepoint, retry with backoff, `FAILED`, sanitised error) | Done | `apps/notifications/service.py`, `tasks.py` |
| Phase 2 templates in code; credentials minted at send time (TB-47) | Done | `apps/notifications/templates.py` |
| Beat schedule (retry sweep 60 s, session purge hourly) and Compose `beat` service (TB-68) | Done | `config/settings/base.py`, `docker-compose.yml`, `apps/accounts/tasks.py` |
| Email settings (console in development; SMTP from the environment in production, OD-02 open) | Done | `config/settings/base.py`, `prod.py`, `.env.example` |
| Tests | 16 | `tests/notifications/test_email_pipeline.py` (rollback, commit, retry, sweep, SKIP LOCKED on two connections, worker minting) |
| Manual end-to-end email through the container worker | **Not run** | Needs the owner's `.env` lines and `docker compose --profile workers up`; not started without authorisation |

## Task 6 — Credential services and the password writer

| Item | Status | Delivered |
|---|---|---|
| OTP issue / verify (purpose-bound HMAC, supersession, expiry, single use, purpose mismatch, attempt count, cooling-off lock) | Done | `apps/accounts/credentials.py` |
| Setup tokens, reset tokens, temporary-password records (supersession, expiry, UNIQUE hash) | Done | `apps/accounts/credentials.py` |
| `write_password`, `set_security_state`, `issue_temporary_password` (the only writers) | Done | `apps/accounts/passwords.py` |
| `TF_CREDENTIAL_HMAC_KEY`, `TF_SETUP_LINK_BASE_URL` | Done | settings, `.env.example` |
| Tests | 36 | `tests/accounts/test_credentials.py` (22), `test_password_writer.py` (14) (incl. a source-tree scan for AT-ACC-51 and a runtime-role run) |

## Task 7 — NMIMS signup, OTP verify/resend, login, logout, me

| Item | Status | Delivered |
|---|---|---|
| Team A `auth.js` re-read (read-only, approved 4.7) at `a839085`: field names unchanged since `c6a1456` | Done | Contract below |
| `INVALID_CREDENTIALS` (TB-67) and the auth error union on `/api/auth/*` (TB-38) | Done | `apps/core/errors.py`, `exception_handler.py`, gate |
| Identifiers (email / SAP ID / Unique User ID) and the Unique User ID generator (TB-53) | Done | `apps/accounts/identifiers.py` |
| Signup (NMIMS), OTP verify, OTP resend, login, logout, me | Done | `apps/accounts/services/`, `serializers.py`, `views.py`, `urls.py` |
| Tests | 66 | `tests/accounts/test_signup_nmims.py`, `test_login.py` |

## Task 8 — External signup, ID upload, approval queue and decision

| Item | Status | Delivered |
|---|---|---|
| Private storage, signature-based type check, size limit, system-generated names | Done | `apps/accounts/storage.py`, `PRIVATE_MEDIA_ROOT` |
| External signup (multipart), reapplication (OD-12 b) | Done | `apps/accounts/services/approval.py`, `serializers.py`, `views.py` |
| Queue, ID-document download (attachment, nosniff, sandbox CSP, no-store), decision with row lock | Done | `apps/accounts/views.py`, `urls.py` |
| Tests | 40 | `tests/accounts/test_signup_external.py` (incl. a two-connection decision race) |

## Verification (2026-12-08)

- Full suite: **655 passed** (377 before Task 4; 278 new across nine test files). Ruff check and format clean (119 files). `manage.py check`: no issues. `makemigrations --check`: no changes (**no migration in Tasks 4–8**). `srs_trace check`: OK. SRS sha256 unchanged.
- Stability: the Task 4–8 test files, 300 tests, passed three consecutive runs.
- Mutation probes: 14 security mutants against Tasks 4–8 code, all killed; sources restored and verified.

## Owner actions (never done for you)

Add to the local `.env` (generate the key yourself; never commit it):

```
TF_CACHE_URL=redis://127.0.0.1:56379/1
TF_CREDENTIAL_HMAC_KEY=<output of: py -3.12 -c "import secrets; print(secrets.token_hex(32))">
TF_SETUP_LINK_BASE_URL=http://127.0.0.1:5173/setup-password
```

## Open items carried to the milestone review

- **OD-14** (campus list and "Other" free text): signups work only for campuses loaded into `festival_campus`; the table is empty in the dev database. Nothing is invented (SD-13).
- **Team A contract changes**: `consent: true` is required (NFR-PRIV-2, TB-64; Team A's form has none); `year` takes `1`–`5` or `PG`; `campus` is a listed campus name; external signup is multipart with `id_document`; call `GET /api/auth/me` first for the CSRF cookie, then send `X-CSRFToken`.
- **Per-address limit on OTP verification** is not applied (the per-account cooling-off lock is); NFR-SEC-8 stays Partial.
- **Manual runtime check** (runserver + worker console email) not run: needs the `.env` lines above.

## Task 4 — Configuration and rate limiting

| Checkpoint | Status | Delivered |
|---|---|---|
| T4-A | Done | `apps/festival/service.py`: `current_settings()`, `update_settings()`; `tests/festival/test_config_service.py` (55 tests, including two-connection concurrency and mutation-verified) |
| T4-B | Done | `apps/access/permissions.py` (`IsAdmin`, SD-35), `apps/festival/serializers.py`, `views.py`, `urls.py`; route in `config/urls.py`; `tests/festival/test_config_api.py` (34 tests) |
| T4-C | Done | `config/settings/base.py`, `prod.py`, `test.py` caches; `apps/core/cache.py`; `apps/accounts/throttles.py` (`AttemptLimiter`, `OtpLockout`); `.env.example`; `tests/accounts/test_throttles.py` (31 tests, one against the local Redis) |
| T4-D | Done | This log; traceability regenerated |

**Owner action (SD-42):** add this line to the local `.env` (never edited for you):

```
TF_CACHE_URL=redis://127.0.0.1:56379/1
```

Until it is added, rate-limited endpoints refuse requests locally with 503 (IMP-02); the tests do not need it.

**Traceability after Task 4:** AT-RBAC-01 and FR-RBAC-3 → Tested (complete acceptance test against the real endpoint, SD-44). AT-CFG-07, FR-RBAC-15, NFR-SEC-8, NFR-SEC-9, FR-TEAM-15l → Partial. FR-CFG-12, FR-CFG-13, FR-DATA-18, NFR-SEC-3 stay Partial.

## Milestone acceptance (owner, 2026-12-08)

| Item | Recorded as | Status |
|---|---|---|
| Tasks 4–8, including the seven changes to earlier code and tests | SD-45 | Accepted |
| IMP-01 to IMP-16 | SD-46 to SD-61 | Accepted. IMP-08 (SD-53) **provisional** pending the ID-document retention policy; IMP-09 (SD-54) **interim** pending OD-14; IMP-10 (SD-55): the consent notice text must be agreed with Team A |
| D-1: unknown-email OTP failures uncounted; no per-address verification limit | SD-62 | **Required Task 9 security fix**, done before the rest of Task 9 |
| D-2: console email backend writes OTP codes and setup links to the worker's output | SD-63 | Tracked; development only |
| D-3: no request-level upload size cap | SD-63 | Tracked for Phase 7 |
| Debt: email sent inside the transaction; Redis counter recreated without expiry; earlier ID documents retained | SD-64 | Open technical debt |

| Task | Status |
|---|---|
| 4 Configuration and rate limiting | Accepted |
| 5 Email pipeline | Accepted (manual worker run and real delivery not performed; they need the owner's `.env` lines, OD-02 and authorisation) |
| 6 Credential services and the password writer | Accepted |
| 7 NMIMS signup, OTP, login, logout, me | Accepted |
| 8 External signup, ID upload, approval queue and decision | Accepted |
| 9 Password change, reset, setup, credential issue, forced reset | Accepted 2026-12-08 (SD-65); see `TASK-9-IMPLEMENTATION-PLAN.md` |
| 10–15 | Not started |
