# Phase 4 closure report

Written for: the festival owner (President) deciding whether Phase 4 can be closed, and for the engineers and QA lead who must close what remains. Baseline reviewed: `int/final` at `afe5529`. Documentation only; nothing was changed in code, tests, SRS v1.4, schemas, branches or any deployment.

## 1. Executive summary

- **The engineering baseline is verified.** All planned Phase 4 slices are built and integrated except the live payment gateway, which the owner excluded. The automated gates passed on `afe5529` (section 2).
- **Passing gates does not close Phase 4.** The gates prove the code does what its tests say. They do not prove production readiness, and 129 SRS requirements still lack complete acceptance evidence.
- **Of the 129:** 5 fully tested, 77 partly tested, 32 implemented with no mapped acceptance evidence, 1 partly implemented, 5 external, 9 cannot be verified until an external dependency exists, none not implemented.
- **High risk:** 37 of the 129 are High risk; 36 are not yet closed. Nothing is Critical.
- **Not ready for go-live.** The blockers are in section 6 and in `PHASE-4-GO-LIVE-READINESS.md`.
- **Recommendation: conditionally ready to close the engineering build; not ready to close Phase 4 or to go live.** Conditions are in section 8.

## 2. Final gate results at `afe5529`

| Gate | Result |
|---|---|
| Static (ruff, format, srs_trace check) | Pass |
| Main suite | 8390 tests: 8387 passed, 0 failed, 3 skipped |
| Race suite | 496 tests: 495 passed, 0 failed, 1 skipped |
| End-to-end walk | "ALL STEPS PASSED", 687 PASS lines, 0 FAIL |
| Portal typecheck | Pass |
| Portal tests | 1322 passed (85 files) |
| Portal build and bundle check | Pass |

The data is synthetic. Earlier in this wave a run on `5875812` failed one test (`test_models_and_migrations_are_in_sync`): a migration listed one check constraint in a different order from the model. It was fixed in `afe5529` and the full gates then passed. The 3 main skips and 1 race skip are unchanged from earlier green runs; their reasons were not re-examined in this review.

Branches: `int/final` and `wip/p4-413e` at `afe5529` (pushed); `main` at `e14d315` (untouched).

## 3. Implementation status

- **Built and integrated:** festival configuration, registration and teams, check-in, SideQuest and Mystery Quest, challenges, redemption and vendors, predictions, top-ups and expiry, accommodation (free, per-gender capacity, warden export, emergency sheet), account recovery, analytics and close-out, privacy export and gated purge, scoped roles, and the accommodation cash record (slice 4.13e).
- **Deliberately off:** live payments (no gateway chosen), team checkout (`TEAM_CHECKOUT_ENABLED = False`), accommodation intake (closed until configured and authorised), production purge (`TF_PRIVACY_PURGE_ENABLED` unset).
- **Requirement matrix:** 652 requirements: 523 tested, 93 partial, 36 pending. The 129 are reviewed individually in `PHASE-4-OWNER-FRIENDLY-129-REQUIREMENTS.md`.

## 4. Outstanding requirements

- **Needs work before go-live (40):** 36 High-risk and 4 Medium. Grouped (each ID appears once; full table in Appendix A): Payment gateway (sandbox end-to-end): FR-CHL-19, FR-CHL-20, FR-CHL-21, FR-TOP-5, FR-PAY-4, FR-TEAM-46; Load and performance: NFR-SYS-2, NFR-SYS-2a, NFR-SYS-4, NFR-API-1; Production environment: NFR-SEC-5, NFR-SYS-1, FR-SYS-7, FR-SYS-8, FR-SYS-10; Phone scanning and manual fallback: FR-API-31a, FR-API-31b, FR-REG-32; Built, needing acceptance-test mapping or a closing test: FR-CHL-26, FR-CHL-27, FR-TEAM-9, FR-API-3, FR-API-27, FR-API-29, FR-DATA-12, FR-RDM-12a, FR-RBAC-4, FR-RBAC-5, FR-RBAC-6, NFR-SEC-4, NFR-SEC-6, NFR-SEC-7, FR-ANL-13, FR-ANL-22, FR-LDG-8, FR-LDG-17, FR-CFG-13, FR-AUD-1, NFR-PRIV-1, NFR-PRIV-3.
- **Accept for Phase 4 (84):** recommendation only, pending the owner. Seven depend on the unapproved SRS v1.5 errata (FR-REG-16, 17, 41, FR-ACM-12, 12c, 13, 14).
- **External (5):** FR-SQ-27, FR-TEAM-47, FR-API-31, FR-SYS-12, FR-SYS-13.

## 5. Cross-cutting areas reviewed

- **Authentication and authorisation:** built and heavily tested (role walks, route registries, grants, scope). FR-API-3 lacks direct mapped evidence and is open.
- **Account recovery:** built; AT-ACC-15, 48, 52 pass; owner approved as a business decision; no penetration test.
- **Payments and refunds:** only a fake adapter; no live path. Refunds are outside the portal; finance and legal agreement not recorded.
- **Accommodation and welfare data:** intake closed; privacy approval reference not supplied; a participant can name other people on a booking and they are emailed, but accepting or removing oneself is not built (owner decision).
- **Cash records (4.13e):** 20 test functions (17 plus 3 race tests) cover collection, later collection, cancellation, correction, refund limits, NMIMS refusal, Admin-only access, database immutability and audit rows. The December security review predates this slice and did **not** inspect it.
- **Audit trails:** built; FR-AUD-1 (every category exercised) open; FR-AUD-2 fully tested.
- **Retention and deletion:** purge built and gated, off in production; 180-day floors enforced by the application only (no database check); log retention depends on hosting.
- **Team checkout:** off by owner instruction; end-to-end payment untested.
- **Challenge and reward calculations:** exactly-once and no-reward-after-failure are built with race tests but their acceptance tests are Partial. The security review did not inspect challenge fee and reward logic.
- **Data integrity:** database constraints exist for the main rules; several lack a directly mapped test (FR-DATA-2d, 11d, 12).

## 6. Risks and dependencies

| Risk or dependency | Effect | Owner |
|---|---|---|
| No load test at 300 concurrent users | Slowdown on registration day (NFR-SYS-2, 2a, 4, NFR-API-1) | Engineering |
| Payment gateway not chosen | No paid registrations, top-ups or paid challenges; real-gateway tests impossible | Owner, then engineering |
| Team A frontend outside this repository | Registration cannot work end to end until their critical-path items ship (FR-API-31) | Team A |
| Production environment not verified | HTTPS, HSTS, trusted proxy, rollback, migrations, backups all unproven | Engineering and hosting |
| Gate scanning on real phones untested | Gate queues (FR-API-31a) | Engineering and staff lead |
| No penetration test or dependency audit | Unknown vulnerabilities | Engineering and security |
| Privacy approval reference not supplied | Accommodation intake cannot open | Owner and institution |
| SRS v1.5 errata not approved | Seven accepted items stay conditional; AT-REG-06 contradicts the build | Owner |

## 7. Owner decisions still required

- Approve or reject the SRS v1.5 errata, point by point (see `PHASE-4-SRS-V1.5-ERRATA-REVIEW.md`); none is approved by this report.
- Accept or reject the exception list for the 129 (this report recommends, it does not decide).
- Choose a payment provider or confirm that Phase 4 goes live without paid features.
- Supply the F2, F6, F7 festival values (entered through the Admin Portal only).
- Supply the accommodation privacy approval reference; confirm the meaning of F4; decide named-person accept and remove; supply the warden number later.
- Decide winner-reward rounding (FR-REG-41) and whether rotation also applies to winner rewards.
- Authorise or refuse the merge to `main` (not done) and any deployment (not done).

## 8. Closure recommendation

**Conditionally ready for engineering closure. Not ready for go-live.**

Close the Phase 4 build only on these conditions, each recorded:
- the 36 open High-risk requirements are closed with evidence, or the owner accepts each in writing as a known risk (this report does not recommend accepting any High item merely to close the phase);
- the errata points are decided and the 129 exception list is accepted or amended by the owner;
- a load test, a gateway sandbox test (when a provider is chosen), a real-phone scan test and a production-settings check are done or formally scheduled;
- the 4.13e cash record receives the security review the December review could not give it;
- a penetration test and dependency audit are done or consciously deferred by the owner.

Phase 4 is **not** declared closed by this report.

## Appendix A. The 40 before-go-live items, reconciled across the three documents

The same set appears in the owner report (section 7 there), in this report (section 4) and in the go-live readiness document (its appendix). Counts agree: 40 = 36 High-risk + 4 Medium.

| Requirement | Risk | Group | Go-live checklist item |
|---|---|---|---|
| FR-CHL-19 | High | Payment gateway (sandbox end-to-end) | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| FR-CHL-20 | High | Payment gateway (sandbox end-to-end) | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| FR-CHL-21 | High | Payment gateway (sandbox end-to-end) | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| FR-TOP-5 | High | Payment gateway (sandbox end-to-end) | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| FR-PAY-4 | High | Payment gateway (sandbox end-to-end) | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| FR-TEAM-46 | High | Payment gateway (sandbox end-to-end) | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| NFR-SYS-2 | High | Load and performance | B. Load test, spike tests, p95 (Not started) |
| NFR-SYS-2a | High | Load and performance | B. Load test, spike tests, p95 (Not started) |
| NFR-SYS-4 | High | Load and performance | B. Load test, spike tests, p95 (Not started) |
| NFR-API-1 | High | Load and performance | B. Load test, spike tests, p95 (Not started) |
| NFR-SEC-5 | High | Production environment | C/D/E/F/I: HTTPS check (C), production environment (E), rollback rehearsal (F), forward-only migration runbook (D), manual fallback guide (I); all Not started |
| NFR-SYS-1 | Medium | Production environment | C/D/E/F/I: HTTPS check (C), production environment (E), rollback rehearsal (F), forward-only migration runbook (D), manual fallback guide (I); all Not started |
| FR-SYS-7 | Medium | Production environment | C/D/E/F/I: HTTPS check (C), production environment (E), rollback rehearsal (F), forward-only migration runbook (D), manual fallback guide (I); all Not started |
| FR-SYS-8 | Medium | Production environment | C/D/E/F/I: HTTPS check (C), production environment (E), rollback rehearsal (F), forward-only migration runbook (D), manual fallback guide (I); all Not started |
| FR-SYS-10 | Medium | Production environment | C/D/E/F/I: HTTPS check (C), production environment (E), rollback rehearsal (F), forward-only migration runbook (D), manual fallback guide (I); all Not started |
| FR-API-31a | High | Phone scanning and manual fallback | B. Real-phone scan test (Not started) and I. Manual fallback guide (Not started) |
| FR-API-31b | High | Phone scanning and manual fallback | B. Real-phone scan test (Not started) and I. Manual fallback guide (Not started) |
| FR-REG-32 | High | Phone scanning and manual fallback | B. Real-phone scan test (Not started) and I. Manual fallback guide (Not started) |
| FR-CHL-26 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-CHL-27 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-TEAM-9 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-API-3 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-API-27 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-API-29 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-DATA-12 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-RDM-12a | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-RBAC-4 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-RBAC-5 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-RBAC-6 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| NFR-SEC-4 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| NFR-SEC-6 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| NFR-SEC-7 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-ANL-13 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-ANL-22 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-LDG-8 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-LDG-17 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-CFG-13 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-AUD-1 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| NFR-PRIV-1 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| NFR-PRIV-3 | High | Built, needing acceptance-test mapping or a closing test | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |

## Appendix B. Five kinds of status, kept apart

- **Engineering implementation:** built and integrated at `afe5529`. Complete except the excluded gateway.
- **Test verification:** automated gates green; 129 requirements still lack complete acceptance evidence, 28 of them deliberately held Partial by the project's own traceability map.
- **Owner or business approval:** recorded decisions in the register (policy, retention, welfare, refunds, recovery, cash record, team reward cap). Not given: the errata, the 129 exception list, the merge to main, any deployment, payments, team checkout, accommodation intake, purge.
- **Institutional, finance or legal approval:** none recorded for refunds, accommodation privacy, purge, merchant agreement or data-protection review.
- **Production readiness:** not verified; no production environment exists.

