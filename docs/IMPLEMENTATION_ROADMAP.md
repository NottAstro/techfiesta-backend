# Implementation Roadmap — Phases 1–7 (proposed)

> **Proposed, not started.** Phase 0 (this analysis) is the only phase executed so far. **Each phase below starts only after its own plan has been written and approved by the Team B lead.** Coverage is stated as SRS sections, requirement prefixes and acceptance-test (AT) ranges. The traceability matrix is the authoritative per-requirement list.

> **Status update (2026-12-09, late night):** Phase 2 closed (CP-Z signed, SD-101). Phase 3 accepted (SD-105). Phase 4 in progress on `phase-4/business-modules`: **slices 4.1 (festival configuration), 4.3 (event catalogue and lifecycle core), 4.15a (retention jobs), 4.7a (email template core), 4.2a (sponsors, speakers, FAQ, public-content caching), 4.2b (public event feed and schedule) and 4.4a (coin ledger core; 2026-12-10) implemented and verified** (isolated suites, live walk, real browser, independent and adversarial reviews, development-database migrations under SD-107; records in `docs/phase-4/`). Next: 4.4b (manual adjustments, approvals, reversals; its own CP-0), then 4.5, 4.6a in the TD-23 order. The status lines below are kept as written earlier the same day.
>
> *(Earlier the same night:)* Phase 4 in progress: slice 4.1 implemented and verified; slice 4.3 next.
>
> **Status update (2026-12-09):** Phases 0–1 accepted. Phase 2 functionally complete, fix batch done, **CP-Z pending the owner's sign-off** (acceptance package §19). Phase 3 (Admin Portal, P3-A to P3-E) built and committed, exit checks pending. Phase 4 planned (revised slice plan below, TD-23); **no Phase 4 code before CP-Z** (SD-100 (4)). Technical decisions are delegated to the team (SD-99) and recorded as TD-nn in `OPEN_DECISIONS.md` §F.

**Conventions for every phase**
- A local feature branch per phase. Small commits. Tests green before every commit. No push, merge to `main`, deployment or paid resource without explicit approval.
- **Definition of done for a requirement:** implemented, tested (a test named after its AT, or an engineering test where the matrix says `No SRS AT`), and visible as `Tested` in a freshly rendered matrix.
- **Phase close:** a milestone report (Completed / Requirements covered / Files / Database / API / Tests with real output / Security / Remaining / Next), with each item labelled Implemented, Tested, Verified, Pending or Blocked.

## Prerequisites before Phase 1

| Item | Owner | Reference |
|---|---|---|
| Approve or amend the Phase 0 pack, especially the TB-xx recommendations | Team B lead | **Done** — TB-37, TB-50, TB-57 approved (OPEN_DECISIONS §C.0) |
| Start the Docker Desktop engine | Team B lead | **Done** (SD-01) |
| Python 3.13 via `uv python install 3.13`, or accept 3.12 | Team B lead | **Done** — 3.12 (OD-23, SD-08) |
| Answer OD-11 and OD-12 before Phase 2 planning (staff creation scope; sign-in policy) | Owner | OPEN_DECISIONS §A |

---

## Phase 1 — Backend foundation

> **Status: implemented on `phase-1/foundation`, accepted (CP-2).**
> - **Scope as approved:** the audit foundation, server-side sessions and the security-state middleware were *designed* in Phase 1 (`design/SECURITY_ARCHITECTURE.md`) and move to Phase 2 for implementation (SD-06).
> - **Additions** (designs only): transactional-outbox and locking designs (`design/RELIABILITY_AND_LOCKING.md`, proposals TB-65/TB-66) and the integration contract v0 (`api/CONVENTIONS.md`).

- **Objective:** a Django 5.2 project that starts, connects to PostgreSQL 17 and has the conventions every module will use.
- **Blocked by:** Docker engine running; OD-23.
- **Deliverables:**
  - `backend/` uv project, split settings, environment-based configuration with `.env.example`.
  - Docker Compose for PostgreSQL and Redis.
  - Two database roles (TB-50).
  - Celery wiring.
  - Logging with redaction.
  - Error envelope and exception handler (FR-API-4, FR-API-5, TB-37, TB-41).
  - Pagination (FR-API-7) and a health endpoint.
  - The custom Account model in place before the first migration (SRS_ANALYSIS §7 item 1).
  - The pytest foundation against real PostgreSQL (TB-63).
  - Wiring `srs_trace.py check` into the test run.
- **Coverage:** FR-API-1, 4, 5, 7, 8, 9 (conventions); NFR-SEC-4, 5; FR-SYS-3.
- **Exit:** the server runs; migrations apply as the owner role; the test suite passes; `check --deploy` is clean for production settings.

## Phase 2 — Authentication, accounts, RBAC, audit, security states

> **Status: in progress on `phase-2/identity-security`; plan approved at CP-0 (2026-12-06).** Phase 1 was approved at CP-2 the same day.
> - **Decided for this phase:** OD-11, OD-12 and OD-28–OD-32. TB approvals and interpretations are in `OPEN_DECISIONS.md` (§C.0, §E, SD-10–SD-13).
> - **Proposals:** the deliverables below name proposals by number; only those approved in §C.0 are built. TB-49 is approved on the condition that corrections are compensating `audit.correction` entries.
> - **Still open, not blocking:** OD-14 (campus list, owner to supply), OD-02, OD-03, OD-04, OD-15.
> - **Progress (2026-12-08):** Tasks 0–3 committed (`847fb22`, `cd4fb48`, `fa0910b`, `f8bd108`). Tasks 4–8 **accepted** at the consolidated milestone review (SD-45; record in `docs/phase-2/PROGRESS-LOG-TASKS-4-8.md`), not yet committed. Task 9 **accepted** at its final review (2026-12-08; SD-65 to SD-69, including the SD-62 fix; `docs/phase-2/TASK-9-IMPLEMENTATION-PLAN.md`), not yet committed. Task 10: CP-0 approved (D-1 to D-11, recorded as SD-70 to SD-80); T10-A to T10-E implemented, and the T10-D remediation (SD-81 to SD-87) implemented and reviewed, all uncommitted; Task 10 acceptance pending. Task 11 blocked by OD-33 and OD-34. Tasks 12–15 not started.
> - **Progress (2026-12-09, autonomous run):** Tasks 10–15 done. Task 10 is committee-recommended; Tasks 11–14 are committee-accepted with conditions. The suite stands at 1690 passed plus 59 committed races. Phase 2 is **functionally complete; CP-Z owner sign-off pending** (`docs/phase-2/PHASE-2-CLOSE-REPORT.md`). Everything from Task 4 on is uncommitted.
> - **Progress (2026-12-09, evening):** local commits `e399a3a` (Tasks 4–15 + remediation), `6a9174f` (Admin Portal), `47d15ae` (CI), `d449664` (isolated test and runtime-walk scripts), then the fix batch (TD-07 to TD-26: SD-98 durable OTP lockout with B-01, AUD-17/20/21/28/29/30/32, SD-96, SD-97 server side, B-02, OD-41, N-9, M-1, test fixes). Isolated runs: see the acceptance package §19. Gate Z-4: development database checks passed; runtime walk 34/34 on an isolated live stack (TD-03). Exit note: the full-scope ATs carried to Phase 4 (AT-ACC-01, 10, 13, 17; AT-RBAC-10, 20; AT-SEC-01, 06, 08) are listed in §19 of the package.

- **Objective:** the complete identity and access layer, including the security-critical behaviours of SRS §2.5 and §6.2.3.
- **Blocked by:** OD-11, OD-12, OD-14 (seed data only), OD-04 (cookie domain for Team A; dev unaffected), OD-02 and OD-03 (production only).
- **Deliverables:**
  - Account lifecycle: NMIMS and external signup with OTP-first, approval queue, private ID upload.
  - Login, logout and `/me`.
  - Server-side sessions with destructive invalidation (TB-10, TB-51).
  - The single security-state gate plus the URL-walk test.
  - Staff setup link, temporary password, forced reset and first-Admin bootstrap (TB-52).
  - Password reset with enumeration resistance.
  - Permission catalogue and grants.
  - The audit log, append-only (TB-49).
  - Rate limiting.
  - Email infrastructure with credentials minted in the worker (TB-47).
- **Coverage:** §2 (FR-RBAC-1–16 incl. 3a–3d, 14a–14t); NFR-SEC-1–3, 8–10; §3.4 (FR-AUD-1–5); FR-TEAM-1–19, 50–52, 15a–15o; FR-DATA-25–30; FR-API-11, 12 and the §15.2 endpoints.
- **Acceptance tests:**
  - AT-ACC-01–56, except AT-ACC-13 (payments) and the register/earn/spend half of AT-ACC-17.
  - AT-RBAC-01, 10, 11, 15, 16, 17, 20.
  - AT-AUD-02, 04 for identity events.
  - AT-SEC-01, 05, 06, 07, 08 where applicable.
- **Exit:** every listed AT passes, the security-critical ones (AT-ACC-46–54) included, verified by calling the API directly.
- **Checkpoint:** the auth contract is published to Team A (FR-API-31 critical path item 11).

## Phase 3 — Admin Portal foundation (SD-02)

- **Objective:** the React + TypeScript + Vite SPA shell that later modules plug into.
- **Blocked by:** Phase 2.
- **Progress (2026-12-09):** started under committee ruling C-22, bounded: frontend only, and Phase 2 stays formally open until CP-Z. Plan: `docs/phase-3/PHASE-3-IMPLEMENTATION-PLAN.md`. P3-A (scaffold, API client, auth) and P3-B (credential flows, shell, My activity) are committee-accepted; P3-C is in progress.
- **Progress (2026-12-09, evening):** P3-A to P3-E committee-accepted and committed (`6a9174f`; vitest 470/470, build 304 kB). Remaining for the Phase 3 exit: the live seven-role demo on desktop and phone; manual Chrome and screen-reader checks (AUD-05/06/22); hiding self-actions on the Admin's own row using `is_self` (SD-97); reason helper text (SD-93); the in-authority staff lookup for SideQuest Managers (N-8).
- **Completion (2026-12-09, late evening):** P3-F done on `phase-3/admin-portal` (self-action hiding, reason guidance, N-8 staff lookup, layout fix). Exit criterion verified in a real browser (seven roles, setup through the emailed link, 360 px and 1,024 px), AUD-05/06/22 closed in Chrome. Vitest 494/494; backend 1,940 + 67. **Phase 3 accepted by the owner (SD-105)** (`docs/phase-3/PHASE-3-COMPLETION-RECORD.md`). Open manual check: a real screen-reader pass.
- **Deliverables:**
  - Login and the forced-password-change flow (driven by `/me`).
  - Role-aware navigation.
  - Layout, plus table, form, dialog and toast components.
  - An API client with CSRF handling.
  - Loading, empty and error states.
  - Mobile-first staff layout with a camera QR component and manual-entry fallback (FR-API-31a, 31b).
  - Staff account management screens.
  - Grants view (FR-RBAC-3d) and approval queue (FR-TEAM-11).
- **Coverage:** FR-SYS-2; FR-RBAC-3d UI; FR-TEAM-11 UI; FR-API-31a, 31b (components).
- **Exit:** a staff member can sign in, complete setup and see only their role's modules, on desktop and phone.

## Phase 4 — Business modules (dependency order)

> **Superseded ordering (2026-12-09, TD-23).** The table below is the original Phase 4 plan, kept for history. The adopted sequence is the **revised slice plan** at the end of this section: content 4.2 is split around events, 4.6 and 4.8 are split into reviewable sub-slices, email templates come before registration, the event lifecycle tail and the NFR-PRIV-3 retention and purge work have owning slices, and the expiry cut-off moves into the ledger core.

Each slice delivers models, migrations, services, APIs, capabilities, portal screens and tests together. Each slice gets its own approved plan.

| Slice | Scope | Blocked by | Coverage (requirements / ATs) |
|---|---|---|---|
| 4.1 Festival configuration | Calendar, days, platform settings with versioning, campus and category lists | OD-14 | FR-SYS-4–6; FR-CFG-12–15; FR-API-16, 17 · AT-CFG-02, 03, 07 |
| 4.2 Content and public API | Events feed, schedule, sponsors, speakers, FAQ, announcements (display); caching and ETags | 4.1 | FR-CNT-1–5, 17–26; FR-API-10, 13–19; NFR-API-1 · AT-CNT-08–12 |
| 4.3 Events | Exhibits, events, slots, eligibility, lifecycle, staff assignment, results submission | 4.1 | FR-CFG-1–11, 16–18; FR-RBAC-6; FR-REG-38–39 · AT-CFG-01, 04, 08; AT-RBAC-02 |
| 4.4 Coin ledger core | Ledger, holds, balances, manual adjustments and approvals, reversals, idempotency | **OD-05** | §3.3 (FR-LDG-1–20, 19a); FR-RBAC-4, 5; FR-DATA-5–8 · AT-PAY-07–18; AT-RBAC-04, 12, 14 |
| 4.5 Payments | Provider-neutral adapter, fake gateway, webhooks, timeouts, reconciliation base | OD-01 (live only) | §3.1–3.2 (FR-PAY-1–11, 3a–3f); FR-API-6, 23, 24 · AT-PAY-01–06, 19–22 |
| 4.6 Orders, registrations, teams, QR, check-in | Combined checkout, capacity reservation, confirmation, teams and invitations, roster lock, QR, attendance, cancellation, finalisation and winner rewards | **OD-13, OD-18, OD-27** | §5, §6.4–6.8; FR-API-19a–22 · AT-REG-01–22 (incl. 03a–03k); AT-TEAM-01–20; AT-PAY-23–26; AT-ACC-13, 17; AT-CFG-05, 09, 10; AT-API-01, 02 (check-in) |
| 4.7 Notifications and announcements | Admin-editable templates, announcement delivery, preferences | 4.2, 4.6 | FR-CNT-6–16 · AT-CNT-01–07 |
| 4.8 SideQuest | Terminals, lab sessions, check-in, attempts, Excel import, validation, review, flags, rewards, Mystery Quest, leaderboards | **OD-16, OD-17, OD-20, OD-26** | §7 (FR-SQ-*); FR-SYS-9–11; FR-RBAC-8–12 · AT-SQ-01–53; AT-RBAC-03, 06–09, 18, 19; AT-SYS-01; AT-CFG-11; AT-API-01, 02 (lab) |
| 4.9 Challenges | Pools, approval, assignment, acceptance fee, completion, rewards | **OD-09, OD-10**, OD-20 | §8 (FR-CHL-*) · AT-CHL-01–24 |
| 4.10 Predictions | Markets, stakes, settlement, void | **OD-07** | §9 (FR-PRD-*) · AT-PRD-01–17 |
| 4.11 Top-ups and expiry | Conversion rate, top-up flow, disclosure, stock-aware guard, expiry sweep | **OD-06, OD-08** | §10 (FR-TOP-*) · AT-TOP-01–18; AT-RBAC-05; AT-CFG-06 |
| 4.12 Redemption and vendors | Vendor QR, hold-and-code flow, inventory, settlement | 4.4 | §11 (FR-RDM-*) · AT-RDM-01–20; AT-RBAC-13; AT-API-01, 02 (redemption) |
| 4.13 Accommodation | Settings, applications, capacity holds, payment, warden export | **OD-15, OD-19** | §12 (FR-ACM-*) · AT-ACM-01–18 |
| 4.14 Analytics, reconciliation, exports | Dashboard, funnels, oversight, circulation, reconciliation, close-out, exports | all above | §14 (FR-ANL-*, NFR-ANL-1); FR-AUD-6; FR-SEC-2, 3 · AT-ANL-01–09; AT-AUD-01, 03, 05; AT-SEC-09 |

**Revised slice plan (TD-23, adopted 2026-12-09; execution order).** Sizes are approximate (FR/AT). Owner-blocking items are business rules only; everything else is a technical decision (SD-99).

| # | Slice (was) | Scope | Depends on | Owner-blocking | FR/AT |
|---|---|---|---|---|---|
| 1 | 4.1 Festival configuration (+FR-CNT-4/5) | §1.5, §4.5, §13.2; FR-SYS-4–6, FR-CFG-12–15, FR-API-16/17 | CP-Z | O-1 (pending sessions on public pages, DP-12); OD-14 data | 11/3 |
| 2 | 4.3 Event catalogue and lifecycle core | §4.1–4.4, §4.6 to LIVE; FR-CFG-1–11, 16–17 (blocker registry), FR-RBAC-6, FR-RBAC-3c event scope; *(E-27)* FR-API-19, AT-CNT-12 | 4.1 | O-2 (Coordinator edit scope), O-3 (lifecycle triggers) | ~~18/4~~ 18/5 |
| 3 | 4.15a Retention jobs (new) | NFR-PRIV-3 part: SD-90 (30 days), SD-92 (90 days) | CP-Z | SD-90/92 readings | 1/0 |
| 4 | 4.7a Email template core (from 4.7) | §13.4: FR-CNT-12–15 | CP-Z | — | 4/2 |
| 5 | 4.2a Sponsors, speakers, FAQ, cache (from 4.2) | §13.1, 13.5–13.7; FR-CNT-1–3, 17–26; FR-API-10 | 4.1 | — | 15/2 |
| 6 | 4.2b Event feed and schedule (from 4.2) | §15.3: FR-API-13, 14, 18 (FR-API-15 completes in 4.6a); ~~19~~ *(FR-API-19 and AT-CNT-12 moved to 4.3 with the Admin confirmation, 4.3 plan E-27)* | 4.3, 4.2a | — | ~~6/4~~ 5/3 |
| 7 | 4.4 Ledger core (+ FR-TOP-17, 19–21 cut-off) | §3.3; FR-LDG-1–20; FR-DATA-5–8; TD-22 timeouts and retry | 4.1 | OD-05; O-5 (approval threshold) | 37/16 |
| 8 | 4.5 Payments core | §3.1–3.2; FR-PAY-1–11; FR-API-6, 23, 24 | 4.1 | OD-01 (live keys only) | 14/6 |
| 9 | 4.6a Checkout validation and capacity reservation | §5.1–5.2, 5.2a to AWAITING_PAYMENT, §5.4 | 4.3 | OD-18 (expiry half) | 35/21 |
| 10 | 4.6b Payment confirmation, Base Coins, QR issue | §5.2a PAID/FAILED, §5.3, §5.5, §5.6 | 4.4, 4.5, 4.6a, 4.7a | OD-18 (retry half) | 21/9 |
| 11 | 4.6c Teams, lookup, invitations | §6.4–6.6, 6.8, 6.9; FR-TEAM-20–39, 46–52 | 4.6b; SD-98 (done) | OD-13, OD-27 | 32/23 |
| 12 | 4.6d Roster lock, VOID, Admin cancellation | §6.7, §5.8 | 4.6c | O-6 (roster intervention), O-7 (event cancellation) | 12/9 |
| 13 | 4.6e Check-in and attendance | §5.7; FR-API-31a/31b | 4.6b, Phase 3 QR component | — | 11/2 |
| 14 | 4.6f Results, finalisation, settlement | §5.9; RESULTS_PENDING→ADMIN_FINALIZED→SETTLED | 4.6d | O-8 (SETTLED trigger) | 8/1 |
| 15 | 4.7b Announcements and preferences | §13.3; FR-CNT-6–11, 16 | 4.7a, 4.6b | — | 7/4 |
| 16–20 | 4.8a–e SideQuest: lab operations; import and validation; flags, review, rewards; leaderboards and settlement; Mystery Quest | §7 | 4.6b, 4.4 | OD-16, OD-17, OD-20, OD-26 | 115/74 |
| 21 | 4.9 Challenges | §8 | 4.8c, 4.8e | OD-09 | 40/24 |
| 22 | 4.10 Predictions | §9 | 4.4, 4.3 | OD-07 | 22/17 |
| 23 | 4.11a Top-up purchase | §10.1–10.3, 10.5 | 4.4, 4.5, 4.7a | (OD-05) | 21/15 |
| 24 | 4.12 Redemption, inventory, vendors | §11 | 4.4; SD-98 (done) | — | 32/26 |
| 25 | 4.11b Expiry sweep and stock guard | FR-TOP-6a–c, 18, 20 | 4.11a, 4.12 | OD-06, OD-08 | 6/6 |
| 26 | 4.13 Accommodation | §12 | 4.5, 4.7a | OD-15, OD-19 | 30/18 |
| 27 | 4.14a Dashboard, funnels, oversight, circulation | §14.1–14.4 | 4.6f, 4.8c, 4.12 | — | 18/8 |
| 28 | 4.14b Reconciliation, close-out, exports | §14.5–14.6 | all above | — | 10/11 |
| 29 | 4.15b Export and purge (new) | NFR-PRIV-3; SD-91, SD-94 | 4.14b | O-9 (SD-94 open items) | 1/0 |

Lifecycle ownership: LIVE is built in 4.3 and consumed by check-in (4.6e); RESULTS_PENDING to SETTLED is built in 4.6f and consumed by close-out (4.14b); the FR-CFG-17 blocker registry is built in 4.3 and filled by 4.6c, 4.8c, 4.10 and 4.12. The FR-API-31 critical path (Team A items 1, 2, 3, 10) completes with 4.6c.

**Exit for Phase 4:** every AT in each slice passes, and each slice's `No SRS AT` requirements have engineering tests.

## Phase 5 — Team A integration

- **Objective:** Team A can integrate without guessing.
- **Blocked by:** OD-04; Phase 2 for auth, 4.2 for content and 4.6 for registration.
- **Deliverables:**
  - Published OpenAPI document.
  - Auth contract with examples and the error-code reference.
  - An integration environment with safe sample data and test accounts.
  - Coordination on the §15.7 changes (critical path: items 1, 2, 3, 10 — FR-API-31).
- **Exit:** Team A's registration flow works end to end against the real API.

## Phase 6 — Testing and security hardening

- **Objective:** evidence that the whole build meets the SRS.
- **Deliverables:**
  - Every §17 AT green.
  - Engineering tests for every `No SRS AT` requirement.
  - Concurrency, webhook-replay and privilege tests re-run.
  - Load test at the confirmed scale with the five spike points (AT-SYS-02–06).
  - Cross-cutting security ATs across every endpoint: AT-SEC-02 (server-side re-validation), AT-SEC-03 (injection), AT-SEC-04 (output escaping).
  - Security review against NFR-SEC-5–10 and FR-SEC-1–3.
  - Permission matrix verified cell by cell.
- **Exit:** the §18.4 pre-launch verification list is satisfied, apart from items that need production infrastructure.

## Phase 7 — Deployment preparation (no deployment without authorisation)

- **Objective:** everything needed to deploy to DigitalOcean Bangalore (A-78), ready for an authorised go-live.
- **Blocked by:** OD-22; OD-01 (live keys), OD-02, OD-03.
- **Deliverables:**
  - Production configuration and secrets management.
  - HTTPS.
  - Static and media handling.
  - Celery and Redis in production.
  - Backups with a tested restore.
  - Monitoring and alerting.
  - Deployment and rollback runbooks (FR-SYS-7, FR-SYS-8).
  - The §18.3 configuration checklist.
- **Exit:** a staging deployment *plan* is approved. Provisioning, spending and the live deploy each need separate explicit authorisation.

---

## Critical path summary

```
Phase 0 (done) → [OD-11, OD-12 answered] → Phase 1 → Phase 2 ──► Team A auth integration
                                                        │
                                                        ▼
                                Phase 3 ──► 4.1 → 4.2 → 4.3 → [OD-05] 4.4 → 4.5 → [OD-13/18/27] 4.6 ──► Team A registration (FR-API-31)
                                                                                     │
                                       4.7 ◄─────────────────────────────────────────┤
                                       [OD-16/17/20/26] 4.8 → [OD-09/10] 4.9          │
                                       [OD-07] 4.10 · [OD-06/08] 4.11 · 4.12 · [OD-15/19] 4.13
                                                                                     ▼
                                                                    4.14 → Phase 6 → Phase 7
```

The owner decisions in brackets are the gating items. Answering OD-05, OD-13 and OD-16 early removes the largest design risks: ledger semantics, the team registration model, and the SideQuest approval path.
