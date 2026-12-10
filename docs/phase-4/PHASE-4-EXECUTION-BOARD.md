# Phase 4 execution board (accelerated parallel execution, SD-117)

**Opened 2026-12-10, about 17:10 IST.** Target: every remaining slice and the closure report by 11 December 2026; hard stop before Phase 5. The coordinator updates this board at each checkpoint; a slice is "done" only with its slice record, verification evidence and a local commit.

## 1. Verified inventory (from the repository, 2026-12-10 17:05)

- **Branch** `phase-4/business-modules`, HEAD `7869c57`. Nothing pushed; `main` untouched.
- **Matrix:** 133 Tested, 73 Partial, 446 Pending (652 requirements), including 4.4b's uncommitted work.
- **Working tree:** slice 4.4b uncommitted (37 modified, 32 untracked paths); `backend/tests/festival/test_identity_migrations.py` differs from its blob in line endings only and is never committed; `.claude/` is never committed.

| # | Slice | Status | Commit / evidence |
|---|---|---|---|
| 1 | 4.1 Festival configuration | Done | `4f68776`; `docs/phase-4/4.1-SLICE-RECORD.md` |
| 2 | 4.3 Event catalogue and lifecycle core | Done | `f596195`; 4.3 record |
| 3 | 4.15a Retention jobs | Done | `4fcc9d8`; 4.15a record |
| 4 | 4.7a Email template core | Done | `095328d`; 4.7a record |
| 5 | 4.2a Sponsors, speakers, FAQ, caching | Done | `79aa1c2`; 4.2a record |
| 6 | 4.2b Public event feed and schedule | Done | `e2b6a11`; 4.2b record |
| 7a | 4.4a Coin ledger core | Done | `7869c57`; 4.4a record |
| 7b | 4.4b Adjustments, approvals, reversals | Done | `e3e5562`; 4.4b record (main 4463/4463, race 188/188, walk 107/107; dev DB migrated) |
| 8 | 4.5 Payments core | **Plan written** (16 FR / 6 AT; 6 Tested + 10 Partial at close); combined plan review running | `docs/phase-4/4.5-PAYMENTS-CP0-PLAN.md` |
| 9 | 4.6a Checkout and capacity reservation | Planning (wave 1) | — |
| 22 | 4.10 Predictions | **Plan written** (23 FR / 17 AT; 18 Tested + 5 Partial at close; additive `Session.bonus()` + `ledger.0005`; needs 4.4b committed); combined plan review running | `docs/phase-4/4.10-PREDICTIONS-CP0-PLAN.md` |
| 24 | 4.12 Redemption, inventory, vendors | Planning (wave 1) | — |
| — | 4.6b, 4.6c, 4.6d, 4.6e, 4.6f, 4.7b, 4.8a–e, 4.9, 4.11a, 4.11b, 4.13, 4.14a, 4.14b, 4.15b | Not started | — |

## 2. Dependency graph (TD-23; arrows mean "needs")

```
done: 4.1, 4.3, 4.15a, 4.7a, 4.2a, 4.2b, 4.4a          finishing: 4.4b (needs 4.4a)
wave 1 (deps met now):   4.5 <- 4.1      4.6a <- 4.3      4.10 <- 4.4, 4.3      4.12 <- 4.4
wave 2:                  4.6b <- 4.4, 4.5, 4.6a, 4.7a      4.11a <- 4.4, 4.5, 4.7a      4.13 <- 4.5, 4.7a
wave 3:                  4.6c <- 4.6b      4.6e <- 4.6b      4.7b <- 4.7a, 4.6b      4.8a <- 4.6b, 4.4
                         4.11b <- 4.11a, 4.12
wave 4:                  4.6d <- 4.6c      4.8b..4.8e <- 4.8a (in order)
wave 5:                  4.6f <- 4.6d      4.9 <- 4.8c, 4.8e
wave 6:                  4.14a <- 4.6f, 4.8c, 4.12      then 4.14b <- all      then 4.15b <- 4.14b
critical path:           4.5 + 4.6a -> 4.6b -> 4.6c -> 4.6d -> 4.6f -> 4.14a -> 4.14b -> 4.15b
                         (and 4.6b -> 4.8a -> 4.8b -> 4.8c -> 4.8d -> 4.8e -> 4.9)
```

## 3. Workstreams (agents) and the process per slice

| Workstream | Slices | Note |
|---|---|---|
| A Payments | 4.5, then 4.11a, 4.13 payments side | Provider-neutral; OD-01 only for live keys |
| B Registration | 4.6a, 4.6b | Capacity: no oversell (critical) |
| C Teams and roster | 4.6c to 4.6f, 4.6e | Owner: OD-13, OD-27, O-6, O-7, O-8 |
| D SideQuest | 4.8a to 4.8e | Owner: OD-16, OD-17, OD-20, OD-26; largest block (about 115 FR / 74 AT) |
| E Predictions, challenges | 4.10, 4.9 | Owner: OD-07, OD-09 |
| F Top-ups, redemption | 4.12, 4.11a, 4.11b | Owner: OD-06, OD-08 |
| G Announcements, accommodation, analytics | 4.7b, 4.13, 4.14a, 4.14b, 4.15b | Owner: OD-15, OD-19, O-9 |
| H Independent review | every plan and implementation | Combined adversarial, security and database review per slice |

**Per slice (unchanged rigour, SD-117 §5):** CP-0 plan → one combined plan review → owner questions batched → implementation (backend and portal in parallel) → first isolated run → one independent implementation review → fixes → final isolated run with the CP-1 migration round trip and the walk → browser check where screens change → development-database migration (SD-107) → slice record → local commit.

## 4. Shared-resource bottlenecks and how they are handled

| Resource | Constraint | Handling |
|---|---|---|
| Isolated test lanes | A full run takes 15–20 min | **Done (TD-55):** `TF_ISOLATED_LANE=0..7`; lane N has its own PostgreSQL (55433+10N), Redis (56380+10N), container names, walk port (18080+N), run label and tmpfs; the same safety checks. `serve` stays on lane 0. Lane assignment: 0 integration (the slice being finished), 1–5 one per slice in implementation, 6–7 spare |
| Shared registries | Every slice edits `config/urls.py`, settings, `capabilities.py`, `audit/actions.py`, `srs_trace.py`, the route registry, credential sweep, creation calls, `map.toml`, portal capability pins | Implementations run in separate git worktrees; the coordinator integrates in dependency order and merges these files by hand |
| Migration graph | Parallel slices add migrations to shared apps (`festival`, `ledger`) | Each slice's plan names its migrations; numbering is reconciled at integration |
| Browser checks | One serve stack (port 8000) and one Vite server | Serialised; short |

## 5. Owner-blocking decisions (to be batched once with recommendations)

| Decision | Blocks | Status |
|---|---|---|
| OD-01 payment gateway | live keys only | Open; 4.5 plan recommends Razorpay test keys now, live adapter in a follow-up slice; build proceeds with the fake adapter |
| 4.5 OQ-P1 reconciliation applying a missed webhook | 4.5 | Plan recommends: only when an Admin applies it (pending review) |
| 4.5 OQ-P2 capture arriving after expiry | 4.5 | Plan recommends: recorded and listed for Admin follow-up, never applied automatically (pending review) |
| 4.5 OQ-P3 payment stuck before the gateway | 4.5 | Plan recommends: may move straight to EXPIRED or CANCELLED (pending review) |
| OD-18 retry on FAILED; children on EXPIRED | 4.6a (expiry half), 4.6b (retry half) | Open |
| OD-13 team registration rows | 4.6a/4.6c | Open |
| OD-27 Coordinator roster powers | 4.6c | Open |
| O-6 roster intervention, O-7 event cancellation | 4.6d | Open |
| O-8 SETTLED trigger | 4.6f | Open |
| OD-07 prediction payout formula | 4.10 | Open; plan recommends (b) per-outcome bonus rate r: bonus = ceil(stake x r), stake returned in full |
| 4.10 OQ-P1 prediction holds vs FR-CFG-17 "unsettled holds"; B-18 no staking on own event | 4.10 | Plan recommends: prediction holds do not block finalisation (an open market blocks RESULTS_PENDING instead); B-18 prohibited by default (pending review) |
| OD-09 challenge fee forfeit cases; OD-10 deadline model | 4.9 | Open |
| OD-16, OD-17, OD-20, OD-26 SideQuest | 4.8 | Open |
| OD-06 coin groups; OD-08 sweep vs holds | 4.11b | Open |
| OD-15 gender values; OD-19 accommodation review | 4.13 | Open |
| O-9 SD-94 open items | 4.15b | Open |
| 4.2b K-3: registration open while a prerequisite is unannounced | 4.6a | Recorded for the batch |

## 6. Forecast (honest)

About 21 slices remain after 4.4b, roughly 330 requirements and 220 acceptance tests at TD-23's estimates. Each slice so far has needed two to four hours end to end, of which the serial test lane and review rounds are the floor. With four to six slices in flight and parallel test lanes, the realistic output by the end of 11 December is the financial and registration critical path (4.4b, 4.5, 4.6a, 4.6b, 4.10, 4.12, 4.11a) and part of wave 3, not all 21 slices. SideQuest (4.8a–e, about a third of the remaining scope) and everything downstream of 4.6f cannot responsibly be completed by the deadline. The closure report will list every unfinished slice with its exact state; nothing is marked done without evidence.

## 6a. Dean demonstration (owner directive, 2026-12-10 17:43 IST; deadline 23:45 IST) — TOP PRIORITY

Phase 4 slice work is paused (no new slices tonight); the four wave-1 plans and two plan reviews are parked in `docs/phase-4/PARKED-PLAN-REVIEWS-2026-12-10.md`. 4.4b is finished because it was in final verification and its coins screens are part of the demo.

| Agent | Work | Files owned | State |
|---|---|---|---|
| A/C frontend | Live dashboard on Home, demo banner, product name | `admin-portal/src/pages/Home.tsx`, `pages/dashboard/*`, `api/dashboard.ts`, `components/AppShell.*` | Done (786 vitest reported); coordinator fixed the public festival name for non-Admin roles |
| B backend | 4.4b review fixes | `backend/apps/ledger/*`, ledger tests, `tests_committed/*` | Done; final run lane 1 in progress, walk + CP-1 lane 2 PASS (107/107) |
| D demo environment | `scripts/seed_demo_content.py` (seed through the real API) | that file | Done; ran clean on the live stack; wiring into `serve` by the coordinator |
| E testing | Real-browser walkthrough, suites | — | Coordinator: dashboard, events, event details, festival write + audit, coins lookup verified |
| F+H review | Security and adversarial review of the demo changes | read-only | Running |
| G demo preparation | Startup steps, accounts, script, limitations | `docs/demo/` | Coordinator, after the fresh-stack rehearsal |

## 7. Log

| Time (IST) | Event |
|---|---|
| 12-10 17:05 | SD-117 received; inventory verified; wave-1 plans launched (4.5, 4.6a, 4.10, 4.12) |
| 12-10 17:12 | 4.4b fixes reported by the backend agent: AT-RBAC-14 TRUNCATE group, `verify.py` jsonb text values, race-file settings leakage (seven 4.1 races), race 10, L-4. Not yet re-run |
| 12-10 17:13 | Parallel lanes proved: lane 0 full 4.4b run (`20261210T171306-bcd56d`, 55433/56380) and lane 1 subset (`20261210T171307-b245e2`, 55443/56390, 69/69 passed) ran at the same time; lane 1 removed only its own containers while lane 0's stayed up |
| 12-10 17:15 | 4.4b combined implementation review (H with B and C lenses) launched alongside the final run |
| 12-10 17:25 | 4.4b review: ACCEPT AFTER FIXES (no High; M-1 race 10 inverted against M-2; L-1 to L-5; nits). Backend fixes sent to the implementer (writes held until lane 0 frees the files); portal nits fixed by the coordinator (41 coins tests) |
| 12-10 18:20 | 4.4b final run `20261210T174824-03bca4`: main 4463/4463, race 188/188; walk + CP-1 `20261210T174827-a758d2` 107/107. Dev DB migrated (SD-107). Committed `e3e5562` (SD-118 local commit) |
| 12-10 18:40 | Dean demo: dashboard, seed through the real API (15 confirmed TechFiesta'27 events), serve wiring, runbook `docs/demo/DEAN-DEMO-2026-12-11.md`; portal 789/789; walk 107/107 after the wiring. Team A fork prepared on `team-b-integration` (see its `docs/team-b-integration/`) |
| 12-10 17:42 | 4.10 plan delivered; combined plan review launched. Migration numbering to reconcile at integration: 4.5 festival.0006, 4.6a festival.0007, 4.10 ledger.0005 |
| 12-10 17:41 | 4.4b run `20261210T171306-bcd56d` (lane 0, first-round fixes): main 4441/4441, race 188/188 (the seven 4.1 races green again), static OK; 27 min under load. Review fixes still to apply; final run = `all` on lane 0 + `walk` with CP-1 on lane 1 |
| 12-10 17:36 | 4.5 plan delivered; combined plan review launched. Lane-0 main suite slower than usual (23 min and counting) under parallel load |
