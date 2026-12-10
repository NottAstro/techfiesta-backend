# Phase 2 — Task 3 Implementation Plan: Sessions, Authentication, CSRF and the Security-State Gate

**Status:** approved at Task-3 CP-0 on 2026-12-08. T3-A to T3-D implemented and approved; T3-E (documentation, final traceability and commit readiness) completed on 2026-12-08. Not yet committed. The outcome, the dependencies left to later tasks and the limitations are in §8.
**Branch:** `phase-2/identity-security` at `fa0910b` (Task 2 committed; its migrations applied to the development database).
**Parent plan:** the Phase 2 Implementation Plan (approved at Phase-2 CP-0, 2026-12-06), Task 3; `docs/design/SECURITY_ARCHITECTURE.md` §4, §5 and §7 step 2.
**Decisions:** `docs/OPEN_DECISIONS.md` OD-12, OD-30, TB-10 (trimmed), TB-45, TB-51, I-3, I-4, I-14, SD-16, SD-23–SD-30 (the Task-3 CP-0 decisions), SD-31 (Task 7 login rotation), SD-32 (exact inactivity timeout, decided at the T3-B review) and SD-33 (checkpoint order kept; the AT-ACC-54 replay test against a probe on the real DRF stack).

## Checkpoints

| Checkpoint | Meaning |
|---|---|
| CP-0 | This plan and decisions D-1 to D-8 (approved 2026-12-08) |
| CP-1 | **Not expected.** Task 3 changes no table or column. If a migration ever becomes necessary, work stops and CP-1 is requested with its SQL |
| T3-A … T3-E | Implementation checkpoints; each ends with a report and waits for approval before the next |
| CP-2 | Task complete; the commit is authorised |

## Approved Task-3 decisions (2026-12-08)

| # | Decision | Recorded as |
|---|---|---|
| D-1 | Sliding expiry: every session write sets `last_activity_at` = now and `expire_date` = now + the kind's inactivity timeout, in one statement, so they always agree | SD-23 (as amended by SD-32) |
| D-2 | An anonymous session is never persisted; the account-bound row is inserted only after authentication | SD-24 |
| D-3 | Security state is enforced before account state | SD-25 |
| D-4 | The OD-12 allowlist is exactly eight URL names; the security-state allowlist stays the six FR-RBAC-14p names; no prefix or wildcard matching; tests for every applicable state and HTTP method | SD-26 |
| D-5 | The business action is audited; the invalidation helper and inactivity expiry write no audit record themselves | SD-27 |
| D-6 | `handler400` returns the JSON error envelope (e.g. Django's `SessionInterrupted`), with regression tests | SD-28 |
| D-7 | Phase 1 changes are limited to `config/settings/base.py`, `config/urls.py` (`handler400`) and `apps/core/views.py` (the 400 view) | SD-29 |
| D-8 | This plan lives in the repository | SD-30 |
| Option A (T3-B review) | The inactivity timeout is exact: activity is recorded on every signed-in request; the one-minute write limit (Phase 2 plan §5.3, risk R7) is withdrawn; updates are forward-only and never revive a session | SD-32 |

## 1. Scope

| SRS ID | Delivered in Task 3 | Expected status after Task 3 |
|---|---|---|
| NFR-SEC-2 | Account-bound session engine; `invalidate_account_sessions()`; inactivity middleware | Partial: the triggers (password change, reset, role change, revocation, state change, suspension, logout) arrive with Tasks 6, 7 and 9–11 |
| NFR-SEC-2a | Destructive invalidation (row deletion); a deleted row is never re-created | Tested at T3-C: AT-ACC-54 replays an invalidated session's cookie against a protected DRF endpoint and gets 401 (SD-33: a probe protected only by the global DRF defaults stands in for the Task 7 endpoints) |
| NFR-SEC-3 | Per-kind timeouts from `PlatformSettings` (staff shorter, enforced by a CHECK) | Partial: the logout endpoint is Task 7 |
| NFR-SEC-7 | CSRF-enforcing session authentication for every unsafe method, anonymous included (I-3); a CSRF walk over every real route | Partial: AT-SEC-05 runs at infrastructure scope until real state-changing routes exist; NFR-SEC-7 also covers SQL injection and XSS |
| FR-RBAC-14n, 14o, 14q, 14r | The single deny-by-default gate middleware | Infrastructure scope; AT-ACC-49 full |
| FR-RBAC-14p | Exact-name allowlist | Partial: the allowlisted endpoints are built in Tasks 7 and 9 |
| FR-RBAC-14t | The invalidation primitive that state changes call | Partial: callers arrive in Tasks 6 and 9 |
| FR-DATA-28, FR-RBAC-16 | Account, role and state read fresh on every request; nothing cached in the session | Infrastructure scope (AT-ACC-53 by direct state change; AT-RBAC-10 with grants in Task 11) |
| OD-12 | Account-state gate: `PENDING_OTP`, `PENDING_APPROVAL`, `REJECTED` reach only the eight names; `SUSPENDED` holds no session | Infrastructure scope |

**Not in Task 3:** FR-RBAC-14s and AT-ACC-51 (clearing the state only with a new password; Task 6), the auth endpoints themselves (Task 7), explicit session-key rotation at every login (SD-31, Task 7), purging expired rows on a schedule (Task 5, TB-68).

## 2. Findings that shape the design (Django 5.2.20, read from the installed source)

1. `django.contrib.auth.login()` calls `session.cycle_key()` **before** writing `_auth_user_id`; `cycle_key()` calls `create()`, which saves with `must_create=True` and retries in `while True` on `CreateError`. A naive account-bound store would hit the NOT NULL `account_id`, turn the `IntegrityError` into `CreateError`, and **loop forever**. The store therefore holds the new key in memory until an authenticated account exists, and bounds its own retries.
2. A session loaded from the database must only ever be **updated**. If another request deleted it meanwhile, the update fails (`UpdateError` → `SessionInterrupted`, 400) instead of silently re-creating an invalidated session (NFR-SEC-2a).
3. `create_model_instance()` builds a fresh instance on each save; with a forced update, a `db_default` field would be written as `DEFAULT`, resetting `created_at`. Updates therefore name their columns explicitly.
4. The test client's `session` property and `force_login()` save an anonymous session when no cookie exists; under D-2 that is refused. Tests sign in through a real request (a test-only probe view that calls `login()`), which exercises the real middleware and cookies.
5. `django.contrib.sessions` is not installed (Django documents that a custom engine does not need it), so its `clearsessions` command is unavailable; expired rows are purged by the engine's `clear_expired()` (scheduled in Task 5).

## 3. Architecture

| Part | Responsibility |
|---|---|
| `apps/accounts/session_store.py` | `SessionStore(db.SessionStore)`: model `AccountSession`; key held in memory until authenticated; insert only with an account; loaded sessions only updated, naming `session_data`, `expire_date`, `last_activity_at`; `account` and `kind` (Participant → `PARTICIPANT`, every other role `STAFF`) set at insert; sliding expiry (D-1); bounded `create()` retries; async variants refused (the project is synchronous) |
| `AccountSession.get_session_store_class()` | Returns that store (a method; no migration) |
| `apps/accounts/sessions.py` (T3-B) | `invalidate_account_sessions(account, *, except_key=None)`: one `DELETE … WHERE account_id = %s`; `end_current_session(request)`; `record_activity(key, *, now, timeout)`: the one conditional activity update (below) |
| `apps/accounts/middleware.py` (T3-B, T3-D) | `SessionActivityMiddleware`: takes the request's arrival time once, loads the session as of that instant, and calls `record_activity` on every signed-in request; a session it reports as expired or gone is deleted (I-14), and a row past its recorded expiry is deleted on that same request. `SecurityStateGateMiddleware`: the single gate |
| `apps/accounts/authentication.py` (T3-C) | `CsrfEnforcingSessionAuthentication`, the only DRF authentication class; CSRF enforced on every unsafe method, anonymous included |
| Settings (T3-A, extended later) | Middleware order: `RejectInsecureRequest` (production only), `Security`, `Session`, `Common`, `Csrf`, `Authentication`, `SessionActivity`, `SecurityStateGate`, `XFrameOptions`. `SESSION_ENGINE = "apps.accounts.session_store"`, `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = "Lax"`, `CSRF_USE_SESSIONS = False` |
| `config/urls.py`, `apps/core/views.py` | `handler400` with the JSON envelope (D-6) |
| Tests only | A probe URLconf: a sign-in probe, unannotated / participant-style / staff-style / admin-style / read-only probes, and probes registered under the allowlisted names until the real views arrive |

**Gate rules (T3-D).** `SecurityStateGateMiddleware.process_view` runs for every resolved route and every method, using the account loaded fresh for the request, and matches the exact `view_name`:
1. `PENDING_PASSWORD_SETUP` cannot authenticate at all (FR-RBAC-14d, I-5): the session is deleted; 401 `PASSWORD_SETUP_PENDING`.
2. A `SUSPENDED` account holds no session (OD-12, NFR-SEC-2): a session found for it is deleted.
3. `MUST_CHANGE_PASSWORD` / `FORCE_PASSWORD_RESET` reach only the six FR-RBAC-14p names; everything else, public routes included (I-4), gets 403 `PASSWORD_CHANGE_REQUIRED`. The security state is enforced first (SD-25).
4. A suspended account is then refused 403 `ACCOUNT_NOT_ACTIVE`.
5. `PENDING_OTP`, `PENDING_APPROVAL` and `REJECTED` reach only the eight SD-26 names; everything else gets 403 `ACCOUNT_NOT_ACTIVE`, `APPROVAL_PENDING` or `APPROVAL_REJECTED` (OD-12).

Setting or clearing a security state together with session invalidation is the service of Tasks 6 and 9 (`set_security_state`, the password writer); T3-D proves the gate with the T3-B invalidation primitive, and the gate alone refuses a changed state on the very next request even when nothing was invalidated. The real allowlisted endpoints must be registered under these exact names, without a URL namespace, in Tasks 7 and 9.

**Cookie lifetime.** The server row is authoritative. The browser cookie keeps Django's default lifetime; a cookie that outlives its server row is rejected, and the sliding `expire_date` never depends on the cookie being re-sent with a new expiry.

**Activity and the exact inactivity timeout (SD-32).** Every signed-in request records its activity. The request's arrival time `t` is taken once, on the server (no client timestamp is ever used), and the session is loaded as of `t`. One conditional statement on the one session row both records the activity and decides liveness:

```sql
UPDATE accounts_accountsession
   SET last_activity_at = GREATEST(last_activity_at, t),
       expire_date      = GREATEST(last_activity_at, t) + timeout
 WHERE session_key = key
   AND expire_date > t                    -- not past its recorded expiry
   AND last_activity_at > t - timeout     -- not idle for the full timeout at t
```

- **Boundary.** A session is live at `t` if and only if `t - last_activity_at < timeout`; at exactly the deadline it has expired. The timeout is read fresh for the session's kind on every request, so a shortened timeout applies at once; a lengthened one never revives a session already past its recorded expiry.
- **Outcome.** One row updated: live, and its activity recorded at `t`. No row updated: expired at `t`, or already deleted; the middleware then deletes it (if it still exists) and continues as anonymous.
- **Forward-only.** `GREATEST` keeps a newer instant already written by a concurrent request, so an older request that reaches the row later never moves `last_activity_at` backwards; both columns are computed from the same pre-update values, so `expire_date` always equals `last_activity_at + timeout`.
- **Never revives.** An `UPDATE` cannot create a row, and a session expired at `t` matches no row, so neither a deleted nor an expired session is restored.
- **A request that arrives before the deadline but reaches the database later** is judged at its arrival time `t`: it keeps the session alive unless the session has already been ended by then (by an invalidation, a logout, or a request that arrived after the deadline and reached the row first). PostgreSQL re-checks the `WHERE` clause against the newest committed row after any lock wait, so the outcome is decided by the state the update actually meets, and deletion is final.

**Performance trade-off (accepted with SD-32).** Every signed-in request now costs one session read (the load, as before) and one single-row primary-key `UPDATE`, which also maintains the `expire_date` index. The earlier one-minute write limit (Phase 2 plan §5.3, risk R7) is withdrawn because no throttled design can keep the timeout exact without trusting a client timestamp or a second store. Anonymous requests cost no session query or write.

## 4. Security threats and mitigations

| # | Threat | Mitigation | Test |
|---|---|---|---|
| T1 | Session fixation | No anonymous session is stored; `login()` rotates the key and the CSRF token | A pre-planted cookie is ignored; the key changes at sign-in |
| T2 | An invalidated or expired session re-created by an in-flight request | Loaded sessions are only updated; activity is a conditional `UPDATE … WHERE` (SD-32) | Independent connections: delete mid-request (400 envelope, no row); invalidation and expiry each racing an activity update; out-of-order activity |
| T3 | Endless `create()` loop | Key held in memory until authenticated; bounded retries | Sign-in completes |
| T4 | Replayed cookie | Row deletion | AT-ACC-54 |
| T5 | Stale role, permissions or state | Session holds only the account id, backend and password-hash fingerprint | AT-ACC-53; next-request role change |
| T6 | CSRF, including login CSRF | Enforced for anonymous requests too | CSRF walk (AT-SEC-05) |
| T7 | Gate bypass | One middleware; exact names; every method; catch-all included | Middleware-order test; URL walk × methods; allowlists equal the approved sets |
| T8 | Inactivity bypass, or early or late expiry | Liveness decided in the same conditional statement that records activity, at the request's arrival time; exact boundary | One second before and after the deadline; the exact deadline; the formerly early worst case |
| T9 | Session keys in logs | Existing log redaction; keys never logged | Captured logs contain no session key |
| T10 | Privilege creep | Engine runs as the runtime role; no new grants | Engine exercised as `techfiesta_app` |

## 5. Checkpoints

| CP | Content |
|---|---|
| T3-A | Session engine and its settings; `get_session_store_class()`; `handler400`; tests for T1–T4, stable `created_at`, sliding expiry, the runtime role, AT-ACC-54 |
| T3-B | Invalidation service and inactivity middleware; per-kind timeouts, immediate shortening (I-14), the exact timeout with activity recorded on every request (SD-32), the concurrency races, logout scope |
| T3-C | CSRF-enforcing authentication (401 `AUTHENTICATION_REQUIRED` for an unauthenticated caller, TB-41); CSRF walk (AT-SEC-05, infrastructure); the AT-ACC-54 replay test against a protected endpoint (SD-33) |
| T3-D | Gate middleware (security and account state); allowlist constants; middleware order; URL walk (AT-ACC-49); AT-ACC-46/47/48/50/52/53; OD-12 states; `SUSPENDED` holds no session |
| T3-E | Documentation (`SECURITY_ARCHITECTURE` statuses), traceability regeneration, commit readiness |

## 6. Acceptance criteria

- Every Task 3 test passes on PostgreSQL 17; the existing suite stays green; Ruff and formatting are clean; `makemigrations --check` reports no changes; `srs_trace check` is OK.
- Traceability distinguishes full end-to-end acceptance from infrastructure-scope tests (`scope="infrastructure"`), as listed in §1.

## 7. What must not change

The SRS; Phase 0 documents; `phase-1/foundation` and `main`; the database roles and `core.0001`; the audit app (model, triggers, migrations, service); every Task 2 migration (applied, never edited); the `AccountSession` and `PlatformSettings` schemas; privilege reconciliation and `core.E002`; the existing error codes; `IsAuthenticated` as the DRF default; `RejectInsecureRequestMiddleware` first in production; `/api/health` public and GET-only; the catch-all's `NOT_FOUND` envelope for unrestricted callers.

## 8. Outcome, dependencies and limitations (T3-E, 2026-12-08)

### 8.1 Delivered

| Checkpoint | Delivered |
|---|---|
| T3-A | Account-bound session engine (`apps/accounts/session_store.py`); `AccountSession.get_session_store_class()`; session settings; `handler400` with the JSON envelope (SD-28) |
| T3-B | `invalidate_account_sessions()`, `end_current_session()`, `kind_for`, `record_activity()` (`apps/accounts/sessions.py`); `SessionActivityMiddleware`; the exact inactivity timeout of SD-32, including the store's own saves |
| T3-C | `CsrfEnforcingSessionAuthentication` (`apps/accounts/authentication.py`) as the only DRF authentication class: CSRF on every unsafe request, anonymous included; 401 `AUTHENTICATION_REQUIRED` with `WWW-Authenticate: Session`; the CSRF walk; the AT-ACC-54 replay test (SD-33) |
| T3-D | `SecurityStateGateMiddleware` with the six- and eight-name allowlists (§3, "Gate rules"); the URL walk over the real resolver (AT-ACC-49), which also fails on a policy-breaking route |

### 8.2 Traceability outcome

- **Tested:** NFR-SEC-2a (AT-ACC-54, against a protected DRF endpoint under SD-33) and FR-RBAC-14q (AT-ACC-49, the URL walk with an unannotated endpoint).
- **Partial, waiting for later tasks:** NFR-SEC-2, NFR-SEC-3, NFR-SEC-7 (AT-SEC-05), FR-RBAC-14d, 14l, 14n, 14o, 14p, 14r, 14t, FR-DATA-28; AT-ACC-46, 47, 48, 50, 52, 53 run against probes at infrastructure scope.
- Matrix totals after Task 3: 15 Tested, 49 Partial, 588 Pending (13, 43 and 596 before).

### 8.3 Left to later tasks

| Task | What it must do for the guarantees of Task 3 |
|---|---|
| 5 | Schedule `SessionStore.clear_expired()` (TB-68), so rows past their recorded expiry are purged even if their cookie never returns |
| 6 | `set_security_state` and the password writer: set or clear a security state **and** invalidate the account's sessions in the same transaction (FR-RBAC-14t); clear it only with the new password hash (FR-RBAC-14s, AT-ACC-51); end all sessions on a password change (TB-45) |
| 7 | The auth endpoints, registered under the exact allowlisted names **without a URL namespace**; `GET /api/auth/me` issues the CSRF cookie (I-3); login rotates the session key after every successful login (SD-31) and refuses `SUSPENDED` and `PENDING_PASSWORD_SETUP` (OD-12, I-5); logout calls `end_current_session` and is audited. Then AT-ACC-46/47/48/50 can run against real endpoints |
| 9 | The password-reset and Admin force-reset endpoints, making AT-ACC-52/53 end-to-end |
| 10, 11 | Role change, suspension and permission revocation each invalidate the account's sessions (NFR-SEC-2); AT-RBAC-10 |

### 8.4 Limitations, accepted or to watch

- One single-row `UPDATE` per signed-in request (SD-32); a request the gate refuses is still activity.
- A restricted account is refused on the public health check too (I-4); monitoring calls it anonymously.
- The CSRF walk covers only the two real routes that exist today; being resolver-driven, it covers every later route automatically.
- A non-JSON body is refused with 415 while the CSRF check reads it, before the CSRF verdict; nothing changes either way.
- The browser cookie keeps Django's default lifetime; the server row decides.
- On the Windows development machine the wall clock ticks in about 15.6 ms steps; tests that compare nearby instants use one-second offsets. Linux production clocks are fine-grained.
