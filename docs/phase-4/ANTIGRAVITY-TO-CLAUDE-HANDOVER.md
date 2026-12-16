# Antigravity to Claude Code Technical Handover — NMIMS TechFiesta'27 (Phase 4)

> **Instructions for Claude Code (read before acting):**
> - **Do not assume Antigravity's in-progress implementation is bug-free.** Inspect `git diff`, run the failing tests directly, and verify every claim against the actual repository.
> - **Do not repeat completed, verified work on `int/final`.** Continue from the actual Git state below.
> - **Complete the in-progress `4.8e` Mystery Quest slice first** (fix test/UI issues, complete all verification gates + independent security review, commit under Arindam Gogoi, merge `--no-ff` into `int/final`) before starting `4.9` or any subsequent Phase 4 slice.
> - **Commit identity:** Repo config `user.name` is currently `leo-leo-691`, while `int/final` history uses `Arindam Gogoi <arindamgogoi.cc2023@gmail.com>`. Always pass `git -c user.name="Arindam Gogoi" -c user.email="arindamgogoi.cc2023@gmail.com"` when committing, with **zero AI co-author trailers**.
> - **Preserve all existing worktrees, branches, and protected invariants** listed in Section G.

---

## A. Current Project State

| Item | Verified Value |
|---|---|
| Primary Repo Root | `E:\Hackathon 2026\TechFest\techfiesta-backend` (`phase-4/business-modules` @ `72048ca`) |
| Clean Integration Worktree | `E:\Hackathon 2026\TechFest\wt-int-final` |
| Integration Branch & HEAD | `int/final` @ `c3167fc` (`Merge slice 4.6c2 (team staff rosters, at-risk report, emails and review flags) into int/final`) |
| Active Feature Worktree | `E:\Hackathon 2026\TechFest\wt-4.8e-mystery` |
| Active Feature Branch & Base | `wip/4.8e-mystery` @ `c3167fc` (dirty uncommitted worktree; `4.8e` implementation + tests + Admin Portal) |
| Preserved Recent Worktrees | `wt-4.8d-leaderboards` (`wip/4.8d-leaderboards` @ `0a65a4e`), `wt-4.6c2-teams` (`wip/4.6c2-teams` @ `b9be07b`), `wt-4.13b-complete` (`07a7335`), `wt-4.12b2-operators` (`f983ef7`), `wt-4.11a2-topups` (`3a4fb62`), `wt-4.7b2-announcements` (`9f6781c`), `wt-4.6b2-emails` (`7fc8c00`), plus earlier historical worktrees (see `git worktree list`) |
| Antigravity Recovery Workspace | `C:\Users\arind\.gemini\antigravity\worktrees\techfiesta-backend\techfiesta_handover_recovery` (`72048ca`) |
| Background Test Processes | None running; disposable `lane3` Docker PG/Redis containers cleaned up (`docker ps -a` verified empty) |

---

## B. Last Completed Task (`4.6c2` — Integrated at `c3167fc`, atop `4.8d` @ `c7bae27`)

- **Slice `4.6c2` (`wip/4.6c2-teams` @ `b9be07b` -> merged `--no-ff` into `int/final` @ `c3167fc`):**
  - **Implemented:** `VIEW_TEAM_ROSTERS`, `StaffEventTeamsView`, `StaffTeamView`, `StaffEventTeamsAtRiskView`, 3 team emails (`TEAM_INVITED`, `TEAM_INVITATION_RESPONDED`, `TEAM_MEMBER_REMOVED`), `RegistrationReviewFlag` (`registrations.0011_review_flags`, `review_flags.py`, profile-change hook), Admin Portal `EventTeams.tsx` / `ReviewFlags.tsx` (`eventTeams.test.tsx`).
  - **Verification & Review (`38ec7ecf`, CONDITIONAL PASS -> remediated):** On `wt-4.6c2-teams`: `static` PASS (`1038` formatted, `srs_trace check: OK`), `race` PASS (`409 passed, 0 failed, 1 skipped`), `walk` + `CP-1` (`registrations:0011_review_flags:0010_roster_lock`) PASS, focused `main` `1,293 passed`, `test_admin_role_walk.py` `9/9 passed`, Admin Portal `70` files / `1,202 passed`, `tsc -b` + `vite build` + `check:bundle` PASS. Post-merge on `wt-int-final` (`c3167fc`): `static` (`1046` formatted), `84/84` backend tests, `25/25` Portal tests + build passed.
  - **Slice Record:** `docs/phase-4/4.6c2-SLICE-RECORD.md` (and prior slice `4.8d` @ `c7bae27` documented in `docs/phase-4/4.8d-SLICE-RECORD.md`).

---

## C. In-Progress Work (`4.8e` — Mystery Quest on `wt-4.8e-mystery`, UNCOMMITTED / UNVERIFIED)

**Do not commit or merge yet.** Implementation and tests are written in `E:\Hackathon 2026\TechFest\wt-4.8e-mystery` (branched from `c3167fc`), `static` passed, and focused tests started uncovering failures/TS test typos when shutdown was requested.

### Files Modified in `wt-4.8e-mystery` (44 modified + 12 new/untracked paths)
- **Migrations & Models:**
  - `backend/apps/files/models.py`, `backend/apps/files/service.py`, `backend/apps/files/migrations/0002_mystery_and_challenge_purposes.py` (adds `MYSTERY_PHOTO`, `CHALLENGE_EVIDENCE`, TD-42 reverse guard).
  - `backend/apps/sidequest/models/mystery.py` (`MysteryActivityKind`, `MysteryVerificationMethod`, `KIND_TO_METHOD`, `MysteryConfigState`, `MysteryQuestConfig`, `MysteryQuestConfigVersion`).
  - `backend/apps/sidequest/models/attempts.py`, `backend/apps/sidequest/models/__init__.py` (makes `Attempt.terminal_assigned` nullable; adds `mystery_config`, `mystery_config_version`, `activity_kind`, `verification_method`, `answer_submitted`, `mystery_photo`, partial unique keys, CHECK constraints).
  - `backend/apps/sidequest/migrations/0005_mystery.py` (`ATTEMPT_GUARD_V4`, append-only trigger & `REVOKE` on `sidequest_mysteryquestconfigversion`, composite FK `sidequest_attempt_mqv_fk`, TD-42 reverse guard restoring `ATTEMPT_GUARD_V3`).
- **Services, Views, Hooks & SideQuest Updates:**
  - `backend/apps/access/capabilities.py` (`61 -> 66`: `AUTHOR_MYSTERY_QUEST`, `APPROVE_MYSTERY_QUEST`, `ACTIVATE_MYSTERY_QUEST`, `VERIFY_MYSTERY_COMPLETION`, `PLAY_MYSTERY_QUEST`) + `backend/tests/access/test_capabilities.py`.
  - `backend/apps/audit/actions.py` (10 `MYSTERY_*` actions; `MYSTERY_CONFIG_REJECTED` & `MYSTERY_COMPLETION_VERIFIED` in `REASON_REQUIRED`).
  - `backend/apps/content/images.py` (`inspect(data, *, max_bytes=MAX_BYTES)`).
  - `backend/apps/attendance/hooks.py` (new) + `backend/apps/attendance/service.py` (fires `transaction.on_commit` hook for `SESSION_ATTENDANCE`).
  - `backend/apps/sidequest/apps.py` (append-only `sidequest_mysteryquestconfigversion`, registers `MYSTERY_CONFIG` limit & attendance hook).
  - `backend/apps/sidequest/refs.py` (`MYSTERY_CONFIG = "MQ-"`), `errors.py`, `limits.py` (`MYSTERY_CONFIG` dimension), `ratelimit.py` (`ParticipantUploadLimiter` / `enforce_participant_upload`), `uploads.py` (`field_name` param).
  - `backend/apps/sidequest/mystery.py` (config CRUD, normalize+HMAC-SHA-256 answer digest, submit/approve/reject/activate/retire, levels CRUD, zero-oracle `today_for_participant`).
  - `backend/apps/sidequest/mystery_verification.py` (`submit_clue_answer`, `submit_photo` with EXIF strip + 10/hr fail-closed limit, `verify_completion` Proctor vs Reviewer guard, `on_session_attended` hook, `import_mystery_results` for `FILE_RESULT`).
  - `backend/apps/sidequest/mystery_views.py`, `mystery_urls.py`, `urls.py`.
  - `backend/apps/sidequest/rewards.py` (`mystery_config_version.snapshot["coin_reward"]` + `first_completion_eligible`), `review.py`, `views_review.py` (`quest_type` filter, nullable `terminal_assigned`), `evidence.py` (`serve_evidence` serves `MYSTERY_PHOTO`), `verify.py`, `leaderboard.py`, `settlement.py` (`LB-11` excludes non-`FILE_IMPORT` Mystery attempts), `importing.py`, `binding.py`, `flags.py`, `results.py` (guarded nullable `terminal_assigned.code`).
- **Security Pins, Traceability & Walk:**
  - `backend/tests/security/credential_sweep.py`, `test_no_self_registration.py`, `test_route_registry.py`, `test_admin_role_walk.py`.
  - `docs/traceability/map.toml`, `docs/REQUIREMENT_TRACEABILITY.md`, `docs/SRS_ANALYSIS.md`.
  - `scripts/runtime_walk.py`: **also cleaned 3 pre-existing git conflict markers** from an earlier `wip/4.8d-leaderboards` merge at lines 808, 1635, 4073 (keeping `UTC` + `# noqa`) and added `W-e1`..`W-e5` Mystery Quest walk steps.
- **Tests Added (not yet passing end-to-end):**
  - `backend/tests/sidequest/mystery/test_mystery_config_and_api.py`
  - `backend/tests/sidequest/mystery/test_mystery_schema.py`
  - `backend/tests_committed/test_mystery_races.py` (`M-1`..`M-4`)
- **Admin Portal Changes:**
  - `admin-portal/src/auth/capabilities.json` (`66`), `capabilities.ts` (`NAV_ITEMS` SideQuest updated to `['OPERATE_LAB', 'AUTHOR_MYSTERY_QUEST']` so `COIN_MANAGER` reaches `/sidequest/mystery`), `capabilities.test.ts`, `shell.test.tsx`.
  - `admin-portal/src/api/sidequest.ts`, `admin-portal/src/api/mystery.ts` (new).
  - `admin-portal/src/App.tsx`, `pages/sidequest/SideQuestHome.tsx`, `pages/sidequest/review/ReviewQueue.tsx`, `pages/sidequest/review/AttemptDetailPage.tsx`.
  - `admin-portal/src/pages/sidequest/mystery/MysteryQuestsPage.tsx`, `MysteryVerifyPage.tsx`, `mystery.test.tsx` (new).

### Verification Status & Known Issues in `wt-4.8e-mystery`
1. **`static` (`./scripts/test-isolated.sh static`, `task-8640`):** **PASSED** (`ruff check .`, `1055 files already formatted`, `manage.py check`, `srs_trace check: OK`).
2. **Backend `main` (`task-8670` on `tests/sidequest tests/attendance tests/content tests/access tests/audit tests/security`):** Reached ~13% showing test failures (`F` markers in `main.log` around `tests/access` or `tests/attendance`) before being cancelled for handover shutdown. **Exact failing test names not yet extracted.**
3. **Admin Portal (`task-8619` full / `task-8692` targeted):**
   - `tsc -b` error TS2554 on `admin-portal/src/pages/sidequest/mystery/mystery.test.tsx` lines **85, 105, 123, 144**: `setCsrfCookie()` requires 1 argument (`setCsrfCookie('tok')`).
   - `mystery.test.tsx` line **137**: `screen.getByRole('status')` matched multiple elements (`<p role="status">Verified attempt...</p>` AND `<output data-testid="location">` in `LocationProbe`) -> change assertion to `await screen.findByText(/Verified attempt AT-ABCD2345 in state SUBMITTED/)`.
   - `task-8619` (full Vitest run) also observed a failure in `src/pages/sidequest/results/results.test.tsx:57` (`Value "LS-ABCD2345" not found in options`) — note that `results.test.tsx` passed later in `task-8692` (`55/56 passed`, only `mystery.test.tsx:137` failed), so re-run the full Portal suite after fixing `mystery.test.tsx`.
4. **Not yet run on `wt-4.8e-mystery`:** full backend `main`, full `race`, `walk` + `CP-1` (`TF_ISOLATED_CP1="sidequest:0005_mystery:0004_leaderboards"` and `"files:0002_mystery_and_challenge_purposes:0001_initial"`), `makemigrations --check --dry-run`, model drift check, independent read-only security & business-logic review.

---

## D. Technical Decisions Made in `4.8e`

- **`Attempt` & Terminal Nullable Strategy (`FR-SQ-57`):** Made `Attempt.terminal_assigned` nullable for `MYSTERY` attempts while keeping `sidequest_attempt_mystery_shape` asserting `terminal_assigned IS NOT NULL` for all non-Mystery attempts, and updated `sidequest_attempt_terminal_live` (`WHERE state = 'STARTED' AND terminal_assigned_id IS NOT NULL`). Guarded `.terminal_assigned.code` dereferences in `review.py`, `importing.py`, `binding.py`, `flags.py`, `results.py`, and Portal `AttemptDetailPage.tsx`.
- **Mystery Config Authoring & Approval (`FR-SQ-56`, `FR-SQ-56a`, `FR-SQ-56b`, `FR-SQ-54a`):** Separate `MysteryLevel` (`DifficultyTier` under `QuestType.MYSTERY`) managed on `/api/admin/sidequest/mystery/levels` (`test_configuration.py:112` explicitly asserts `/api/admin/sidequest/activities` with `MYSTERY` returns 400, so that 4.8a contract was preserved). `Coin Manager` creates/edits/submits own `DRAFT`s only (`created_by_uid`); only `Admin` approves/rejects (`reason` required) or edits `APPROVED`/`ACTIVE` configs directly (`reason` required, creates new `MysteryQuestConfigVersion`). Existing attempts remain pinned via composite FK `(mystery_config_version_id, mystery_config_id)` to their snapshot `coin_reward`.
- **Zero-Oracle & Answer Secrecy (`AT-SQ-53`, `FR-DATA-11a`, `FR-DATA-11c`):** `CLUE` answers are normalized (NFKC + casefold + collapse whitespace) and stored as keyed HMAC-SHA-256 hex digests (`expected_answer_digest`, `answer_submitted`), never returned or logged. `GET /api/sidequest/mystery/today` returns identical `{"available": False}` for absent, unapproved, inactive, closed, or ineligible requests.
- **Proctor Reward Prohibition (`FR-SQ-43`):** Volunteers (`PROCTOR`) on `POST /api/staff/sidequest/mystery/verify` only transition attempts to `SUBMITTED` with a mandatory reason (`0` coins) and are rejected (`403`) if passing `approve=True`; approval/payout remains strictly `REVIEW_ATTEMPTS` via `ReviewQueue` or reviewer `approve=True`.
- **Photo Privacy & Shared Limit (`§5.2`, `§5.5`):** `submit_photo` enforces fail-closed `ParticipantUploadLimiter` (10/hr across Mystery PHOTO & 4.9 Challenges), validates & strips EXIF/GPS metadata via `apps.content.images.inspect(raw_bytes, max_bytes=limit)`, stores sanitized bytes under `FilePurpose.MYSTERY_PHOTO`, and discards disk files on rollback.
- **Leaderboard Isolation (`LB-11`):** `leaderboard.py` & `settlement.py` filter `Q(mystery_config__isnull=True) | Q(verification_method="FILE_IMPORT")` so `FILE_RESULT` Mystery attempts enter standings while `CLUE`/`PHOTO`/`STAFF_VERIFIED`/`SESSION_ATTENDANCE` never do.

---

## E. Exact Next Actions for Claude Code

1. **Inspect & verify current `wt-4.8e-mystery` state:**
   - Check `git -C "E:\Hackathon 2026\TechFest\wt-4.8e-mystery" status` and `git diff`.
   - Note also line endings check: make sure no unrelated files (like `backend/tests/sidequest/...` or `backend/tests/festival/test_identity_migrations.py`) have accidental edits.
2. **Fix the 2 test issues in `admin-portal/src/pages/sidequest/mystery/mystery.test.tsx`:**
   - Replace `setCsrfCookie()` with `setCsrfCookie('tok')` on lines 85, 105, 123, 144.
   - Replace `screen.getByRole('status')` on line 137 with `screen.findByText(/Verified attempt AT-ABCD2345 in state SUBMITTED/)` (or scope inside `<main>`).
3. **Run targeted failing backend tests to diagnose what failed in `task-8670`:**
   - Inside `wt-4.8e-mystery`, run:
     - `TF_ISOLATED_LANE="3" ./scripts/test-isolated.sh main -- tests/access tests/attendance tests/content -x --tb=short`
     - Then `tests/audit tests/security tests/sidequest -x --tb=short`
   - Fix any assertion/model/hook regressions revealed (remember check `test_capabilities.py` count, `attendance` hook signal tests, `test_admin_role_walk.py`, `test_route_registry.py`, `test_no_self_registration.py`, `credential_sweep.py`).
4. **Run full `4.8e` verification gates on `wt-4.8e-mystery`:**
   - `static` (`./scripts/test-isolated.sh static` including `srs_trace check`)
   - Full `main` suite (`./scripts/test-isolated.sh main`)
   - Full committed `race` suite (`./scripts/test-isolated.sh race`)
   - `walk` + `CP-1` (`TF_ISOLATED_CP1="sidequest:0005_mystery:0004_leaderboards"` and verify `files:0002_mystery_and_challenge_purposes:0001_initial`)
   - `makemigrations --check --dry-run` + model drift check
   - Full Admin Portal (`npm run typecheck`, `npx vitest run --maxWorkers=1`, `npm run build`, `npm run check:bundle`)
5. **Independent security & business-logic review of `4.8e`:**
   - Spawn a read-only reviewer inspecting the full `4.8e` diff (especially `ATTEMPT_GUARD_V4`, `rewards.py` snapshot payout, `mystery_verification.py` lock order + Proctor `FR-SQ-43`, `mystery.py` zero-oracle + digest handling, `submit_photo` upload cap + EXIF strip, `FILE_IMPORT` & `LB-11`, `0005_mystery` + `files.0002` reverse guards).
   - Remediate all Critical/High/Medium findings (and applicable Low), re-run affected tests + full gates.
6. **Commit & integrate `4.8e`:**
   - Write `docs/phase-4/4.8e-SLICE-RECORD.md` and update `docs/phase-4/PHASE-4-EXECUTION-BOARD.md`.
   - Commit on `wip/4.8e-mystery` (`-c user.name="Arindam Gogoi" -c user.email="arindamgogoi.cc2023@gmail.com"`, no AI co-author trailers).
   - Merge `--no-ff` into `int/final` inside `wt-int-final`, then run post-integration checks on `int/final`.
7. **Remaining Phase 4 Roadmap Slices (in dependency order, isolated worktrees off updated `int/final`):**
   - `4.9` — Challenges (`docs/phase-4/4.8d-e-4.9-CP0-PLAN.md` §3, blocked/fail-closed items `OD-09`/`OD-10`/`CL-C1`/`CL-C2` noted).
   - `4.14a2` — Analytics dashboard extensions & `4.14b2` — Reconciliation close-out/exports (`docs/phase-4/4.14-ANALYTICS-CLOSEOUT-CP0-PLAN.md`).
   - `4.15b` — Personal data export & purge (`docs/phase-4/4.15b-EXPORT-PURGE-CP0-PLAN.md`, behind fail-closed `ED-C14`/`ED-C21`/`ED-C22` institutional privacy gates, synthetic tests only).
   - Final full `int/final` verification (`static`, full `main`, full `race`, `walk`, Portal full build/test) & updated Phase 4 completion audit.

---

## F. Known Blockers (Owner & Institutional Decisions — Never Bypass)

From `docs/OPEN_DECISIONS.md`, `docs/AI_DECISION_REGISTER.md`, and `docs/phase-4/OWNER-DECISION-BATCH-2026-12-11.md`:
- `TEAM_CHECKOUT_ENABLED = False` (`backend/apps/registrations/features.py:11`) — requires separate explicit owner approval.
- Accommodation `intake_mode = CLOSED` (`ED-C5`, `ED-C14`, `ED-C15`, `OD-15`, `OD-19`) — institutional privacy & hostel-office approval pending; never open intake or export/disclose real welfare data.
- `4.15b` Export/Purge institutional retention/privacy rules (`ED-C14`, `ED-C21`, `ED-C22`, `O-9`) — implement fail-closed machinery behind gates using synthetic data only; do not purge/export real participant records.
- `4.9` Challenges fail-closed clarifications (`CL-C1`, `CL-C2`, `OD-09`, `OD-10` interim `ED-13`/`ED-14` in `4.8d-e-4.9-CP0-PLAN.md`).
- Production infrastructure/gateway dependencies (`OD-01` live payment gateway keys, `OD-02` email provider, `OD-03` cloud object storage, `OD-04` domain/CORS/CSP origins, `OD-22` deployment topology, `OD-24` SRS v1.5 errata).

---

## G. Non-Negotiable Protected Invariants

1. `TEAM_CHECKOUT_ENABLED` **MUST remain `False`**.
2. Accommodation intake **MUST remain `CLOSED`**; zero real welfare data collection, export, or disclosure.
3. **`docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md` (SRS v1.4) MUST NEVER be modified** (and do not touch synced reference files).
4. **No production DB changes, no GitHub pushes, no deployments, no cloud billing changes.**
5. **No history rewriting, force-push, deleting existing worktrees/branches, or destructive Git cleanup.**
6. **Every new local commit MUST be authored & committed by `Arindam Gogoi <arindamgogoi.cc2023@gmail.com>` with no AI co-author trailers.**
