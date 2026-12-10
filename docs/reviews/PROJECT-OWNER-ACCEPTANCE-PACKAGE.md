# Project Owner acceptance package: NMIMS TechFiesta'27 Admin Portal

**Date:** 2026-12-09.
- **Prepared by:** the read-only audit committee (8 specialist agents, coordinated by the orchestrator).
- **Built on:** `docs/reviews/COMPREHENSIVE-CODEBASE-AUDIT.md` (finding IDs AUD-nn). Review A was completed before this package was finalised.
- **Status:** **nothing in this package is accepted on your behalf.** Committee acceptance is not owner acceptance. CP-Z is **not** declared complete.
- **Update (2026-12-09, remediation round):** you decided **P-7** (field names only) and authorised AUD-02 to AUD-08. All are implemented and independently reviewed (**§15**; audit report §21). The new backend tests have **not been executed**. CP-Z is still **not** accepted, and nothing is committed.
- **Update (2026-12-09, owner review):** **§16** sets out:
  - the proposed decisions D-1 to D-6, R-1 and R-7, all awaiting your ratification and none implemented;
  - the R-3 interim safeguard and the durable-lockout proposal;
  - the complete ratification queue;
  - the test-environment verification report (prepared without connecting to any database or Redis);
  - the exact remaining CP-Z conditions.
- **Update (2026-12-09, Option B test run):** **§17**. You chose Option B and authorised the backend test run.
  - Both backend suites were **executed** on two disposable test-only containers: **main 1779 passed, race 59 passed**, with 0 failed, 0 skipped and 0 errors. The 88 remediation tests are included.
  - The containers were then removed. The development PostgreSQL and Redis were not connected to, and are unchanged.
  - Your decisions D-1 to D-6, R-1, R-7 and R-3 are recorded as SD-90 to SD-98. None is implemented.
  - CP-Z is still **not** accepted, and nothing is committed.
- **Update (2026-12-09, final Option B regression run):** **§18**. After the `TF_CACHE_URL` default was changed (O-1), both complete suites were run again on fresh disposable containers. The results are recorded as reported, not re-verified when written down:
  - **main 1,779 passed** and **concurrency 59 passed**;
  - a further run with `TF_CACHE_URL` unset: **92 passed**, the database-backed throttle tests included;
  - 0 failed, 0 skipped and 0 errors; no regression.
  - Z-1 to Z-3 are complete; Z-4 to Z-8 remain open. CP-Z is still **not** accepted, and Phase 4 has not started.

---

## 1. Executive summary

**What you are asked to decide:**
1. Whether to sign **CP-Z** (Phase 2 close).
2. Whether to ratify the committee rulings **C-1 to C-25 and C-12a**.
3. A set of **open decisions** that block remaining Phase 2 conditions, the Phase 3 exit and every Phase 4 slice.

**Phase 2 (identity, security, RBAC, audit):**
- The implementation is sound under three independent line-by-line reviews. There are no critical defects.
- One **HIGH** finding must be decided before any real participant data exists. **AUD-01:** profile-change audit rows store personal values permanently, which conflicts with SRS NFR-PRIV-3. This is your decision OD-38 P-7.
- Seven MEDIUM findings: four are code fixes, one is a test-process gap (the race suite does not run automatically), and two are deployment items.
- Four traceability statuses are over-claimed (AUD-08).
- The backend test suites (claimed 1691 + 59 passing) were **not re-run** in this audit, because they need a database on the shared server.
- **Recommendation: ready for CP-Z with conditions** (§5). It is not ready for an unconditional sign-off.

**Phase 3 (Admin Portal):**
- Verified locally: 451/451 tests, typecheck, build, and 0 production advisories.
- Two MEDIUM frontend defects (AUD-05, AUD-06).
- **Not verified:** live login against the backend, the seven-role exit demo and real-device checks. They need you and a running backend.
- **Recommendation: accept the code with conditions.** The Phase 3 exit itself is not yet met.

**Phase 4:**
- Not started (C-25). Only the 4.1 festival-configuration plan draft exists.
- 4.1, 4.2a, 4.3, the ledger core and the payments core can start after CP-Z, subject to schema approvals.
- Every other slice is blocked by business decisions only you can make: OD-05, B-29, B-35, OD-18, OD-13, OD-27 and others (§7–§9).

**Rulings:**
- 13 rulings: recommended **Accept**.
- 11 rulings: **Accept with caveat**.
- 2 rulings need you to **Decide** (C-11 with OD-41; C-13's P-2, P-3 and P-7).
- Seven places where the code or records do not match the ruling text (M-1 to M-7) are listed for correction.

---

## 2. Verified repository integrity (11:11 IST, 2026-12-09)

| Check | Result |
|---|---|
| Branch / HEAD | `phase-2/identity-security` / `f8bd108`. Nothing after Task 3 is committed |
| Staged / modified / untracked / stashes | 0 / 24 / 222 / 0 |
| SRS sha256 | `4647b82694aec0b9712951711b60cbb397491d37de37a331dd07a7d7d8d6520e`, matches the baseline |
| Secrets in source | none found; `.env` ignored and untracked |
| Stray or temporary files | none |
| Accidental-staging risk | `.claude/agents/*.md` untracked and not ignored (AUD-52) |
| Pushes, merges, PRs, deployments | none; the remote has `main` only |
| Static checks run in this audit | ruff clean; `manage.py check` clean; `check --deploy` W021 only; `srs_trace check` OK |
| Frontend run in this audit | Vitest 451/451; `tsc` clean; production build OK (to a scratch directory); `npm audit --omit=dev` 0; full `npm audit`: 2 critical + 1 moderate, dev-only (C-23) |
| Skipped for safety | backend `pytest` (main and `tests_committed`), migrations, `check_db_privileges`, runserver / manual walk. Each needs database access |

---

## 3. Committee rulings C-1 to C-25 and C-12a: decision register

**Source of every ruling's exact wording:** `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md`.

| Section | Rulings |
|---|---|
| §3.1, as amended by §3.2 | C-1 to C-15 (§3.2 prevails where they differ) |
| §2 | C-12a |
| §3.3 | C-17 to C-21 |
| §3.4 | C-22 to C-24 |
| §3.5 | C-16 (with the Task 13 conditions) |
| §3.6 | C-25 |

All 26 rulings were found.

**How the evidence was gathered:**
- The architect re-read the code and tests behind each ruling.
- The security auditor assessed the security-sensitive ones; its view is in §3.2 below.
- The backend test suites were **not re-run** in this audit (no database access was allowed), so test references show that a test exists and what it asserts, not that it passed today.

**Owner decision:**
- *Accept*: ratify as written.
- *Accept with caveat*: ratify, with the stated condition recorded.
- *Decide*: choose between the listed options.

### 3.1 Mismatches between rulings and the code or records

| # | Ruling | Mismatch | Effect |
|---|---|---|---|
| M-1 | C-3 | The ruling says the single effective-permission selector is "used by the permission class, /me and the grants view". The grants view (`backend/apps/access/views.py` `AccountGrantsView`) actually uses `selectors.grants_of` and `grant_status`, which read the grant row alone. A grant held by a suspended holder, or by a Volunteer whose security state is not NONE, therefore shows `ACTIVE` in the view while it confers nothing. The view's docstring admits this | Display inconsistency only; authorization uses the selector. Either amend the ruling text or add an "effective" flag to the view |
| M-2 | C-8 | The ruling says `HasCapability` "replaces IsAdmin". `IsAdmin` remains on `ForcePasswordResetView` and `AccountRoleView` (`backend/apps/accounts/views.py`, around lines 341 and 406). No capability row fits them, and behaviour is unchanged | Wording only |
| M-3 | C-4 | "One live grant per (account, permission)" is enforced in the service under the target row lock, but no two-connection test covers two concurrent duplicate grants. Only a sequential test exists | Test gap (audit AUD-37) |
| M-4 | C-23 | The condition "revisit at P3-E" has no recorded outcome | Record pending |
| M-5 | C-18 | The docstring of `backend/tests/security/test_session_trigger_walk.py` (lines 19–23) credits "revocation ends sessions" to C-18. That is C-1 | Documentation |
| M-6 | Ratification list | `docs/phase-2/PHASE-2-CLOSE-REPORT.md` §5 asks the owner to ratify "C-1 to C-24 and C-12a"; the status document §4 says "C-1 to C-25" | The close report omits C-25 |
| M-7 | C-16, C-22 | C-16 is labelled "fully supported", but the SRS says only "by date range", so it is **provisional**. C-22 opened Phase 3 before CP-Z on the basis of "the owner's brief", which cannot be verified from the repository | Labels and authority |

### 3.2 Security auditor's view of the security-sensitive rulings

The security auditor's per-ruling assessment is in §10 of this package.

### 3.3 Register

**C-1: permission revocation and sessions (OD-33)**
- **Wording:** "An explicit revocation deletes all of the target's sessions in the revoking transaction. A grant ends no session. An expired grant ends no session; it simply stops counting on the next request."
- **Label:** grant and revoke *fully supported*; expiry *provisional*. Agreed, but the ruling settles an SRS conflict (NFR-SEC-2 vs FR-RBAC-16), so it needs owner ratification.
- **SRS:** NFR-SEC-2 (L644), FR-RBAC-16 (L652), FR-RBAC-9 (L459).
- **Implementation:** `backend/apps/access/services.py` `revoke_permission` calls `invalidate_account_sessions`; `grant_permission` and `record_expired_grants` never touch sessions. Matches.
- **Tests:** `backend/tests/access/test_revocation_sessions.py` (4 tests); `test_grant_expiry.py::test_a_lapsed_grant_is_refused_by_the_probe_for_a_live_session_which_is_kept`; the revocation case of `tests/security/test_session_trigger_walk.py`.
- **Security:** a replayed cookie dies at once. Side effect I-1: any grantor can force-sign-out a target within their authority by granting and then revoking (audited).
- **Architecture:** sessions never carry permissions (TB-51).
- **If accepted:** NFR-SEC-2 stays Tested.
- **If rejected:** remove the invalidation call and rewrite the revocation tests and walk case; NFR-SEC-2 returns to Partial.
- **Recommendation:** **Accept.**
- **Caveats:** AT-RBAC-10 and FR-RBAC-16 stay Partial (test-only Proctor probe) until Phase 4.8; the expiry part is provisional.

**C-2: permission catalogue and who may grant (OD-34, B-21)**
- **Wording:** "Catalogue confirmed: PROCTOR, SIDEQUEST_MANAGE and SIDEQUEST_REVIEW are grantable; EVENT_MANAGE is implicit and never stored (DB CHECK)… Admin grants all. SideQuest Manager grants or revokes PROCTOR only. Event Coordinator grants or revokes PROCTOR to Volunteers only… No self-grant or self-revoke for anyone." Security veto retained: no non-Admin `SIDEQUEST_*` grant; no self-grant; no grants cached in the session.
- **Label:** catalogue and Admin-only `SIDEQUEST_*` *fully supported*; Event Coordinator → Volunteers only, and the self-grant ban, *provisional*. Agreed.
- **SRS:** FR-RBAC-3a (L298–305), FR-RBAC-3b (L307), FR-RBAC-8 (L457), §2.2.4 (L404), §2.4 (L513), §15.4a (L3273); OD-31.
- **Implementation:** `backend/apps/access/capabilities.py` (`HOLDER_ROLES`, `grantable_by`, `in_authority`); `services.py` (`_precheck`, `_require_eligible`); DB CHECK `access_grant_permission_grantable`. Matches.
- **Tests:** `backend/tests/access/test_grants.py::test_the_grantor_by_permission_by_target_role_matrix`, `::test_nobody_grants_or_revokes_their_own_permission`, `::test_event_coordinator_grants_proctor_to_volunteers_only`, `::test_a_volunteer_must_have_security_state_none_to_be_granted_proctor`.
- **Security:** a SideQuest Manager's authority covers SideQuest Manager, Event Coordinator and Volunteer targets.
- **Architecture:** one role table, mirrored in `admin-portal/src/auth/grantRules.ts`, with a drift test.
- **If accepted:** no change.
- **If rejected:** change `in_authority`, `_precheck`, the matrix expectations and `grantRules.ts`.
- **Recommendation:** **Accept.**
- **Caveats:** keep the security veto.

**C-3: effective permission (amended in §3.2)**
- **Wording:** "A grant counts only when: it is not revoked; its expires_at is null or later…; the holder's current role is eligible…; and the account is ACTIVE… one selector (used by the permission class, /me and the grants view)… never cached. Also: change_role revokes, in the same transaction, every live grant the new role cannot hold." §3.2 adds that a Volunteer holder of PROCTOR must have security state NONE.
- **Label:** *provisional* (defence in depth). Agreed.
- **SRS:** FR-RBAC-16 (L652), FR-RBAC-8 (L457); OD-31.
- **Implementation:** `backend/apps/access/selectors.py` `effective_grants` is used by the permission class and by `/me` (`accounts/serializers.py` around line 126). `staff_accounts.change_role` calls `revoke_ineligible_grants`. **M-1:** the grants view does not use the selector.
- **Tests:** `test_grants.py::test_a_suspended_holders_grant_is_not_effective`, `::test_me_hides_the_grant_of_a_volunteer_whose_security_state_is_not_none`; `tests/accounts/test_staff_account_lifecycle.py` role-change revocation tests; `tests_committed/test_grant_concurrency.py::test_a_demotion_revokes_the_grants_it_cannot_keep_and_leaves_the_ones_it_can`.
- **Security:** no stale grant survives a demotion. I-2: grants revive after reinstatement.
- **Architecture:** one place decides effective permission.
- **If accepted:** decide what the grants view should display.
- **If rejected:** remove the `change_role` revocation call and its tests.
- **Recommendation:** **Accept with caveat.**
- **Caveats:** amend the wording or add an "effective" flag (M-1); I-2 is for owner awareness.

**C-4: one live grant per (account, permission)**
- **Wording:** "One live grant per (account, permission). The service enforces it under the target row lock… A duplicate returns 400 VALIDATION_FAILED on permission. A scope in the request is refused." §3.2: "extending a shift means revoking and re-granting, and the revoke signs the holder out (C-1)."
- **Label:** *provisional*. Agreed.
- **SRS:** FR-RBAC-3c (L311), FR-RBAC-9 (L459).
- **Implementation:** `services.grant_permission` (duplicate check under the lock); `serializers._StrictSerializer` refuses `scope`. No migration.
- **Tests:** `test_grants.py::test_a_second_live_grant_is_refused_but_a_lapsed_or_revoked_one_does_not_block`, `::test_a_scope_or_any_unknown_field_is_refused_and_nothing_is_written`. **No concurrent-duplicate race test (M-3).**
- **Security:** there is never ambiguity over which grant to revoke.
- **Architecture:** the rule lives in the service, not a DB constraint (a partial unique index cannot express expiry).
- **If accepted:** extending a shift forces a sign-out.
- **If rejected:** a new extend operation or overlapping grants (a contract change).
- **Recommendation:** **Accept with caveat.**
- **Caveats:** add a committed race test. FR-RBAC-3c stays Partial. You may later prefer an expiry-extension operation.

**C-5: grant and revoke locking**
- **Wording:** "One transaction… actor and target rows in ascending pk order (target FOR UPDATE, actor FOR SHARE); re-check…; the grant rows FOR UPDATE; insert or revoke; delete the target's sessions (revoke only); audit. No advisory lock… (SD-71)."
- **Label:** *fully supported* (technical). Agreed.
- **SRS:** none directly; supports FR-RBAC-8.
- **Implementation:** `services._lock_actor_and_target`. Beyond the ruling: a pre-lock authority check (security L-3) and an early refusal of ineligible target roles (fixes an Admin-to-Admin deadlock). Revoke writes its audit row before deleting sessions, in the same transaction (immaterial).
- **Tests:** `tests_committed/test_grant_concurrency.py` (22 tests), e.g. `::test_mutual_grants_never_deadlock_even_when_each_holds_one_lock_before_asking_for_the_other`.
- **Security:** state re-checked under the locks.
- **Architecture:** advisory lock only when the active-Admin set can change.
- **If accepted:** no change.
- **If rejected:** a new deadlock analysis is needed.
- **Recommendation:** **Accept.**
- **Caveats:** the pre-lock checks are advisory; the post-lock checks decide. The committed suite is not run automatically (audit AUD-07).

**C-6: grant endpoints (§3.2 prevails)**
- **Wording:** "POST …/grant: body {account_id, permission, expires_at?} → 201 {ok, grant}. POST …/revoke: body {grant_id, reason?} → 200… not live returns 400 on grant_id… unknown account → 404; wrong grantor or out-of-scope target → 403." §3.2: the grants view is also open to SideQuest Managers and Event Coordinators, "limited to PROCTOR grants on targets within their authority".
- **Label:** *fully supported*. Agreed.
- **SRS:** §15.4a (L3273), FR-RBAC-3d (L313), FR-RBAC-8 (L457); TB-41, TB-42.
- **Implementation:** `backend/apps/access/views.py`, `serializers.grant_payload`, `selectors.visible_permissions`. Matches §3.2.
- **Tests:** `test_grants.py::test_AT_RBAC_20_admin_sees_every_grant_with_scope_expiry_and_status_live_first`, `::test_non_admins_see_only_proctor_grants_on_targets_within_their_authority`, `::test_unknown_accounts_and_grants_are_404`.
- **Security:** L-1/N1: non-Admin grantors can tell whether an account or grant exists, and its role class, from 404 vs 403.
- **Architecture:** consumed by `admin-portal/src/api/grants.ts`. Audit AUD-39: a SideQuest Manager has the capability but no account-lookup route.
- **If accepted:** the contract is frozen for CONVENTIONS v1.
- **If rejected:** views, SPA and tests change.
- **Recommendation:** **Accept with caveat.**
- **Caveats:** you accept L-1 (audit AUD-45), and decide on an account lookup for SideQuest Managers (AUD-39).

**C-7: grant expiry sweep**
- **Wording:** "Celery beat task, about every 60 s. Sweepers are serialized with a transaction-level advisory lock… FOR UPDATE SKIP LOCKED, then checked again in a new statement… Actor is SYSTEM… never touches sessions. No migration." §3.2: audits only grants that are not revoked; its lock key differs from the active-Admin key.
- **Label:** *fully supported* (technical). Agreed.
- **SRS:** FR-AUD-1 (L869), FR-RBAC-9 (L459); TB-68.
- **Implementation:** `services.record_expired_grants`; beat entry in `config/settings/base.py`. Added beyond the ruling: holder rows locked `FOR KEY SHARE SKIP LOCKED` first.
- **Tests:** `test_grant_expiry.py::test_the_sweep_writes_exactly_one_audit_row_per_lapse_and_never_again`, `::test_the_expiry_lock_key_is_distinct_from_the_active_admin_key`; committed `::test_two_sweeps_over_one_lapsed_grant_write_exactly_one_expiry_row`.
- **Security:** the audit row lags by up to about 60 s; enforcement is immediate.
- **Architecture:** requires the beat worker. **Audit AUD-16:** the sweep rescans every historical lapsed grant each run, with no `(target_type, target_id)` audit index, so its cost grows with history.
- **If accepted:** no change.
- **If rejected:** redesign the sweep.
- **Recommendation:** **Accept with caveat.**
- **Caveats:** fix the AUD-16 scaling issue before grant volume grows (Phase 4.8).

**C-8: capability table**
- **Wording:** "capabilities.py encodes the §2.4 rows… ISSUE_CREDENTIALS includes the Event Coordinator's Volunteer setup-link reissue (SD-79). HasCapability replaces IsAdmin and IsAdminOrEventCoordinator with no behaviour change."
- **Label:** *fully supported*. Agreed.
- **SRS:** §2.4 (L500–551), FR-RBAC-3d (L313); SD-35, SD-79.
- **Implementation:** `CAPABILITY_ROLES` matches. **M-2:** `IsAdmin` kept on two routes.
- **Tests:** `tests/access/test_capabilities.py::test_the_capability_table_matches_section_2_4_cell_by_cell`, `::test_every_existing_route_admits_exactly_the_roles_it_admitted_before`.
- **Security:** nothing new.
- **Architecture:** the SPA mirror is drift-tested by reading the Python file as text.
- **If accepted:** amend the wording.
- **If rejected:** fall back to role checks.
- **Recommendation:** **Accept with caveat.**
- **Caveats:** reword to "IsAdmin kept for force-reset and role change". `Capability.CREATE_STAFF_ACCOUNT` is unused (audit AUD-56).

**C-9: a temporary password replaces a pending setup link (OD-35)**
- **Wording:** "Allow. A temporary password supersedes a pending setup link and moves the account to MUST_CHANGE_PASSWORD; the queued link email is cancelled (SD-81)." §3.2: "provisional (interpretation): it departs from the literal 'until the link is used'… v1.5 errata (OD-24)."
- **Label:** *provisional*. Agreed.
- **SRS:** FR-RBAC-14d (L574), §2.5.1 fallback (L580), FR-RBAC-14c (L572), FR-RBAC-14e (L582).
- **Implementation:** `backend/apps/accounts/passwords.py` `issue_temporary_password` cancels the queued email, supersedes the link and ends sessions; its docstring says "pending explicit owner confirmation".
- **Tests:** `tests/notifications/test_stale_credential_emails.py::test_a_temporary_password_cancels_the_queued_setup_email_and_the_account_is_not_pending`, `::test_a_failed_temporary_password_issue_leaves_the_pending_setup_email_and_link_alone`.
- **Security:** the old link dies at once.
- **Architecture:** the second of only two ways out of `PENDING_PASSWORD_SETUP`.
- **If accepted:** FR-RBAC-14e–14i become reachable for accounts that never set a password.
- **If rejected:** refuse a temporary password for pending accounts (400); invert the test; change the SPA's credential dialog.
- **Recommendation:** **Accept.**
- **Caveats:** add it to the v1.5 errata list (OD-24).

**C-10: reset request re-checked under the account lock (OD-36)**
- **Wording:** "Close it. The reset request locks the account row, re-checks reset_eligible, and queues the OTP email in that same transaction… The response and its 500 ms floor are unchanged."
- **Label:** *fully supported*. Agreed.
- **SRS:** FR-TEAM-15n (L1505), FR-TEAM-15i (L1493).
- **Implementation:** `backend/apps/accounts/services/password.py` `request_reset`; `RESET_REQUEST_MIN_SECONDS = 0.5`.
- **Tests:** `tests/accounts/test_password_reset.py::test_a_suspension_between_the_eligibility_read_and_the_queue_step_queues_no_reset_otp`, `::test_the_reset_queueing_transaction_locks_the_account_row_for_update`.
- **Security:** closes the OD-36 window.
- **Architecture:** adds a row lock to a public endpoint.
- **If accepted:** no change.
- **If rejected:** the OD-36 residual risk returns.
- **Recommendation:** **Accept.**
- **Caveats:** none.

**C-11: pending-state allowlist unchanged (OD-37)**
- **Wording:** "Keep the pending-state allowlist unchanged… document 'log out first'… Changing the gate's allowlist alters an owner-approved security policy (SD-26), so it stays an owner decision." The low finding (an activating OTP verification leaves the account's other sessions alive) became OD-41 (§3.2).
- **Label:** *owner decision required* for any change. Agreed.
- **SRS:** FR-RBAC-14p (L621), FR-TEAM-6 (L1413); SD-26, I-4.
- **Implementation:** `backend/apps/accounts/middleware.py`: `ACCOUNT_STATE_ALLOWED_VIEWS` (8 names), `SECURITY_STATE_ALLOWED_VIEWS` (6). Unchanged.
- **Tests:** `tests/security/test_security_gate.py::test_the_allowlists_are_exactly_the_approved_names`.
- **Security:** the status quo is safe; OD-41 is the residual.
- **Architecture:** a single deny-by-default gate.
- **If accepted:** a signed-in pending user must log out before verifying, resending or reapplying.
- **If rejected:** per-state lists, session rotation on verify, and new gate tests.
- **Recommendation:** **Decide** (with OD-41) before `CONVENTIONS.md` is shared. Recommended: keep it unchanged for now.
- **Caveats:** if changed, keep the auditor's conditions: the session account must match the body email; rotate the session on activation; keep `auth-login` off both lists.

**C-12: reapplication password guesses limited per account (OD-40)**
- **Wording:** "Adopt. The reapplication password check runs LOGIN_FAILURES_PER_ACCOUNT, with the same key as login, before checking. A mismatch increments the account and address counters and is audited as identity.login_failed with metadata.channel='reapplication'. Hashing work is equalised."
- **Label:** *fully supported*; the shared scope *provisional*. Agreed.
- **SRS:** FR-RBAC-15 (L650).
- **Implementation:** `backend/apps/accounts/services/approval.py` `reapplication_candidate`, called from `ExternalSignupSerializer.validate`.
- **Tests:** `tests/accounts/test_reapplication_limits.py::test_login_failures_and_reapplication_failures_share_one_account_limit`, `::test_a_wrong_reapplication_password_is_audited_with_its_channel`.
- **Security:** closes unlimited guessing. Audit AUD-04: like login, the check-then-hit pattern lets concurrent requests exceed the limit slightly.
- **Architecture:** reuses the login limiter and fails closed (503). Audit AUD-19: side effects inside serializer validation.
- **If accepted:** reapplication guesses can lock that account's login.
- **If rejected:** use a separate key.
- **Recommendation:** **Accept.**
- **Caveats:** the shared scope is provisional; consider moving the side effects into the service (AUD-19).

**C-12a: every taken-email refusal is counted (status §2)**
- **Wording:** "Every taken-email refusal on external signup counts toward the per-account login-failure limit and is audited (email_taken / invalid_credentials). Counting only REJECTED accounts would let a 429 reveal rejected applicants. The DoS exposure equals login's own."
- **Label:** *provisional*. Agreed.
- **SRS:** FR-RBAC-15 (L650); OD-12 b.
- **Implementation:** `approval.py` `reapplication_candidate` (counting for all taken emails).
- **Tests:** `test_reapplication_limits.py::test_active_and_rejected_taken_emails_are_counted_alike_per_account`, `::test_the_per_address_limit_is_enforced_on_the_taken_email_path`.
- **Security:** a third party can lock out a user's login by signing up with their email. This is the same exposure login already has, and signup already discloses that an email is taken.
- **Architecture:** a signup attempt is audited as `login_failed`, which stretches that action's meaning.
- **If accepted:** no change.
- **If rejected:** counting only `REJECTED` reopens the oracle.
- **Recommendation:** **Accept with caveat.**
- **Caveats:** you acknowledge the lockout exposure.

**C-13: Task 12 profile decisions P-1 to P-10 (§3.2 prevails)**
- **Wording:**
  - P-1: "Participants only. Staff accounts get 403 FORBIDDEN."
  - P-4: "The current password is required for an email or SAP change…"
  - P-5: "Extended. On confirmation: cancel credential emails to the old address, retire the live reset OTP and token, and retire any pending SAP_CHANGE OTP."
  - §3.2 P-2 / P-3: "Owner decision required… Interim… Pending states may change direct fields only; email and SAP changes are for ACTIVE / NONE accounts only; institution and city are not self-editable."
  - §3.2 P-7: "Owner decision required… Interim: (a) before and after values… also carries the PendingProfileChange id."
- **Label:**
  - P-2, P-3 and P-7: *owner decision required*.
  - P-5, P-6, P-8 and P-9: *fully supported*.
  - P-1, P-4 and P-10: *provisional*.

  Agreed. The code follows §3.2, not §3.1's P-2 and P-7 text.
- **SRS:** FR-TEAM-50 (L1632), FR-TEAM-52 (L1636), FR-TEAM-11 (L1444), NFR-PRIV-1 (L942).
- **Implementation:**
  - `backend/apps/accounts/views.py` `ProfileView`;
  - `serializers.ProfileUpdateSerializer`;
  - `services/profile.py` (`_refuse_state`, `update_profile`, `_apply_direct`, `_retire_what_names_the_old_address`).
- **Tests:**
  - `tests/accounts/test_profile.py::test_a_pending_account_edits_direct_fields_but_cannot_start_an_email_or_sap_change`
  - `::test_staff_cannot_edit_a_profile_through_this_endpoint`
  - `test_profile_reverification.py::test_a_wrong_current_password_is_refused_counted_audited_and_changes_nothing`
  - `::test_confirming_an_email_change_retires_the_reset_code_the_reset_token_and_queued_credential_emails`
- **Security:** OD-42 (medium): no notice to the old address after an email change.
- **Architecture:** FR-TEAM-50 is held at Partial (`scripts/srs_trace.py` `HELD_PARTIAL`).
- **If accepted:** the interim choices become final.
- **If rejected:**
  - P-2 changes `_refuse_state`;
  - P-3 changes the serializer;
  - P-7 (b) strips values from audit metadata.
- **Recommendation:** **Decide** P-2, P-3 and P-7, and the FR-TEAM-11 freeze question; **Accept** the rest.
- **Caveats:** P-7 is irreversible either way. Values written to the append-only log stay there; rows written without values cannot be backfilled. Decide before any real participant data exists.

**C-14: Task 13 audit reading (OD-39)**
- **Wording:** "P-1 a, P-2 a, P-3 (plus no metadata or source_address on /mine)… P-6 a for Phase 2 only (flagged against FR-AUD-4's 'full audit history')… Export: stays GET (TB-33 approved)… every CSV cell is escaped… cap + 1 rows once… content negotiation is ignored." §3.2: the cap is a setting; an over-cap request gets 400 naming `from`/`to`; a chunking test is required.
- **Label:** mixed; P-6 is *provisional*. Agreed.
- **SRS:** FR-AUD-4 (L911), FR-AUD-5 (L913), §2.4 (L550–551); TB-33.
- **Implementation:** `backend/apps/audit/{selectors,serializers,export,csv_export}.py`; `AUDIT_EXPORT_MAX_ROWS` in `config/settings/base.py`.
- **Tests:** `tests/audit/test_audit_reading.py::test_AT_AUD_04_own_history_only`, `::test_over_cap_refused_with_no_audit_row`, `::test_adjacent_range_exports_equal_the_unchunked_export`, `::test_csv_escapes_every_trigger_character`.
- **Security debt:** the export is a GET with no rate limit; a cross-site link can write an `audit.exported` row; `created_at` is trusted.
- **Architecture:** the export is built in memory (up to 50,001 rows); revisit at Phase 4.4.
- **If accepted:** as built.
- **If rejected:** a streamed or asynchronous export, or a POST export.
- **Recommendation:** **Accept with caveat.**
- **Caveats:** "for Phase 2 only"; revisit before ledger volume arrives.

**C-15: Task 10 acceptance**
- **Wording:** "Accepted by the committee… The owner's ratification of SD-81 to SD-87… remains open." §3.2: "Downgraded to 'committee-recommended'… SD-70 to SD-87 are not changed to Accepted."
- **Label:** the downgrade is correct.
- **SRS:** FR-RBAC-1 (L290), FR-RBAC-2 (L292), FR-RBAC-7, FR-RBAC-14g, FR-RBAC-14l.
- **Evidence:** no SD-70 to SD-87 row is marked Accepted in `docs/OPEN_DECISIONS.md`.
- **Tests:** the Task 10 suites (`test_staff_account_lifecycle.py`, `test_admin_set_concurrency.py`, `test_create_first_admin.py`, `test_no_self_registration.py` and others). Not re-run in this audit.
- **Security:** SD-82 (force reset refused for pending-setup accounts) and SD-83 (temporary-password expiry under any security state) are business-facing.
- **If accepted:** you still ratify the SD rows.
- **If rejected:** Task 10 reopens, and the P3-C screens are affected.
- **Recommendation:** **Accept**, then decide SD-70 to SD-87 individually.
- **Caveats:** SD-82 and SD-83 deserve explicit attention.

**C-16: a date-only `to` covers the whole Kolkata day**
- **Wording:** "a date-only to covers the whole Kolkata day (exclusive bound = next day 00:00); a date-time to stays exclusive."
- **Label:** recorded as *fully supported*; should be **provisional** (M-7). The SRS says only "by date range".
- **SRS:** FR-AUD-4 (L911).
- **Implementation:** `backend/apps/audit/serializers.py` `BoundField` (`end_of_day`) and `_StrictFilters.validate`.
- **Tests:** `test_audit_reading.py::test_date_boundaries_and_kolkata_day`, `::test_date_only_chunks_neither_overlap_nor_gap`, `::test_a_date_past_the_calendar_end_is_a_400_not_a_500`.
- **Security:** none.
- **Architecture:** fixed to Asia/Kolkata.
- **If accepted:** no change.
- **If rejected:** remove `end_of_day` and change the SPA's audit date inputs.
- **Recommendation:** **Accept** (relabelled provisional).
- **Caveats:** none.

**C-17: approved public-route list**
- **Wording:** "Adopted: auth-me, login, both signups, OTP verify and resend, the three reset routes, password setup, health. Pinned by test."
- **Label:** none recorded; effectively *fully supported*. Agreed. The real basis is FR-API-2 (L3043) plus the §15.2 sign-in routes plus I-3; §15.2 has no "Public" column, so the status document's wording "SRS §15.2 'Public' access" is imprecise.
- **SRS:** FR-API-2 (L3043–3049), §15.2 (L3083–3097).
- **Implementation:** the permission classes of each view; the list itself lives in the test.
- **Tests:** `tests/security/test_route_registry.py::test_C_17_the_views_an_anonymous_caller_may_reach_are_exactly_the_approved_public_set`, `::test_the_behavioural_public_set_agrees_with_the_static_one`.
- **Security:** any new public view fails the suite.
- **Architecture:** Phase 4 public routes (for example `/api/fest`) will need a new ruling.
- **If accepted:** no change.
- **If rejected:** edit the list.
- **Recommendation:** **Accept.**
- **Caveats:** none.

**C-18: lifting the NFR-SEC-2 hold**
- **Wording:** "Lifted only when the full-scope trigger walk (item 3) passes. Committee decision with evidence (SD-69 pattern), not owner ratification."
- **Label:** agreed. The security condition (clearing `FORCE_PASSWORD_RESET`) is now covered.
- **SRS:** NFR-SEC-2 (L644), FR-RBAC-14t.
- **Implementation:** NFR-SEC-2 is absent from `scripts/srs_trace.py` `HELD_PARTIAL`.
- **Tests:** `tests/security/test_session_trigger_walk.py` (12 real-endpoint triggers plus planted-row setup plus the FORCE/MUST reset cases); `tests/traceability/test_srs_trace_held.py`. Docstring misattribution: M-5.
- **Security:** none new.
- **Architecture:** contingent on C-1.
- **If accepted:** NFR-SEC-2 stays Tested.
- **If rejected:** put NFR-SEC-2 back in the hold list.
- **Recommendation:** **Accept**, contingent on C-1.
- **Caveats:** revisit if C-1 changes.

**C-19: no resend timing floor**
- **Wording:** "Not built. Recorded as a known gap (the unknown-email path returns faster)… building one would be a new TB-46-style proposal."
- **Label:** recorded gap. Agreed; FR-TEAM-15i's timing rule covers the reset request only.
- **SRS:** FR-TEAM-6 (L1413), FR-TEAM-15i (L1493).
- **Implementation:** the floor exists only for the reset request (`services/password.py`).
- **Tests:** none by design; `tests/security/test_enumeration.py` notes the exclusion.
- **Security:** timing can reveal `PENDING_OTP` emails. Low, because signup already discloses that an email exists.
- **If accepted:** stays on the debt list.
- **If rejected:** a new TB proposal, a view change and a timing test.
- **Recommendation:** **Accept with caveat.**
- **Caveats:** keep it on the debt list.

**C-20: AT-SEC-02 deferred**
- **Wording:** "Deferred, recorded. Not in §8's Task 14 list."
- **Label:** none recorded. Agreed.
- **SRS:** AT-SEC-02 (L4170), NFR-SEC-6 (L921), FR-API-29 (L3338).
- **Evidence:** no test; the matrix shows AT-SEC-02 Pending and NFR-SEC-6 / FR-API-29 Partial.
- **Security:** strict serializers exist, but there is no systematic proof against Team A's form rules.
- **If accepted:** stays Pending.
- **If rejected:** build it now; that needs a read of Team A's repository (owner approval).
- **Recommendation:** **Accept with caveat.**
- **Caveats:** schedule it before Team A integration.

**C-21: AT-ACC-46/47/50 proven on real routes**
- **Wording:** "Approved. The categories map to PATCH /api/auth/profile (participant), POST /api/admin/permissions/grant (staff: SideQuest Manager / Event Coordinator), PATCH /api/admin/config (admin) and GET /api/audit/mine (read-only, account-scoped)."
- **Label:** none recorded. Agreed.
- **SRS:** AT-ACC-46 (L3849), AT-ACC-47 (L3850), AT-ACC-50 (L3853).
- **Implementation:** the security-state gate middleware.
- **Tests:** `tests/security/test_security_gate.py` (`test_AT_ACC_46_…`, `test_AT_ACC_47_…`, `test_AT_ACC_50_…`, with `_refused_and_nothing_written`).
- **Security:** refusals are proven to have no side effects.
- **Architecture:** the "staff" route sits under `/api/admin/`, which is acceptable.
- **If accepted:** no change.
- **If rejected:** these ATs fall back to probe evidence (Partial).
- **Recommendation:** **Accept.**
- **Caveats:** none.

**C-22: Phase 3 started before CP-Z, bounded**
- **Wording:** "Phase 3 starts, bounded. Frontend only, under admin-portal/; no backend change; owner-accepted contracts first…; screens on provisional contracts are marked 'subject to CP-Z'; Phase 2 stays formally open until CP-Z. npm dependency installation is authorised for the plan §5 stack only, with A-3 supply-chain controls."
- **Label:** none recorded. **Partly disputed:** starting a phase before CP-Z is an owner gate. The basis cited, "the owner's brief", is **NOT VERIFIED** from the repository.
- **SRS:** none; SD-02.
- **Evidence:**
  - `admin-portal/package.json` matches plan §5.
  - `.npmrc` sets `ignore-scripts`, `save-exact` and `engine-strict`.
  - 11 source files carry the "SUBJECT TO CP-Z" marker.
  - "No backend change" by the frontend work is consistent with the file ownership seen in this audit, but no per-file diff attribution is possible on untracked files.
- **Tests:** Vitest 451/451 (re-verified in this audit).
- **Security:** A-3 controls apply.
- **Architecture:** consistent with SD-02.
- **If accepted:** P3-A to P3-E stand.
- **If rejected:** hold the `admin-portal/` work; the backend is unaffected.
- **Recommendation:** **Accept with caveat** (ratify after the fact).
- **Caveats:** Phase 2 stays formally open until CP-Z.

**C-23: Vitest dev advisories accepted**
- **Wording:** "Vitest 3.2.x dev advisories are accepted as documented risk… tinypool <=2.1.1 (critical…) and @vitest/mocker (moderate). Conditions: no vitest --ui, --api or browser mode; never run the tests on untrusted branches with secrets in the environment; revisit at P3-E."
- **Label:** none recorded. Agreed.
- **Evidence:**
  - The lockfile has vitest 3.2.7, tinypool 1.1.1 and @vitest/mocker 3.2.7.
  - The test script is `vitest run`.
  - `vite.config.ts` uses jsdom, with no UI or browser mode.
  - This audit's `npm audit` (all dependencies) reports **3 advisories: 2 critical, 1 moderate**, all dev-only. `npm audit --omit=dev` reports 0.
- **Tests:** nothing enforces the conditions. The P3-E revisit is missing (M-4).
- **Security:** dev-only; not in the production bundle.
- **If accepted:** record the revisit.
- **If rejected:** a Vitest major upgrade (separate approval).
- **Recommendation:** **Accept with caveat.**
- **Caveats:** as quoted, plus an owner rule for any future CI.

**C-24: dependency pins**
- **Wording:** "the newest release within each major line that is at least 14 days old (react-router 7.18.7, vite 7.3.8, @vitejs/plugin-react 5.2.0). jest-dom is 6.9.1, because 6.10.0 is deprecated."
- **Label:** none recorded; reads A-3's "line" as the major line. Agreed, as provisional.
- **Evidence:** `package.json` matches. "At least 14 days old" and "6.10.0 deprecated" are **NOT VERIFIED** in this audit (no registry metadata queried; only `npm audit` was run).
- **Security:** later minors carry fixes.
- **If accepted:** no change.
- **If rejected:** re-pin to the plan §5 versions.
- **Recommendation:** **Accept.**
- **Caveats:** none.

**C-25: no Phase 4 implementation in the run**
- **Wording:** "draft the 4.1 CP-0 plan only. No Phase 4 implementation in this run."
- **Label:** none recorded; conservative. Agreed.
- **SRS:** none; SD-07.
- **Evidence:** only `docs/phase-4/4.1-FESTIVAL-CONFIG-CP0-PLAN.md` exists. No Phase 4 migration or app code.
- **If accepted:** Phase 4 waits on the owner decision list.
- **If rejected:** Phase 4 would run on an unsigned base.
- **Recommendation:** **Accept.**
- **Caveats:** none.

### 3.4 Summary of recommendations

| Recommendation | Rulings |
|---|---|
| **Accept** | C-1, C-2, C-5, C-9, C-10, C-12, C-15 (then decide the SDs), C-16 (relabelled provisional), C-17, C-18, C-21, C-24, C-25 |
| **Accept with caveat** | C-3, C-4, C-6, C-7, C-8, C-12a, C-14, C-19, C-20, C-22, C-23 |
| **Decide** | C-11 (with OD-41), C-13 (P-2, P-3, P-7 and the FR-TEAM-11 freeze) |

---

## 4. Open decisions register

**Sources:**
- `docs/OPEN_DECISIONS.md`: §A owner decisions (OD), §B builder's calls (B), §C engineering proposals (TB).
- `docs/phase-2/TASK-12-IMPLEMENTATION-PLAN.md` §4 and §6.
- `docs/phase-4/4.1-FESTIVAL-CONFIG-CP0-PLAN.md`.
- The SRS. Quotes are from those files.

**Labels:**

| Label | Meaning |
|---|---|
| [SRS] | SRS text |
| [DEC] | Approved decision |
| [CMTE] | Committee ruling not ratified by the owner |
| [ENG] | Engineering recommendation already in the register |
| [AUDIT] | New observation from this audit (a proposal) |

**Decision types:**

| Type | Meaning |
|---|---|
| technical | Engineers can settle it |
| security-policy | Changes the accepted security posture |
| business-rule | The SRS does not establish the rule |
| product | User-facing behaviour or content |
| schema | Data model; usually irreversible once data exists |
| deployment | Hosting, providers or origins |

**Global precondition (C-25):** no Phase 4 slice starts until:
- CP-Z is signed;
- Tasks 4–14 are committed;
- the owner has chosen the branch.

No open decision blocks the Phase 3 code. The Phase 3 exit needs the owner's live and real-device checks, and CP-Z, because the P3-C and P3-D screens are marked "SUBJECT TO CP-Z".

### 4.1 Decisions individually requested

#### OD-14: NMIMS campus list. Type: product / content (schema only if free text is allowed)
- **Wording:** "The NMIMS campus list". Details: "*Needed:* the authoritative list, and whether "Other" with free text is allowed on the NMIMS path."
- **Status:** Open (SD-13). The interim rule SD-54 refuses "Other" and free text.
- **Requirements:**
  - FR-CFG-12 row "Campus list | 8 NMIMS campuses + "Other" | Admin-maintained";
  - FR-TEAM-3 ("From the Admin-maintained campus list");
  - FR-CNT-4, FR-API-16 / §15.3, FR-CFG-9 (campus eligibility).
  - Team A's list has seven campuses plus "Other", which does not match the SRS's eight.
- **Options and risks:**

  | Option | Description | Risk |
  |---|---|---|
  | (a) | The list, with "Other" as a plain entry | Students who pick "Other" cannot meet campus-restricted eligibility |
  | (b) | "Other" plus a `campusOther` free-text field | A new column on the Phase 2 `Account`; unvalidated personal free text; eligibility cannot match it |
  | (c) | No "Other" | Students from unlisted campuses are excluded |

- **Committee recommendation:** none.
- **Blocks:** production campus data, `/api/fest` campuses, 4.3 eligibility content, 4.14 campus analytics. It blocks no code.
- **Technically resolvable:** No. **Owner input:** Yes.
- **Next action:** the owner supplies the list and rules on "Other". The Admin enters it at runtime through the 4.1 campus CRUD; no data migration is needed.
- **Independent work:** all code. The TB-01 table exists, and tests use neutral campuses.

#### OD-37: pending-state allowlist. Type: security-policy
- **Wording:** "…omits `auth-otp-verify`, `auth-otp-resend` and `auth-signup-external`: a signed-in `PENDING_OTP` account cannot verify or resend its signup OTP, and a signed-in `REJECTED` applicant cannot reapply (OD-12 b), until they sign out. `auth-login` is on neither allowlist either…"
- **Status:** Open. Committee ruling C-11 keeps the allowlist unchanged.
- **Requirements:** FR-RBAC-14p, OD-12, SD-26 (exactly eight names), I-4, FR-API-12.
- **Options and risks:**

  | Option | Description | Risk |
  |---|---|---|
  | (a) | Unchanged; clients "log out first" [CMTE C-11] | User friction only |
  | (b) | Per-state additions: `PENDING_OTP` gets verify and resend; `REJECTED` gets external signup. Security conditions: the session account must match the body email; rotate or end sessions on activation; `auth-login` stays off both lists | Widens the deny-by-default gate. Without OD-41, activation does not rotate the session |
  | (c) | Add `auth-login` | **Vetoed by the security review** |

- **Depends on:** OD-41, OD-38 P-2 (b), and 4.1 DP-12 (also an SD-26 amendment).
- **Blocks:** nothing hard. It affects Team A's user experience in Phase 5.
- **Technically resolvable:** Yes. **Owner input:** Yes, because it amends SD-26.
- **Next action:** decide OD-37, OD-41, OD-38 P-2 and DP-12 together, as one allowlist-policy decision.

#### OD-38: profile editing, P-2, P-3, P-7 and the FR-TEAM-11 freeze question. Type: business-rule (P-2, P-3); security / privacy (P-7)
- **Wording:**
  - Register: "P-2, P-3 and P-7 need the owner. Interim: the plan's option (a) for P-2 and P-3; before and after values for P-7. Raised for the owner: FR-TEAM-11 (details edited while under Admin review)."
  - P-2: "Email or SAP change while `PENDING_OTP` / `PENDING_APPROVAL` / `REJECTED` | a) `ACTIVE` only; pending states may change direct fields only · b) add `auth-otp-verify` to the OD-12 allowlist".
  - P-3: "External `institution` / `city`, which the Admin checked against the ID card (FR-TEAM-11) | a) not self-editable · b) editable and audited".
  - P-7: "Audit content | a) before and after values (SD-36 shape) · b) field names only".
- **Requirements:**
  - FR-TEAM-50: "A participant **must** be able to edit their own profile. Changes to **email or SAP ID** **must** require re-verification by OTP before taking effect."
  - FR-TEAM-52 ("…**must** be audited"), FR-TEAM-11, NFR-PRIV-3.
- **Committee:** interim option (a) for all three. FR-TEAM-50 is held at Partial.
- **Risks:**

  | Option | Risk |
  |---|---|
  | P-2 (a) | A `PENDING_OTP` user who mistyped their email may have no way to correct it while signed in (not verified whether another path exists) |
  | P-3 (a) | Narrows FR-TEAM-50 |
  | P-3 (b) | Lets an applicant change facts the Admin verified |
  | Freeze question, under the interim | A `PENDING_APPROVAL` applicant can edit direct fields during Admin review, so an approval can cover data the Admin never saw |
  | **P-7 (a), as built** | Conflicts with NFR-PRIV-3. The purge must leave audit records "intact in pseudonymised form (Unique User ID retained, personal fields cleared)", but audit rows are immutable (FR-AUD-3, TB-49 trigger), so stored values can never be cleared. It also contradicts `docs/design/SECURITY_ARCHITECTURE.md` (metadata holds "IDs and non-personal facts only"). Audit finding **AUD-01** (HIGH) |
  | P-7 (b) | Loses forensic value (the OD-42 takeover trail) |

  [AUDIT] option (c), proposal: field names in the audit row, plus a reference to a purgeable change record that holds the values.
- **Blocks:** FR-TEAM-50 reaching Tested; CP-Z.
- **Technically resolvable:** No. **Owner input:** Yes.
- **Next action:** rule on P-2, P-3, P-7 and the freeze **now, before any real participant data is written**, with NFR-PRIV-3 in view.

#### OD-41: activation does not end other sessions. Type: security-policy
- **Wording:** "An anonymous OTP verification that activates a `PENDING_OTP` account does not end that account's other (pending) sessions, which then become fully active without a session-key rotation".
- **Status:** Open (low); recorded debt.
- **Requirements:** NFR-SEC-2's list of session-ending events does not include activation. Precedent: SD-31 (rotation at login).
- **Options and risks:**

  | Option | Description | Risk |
  |---|---|---|
  | (a) | Delete the account's other sessions on activation [ENG] | A pending session on another device is signed out |
  | (b) | (a), plus rotate the current session if OD-37 (b) is adopted | As (a) |
  | (c) | Accept | Whoever holds a pending session, which needed the password, gains full access without rotation. Low |

- **Depends on:** OD-37. **Blocks:** CP-Z only.
- **Technically resolvable:** Yes. **Owner input:** Yes (changes accepted session policy).
- **Next action:** approve (a) together with OD-37, as a small Phase 2 remediation with a trigger-walk test.

#### OD-42: no notice to the old address after an email change. Type: security-policy plus product
- **Wording:** "No notice reaches the old address when a participant's email change is confirmed (Task 12). A hijacked session plus the password can move the email to an attacker's address and then reset the password, and the owner gets no signal…"
- **Status:** Open (medium).
- **Requirements:** FR-TEAM-50; NFR-SEC-2; FR-CNT-11/14/15. Analogous precedent: B-66 (password-changed email).
- **Options and risks:**

  | Option | Description | Risk |
  |---|---|---|
  | (a) | At confirmation, send a non-credential notice to the old address with the new address masked [ENG] | A new template and its wording |
  | (b) | Also notify at request time | More noise |
  | (c) | Accept, relying on P-4 (current password required) and P-5 (credential emails to the old address cancelled) | The silent takeover path stays |

- **Depends on:** OD-02, OD-38 P-7.
- **Technically resolvable:** Yes. **Owner input:** Yes (new user-facing behaviour).
- **Next action:** approve (a) and its wording.

#### OD-04: production origins and domain layout. Type: deployment plus security-policy
- **Wording:** "Team A production origin(s) and domain layout".
  - Blocks: "2 (cookie and CSRF settings); 5".
  - Recommendation: one registrable domain (`api.` / `www.` / `admin.`).
  - Interim CSP, Permissions-Policy and `__Host-` cookie targets were recorded on 2026-12-09.
- **Status:** Open.
- **Requirements:** NFR-SEC-7, FR-API-31a (camera), SD-02 (the portal is served from the same origin), I-3; `docs/api/CONVENTIONS.md` §2 (client JavaScript reads the `csrftoken` cookie).
- **Options and risks:**

  | Option | Description | Risk |
  |---|---|---|
  | (a) | Subdomains of one domain | [AUDIT] Team A's script on `www.` cannot read a host-only `csrftoken` set by `api.`. That needs a parent-domain CSRF cookie (incompatible with the `__Host-` recommendation) or a token-delivery contract change. It also needs credentialed CORS (a new dependency or middleware, needing approval) and trusted-origin settings |
  | (b) | Team A reverse-proxies `/api` onto its own origin | Needs Team A's hosting cooperation; otherwise host-only and `__Host-` cookies work and no CORS is needed |
  | (c) | Different registrable domains | Third-party-cookie restrictions; not recommended |

- **Depends on:** OD-22. **Blocks:** production cookie, CSRF, CORS and CSP settings; Phase 5; Phase 7.
- **Technically resolvable:** No; it depends on hosting. **Owner input:** Yes, with Team A.
- **Next action:** choose a layout; then the architect writes a cookie, CSRF, CORS and CSP matrix before Phase 5.
- **Related audit finding:** AUD-02 (proxy client address, OD-22) must be closed in the same deployment design.

#### OD-05: ledger hold accounting. Type: schema (ledger semantics)
- **Wording:** "Ledger hold accounting, and the status of `TOPUP_PENDING` / `VENDOR_SETTLEMENT` as ledger entries".
- **Status:** Open.
- **Requirements:**
  - §3.3.2 types: HOLD "Debit (held)", `PREDICTION_RETURN` "Credit", LOSS/DEBIT "Settles hold", `TOPUP_PENDING` "None", `VENDOR_SETTLEMENT` "Internal".
  - FR-LDG-11 ("confirmed balance **minus all active holds**").
  - FR-DATA-8, FR-API-25.
  - FR-LDG-3 ("Amount | Positive integer"; "Participant ID | Whose balance moves").
  - FR-RDM-13 (`VENDOR_SETTLEMENT` written in the same transaction).
- **Options and risks:**

  | Option | Description | Risk |
  |---|---|---|
  | (a) | HOLD and RETURN have no balance effect; LOSS and DEBIT debit at settlement [ENG] | Needs an explicit signed-effect column (TB-55 style) |
  | (b) | HOLD debits; LOSS and DEBIT are zero-amount markers | Zero amounts breach FR-LDG-3 |

  - Either way, `TOPUP_PENDING` and `VENDOR_SETTLEMENT` sit outside the participant ledger or have zero effect.
  - `VENDOR_SETTLEMENT` has no natural participant.
- **Depends on:** B-29, OD-08, TB-14, TB-16, TB-55.
- **Blocks:** 4.4 holds, and through them 4.10, 4.11, 4.12 and 4.14 reconciliation.
- **Technically resolvable:** Partly (FR-LDG-11, FR-DATA-8 and FR-API-25 favour (a)). **Owner input:** Yes; the SRS table wording is reinterpreted.
- **Next action:** decide before the 4.4 migration checkpoint. The ledger is append-only, so reworking it later is expensive.
- **Independent work:** the non-hold ledger core, on a schema with a signed-effect column that fits either option.

#### B-29: hold expiry per type. Type: business-rule (confirmation)
- **Wording:** "Hold expiry is **per type**: redemption holds expire in minutes, **prediction holds never expire** (FR-LDG-19)".
- **Status:** Unconfirmed, High priority.
- **Evidence:** the substance is already normative SRS text:
  - FR-LDG-19: a prediction hold "**must not** be released by a timer".
  - FR-LDG-19a.
  - FR-CFG-12 rows "Redemption hold expiry | Admin-defined, minutes" and "Prediction hold expiry | **None**".
- **Options:** confirm; or override, which would contradict FR-LDG-19.
- **Blocks:** 4.4 holds, 4.10, 4.12.
- **Technically resolvable:** effectively Yes. **Owner input:** confirmation only.
- **Next action:** confirm together with OD-05.

#### B-35: order state machine. Type: business-rule plus schema
- **Wording:** "**Order state machine**: `VALIDATING` → `AWAITING_PAYMENT` → `PAID` → `COMPLETED`, with `BLOCKED`, `EXPIRED` and `FAILED` (§5.2a)".
- **Status:** Unconfirmed, High priority.
- **Requirements:** §5.2a; A-58; FR-REG-5a to 5d; FR-REG-6b; FR-REG-13; FR-PAY-8.
- **Options and risks:**

  | Option | Description | Risk |
  |---|---|---|
  | (a) | Confirm | — |
  | (b) | Confirm with the OD-18 additions | — |
  | (c) | Add `FAILED` → `AWAITING_PAYMENT` retry | Reservations are already released on `FAILED`, so the retry must re-reserve and can fail |

- **[AUDIT] gap, not in the register:** a participant cannot abandon an `AWAITING_PAYMENT` order, so its places stay held until the hold expires.
- **Blocks:** 4.5 webhook-to-order wiring; 4.6.
- **Technically resolvable:** No. **Owner input:** Yes.
- **Next action:** decide together with OD-18.

#### OD-18: failed-order retry; children of an expired order. Type: business-rule
- **Wording:** "Payment retry on a `FAILED` order; the state of children when an order `EXPIRED`s".
- **Status:** Open.
- **Requirements:**
  - §5.2a: `EXPIRED` "…children voided (FR-REG-5c)"; `FAILED` "reservations released".
  - `VOID` is defined as "Roster lock passed while still unconfirmed (§6.7)".
  - FR-DATA-2, FR-TEAM-44.
- **Options and risks:**

  | Question | Option | Risk |
  |---|---|---|
  | Retry | (a) No retry; the participant resubmits [ENG] | — |
  | Retry | (b) Retry on the same order | — |
  | Children | (i) `VOID` with `void_reason` `ORDER_EXPIRED` / `ORDER_FAILED` [ENG] | [AUDIT] FR-TEAM-44's void effects (email all members, invalidate QR, return capacity) are written for roster-lock voids. They must be scoped so an expired unpaid order sends no email and does not release capacity twice |
  | Children | (ii) A new registration state | Amends §5.3 |
  | Children | (iii) Leave them `PENDING_PAYMENT` | Blocks resubmission under FR-DATA-2 |

- **Blocks:** 4.6, the FR-API-31 critical path for Team A.
- **Technically resolvable:** No. **Owner input:** Yes.

#### OD-13: team registration model; slots held for keys with no account. Type: schema plus business-rule (TB-43)
- **Wording:** "Team registration row model, and slots held for keys with no account".
- **Status:** Open.
- **Requirements:**
  - A-58 ("one line item and one child registration per event"), FR-PAY-3d.
  - §16.2 `Registration` (`base_coins_awarded` "this participant's share"; one `qr_token` per row).
  - FR-REG-24 ("**each member** receives their own QR"), FR-REG-17, FR-REG-9, FR-DATA-2.
  - FR-TEAM-22 ("**must** be linked to an activated platform account"), FR-TEAM-24, AT-TEAM-02.
- **Options and risks:**

  | Question | Option | Risk |
  |---|---|---|
  | Row model | (a) One Registration per member [ENG] | Member rows inherit the paid state and must not count against capacity |
  | Row model | (b) One per team, with member children | Conflicts with §16.2 and FR-DATA-2 |
  | Held slots | (i) An invitation in a `PENDING_ACCOUNT` sub-state keyed by SAP ID or Unique User ID [ENG] | [AUDIT] Stores a non-user's identifier without consent (NFR-PRIV-2); must never count as a member (FR-TEAM-22) |
  | Held slots | (ii) An anonymous seat count | — |
  | Held slots | (iii) No hold | Contradicts FR-TEAM-24 |

- **Blocks:** 4.6, and through it 4.7, 4.8 (B-09), 4.10 (B-18) and Team A registration.
- **Technically resolvable:** No. **Owner input:** Yes.

#### OD-27: Event Coordinator roster powers. Type: business-rule (authorisation)
- **Wording:** "What roster powers does an Event Coordinator have? (C-29)".
- **Status:** Open.
- **Requirements:**
  - §2.2.4 ("Manage teams and rosters for their assigned events");
  - FR-TEAM-35 ("Only the **team leader** **must** be able to add or remove members");
  - FR-TEAM-42 ("Admin **may** still intervene");
  - §2.4 ("View registrations" scoped for Event Coordinators).
- **Options and risks:**

  | Option | Description | Risk |
  |---|---|---|
  | (a) | Read-only rosters plus the at-risk report [ENG]; least-privilege and can be widened later | The Admin is the only person who can fix rosters on the day |
  | (b) | Coordinators edit rosters before lock | Contradicts FR-TEAM-35 |
  | (c) | Coordinators intervene after lock | Contradicts FR-TEAM-42 |

- **Blocks:** 4.6 capabilities.
- **Technically resolvable:** No. **Owner input:** Yes.

#### TB-03: `FestivalDay`. Type: schema
- **Wording:** "`FestivalDay` rows (day number, label, SideQuest operating window) derived from the start and end dates"; if rejected, "Day labels and windows held as JSON on settings".
- **Status:** Proposal (needs approval under SD-07).
- **Requirements:** FR-SYS-4/5/6, FR-API-16/17. FR-SQ-4 (window editable by the **SideQuest Manager**); FR-SQ-5 (per day).
- **Options and risks:**

  | Option | Description | Risk |
  |---|---|---|
  | (a) | The narrower 4.1-plan version: day number and label only; the window arrives in 4.8 | An additive migration in 4.8 |
  | (b) | The full TB-03 now | [AUDIT] The SideQuest Manager would edit window values on rows that only the Admin-only settings service writes; needs a capability split |
  | (c) | JSON on the settings row | 4.3 slots and 4.8 windows have nothing to reference by foreign key |

- **[AUDIT]:** once slots reference days, the plan's "rewrite the day rows" step must update rows by `day_number`, never delete and re-insert them.
- **Blocks:** 4.1 schema, 4.3 slots, 4.8 windows.
- **Technically resolvable:** Yes. **Owner input:** Yes, formally. The approval should name the narrower scope.

#### TB-04: `EventCategory`. Type: schema
- **Wording:** "`EventCategory` (Admin-maintained list)"; if rejected, "Category becomes free text".
- **Status:** Proposal.
- **Requirement:** FR-CFG-5 ("Category | enumeration | Admin-maintained list"). The list itself is SRS-required; only the table form is the proposal. [AUDIT] Free text would not satisfy FR-CFG-5.
- **Options and risks:**

  | Option | Description | Risk |
  |---|---|---|
  | (a) | A table mirroring `Campus`, deactivate-only | — |
  | (b) | A JSON list on settings | Renaming a category breaks references |
  | (c) | A code enum | Fails "Admin-maintained" |

- **Blocks:** 4.1 CRUD, 4.3 event reference, 4.2 events feed.
- **Technically resolvable:** Yes. **Owner input:** Yes, formally.

### 4.2 Other unresolved decisions that block Phase 3 exit or Phase 4

**Owner decisions (OD):**

| ID | Type | Blocks | Technically resolvable | Owner input | Work that can continue, or next action |
|---|---|---|---|---|---|
| OD-01 | deployment / vendor | 4.5 live payments | No | Yes | Provider-neutral adapter with a fake gateway |
| OD-02 | deployment | Production email | No | Yes | Console backend in development. Note audit **AUD-03**: the Celery worker defaults to development settings |
| OD-03 | deployment | Production uploads (4.2, 4.8, 4.9) | No | Yes | Private media root (SD-60); pair with TB-11 |
| OD-06 | business-rule | 4.11 AT-TOP-11f | No | Yes | Global expiry |
| OD-07 | business-rule | 4.10 settlement | No | Yes (needs the Event Coin SRS v1.1 formula) | Markets, stakes, void |
| OD-08 | business-rule | 4.11 | No | Yes | Expiry of coins not under hold |
| OD-09 | business-rule / errata | 4.9 AT-CHL-08d | No | Yes | The other four forfeit cases |
| OD-10 | schema | 4.9 | Largely: FR-CHL-11c specifies "absolute timestamps computed relative to the moment of assignment, from Admin-configured offsets" | Confirm | Close as an interpretation |
| OD-15 | product data | 4.13 gender field | No | Yes | Rest of accommodation |
| OD-16 | business-rule | 4.8, 4.9 | Partly (FR-CHL-11a requires human review) | Yes | Import and validation |
| OD-17 | business-rule | 4.8 import | No | Yes | — |
| OD-19 | business-rule plus schema | 4.13 | No | Yes | — |
| OD-20 | business-rule | 4.8, 4.9 | No | Yes | — |
| OD-22 | deployment | Phase 7 | No | Yes | **Audit AUD-02:** the trusted-proxy design must close the global per-address limit problem |
| OD-24 | documentation | Nothing | No | Yes | The errata list keeps growing (OD-30, C-9) |
| OD-26 | security-policy | 4.8 | No | Yes | — |

**Builder's calls (High priority, need confirmation).** Each already has normative SRS body text:
- B-22 → FR-SQ-51b (4.8, 4.9).
- B-24 → FR-SQ-35a/b (4.8; tied to OD-17 and TB-20).
- B-25 → FR-SQ-63a (4.8; tied to TB-23).
- B-27 → FR-RDM-12a (4.12).

**Builder's calls (other):**
- B-07 (Low; 4.3 and 4.6) and B-18 (Medium; 4.10).
- Medium: B-11 (Phase 5), B-26 (4.11, 4.14), B-28 (staff and vendor endpoints), B-30 and B-31 (4.13), B-36, B-37 and B-46 (4.6), B-38 (4.9), B-42 (Phase 6).

**Engineering proposals (TB):**
- **TB-02 scope amendment** (schema and governance; blocks 4.1). The approved text says "other fields arrive in Phase 4.1". The amendment has each slice add its own fields, so no stored default depends on an open owner decision.
- **TB-05, TB-06, TB-07, TB-30, TB-61** (schema for 4.3): technically resolvable, but need formal approval under SD-07. TB-61 gives FR-REG-5's "Sub-activity selected" an entity.
- **TB-36** (Admin CRUD routes): approve per slice.
- **TB-11:** deferred to 4.8, but 4.2 needs it earlier for logos and photos (FR-CNT-20/23).
- **Still proposals, by slice:**

  | Slice | Proposals |
  |---|---|
  | 4.3 / 4.6 | TB-08, TB-09 |
  | 4.4 | TB-15, 16, 17, 55, 56, 66 |
  | 4.5 / 4.6 | TB-28 |
  | 4.7 | TB-12 (template part), 13, 40 |
  | 4.8 | TB-18 to 24, 35, 59, 62 |
  | 4.10 | TB-27 |
  | 4.11 | TB-14, 60 |
  | 4.12 | TB-25 |
  | 4.13 | TB-26 |

### 4.3 Decisions this audit raises (not yet in the register)

| # | Decision | Source | Type | Recommendation |
|---|---|---|---|---|
| N-1 | Trusted-proxy client address (hop count) before any deployment; record it in OPEN_DECISIONS as a go-live blocker (today it is only in `TASK-4-IMPLEMENTATION-PLAN.md:72` and OD-22) | AUD-02 | deployment / security | Decide with OD-04 and OD-22 |
| N-2 | Admin credential issue moves an account out of `FORCE_PASSWORD_RESET`. OD-30 says only the reset flow clears it, and C-9 covers only setup → temporary password | CR PR-1 (audit §15) | security-policy | Owner ruling plus a test |
| N-3 | FR-RBAC-14g says an expired temporary password "must then require a fresh issuance", but `reset_eligible` lets a `MUST_CHANGE_PASSWORD` account clear itself through the email reset (FR-RBAC-14k may justify this) | ARC table, CR PR-2 | security-policy / SRS interpretation | Owner ruling; errata candidate |
| N-4 | NMIMS signup is self-declared. Any email plus an unused SAP ID makes an `ACTIVE` account with no approval, which can squat on a real student's SAP ID. The SRS says "college email" but gives no domain rule | SEC risk 1, INT R-3 | business-rule | Owner ruling; errata candidate (domain allowlist) |
| N-5 | Unverified `PENDING_OTP` accounts never expire, so a squatter can block the real owner's email or SAP ID indefinitely. No cleanup of consumed or expired credential rows or the `EmailLog` | BE risk | business-rule / data retention | Owner ruling with NFR-PRIV-3 retention |
| N-6 | Suspension leaves grants live; reinstatement revives them (I-2). Should suspension revoke grants? | AUD-43 | security-policy | Owner ruling |
| N-7 | An Admin can issue another Admin a temporary password and take over that account (inherent in FR-RBAC-14e). Extra control for Admin targets? | SEC risk 8 | security-policy | Owner ruling |
| N-8 | A SideQuest Manager holds `GRANT_PROCTOR` but has no account-lookup route, so the capability is unusable from the portal | AUD-39 | product / API | Owner ruling on a minimal lookup endpoint |
| N-9 | Audit `participant` column semantics: grant rows record the staff holder, while accounts flows record `None` for staff. The audit log is append-only, so settle this before production | AUD-63 | schema / technical | Engineering ruling before production |

---

## 5. Phase 2 CP-Z acceptance checklist

**Column legend:**

| Column | Meaning |
|---|---|
| A | Committee acceptance |
| B | Evidence verified by this audit |
| C | Conditions still open |
| D | Owner acceptance |
| E | Checks needing a development environment or database |

### 5.1 Per task

| Task | Acceptance criteria (plan) | Evidence and tests | Review verdicts | Remaining defects | Outstanding dependencies |
|---|---|---|---|---|---|
| **10: Staff accounts, first Admin, T10-D/E** | `docs/phase-2/TASK-10-IMPLEMENTATION-PLAN.md`. Staff create/list/suspend/reinstate/role; last-Admin guard (TB-69); first Admin; Coordinator scope for Volunteers (OD-11); no self-registration (AT-RBAC-16) | `tests/accounts/test_staff_account_lifecycle.py`, `test_create_first_admin.py`, `tests_committed/test_admin_set_concurrency.py`, `test_first_admin_concurrency.py`, `tests/security/test_no_self_registration.py`. Advisory lock verified at all 6 membership call sites | **A:** committee-*recommended* (C-15); code review and security review closed in the previous run. **D:** not accepted; SD-70 to SD-87 not ratified | AUD-30 (stale actor authority), AUD-32 (force-reset deadlock), AUD-24 (UI self-actions) | Owner ratification of SD-70 to SD-87, especially SD-82 and SD-83 |
| **11: Permission grants** | Plan `TASK-11-IMPLEMENTATION-PLAN.md`; C-1 to C-8 | `tests/access/*` (capabilities, grants, revocation sessions, expiry); `tests_committed/test_grant_concurrency.py` (22) | **A:** accepted with conditions. Security and code review closure checks done | AUD-16 (sweep scaling), AUD-37 (no duplicate-grant race test), AUD-39 (SQM lookup), AUD-43 (grants revive), AUD-45 (id probing), M-1 / M-2 wording | OD-33 and OD-34 ratified via C-1 and C-2. AT-RBAC-10 and FR-RBAC-16 stay Partial until 4.8 |
| **12: Profile and re-verification** | Plan `TASK-12-IMPLEMENTATION-PLAN.md` §6; C-13 | `tests/accounts/test_profile.py`, `test_profile_reverification.py` (98), `tests_committed/test_profile_concurrency.py` | **A:** accepted with conditions | **AUD-01 (HIGH)**; OD-42 (MEDIUM, recorded) | **OD-38 P-2, P-3, P-7 and the FR-TEAM-11 freeze.** FR-TEAM-50 held Partial |
| **13: Audit reading** | Plan `TASK-13-IMPLEMENTATION-PLAN.md` §8; C-14, C-16 | `tests/audit/test_audit_reading.py` (127 incl. chunking proof, CSV escaping, over-cap) | **A:** accepted with conditions | AUD-41 (weak `OverflowError` guard), AUD-49 (GET export debt), C-16 label should be provisional | OD-39 ratification. Revisit the export (cap, streaming) before Phase 4.4 |
| **14: Security regression suite, contract** | Status §3.3; C-17 to C-21 | `tests/security/test_route_registry.py`, `test_session_trigger_walk.py`, `test_enumeration.py`, `credential_sweep.py` (+27 self-tests), `test_restricted_state_walk.py`, `test_security_state_table.py`, `test_auth_response_shape.py`; `docs/api/CONVENTIONS.md` v1 (draft) | **A:** accepted (both closure checks) | AUD-35 (auth error shape on non-DRF paths), AUD-48 (sweep not in `tests_committed`), AUD-51 (AT-SEC-01 / AT-ACC-14 over-claim) | Share `CONVENTIONS.md` (your act). OD-04 for production cookies and origins |

### 5.2 Cross-cutting checks

| Check | A: Committee | B: Verified by this audit | C: Open conditions | D: Owner | E: Needs dev environment or database |
|---|---|---|---|---|---|
| Security review | Each task reviewed and closure-checked | Re-audited independently: no CRITICAL; 1 HIGH (AUD-01); MEDIUM AUD-02, 03, 04 | AUD-01 decision; AUD-04 fix; AUD-02 and AUD-03 before deployment | Pending | — |
| Independent code review | Per task | Re-reviewed line by line (CR-1 to CR-6, PR-1 to PR-8) | P1 list (audit report §20) | Pending | — |
| Backend test results | 1691 passed (status §3.9) | **NOT VERIFIED.** Not re-run (database rule) | — | Pending | **Yes:** run both suites on an isolated test database |
| Concurrency test results | 59 passed | **NOT VERIFIED.** Not re-run. Tests statically confirmed to exercise deterministic interleavings, apart from a few probabilistic free-run tests | AUD-07: not run automatically | Pending | **Yes** |
| Lint / static checks | Clean | **Verified:** ruff, `manage.py check`, deploy check (W021) | — | — | — |
| Requirement traceability | 84 Tested / 41 Partial / 527 Pending | `srs_trace check` OK; 30 of 35 sampled justified | **AUD-08:** FR-TEAM-3, FR-TEAM-18, AT-RBAC-20 over-claimed (AT-SEC-07 borderline). Honest figure about 81 Tested | Pending | — |
| Documentation consistency | Updated in-run | `CONVENTIONS.md` matches the code | AUD-55: `ARCHITECTURE.md` §4 and header; `SECURITY_ARCHITECTURE` vs AUD-01 and the AT-AUD-03 claim; M-1 to M-7; close report omits C-25 | Pending | — |
| Migrations | None new in Phase 2 Tasks 10–14 (C-25 verified) | Static: migrations present for the Task 1–8 schema | — | Pending | **Yes:** `migrate` as owner on the dev database (earlier tasks' migrations are already applied, per memory; not verifiable here) |
| Privileges | Append-only audit and settings history | Static: trigger, REVOKE and reconciliation code verified | — | Pending | **Yes:** `check_db_privileges` |
| Manual runtime walk (master plan §12 item 7) | Not done | — | — | Pending | **Yes:** runserver plus curl: signup → OTP → login → me → logout; reset; first Admin → setup; force reset → old cookie refused |
| Commits | None (forbidden in the run) | 0 staged, 24 modified, 222 untracked | Commit Tasks 4–14 and `admin-portal/` in reviewable commits, under the D-GIT identity | **Your authorisation** | — |

> **Update (2026-12-09):** the "Backend test results" and "Concurrency test results" rows above record the audit-time position. Both suites have since been run on an isolated test database, which is column E's condition: main 1,779 passed and concurrency 59 passed (§17), re-confirmed after the `TF_CACHE_URL` change by the final regression run (§18). The migration, privilege and manual-walk rows (Z-4) are still not run.

### 5.3 CP-Z recommendation

**Sign CP-Z only with these conditions recorded:**
- (1) P-7 decided, and AUD-01 remediated before the first production write.
- (2) AUD-08 statuses corrected.
- (3) Both backend suites re-run green on an isolated database.
- (4) The P1 fixes (audit report §20) scheduled as the first post-CP-Z task.
- (5) The dev-database checks in column E done by you.

**Alternatively:** keep Phase 2 open until (1) to (3) are done.

---

## 6. Phase 3 acceptance checklist

**Classification legend:**

| Code | Meaning |
|---|---|
| VL | Verified locally in this audit (command run) |
| VS | Verified by static review |
| LB | Requires a live backend |
| RD | Requires a real device |
| PO | Requires the Project Owner |
| NV | Not verified |

| Check | Classification | Evidence / notes |
|---|---|---|
| Frontend tests | **VL** | `npx vitest run`: 21 files, 451 passed |
| TypeScript typecheck | **VL** | `tsc -p tsconfig.app.json --noEmit` and the node config: clean |
| Production build | **VL** | `vite build` to a scratch directory: 302.75 kB JS (94.61 kB gzip), 4.19 kB CSS; dev-only `/dev/scan` absent from the bundle |
| Production dependency audit | **VL** | `npm audit --omit=dev`: 0. Dev: 2 critical + 1 moderate (Vitest toolchain, C-23) |
| Backend API integration | **VS** / **LB** | Request and response shapes match the serializers (integration engineer). No live call has ever been made |
| Authentication (login, logout, `/me` bootstrap) | **VS** / **LB** | `client.ts`, `AuthProvider` (generation counter); live login **NV** |
| Session handling | **VS** | 401 → anonymous; `ACCOUNT_NOT_ACTIVE` clears; `PASSWORD_CHANGE_REQUIRED` refetches `/me`; no web storage |
| Password setup and reset | **VS** / **LB** | Token scrubbed before first paint (mutation-proven earlier); reset tokens in state only. Live flow **NV** |
| Forced change / forced reset | **VS** | `password/change` never called for `FORCE_PASSWORD_RESET` (tested). Backend gap AUD-29 affects semantics |
| Role-aware navigation | **VS** | `capabilities.json` drift-tested against the backend; UI gating labelled as convenience |
| Seven-role verification | **PO** / **LB** | The exit demo for all seven roles needs a live backend: **NV** |
| Account management | **VS** | AUD-05 (MEDIUM), AUD-24, AUD-22 open |
| External approvals | **VS** | ID-document blobs: allowlisted preview types, download-only otherwise; a reason is required |
| Permission management | **VS** | IST expiry (`toIstIso`); revoke warning. AUD-39: SideQuest Managers have no account lookup |
| Audit log | **VS** | Filters encoded once; metadata rendered as text; CSV download |
| Settings | **VS** | Only changed keys plus version and reason; 409 handled |
| User activity (`/audit/mine`) | **VS** | Date-only bounds; `%2B` encoding |
| QR scanning | **VS** / **RD** | Gesture-only camera start; tracks stopped on unmount, when hidden and on `onended`; manual entry always shown. Real camera **NV** (RD) |
| CSRF | **VS** | Read fresh from the cookie; exact failure-message match with drift test; `same-origin` referrer |
| Security (XSS, redirects, blobs, supply chain) | **VS** | Source scan (incl. CSS); `safeNext` robust; exact pins; `ignore-scripts`. AUD-53 (bundle check can run on a stale `dist/`) |
| Accessibility | **VS** / **NV** | Accessible-name and contrast tests exist. **AUD-06 (MEDIUM)** focus loss. Screen-reader behaviour of mobile cards **NV** |
| Responsive design | **NV** / **RD** | CSS reviewed; visual checks at 360 px and 1024 px not done |
| Real-device testing | **RD** / **PO** | Android Chrome camera; iOS manual entry; native `<dialog>` Esc / backdrop: **NV** |

**Phase 3 recommendation:**
- **Accept the code with conditions:** fix AUD-05 and AUD-06.
- **The Phase 3 exit is NOT met.** "A staff member can sign in, complete setup and see only their role's modules, on desktop and phone" needs the live and device checks above, done by you.
- **Starting Phase 3 before CP-Z (C-22)** needs your after-the-fact ratification.

---

## 7. Phase 4 dependency graph

**Sources:** `docs/IMPLEMENTATION_ROADMAP.md` (Phase 4), the SRS, `docs/OPEN_DECISIONS.md` and `docs/phase-4/4.1-FESTIVAL-CONFIG-CP0-PLAN.md`.

**Precondition for every slice:** CP-Z, the commits and the owner's branch decision (C-25). No slice has started; the only artifact is the 4.1 draft plan.

### 7.1 Per module

| Slice | SRS scope | Needs first | Decisions | Schema proposals | Key APIs | Permissions | Security focus | Can start alone? |
|---|---|---|---|---|---|---|---|---|
| **4.1 Festival configuration** | FR-SYS-4–6; FR-CFG-12 (calendar, info and campus rows); FR-CFG-13; FR-CFG-14/15 (mechanism); FR-API-16/17; proposed move of FR-CNT-4/5 into this slice. ATs: AT-CFG-02, 03, 07 | Phase 2 (CP-Z); Phase 3 shell for the screens | OD-14 (content only); DP-4, DP-10, DP-12, DP-15; B-14, B-19 | TB-02 amendment, TB-03 (narrower), TB-04, TB-36 | `GET /api/fest`; `PATCH /api/admin/config`; campus and category CRUD | `CONFIGURE_PLATFORM` (Admin) | Anonymous calls create no session (SD-24); a deliberate change to the C-17 public-route test; the DP-12 gate change; https-only social links; no seed audit row | **Partial.** CP-0 drafted; owner decisions needed |
| **4.2 Content and public APIs** | FR-CNT-1–3, 17–26; FR-API-10, 13–19; NFR-API-1. ATs: AT-CNT-08–12 | 4.1. [AUDIT] The events feed and schedule (FR-API-13–15, 18, 19) need 4.3; `places_remaining` needs 4.6. Split into **4.2a** (sponsors, speakers, FAQ, announcements display, caching) and **4.2b** (events and schedule, after 4.3) | OD-03; DP-15 (the cache must fail open) | TB-11, TB-36 | Public content GETs | Admin (§2.4 Content rows) | FR-SEC-1 uploads; rich-text encoding; cache invalidation; no Team A editorial fields (FR-API-18); slug changes need confirmation (FR-API-19) | **Partial** (4.2a) |
| **4.3 Events** | FR-CFG-1–11, 16–18; FR-RBAC-6; FR-REG-38/39. ATs: AT-CFG-01, 04, 08; AT-RBAC-02 | 4.1 | B-07, B-19, OD-14 (content) | TB-05, 06, 07, 09, 30, 61, 36 | Event and exhibit CRUD; event results | Admin creates and deletes; Event Coordinator edits within scope (first object-scoped capability, FR-RBAC-3c) | Object-level scope checks (no direct-reference access to other events); extend the route walks. [AUDIT] FR-REG-38 results reference 4.6 entities, so move results to 4.6 | **Partial** (after 4.1) |
| **4.4 Coin ledger** | FR-LDG-1–20, 19a; FR-RBAC-4/5; FR-DATA-5–8. ATs: AT-PAY-07–18; AT-RBAC-04, 12, 14 | Phase 2; 4.1 (config versioning, adjustment threshold) | **OD-05, B-29** | TB-15, 16, 17, 55, 56, 66; also extending the TB-49 triggers to the ledger (SD-14 keeps triggers on audit only) | Balance and history; `admin/coins/adjust` with approval; reversals | Coin Manager, Admin approval above the threshold; reversal Admin-only | REVOKE UPDATE/DELETE (FR-LDG-12); DB-unique idempotency key; balance row-lock order relative to the account row and the active-Admin lock; never negative | **Partial** (non-hold core); **No** (holds) |
| **4.5 Payments** | FR-PAY-1–11, 3a–3f; FR-API-6, 23, 24. ATs: AT-PAY-01–06, 19–22 | Phase 2 (registration fees stay outside the coin economy) | OD-01 (live only), **B-35, OD-18** | TB-17, TB-28 | Payment initiate and read; `POST /api/webhooks/payment` | Participant initiates; webhook signature-authenticated | First CSRF-exempt, signature-authenticated route: needs a gate and route-registry security review; log signature failures; no participant path marks payment success (FR-API-24) | **Partial** (fake gateway) |
| **4.6 Orders, registrations, teams, QR, check-in** | §5; §6.4–6.8; FR-API-19a–22. ATs: AT-REG-01–22, AT-TEAM-01–20, AT-PAY-23–26, AT-ACC-13/17, AT-CFG-05/09/10, AT-API-01/02 | 4.3, 4.4, 4.5 | **OD-13, OD-18, OD-27, B-35**; B-02, 08, 12, 36, 37, 43, 46, 47 | TB-43, 08, 09, 17, 24, 28 | Orders, registrations, teams, scan/check-in | Event Coordinators and Volunteers scan within scope; Admin cancels and finalises; manual check-in needs a reason | Capacity locks in a fixed order (FR-REG-5d); signed, event-scoped QR; minimal, rate-limited team lookup; idempotency keys; server-side revalidation (FR-API-29/30). Closes AT-ACC-01/10 | **No** |
| **4.7 Notifications and announcements** | FR-CNT-6–16. ATs: AT-CNT-01–07 | 4.2, 4.6, Phase 2 `EmailLog` | OD-02 | TB-12, 13, 40 | Templates, announcements | Admin | Admin-editable templates must not execute code or carry credentials; no stored bodies; only announcements are opt-out (FR-CNT-16). Note audit **AUD-20** (send-time rendering) | **Partial** |
| **4.8 SideQuest** | FR-SQ-*; FR-SYS-9–11; FR-RBAC-8–12. ATs: AT-SQ-01–53 plus the roadmap's RBAC/SYS/CFG/API ATs | 4.1 (days), 4.3, 4.4, 4.6 (B-09), Phase 2 grants | **OD-16, 17, 20, 26; B-22, 24, 25**; OD-03 | TB-11, 18–24, 35, 59, 62 | Labs, attempts, review, results import | `PROCTOR`, `SIDEQUEST_*` with scope; closes AT-RBAC-10 and FR-RBAC-16 | Hardened Excel parsing; staff-only uploads from their own session; immutable result file; append-only flags; reward idempotency per attempt. Note audit **AUD-16** (expiry sweep scaling) | **No** |
| **4.9 Challenges** | FR-CHL-*. ATs: AT-CHL-01–24 | 4.8, 4.4 | **OD-09, 10, 16, 20**; B-10, 38, 41, 49, 52 | — | Challenge pools and assignment | Admin approves pools | Evidence uploads; idempotent fee debit and forfeit | **No** |
| **4.10 Predictions** | FR-PRD-*. ATs: AT-PRD-01–17 | 4.4 holds, 4.3, 4.6 (B-18) | **OD-07, B-18, B-29** | TB-27 | Markets, stakes, settlement | Admin settles and reverses | FR-LDG-9 lock shared with redemptions; reversal Admin-only | **No** |
| **4.11 Top-ups and expiry** | FR-TOP-*. ATs: AT-TOP-01–18; AT-RBAC-05; AT-CFG-06 | 4.4, 4.5; [AUDIT] also 4.12 (the FR-TOP-6b stock-aware guard needs inventory) and 4.10 (OD-08) | **OD-06, OD-08**; B-05, 26, 39 | TB-14, TB-60 | Top-up and expiry sweep | Admin | Rate snapshotted at initiation; the sweep runs as a singleton | **No** |
| **4.12 Redemption and vendors** | FR-RDM-*. ATs: AT-RDM-01–20; AT-RBAC-13 | 4.4 holds | **B-27, OD-05** (`VENDOR_SETTLEMENT`); B-03 | TB-25 | Redemption code, vendor QR, inventory | Vendor (minimal personal data) | Brute-force limits on the short redemption code (note audit **AUD-04**: limiter atomicity must be fixed first); QR rotation; fixed balance and inventory lock order | **No** |
| **4.13 Accommodation** | FR-ACM-*. ATs: AT-ACM-01–18 | 4.5, 4.1 (not the ledger, B-06) | **OD-15, OD-19**; B-04, 30, 31 | TB-26, TB-64 | Accommodation booking | Admin | Gender and ID-document personal data; consent | **No** (could move to just after 4.5 once its decisions are made) |
| **4.14 Analytics, reconciliation, exports** | FR-ANL-*; NFR-ANL-1; FR-AUD-6; FR-SEC-2/3. ATs: AT-ANL-01–09; AT-AUD-01/03/05; AT-SEC-09 | Everything else | B-15, B-26; NFR-PRIV-3 purge policy; revisit OD-39 P-6 | TB-24 | Reports, exports, reconciliation | Admin; scoped access for Coin Manager, SideQuest Manager, Event Coordinator and Vendor | CSV escaping; export rate limit (recorded debt); export streaming (ARC-7) | **No** |

### 7.2 Graph

```
CP-Z + commits + branch decision ──► Phase 3 exit (owner live checks)
   │
 4.1 [TB-02 am., TB-03, TB-04, TB-36, DP-12; OD-14 content later]
   ├──► 4.2a content/cache [TB-11, OD-03]
   ▼
 4.3 [TB-05/06/07/30/61, B-07] ──► 4.2b events/schedule
   │      4.4a ledger core ─[OD-05, B-29]─► 4.4b holds
   │      4.5 payments core [OD-01 live only]
   ▼        │          │
 4.6 [OD-13/18/27, B-35] ◄─┘ (needs 4.3, 4.4a, 4.5)
   ├─► 4.7 notifications
   ├─► 4.8 SideQuest [OD-16/17/20/26, B-22/24/25] ─► 4.9 challenges [OD-09/10]
   └─► 4.10 predictions [OD-07, B-18] ◄─ 4.4b
 4.4b ─► 4.12 redemption [B-27] ─► 4.11 top-ups/expiry [OD-06/08] ◄─ 4.5, 4.10
 4.5 ─► 4.13 accommodation [OD-15/19]
 all ─► 4.14 analytics/reconciliation/exports
```

## 8. Modules that can start independently, once CP-Z is signed

| Module | Blocking prerequisites |
|---|---|
| **4.1 Festival configuration** | Owner approves the TB-02 amendment, TB-03 (narrower scope), TB-04 and TB-36 (for these routes), and decides DP-12 (with OD-37). OD-14 is needed only for production content |
| **4.2a Content** (sponsors, speakers, FAQ, announcement display, caching) | After 4.1. Needs TB-11 brought forward and OD-03 for production storage |
| **4.3 Events** | After 4.1. Needs TB-05, TB-06, TB-07, TB-30 and TB-61 approved and B-07 confirmed |
| **4.4a Ledger core**, non-hold entries | Can start in parallel with 4.3, on a schema whose signed-effect column fits either OD-05 option. Its migration checkpoint must still wait for OD-05 |
| **4.5 Payments core** | Provider-neutral adapter and fake gateway, in parallel. Order wiring waits for B-35 and OD-18 |

## 9. Modules blocked by decisions

| Module | Blocking decisions |
|---|---|
| 4.4b Holds | OD-05, B-29 |
| 4.6 | OD-13, OD-18, OD-27, B-35. The Team A critical path (FR-API-31), and the most valuable decisions after OD-05 |
| 4.7 | Upstream 4.6; OD-02 for production email |
| 4.8 | OD-16, OD-17, OD-20, OD-26, B-22, B-24, B-25 |
| 4.9 | 4.8 plus OD-09, OD-10 |
| 4.10 | OD-07, B-18, B-29 |
| 4.11 | OD-06, OD-08, plus 4.12 and 4.10 |
| 4.12 | B-27, OD-05 |
| 4.13 | OD-15, OD-19 (B-30, B-31) |
| 4.14 | Everything, plus the NFR-PRIV-3 purge policy |

**Safest implementation sequence:**
1. CP-Z, the Phase 3 exit checks, and the TB-02 amendment, TB-03, TB-04 and DP-12 decisions.
2. 4.1.
3. 4.2a.
4. 4.3, then 4.2b.
5. 4.4a and 4.5 in parallel. Decide OD-05 before the 4.4 migration checkpoint.
6. 4.6.
7. 4.7.
8. 4.4b, then 4.12, 4.10 and 4.11.
9. 4.8, then 4.9.
10. 4.13. It can move up to just after 4.5.
11. 4.14.

**Before any slice that adds a rate-limited or brute-forceable endpoint** (4.6 team lookup, 4.12 redemption code): fix the limiter atomicity (audit **AUD-04**) and the client-address issue (**AUD-02**).

---

## 10. Security and architecture concerns

**Security-sensitive rulings.** The security auditor reviewed them independently:

| Ruling | Auditor's view |
|---|---|
| C-1 | Ratify. Side effect: grant-then-revoke works as an audited forced sign-out |
| C-2 | Ratify. A SideQuest Manager can grant PROCTOR to peers and Event Coordinators, and this is audited |
| C-3 | Strongly support. **You decide** whether suspension should revoke grants (I-2 / AUD-43) |
| C-9 | Support as an errata interpretation. It adds **Admin-to-Admin takeover by temporary password** (N-7); decide whether Admin targets need an extra control |
| C-10, C-12 / C-12a, C-17 | Ratify |
| C-11 | Keeping the allowlist is safe. Implement OD-41 separately |
| C-18 | Support. NFR-SEC-2's "carry role" is met by per-request reads |
| C-23 | Accept as dev-only risk with its conditions. The P3-E revisit is unrecorded |

**Architecture.** The design is sound: one gate, a single password writer, thin views, services owning their transactions, worker-minted credentials, and separate database roles. Concerns:
- **AUD-01 (HIGH):** personal data in immutable audit rows.
- **ARC-2:** the module dependencies in `docs/ARCHITECTURE.md` §4 are not what the code does. There is no runtime defect, but nothing enforces the boundaries as Phase 4 adds about 12 apps.
- **ARC-5:** authorization is written in four places (the capability table, leftover role classes, service scope checks and the portal mirror). A proposal: expose effective capabilities in `/me`.
- **Deployment readiness gaps:** AUD-02 (proxy address), AUD-03 (worker settings), body-size limit, health probe, `ALLOWED_HOSTS` validation, and no production server or Dockerfile.

## 11. Audit findings that affect acceptance

| Finding | Severity | Affects | Must be resolved before |
|---|---|---|---|
| AUD-01 | HIGH | CP-Z, ruling C-13 P-7, NFR-PRIV-3 | Any production write; decide at CP-Z. **P-7 decided and remediated 2026-12-09 (§15); backend tests not yet run at that point, since executed and passing (§17, §18)** |
| AUD-08 | MEDIUM | CP-Z traceability claims | CP-Z. **Remediated 2026-12-09 (§15)** |
| AUD-04 | MEDIUM | C-12, FR-RBAC-15 / NFR-SEC-9; Phase 4.6 / 4.12 brute-force endpoints | Phase 2 close (P1); before 4.6 / 4.12. **Remediated 2026-12-09 (§15); the AUD-33 backstop remains** |
| AUD-07 | MEDIUM | Evidence for C-5, C-7, Task 10 / 11 races | CP-Z evidence. **CI added 2026-12-09 (§15); never run** |
| AUD-05, AUD-06 | MEDIUM | Phase 3 acceptance | Phase 3 acceptance. **Remediated 2026-12-09 (§15); manual browser checks outstanding** |
| AUD-02, AUD-03 | MEDIUM | Deployment | Phase 7 / any deployment. **Remediated 2026-12-09 (§15); SR-5 and the `manage.py` default remain** |
| AUD-29 | LOW | FR-RBAC-14i (Tested) is semantically weakened | Phase 2 close (P1) |
| AUD-28, AUD-30, AUD-32 | LOW | Task 10 / 12 concurrency claims | Phase 2 close (P1) |
| M-1 to M-7 | Documentation | Ruling texts C-3, C-4, C-8, C-16, C-18, C-22, C-23 | Before ratification |
| Backend suites not re-run | Evidence gap | Every "Tested" claim | CP-Z (run on an isolated database) |

**Statuses resting on rulings you have not ratified:**
- NFR-SEC-2 (C-1, C-18)
- FR-AUD-4 (C-14, C-16)
- FR-RBAC-14d (C-9)
- FR-RBAC-8 (C-4, C-6)
- AT-ACC-46/47/50 (C-21)
- AT-RBAC-16's public list (C-17)
- FR-RBAC-2, 7, 14a, 14c, 14l (SD-70 to SD-87, C-15)
- The external-signup refusal audit (C-12a)

## 12. Decisions required from you

**A. CP-Z and the rulings (Phase 2):**
1. Ratify, amend or reject **C-1 to C-25 and C-12a** (§3.3 gives a recommendation for each). Correct the ruling texts M-1 to M-7.
2. Ratify **SD-70 to SD-87** (Task 10), with particular attention to SD-82 and SD-83.
3. **OD-38:** P-2, P-3 and the FR-TEAM-11 freeze. (**P-7 decided 2026-12-09**; its policy follow-ups D-1 to D-6 are in §15.3.)
4. **OD-37 together with OD-41,** and DP-12 for 4.1: one allowlist-policy decision.
5. **OD-42:** notify the old address after an email change.
6. **N-2:** Admin credential issue clears `FORCE_PASSWORD_RESET` (OD-30 consistency).
7. **N-3:** FR-RBAC-14g "fresh issuance" vs self-service reset after an expired temporary password.
8. **N-6:** should suspension revoke grants?
9. **N-7:** extra control for an Admin issuing a temporary password to another Admin?
10. **N-8:** a minimal account lookup for SideQuest Managers?
11. **N-9:** audit `participant` semantics, before production.
12. **Authorise:** running the backend suites on an isolated database; the dev-database checks; the commits.

**B. Product and data:**
13. **OD-14:** campus list, and "Other" with free text.
14. **N-4:** NMIMS email domain rule (SRS gap; errata candidate).
15. **N-5:** expiry of unverified accounts, and data retention (with NFR-PRIV-3).

**C. Deployment (before Phase 5 / 7):**
16. **OD-04** origins and layout, **OD-22** proxy and **N-1** (AUD-02), **OD-02** email provider, **OD-03** storage.

**D. Phase 4:**
17. **TB-02** scope amendment, **TB-03** (narrower), **TB-04**, **TB-36** (for 4.1).
18. **TB-05, 06, 07, 30, 61** and **B-07** (4.3); **TB-11** brought forward (4.2a).
19. **OD-05 + B-29** (ledger holds), **B-35 + OD-18** (orders), **OD-13 + OD-27** (registrations): the Team A critical path.
20. The remaining slice decisions in §4.2 (OD-06 to OD-10, OD-15 to OD-20, OD-26; B-22, B-24, B-25, B-27).
21. Whether Phase 4 runs on a new branch.

## 13. Recommended decision sequence

1. **P-7 (AUD-01)**, then **CP-Z conditions** (§5.3): ruling ratification (§3.4), and the SD-70 to SD-87 ratification.
2. **Authorise the evidence runs:** both backend suites on an isolated database; `migrate`, `check_db_privileges` and the manual walk on the dev database.
3. **Allowlist and session policy as one package:** OD-37, OD-41, DP-12, N-2, N-3, N-6, N-7, OD-42.
4. **Commit authorisation** (Tasks 4–14 and `admin-portal/`, D-GIT identity, reviewable commits); the branch decision for Phase 4.
5. **Phase 3 exit:** your live login and seven-role demo; real-device checks.
6. **Phase 4.1 approvals:** TB-02 amendment, TB-03, TB-04, TB-36, the DP list, OD-14 content.
7. **Ledger and Team A critical path:** OD-05 + B-29, B-35 + OD-18, OD-13 + OD-27.
8. **Deployment decisions before Phase 5 / 7:** OD-04, OD-22 / N-1, OD-02, OD-03.
9. The remaining Phase 4 slice decisions, in the §7 sequence.

## 14. Exact next steps

> **Update (2026-12-09):** step 2 (the P-7 decision and its remediation) is done. The current next steps are in **§15.4**.

1. **You:** read `docs/reviews/COMPREHENSIVE-CODEBASE-AUDIT.md` §1, §17 (AUD-01 to AUD-08) and §19, then this package §3.4 and §12.
2. **You decide OD-38 P-7.** Then authorise a remediation task: implement P-7, the P1 fixes in audit §20, and the AUD-08 traceability corrections. Each must be small and test-backed.
3. **You authorise running both backend suites** on an isolated, throwaway database, and the dev-database checks in §5.2 column E. This re-establishes the test evidence this audit could not verify.
4. **Sign CP-Z** with the §5.3 conditions recorded, then **authorise the commits** under the D-GIT identity.
5. **Do the Phase 3 exit checks** (live backend, seven roles, phone). The engineering fixes AUD-05 and AUD-06 come first.
6. **Approve the Phase 4.1 schema proposals and DP list.** 4.1 is then the first Phase 4 slice to implement.

**Resume note.** If this review is resumed, every finding is in the two reports. The audit's raw notes are in the session scratchpad (outside the repository) and are not needed to act on these reports.

---

## 15. Remediation round (2026-12-09): status for your decision

You authorised P-7 and AUD-02 to AUD-08. The full record is in `docs/reviews/COMPREHENSIVE-CODEBASE-AUDIT.md` §21: root causes, every regression test, each reviewer's findings, the exact files changed, and what was not run. **CP-Z is still not accepted**, and nothing has been committed.

### 15.1 What was done

| Finding | Severity | Fix | Regression tests | Independent review (final) |
|---|---|---|---|---|
| AUD-01 (P-7) | HIGH | Profile audit rows name the changed fields, never a value (SD-88) | `test_profile_audit_privacy.py` (2) and updated profile tests: **not executed** | ACCEPT |
| AUD-02 | MEDIUM | Trusted-proxy count; client address = Nth `X-Forwarded-For` entry from the right; required in production (SD-89) | `test_client_address.py` (44): **not executed** | ACCEPT |
| AUD-03 | MEDIUM | No settings default: web, worker and beat refuse to start without `DJANGO_SETTINGS_MODULE` | `test_celery_settings_guard.py` (5): **not executed** | ACCEPT |
| AUD-04 | MEDIUM | Every attempt reserved atomically before it runs; the lock re-checked after counting | `test_limiter_reservation.py` (34): **not executed** | ACCEPT (database backstop AUD-33 still open) |
| AUD-05 + AUD-22 | MEDIUM + LOW | The temporary-password dialog cannot be closed while busy or while the password is shown, including Chrome's forced close | `dismissal.test.tsx` (9): **passed** | ACCEPT WITH CONDITIONS: manual Chrome check |
| AUD-06 | MEDIUM | Keyboard focus kept when paging, in all five lists | `pagingFocus.test.tsx` (10): **passed** | ACCEPT WITH CONDITIONS: manual browser and screen-reader check |
| AUD-07 | MEDIUM | CI runs both backend suites (the race suite always) and the frontend checks | None: the workflow has **never run** (needs a push) | ACCEPT WITH CONDITIONS: one green run; pin action SHAs |
| AUD-08 | MEDIUM | FR-TEAM-3, FR-TEAM-18 and AT-RBAC-20 held at Partial | `test_srs_trace_held.py` (+3): **not executed**; `srs_trace check` **executed: OK** | ACCEPT |

**Evidence level:**
- **Frontend tests were executed:** 470 of 470 passed. The typecheck and the build succeeded.
- **Backend:** the new and changed tests are written and collected (1779 main, 59 race), but **none has been executed**, because you have not yet authorised a database.
- **Every "fixed" verdict above is from code reading**, not from a test run.

> **Update (2026-12-09):** the "not executed" entries above describe this round as it was reported. The backend tests have since been executed on isolated disposable services and passed: §17, re-confirmed by the final regression run in §18. AUD-05/22 and AUD-06 still need the manual browser checks, and AUD-07 still needs the first CI run.

### 15.2 P-7: your decision as implemented

- **No audit record of a profile change holds a personal value, old or new.** It names the changed fields, the account, the actor, the time, the event and the verification outcome. A confirmed email or SAP ID change also records the pending-change id.
- Passwords, OTPs and tokens are never recorded.
- No API response or serializer changed. Only the `metadata` of these rows in the Admin audit list and export changed shape; the portal shows metadata as plain text, so no portal change was needed.
- It is recorded as OD-38 P-7 / SD-88.
- **No retention or deletion rule was introduced.**

### 15.3 Decisions this round leaves for you

> **Superseded by §16.1 to §16.3** (2026-12-09), which turn these items into explicit proposed decisions.

**Privacy policy (from P-7; none decided):**
1. **D-1:** how long `PendingProfileChange.new_value` is kept. It holds requested emails and SAP IDs in clear text, for ever.
2. **D-2:** whether a purge clears `EmailLog.recipient` (FR-CNT-14 against NFR-PRIV-3).
3. **D-3:** ID-document retention, including the `previous_document` reference.
4. **D-4:** free-text `reason`: accept as is, or issue guidance.
5. **D-5:** the scope of the NFR-PRIV-3 export and purge, the "Personal data retention period" setting (SRS, Admin-defined, not built), and whether `source_address` is personal data.
6. **D-6:** what evidence lifts the FR-TEAM-18 hold (the dashboard is Team A's screen).

**Security, before any internet-facing deployment:**

7. **R-1 (SR-5):** with a proxy count of 0, production still trusts a client-sent `X-Forwarded-Proto`. Approve one of: refuse 0 in production, or trust the header only behind a proxy.
8. **R-3 (AUD-33):** move the OTP lockout's backstop into the database. The SRS data model says `attempt_count` drives the lock (SRS L3499), but today only Redis does. This is **a hard gate before Phase 4 adds guessable codes**. Until then, Redis must run with `noeviction`.
9. **R-7 (SR-10, with AUD-24):** should an Admin be able to act on their own account? Issuing a temporary password to yourself today loses the password and locks you out until the emailed reset.
10. **R-4, R-5, R-6:** the proxy count with OD-22; Team A's call path with OD-04; IPv6 /64 grouping; per-address limits for campus networks behind one address.

**Already on your list, now more urgent:** authorising the backend test run (§12 item 12).

### 15.4 Recommended next steps

> **Superseded by §16.4 and §16.5** (2026-12-09).

1. **Authorise running both backend suites** on an isolated, throwaway test database, never the development database. This is the first execution of the 1779 + 59 tests, including the 88 new remediation tests.
2. **Do a manual check in Chrome** (needs a running backend and your sign-in):
   - issue a temporary password and press Esc twice; the password must stay on screen;
   - page to the first and last page of a list with the keyboard; focus must land on "Page N of M".
3. **Decide D-1 to D-6 and R-1, R-3, R-7.**
4. **Then review CP-Z** with the §5.3 conditions, and authorise commits under the D-GIT identity. CI (AUD-07) runs for the first time only after a push.

Nothing further happens until you authorise it.

---

## 16. Owner review: proposed decisions, ratification queue, test environment and CP-Z conditions (2026-12-09)

**Status: nothing in this section is decided or implemented.**
- Every entry marked **PROPOSED** waits for your explicit ratification. No code, setting or schema has been changed for any of them.
- The test-environment report (16.4) was prepared from files only. No connection was made to PostgreSQL or Redis, and no test, migration, SQL or database check was run. The only live commands were read-only `docker ps` / `docker volume ls`, which list containers and touch neither service.
- **CP-Z is not accepted.**

### 16.1 Proposed decisions (awaiting your ratification)

Each entry gives:
- today's behaviour;
- the proposed decision;
- its consequences;
- what implementing it would take once ratified;
- the gate it must clear.

**Numbers left as `[your value]` are not proposed by us.** They are yours to set.

#### D-1. Retention of pending email and SAP ID changes. PROPOSED
- **Today:**
  - `PendingProfileChange.new_value` holds each requested email or SAP ID in clear text. The row is marked consumed (applied, superseded, retired or refused as taken) but never deleted.
  - Over time it accumulates earlier values, values never applied, and sometimes another person's address.
  - The audit rows reference it only by a plain id number (P-7).
- **Proposed decision:**
  - A pending change is kept only while it can still be confirmed, plus `[your value]` days after it is consumed.
  - After that, a scheduled job deletes the row.
  - The number of days is Admin-configurable.
- **Alternatives:**
  - (a) Delete the row when it is consumed. This is the simplest option and needs no setting.
  - (b) Keep it until the NFR-PRIV-3 purge.
  - **Why not (a) yet:** while OD-42 is open (no notice goes to the old address), this row is the only record of where an email change was sent.
- **Consequences:**
  - Personal values no longer accumulate indefinitely.
  - Audit metadata keeps a `pending_change_id` that may point at a deleted row. That is harmless, because the id carries no personal data.
  - Within the retention window, the row is still the forensic trail for OD-42.
- **If ratified, implementation would need:**
  - a new setting, plus a migration to `PlatformSettings` (CP approval);
  - a beat task;
  - tests.
  - The `accounts_ppc_new_value_not_empty` constraint means rows are deleted, never blanked.
- **SRS:** NFR-PRIV-3, FR-TEAM-50.
- **Gate:** before real participant data.

#### D-2. Email-log recipients in a personal-data purge. PROPOSED
- **Today:** `EmailLog.recipient` keeps every address an email was addressed to, including queued, cancelled and failed emails. There is no database constraint on the column.
- **Proposed decision:**
  - When a participant is purged, `recipient` on each of their email-log rows is replaced by a fixed placeholder (for example `redacted`).
  - The row itself stays, with its template, trigger, purpose, timestamps, delivery outcome and the link to the now-pseudonymised account.
  - Any of their emails still queued are cancelled before the redaction, so a purge never sends mail.
- **Alternative:** store a keyed hash of the address instead of a placeholder. It is not recommended: a hash of an email address is still pseudonymous personal data.
- **Consequences:**
  - FR-CNT-14 ("recorded with recipient … auditable") holds until the purge. After it, the log still proves that an email of each kind was sent, but no longer to which address.
  - NFR-PRIV-3 takes precedence. Record this as an accepted interpretation (errata candidate, OD-24).
- **If ratified:** part of the purge module (D-5). No schema change.
- **SRS:** FR-CNT-14, NFR-PRIV-3.
- **Gate:** the purge module.

#### D-3. ID-document retention. PROPOSED
- **Today:**
  - External applicants' ID documents are stored privately.
  - On reapplication the earlier document is kept (SD-53, provisional), and the `approval_requested` audit row names it in `previous_document`. That is a system-generated storage name, not personal data.
- **Proposed decision:**
  1. The current document is kept until the NFR-PRIV-3 purge.
  2. An earlier, superseded document is deleted once the newer submission has been decided (approved or rejected), plus `[your value]` days.
  3. A purge deletes every document file of the account.
  4. The audit reference stays and may point at a deleted file.
- **Consequences:**
  - The Admin can no longer download a superseded document after its deletion. The download route must answer 404 for a missing file; that is audit finding AUD-17 (P1, not yet fixed) and is a prerequisite.
  - It amends SD-53.
- **If ratified:** a cleanup job and tests; AUD-17 first.
- **SRS:** NFR-PRIV-1, NFR-PRIV-3, FR-TEAM-9/10/11, FR-SEC-1.
- **Gate:** before real external applicants.

#### D-4. Guidance for staff free-text reasons. PROPOSED
- **Today:** `reason` (on approvals, suspensions, forced resets, grants and configuration changes) is typed by staff, stored in the append-only audit log, and not filtered. Anything personal typed there is permanent (FR-AUD-3).
- **Proposed decision:**
  - Staff are told that a reason describes the action and its grounds, never the person.
  - A reason contains no name, phone number, email address, SAP ID, postal address, health or financial detail. People are referred to by their Unique User ID or the record's id.
  - This is shown as helper text under every reason field in the Admin Portal and stated in staff onboarding.
  - **No automated filter.** Pattern filters are unreliable, and a missed case would still be permanent.
- **Consequences:**
  - The residual risk is reduced, not removed, and you accept it explicitly.
  - Reasons stay useful to auditors.
- **If ratified:**
  - frontend helper text, which is a Phase 3 change;
  - a line in `docs/api/CONVENTIONS.md`.
  - No backend change.
- **SRS:** FR-AUD-2, FR-AUD-3, NFR-PRIV-3.
- **Gate:** before staff use the system with real data.

#### D-5. Full personal-data purge scope, including backups and exports. PROPOSED
- **SRS text (NFR-PRIV-3):** "export and then purge participant personal data after an Admin-configurable retention period, leaving ledger and audit records intact in pseudonymised form (Unique User ID retained, personal fields cleared)". The SRS lists "Personal data retention period: Admin-defined" (SRS L1057). Neither the setting, the export nor the purge exists yet, and TB-36 (the purge endpoint) is not approved.
- **Proposed scope:**

| Data | Proposed purge action |
|---|---|
| Account personal fields: name, email, mobile, SAP ID, institution, city, programme, year, campus, and gender once built | Cleared. Unique placeholders replace the email and SAP ID (the uniqueness constraints need them). The **Unique User ID is retained**. The account can no longer sign in |
| Password hash, sessions, OTPs, setup and reset tokens, temporary-password records | Deleted |
| Pending profile changes | Deleted (D-1) |
| Email log | Recipient redacted; the row kept (D-2) |
| ID documents, current and earlier | Files deleted (D-3) |
| Audit log | **Kept intact** (FR-AUD-3). Pseudonymous through the account link and the Unique User ID. Metadata already holds no personal value (P-7). Free-text reasons cannot be changed (D-4) |
| Audit `source_address` (IP addresses) | **Your choice:** (i) keep them as security data, because the audit log cannot be changed, with that justification documented; or (ii) from now on, record a truncated address (for example /24 for IPv4) so no full address is kept. Recommended: (i) for the festival period, revisited before production |
| Ledger records (Phase 4) | Kept, pseudonymised (NFR-PRIV-3) |
| **The pre-purge export** | It is personal data and leaves the system. Delivered only to the Admin who runs it. Stored in a location you approve. Deleted after `[your value]` days. The export itself is audited (who and when) |
| **Audit CSV exports already downloaded** | Outside the system's control. Covered by an Admin handling rule: approved devices only, deleted after use |
| **Backups** | Purged data stays in backups until they age out. Proposed: backup retention of `[your value]` days at most; restore only for disaster recovery; after any restore, re-run the purge from a **purge ledger** that lists purged Unique User IDs only (no personal data) |
| Application logs | Credentials are already redacted. Log retention of `[your value]` days at the provider |

- **Consequences:**
  - NFR-PRIV-3 becomes implementable with a defined scope.
  - The backup and export rules are operational duties for you, not code.
  - A purged participant cannot be restored.
- **If ratified:** a separate module with its own plan, schema approval (placeholders, a purged state, the purge ledger), endpoint (TB-36) and tests. It is not Phase 2 work.
- **SRS:** NFR-PRIV-1, NFR-PRIV-3, FR-AUD-3, FR-CNT-14.
- **Gate:** before the end-of-festival purge. The scope itself should be decided before real data.

#### D-6. Evidence that lifts the FR-TEAM-18 hold. PROPOSED
- **SRS:** "The Unique User ID **must** be stable for the life of the account, **must** be displayed on the participant's dashboard, and **must** be safe to share with a team leader who needs to invite them."
- **Today:** held at Partial (AUD-08). The only full-scope evidence proves the ID stays the same through an email change.
- **Proposed decision:** lift the hold when all three clauses have evidence.

| Clause | Evidence |
|---|---|
| (1) Stable | Backend tests showing the Unique User ID is unchanged through every profile change (email, SAP ID, the direct fields), approval and reinstatement. Most of these exist or are small to add |
| (2) Displayed | `GET /api/auth/me` returns it (FR-API-12, tested), **plus** Team A's evidence that the dashboard shows it: a test in their repository, or a manual check you record against a running system |
| (3) Safe to share | Arrives with Phase 4.6 team invitations: a test that inviting by Unique User ID reveals no personal data beyond what the SRS allows, together with AT-ACC-16 (non-sequential IDs, already tested) |

- **Consequence:** FR-TEAM-18 stays Partial until Phase 4.6 and Team A's evidence. The matrix stays honest.
- **Gate:** none for CP-Z. It is a recorded hold.

#### R-1. `X-Forwarded-Proto` trusted only through trusted proxy infrastructure. PROPOSED
- **Today:** `config/settings/prod.py` always sets `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")`. With `TF_TRUSTED_PROXY_COUNT=0` (no proxy), a client that reaches the app directly over plain HTTP can send `X-Forwarded-Proto: https`. The app then counts the request as secure, which defeats the NFR-SEC-5 rejection (`RejectInsecureRequestMiddleware` relies on `request.is_secure()`). This predates the remediation (SR-5).
- **Proposed decision:**
  - The app trusts a client-supplied `X-Forwarded-Proto` only when it runs behind explicitly trusted proxy infrastructure.
  - With `TF_TRUSTED_PROXY_COUNT=0`, the header is ignored and only the real connection decides.
  - With N ≥ 1, the header is trusted, and the deployment must guarantee two things:
    - (a) the trusted proxy **overwrites**, never appends to, `X-Forwarded-Proto`;
    - (b) the app is reachable **only** through that proxy, by a network rule. Otherwise a direct caller could forge both `X-Forwarded-Proto` and `X-Forwarded-For`, which affects AUD-02 too.
- **Consequences:**
  - Misconfiguration fails closed. An app behind a TLS proxy whose count is wrongly 0 refuses every request as plain HTTP: visible at once, never silently insecure.
  - Requirement (b) becomes a Phase 7 runbook item.
- **If ratified:**
  - `prod.py` sets the header only when the count is at least 1;
  - subprocess settings tests for 0 and for 1;
  - a request test proving that a spoofed header at count 0 is refused;
  - SD-89 (3) closed. About 10 lines of code.
- **SRS:** NFR-SEC-5, AT-SEC-01.
- **Gate:** before any internet-facing deployment.

#### R-7. Admins cannot issue a temporary password to their own account. PROPOSED
- **Today (SR-10, pre-existing):**
  1. An Admin may issue a temporary password to their own account.
  2. Issuing it ends all of that account's sessions, including the one in use.
  3. The page's next request gets a 401, the page unmounts, and the one-time password is lost.
  4. The old password no longer works, so the Admin is locked out until the emailed reset.
  - This happens every time.
- **Proposed decision:**
  - The server refuses a `TEMPORARY_PASSWORD` credential issue when the target is the acting Admin.
  - The portal does not offer the action on the Admin's own row.
  - An Admin who needs new credentials asks another authorised Admin, or uses the normal emailed password reset.
- **Consequences:**
  - The SR-10 loss path is removed.
  - **A sole Admin who forgets their password depends on email delivery.** If email is down there is no in-app recovery: `create_first_admin` refuses while an Admin exists (Phase 2 plan risk R14). An operator recovery command is not built and would need its own decision.
  - **Scope boundary:** the other self-targeted actions (a setup link to oneself, a forced reset of oneself, suspending oneself, changing one's own role) are AUD-24. We recommend deciding them together: refuse every self-targeted credential and state action on the server. The last-Admin guard already blocks suspending or demoting the last Admin.
  - This is separate from N-7, an Admin issuing a temporary password to another Admin.
- **If ratified:**
  - a check in the staff-credentials service;
  - a test;
  - the portal action hidden on the Admin's own row (Phase 3);
  - a `CONVENTIONS.md` note.
- **SRS:** FR-RBAC-14e, FR-RBAC-14h.
- **Gate:** before Phase 3 acceptance.

### 16.2 R-3: interim safeguard and the durable-lockout proposal (not implemented)

**Interim operational safeguard (documented; no code change).** Every Redis instance that serves the rate-limit and lockout store (`TF_CACHE_URL`) must run with `maxmemory-policy noeviction`.
- **Why:**
  - Every limiter and lock key has a lifetime, so any `volatile-*` policy evicts them under memory pressure. `volatile-ttl` evicts the soonest-to-expire first. An `allkeys-*` policy does the same.
  - An evicted lock silently lifts an NFR-SEC-9 cooling-off lock.
  - `noeviction` is Redis's own default. A managed provider may default to something else, so it must be checked for the provider chosen under OD-22.
  - The same instance carries the Celery broker (database 0), which should not lose messages either.
- **Consequence:**
  - At the memory limit Redis refuses writes. The limiters then fail closed with 503 (SD-40) and new Celery tasks cannot be queued.
  - Email is not lost: the `EmailLog` outbox and the beat retry sweep re-send later.
  - Memory must be monitored, with an alert well before the limit (Phase 7 runbook).
- **What it does not cover:** a Redis restart, failover or flush without persistence still loses every counter and lock. This safeguard is interim only.
- **Locally:** the Compose Redis sets no memory limit, so nothing is evicted locally.
- **Recorded:** here, and in `docs/ARCHITECTURE.md` §14 as an interim deployment condition.

**Durable OTP attempt counting and lockout: proposal for a separate authorisation (AUD-33).**
- **Problem:**
  - NFR-SEC-9 requires repeated failed verification to "lock further attempts for a cooling-off period".
  - The SRS data model says `EmailOtp.attempt_count` "Drives the cooling-off lock" (SRS L3499).
  - Today the lock lives only in Redis (`otp-fail:*` and `otp-lock:*`). `attempt_count` is incremented but never read.
  - A resend deletes the live OTP row, so its count is lost anyway (`credentials.issue_otp`).
- **Options:**

| Option | What | For | Against |
|---|---|---|---|
| P1. Per-code cap | Refuse verification once the live row's `attempt_count` reaches the maximum, under the row lock `verify_otp` already takes | No migration; a few lines | A resend starts a new row at 0, so after a cache loss an attacker gets the maximum number of guesses per code requested. No time-based cooling-off, so it does not meet NFR-SEC-9 |
| **P2. Durable lock on the OTP row (recommended)** | Add a nullable `last_failed_at` to `EmailOtp` (one additive migration). On a resend, carry `attempt_count` and `last_failed_at` from the superseded row when it is still inside the cooling-off period. **Locked** = `attempt_count` ≥ the maximum and `last_failed_at` inside the cooling-off period, checked and updated under the existing row lock | Matches the SRS data model literally; concurrency-safe in the database without Redis; uses the existing Admin settings (`otp_max_failed_verifications`, `otp_cooldown_minutes`); Redis stays as the fast path and the AUD-04 reservation | One migration (CP approval with SQL); a small amount of new logic |
| P3. Separate lock table | `OtpLockState(account or hashed identifier, purpose, failures, window_start, locked_until)` | Could also cover unknown identifiers | A new table; database writes on unauthenticated requests for any identifier (a write-amplification surface); the most code |

- **Residual under P2:** identifiers that name no account (SD-62) stay locked in Redis only. After a cache loss they are unlocked while real accounts stay locked. That signals whether an account exists, but only to someone who can observe the cache loss. Accept it, or extend later with P3.
- **Work for P2, once authorised:**
  - the migration (additive, reversible);
  - carry-over in `issue_otp`;
  - the lock check and failure update in `verify_otp`;
  - tests:
    - the lock survives `cache.clear()`;
    - the count carries over across a resend;
    - the lock lifts after the cooling-off period;
    - a two-connection race in `tests_committed`;
  - markers for NFR-SEC-9, FR-TEAM-5 and FR-TEAM-15k.
- **Gate:** a **hard gate before Phase 4 adds guessable codes** (4.6 team lookup, 4.12 redemption code). Until then, the interim `noeviction` safeguard applies.

### 16.3 Decisions awaiting your ratification (complete queue)

**Already decided by you:**
- **P-7:** field names only (SD-88).
- **The authorisation for AUD-02 to AUD-08:** carried out in §15.

**A. CP-Z (Phase 2):**
1. Committee rulings **C-1 to C-25 and C-12a** (recommendations in §3.3), with the text corrections **M-1 to M-7**.
2. **SD-70 to SD-87** (Task 10 and the overnight milestones), and **SD-89** (the remediation's implementation decisions: proxy count required in production; no default settings module).
3. **OD-38:** P-2, P-3 and the FR-TEAM-11 freeze. FR-TEAM-50 stays Partial until then.
4. **OD-37 + OD-41 + DP-12**, as one allowlist-policy decision; **OD-42** (notice to the old address).
5. **N-2, N-3, N-6, N-7, N-8, N-9** (§4.3).

**B. Proposed in this section:**

6. **D-1 to D-6** (16.1).
7. **R-1** (16.1).
8. **R-3:** acknowledge the interim `noeviction` safeguard, and choose P1, P2 or P3 for the durable lockout (16.2).
9. **R-7** (16.1), together with **AUD-24** for the other self-targeted actions.

**C. Product and data:**

10. **OD-14** (campus list).
11. **N-4** (NMIMS email domain).
12. **N-5** (expiry of unverified accounts). Its retention half is now covered by D-1 to D-5.

**D. Deployment, before Phase 5 / 7:**

13. **OD-04** (origins; includes the Team A relay note).
14. **OD-22 / N-1** (hosting shape and the measured proxy count, R-4).
15. **OD-02** (email provider) and **OD-03** (storage).
16. **R-5** (IPv6 /64 grouping) and **R-6** (per-address limits for campus networks behind one address).
17. **SR-8** (Grants dialog busy guard; `beforeunload` while a password is shown) and **SR-11** (a hung request keeps the dialog open; bounded by AUD-27).

**E. Phase 4:** unchanged from §12 D (items 17 to 21).

**F. Authorisations (not decisions):**
- the isolated test run (16.4);
- the development-database checks;
- the manual browser checks;
- commits under the D-GIT identity.

### 16.4 Test environment verification report

**Method:**
- **Files read:**
  - `backend/config/settings/{base,test}.py`, `backend/pyproject.toml` (pytest), `backend/config/env.py`;
  - `backend/tests/conftest.py`, `backend/tests_committed/conftest.py`, and every test file that opens its own connection or uses Redis;
  - `docker-compose.yml`, `docker/postgres/init/01-roles.sql`;
  - the installed Django 5.2 and pytest-django sources for test-database creation;
  - `.env`: only the non-secret keys were read; passwords were never printed.
- **Live commands:** only read-only `docker ps` and `docker volume ls`.
- **Not done:** **no database or Redis connection**, and no test, migration, SQL or check.

**Findings, as configured today (Option A):**

| Item | Finding | Source |
|---|---|---|
| PostgreSQL host and port | `127.0.0.1:55432`: container `techfiesta-db-1`, image `postgres:17`, port bound to loopback only, data in volume `techfiesta_pgdata` | `.env` (`TF_DB_HOST`, `TF_DB_PORT`); `docker-compose.yml`; `docker ps` |
| Development database | `techfiesta` | `.env` (`TF_DB_NAME`) |
| Main-suite test database | `test_techfiesta`. Django names it `test_` + `NAME`, and creating it switches the connection's `NAME` to it | `config/settings/test.py`; Django 5.2 docs |
| Race-suite test database | `test_techfiesta_race`, from `TF_TEST_DB_SUFFIX=race` (validated: letters, digits, `_`) | `config/settings/test.py` |
| Database user for tests | `techfiesta_owner`. Test settings force the owner role, so `TF_DB_ROLE` is ignored | `test.py` (`database_settings("owner")`) |
| That user's permissions | `LOGIN CREATEDB`, not a superuser. **Owns the development database `techfiesta` and every table in it.** Member of `techfiesta_app` (for `SET ROLE` in privilege tests). Connects to the built-in `postgres` database to create and drop test databases | `docker/postgres/init/01-roles.sql`; Django docs |
| Dedicated or shared | The **instance** is dedicated to this project: CampusLoop has its own separate PostgreSQL on `:54322`, untouched. But the instance is **shared between the development database and the test databases**, with the same owner role | `docker ps`; `docker-compose.yml` |
| Isolation from development | By **database name only**: separate `test_*` databases on the same server, plus code guards (below). Not by instance, role or credentials | code |
| Isolation from production | Complete. No production system exists yet (OD-22). No production host or credential is in `.env` or the repository | `.env` key list; repository |
| Creation | On the first test that uses the database, pytest-django connects as `techfiesta_owner` to `postgres`, runs `CREATE DATABASE test_techfiesta`, and applies **all migrations** to it. That includes the audit triggers and the runtime-role grants, which are database-scoped: a search found no `CREATE ROLE`, `ALTER ROLE` or other cluster-wide statement. Tests then run in per-test transactions | pytest-django and Django sources; code search |
| An existing test database | pytest-django runs **non-interactively**: an existing `test_techfiesta` (an aborted earlier run, or a parallel run) is **dropped and recreated without asking** | `pytest_django/fixtures.py` (`interactive=False`); `test.py` comment |
| Cleanup | At session end the test database is dropped (`--reuse-db` is not used). Concurrency tests commit probe rows through their own connections and delete them. The race suite commits rows, including append-only audit rows, only into its own throwaway database, which is then dropped. Uploads go to the OS temp directory | `tests_committed/conftest.py`; test files |
| Race-suite guards | Refuses `--reuse-db`. Refuses a session that also collects `tests/`. Before any raw write, asserts `current_database()` starts with `test_` and differs from `TF_DB_NAME` | `tests_committed/conftest.py` |
| Redis | `127.0.0.1:56379`: container `techfiesta-redis-1`, `redis:7`. Database 0 = Celery broker; database 1 = rate-limit cache (`TF_CACHE_URL` is **not** set in `.env`) | `.env`; `docker-compose.yml`; `docker ps` |
| Is Redis test-only? | **No.** The main suite uses the **development Redis** in two places: (a) `/api/health` (`tests/core/test_health.py`, and the gate walk) PINGs the broker on database 0, read-only; (b) `tests/accounts/test_throttles.py::test_integration_with_the_local_redis_counts_atomically_and_expires_its_keys` writes about 200 increments to database 1 under a unique `tf-test-<uuid>` prefix and deletes its key. Everything else uses an in-process memory cache (test settings) and Celery eager mode (no broker publish). The race suite uses no Redis | code |
| Also running | `techfiesta-worker-1`, the development Celery worker, attached to the development database and broker. Tests publish no tasks (eager mode), so it is unaffected and need not be stopped | `docker ps`; `test.py` |
| Credentials in the test process | With `uv run --env-file ../.env`, the test process receives the **development** owner password. The settings read only the process environment; `.env` is loaded only by `--env-file` | `config/env.py` |

**Risks that test setup could reach or change a non-test database or Redis (Option A):**

| # | Risk | Likelihood | Effect | Present mitigation |
|---|---|---|---|---|
| E-1 | Tests run as `techfiesta_owner`, which **owns the development database**. Any test connection aimed at `techfiesta` could change development data, and audit rows written there could never be removed | Low | High | Every connection takes its parameters from Django's active connection (renamed to `test_*`). Raw connections exist only in database-marked tests |
| E-2 | Five main-suite files open their own autocommit connections and **commit** rows **without an explicit `current_database()` guard**: `test_identity_concurrency.py`, `test_session_lifecycle.py` (with `session_probe_urls.py`), `test_password_change_concurrency.py`, `test_password_change_and_staff_credentials.py`. Only `test_stale_credential_emails.py` and the race suite assert the name | Low | High | All are database-marked, so `NAME` is the test database. Proposed hardening (not implemented): one shared guard |
| E-3 | If the `postgres` maintenance database were unreachable, Django falls back to **the first configured database**, here the development database `techfiesta`, for the `CREATE` / `DROP DATABASE test_*` statements | Very low | No change to development data (only `test_*` databases are created or dropped), but the session opens on it | Django emits a warning |
| E-4 | An existing `test_techfiesta` is dropped without asking, which could destroy a parallel run | Low | Another run lost; no development data | `TF_TEST_DB_SUFFIX` for parallel runs |
| E-5 | The main suite **writes to the development Redis** (database 1, unique keys, deleted after) and PINGs the broker (database 0) | Certain | Negligible: no shared keys, no flush; database 1 is otherwise unused locally | Unique prefix; delete in `finally` |
| E-6 | The test process holds the development owner password, which would turn any E-1 bug into a real change | Certain under Option A | Enables E-1 | Removed by Option B |

**Recommended for the first authorised run: Option B, dedicated and ephemeral test-only services.** This is the same isolation CI uses.
- **Containers:**
  - `techfiesta-test-db`: PostgreSQL 17 on `127.0.0.1:55433`, data on tmpfs, so nothing persists;
  - `techfiesta-test-redis`: Redis 7 on `127.0.0.1:56380`, persistence off.
  - Both are created with `--rm`.
- **Roles:** created by the same `01-roles.sql`, with **test-only passwords that differ from `.env`**. Even a connection misdirected to the development port `:55432` would then fail authentication.
- **No `.env`:** the test process starts from an empty environment (`env -i`), without `--env-file`. No development variable or credential can reach it.
- **What this removes:** E-1, E-3, E-5 and E-6, since there is no development database or Redis on these ports and no development credential in the process. E-2 becomes harmless. E-4 is confined to the throwaway server.
- **Cleanup:** `docker stop` the two test containers. `--rm` removes them and tmpfs discards the data. The development containers, the `techfiesta_pgdata` volume and the CampusLoop containers are never touched. No `down -v` and no prune.
- **Preconditions:** ports 55433 and 56380 free; images `postgres:17` and `redis:7`, already present locally.

**Proposed commands (to run only after your authorisation). Nothing below has been run.**

PowerShell, from the repository root, to start the test-only services:

```powershell
docker run -d --rm --name techfiesta-test-db -p 127.0.0.1:55433:5432 --tmpfs /var/lib/postgresql/data `
  -e POSTGRES_PASSWORD=test-only-superuser -e TF_DB_NAME=techfiesta `
  -e TF_DB_OWNER_USER=techfiesta_owner -e TF_DB_OWNER_PASSWORD=test-only-owner `
  -e TF_DB_APP_USER=techfiesta_app -e TF_DB_APP_PASSWORD=test-only-app `
  -v "E:\Hackathon 2026\TechFest\techfiesta-backend\docker\postgres\init:/docker-entrypoint-initdb.d:ro" postgres:17
docker run -d --rm --name techfiesta-test-redis -p 127.0.0.1:56380:6379 redis:7 redis-server --save "" --appendonly no
docker exec techfiesta-test-db pg_isready -U postgres -d postgres   # repeat until "accepting connections"
```

Git Bash, from `backend/`, to run both suites with an empty environment and test-only values:

```bash
T=(env -i "PATH=$PATH" "SYSTEMROOT=$SYSTEMROOT" "TEMP=$TEMP" "TMP=$TMP" "USERPROFILE=$USERPROFILE" \
   "LOCALAPPDATA=$LOCALAPPDATA" "APPDATA=$APPDATA" "HOME=$HOME" \
   "DJANGO_SECRET_KEY=test-only-django-secret-key-0123456789abcdef" "DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost" \
   "TF_DB_HOST=127.0.0.1" "TF_DB_PORT=55433" "TF_DB_NAME=techfiesta" \
   "TF_DB_OWNER_USER=techfiesta_owner" "TF_DB_OWNER_PASSWORD=test-only-owner" \
   "TF_DB_APP_USER=techfiesta_app" "TF_DB_APP_PASSWORD=test-only-app" \
   "TF_REDIS_URL=redis://127.0.0.1:56380/0")
"${T[@]}" uv run pytest -q -p no:cacheprovider                                         # main suite -> test_techfiesta
"${T[@]}" TF_TEST_DB_SUFFIX=race uv run pytest -q -p no:cacheprovider tests_committed  # race suite -> test_techfiesta_race
```

Cleanup, which touches only the two test containers:

```powershell
docker stop techfiesta-test-db techfiesta-test-redis
```

**Option A (the configuration used for the historical 1691 + 59 runs), if you prefer it.** From `backend/`, PowerShell:

```powershell
uv run --env-file ../.env pytest -q -p no:cacheprovider
$env:TF_TEST_DB_SUFFIX='race'; uv run --env-file ../.env pytest -q -p no:cacheprovider tests_committed; Remove-Item Env:TF_TEST_DB_SUFFIX
```

Option A accepts risks E-1 to E-6 as described.

**Either way:**
- the main suite and the race suite run as **separate processes** (both conftests refuse mixing);
- the results are reported exactly as printed;
- a failure is reported, not retried until green;
- nothing is committed.

### 16.5 Exact remaining CP-Z conditions

> **Superseded by §17.8** (2026-12-09, after the Option B run). §16.1 to §16.3 also stand as amended by your decisions in §17.7.

| # | Condition (from §5.3, updated) | Status 2026-12-09 | Closed by | Needs |
|---|---|---|---|---|
| Z-1 | P-7 decided; AUD-01 remediated | **Done** (SD-88; §15) | Its tests passing in Z-3 | — |
| Z-2 | AUD-08 statuses corrected | **Done**: `srs_trace check` executed, OK; 82 / 44 / 526 | — | — |
| Z-3 | Both backend suites green on an isolated test database | **Not run** | Main 1779 and race 59 pass, including the 88 new remediation tests | **Your authorisation** of 16.4 (Option B recommended) |
| Z-4 | Development-database checks (§5.2 column E): `migrate` as owner (no pending migration expected); `check_db_privileges`; the manual runtime walk (signup → OTP → login → me → logout; reset; first Admin → setup; forced reset → old cookie refused) | **Not run** | Clean results | **Your authorisation** to access the development database; you for the walk |
| Z-5 | Rulings C-1 to C-25 and C-12a ratified or amended (M-1 to M-7 corrected); SD-70 to SD-87 ratified; SD-89 confirmed | **Pending** | Your ruling | You |
| Z-6 | OD-38 P-2, P-3 and the FR-TEAM-11 freeze decided, or explicitly carried with FR-TEAM-50 held Partial | **Pending** | Your ruling | You |
| Z-7 | Remaining P1 fixes scheduled as the first post-CP-Z task: AUD-17, AUD-20, AUD-21, AUD-28, AUD-29, AUD-30, AUD-32, AUD-42, AUD-46, AUD-47. AUD-04 and AUD-07 are done | **Not scheduled** | Your scheduling | You |
| Z-8 | Later-phase gates recorded and acknowledged: R-3 / AUD-33 before Phase 4 guessable codes; R-1 before any internet-facing deployment; D-1 to D-5 before real participant data; the D-6 hold | **Recorded** (16.1, 16.2) | Your acknowledgement | You |

**Not CP-Z conditions (Phase 3 acceptance):** the manual Chrome and screen-reader checks for AUD-05/22 and AUD-06, and R-7.

**After CP-Z:** commit authorisation under the D-GIT identity; then CI's first run, which supplies the AUD-07 evidence.

**CP-Z is not accepted.** We stop here and wait for your next authorisation. No database or Redis connection, test run, code change, commit or Phase 4 work happens before it.

---

## 17. Option B test execution and owner decisions (2026-12-09)

### 17.1 What you authorised, and what was done

| Authorised | Done |
|---|---|
| Option B only: two new disposable containers, PostgreSQL on `127.0.0.1:55433` and Redis on `127.0.0.1:56380`, test-only credentials, disposable storage | Done. Option A was not used |
| Mandatory preflight; stop on any failure | Every check passed (17.2) |
| The complete main suite, the complete concurrency suite, Ruff and relevant static checks, with exact commands, exit codes, counts, failures and skips | Done (17.3, 17.4) |
| Cleanup of only the two test containers and their disposable storage; development services verified untouched; no global prune | Done (17.5) |
| Record D-1 to D-6, R-1, R-7 and R-3 | Recorded as SD-90 to SD-98 in `docs/OPEN_DECISIONS.md` (17.7) |

**Not done** (outside the authorisation): no development database or Redis access, and no development-database checks (Z-4). No change to application or test code, the SRS or `.env`. No P2 implementation, no Phase 4 work, and no Git operation.

### 17.2 Preflight (all checks passed before any test ran)

| Check you required | Result | Evidence |
|---|---|---|
| Container names and IDs | `techfiesta-test-db`, `af591f0cc59c6c011dac8325876300d07fa395e4163565fdfaa73d544ef7cc11` (image `postgres:17` = PostgreSQL 17.12). `techfiesta-test-redis`, `f5addea2f1aaecfdaf74dc1879868664f46ecbafbccaccf243b07125d5d630bd` (image `redis:7`). Both started with `--rm` and labelled `techfiesta.purpose=option-b-test` | `docker inspect` |
| Port mappings | `5432/tcp → 127.0.0.1:55433` and `6379/tcp → 127.0.0.1:56380`, loopback only. Both ports were free before the start | `docker inspect`; `netstat` before the start |
| Database name and test-only user | Server database `techfiesta`, owned by `techfiesta_owner`; tests create `test_techfiesta` (main) and `test_techfiesta_race` (race). `techfiesta_owner`: LOGIN, CREATEDB, **not superuser**, no CREATEROLE, member of `techfiesta_app`. `techfiesta_app`: LOGIN only. Both were created inside the disposable server by the unchanged `docker/postgres/init/01-roles.sql`, piped through `docker exec` | `pg_roles`, `pg_auth_members`, `pg_database` on the **disposable** server only |
| Test-only credentials are not from `.env` | Every password and the secret key were generated fresh with `openssl rand` into a scratch file outside the repository, which was deleted after the run. A comparison that never printed values found **0 secret values shared with `.env`**. Shared values are non-secret and deliberate, mirroring CI: host `127.0.0.1`, database name, role names, allowed hosts | Scratch comparison script |
| Django's effective database configuration | `HOST 127.0.0.1`, `PORT 55433`, `NAME techfiesta`, `USER techfiesta_owner`; one alias, `default`. Read from `settings.DATABASES` **without opening a connection** (confirmed: `connection is None`) | Probe under the test settings |
| Redis configuration | Broker `redis://127.0.0.1:56380/0`; `TF_CACHE_URL` `redis://127.0.0.1:56380/1`. In the container: `save ""`, `appendonly no`, `maxmemory-policy noeviction`, databases 0 and 1 empty | Probe; `redis-cli` inside the container |
| Empty environment | Every process started with `env -i`. Only these reached it: Windows/uv plumbing (`PATH`, `SYSTEMROOT`, `TEMP`, `TMP`, `USERPROFILE`, `LOCALAPPDATA`, `APPDATA`, `HOME`) and the test-only `TF_*` / `DJANGO_*` values; `--env-file` was never passed. Added by the tools themselves: `WINDIR` and `MSYSTEM` (Git Bash launcher) and `UV`, `UV_RUN_RECURSION_DEPTH`, `VIRTUAL_ENV` (uv). None of these carries a credential or an endpoint. The container superuser password was **not** passed to the test process | Probe listed every variable name |
| No fallback to development PostgreSQL or Redis | No development port (`55432`, `56379`) appears in the environment or the resolved settings. **One hard-coded development default exists:** `backend/tests/conftest.py:24` runs `os.environ.setdefault("TF_CACHE_URL", "redis://127.0.0.1:56379/1")`. Its comment says the value is only read by in-process imports of the production settings and is never connected to; Option B set `TF_CACHE_URL` explicitly, so the default could not apply (observation O-1). Django's create/drop fallback (E-3) can only reach the same disposable server, the only one configured. The development role passwords differ, so a misdirected connection would fail authentication | Code search; probe |
| Test database creation and cleanup confined to the disposable container | The only configured server is `127.0.0.1:55433`. After each suite, the disposable server's database list was back to `postgres`, `techfiesta`, `template0` and `template1`: `test_techfiesta` and `test_techfiesta_race` had been dropped | `pg_database` on the disposable server after each run |
| No persistent project data mounted | Both containers: `Mounts = []`, no binds, no volumes. Storage was tmpfs only: `/var/lib/postgresql/data` and Redis `/data`. **Deviation from the §16.4 draft command, which bind-mounted the init directory:** the role script was piped in instead, so nothing from the project was mounted | `docker inspect` |

### 17.3 Exact commands

All commands ran in Git Bash from `backend/`. `run_isolated.sh` wraps `env -i` with the allowlist above.
- **Containers:**
  - `docker run -d --rm --name techfiesta-test-db --label techfiesta.purpose=option-b-test -p 127.0.0.1:55433:5432 --tmpfs /var/lib/postgresql/data -e POSTGRES_PASSWORD=<test-only> postgres:17`
  - `docker run -d --rm --name techfiesta-test-redis --label techfiesta.purpose=option-b-test -p 127.0.0.1:56380:6379 --tmpfs /data redis:7 redis-server --save "" --appendonly no`
- **Roles:** `docker exec -i -e TF_DB_NAME -e TF_DB_OWNER_USER -e TF_DB_OWNER_PASSWORD -e TF_DB_APP_USER -e TF_DB_APP_PASSWORD techfiesta-test-db psql -v ON_ERROR_STOP=1 -U postgres -d postgres -f - < ../docker/postgres/init/01-roles.sql`. Output: `CREATE ROLE`, `CREATE ROLE`, `GRANT ROLE`, `CREATE DATABASE`; exit 0.
- **Main suite:** `run_isolated.sh uv run --frozen pytest -q -p no:cacheprovider --junitxml=<scratch>/main-junit.xml`
- **Race suite:** `run_isolated.sh TF_TEST_DB_SUFFIX=race uv run --frozen pytest -q -p no:cacheprovider tests_committed --junitxml=<scratch>/race-junit.xml`
- **Static checks:** `run_isolated.sh uv run --frozen` with `ruff check .`, `ruff format --check .`, `python manage.py check` (test settings), `python manage.py check --deploy --settings=config.settings.prod` (with test-only values for the production-required variables) and `python ../scripts/srs_trace.py check`; then `sha256sum` of the SRS.
- **Cleanup:** `docker stop techfiesta-test-db techfiesta-test-redis`.

`--frozen` only stops uv from rewriting `uv.lock`. `pytest.ini` options in `pyproject.toml` apply as usual (`--ds=config.settings.test --strict-markers -ra`).

### 17.4 Results, exactly as printed

| Suite or check | Exit code | Result | Time |
|---|---|---|---|
| **Main suite** (`tests/`) | **0** | **1779 passed**, 0 failed, 0 skipped, 0 errors. JUnit: `tests="1779" failures="0" errors="0" skipped="0"` | 206.23 s (14:40:55–14:44:23 IST) |
| **Race suite** (`tests_committed/`, own database `test_techfiesta_race`) | **0** | **59 passed**, 0 failed, 0 skipped, 0 errors. JUnit: `tests="59" failures="0" errors="0" skipped="0"` | 15.72 s (14:44:46–14:45:04 IST) |
| `ruff check .` | 0 | All checks passed | — |
| `ruff format --check .` | 0 | 189 files already formatted | — |
| `manage.py check` (test settings) | 0 | No issues (0 silenced) | — |
| `manage.py check --deploy` (production settings) | 0 | One warning only: `security.W021` (HSTS preload), expected until OD-04 | — |
| `srs_trace.py check` | 0 | `check: OK`: 652 requirements, 385 ATs, 0 unmapped, 0 duplicates, 0 undefined | — |
| SRS sha256 | — | `4647b82694aec0b9712951711b60cbb397491d37de37a331dd07a7d7d8d6520e`, **unchanged** | — |

**No failure, skip, retry or rerun.** Each suite ran once.

**The remediation tests were executed** (from the JUnit report):

| File | Tests |
|---|---|
| `tests/accounts/test_limiter_reservation.py` (AUD-04) | 34 |
| `tests/core/test_client_address.py` (AUD-02) | 44 |
| `tests/core/test_celery_settings_guard.py` (AUD-03) | 5 |
| `tests/accounts/test_profile_audit_privacy.py` (P-7) | 2 |
| `tests/traceability/test_srs_trace_held.py` (AUD-08) | 6 (3 new) |
| **New in the remediation round** | **88** |

The changed test files also passed: `test_profile.py` (36) and `test_profile_reverification.py` (62).

**Redis was used, and it was the disposable one.** The tests that use Redis are the throttle integration test (cache database 1) and the `/api/health` tests (broker database 0). The disposable Redis recorded 34 connections and 715 commands, and held 0 keys afterwards, so the test cleaned up after itself.

**Meaning for earlier verdicts.** The audit report §21 and §15 here said "every backend verdict depends on the first execution of the backend suites". That condition is now met for AUD-01, AUD-02, AUD-03, AUD-04 and AUD-08.
- AUD-05/22 and AUD-06 still need the manual browser checks. They are frontend items; vitest passed 470/470 earlier.
- AUD-07 still needs the first CI run, which needs a push.

**Not covered by this run:**
- the development-database checks and the manual runtime walk (Z-4);
- a real-Redis test of `reserve` / `refund` / `touch` and a service-level race test (TQ-3; these tests do not exist yet, so the run could not cover them);
- the frontend suite (not re-run; unchanged since 470/470).

### 17.5 Cleanup and the development services

| Check | Before | After |
|---|---|---|
| Option B containers | Created by this run | Stopped; `--rm` removed both. Nothing with the label or name remains |
| Their storage | tmpfs only; no volume created | Discarded with the containers |
| Docker volumes | 6 | 6, **identical** list (`techfiesta_pgdata` included) |
| All other containers | 15 | 15, **identical** names, IDs and images (CampusLoop included) |
| `techfiesta-db-1` | ID `3083834f99cf…`, running, started `2026-12-09T05:16:20.664Z`, 0 restarts | **Identical** |
| `techfiesta-redis-1` | ID `38044f16cb00…`, running, started `2026-12-09T05:16:20.890Z`, 0 restarts | **Identical** |
| `techfiesta-worker-1` | ID `5409b64b53f0…`, running, 0 restarts | **Identical** |
| Listeners on `55433` / `56380` | None | None |
| Host loopback sockets to the development ports `55432` / `56379` | — | **0** (Windows keeps closed sockets for about 2 minutes, so this covers the end of the run) |
| `.env` | mtime 2026-12-06 14:08 | Unchanged; read only for the values-never-printed comparison |
| Test-only credential file | Scratch, outside the repository | Deleted |

No connection was ever made to the development PostgreSQL or Redis. Their state was read only through `docker inspect`. No prune, `down -v` or other global Docker command was run.

### 17.6 Observations (no failures; for your information)

| # | Observation | Effect | Proposal (not done) |
|---|---|---|---|
| O-1 | `backend/tests/conftest.py:24` defaults `TF_CACHE_URL` to the **development** Redis URL (`127.0.0.1:56379/1`). Its comment says the value is only read by in-process imports of the production settings, and never connected to | None in this run: Option B set the variable. Under Option A the default applies, but per the comment it is not connected to | **Done (2026-12-09, owner-authorised):** the default is now the deliberately unreachable `redis://tf-test-cache-unset.invalid:1/1` (`.invalid` never resolves, RFC 6761; port 1). An explicit value is still kept. SD-49 amended. Not yet run on a database-backed suite. **Update:** since covered by the final regression run, including the database-backed throttle tests with the variable unset (§18) |
| O-2 | Git Bash's `env -i` still passes `WINDIR` and `MSYSTEM`, and `uv` adds three of its own variables | None: no credential or endpoint | None. Documented here |
| O-3 | The test database server used the same database and role names as development and CI, with different, test-only passwords | Isolation comes from the separate server, port and credentials | None |
| O-4 | E-2 (five main-suite files that commit through raw connections without a database-name guard) is unchanged | Harmless under Option B: the only server is disposable | The shared guard proposed in §16.4 E-2; needs authorisation |
| O-5 | This is the **first** execution since the remediation. The earlier recorded runs were 1691 main + 59 race, under Option A | 1779 = 1691 + 88 new tests | None |

### 17.7 Your decisions, as recorded (2026-12-09)

All are recorded in `docs/OPEN_DECISIONS.md` §D, and `docs/ARCHITECTURE.md` §14 notes SD-98. **No code, setting, schema, test or SRS change was made for any of them.**

| Item | Your decision | Recorded as | Differences from the §16.1 proposal, and open sub-items | Status |
|---|---|---|---|---|
| D-1 | Pending profile changes deleted after verification, cancellation or expiry; 30 days at most | SD-90 | The proposal left the number to you. **To confirm:** the 30 days count from the resolving event, and whether the period is Admin-configurable (a fixed ceiling needs no setting migration). "Expired" is derived from the linked OTP, since the row has no expiry column | Decided; not implemented |
| D-2 | Email-log recipients redacted when the associated personal data is purged | SD-91 | Same as the proposal. Cancelling queued email before redaction is a proposal detail, not separately decided | Decided; not implemented (purge module) |
| D-3 | ID documents deleted within 90 days after verification closes, subject to documented institutional requirements | SD-92 | **Differs from the proposal**, which kept the current document until the purge. **To confirm:** "verification closes" means the approve or reject decision, and a reapplication reopens it. **Needed from you:** any institutional retention requirement, and where it is documented. A reapplication after deletion must then carry a new document. AUD-17 (404 for a missing file) becomes a prerequisite | Decided; not implemented |
| D-4 | Reasons concise and factual; no credentials or unnecessary sensitive personal information | SD-93 | The rule is yours. The mechanism stays guidance only, as proposed (helper text, onboarding, a `CONVENTIONS.md` line); no filter has been decided | Decided; not implemented |
| D-5 | Purge covers primary records, pending changes, audit-related personal data, email logs, ID documents, exports, application logs and derived copies; backup expiry must be defined | SD-94 | **Needs your input on two points:** (1) the backup expiry period. (2) **Audit-related personal data vs the append-only audit log:** no role can change an audit row (FR-AUD-3, REVOKE plus the TB-49 trigger), and NFR-PRIV-3 keeps audit records "intact in pseudonymised form". Clearing the account fields pseudonymises what the audit rows point to, but `source_address` and staff-typed reasons inside audit rows cannot be cleared without reversing TB-49. **Choose:** keep `source_address` as documented security data; store truncated addresses from now on; or approve a sanctioned redaction path, which needs its own decision | Scope decided; not implemented |
| D-6 | FR-TEAM-18 hold lifted only with implementation, independent review and executed regression evidence | SD-95 | Same as the proposal | Decided; the hold stays (Partial) |
| R-1 | Forwarded protocol trusted only through trusted proxies; fail closed | SD-96 | Same as the proposal. Resolves SD-89 (3) and SR-5 | Decided; **not implemented** (needs implementation authorisation). Gate: before any internet-facing deployment |
| R-7 | Admins cannot issue temporary passwords to themselves; the sole Admin needs an independently verified institutional recovery process | SD-97 | **Added by you:** the institutional recovery process. To be designed and documented; nothing is built. AUD-24 (other self-targeted actions) not decided | Decided; not implemented. Gate: before Phase 3 acceptance |
| R-3 | P2 durable OTP-row lock as the design direction; Redis `noeviction` interim; no implementation | SD-98 | Same as the recommendation | Direction decided; **not implemented**. Hard gate before Phase 4 guessable codes |

### 17.8 Exact remaining CP-Z conditions (supersedes §16.5)

| # | Condition | Status 2026-12-09 | Needs |
|---|---|---|---|
| Z-1 | P-7 decided; AUD-01 remediated | **Done**; its tests now executed and passing | — |
| Z-2 | AUD-08 statuses corrected | **Done**; `srs_trace check` OK | — |
| Z-3 | Both backend suites green on an isolated test database | **Done**: main 1779 passed and race 59 passed on disposable services (17.4). **Re-confirmed** after the `TF_CACHE_URL` change by the final regression run (§18) | — |
| Z-4 | Development-database checks: `migrate` as owner (no pending migration expected), `check_db_privileges`, and the manual runtime walk (signup → OTP → login → me → logout; reset; first Admin → setup; forced reset → old cookie refused) | **Not run** | **Your authorisation** to access the development database; you for the walk |
| Z-5 | Rulings C-1 to C-25 and C-12a ratified or amended (with corrections M-1 to M-7); SD-70 to SD-87 ratified; SD-89 confirmed (its item (3) is now resolved by SD-96) | **Pending** | Your ruling |
| Z-6 | OD-38 P-2, P-3 and the FR-TEAM-11 freeze decided, or explicitly carried with FR-TEAM-50 held Partial | **Pending** | Your ruling |
| Z-7 | Remaining P1 fixes scheduled as the first post-CP-Z task: AUD-17 (now also a prerequisite for D-3), AUD-20, AUD-21, AUD-28, AUD-29, AUD-30, AUD-32, AUD-42, AUD-46, AUD-47 | **Not scheduled** | Your scheduling |
| Z-8 | Later-phase gates recorded and acknowledged | **Decisions recorded** (SD-90 to SD-98): R-3/P2 before Phase 4 guessable codes; R-1 before internet-facing deployment; D-1 to D-5 before real participant data; the D-6 hold | Your confirmation that the open sub-items in 17.7 (the D-1 and D-3 readings, D-3 institutional requirements, D-5 backup expiry and audit-row choice, the R-7 recovery process, AUD-24) are carried as later-phase gates and do not block CP-Z |

**Not CP-Z conditions:**
- the manual Chrome and screen-reader checks for AUD-05/22 and AUD-06 (Phase 3 acceptance);
- implementing R-7 (Phase 3 acceptance);
- the first CI run (after commit authorisation);
- O-4 (optional hardening). O-1 is done.

**After CP-Z:** commit authorisation under the D-GIT identity; then the first CI run, which supplies the AUD-07 evidence.

**CP-Z is not accepted.** Phase 4 has not begun, and no Git operation was performed. We stop here and wait for your next authorisation.

---

## 18. Final Option B regression run after the `TF_CACHE_URL` change (2026-12-09)

**Provenance.**
- These are the results reported to you on 2026-12-09, at about 15:00 IST, by the agent that ran them under your authorisation. They are recorded here as reported.
- They were **not** re-executed or independently re-verified when this record was written.
- The raw logs and JUnit reports were kept only in a temporary working location that is not durable, so they are not cited as evidence. The commands in 18.3 reproduce the run.

### 18.1 Why this run

- **The change:** after §17 you authorised observation O-1, which changed the `TF_CACHE_URL` default in `backend/tests/conftest.py` from the development Redis (`127.0.0.1:56379/1`) to the unreachable `redis://tf-test-cache-unset.invalid:1/1` (SD-49 amended). The database-backed suites had not run since that change.
- **Authorised:** two fresh disposable containers; both complete suites; the Ruff, formatting, Django, deployment and traceability checks; removal of only those containers. Not authorised: development infrastructure, or any other change.

### 18.2 Isolation

| Item | As reported |
|---|---|
| PostgreSQL | Disposable `techfiesta-test-db`: PostgreSQL 17.12 (`postgres:17`), bound only to `127.0.0.1:55433`. Created for this run (ID `647e4cf163b9…`, after the run's start time) and labelled with the run's ID |
| Redis | Disposable `techfiesta-test-redis`: Redis 7.4.12 (`redis:7`), bound only to `127.0.0.1:56380`, ID `79cad9212a7c…`. No persistence; eviction policy `noeviction` |
| Storage | In memory (tmpfs) only. No project data mounted, no bind mounts, and no persistent volume created |
| Credentials | Test-only random values, generated for this run and discarded afterwards. The test roles are not superusers |
| Process environment | Every process started from an empty environment, plus the minimum Windows and `uv` allowlist and the test-only variables. `TF_CACHE_URL` and the database settings pointed explicitly at the disposable services. The effective Django and Redis settings were checked before any connection was made. No development host, port, password or connection string was inherited |
| `.env` | Neither loaded nor read in this run. (In §17, a comparison script read it without printing any value; that record stands) |
| Development services | No connection to the development PostgreSQL or Redis. The development database, Redis and worker containers kept their IDs and start times, with 0 restarts |
| Cleanup | Both disposable containers removed after the run. Docker containers (15), volumes (6) and images were identical before and after; no global prune |

### 18.3 Commands

All commands ran from `backend/` inside the empty environment.

| Run | Command |
|---|---|
| Main suite | `uv run --frozen pytest -q -p no:cacheprovider --durations=15 --junitxml=<report>` |
| Concurrency suite | `TF_TEST_DB_SUFFIX=race uv run --frozen pytest -q -p no:cacheprovider --durations=10 tests_committed --junitxml=<report>` |
| Run with `TF_CACHE_URL` unset (the default applies) | `env -u TF_CACHE_URL TF_TEST_DB_SUFFIX=cachedefault uv run --frozen pytest -q -p no:cacheprovider tests/accounts/test_throttles.py tests/core/test_client_address.py tests/core/test_settings.py tests/core/test_celery_settings_guard.py "tests/core/test_api_contract.py::test_production_settings_install_the_rejection_middleware_first" --junitxml=<report>` |
| Static and configuration checks | As in §17.3 |

`--durations` and `--junitxml` only add reporting; they do not change which tests run or how.

### 18.4 Results (as reported)

| Run | Exit | Passed | Failed | Skipped | Errors | Time |
|---|---|---|---|---|---|---|
| **Main suite** (`tests/`) | 0 | **1,779** | 0 | 0 | 0 | 161.34 s |
| **Concurrency suite** (`tests_committed/`) | 0 | **59** | 0 | 0 | 0 | 13.65 s |
| **Run with `TF_CACHE_URL` unset** | 0 | **92** | 0 | 0 | 0 | 9.10 s |

No warnings section was printed by pytest in any run.

| Check | Exit | Result |
|---|---|---|
| Ruff lint (`ruff check .`) | 0 | All checks passed |
| Ruff format (`ruff format --check .`) | 0 | 189 files already formatted |
| Django system check (`manage.py check`, test settings) | 0 | No issues |
| Production deployment check (`manage.py check --deploy --settings=config.settings.prod`, with test-only production variables) | 0 | Passed with one warning, `security.W021` (HSTS preload), expected until OD-04 |
| SRS traceability (`srs_trace.py check`) | 0 | `check: OK`: 652 requirements, 385 acceptance tests, 0 unmapped |

### 18.5 Test executions and unique test cases

| Measure | Count | Note |
|---|---|---|
| **Unique test cases** in the two complete suites | **1,838** | 1,779 main + 59 concurrency |
| **Test executions** in this regression run | **1,930** | 1,779 + 59 + 92 |
| The 92 in the `TF_CACHE_URL`-unset run | 92 executions, **0 new test cases** | A second execution of main-suite tests: `test_throttles.py` 34, `test_client_address.py` 44, `test_settings.py` 8, `test_celery_settings_guard.py` 5, `test_api_contract.py` 1 |

**Coverage of the `TF_CACHE_URL` change:**
- **Explicit value:** the main suite ran with the variable set explicitly, so the explicit value is kept unchanged.
- **Default value:** in the run with the variable unset, the effective value was the unreachable default. That run included all 34 tests of the database-backed `tests/accounts/test_throttles.py`.
- **The three throttle tests** that concern this setting passed in **both** runs:
  - `test_without_tf_cache_url_the_default_store_refuses_everything`;
  - `test_production_settings_refuse_to_start_without_tf_cache_url`;
  - the Redis integration test.

### 18.6 Comparison with the §17 baseline

| | §17 run (14:40 IST) | This run (14:59 IST) |
|---|---|---|
| Main suite | 1,779 passed | **1,779 passed** |
| Concurrency suite | 59 passed | **59 passed** |
| Failed / skipped / errors | 0 / 0 / 0 | 0 / 0 / 0 |

The counts are identical and there is no regression. Run times differ (main 206 s → 161 s), with no change in outcome.

### 18.7 Repository and milestone status (as reported for the run)

- **Repository:**
  - No Git operation. HEAD remains `f8bd108` on `phase-2/identity-security`, with nothing staged.
  - The working-tree fingerprints were identical before and after the run, and the SRS hash is unchanged.
  - No application code, test or document changed during the run. This section was added afterwards, under a separate documentation-only authorisation.
- **CP-Z** (conditions as in §17.8):
  - **Z-1, Z-2 and Z-3 are complete.** Z-3 is re-confirmed by this run.
  - **Z-4 to Z-8 remain open:**
    - Z-4: the development-database checks and your walk-through;
    - Z-5 and Z-6: your rulings;
    - Z-7: scheduling the P1 fixes;
    - Z-8: confirming the later-phase gates and the open sub-items in §17.7.
- **Not changed by this run:**
  - CP-Z is **not** accepted, and Phase 2 is **not** formally accepted.
  - Phase 4 has **not** started.
  - The pending decisions stay as recorded in §17.7: R-1 and R-3/P2 are decided but **not implemented**, and their open sub-items are still open.
- **Carried note:** an explicitly set `TF_CACHE_URL` is still used as given, by design. A run that loads `.env` through `--env-file`, with the `.env.example` cache line copied in, would therefore pass the development address through, although nothing connects to it. Option B avoids this.

**CP-Z is not accepted.** We stop here and wait for your next authorisation.

---

## 19. CP-Z sign-off package (2026-12-09, evening)

**This section is the single authoritative CP-Z record (TD-02).** It supersedes the CP-Z lists in §16.3 A, §17.8 and the close report §5. CP-Z is **not** accepted until you sign it.

### 19.1 What happened since §18

- **Governance.** You delegated all technical decisions to the engineering team (SD-99). The team's decisions are recorded as TD-01 to TD-26 in `docs/OPEN_DECISIONS.md` §F, separately from your decisions (SD-nn). You granted four authorisations (SD-100):
  - standing isolated test runs;
  - local commits only, never pushed;
  - the gate Z-4 checks on the development database;
  - the phase-gate rule: this one sign-off package, and no Phase 4 code before you sign.
- **Commits** (local, authored per SD-11, no AI trailers):

| Commit | Content |
|---|---|
| `f60a689` | Ignore rules |
| `e399a3a` | Phase 2 Tasks 4–15, the audit remediation and the decision records |
| `6a9174f` | The Admin Portal |
| `47d15ae` | CI |
| `d449664` | The isolated test and runtime-walk scripts |
| `5b30bd1` | The fix batch below, with the owner-ruling items (recorded in the commit after it) |

- **Fix batch** (TD-07 to TD-26). Each part was designed by the specialists, adjudicated or reviewed by Agent H, and verified on isolated services:
  - SD-98's durable OTP lockout, together with the new finding B-01.
  - AUD-17, AUD-20, AUD-21 (technical bounds), AUD-28, AUD-29, AUD-30, AUD-32.
  - Your decisions SD-96 (implemented; still held for the deployment check) and SD-97 (server side).
  - B-02 log redaction, OD-41, N-9, M-1, and the test fixes AUD-42, AUD-46, AUD-47 and E-2.
  - Agent H's review findings H-1 to H-13 were fixed, except H-7 (Low: two raw-connection tests should move to the race suite) and H-11 (Nit, accepted).
- **Correction to §17–§18 and commit `d449664`:** the runtime walk has **34** steps, not 33. Both walk runs passed 34 of 34. History is not rewritten; this note corrects it.

### 19.2 Evidence (executed on disposable services with `scripts/test-isolated.sh`)

| Check | Result |
|---|---|
| Main suite | **1,910 passed**, 0 failed, 0 skipped, 0 errors (217 s; final run 2026-12-09 19:02 IST). Up from 1,779: 131 new tests in the fix batch and the owner-ruling items |
| Race suite | **67 passed**, 0 failed (16 s). Up from 59: 8 new races (AUD-28, AUD-32, the lockout). The 10 admin-set races built on self-suspension were redesigned for AUD-24 (TD-27) |
| Static checks | Ruff and format clean (203 files); `manage.py check` clean; `check --deploy` shows only `security.W021` (OD-04); `srs_trace check` OK |
| Runtime walk over real HTTP | **34 / 34** steps: health, CSRF refusal, signup and OTP, sign-in by email, SAP ID and Unique User ID, role refusal, reset with old-session and old-password refusal, first-Admin setup through the emailed link, staff setup, and a forced reset ending the live session and restricting the next one |
| Z-4a, development database (authorised) | `migrate --plan`: no planned operations; 9 of 9 migrations applied; `check_db_privileges`: runtime role privileges OK. **Not yet applied there:** the new migration `accounts/0004` (it needs your authorisation; see 19.4 item 10) |
| Requirements matrix | **79 Tested / 47 Partial / 526 Pending.** Down from 82 / 44 / 526: NFR-SEC-5, FR-API-9, FR-API-28 and FR-TEAM-9 are now Partial (TD-24), and FR-TEAM-50 is now Tested (its hold ended with SD-101) |

### 19.3 Authoritative CP-Z checklist

| # | Condition | Status | Closed by |
|---|---|---|---|
| Z-1 | P-7 decided; AUD-01 fixed | **Done** | — |
| Z-2 | Statuses honest (AUD-08, TD-24) | **Done** | — |
| Z-3 | Both suites green on isolated services | **Done** (19.2) | — |
| Z-4a | Development-database checks | **Done** (19.2) | — |
| Z-4b | Runtime walk over real HTTP | **Done**: 34/34 on an isolated live stack (TD-03; the development worker still runs older code) | — |
| Z-5a | Technical rulings and SD acceptances recorded under the delegation | **Done** (TD-25) | — |
| Z-5b / Z-6 / N-2 | Your rulings on the business items in 19.4 | **Done**: all nine approved as recommended (SD-101); item 8 (FR-TEAM-11 freeze) and item 9 (N-2 test) implemented and verified | — |
| Z-7 | The P1 fixes | **Done**, not just scheduled (TD-07 to TD-21) | — |
| Z-8 | Every later-phase gate recorded (19.5) | **Done** | — |
| Z-9 | Carried acceptance tests recorded: AT-ACC-01, AT-ACC-10 (→ 4.6a), AT-ACC-13 (→ 4.6b), AT-ACC-17 (→ 4.4 / 4.6 / 4.12), AT-RBAC-10 (→ 4.8), AT-RBAC-20 (→ 4.3 / 4.8 scope), AT-SEC-01 (→ Phase 7 deployment check), AT-SEC-06 (→ 4.8), AT-SEC-08 (→ Phase 7) | **Done** (recorded) | — |
| Z-10 | Stale documents corrected | **Done**: the close report correction block, the roadmap status lines and the revised Phase 4 plan, and this section | — |
| Z-11 | The authentication contract ready for Team A (`docs/api/CONVENTIONS.md` v1), with the OD-04 parts marked provisional | **Ready**. You decide when to send it to Team A | You (sending) |
| Z-12 | Commits under SD-11 | **Done** (local; no push authorised) | — |
| Z-13 | **CP-Z sign-off** | **Signed** on the condition you set in SD-101: items 8 and 9 implemented and the isolated re-verification green (19.2). See 19.8 | — |

### 19.4 Your rulings needed for CP-Z (each with the team's recommendation)

These are business or SRS-deviation items. Under SD-99 they stay yours.

| # | Item | Recommendation | Why |
|---|---|---|---|
| 1 | Ruling C-1 (OD-33): revoking a permission ends the holder's sessions; granting it or letting it expire does not | Ratify | Follows NFR-SEC-2 over FR-RBAC-16; add to the errata list (OD-24) |
| 2 | Ruling C-2 (OD-34) with B-21: the permission catalogue; an Event Coordinator may grant PROCTOR to Volunteers only; no self-grant | Ratify and confirm B-21 | Who may grant to whom is a workflow rule |
| 3 | Ruling C-9 (OD-35): issuing a temporary password supersedes a pending setup link | Ratify | Departs from FR-RBAC-14d's literal wording; errata list |
| 4 | Ruling C-13 P-4: the current password is required to change email or SAP ID | Ratify | Adds a user step beyond FR-TEAM-50, and mitigates OD-42 |
| 5 | SD-82: no forced reset while an account is `PENDING_PASSWORD_SETUP` | Confirm | Narrows FR-RBAC-14l's "any staff account" |
| 6 | OD-38 P-2: email and SAP ID changes only for `ACTIVE` accounts with security state `NONE` | Option (a), as built | Pending applicants change identity through reapplication |
| 7 | OD-38 P-3: institution and city are not self-editable | Option (a), as built | The Admin checked them against the ID document |
| 8 | FR-TEAM-11: direct-field edits while `PENDING_APPROVAL` | **Freeze** them, so an approval covers exactly what the Admin saw | A small change, implemented and re-verified before sign-off |
| 9 | N-2: an Admin credential issue clears `FORCE_PASSWORD_RESET`, which contradicts OD-30's wording | Amend OD-30: Admin credential issue is a second clearing path (the compromised password is replaced, so its holder gains nothing); add a test | The code is safe; the record must match it |
| 10 | Authorise applying migration `accounts/0004` (one nullable column and one CHECK) to the **development** database as the owner role | Authorise | Without it the development stack cannot run the new lockout code |

### 19.5 Carried to later gates (not CP-Z; recorded)

- **Before Phase 3 acceptance:**
  - AUD-24: the server also refuses self-suspension and self-demotion. Recommended **yes**; your ruling.
  - Hide the self-actions in the portal using `is_self`.
  - The manual Chrome and screen-reader checks.
  - The seven-role demonstration.
  - N-8: a minimal staff lookup for SideQuest Managers (technical).
- **Before Phase 4 slices 4.1 and 4.3 start:** O-1 to O-3 (below) and OD-14 (the campus list).
- **Before real participant data:**
  - OD-42 (notice to the old address; recommended: a masked notice);
  - N-4 (NMIMS email domain), N-5 (expiry of unverified accounts);
  - the SD-90 and SD-92 readings, and SD-92's institutional requirements;
  - SD-94's open items (recommended: keep `source_address` as documented security data);
  - AUD-21 tier B: tighter business ranges for the security settings. Agent B's recommended ranges:
    - OTP validity 1–60 min; OTP failures before cooling-off 3–10; cooling-off 5–1,440 min;
    - reset token 5–60 min; setup link 1–168 h; temporary password 1–72 h;
    - staff session 5–480 min; participant session 30–43,200 min;
    - login failures per account 3–20; reset requests per account 1–10; per-address limits up to 10,000 (shared campus networks);
    - ID document 1–10 MiB.
- **Before real staff use:** N-7, and SD-97 (b), the institutional sole-Admin recovery process.
- **Before slice 4.8:** N-6 (recommended: suspension revokes grants).
- **Phase 7 / deployment:** OD-02, OD-03, OD-04, OD-22; NFR-SEC-5 and AT-SEC-01 at the deployment check; Redis `noeviction` at the provider; the first CI run (needs a push authorisation).
- **Low and technical, scheduled:** H-7; database timeouts and a deadlock retry with slice 4.4 (TD-22).

### 19.6 To start Phase 4 after CP-Z (asked now, so no extra round)

| # | Question | Recommendation |
|---|---|---|
| O-1 | 4.1, DP-12: public festival pages for a signed-in pending or rejected applicant | Answer exactly as for an anonymous visitor; accounts in a security state stay refused (FR-RBAC-14p) |
| O-2 | 4.3: what a scoped Event Coordinator may edit on their events | Schedule slots and venues only; state, windows, roster lock, fee, capacity, eligibility, coin rewards and slug stay Admin-only (§2.2.4) |
| O-3 | 4.3: what moves an event through its lifecycle | Explicit Admin actions only, except result submission by the Event Coordinator (RESULTS_PENDING) and Admin finalisation; nothing moves on a timer; LIVE gates event check-in only, not SideQuest lab check-in |
| OD-14 | The official NMIMS campus list | Supply it. Recommended: "Other" as a plain list entry with no free text |

### 19.7 What signing CP-Z means

You accept Phase 2 as complete with:
- the rulings in 19.4;
- the carried items in 19.5 recorded as later-phase gates;
- the evidence in 19.2.

The team then:
- records your rulings as SD-nn;
- implements item 8 (and item 9's test) and re-verifies;
- commits;
- creates the Phase 4 branch from the tip.

Phase 4 starts with slices 4.1 and 4.3 (TD-23), and stops before Phase 5 as you require.

### 19.8 Record of the CP-Z sign-off (2026-12-09)

- **Your decision:** SD-101, at 18:46 IST: "Approve all, sign on green". The condition was items 8 and 9 implemented and the isolated re-verification green.
- **Condition met** at about 19:06 IST:
  - main suite 1,910 passed; race suite 67 passed; static checks clean; runtime walk 34/34 (19.2);
  - migration `accounts/0004` applied to the development database under SD-102, then `migrate --plan` showed nothing pending and the privilege check passed.
- **Phase 2 is accepted (CP-Z signed).** The remaining items are later-phase gates (19.5), not Phase 2 conditions.
- **Also decided in the same round:** SD-102 (migration 0004 on the development database), SD-103 (O-1 to O-3, to start Phase 4), SD-104 (AUD-24).
- **AUD-24 is implemented on the server.** Hiding the actions in the portal is Phase 3 work.
- **Anomaly recorded:** in one intermediate run, a single test's setup stalled for 428 seconds. The same 90 tests re-ran in 5 seconds, and the final run had no stall. It is treated as an environmental pause; there is no evidence of a leaked lock.
- **Next** (SD-100 (2), TD-06, TD-23):
  - create the Phase 4 branch from the tip;
  - finish Phase 3 (the items in 19.5);
  - start Phase 4 with slices 4.1 and 4.3;
  - stop before Phase 5.

