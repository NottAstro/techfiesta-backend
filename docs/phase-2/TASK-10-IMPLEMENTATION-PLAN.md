# Phase 2 — Task 10 Implementation Plan: Staff Accounts and the First Admin

**Status (updated 2026-12-08):** CP-0 approved (D-1 to D-11, now SD-70 to SD-80). T10-A, T10-B, T10-C and T10-D are implemented and were accepted checkpoint by checkpoint; the T10-D review found three defects, remediated under owner authorisation as SD-81 to SD-87 (§22). T10-E (no-self-registration walk, FR-RBAC-14m evidence and hold lift) is implemented and reviewed; Task 10 acceptance is pending. The body of this plan is the version approved at CP-0 and is not edited; §22 records where the implementation differs from it. *(The status text approved at CP-0 read: "CP-0 in progress … Nothing is implemented.")*
**Branch:** `phase-2/identity-security`, HEAD `f8bd108`. Tasks 4–9 are accepted (SD-45, SD-65) but uncommitted; the working tree is not clean. Task 10 code does not exist yet: the audit codes `account_created`, `account_suspended`, `account_reinstated` and `role_assigned` are defined but unused.
**Parent plan:** Phase 2 master plan §5.2, §5.3, §7.2 rows 21–25, §8 Task 10. The master plan is not modified.

**Source labels:** **[SRS]** required by SRS v1.4 · **[A: id]** previously approved decision · **[C]** existing implementation convention · **[T10: D-n]** decided by the owner at the Task 10 CP-0 decision review (2026-12-08) · **[P: D-n]** proposal still needing approval.

---

## 1. Objective and scope

Admin (and, for Volunteers only, an Event Coordinator) can create staff accounts that receive a setup link and never a password, list accounts, change a staff account's role, and suspend and reinstate accounts; the first Admin is bootstrapped by a management command; the last active Admin can never be suspended or demoted; no public path creates a staff or Vendor account.

**In scope:** TB-32 endpoints (§5), TB-52 command (§13), TB-69 guard (§9), OD-11 Coordinator scope (§12), OD-29 lifecycle (§10a), AT-RBAC-16 proof (§14), traceability incl. lifting the SD-69 hold on FR-RBAC-14m.
**Out of scope:** Task 11 (named permission grants, capability table, AT-RBAC-10, grant eligibility after a role change), Task 12 (profile), Task 13 (audit read endpoints), Phase 4 (registration and ledger: the "register, earn, spend" half of AT-ACC-17).

## 2. SRS requirement mapping and traceability targets

| ID | SRS text (verified) | Task 10 evidence | Target |
|---|---|---|---|
| FR-RBAC-1 (L290) | "Every account **must** hold exactly one role. Capabilities beyond that role are granted as named permissions (§2.3), never by assigning a second role." No SRS AT | One non-null `role` column with a CHECK over the seven roles; no other role-bearing field or table; create and role change take exactly one role and replace it; a list or second role is refused (§15) | **Tested** (corrected at CP-0 review, below) |
| FR-RBAC-2 (L292) | Staff accounts (Admin, Coin Manager, SideQuest Manager, Event Coordinator, Volunteer, Vendor) **must** be created by Admin; no self-registration for any staff role | Admin create endpoint; OD-11 Coordinator Volunteer path; no public path (§14) | Tested |
| FR-RBAC-7 (L445) | Vendor accounts **must** be created by Admin only; no vendor self-signup | Vendor creatable only by Admin | Tested |
| AT-RBAC-16 (L3880) | "Vendor self-signup attempted → No such path exists" | §14 | Tested |
| FR-RBAC-14a (L568) | Admin creates a staff account without setting or seeing a password; a single-use setup link is emailed | Creation through the API queues the setup-link email | Tested (its ATs AT-ACC-36, 37) |
| FR-RBAC-14d (L574) | Until the link is used: `PENDING_PASSWORD_SETUP`, cannot authenticate | Created in that state | Tested |
| AT-ACC-36 (L3839) | Staff account created with a setup link → Admin never sets or sees a password; link emailed; `PENDING_PASSWORD_SETUP` | Through the real endpoint | Tested |
| FR-RBAC-14m (L600) | Account creation, setup-link issue and consumption, temporary-password issue, forced change, password changes, forced resets audited; never the credential | `account_created` + `setup_link_issued` (the remaining clauses already pass) | Tested; the SD-69 hold is removed at T10-E |
| FR-RBAC-16 (L652) | A role change, permission grant or revocation takes effect on the next request, without re-login | Role-change half only | **Partial**: its AT, AT-RBAC-10 (permission revocation mid-session), is Task 11 |
| NFR-SEC-2 (L644) | Sessions invalidated server-side on password change, reset, role change, permission revocation, security-state change, suspension and logout | Role change and suspension call sites added | **Partial**: permission revocation is Task 11 |
| AT-ACC-17 (L3820) | `SUSPENDED` account attempts to register, earn or spend → all refused | Login refusal only | **Partial**: registration and ledger are Phase 4 |

**FR-RBAC-1 reassessment (CP-0 review).** The requirement's obligation is structural: one role per account, and extra capabilities must never be modelled as a second role. Both are fully provable now: the schema has exactly one role column, which cannot be null and whose CHECK admits exactly one of the seven roles; no code path or table assigns a second role; role change replaces the value. The named-permission mechanism itself (§2.3) is the subject of FR-RBAC-3a–3d and Task 11, not a condition of FR-RBAC-1. With no SRS AT, a full-scope test citing it directly makes it Tested; the existing Phase 1 infrastructure-scope test stays as it is.

## 3. Existing implementation inventory (inspected)

| Area | What exists | Reused for |
|---|---|---|
| `accounts/models.py` | `Role` (7), `ParticipantType` (`STAFF` for non-participants), `AccountState`, `SecurityState`; CHECKs incl. `accounts_account_role_valid` and `accounts_account_role_matches_type` (participant ⇔ NMIMS/EXTERNAL; every other role ⇔ STAFF); case-insensitive unique email | Staff roles = every role except `PARTICIPANT` **[C]**; a staff↔participant role change is impossible at the database level |
| `accounts/managers.py` | `create_account(email, password=None, …)` → unusable password | Creation with no password **[C]** |
| `accounts/credentials.py`, `notifications/` | `retire_setup_credentials`; `queue_email(STAFF_SETUP_LINK)` in the business transaction; the worker mints the link at send time (TB-47), retries, `FAILED` | Creation and reissue emails |
| `accounts/services/staff_credentials.py` (Task 9) | `issue_credentials` (`ACTIVE` staff), `force_reset` (any staff, SD-67), `_staff_target` row lock | D-10 reuse; forced reset of the last Admin unchanged |
| `accounts/passwords.py` | `set_security_state`, `write_password` | Untouched; creation sets `PENDING_PASSWORD_SETUP` at insert time |
| `accounts/sessions.py` | `invalidate_account_sessions(account)` | Role change, suspension **[C]** |
| `accounts/middleware.py`, `services/login.py` | Account loaded fresh per request; suspended sessions deleted and refused; `SUSPENDED` refused at login | FR-RBAC-16 role half; suspension |
| `access/permissions.py` | `IsAdmin` (SD-35) | Admin-only endpoints |
| `audit/` | `record()`; actor and participant FKs are `PROTECT`; codes above; reasons required for suspend, reinstate, role | §11 |
| `core/management/commands/check_db_privileges.py`, `core/pagination.py` | `BaseCommand` / `CommandError` style; `EnvelopePageNumberPagination` | §13, listing **[C]** |
| `docs/design/RELIABILITY_AND_LOCKING.md` | Fixed lock order; transaction-scoped advisory locks for singletons | D-2 |

## 4. Decisions and constraints

### 4.1 Previously approved (binding)

TB-32, TB-52, TB-69 (amended: forced reset of the last Admin stays possible), OD-11, OD-29, I-6, I-8, I-13, SD-35, SD-66, SD-67, SD-68, SD-69 (contents in `OPEN_DECISIONS.md`).

### 4.2 Constraints

One Django project and transaction boundary; thin views, logic in services; append-only audit; `write_password` remains the only password writer; server-side sessions; deny-by-default gate; no new dependency; no hard delete; no secret in audit, log or response; **no migration expected** (§7).

### 4.3 Task 10 decisions (owner, CP-0 decision review, 2026-12-08)

| # | Decision |
|---|---|
| **D-1** Active Admin | An account is an **active Admin** when it is a staff account (`participant_type=STAFF`), `role=ADMIN`, `state=ACTIVE` and `security_state ≠ PENDING_PASSWORD_SETUP`. `MUST_CHANGE_PASSWORD` and `FORCE_PASSWORD_RESET` do not disqualify it |
| **D-2** Last-Admin concurrency | PostgreSQL transaction-scoped advisory lock with **one stable, namespaced key**; every operation that can change the active-Admin set takes it; it is taken **before** any account row lock and held until the transaction ends; concurrent operations cannot leave zero active Admins (§9) |
| **D-3** Suspend / reinstate authority | Admin: any account, participants included. Event Coordinator: Volunteers only. A reason and an audit record are mandatory |
| **D-4** Coordinator listing | Event Coordinators list Volunteers only, enforced on the server |
| **D-5** Admin listing | Admins list all accounts with `role`, `state` and search filters, through a strict field allowlist that never exposes password hashes, OTP or token hashes, temporary credentials, ID documents or private security metadata |
| **D-6** First-Admin recovery | `create_first_admin` refuses if any Admin account exists. `--reissue-setup-link` is allowed only when exactly one Admin account exists and it is a staff account, `ACTIVE`, `PENDING_PASSWORD_SETUP`, with a normalised email equal to the supplied one; it never creates an account or changes a role; it reuses the existing setup-link service and invalidates the previous link (§13) |
| **D-7** Last-Admin refusal | HTTP 409 `VALIDATION_FAILED` in the standard envelope |
| **D-8** Same-role assignment | A role change to the account's current role is refused `VALIDATION_FAILED`; no audit record, no session invalidation, nothing written. A new Task 10 decision (not derived from SD-43, which concerns configuration `PATCH`) |
| **D-9** Optional phone | Optional; when given, validated and normalised by the existing participant phone rules (`serializers.normalise_phone`, `PHONE_PATTERN`). No uniqueness or mandatory rule is added |
| **D-10** Coordinator setup-link reissue | The existing `credential-setup` endpoint: Coordinators may target Volunteers only and issue `SETUP_LINK` only, never temporary passwords, never other staff roles; Admins keep their existing authority |
| **D-11** Credential revocation on suspension | Suspension atomically revokes every credential **issued** to the account before it: setup links, temporary passwords (the issued password itself becomes unusable), password-reset tokens and live OTPs; the suspension and its audit record are written in the same transaction. A password the user chose is not an issued credential and is kept. Details in §10b |

### 4.4 Open proposals

None. D-11 was approved at the final CP-0 corrections (2026-12-08).

## 5. Endpoint contracts (Admin Portal; CSRF on every unsafe method)

| # | Endpoint | Request | Success | Errors |
|---|---|---|---|---|
| 1 | `GET /api/admin/accounts?role=&state=&q=&page=&page_size=` [A: TB-32; T10: D-4, D-5] | `role`, `state` from their enums; `q` matches name, email, SAP ID or Unique User ID (case-insensitive) | `{ok, count, next, previous, results: [summary]}` [C] | 400 invalid filter; 401; 403 |
| 2 | `POST /api/admin/accounts` [A: TB-32, OD-11, I-13] | `{name, email, role, phone?}`; unknown fields refused (no password can be sent) | 201 `{ok, account: summary}`; setup link emailed | 400 `VALIDATION_FAILED` (`email` taken; `role` participant or invalid or a list; `name`; `phone`); 401; 403 |
| 3 | `POST /api/admin/accounts/:id/suspend` [A: OD-29; T10: D-3] | `{reason}` | `{ok, account: summary}` | 400 not `ACTIVE` / no reason; **409 last active Admin** (D-7); 401; 403; 404 |
| 4 | `POST /api/admin/accounts/:id/reinstate` [A: OD-29; T10: D-3] | `{reason}` | `{ok, account: summary}` | 400 not `SUSPENDED` / no reason; 401; 403; 404 |
| 5 | `POST /api/admin/accounts/:id/role` [A: TB-32] | `{role, reason}` | `{ok, account: summary}` | 400 participant role or target, same role (D-8), no reason; **409 last active Admin** (demotion); 401; 403; 404 |
| — | `POST /api/admin/accounts/:id/credential-setup` (Task 9) [T10: D-10] | unchanged | unchanged (SD-68) | 403 for a Coordinator asking `TEMPORARY_PASSWORD` or targeting a non-Volunteer |
| — | `DELETE` on any route above | — | 405 `METHOD_NOT_ALLOWED`; delete means suspend (OD-29) | — |

**Account summary (strict allowlist, D-5):** `{id, name, email, phone, role, participant_type, state, security_state, unique_user_id, created_at}`. **Never:** `password`, any credential or token hash, temporary credentials, `security_state_set_at`/`_by`, approval fields, `id_document_ref`, consent fields, `last_login`. `security_state` is shown because Admins act on it (reissue, forced reset).

## 6. Service-layer design (`apps/accounts/services/staff_accounts.py`, new)

| Function | Transaction and locks | Writes |
|---|---|---|
| `lock_admin_set()` | `SELECT pg_advisory_xact_lock(%s)` with the D-2 key; requires an open transaction | — |
| `count_active_admins(*, excluding)` | inside the caller's transaction, after `lock_admin_set` | — |
| `create_staff_account(data, *, actor, source_address)` | `atomic`; `lock_admin_set()` when `role=ADMIN` | account (`ACTIVE`, `STAFF`, `PENDING_PASSWORD_SETUP`, unusable password); `queue_email(STAFF_SETUP_LINK)`; audit `account_created` + `setup_link_issued` (one correlation id). Duplicate email (or the race `IntegrityError`) → `errors.email` |
| `list_accounts(filters, *, actor)` | read only | — |
| `suspend(account_id, *, reason, actor, source_address)` | `atomic` → `lock_admin_set()` → target row `FOR UPDATE` → scope check → guard | `state=SUSPENDED`; `passwords.revoke_issued_credentials` (D-11, §10b); `invalidate_account_sessions`; audit `account_suspended` with `{"revoked": [...]}` |
| `reinstate(account_id, *, reason, actor, source_address)` | `atomic` → `lock_admin_set()` → target row → scope check | `state=ACTIVE` only (§10a); audit `account_reinstated` |
| `change_role(account_id, *, role, reason, actor, source_address)` | `atomic` → `lock_admin_set()` → target row → checks → guard | `role`; `invalidate_account_sessions`; audit `role_assigned` |
| `_scope_check(actor, target, operation)` | — | §8 rules, applied to the **target row read under lock**, never to request data |

`suspend`, `reinstate` and `change_role` always take the advisory lock (cheap, and the target's Admin status is only known after locking it). Delivery failure on creation leaves a consistent state: the account cannot sign in until a link is used, the `EmailLog` row shows `FAILED`, and the link can be reissued.

## 7. Data model and migration assessment

No migration: roles, states and security states exist; the database already forbids staff↔participant role changes; the audit codes exist; `CredentialSetupToken.issued_by` is nullable for a system-issued link (its model comment names TB-52); the advisory lock needs no schema; staff volume (hundreds) needs no new index. **If a migration turns out to be necessary, work stops for approval.**

## 8. Authorisation matrix

Enforcement layers: (1) the gate (security and account state, unchanged); (2) a DRF permission class on the view — `IsAdmin` (SD-35) or a new minimal `IsAdminOrEventCoordinator` (SD-35 style, replaced by Task 11); (3) the service scope check on the target row read under lock. Grants are never consulted (Task 11).

| Endpoint | Admin | Event Coordinator | Volunteer, Coin Manager, SideQuest Manager | Vendor | Participant | Anonymous |
|---|---|---|---|---|---|---|
| List | all accounts (D-5) | Volunteers only; the `role` filter is forced to `VOLUNTEER` in the service (D-4) | 403 (view) | 403 (view) | 403 (view) | 401 |
| Create | any staff role incl. Admin and Vendor (FR-RBAC-2, 7) | `role=VOLUNTEER` only, else 403 (service) | 403 | 403 | 403 | 401 |
| Suspend / reinstate | any account (D-3); last-Admin guard on suspend | targets with `role=VOLUNTEER` only, else 403 (service) | 403 | 403 | 403 | 401 |
| Change role | staff targets, staff roles; same-role refused; last-Admin guard | 403 (view: `IsAdmin`) | 403 | 403 | 403 | 401 |
| `credential-setup` `SETUP_LINK` | `ACTIVE` staff (Task 9) | Volunteer targets only (D-10, service) | 403 | 403 | 403 | 401 |
| `credential-setup` `TEMPORARY_PASSWORD` | `ACTIVE` staff (Task 9) | 403 (service, D-10) | 403 | 403 | 403 | 401 |
| `force-password-reset` | any staff (SD-67) | 403 (view, unchanged) | 403 | 403 | 403 | 401 |

Target types: role change accepts staff targets only (participant targets 400; the database forbids the change anyway). Suspend / reinstate accept any account for Admin (D-3). A Coordinator who is suspended, restricted or demoted mid-session loses access on the next request (gate; fresh role).

## 9. Last-Admin invariant and concurrency (D-1, D-2, D-7)

### 9.1 Lock, key, order and guard

- **Key:** one 64-bit constant derived once from the namespaced name `"techfiesta.accounts.admin_set"` (the first 8 bytes of its SHA-256, as a signed integer), defined once in `staff_accounts.py` as `ADMIN_SET_LOCK_KEY` and asserted unchanged by a test. `lock_admin_set()` runs `SELECT pg_advisory_xact_lock(ADMIN_SET_LOCK_KEY)` and refuses to run outside a transaction.
- **Lock-order rule (binding for every caller):** the advisory lock is the **first** lock of its transaction: taken before any account, token or other row lock, and never after one. Then the target account row (`SELECT … FOR UPDATE`), then any token rows (Task 9 order: account before token), then whatever `write_password`, `set_security_state`, `invalidate_account_sessions` or the email queue lock inside the same transaction. The lock is released only at commit or rollback.
- **Guard:** under these locks, an operation that would remove an account from the active-Admin set (D-1) runs `count_active_admins(excluding=target)`; if it is 0 → 409 `VALIDATION_FAILED` (`errors.account`), nothing written. Operations that only add members or change nothing need no guard but still take the lock when they can change membership, so every count is taken against a serialised set.
- **Transaction boundary:** each operation, including audit, session invalidation and credential revocation, is one `transaction.atomic()`.

### 9.2 Every operation that can change active-Admin membership (inspected: all writers of `role`, `state`, `security_state`)

| Operation (module) | Effect on the active-Admin set (D-1) | Advisory lock | Guard |
|---|---|---|---|
| `create_staff_account(role=ADMIN)` (Task 10) | none: a new Admin is `PENDING_PASSWORD_SETUP` | yes | — |
| `create_first_admin` normal / `--reissue-setup-link` (Task 10) | none (pending) | yes | refuses if any Admin exists (TB-52, D-6) |
| **`complete_setup` (Task 9, `services/password.py`) for an Admin** | **+1**: `PENDING_PASSWORD_SETUP → NONE` through `write_password` | **yes (Task 9 dependency, §9.3)** | — |
| `issue_credentials` `TEMPORARY_PASSWORD` (Task 9, `staff_credentials.py`) | +1 when the Admin was pending (→ `MUST_CHANGE_PASSWORD`, which counts); otherwise none | **yes (dependency)** | — |
| `issue_credentials` `SETUP_LINK` on an **active** Admin (Task 9) | **−1** (→ `PENDING_PASSWORD_SETUP`, which does not count) | **yes (dependency)** | **yes (dependency): 409 if it would leave zero** |
| `issue_credentials` `SETUP_LINK` on a pending Admin | none | yes (same path) | — |
| `suspend` (Task 10) | −1 if the target is an active Admin | yes | yes |
| `reinstate` (Task 10) | +1 if the reinstated Admin qualifies under D-1 | yes | — |
| `change_role` to `ADMIN` / from `ADMIN` (Task 10) | +1 if the target qualifies / −1 if it was active | yes | yes (demotion) |
| `force_reset` (Task 9) | none: `FORCE_PASSWORD_RESET` still counts | no | — (TB-69 amended) |
| `change_password`, `complete_reset` (Task 9) | none: the account already counts (`MUST_CHANGE_PASSWORD` / `FORCE_PASSWORD_RESET` / `NONE` → `NONE`); a pending account can do neither (no session; SD-66) | no | — |
| External approval (Task 8), signups, login, logout | none (participants only, or no state change) | no | — |

### 9.3 Task 9 code dependencies (approved by CP-0; implemented in T10-B)

Task 9 code is not modified during planning. Implementing D-2 and D-11 requires these changes to accepted Task 9 modules, each preserving every Task 9 behaviour except where stated:
1. `services/password.complete_setup`: open the transaction with `lock_admin_set()`, then lock the account, then the token (today it locks account then token; the order of those two is unchanged). No behaviour change.
2. `services/staff_credentials.issue_credentials`: `lock_admin_set()` before `_staff_target`; for `SETUP_LINK` on an active Admin, the last-Admin guard. **Behaviour change:** issuing a setup link to the last active Admin is refused 409 (it would leave zero active Admins under D-1). A forced reset of the last Admin stays allowed (TB-69 amended).
3. `passwords.py` (the single password writer, FR-RBAC-14s): new `revoke_issued_credentials(account, *, now)` for D-11 (§10b). It is the only new password write and lives in the same module, so no second password-writing path is introduced; the AT-ACC-51 source scan keeps passing.

### 9.4 Concurrency test strategy

- **Why not the transactional fixture:** `django_db(transaction=True)` ends every test with Django's `flush`, a `TRUNCATE` of all tables; the audit table's statement-level trigger refuses `TRUNCATE` for every role (TB-49; `tests/audit/test_audit_append_only.py`), and disabling it is not allowed. The default `django_db` wraps the test in one transaction, so it cannot commit.
- **How the tests run:** each test starts two worker threads, each with its own database connection and its own transaction, calling the **actual service operations** (`suspend`, `change_role`, `issue_credentials`, `complete_setup`, `call_command("create_first_admin")`). A test hook placed immediately after `lock_admin_set()` lets the first operation pause while it holds the lock; an observer connection checks that the second operation is waiting on the **same** advisory lock (`pg_locks` `locktype='advisory'` with the key's `classid`/`objid`; `pg_stat_activity.wait_event='advisory'`). The first operation then commits; the second proceeds, **observes the committed result** and is refused (or succeeds when that is correct). Assertions: at least one active Admin at the end; exactly the expected committed audit records (the winner's), none for a refused operation; probe data addressed by id.
- **Scenarios:** (1) two active Admins suspend each other; (2) demotion against suspension; (3) the last-but-one Admin completes setup while the other active Admin is being suspended (the suspension waits, then sees the new active Admin and succeeds), and the reverse order (the suspension commits first and is refused only when it would leave zero); (4) a setup link issued to one active Admin while the other is suspended; (5) two concurrent `create_first_admin` runs (one Admin, one `account_created`); (6) two role changes on one account.
- **Isolation without hooks or custom ordering:** these tests commit rows that can never be deleted (audit rows are append-only and its foreign keys are `PROTECT`), and several existing tests assert whole tables empty (`not Account.objects.exists()` in `tests/accounts/test_signup_nmims.py` and `test_signup_external.py`; `not EmailLog.objects.exists()` in `tests/notifications/test_email_pipeline.py`). They therefore live in a separate test tree, **`backend/tests_committed/`**, outside `testpaths = ["tests"]`: the default `pytest` run never collects them, and they run as a second, separate invocation (`pytest tests_committed`) that gets **its own throwaway test database**, created and dropped by pytest-django's normal lifecycle. No marker, no collection hook, no ordering; a small `conftest.py` there only empties the cache around each test, as `tests/conftest.py` does. They must not be run with `--reuse-db`. They cite no SRS ID (the trace tool reads `backend/tests`), so traceability does not depend on them.

## 10. Session invalidation

| Call site | Sessions ended | Effect |
|---|---|---|
| Suspend | all (`invalidate_account_sessions`, in the suspend transaction) | Next request anonymous (401); login refused `ACCOUNT_NOT_ACTIVE` |
| Role change | all (in the role transaction) | Next request anonymous; after signing in again the new role applies; role is never stored in a session (FR-RBAC-16, FR-DATA-28) |
| Same-role request (D-8) | none | Refused before any write |
| Create, reinstate | none needed (no session can exist) | — |

## 10a. Reinstatement lifecycle (OD-29, D-3; Task 9 behaviour preserved)

| Before | Operation | After | Notes |
|---|---|---|---|
| `ACTIVE`, any security state | suspend | `SUSPENDED`, **same** security state | Sessions ended; issued credentials revoked (D-11, §10b) |
| `SUSPENDED`, `NONE` | reinstate | `ACTIVE`, `NONE` | Can sign in again |
| `SUSPENDED`, `PENDING_PASSWORD_SETUP` | reinstate | `ACTIVE`, `PENDING_PASSWORD_SETUP` | Still cannot authenticate; needs a (reissued) setup link; no reset (SD-66) |
| `SUSPENDED`, `MUST_CHANGE_PASSWORD` | reinstate | `ACTIVE`, `MUST_CHANGE_PASSWORD` | If the state came from a temporary password, that password was made unusable at suspension (§10b): the account cannot sign in with it, recovers through the emailed reset or a fresh Admin issue. Otherwise signs in restricted and must change the password |
| `SUSPENDED`, `FORCE_PASSWORD_RESET` (e.g. SD-67) | reinstate | `ACTIVE`, `FORCE_PASSWORD_RESET` | Signs in restricted; clears only through the emailed reset (OD-30 b) |
| any state other than `ACTIVE` | suspend | refused 400 | §6.1: only `ACTIVE → SUSPENDED` |
| any state other than `SUSPENDED` | reinstate | refused 400 | — |

Reinstatement writes `state` only. It never touches `security_state`, `security_state_set_*`, the password, the role or credentials, so it cannot clear `PENDING_PASSWORD_SETUP`, `FORCE_PASSWORD_RESET` or `MUST_CHANGE_PASSWORD` (FR-RBAC-14s: states clear only with a new password). A reinstated Admin counts as active again only under D-1.

## 10b. Credential revocation on suspension (D-11)

`suspend` calls `passwords.revoke_issued_credentials(account, now=now)` inside its transaction, after the target row is locked and before the audit record. It:
1. supersedes every live setup link and temporary-password record (`retire_setup_credentials`);
2. **if a live temporary-password record existed, makes the account's password unusable** (`set_unusable_password`, inside `passwords.py`, the single password writer). Retiring the record alone is not enough: the password hash would still be the temporary password, and with its record gone `temporary_password_expired()` would no longer find it, so the password would work again after reinstatement **without its expiry**. A password the user chose themselves (no live temporary-password record) is not touched;
3. consumes every live password-reset token and every live OTP of any purpose;
4. returns the kinds revoked, recorded on the `account_suspended` audit record as `{"revoked": ["setup_link", "temporary_password", "reset_token", "otp"]}` (kinds only, never a value; the key does not trip the credential guard).

**Security state:** no transition. `MUST_CHANGE_PASSWORD` stays correct (the account must still set its own password before anything else), `PENDING_PASSWORD_SETUP` stays correct (it still needs a setup link), `FORCE_PASSWORD_RESET` stays (cleared only by the reset, OD-30 b). Account state (`SUSPENDED`) and security state remain independent: suspension writes only `state`, and revocation touches only credentials and, in case 2, the unusable password; neither clears or sets a security state (FR-RBAC-14s: a state clears only with a new password).

**After reinstatement:**

| Security state at suspension | Fresh credential |
|---|---|
| `MUST_CHANGE_PASSWORD` from a temporary password | Its password is unusable. The account self-recovers through the emailed reset (`ACTIVE`, reset-eligible under SD-66), or an Admin issues a new temporary password or setup link |
| `PENDING_PASSWORD_SETUP` | The old link no longer works; an Admin (or a Coordinator, for a Volunteer, D-10) reissues the setup link; no reset (SD-66) |
| `FORCE_PASSWORD_RESET` | Its own password still exists but the gate restricts it; the emailed reset clears it |
| `NONE` | Unaffected: signs in with its own password |

**Failure:** suspension, revocation, session invalidation and the audit record are one transaction; any failure rolls back all of them, the account stays `ACTIVE` with its credentials, and the request answers 500 `SERVER_ERROR`. Revocation never runs outside a suspension.

## 11. Audit catalogue (existing codes)

| Action | Actor | Target / participant | Reason | Status fields | Metadata |
|---|---|---|---|---|---|
| `identity.account_created` | Admin, Coordinator, or `SYSTEM` (command) | `("account", id)`; participant none | — | new `ACTIVE` | `{"role": r, "mechanism": "setup_link"}` |
| `identity.setup_link_issued` | same | same | — | new `PENDING_PASSWORD_SETUP` | — (D-6 reissue adds `{"reissue": true}`) |
| `identity.account_suspended` | Admin or Coordinator | same; participant set when the target is a participant | required | `ACTIVE → SUSPENDED` | `{"revoked": [kinds]}` (D-11) |
| `identity.account_reinstated` | Admin or Coordinator | same | required | `SUSPENDED → ACTIVE` | — |
| `access.role_assigned` | Admin | same | required | old role → new role | — |

`actor_role` shows whether an Admin or a Coordinator acted. No credential, email or name is recorded. Refusals (scope, guard, same role, validation) write no audit record.

## 12. Event Coordinator Volunteer workflow (OD-11, D-4, D-10)

List Volunteers → create a Volunteer (`role` must be `VOLUNTEER`) → the Volunteer receives the setup link → reissue it if needed (`credential-setup`, `SETUP_LINK`) → suspend / reinstate the Volunteer with a reason. Every target is re-read under lock and must still be a Volunteer; anything else is 403 `FORBIDDEN`.

## 13. `create_first_admin` (TB-52, D-6)

`manage.py create_first_admin --email <e> --name <n> [--reissue-setup-link]` in `apps/accounts/management/commands/` (conventions of `check_db_privileges`). One transaction; `lock_admin_set()` first.
- **Normal mode:** if any account has `role=ADMIN` (any state) → `CommandError`, nothing written (TB-52). If the email (case-insensitive) belongs to any account → `CommandError`. Otherwise create the Admin exactly as §6 (`ACTIVE`, `STAFF`, `PENDING_PASSWORD_SETUP`, unusable password), actor `SYSTEM`; queue the setup-link email (the worker mints it; `issued_by` NULL = SYSTEM); audit `account_created` + `setup_link_issued`.
- **`--reissue-setup-link`:** allowed only if exactly one account has `role=ADMIN`, and it is `STAFF`, `ACTIVE`, `PENDING_PASSWORD_SETUP`, with a normalised email equal to `--email`. It retires earlier setup credentials (`retire_setup_credentials`) and queues a new setup-link email; audit `setup_link_issued` (`{"reissue": true}`), actor `SYSTEM`. It never creates an account and never changes a role; any other situation → `CommandError`, nothing written.
- No password is accepted or printed. Output: the account id and that a link was queued. In development the email appears in the worker console (SD-63).

## 14. No self-registration (AT-RBAC-16, FR-RBAC-2, FR-RBAC-7)

Inspected: the only public account-creating routes are `auth/signup/nmims` (role fixed to `PARTICIPANT`/`NMIMS` in `services/signup.py`) and `auth/signup/external` (`PARTICIPANT`/`EXTERNAL` in `services/approval.py`); neither serializer has a `role` field. Tests: a walk of every route reachable anonymously, asserting the exact set of public routes; role and type injection (`VENDOR`, `ADMIN`, …) into both signups, asserting only participants are created; the create endpoint refuses anonymous callers and every non-authorised role.

## 15. Test matrix

| Area | Tests (file) |
|---|---|
| AT-ACC-36, FR-RBAC-14a, 14d | `test_staff_accounts.py`: Admin creates each staff role → 201, `PENDING_PASSWORD_SETUP`, no password in any response, link emailed through the worker, login `PASSWORD_SETUP_PENDING`, the link then sets the password |
| FR-RBAC-1 | one role column, non-null, CHECK; no other role-bearing field; create and role change accept one role and replace it; a list of roles or a missing role refused; database refuses `NULL` and unknown roles |
| FR-RBAC-2, 7 | creation by Admin; 403 for every other role; Vendor only by Admin |
| AT-RBAC-16 | `tests/security/test_no_self_registration.py` (§14) |
| Duplicates, validation | email taken (case-insensitive); concurrent duplicate (`IntegrityError` mapping); participant role; unknown fields; phone (D-9) |
| Listing (D-4, D-5) | filters, search, pagination; the exact field allowlist (no hash, credential, ID document or private metadata); Coordinator sees Volunteers only even with another `role` filter |
| Role change (FR-RBAC-16 half, NFR-SEC-2) | every session ends; the next request is anonymous; the new role applies after sign-in; same role refused with no audit and no session change (D-8); participant role or target refused |
| Suspension / reinstatement (D-3, §10a) | sessions end; login `ACCOUNT_NOT_ACTIVE`; reason required; each §10a row, including that reinstatement keeps `PENDING_PASSWORD_SETUP`, `MUST_CHANGE_PASSWORD` and `FORCE_PASSWORD_RESET`; participants suspended and reinstated by Admin |
| D-11 (§10b) | after suspension and reinstatement: an old setup link, reset token and OTP are refused; a temporary password no longer signs in (and the user's own password still does for a `NONE` account); the reset flow then recovers a `MUST_CHANGE_PASSWORD` account; the audit record lists the revoked kinds; a failure injected after revocation rolls everything back |
| OD-29 | `DELETE` 405; no hard delete |
| TB-69, D-1, D-7 | last active Admin: suspend 409, demote 409, `DELETE` 405; forced reset still allowed and audited; an Admin pending setup does not count; `MUST_CHANGE_PASSWORD` / `FORCE_PASSWORD_RESET` Admins count |
| D-2 concurrency | `backend/tests_committed/test_admin_set_concurrency.py`: §9.4 scenarios 1–6 with real competing services on two connections, the same advisory key observed in `pg_locks`, the second operation observing the first's committed result, never zero active Admins, audit rows as stated |
| §9.3 dependencies | setup link to the last active Admin refused 409; setup completion and temporary-password issue take the lock; all Task 9 tests still pass unchanged |
| TB-52, D-6 | `test_create_first_admin.py`: first run; refusal when any Admin exists; email conflict; `--reissue-setup-link` only for the sole pending Admin (each disqualifying condition tested); no password anywhere; audit actor `SYSTEM` |
| OD-11, D-10 | `test_coordinator_volunteers.py`: create, list, reissue, suspend, reinstate Volunteers; 403 for other roles, temporary passwords, role changes |
| FR-RBAC-14m | audit content of every operation; no credential in metadata; SD-69 hold removed |
| Regression | full suite (726 at planning time); gate and CSRF walks cover the new routes automatically |

Requirements stay Partial where their acceptance criteria depend on later work (FR-RBAC-16, NFR-SEC-2, AT-ACC-17); no requirement is marked Tested from a single related test.

## 16. File-level plan

| File | Change |
|---|---|
| `backend/apps/accounts/services/staff_accounts.py` | new: §6, §9 |
| `backend/apps/accounts/management/__init__.py`, `commands/__init__.py`, `commands/create_first_admin.py` | new: §13 |
| `backend/apps/accounts/serializers.py`, `views.py`, `urls.py` | create, role, reason, list-filter serializers; summary; five routes; `CredentialSetupView` permission widened (D-10) |
| `backend/apps/accounts/services/staff_credentials.py` | Coordinator scope for `SETUP_LINK` (D-10) |
| `backend/apps/access/permissions.py` | `IsAdminOrEventCoordinator` |
| `backend/apps/accounts/services/password.py`, `services/staff_credentials.py`, `passwords.py` (Task 9) | §9.3 dependencies: the advisory lock in `complete_setup` and `issue_credentials`, the setup-link guard, `revoke_issued_credentials` |
| `backend/tests_committed/conftest.py`, `backend/tests_committed/test_admin_set_concurrency.py` | the separate committed-row session (§9.4); no change to `pyproject.toml` or `tests/conftest.py` |
| `scripts/srs_trace.py`, `backend/tests/traceability/test_srs_trace_held.py` | remove the FR-RBAC-14m hold once its evidence passes (SD-69) |
| `backend/tests/accounts/test_staff_accounts.py`, `test_create_first_admin.py`, `test_coordinator_volunteers.py`, `backend/tests/security/test_no_self_registration.py` | new tests |
| `docs/phase-2/TASK-10-IMPLEMENTATION-PLAN.md`, `docs/REQUIREMENT_TRACEABILITY.md` | results; regenerated matrix |

## 17. Dependencies and blockers

No blocker. CP-0 approval covers the three Task 9 code dependencies of §9.3. Depends on accepted Tasks 3, 5, 6, 9 code. A real first-Admin email in development needs the owner's `.env` lines and a running worker; tests do not.

## 18. Checkpoints and stop conditions

| CP | Content | Exit criteria |
|---|---|---|
| **CP-0** | This plan, D-1 to D-11, the §9.3 Task 9 dependencies | Owner approval |
| T10-A | Staff creation and listing (Admin), audit, summary allowlist, FR-RBAC-1 tests | AT-ACC-36 through the API; listing tests; focused tests and full suite green |
| T10-B | Suspend (with D-11 revocation), reinstate, role change, last-Admin guard and advisory lock, the §9.3 Task 9 dependencies, `tests_committed` | §10a, §10b, TB-69 tests green; `pytest tests_committed` green; all Task 9 tests unchanged and green |
| T10-C | Coordinator scope (OD-11, D-4, D-10) | Scope tests green; Task 9 credential tests unchanged and green |
| T10-D | `create_first_admin` (TB-52, D-6) incl. concurrency | Command tests green |
| T10-E | AT-RBAC-16 walk, traceability (SD-69 hold), docs, full verification | All checks green; report; **stop for acceptance** |

**Stop and report** if: a migration is needed; an SRS conflict or a security decision not covered here appears; an approved API contract would change incompatibly; a Task 1–9 regression cannot be fixed within Task 10; a critical defect is found outside Task 10.

## 19. Verification commands (from `backend/`)

```
uv run --env-file ../.env pytest -q -p no:cacheprovider tests/accounts/test_staff_accounts.py tests/accounts/test_coordinator_volunteers.py tests/accounts/test_create_first_admin.py tests/security/test_no_self_registration.py
uv run --env-file ../.env pytest -q -p no:cacheprovider                  # the default suite (tests/)
uv run --env-file ../.env pytest -q -p no:cacheprovider tests_committed  # its own throwaway database
uv run ruff check . ; uv run ruff format --check .
uv run --env-file ../.env python manage.py check
TF_DB_ROLE=owner uv run --env-file ../.env python manage.py makemigrations --check --dry-run
py -3.12 -I ../scripts/srs_trace.py check
sha256sum ../docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md
```

## 20. Risks and unresolved items

| # | Item | Handling |
|---|---|---|
| R1 | Grants held by an account whose role changes may become ineligible (e.g. Proctor) | Task 11 owns grant eligibility; Task 10 leaves grants untouched |
| R2 | The advisory lock is a new runtime pattern in Phase 2 | One helper, one fixed key, transaction-scoped; proven by real two-connection tests (D-2) |
| R3 | Committed rows from the D-2 tests remain until their test database is dropped | Separate `tests_committed` session with its own throwaway database; no `--reuse-db` (§9.4) |
| R4 | First-Admin email undeliverable (OD-02) | Development: worker console; D-6 reissue |
| R5 | AT-ACC-17 register/earn/spend | Partial until Phase 4 |
| R6 | Coordinator event scoping (FR-RBAC-6) | Not Task 10; Volunteers are not event-scoped in the SRS |
| R7 | Issuing a setup link to the last active Admin becomes a 409 (§9.3 item 2), a new refusal on a Task 9 endpoint | Follows from D-1 and the invariant; approved with CP-0; tested |

## 21. Proposed `OPEN_DECISIONS.md` §D entries (to be added at Task 10 acceptance; not added now)

| Proposed | Text |
|---|---|
| SD-70 | D-1: an active Admin is a staff account with role `ADMIN`, state `ACTIVE` and security state other than `PENDING_PASSWORD_SETUP`; `MUST_CHANGE_PASSWORD` and `FORCE_PASSWORD_RESET` do not disqualify it (TB-69) |
| SD-71 | D-2: every operation that can change active-Admin membership (creating an Admin, `create_first_admin`, initial setup completion, temporary-password and setup-link issue, suspension, reinstatement, role change) is serialised by one transaction-scoped PostgreSQL advisory lock with a stable namespaced key (`techfiesta.accounts.admin_set`), taken as the first lock of its transaction and held until it ends; removals are guarded against leaving zero active Admins, including a setup link issued to the last active Admin |
| SD-72 | D-3: Admin may suspend and reinstate any account, participants included; an Event Coordinator only Volunteers; reason and audit mandatory; only `ACTIVE → SUSPENDED` and `SUSPENDED → ACTIVE` |
| SD-73 | D-4: Event Coordinators list Volunteers only, enforced in the service |
| SD-74 | D-5: Admins list all accounts with `role`, `state` and search filters through a strict field allowlist (no credential, hash, ID document or private security metadata) |
| SD-75 | D-6: `create_first_admin` refuses if any Admin account exists; `--reissue-setup-link` only for a sole Admin that is staff, `ACTIVE`, `PENDING_PASSWORD_SETUP`, with the supplied normalised email; it reuses the setup-link service, invalidates the previous link, never creates an account or changes a role |
| SD-76 | D-7: a last-Admin refusal is HTTP 409 `VALIDATION_FAILED` in the standard envelope |
| SD-77 | D-8: a role change to the current role is refused `VALIDATION_FAILED` with no audit record and no session invalidation (a Task 10 decision, independent of SD-43) |
| SD-78 | D-9: the optional staff phone reuses the participant phone validation; no uniqueness or mandatory rule |
| SD-79 | D-10: Event Coordinators reissue Volunteer setup links through the existing `credential-setup` endpoint, `SETUP_LINK` only and Volunteer targets only; Admin authority unchanged |
| SD-80 | D-11: suspension atomically revokes credentials issued before it (setup links, temporary passwords, whose password becomes unusable, reset tokens, live OTPs) in its own transaction, through `passwords.py`; security state is unchanged; a user-chosen password is kept |

## 22. Implementation notes: differences from the CP-0 plan (added 2026-12-08)

The sections above are the plan as approved at CP-0. Where the implementation differs, this section is authoritative.

| Plan reference | As implemented |
|---|---|
| Header ("Task 10 code does not exist yet"), §9.1 and §16 | `lock_admin_set`, `ADMIN_SET_LOCK_KEY`, `is_active_admin`, `count_active_admins` and `guard_last_active_admin` live in `backend/apps/accounts/admin_set.py`, not `services/staff_accounts.py` |
| §16 file-level plan | Also created: `apps/accounts/services/first_admin.py`, `apps/accounts/integrity.py` (SD-87), `tests_committed/race.py`, `tests_committed/test_first_admin_concurrency.py`, `tests_committed/test_credential_email_worker_races.py`, `tests/accounts/test_staff_account_lifecycle.py`, `tests/accounts/test_integrity_mapping.py`, `tests/notifications/test_stale_credential_emails.py`, `tests/core/test_committed_suite_isolation.py` |
| §9.4 and §16 ("no collection hook", "no change to `tests/conftest.py`") | Owner-authorised deviation (SD-85): both conftests refuse the other suite's items; `tests_committed` refuses `--reuse-db` and checks the database name before its raw cleanup; `tests/conftest.py` pins the rate-limit clock |
| §10b (D-11) | Suspension also cancels every queued credential email of the account (SD-81, SD-80) |
| Forced reset (Task 9 behaviour, SD-67) | Refused for `PENDING_PASSWORD_SETUP` accounts (SD-82) |
| §15 regression count ("726 at planning time") | After T10-D remediation and T10-E: exact counts in the overnight milestone report |
| §18 T10-E | `tests/security/test_no_self_registration.py` (AT-RBAC-16, FR-RBAC-2, FR-RBAC-7); `tests/accounts/test_credential_audit_trail.py` (FR-RBAC-14m, full scope); `HELD_PARTIAL` emptied; `tests/accounts/test_credentials.py` credential-search helper restricted to text columns (flake fix) with the hash proven equal to the HMAC |
| Email worker | Locks the account before minting and refuses stale credential emails (SD-81); bounded by `EMAIL_TIMEOUT` (SD-86) |
| Login, password change | Temporary-password expiry under any security state (SD-83); `change_password` re-checks pending setup, suspension and reuse of the temporary password under the row lock (SD-84) |

Open questions raised by the reviews: OD-35 (temporary password replacing a pending setup link) and OD-36 (a reset request straddling a suspension). Both are needed for Task 10 acceptance.
