# Phase 2 close report (Task 15)

**Status: FUNCTIONALLY COMPLETE. Committee-accepted with conditions; owner sign-off (CP-Z) pending.**
- **Prepared:** 2026-12-09, during the owner-delegated autonomous run.
- **Decision record:** `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md`.
- **Not done:** Phase 2 is **not** closed and nothing is committed. Closing it, ratifying the decisions and committing are the owner's acts.

## 1. Tasks

| Task | Content | Status |
|---|---|---|
| 0–3 | Branch and records, audit log, identity schema, sessions, CSRF, gate | Owner-accepted and **committed** (`847fb22`, `cd4fb48`, `fa0910b`, `f8bd108`) |
| 4–8 | Configuration and rate limits, email pipeline, credentials, signup, login, external approval | Owner-accepted (SD-45); uncommitted |
| 9 | Password change, reset, setup, credential issue, forced reset | Owner-accepted (SD-65); uncommitted |
| 10 | Staff accounts, first Admin, T10-D remediation (SD-81 to SD-87), T10-E | **Committee-recommended** (C-15). Owner acceptance of SD-70 to SD-87 pending |
| 11 | Permission grants (`apps/access`), per-request effective-permission selector, revocation ends sessions, expiry sweep | **Committee-accepted with conditions**: owner ratification of C-1 to C-8 (OD-33, OD-34) |
| 12 | Profile editing; email and SAP re-verification by OTP | **Committee-accepted with conditions**: OD-38 P-2, P-3 interim; P-7 decided 2026-12-09 (field names only, SD-88); OD-42 |
| 13 | Audit reading (`/mine`, admin list, CSV export) | **Committee-accepted with conditions**: OD-39 (C-14, C-16) |
| 14 | Security regression suite (route registry, trigger walk, enumeration, CSRF walk, credential sweep), `CONVENTIONS.md` v1 draft, `SECURITY_ARCHITECTURE` | **Committee-accepted** (code review and security review, both closure-checked) |
| 15 | This report and the final verification | Done; CP-Z pending |

Every task in this run passed security review and code review, followed by a closure check. Conditions and their fixes are listed in the status document, §2 and §3.

## 2. Final verification (orchestrator, 2026-12-09 06:49 IST)

| Check | Result |
|---|---|
| `ruff check` / `ruff format --check` | Clean; 185 files formatted |
| `manage.py check` | No issues |
| Main suite (throwaway DB) | **1690 passed**, 1 strict xfail (a low contract observation, being fixed). Includes the in-suite `makemigrations --check` test (no changes) and the credential sweep |
| `tests_committed` (two-connection races) | **59 passed** |
| `srs_trace check` | OK: 652 requirements, 385 ATs, 0 unmapped |
| `check --deploy` (prod settings, placeholder env values on the command line) | Only `security.W021` (OD-04) |
| SRS sha256 | `4647b826…d8d6520e`, unchanged |
| Containers | db, redis and worker running |

**Not verifiable in this run.** Development-database access was forbidden:
- `migrate` on the dev DB;
- `check_db_privileges`;
- the `runserver` / `curl` manual walk.

**Disclosure.** Read-only `django_migrations` SELECTs reached the dev DB through the command-line `makemigrations --check` before the rule breach was noticed. See status §2a.

## 3. Traceability against the master plan §3.1 targets

**Matrix totals:** 84 Tested, 41 Partial, 527 Pending, out of 652.

| Target | Achieved | Shortfall and reason |
|---|---|---|
| 79 requirements Tested | **74** | See the table below |
| 65 full acceptance tests | **63** | AT-ACC-01 and AT-ACC-10: their "cannot register" clause needs Phase 4 registration |
| 4 partial acceptance tests | 4, as planned | AT-ACC-17, AT-RBAC-10 (probe), AT-SEC-06, AT-SEC-08 (infrastructure scope) |
| 1 deferred acceptance test | 1 | AT-ACC-13 |

**The five Tested targets not reached:**

| Requirement | Why it is not Tested |
|---|---|
| FR-RBAC-3d | Held: grant scope arrives in Phase 4.3 / 4.8 |
| FR-TEAM-50 | Held: OD-38 P-2 and P-3 are owner decisions |
| FR-TEAM-4 | Needs Phase 4 (AT-ACC-01) |
| FR-TEAM-8, FR-TEAM-11 | Need Phase 4 (AT-ACC-10) |

**Corrected over-claim:** NFR-SEC-8 is held Partial, because rate-limited Phase 4 endpoints do not exist yet.

**Tested, but resting on rulings the owner has not ratified:**
- NFR-SEC-2 (C-1, C-18)
- FR-RBAC-3a, FR-RBAC-8, FR-RBAC-9 (C-2 to C-7)
- FR-AUD-4, FR-AUD-5, AT-AUD-04 (C-14, C-16)
- FR-RBAC-14d (C-9)
- FR-RBAC-14g, FR-RBAC-14l (SD-82, SD-83)
- FR-RBAC-1, FR-RBAC-2, FR-RBAC-7 (SD-70 to SD-87)
- FR-TEAM-3 (test-only campus names, OD-14)

## 4. Security posture at close

- **Open findings:** no critical, high or medium findings remain open.
- **Fixed during this run:**
  - The OD-36 reset race.
  - The reapplication password guess (now limited per account).
  - Grant and revoke deadlocks (three paths).
  - The resend PENDING_OTP 429 oracle (a real enumeration leak).
  - Missing session-trigger coverage.
  - Two credential-sweep blind spots.
  - An audit `OverflowError` 500.
  - CSV formula-injection gaps.
- **Recorded debt:** see the status document.
  - Audit export is a GET with no rate limit.
  - `created_at` is trusted.
  - The resend timing gap (C-19).
  - OD-41: activation does not end other sessions.
  - OD-42: no notice to the old address after an email change.
  - One reset counter spans all of an account's identifiers.
  - Sweep blind spots: `RequestFactory`, `AsyncClient`.

## 5. Owner-only items for CP-Z

1. Ratify, or overturn, the committee rulings C-1 to C-24 and C-12a, and SD-70 to SD-87.
2. Decide the open decisions:
   - OD-38 (P-2, P-3 and the FR-TEAM-11 freeze question; P-7 decided 2026-12-09);
   - OD-42, OD-37, OD-41;
   - OD-14 (campus list);
   - OD-04 (origins and cookies; also the `__Host-` CSRF cookie recommendation).
3. Run, on the development database:
   - `migrate` (no new migrations this run);
   - `check_db_privileges`;
   - the manual runtime walk (§12 item 7 of the master plan).
4. Commit Tasks 4 to 14 under the D-GIT identity, in reviewable commits.
5. Share `docs/api/CONVENTIONS.md` v1 with Team A, if and when you choose.
6. Add `TF_CACHE_URL` and the other production variables to deployment configuration (Phase 7).
