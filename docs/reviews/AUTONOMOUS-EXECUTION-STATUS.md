# Autonomous execution status

**Run:** autonomous multi-agent run, started 2026-12-09 04:36 IST. The owner delegated routine and evidence-backed decisions to a specialist committee (architect, security-auditor, database-engineer, integration-engineer, backend-engineer, qa-engineer, code-reviewer; frontend-engineer once Phase 3 starts).
**Rules in force:**
- No staging, commits, pushes, merges, PRs or deploys.
- The SRS and `.env` files are never modified.
- No dev-database access, read-only queries included.
- Tests run only on pytest-django's throwaway `test_*` database.

**Decision labels used in this run:**
- **Committee decision (fully supported):** the SRS or an earlier owner decision establishes the behaviour.
- **Committee decision (provisional):** the SRS is ambiguous, so the most conservative reversible option was chosen. The owner may overturn it.
- **Owner decision required:** a new business rule or an SRS change would be needed. The task is bounded instead.

## 1. Verified starting state (2026-12-09 04:36 IST)

| Check | Result |
|---|---|
| Branch | `phase-2/identity-security` |
| HEAD | `f8bd108` |
| Working tree | 0 staged, 21 modified, 76 untracked, 0 stashes |
| SRS sha256 | `4647b82694aec0b9712951711b60cbb397491d37de37a331dd07a7d7d8d6520e` (matches the baseline) |
| Custom agents | All eight present in `.claude/agents/` |

**Test-database isolation (mission §7):**
- `config/settings/test.py` connects as the owner role only so pytest-django can create the throwaway database.
- pytest-django creates `test_<TF_DB_NAME>` and drops it after each run. `pyproject.toml` has no `--reuse-db` or `--keepdb`.
- The committed suite refuses to run unless connected to a `test_*` database (`tests_committed/conftest.py::assert_throwaway_database`).
- The only privilege statements are per-database (`ALTER DEFAULT PRIVILEGES … IN SCHEMA public`, core migration 0001), so no cluster-wide role is changed.
- Neither suite reads development data. Both suites are therefore treated as isolated.
- No direct dev-database query is run in this session.

## 2. Progress

| Item | Status |
|---|---|
| Re-verification of the reported Milestone A and B results | **Done (04:40 IST).** 1232 + 34 passed; ruff, `check`, `makemigrations --check` clean; `srs_trace` OK (652 requirements, 0 unmapped) |
| Committee round 1: OD-33 to OD-40, Task 10 closure, Task 11–15 scope | **Done.** §3; code-reviewer challenge adopted (§3.2). Recorded in `OPEN_DECISIONS.md` (OD-33 to OD-40, new OD-41) and in the Task 12 and 13 plans |
| C-10 (OD-36 fix) and C-12 (OD-40 limit) | **Implemented** by backend-engineer: `services/password.py`, `services/approval.py`, `serializers.py`, `views.py`, plus 9 new tests. Implementer reports 1241 + 34 passing. Security and code review in progress |
| C-12a (implementer policy call, adopted, provisional) | Every taken-email refusal on external signup counts toward the per-account login-failure limit and is audited (`email_taken` / `invalid_credentials`). Counting only `REJECTED` accounts would let a 429 reveal rejected applicants. The DoS exposure equals login's own |
| C-10 / C-12 reviews | **Security: ACCEPT WITH CONDITIONS. Code review: ACCEPT WITH CONDITIONS.** Conditions: a named exception instead of `ValueError`; move the per-address check below the new-email branch; counter test for C-12a; per-address test; `FOR UPDATE` query assertion; metadata shape; public dummy hash; test naming. `CONVENTIONS.md` and the OD-40 row were updated by the orchestrator. **All 8 conditions fixed** (named `ReapplicationRefused`; per-address check after the new-email branch; C-12a counter test; per-address test; `FOR UPDATE` capture test; metadata `identifier_kind`; public `DUMMY_PASSWORD_HASH`; test renamed). Items 2 and 3 were mutation-proven and restored byte-exactly. Implementer's run: 1344 passed. **C-10 / C-12: committee ACCEPT** |
| Task 11 (permission grants) | **Implemented** (backend-engineer): `apps/access/{capabilities,selectors,services,serializers,views,urls,tasks}.py`, a `permissions.py` extension, `change_role` revocation, the `account_payload` selector, the capability swap in `accounts/views.py`, a beat entry. 65 tests in `tests/access/`, plus 2 lifecycle tests. **QA:** `tests_committed/test_grant_concurrency.py` (19 two-connection tests, 6 consecutive green runs, 5/5 mutation proofs caught). **Security: ACCEPT WITH CONDITIONS** (L-2 actor security state; L-3 pre-lock authority check; I-3, I-4). **Code review: ACCEPT WITH CONDITIONS** (S1 sweep lock order; S2 AT-RBAC-11 scope consistency; S3/S4 NFR-SEC-2 and FR-RBAC-3d over-claim → `HELD_PARTIAL`; S5 festival config capability; nits). **All conditions fixed** (L-2, L-3 pre-lock check, I-3, I-4, S1 holder `KEY SHARE` lock order, S2, S3/S4 `HELD_PARTIAL` for NFR-SEC-2 and FR-RBAC-3d, S5, S6, N2–N5) and mutation-proven. **Closure check: all 16 closed.** It found one new deadlock (Admin-to-Admin grant vs suspension), fixed by a pre-lock refusal of an ineligible target role in `grant_permission` (kept out of the shared pre-check, so an Admin can still revoke a stale grant). Proven by a committed race (5/5 green) and a mutation. Implementer's run: `tests/access` + `tests/traceability` 80 passed; `tests_committed` 59 passed. **Task 11: COMMITTEE ACCEPTED WITH CONDITIONS.** Conditions: owner ratification of C-1 to C-8; AT-RBAC-10 / FR-RBAC-16 stay Partial (probe) until Phase 4.8; FR-RBAC-3d and NFR-SEC-2 are held Partial. Recorded and **not changed:** L-1 / N1 (non-Admin grantors can tell account or grant existence and role class from 404-vs-403; inherent to C-6 and the Task 10 `_locked_target` precedent). I-1: grant-then-revoke works as a forced sign-out. I-2: grants revive after reinstatement. Both are for owner awareness |
| QA observation: login takes no row lock | **Checked; covered.** A session inserted just after a suspension is deleted and refused by the gate on its next request (`middleware.py:107-141`); grants are re-evaluated per request |
| Test-database isolation between concurrent agents | Added opt-in `TF_TEST_DB_SUFFIX` to `config/settings/test.py` (default unchanged). Each agent's pytest runs on its own `test_<name>_<suffix>` throwaway database |
| Task 12 (profile) | **Implemented** (backend-engineer): `services/profile.py`, `ProfileView`, the `OtpVerifyView` purpose branch, profile serializers, and the `PROFILE_OTP` worker-currency rule in `credentials.py`. 98 tests in `test_profile*.py`, 2 committed races. **Security: ACCEPT WITH CONDITIONS** (M1 no notice to the old address → **OD-42 recorded for the owner**; L1 shared OTP allowance → fixed with a distinct `profile:` key; L2/L3 recommendations). **Code review: ACCEPT WITH CONDITIONS** (S1 lingering pending entries; S2 non-object body 500; S3 over-claiming markers; S4 audit evidence lost on delete; nits). **All fixed**; mutations caught. **Closure check: ACCEPT** (two display/docstring nits left as debt). **FR-TEAM-50 held Partial** in `HELD_PARTIAL` until the owner decides OD-38 P-2 and P-3. **Task 12: COMMITTEE ACCEPTED WITH CONDITIONS** (owner decisions P-2, P-3, P-7; OD-42; P-7 decided 2026-12-09, SD-88) |
| Task 14 (security regression, Team A contract) | **Items 1, 2, 3, 5 and 6 done** (QA): `test_route_registry.py` (31-route inventory, C-17 public set, anonymous behaviour walk); `test_session_trigger_walk.py` (12 real-endpoint triggers plus planted-row setup case; replayed cookies refused); `test_enumeration.py` (8 states × resend and reset); CSRF real-route walk at full scope with no-side-effect assertions; AT-ACC-46/47/50 on real routes. Every mutation caught (applied in memory via a scratchpad pytest plugin). **C-18 applied:** NFR-SEC-2 hold lifted (Tested). QA's run: 1566 passed. **Item 4 done** (QA): `tests/security/credential_sweep.py` plus an autouse fixture in `tests/conftest.py`. It sweeps every request and response body, redacted log text, and AuditLog and EmailLog rows in every test. 27 self-tests; no leak found; in-memory mutants caught by 338 and 86 tests. AT-SEC-08 and NFR-SEC-4 stay Partial (infrastructure). **Docs done** (integration-engineer): `CONVENTIONS.md` (§2, §4.1, new §4.2, §6.1–6.2, new §6.7, §6.8, §9a, §11–§13a; still v1 DRAFT, not shared) and `SECURITY_ARCHITECTURE.md` (IMPLEMENTED markers with test pointers; stale TB-49, allowlist count and CSRF class name corrected; new §4.4, §4.5, §5.3a). **Code review: ACCEPT WITH CONDITIONS.**
  - S1: no proof that the sweep's verdict hook fails a test.
  - S2: the inactivity case has no control.
  - S3: NFR-SEC-3 promoted to Tested without a ruling.
  - S4: NFR-SEC-2's Tested status rests on C-1 and C-18.
  - S5: three unnecessary exemptions.
  - Nits N1–N6. Docs D1/D2 fixed by the orchestrator.

**Security review: ACCEPT WITH CONDITIONS.**
  - **C1 (Medium, real defect):** resend reveals PENDING_OTP state. The signup's own OTP shares the `account:{pk}` budget, so a just-signed-up email hits 429 one attempt early. The enumeration test masked this by building the account with a factory. **Fix in progress** (backend-engineer).
  - **C2:** the trigger walk lacks clearing of FORCE_PASSWORD_RESET (FR-RBAC-14t "set or cleared"). C-18 is conditional on adding it.
  - Items 3–6: the sweep reads only AuditLog/EmailLog (extend it to every text column and the session data); headers and streaming bodies are not swept; the CSRF walk accepts any 403.
  - Items 7–10: recorded (one reset counter across an account's identifiers; header comparison; C-19; other sweep blind spots).

**QA fix batch queued** after the evidence-gap batch. |
| **Task 15 verification (orchestrator, 06:07 IST)** | `ruff check` and `ruff format --check` clean (181 files); `manage.py check` clean; `makemigrations --check`: no changes; **main suite 1593 passed** (150 s, with the credential sweep active); **`tests_committed` 59 passed**; `srs_trace check` OK (652 requirements, 385 ATs, 0 unmapped); SRS sha256 unchanged. `check --deploy` with prod settings (non-secret placeholder env values on the command line; `.env` untouched) reports only `security.W021` (OD-04). **Not runnable in this run** (dev-database access forbidden): `migrate`, `check_db_privileges`, the `runserver` / `curl` manual walk; `docker compose ps` not needed. Commits are the owner's act |
| Phase 3 plan | `docs/phase-3/PHASE-3-IMPLEMENTATION-PLAN.md` drafted by the architect. Reviewed by frontend-engineer (GO with corrections) and security-auditor (ACCEPT WITH CONDITIONS; HIGH: `no-referrer` would break CSRF via `Origin: null`, so the referrer policy is `same-origin`). Amendments A-1 to A-12 recorded in plan §14. Start of P3-A depends on the Phase 2 close assessment (in progress) |
| Task 13 (audit reading) | **Implemented** (backend-engineer): `apps/audit/{selectors,serializers,csv_export,export,views,urls}.py`, `AUDIT_EXPORT_MAX_ROWS` setting, 37 test cases (74 collected) in `tests/audit/test_audit_reading.py`, including the FR-AUD-4 chunking proof. Implementer's run: 1343 passed, 1 stale-doc failure fixed by `render`. **Security: ACCEPT WITH CONDITIONS** (F-1 `/mine` target-id allowlist; F-3 Cf/NFKC escaping; F-4 repeated parameters. Debt: F-2 GET export without a rate limit; F-5 `created_at` backdating; F-6/F-7 informational). **Code review: ACCEPT WITH CONDITIONS** (EVENT_COORDINATOR in the FR-AUD-5 role set; mutation-proof ordering; stale `map.toml` API column; date-only `to` semantics; unused `select_related` loading account rows; render after commit; tie-break test; nits). **Committee decision C-16:** a date-only `to` covers the whole Kolkata day (exclusive bound = next day 00:00); a date-time `to` stays exclusive. Fully supported by user expectation; chunks still neither overlap nor gap. **All conditions fixed** (7/7 mutations caught; audit tests 28 → 127). **Closure check: ACCEPT WITH CONDITIONS.** It found an `OverflowError` 500 on `to=9999-12-31`, an inverted export comment, the date ruling not yet in OD-39 or the plan, and nits. All fixed: the engineer did the code items; the orchestrator verified them in code, fixed the remaining always-true assertion, and recorded the ruling. `tests/audit`: 127 passed, ruff clean. **Task 13: COMMITTEE ACCEPTED WITH CONDITIONS** (owner ratification of OD-39 / C-14 / C-16; debt: GET export without a rate limit, `created_at` trusted). Note: the Tested statuses of FR-AUD-4, FR-AUD-5 and AT-AUD-04 rest on committee (not owner) resolutions of OD-39 |

## 2a. Disclosure: development-database reads (found 2026-12-09 06:09 IST)

The command-line `TF_DB_ROLE=owner … manage.py makemigrations --check --dry-run` runs Django's migration-history consistency check. That reads the `django_migrations` table of the configured database, which is the development database.

- **Who ran it:** the orchestrator ran it several times (04:40, 06:07 and others). The backend-engineer agents ran it in their verification steps for Tasks 11, 12 and 13, and for the C-10 / C-12 and Task 11 fixes.
- **Impact:** every run was a read-only SELECT; nothing was written. It still breaches this run's rule against any dev-database access, read-only queries included.
- **Found by:** the architect's Phase 2 close assessment.
- **Remediation:** the command is withdrawn from this run's verification list (see §5). The same check runs inside the suite on the throwaway database (`tests/accounts/test_account_model.py`, the makemigrations test), and that is the evidence used from now on.
- `manage.py check` and `check --deploy` open no database connection (`apps/core/checks.py`) and remain in use.

## 3. Decisions made by the committee

**Round 1 (2026-12-09).** Architect, security-auditor, database-engineer and integration-engineer each assessed the items independently. Consolidated by the orchestrator below. Where the reviewers disagreed, both positions are recorded. The code-reviewer challenge is in §3.2.

**Naming:** committee rulings in this run are numbered C-1, C-2 and so on. They are unrelated to the SRS_ANALYSIS conflict IDs (C-02, C-03, C-22 …) cited elsewhere.

### 3.1 Consolidated resolutions (C-1 … C-15)

| # | Item | Resolution | Evidence | Status |
|---|---|---|---|---|
| C-1 | OD-33 | An **explicit revocation deletes all of the target's sessions** in the revoking transaction. A **grant** ends no session. An **expired** grant ends no session; it simply stops counting on the next request (per-request evaluation). | NFR-SEC-2 names "permission revocation". FR-RBAC-16 and AT-RBAC-10 still hold, because the next request is refused without any sign-out. FR-RBAC-9 separates lapse from revocation. Precedent: role change already ends sessions (Task 10). All four reviewers agree. | Grant and revoke: fully supported. Expiry: provisional |
| C-2 | OD-34, B-21 | **Catalogue confirmed:** `PROCTOR`, `SIDEQUEST_MANAGE` and `SIDEQUEST_REVIEW` are grantable; `EVENT_MANAGE` is implicit and never stored (DB CHECK). **Who grants:** Admin grants all. SideQuest Manager grants or revokes `PROCTOR` only. Event Coordinator grants or revokes `PROCTOR` **to Volunteers only**. **Who may hold:** `PROCTOR` goes to a SideQuest Manager, Event Coordinator or Volunteer; a Volunteer must be `ACTIVE` with security state `NONE` (OD-31). `SIDEQUEST_*` goes to Event Coordinators only. Every target must be `ACTIVE`. Admin, participant and other-role targets are refused. **No self-grant or self-revoke** for anyone. **Vetoed by security:** a non-Admin granting `SIDEQUEST_*`; any self-grant; grants cached in the session. | FR-RBAC-3a/3b (L298–307), FR-RBAC-8 (L457), §15.4a L3273, §2.2.3, §2.2.4 L404, OD-31, SD-15. | Catalogue and Admin-only `SIDEQUEST_*`: fully supported. Event Coordinator → Volunteers only, and the self-grant ban: provisional |
| C-3 | Effective permission (security precondition) | A grant counts only when: it is not revoked; its `expires_at` is null or later than the request time; the holder's **current role** is eligible for the permission; and the account is `ACTIVE`. It is evaluated per request by one selector (used by the permission class, `/me` and the grants view) and is never cached. **Also:** `change_role` revokes, in the same transaction, every live grant the new role cannot hold. This is audited as `access.permission_revoked` with the role change's correlation id. | Security and DB reviews (a demoted Coordinator keeps `SIDEQUEST_*`; a grant would revive on re-promotion); FR-RBAC-16 (per request). | Provisional (defence in depth) |
| C-4 | Duplicate grants | **One live grant per (account, permission).** The service enforces it under the target row lock, because a partial unique index cannot express expiry. A duplicate returns 400 `VALIDATION_FAILED` on `permission`. A `scope` in the request is refused: scope arrives with Phase 4.3/4.8, so FR-RBAC-3c stays Partial. | DB review §1 (no migration); security precondition 3. | Provisional |
| C-5 | Grant and revoke locking | One transaction, in this order: actor and target rows in **ascending pk order** (target `FOR UPDATE`, actor `FOR SHARE`); re-check role, state and authority; the grant rows `FOR UPDATE`; insert or revoke; delete the target's sessions (revoke only); audit. **No advisory lock** (grants never change the active-Admin set, SD-71). | DB review §2: the deadlock analysis rules out target-only locking (mutual grants deadlock) and actor `FOR UPDATE` (deadlocks with suspend). | Fully supported (technical) |
| C-6 | Endpoints | **`POST /api/admin/permissions/grant`:** body `{account_id, permission, expires_at?}` → 201 `{ok, grant}`. **`POST /api/admin/permissions/revoke`:** body `{grant_id, reason?}` → 200 `{ok, grant}`; this is the CP-0 master plan §7.1 #18 shape. Revoking a grant that is not live returns 400 on `grant_id`. **`GET /api/admin/accounts/<id>/grants`:** Admin only (FR-RBAC-3d); standard paginated envelope, every grant with `status` (`ACTIVE`, `EXPIRED`, `REVOKED`), `scope: null` and its expiry. **Errors** (existing codes only): unknown account → 404; wrong grantor or out-of-scope target → 403. The grant body takes no `reason`; the SRS does not ask for one. A non-Admin grantor gets the grant id from the grant response. | SRS §15.4a; master plan §7.1 #17, #18, #28 (approved at CP-0); TB-41, TB-42; integration review. | Fully supported |
| C-7 | Expiry sweep (FR-AUD-1 "permission expiry") | Celery beat task, about every 60 s. Sweepers are serialized with a transaction-level advisory lock. Candidates are locked `FOR UPDATE SKIP LOCKED`, then checked again in a **new statement** for an existing `access.permission_expired` row (`target_type="permission_grant"`) before writing one. Actor is SYSTEM; metadata carries `expires_at`. The sweep never touches sessions. No migration. | DB review §3 (the snapshot race), SD-63 / TB-68. | Fully supported (technical) |
| C-8 | Capability table | `apps/access/capabilities.py` encodes the §2.4 rows for Phase 2 (master plan §5.6). Correction: `ISSUE_CREDENTIALS` includes the Event Coordinator's Volunteer setup-link reissue (SD-79). `HasCapability` replaces `IsAdmin` and `IsAdminOrEventCoordinator` **with no behaviour change**, and route tests pin it. | Architect review §8. | Fully supported |
| C-9 | OD-35 | **Allow.** A temporary password supersedes a pending setup link and moves the account to `MUST_CHANGE_PASSWORD`; the queued link email is cancelled (SD-81). Recorded as an interpretation of FR-RBAC-14d. | §2.5.1 fallback (L580); I-13 (otherwise FR-RBAC-14e–14i could never be reached); FR-RBAC-14c (supersession). Architect and security agree. | Fully supported (interpretation) |
| C-10 | OD-36 | **Close it.** The reset request locks the account row, re-checks `reset_eligible`, and queues the OTP email in that same transaction. A suspension now either happens first (nothing is queued) or cancels the queued email. The response and its 500 ms floor are unchanged. | Security review's "cheap fix"; architect would accept the residual instead. Closing it is the conservative choice. | Fully supported (security improvement, no contract change) |
| C-11 | OD-37 | **Keep the pending-state allowlist unchanged** (SD-26 / OD-12 list the reachable names exactly), and document "log out first" in `CONVENTIONS.md`. **Disagreement recorded:** the security auditor would add the routes per state (`PENDING_OTP`: verify and resend; `REJECTED`: external signup) under conditions: the session's account must match the body email; the session rotates on activation; `auth-login` stays off both lists. Changing the gate's allowlist alters an owner-approved security policy (SD-26), so it stays an **owner decision**; the workaround carries no risk. **Low finding, now debt:** an anonymous OTP verification that activates an account does not end that account's other (pending) sessions. | SD-26, OD-12, FR-RBAC-14p, I-4. | Owner decision required for any change |
| C-12 | OD-40 | **Adopt.** The reapplication password check runs `LOGIN_FAILURES_PER_ACCOUNT`, with the same key as login, before checking. A mismatch increments the account and address counters and is audited as `identity.login_failed` with `metadata.channel="reapplication"`. Hashing work is equalised across the taken-email branches, so response timing does not reveal a rejected applicant. | FR-RBAC-15 (L650): failed authentication is limited per account **and audited**. Architect and security agree. | Fully supported (shared scope provisional) |
| C-13 | OD-38, Task 12 P-1…P-10 | See the table under this one. | | |
| C-14 | OD-39, Task 13 P-1…P-8 | P-1 a, P-2 a, P-3 (plus no `metadata` or `source_address` on `/mine`), P-4, P-5, P-6 a **for Phase 2 only** (flagged against FR-AUD-4's "full audit history"; revisit before ledger volume arrives), P-7, P-8 a. **Export:** stays `GET` (TB-33 approved); the security auditor recommends `POST` (low; leaks no data), which is recorded as debt. **Rules:** every CSV cell is escaped against formula injection (`= + - @`, TAB, CR, LF and the full-width forms); the export fetches cap + 1 rows once, with no separate COUNT; content negotiation is ignored. Task 13 uses `VIEW_FULL_AUDIT` from C-8, so it follows Task 11. | FR-AUD-4, FR-AUD-5, I-15, TB-33; security and DB reviews. | Mixed; see the plan's P-labels |
| C-15 | Task 10 acceptance | **Accepted by the committee.** The evidence was re-run on 2026-12-09 at 04:40 IST: 1232 + 34 passed, ruff, `check` and `makemigrations --check` clean, `srs_trace` OK. T10-A to T10-E and SD-81 to SD-87 were independently reviewed earlier in this session (code-reviewer ACCEPT; security conditions closed). OD-35 and OD-36 are resolved by C-9 and C-10. **The owner's ratification of SD-81 to SD-87** (business-facing items: SD-82 force-reset refusal, SD-83 temporary-password expiry) remains open at owner level. | Architect review, "Task 10 acceptance"; verification run in §2. | Accepted with conditions |

**C-13 Task 12 (P-1 to P-10):**

| P | Resolution | Status |
|---|---|---|
| P-1 | Participants only. Staff accounts get 403 `FORBIDDEN`. | Provisional |
| P-2 | Email and SAP changes for `ACTIVE` accounts with security state `NONE` only. Direct fields are editable while `ACTIVE` or `PENDING_OTP`. `PENDING_APPROVAL` (fields under Admin review, FR-TEAM-11) and `REJECTED` (corrections go through reapplication, OD-12 b) are refused with their state codes. | Provisional |
| P-3 | `institution` and `city` are not self-editable. | Provisional (narrows FR-TEAM-50) |
| P-4 | The `current` password is required for an email or SAP change. A wrong one returns 401 `INVALID_CREDENTIALS` on `current` and counts toward the password-change failure limit. | Provisional (beyond the SRS) |
| P-5 | **Extended.** On confirmation: cancel credential emails to the old address, retire the live reset OTP and token, and retire any pending `SAP_CHANGE` OTP. | Fully supported (SD-81) |
| P-6, P-8, P-9 | As drafted. | Fully supported |
| P-7 | **(b) Field names only**, with no values in the audit row. **Disagreement:** architect and security accepted (a). (b) is the reversible choice: values in the append-only log can never be removed later (NFR-PRIV-1), whereas (b) can be widened. | Provisional |
| P-10 | Shapes as in §2. `pending` is always present (`[]` when empty), and each entry carries `expires_at`. `campusOther` is accepted and ignored, as at signup. Signed-in confirmation goes through `otp/verify` and is selected by an explicit `purpose`; the anonymous path is unchanged. | Provisional |

### 3.2 Code-reviewer challenge (2026-12-09 04:51 IST): approve with changes; all changes adopted

The code-reviewer agreed with C-1, C-2, C-5, C-8, C-10, C-11, C-12 and C-14 (P-1, P-3). Its required changes are adopted below. **Where this section and §3.1 differ, this section wins.**

| # | Change adopted |
|---|---|
| C-3 | The single selector also requires a Volunteer holder of `PROCTOR` to have security state `NONE` (OD-31). The selector replaces the ad hoc query in `account_payload` (`serializers.py`). Task 10 role-change tests are extended, not weakened, to expect the extra `access.permission_revoked` rows. |
| C-4 | **Consequence recorded (provisional):** with one live grant, extending a shift means revoking and re-granting, and the revoke signs the holder out (C-1). The owner may later prefer overlapping grants or an expiry-extension operation. |
| C-6 | **Blocking fix.** `GET /api/admin/accounts/<id>/grants` is also open to SideQuest Managers and Event Coordinators, **limited to `PROCTOR` grants on targets within their authority** (Event Coordinator: Volunteers only). Without this they could not revoke grants they didn't make, breaking FR-RBAC-8 "revocable at any time", §2.4 L513 and §2.2.3. Admins see every grant. The approved revoke shape `{grant_id, reason?}` is unchanged. |
| C-7 | The sweep audits only grants that are not revoked. Its advisory lock key is distinct from the active-Admin key. |
| C-9 | Relabelled **provisional (interpretation)**: it departs from the literal "until the link is used" (FR-RBAC-14d, L574). Added to the v1.5 errata candidates (OD-24). |
| C-11 | The low finding (an activating anonymous OTP verification does not end the account's other sessions) is recorded in `OPEN_DECISIONS.md` (OD-41), not only here. |
| C-13 P-2, P-3 | **Owner decision required.** OD-12 / SD-26 put `auth-profile` on the allowlist for `PENDING_OTP`, `PENDING_APPROVAL` and `REJECTED`, so refusing every edit would override an owner decision. **Interim, pending the owner:** the draft plan's option (a). Pending states may change direct fields only; email and SAP changes are for `ACTIVE` / `NONE` accounts only; `institution` and `city` are not self-editable. The FR-TEAM-11 concern (details changing during Admin review) is raised to the owner in OD-38. |
| C-13 P-7 | **Owner decision required.** The rationale in §3.1 was wrong: NFR-PRIV-1 governs access, not retention, and rows written without values cannot be backfilled. **Interim:** (a) before and after values, the choice of the architect and the security auditor. The confirmation audit row also carries the `PendingProfileChange` id. **Superseded (2026-12-09): the owner chose (b), field names only, on NFR-PRIV-3 / FR-AUD-3 grounds after audit finding AUD-01; see OD-38 and SD-88.** |
| C-14 P-6 | The export cap is a setting, not a literal. An over-cap request returns 400, names `from` / `to`, and writes nothing. A test proves that adjacent date chunks reproduce the unchunked export exactly, with no gap or duplicate. FR-AUD-4 is marked Tested only with that test; otherwise it stays Partial. |
| C-15 | **Downgraded to "committee-recommended".** Acceptance has always been an owner gate, so SD-70 to SD-87 are **not** changed to Accepted. The evidence is re-run after C-10 and C-12 land (see §2). |

**Verdict:**
- Task 11 may start once `docs/phase-2/TASK-11-IMPLEMENTATION-PLAN.md` records C-1 to C-8 as amended. That plan is now written.
- Task 12 runs on the interim choices above; the owner's P-2 and P-3 decisions are recorded as open in OD-38 (P-7 decided 2026-12-09, SD-88).

## 4. Outstanding blockers

(to be filled)

## 5. Resume instructions

If this run is interrupted:
1. Re-read this file.
2. Run `git status` and confirm the branch is still `phase-2/identity-security` with HEAD `f8bd108`.
3. Verify the SRS hash.
4. Continue from the first row in §2 not marked complete.

Verification commands (from `backend/`):
- `uv run ruff check . tests_committed`
- `uv run ruff format --check . tests_committed`
- `uv run --env-file ../.env python manage.py check`
- ~~`makemigrations --check` on the command line~~: **withdrawn**, because it reads the dev DB's `django_migrations` (§2a). The in-suite makemigrations test covers it.
- `uv run --env-file ../.env pytest -q -p no:cacheprovider`
- `uv run --env-file ../.env pytest -q -p no:cacheprovider tests_committed`
- `py -3.12 -I ../scripts/srs_trace.py check`

### 3.3 Task 14 scope (architect gap analysis, 2026-12-09 05:21 IST) and committee rulings

The route walks are resolver-driven (`tests/security/routes.py::walk()`), so the Task 11–13 routes are covered automatically.

**Work items:**
1. `tests/security/test_route_registry.py`: the exact route inventory, plus the public-route registry.
2. The CSRF walk promoted to full scope (AT-SEC-05).
3. `tests/security/test_session_trigger_walk.py`: every NFR-SEC-2 trigger through its real endpoint, with cookie replay.
4. A suite-wide credential sweep (AT-SEC-08 / NFR-SEC-4, infrastructure scope).
5. `tests/security/test_enumeration.py`: resend and reset over every account state.
6. AT-ACC-46/47/50 cited against real routes.
7. Docs: `CONVENTIONS.md`, `SECURITY_ARCHITECTURE.md`, OPEN_DECISIONS SD entry, matrix.

**Committee rulings:**

| # | Item | Ruling | Basis |
|---|---|---|---|
| C-17 | Public-route list | Adopted: `auth-me`, login, both signups, OTP verify and resend, the three reset routes, password setup, health. Pinned by test | SRS §15.2 "Public" access plus Phase 1 health. It pins existing behaviour, not a new rule |
| C-18 | NFR-SEC-2 `HELD_PARTIAL` | Lifted **only when** the full-scope trigger walk (item 3) passes | Committee decision with evidence (SD-69 pattern), not owner ratification |
| C-19 | Resend timing floor | Not built. Recorded as a known gap (the unknown-email path returns faster) | SRS does not require it; building one would be a new TB-46-style proposal |
| C-20 | AT-SEC-02 validation-bypass test (master plan §10) | Deferred, recorded | Not in §8's Task 14 list |
| C-21 | AT-ACC-46/47/50 against real routes | Approved. The categories map to `PATCH /api/auth/profile` (participant), `POST /api/admin/permissions/grant` (staff: SideQuest Manager / Event Coordinator), `PATCH /api/admin/config` (admin) and `GET /api/audit/mine` (read-only, account-scoped) | Those real routes now exist |

**Sequencing:** Task 14 edits shared `tests/conftest.py` and `CONVENTIONS.md`, so it starts after the Task 11 fixes, Task 12 and the Task 13 fixes have finished.

### 3.4 Phase 2 close assessment and Phase 3 rulings (2026-12-09, 06:09–06:23 IST)

**Phase 2 close assessment (architect, read-only):**
- **Score against the master-plan targets:** 70 of 79 requirements and 63 of 65 full ATs. AT-ACC-01 and AT-ACC-10 need Phase 4 registration.
- **Over-claim found and being fixed:** NFR-SEC-8 showed Tested from a single profile test.
- **Evidence gaps the committee can close without the owner:** FR-RBAC-14j, FR-RBAC-14n, FR-API-11, FR-TEAM-9 and FR-TEAM-2. These are in progress with QA.
- **Recommendation:** declare "functionally complete; committee-accepted with conditions; CP-Z owner sign-off pending", subject to P1–P5. **P1–P5 are in progress.**

**Committee rulings:**

| # | Ruling | Basis |
|---|---|---|
| C-22 | **Phase 3 starts, bounded.** Frontend only, under `admin-portal/`; no backend change; owner-accepted contracts first (login, `/me`, forced change/reset); screens on provisional contracts are marked "subject to CP-Z"; Phase 2 stays formally open until CP-Z. npm dependency installation is authorised for the plan §5 stack only, with A-3 supply-chain controls | The owner's brief for this run explicitly directs building the React + TypeScript + Vite portal once Phase 2 prerequisites are met. Every endpoint P3-A needs exists and is verified. The architect's close assessment set the bounding conditions |
| C-23 | **Vitest 3.2.x dev advisories are accepted as documented risk.** These are tinypool `<=2.1.1` (critical, prototype pollution leading to RCE through worker options) and `@vitest/mocker` (moderate). Conditions: no `vitest --ui`, `--api` or browser mode; never run the tests on untrusted branches with secrets in the environment; revisit at P3-E. A Vitest major upgrade would be a separately approved change | Security-auditor ruling, option (a). The flaws are dev-only, absent from the bundle (`npm audit --omit=dev` shows 0), and exploitable only through untrusted input in the test process |
| C-24 | **Pins:** the newest release within each major line that is at least 14 days old (react-router 7.18.7, vite 7.3.8, @vitejs/plugin-react 5.2.0). jest-dom is 6.9.1, because 6.10.0 is deprecated on npm. Plan §5 is superseded by `admin-portal/package.json` | A-3 ("newest patch in each chosen line" read as major line). Later minors carry security fixes |

**P3-A:**
- **Implemented** by frontend-engineer: 110 Vitest tests; `tsc -b` clean; `vite build` 244 kB JS (79 kB gzip); `npm audit --omit=dev` 0 vulnerabilities; registry signatures verified; all lockfile URLs on registry.npmjs.org.
- **Live login through the proxy:** deferred to the owner (no dev database).
- **Security review: ACCEPT WITH CONDITIONS.** C1 (MEDIUM): `safeNext` bypass through dot segments. C2–C4: `fs.allow` gating, exact CSRF constant plus a drift test, wider source scan.
- **Code review: ACCEPT WITH CONDITIONS.** Error-observer tests; a vacuous logout test; fetchMock strictness; silent sign-out failure; boot error state; live regions; nits.
- **Fixes in progress.**

**Phase 2 evidence-gap batch (QA, 06:23 IST): done.**
- **NFR-SEC-8:** over-claim corrected; now held Partial in `HELD_PARTIAL` (Phase 4 endpoints).
- **Moved to Tested at full scope:** FR-RBAC-14j (restricted-state walk over every route), FR-RBAC-14n (state table through real triggers), FR-API-11 (auth error union across all 13 auth routes; no `error`/`field` outside `/api/auth/`).
- **FR-TEAM-9:** Tested at full scope. The SRS makes gender conditional, so a signup without it conforms; QA's reading is accepted.
- **FR-TEAM-2:** Partial at infrastructure scope.
- **One strict xfail:** an unrouted `/api/auth/<x>` path, served by the catch-all, lacks `error`/`field`. Low; recorded for a later backend fix.
- **Results:** full suite 1652 passed plus 1 xfailed; `tests_committed` 59 passed; matrix header 84 Tested / 41 Partial.
- **Mutations:** all 8 in-memory mutations caught.

**P3-A: COMMITTEE ACCEPTED** (06:28 IST).
- **Fixes:** all review conditions fixed; the security closure check is ACCEPT (C1–C4 closed, extra bypass attempts refused).
- **Orchestrator's independent run:** `tsc -b` clean; Vitest 142/142; `vite build` OK (245.5 kB JS, 79.2 kB gzip); `npm audit --omit=dev` 0.
- **Deferred to the owner:** live login through the proxy (needs Django plus a database).

**P3-B:** in progress (frontend-engineer).

### 3.5 Progress, 06:30–06:55 IST

**Resend enumeration fix (security C1): done and closure-checked.**
- The visible resend limit is keyed `resend:{email}` for every caller; the per-account budget is spent silently.
- AT-ACC-05 was updated: 429 now comes on the 4th resend, and emails are capped at 3 per window. It still satisfies the SRS text.

**Task 14 conditions: done and closure-checked (ACCEPT).**
- Sweep hook proven through pytester.
- Inactivity controls added.
- NFR-SEC-3 asserted at full scope (defaults and their effect).
- Exemptions removed.
- Sweep covers every model, headers, Set-Cookie, streaming bodies and decoded session data.
- Trigger walk covers FORCE_PASSWORD_RESET and MUST_CHANGE_PASSWORD clearing.
- CSRF walk asserts the exact message.
- QA caught and fixed its own bug where the database sweep was silently skipped (the pytest-django fixture name).
- **Task 14: COMMITTEE ACCEPTED.**

**Final Phase 2 verification (06:49 IST):**

| Check | Result |
|---|---|
| ruff | Clean, 185 files |
| `manage.py check` | Clean |
| Main suite | **1690 passed**, 1 strict xfail (a catch-all `/api/auth/` shape observation; fix in progress) |
| `tests_committed` | **59 passed** |
| `srs_trace check` | OK |
| `check --deploy` | W021 only |
| SRS hash | Unchanged |
| Containers | Running |

**Phase 2: FUNCTIONALLY COMPLETE. Committee-accepted with conditions; CP-Z owner sign-off pending.**
- Report: `docs/phase-2/PHASE-2-CLOSE-REPORT.md`.
- Score against target: 74 of 79 requirements, 63 of 65 full ATs, with every shortfall explained.
- Roadmap progress lines updated.

**Phase 3:**
- **P3-B: COMMITTEE ACCEPTED.** Security found one low condition (setup-token path variants) and code review found S1–S4. All fixed. The scrub test is mutation-proven (`useLayoutEffect` → `useEffect` fails all 5 cases). Orchestrator's independent run: `tsc` clean; Vitest 210/210; build OK; audit 0.
- **P3-C (staff accounts): implemented.** 232 tests. Screens are marked SUBJECT TO CP-Z (Task 10 contracts). Security and code review in progress.

### 3.6 Phase 4 readiness (architect, 07:00 IST) and ruling C-25

**Readiness:**
- **Only 4.1 (festival configuration) can be planned now, and only partly.** Calendar, festival info, campus CRUD and `GET /api/fest` are plannable. Campus content (OD-14), TB-03 and TB-04 approval, and the TB-02 scope are owner items.
- **4.2 and 4.3:** only sub-slices could be planned after 4.1.
- **4.4 to 4.14: BLOCKED.** They rest on open ODs (OD-05, 06, 07, 08, 09, 10, 13, 15, 16, 17, 18, 19, 20, 26, 27) and on unconfirmed High builder's calls (B-22, 24, 25, 27, 29, 35).

**C-25 (committee ruling):** draft the 4.1 CP-0 plan only. **No Phase 4 implementation in this run.** Reasons:
- Phase 2 Tasks 4–14 are uncommitted and CP-Z is unsigned, so migrations stacked on an unaccepted base risk rework across two phases.
- The roadmap orders "Phase 3 → 4.1".
- TB-03 and TB-04 need owner approval (SD-07).

**Owner decision list:**

| # | Decision | Unblocks |
|---|---|---|
| 0 | Sign CP-Z; commit Tasks 4–14; say whether Phase 4 may run on a new branch | Any 4.x implementation |
| 1 | OD-14 | 4.1 data, FR-TEAM-3, FR-CFG-9 |
| 2 | TB-03, TB-04, and the TB-02 scope amendment | 4.1 schema |
| 3 | TB-05, 06, 07, 30, 61; confirm B-07 | 4.3 |
| 4 | Bring TB-11 forward; OD-03 | 4.2 uploads |
| 5 | Festival-info content | Production `/api/fest` |
| 6 | OD-05 and B-29 | 4.4, and through it 4.5 and 4.9–4.12 |
| 7 | B-35 and OD-18 | 4.5 and 4.6 |
| 8 | OD-13 and OD-27 | 4.6 |
| 9 | OD-16, OD-17, OD-20, OD-26; B-22, B-24, B-25 | 4.8 |
| 10 | OD-09 and OD-10 | 4.9 |
| 11 | OD-07 (and B-18) | 4.10 |
| 12 | OD-06 and OD-08 | 4.11 |
| 13 | B-27 | 4.12 |
| 14 | OD-15 and OD-19 | 4.13 |
| 15 | OD-01 | Live payments only |

### 3.7 Progress, 07:00–07:05 IST

**Auth catch-all fix: done.**
- An unrouted `/api/auth/*` path now returns the auth error union, built with `with_auth_shape`.
- The strict xfail is removed. Full suite: 1691 passed, 0 xfail.
- The orchestrator reviewed the 3-line change.

**Phase 4.1 CP-0 plan drafted:** `docs/phase-4/4.1-FESTIVAL-CONFIG-CP0-PLAN.md`. It is a DRAFT under C-25 and not implemented.
- 16 decision points.
- Two owner items the earlier assessment missed:
  - **DP-12:** a pending or restricted signed-in session is refused `/api/fest`, because of SD-26.
  - **DP-13:** the migration writes no seed audit row, so that it stays reversible.
- The verification list was corrected to use no command that reads the development database.

**P3-C: COMMITTEE ACCEPTED.**
- Security review: ACCEPT. Code review: ACCEPT WITH CONDITIONS; all fixed.
- Orchestrator's independent run: tsc clean; Vitest 246/246; build OK; audit 0.

**P3-D:** in progress with a fresh frontend-engineer.

### 3.8 Progress after the session resumed (10:46–11:00 IST)

**P3-D: COMMITTEE ACCEPTED.**
- Security review: ACCEPT. Code review: ACCEPT WITH CONDITIONS, then a closure check: ACCEPT.
- The IST grant-expiry bug was fixed, and drift tests now cover HOLDER_ROLES, SETTING_KEYS and the export-cap text.
- The orchestrator fixed the stale `vite.config.ts` comments.
- Independent run: Vitest 374/374; `npm audit --omit=dev` 0. An earlier transient `npm audit` network failure passed on retry.

**Final backend run (10:51 IST):**

| Check | Result |
|---|---|
| ruff | Clean, 185 files |
| `manage.py check` | Clean |
| Main suite | **1691 passed** |
| `tests_committed` | **59 passed** |
| `srs_trace` | OK |

**P3-E implemented:**
- ScanOrEnter, a responsive and accessibility pass, a contrast test and an accessible-name test.
- QA found that the CSS scan from earlier checkpoints had been reading empty text (`css: false`). Fixed.
- Independent run: Vitest 435/435; build OK; `/dev/scan` absent from the bundle; audit 0.

**P3-E reviews:**
- Security: ACCEPT WITH CONDITIONS. The OD-04 header targets are recorded by the orchestrator; the `check:bundle` script is in progress.
- Code review: ACCEPT WITH CONDITIONS (C1–C5). Fixes in progress.

**Owner-only for the Phase 3 exit:**
- real-device camera checks (Android Chrome) and iOS manual entry;
- native `<dialog>` Esc and backdrop in a real browser;
- visual checks at 360 px and 1024 px;
- the exit demo for all seven roles against a live backend.

### 3.9 Run end (11:05 IST)

**P3-E: COMMITTEE ACCEPTED.**
- Code review C1–C5 and nits are fixed; the C1 focus test is mutation-proven with a real unmount.
- The security `check:bundle` script was added, and failure was proven by planting `/dev/scan`.
- Orchestrator's independent run: `tsc -b` clean; Vitest **451/451**; build OK; `check:bundle` OK; `npm audit --omit=dev` 0.

**Phase 3:** P3-A to P3-E are committee-accepted. Exit verification remaining for the owner:
- the live login and the seven-role exit demo against Django (needs the dev database);
- a real-device camera check and iOS manual entry;
- native `<dialog>` Esc and backdrop behaviour;
- visual checks at 360 px and 1024 px.

**Phase 4:** stopped by C-25. Only the 4.1 CP-0 draft exists; every later slice needs the owner decisions in §3.6.

**Stop condition reached.** All remaining work needs owner authority:
- CP-Z;
- ratifying C-1 to C-25;
- the ODs;
- commits;
- dev-database steps.

## 4. Outstanding blockers (owner)

1. **CP-Z for Phase 2** (`docs/phase-2/PHASE-2-CLOSE-REPORT.md` §5):
   - ratify C-1 to C-25 and C-12a, and SD-70 to SD-87;
   - decide OD-37, OD-38 (P-2, P-3; P-7 decided 2026-12-09), OD-41, OD-42, OD-14 and OD-04;
   - on the dev database: `migrate`, `check_db_privileges` and the manual walk;
   - commits per D-GIT;
   - share `CONVENTIONS.md`.
2. **Phase 3 exit:** the live and real-device checks listed above.
3. **Phase 4:** the decision list in §3.6 (OD-05, OD-13, OD-18, B-29, B-35 and others), plus TB-03 and TB-04.

## 5a. Exact next task

The owner reviews `docs/phase-2/PHASE-2-CLOSE-REPORT.md` and this file's §3 rulings, then signs CP-Z (or overturns rulings). With the owner's authorisation, commit Tasks 4–14 and `admin-portal/` in reviewable commits under the D-GIT identity.
