# Phase 4 completion report: demonstration baseline for Team A

Written for the President, the engineering team and Team A. Date of release preparation: 18 to 19 December 2026.

**Plain statement.** The application is a **verified demonstration baseline**. It is **not production-ready** and nothing has been deployed. The payment gateway is excluded and disabled.

## A. Executive summary

| Question | Answer |
|---|---|
| Is Phase 4 engineering complete? | The 4.1 to 4.15 backend slices and the Admin Portal are built and tested. 129 SRS requirements are still Partial (93) or Pending (36) in the traceability matrix, mostly awaiting owner or external decisions. See `docs/phase-4/PHASE-4-CLOSURE-REPORT.md`. |
| Is the demonstration ready? | Yes, on synthetic data: one command starts the backend, database, Redis and worker; the Admin Portal and the public site run against it. See `DEMO.md`. |
| Can Team A clone and work from it? | Yes. See `TEAM-A-HANDOVER.md` and `RUNNING.md`. |
| Payment gateway | Excluded. No provider is chosen, none is active, no production credentials exist. |
| Online registration on the public site | **Not built.** With the backend connected the Register page says registration is not open yet. This is the main Team A task. |
| Go-live | **Not ready.** See `docs/phase-4/PHASE-4-GO-LIVE-READINESS.md`. |

## B. Git information

| Item | Value |
|---|---|
| Previous `main` | `e14d315` (merge of pull request #4) |
| Tested integration base | `afe5529` (`int/final`, full gates passed 18 Dec) |
| Release branch | `int/p4-completion` |
| Release method | fast-forward of `main`, no merge commit, no force |
| Pull requests | none opened for this release; the 436 commits of `int/final` come in by fast-forward |

Commits added on top of `afe5529`:
- `bcffaa9` four Phase 4 review documents (129 requirements, closure report, go-live readiness, SRS v1.5 errata review)
- `ac80f5e` CI backend timeout 30 to 150 minutes; slow-runner wait on one portal test
- `67ac453` redaction of personal identity and local paths from the Antigravity handover note
- one cherry-pick of the 4.6a2 slice-record correction from `wip/4.6a2-staff-views`
- `56ada0d` execution-board entries from `phase-4/business-modules`
- `6743bb6` development defaults to no payment provider; only the automated walk opts in to the fake gateway
- merge of `wip/p4-site-fixes` (public-site integration fixes `9af13ce`, `cee964f`, `d3ab5a3`, `20b7680`, `5d7c812`; Team A handover documents `53c370f`)
- `fbd5737` portal: close-out report reader works with the Blob used on CI (Node 22)
- `7a66c68` and `e331eb1` three tests made deterministic after the backend CI job caught them (see section C)
- this report (documentation only)

Branches preserved: all 52 remote branches and all local branches and worktrees. Nothing was deleted, reset or rewritten. `phase-4/business-modules` keeps its stale Antigravity handover folder (it contains personal data and was deliberately not merged). The three modified files in the primary worktree (`redemption/migrations/0001_initial.py`, `0002_composite_keys.py`, `tests/festival/test_identity_migrations.py`) are an old draft, were never committed and are not in this release.

## C. Test results

Three kinds of evidence are kept apart on purpose.

**1. Run directly on `6743bb6`** (the last commit that changed backend, scripts, workflow or portal code; `git diff 6743bb6 72d6a4b -- backend scripts .github admin-portal` is empty, so the backend at `72d6a4b` is byte-identical):

| Gate | Command | Result |
|---|---|---|
| Static | `TF_ISOLATED_LANE=2 bash scripts/test-isolated.sh all` | ruff and format clean (1,214 files), `manage.py check` clean, `check --deploy` one known warning (HSTS preload), `srs_trace check: OK` |
| Backend main suite | same run | 8,390 tests: **8,387 passed, 0 failed, 3 skipped** (2 h 08 min) |
| Race suite | same run | 496 tests: **495 passed, 0 failed, 1 skipped** |

**2. Run directly on `72d6a4b`:**

| Gate | Result |
|---|---|
| Runtime walk (`TF_ISOLATED_LANE=1 bash scripts/test-isolated.sh walk`) | "ALL STEPS PASSED": 687 PASS, 0 FAIL |
| Public site `npm run build` and `VITE_API=1 npm run build` | both built |
| Admin Portal `tsc -b`, `vitest run`, `vite build`, `check:bundle` | clean; 85 files, **1,322 of 1,322** passed; build and bundle check passed |

**3. GitHub Actions** (`.github/workflows/ci.yml`, three jobs: backend with a 150 minute limit, frontend, public-site). The first runs found real problems, and each was fixed rather than skipped:

| Run | Commit | Result | Cause and fix |
|---|---|---|---|
| `50357987728` | `72d6a4b` | frontend failed (cancelled) | The Node 22 runner's Blob is rejected by the browser `FileReader` in the close-out report reader. Fixed in `fbd5737`. |
| `50359419143` | `d4e930a` | backend failed: 2 tests | Two time-dependent test defects, not product bugs. `test_announcement_schema` built an "equal window" row from two `timezone.now()` calls, which differ by microseconds on a fast clock; it now uses one instant. `test_cash_record` computed "tomorrow" when pytest collected the tests, so a run crossing midnight in Asia/Kolkata made it today; it is now resolved when the test runs. Assertions are unchanged. |
| `50389595338` | `7a66c68` | backend lint and frontend failed | My own fix broke the 110-column ruff limit, and one SideQuest results test selected a session before the options had loaded (a latent race that only shows on a slow runner). Fixed in `e331eb1`; the test now waits for the option. |
| `50391384744` | `e331eb1` | **backend, frontend and public-site all passed** | Every job green on the code the release carries. |

The final commit that carries this report differs from `e331eb1` only in documentation. Its own run is read from GitHub immediately before `main` is moved (`gh run list --commit <sha>`); `main` is moved only if all three jobs are green on it.

Honest qualifications:
- The portal's full test count was last run on Node 24 locally; CI uses Node 22. The one CI-only failure is the one fixed above.
- The local main and race suites ran on `6743bb6`. After it, only three test files changed (`7a66c68`, `e331eb1`), plus frontend and documentation files; the backend job on GitHub ran the full suite on `e331eb1` and passed. A local full run on `e331eb1` was also started; its result is stated in the hand-over message, not here, because it finishes after this report is committed.
- Lanes 3 to 6 of the test harness are blocked by Windows port reservations on the build machine; lanes 0 to 2 were used.
- The public site (`frontend/`) has no automated tests yet.

## D. Frontend and backend

**Verified in a real browser against the live demo backend:**
- Public site: sign-in, profile with live coin balance (700 coins for the demo participant), 15 events from the backend, event deep link and reload, Register shows "not open yet", Hostel shows "not open yet".
- Admin Portal: Admin sign-in; 19 of 20 sampled screens loaded with no API error (Home, Events, Accounts, Approvals, Accommodation, Cash records, Coins, Content, Reports, Audit, Data retention, Permissions, Settings, Reconciliation, Exports, Predictions, SideQuest, Announcements, Close-out). `/stall` shows "No access" for Admin by design.
- Integration audit: about 208 Admin Portal call sites matched to backend routes with zero path or method mismatches; the public site's auth, profile, coins, events, festival, FAQ and accommodation calls match the backend contract.

**Defects found by the audit and fixed in this release:** fake local registration pass in backend mode (P0); fake gateway on by default in development; accommodation advertised while closed; account state and role ignored on the public site; deep links to backend-only events; stale signed-in UI after a password change; non-JSON success treated as success; missing CSRF fallback; Register shown for full or cancelled events; CI timeout and one portal test that failed on CI.

**Not integrated (by design or Team A work):** online registration and checkout, teams and invitations, top-ups, challenges, predictions, SideQuest and redemption participant screens, announcements, speakers, sponsors rendering. Backend endpoints exist for them.

**Services:** PostgreSQL 17 and Redis 7 start and pass health checks in the demo stack; the Celery worker runs in a Linux container; the runtime database role passes the privilege check.

Full list: `KNOWN-ISSUES.md`.

## E. Security and privacy

- Independent read-only scope review of the release branch: SRS v1.4 intact (version 1.4 on line 7), no v1.5 issued (the errata are drafts marked "Not issued"); payment defaults `none` in base, dev and prod and `fake` refused in production; `TEAM_CHECKOUT_ENABLED = False` with no environment override; accommodation intake seeded `CLOSED` and `payable.py` refuses every payment; `TF_PRIVACY_PURGE_ENABLED` defaults off; no secrets, keys or tokens found; `.env.example` holds placeholders only.
- RBAC rules unchanged: Admin-created staff, two active Admin accounts at most, Event Coordinators cannot manage Volunteers, wardens have no direct welfare-data access, sessions end server-side on the events listed in `docs/api/CONVENTIONS.md`.
- The Phase 4 security review (`docs/phase-4/PHASE-4-SECURITY-REVIEW.md`) found no critical or high issue; the **cash-record module and the challenge fee and reward logic have not had an independent security review**.
- Local machine paths (not secrets) remain in seven older planning documents; redaction is optional.
- Remaining approvals are the owner's and the institution's: privacy and retention sign-off, payment provider, SRS v1.5 errata, production hosting, domain, email provider and media storage.

## F. Payment gateway

Gateway selection, integration and activation are **excluded and remain pending**. No provider was chosen, no credentials were added, no real payment call exists. The automated tests use an in-process fake adapter that production refuses. Team checkout stays off.

## G. Team A setup

Short form (full text in `RUNNING.md`):

```bash
git clone https://github.com/leo-leo-691/techfiesta-backend.git && cd techfiesta-backend   # branch: main
bash scripts/test-isolated.sh serve                                  # terminal 1: database, Redis, worker, backend, demo data
cd admin-portal && npm ci && npm run dev                             # terminal 2: http://127.0.0.1:5173
cd frontend && npm ci && echo "VITE_API=1" > .env.development.local && npm run dev   # terminal 3: http://localhost:5174
cat .test-runs/<run>/demo-credentials.txt                            # per-run, test-only password
```

Needs Docker Desktop, Git Bash (Windows), Python 3.12 with uv, Node 20 or newer. A persistent development database, migrations and environment variables are in `RUNNING.md` and `ENVIRONMENT.md`. Test commands are in `RUNNING.md` section 4. The demonstration tour is in `DEMO.md`. No password is stored in the repository.

## H. Remaining work

| Category | Items |
|---|---|
| Payment gateway (excluded) | provider choice, adapter, webhook secrets, reconciliation against a live gateway, paid registration, team checkout, paid accommodation |
| Team A / minor | online registration flow, participant screens, sponsors and speakers, `frontend` tests, `/api` rewrite for the host, current social links |
| External approvals | SRS v1.5 errata, acceptance of the 129 exceptions, privacy and retention sign-off, F2/F6/F7 values, named-person accept/remove rule, winner-reward rounding, campus list |
| Production readiness | hosting and cookie layout (OD-04), email provider (OD-02), media storage (OD-03), production database and backups, monitoring, independent security review of cash records and challenge logic, load test, restore drill, production purge approval |

Passing demonstration tests does not make the system production-ready.
