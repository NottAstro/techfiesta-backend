# Phase 4 go-live readiness

Written for: the owner, the engineering lead, QA, hosting and operations. Status as of the review of `afe5529` on 18 December 2026. This is an assessment, not an authorisation. Passing automated tests does not establish production readiness. Nothing here enables payments, team checkout, accommodation intake or purge, and nothing has been deployed.

**Status words:** Completed, In progress, Blocked, Not started, Requires owner decision, Requires external approval. "Not started" means no evidence of the work exists in the project documents reviewed.

## A. Engineering readiness

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| All planned slices built and integrated (except the gateway) | Completed | Handover and board; commit `afe5529` on `int/final` | Engineering |
| Open High-risk evidence gaps closed | In progress (36 open) | Closing tests or owner-signed risk acceptance for each | Engineering, owner |
| 129 exception list accepted | Requires owner decision | Owner decision on the review document | Owner |
| Merge to `main` | Requires owner decision | Explicit owner authorisation; not done | Owner |
| F2, F6, F7 festival values entered | Requires owner decision | Values entered in the Admin Portal | Owner |
| `challenges_live_since` marker set | Not started | Admin sets it; none assigned until set | Admin |

## B. Backend and frontend testing

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| Backend main, race and walk gates | Completed | Counts in the closure report, at `afe5529` | Engineering |
| Portal typecheck, tests, build, bundle | Completed | 1322 tests passed | Engineering |
| Load test at 300 concurrent users, spike tests, p95 under 300 ms | Not started | Test report against a production-like environment | Engineering |
| Real-phone camera QR scan test | Not started | Test notes on real volunteer phones | Engineering, staff lead |
| Gateway sandbox end-to-end test | Blocked | No provider chosen | Owner, then engineering |
| Browser and device matrix for the Admin Portal | Not started | No evidence found | QA |
| Dress rehearsal of SideQuest import with a hand-edited file | Not started | Rehearsal notes | SideQuest manager |
| Acceptance-test mapping and closing tests for the built High-risk and other items | In progress | One closing test or hold release per requirement: FR-CHL-26, FR-CHL-27, FR-TEAM-9, FR-API-3, FR-API-27, FR-API-29, FR-DATA-12, FR-RDM-12a, FR-RBAC-4, FR-RBAC-5, FR-RBAC-6, NFR-SEC-4, NFR-SEC-6, NFR-SEC-7, FR-ANL-13, FR-ANL-22, FR-LDG-8, FR-LDG-17, FR-CFG-13, FR-AUD-1, NFR-PRIV-1, NFR-PRIV-3 | QA, engineering |

## C. Security readiness

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| Phase 4 security review (account recovery, free accommodation, purge, close-out and more) | Completed | `PHASE-4-SECURITY-REVIEW.md`: no critical or high; two medium, five low | Security reviewer |
| Security review of the 4.13e cash record | Not started | Review of cash.py, cash_views.py and migration 0011 | Security reviewer |
| Review of challenge fee, reward, evidence and pool logic | Not started | Listed as not inspected | Security reviewer |
| Penetration test | Not started | Report | External or independent tester |
| Dependency audit | Not started | Report | Engineering |
| Named-person accept or remove on a booking (finding M-1, partly fixed) | Requires owner decision | Decision, then build | Owner |
| HTTPS, HSTS and trusted-proxy settings on the real host | Not started | Check on the real environment (NFR-SEC-5) | Hosting, engineering |

## D. Database and migration readiness

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| Migrations apply forward and back on a clean database (walk) | Completed | Walk gate at `afe5529` | Engineering |
| Models and migrations in sync | Completed | Test passes at `afe5529` | Engineering |
| Migration rehearsal on a copy with realistic structure and volume | Not started | Rehearsal log | Engineering |
| 180-day retention floors: no stored value under 180 | Requires owner decision | Application refuses lower values; no database check; confirm stored values | Admin, owner |
| Forward-only migration procedure with verified backup (FR-SYS-8) | Not started | Runbook | Engineering |

## E. Infrastructure and hosting

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| Production environment provisioned (database with locking, Redis, Celery workers and scheduler, HTTPS endpoint) | Not started | No provisioned environment is evidenced; deployment environment is listed as before-go-live in the handover | Hosting, engineering |
| Public HTTPS endpoint for webhooks | Blocked | Depends on environment and gateway | Hosting |
| Log retention of 180 days | Not started | Hosting-level configuration; the application deletes no logs by age | Hosting |
| Email delivery for OTPs and notices | Not started | No evidence of a configured provider in the documents reviewed | Hosting, engineering |

## F. Backup and disaster recovery

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| Git backup of all Phase 4 branches | Completed | `int/final` and `wip/p4-413e` pushed at `afe5529`; the 17 December backup note is out of date | Engineering |
| Database backup and restore test | Not started | Restore log | Hosting |
| Rollback rehearsal that keeps ledger and audit rows (FR-SYS-7) | Not started | Rehearsal log | Engineering |
| Disaster-recovery plan and contacts | Not started | Document | Operations |

## G. Payment readiness

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| Provider selection | Requires owner decision | Owner decision (OD-01) | Owner |
| Merchant agreement and credentials | Requires external approval | Provider onboarding | Owner, finance |
| Adapter implemented against the contract tests | Blocked | Needs the provider | Engineering |
| Sandbox end-to-end, webhook signing, replay and reconciliation tests | Blocked | Test report | Engineering |
| Refund process agreed with finance and legal | Requires external approval | Not recorded | Owner, finance, legal |
| Live payments, team checkout | Blocked | Stay off until the above | Owner |

## H. Accommodation readiness

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| Free accommodation, per-gender capacity, warden export, emergency sheet, cash record | Completed | Built; intake CLOSED | Engineering |
| Gender limits, eligible campuses, application window, covered nights set | Not started | Admin configuration | Admin |
| Privacy approval reference | Requires external approval | Reference entered in settings | Institution, owner |
| Staff review setting (F4 meaning) | Requires owner decision | Confirmation | Owner |
| Warden number and emergency-procedure text | Requires owner decision | Owner will supply later; no field is built | Owner |
| Team A removes the accommodation payment step and prices | Not started | Frontend change (external to this repository) | Team A |
| Who downloads and deletes the warden export and emergency sheet | Requires owner decision | Named people and procedure | Owner |
| Cash record procedure (Admin records on the warden's behalf) | Requires owner decision | Procedure and training; approved in principle only | Owner, Admin |
| Opening intake | Requires owner decision | Explicit authorisation; not done | Owner |

## I. Staff and operational readiness

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| Manual fallback guide for every staff action (FR-SYS-10) | Not started | Written guide | Operations |
| Staff account creation and role assignment | Not started | Accounts and scopes set | Admin |
| Volunteer and vendor training | Not started | Training record | Event coordinators |
| Incident and support contacts for the festival days | Not started | Contact sheet | Operations |

## J. External dependencies

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| Team A frontend critical path (FR-API-31) | In progress | Not visible in this repository; confirm with Team A | Team A |
| External typing platform and Excel format | Not started | Agreed file format and rehearsal | SideQuest manager |
| Payment provider | Blocked | See G | Owner |
| Hosting provider | Not started | See E | Owner |

## K. Institutional and legal approvals

| Item | Status | Evidence required before go-live | Responsible |
|---|---|---|---|
| Owner business decisions (retention, welfare, refunds, recovery, cash record) | Completed | Register ED-C36 onward; these are not institutional, finance or legal approvals | Owner |
| Institutional approval for personal-data purge and "no institutional hold" statement | Requires external approval | Statement and second-Admin approval at purge time; purge stays off | Institution |
| Finance agreement on refunds (ED-C2, R1 to R5) | Requires external approval | Not recorded | Finance |
| Legal review of data-protection obligations for ID documents, welfare and cash records | Not started | No evidence found | Legal |
| SRS v1.5 errata | Requires owner decision | See errata review | Owner |

## Blockers to a safe launch

- No production environment or HTTPS verification exists yet.
- No load test has been run.
- No payment provider; paid features cannot be tested or enabled.
- High-risk requirements still open: FR-CHL-19, FR-CHL-20, FR-CHL-21, FR-CHL-26, FR-CHL-27, FR-TEAM-9, FR-TEAM-46, FR-API-3, FR-API-27, FR-API-29, FR-API-31a, FR-API-31b, FR-DATA-12, FR-RDM-12a, NFR-SYS-2, NFR-SYS-2a, NFR-SYS-4, FR-REG-32, FR-RBAC-4, FR-RBAC-5, FR-RBAC-6, NFR-SEC-4, NFR-SEC-5, NFR-SEC-6, NFR-SEC-7, FR-ANL-13, FR-ANL-22, FR-LDG-8, FR-LDG-17, FR-CFG-13, FR-TOP-5, FR-PAY-4, FR-AUD-1, NFR-PRIV-1, NFR-PRIV-3, NFR-API-1.
- Privacy approval reference and legal review for accommodation and ID data are absent.
- The cash record has had no security review.

## Appendix. The 40 before-go-live requirements and the checklist item that closes each

| Requirement | Risk | Checklist item |
|---|---|---|
| FR-CHL-19 | High | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| FR-CHL-20 | High | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| FR-CHL-21 | High | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| FR-TOP-5 | High | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| FR-PAY-4 | High | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| FR-TEAM-46 | High | G. Payment readiness: sandbox end-to-end tests (Blocked) |
| NFR-SYS-2 | High | B. Load test, spike tests, p95 (Not started) |
| NFR-SYS-2a | High | B. Load test, spike tests, p95 (Not started) |
| NFR-SYS-4 | High | B. Load test, spike tests, p95 (Not started) |
| NFR-API-1 | High | B. Load test, spike tests, p95 (Not started) |
| NFR-SEC-5 | High | C/D/E/F/I: HTTPS check (C), production environment (E), rollback rehearsal (F), forward-only migration runbook (D), manual fallback guide (I); all Not started |
| NFR-SYS-1 | Medium | C/D/E/F/I: HTTPS check (C), production environment (E), rollback rehearsal (F), forward-only migration runbook (D), manual fallback guide (I); all Not started |
| FR-SYS-7 | Medium | C/D/E/F/I: HTTPS check (C), production environment (E), rollback rehearsal (F), forward-only migration runbook (D), manual fallback guide (I); all Not started |
| FR-SYS-8 | Medium | C/D/E/F/I: HTTPS check (C), production environment (E), rollback rehearsal (F), forward-only migration runbook (D), manual fallback guide (I); all Not started |
| FR-SYS-10 | Medium | C/D/E/F/I: HTTPS check (C), production environment (E), rollback rehearsal (F), forward-only migration runbook (D), manual fallback guide (I); all Not started |
| FR-API-31a | High | B. Real-phone scan test (Not started) and I. Manual fallback guide (Not started) |
| FR-API-31b | High | B. Real-phone scan test (Not started) and I. Manual fallback guide (Not started) |
| FR-REG-32 | High | B. Real-phone scan test (Not started) and I. Manual fallback guide (Not started) |
| FR-CHL-26 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-CHL-27 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-TEAM-9 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-API-3 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-API-27 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-API-29 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-DATA-12 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-RDM-12a | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-RBAC-4 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-RBAC-5 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-RBAC-6 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| NFR-SEC-4 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| NFR-SEC-6 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| NFR-SEC-7 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-ANL-13 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-ANL-22 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-LDG-8 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-LDG-17 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-CFG-13 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| FR-AUD-1 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| NFR-PRIV-1 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |
| NFR-PRIV-3 | High | B. Acceptance-test mapping and closing tests (In progress); NFR-PRIV-3 also K. purge approval; NFR-SEC items also C |

## How to read the statuses

Five different things are tracked here and must not be confused: **engineering implementation** (is it built), **test verification** (is it proven), **owner or business approval** (a decision of the owner as head of the institution, never technical sign-off or authority to deploy), **institutional, finance or legal approval** (for example the privacy approval reference, merchant agreement, refund agreement, purge approval), and **production readiness** (proven in a real environment, which does not exist yet). "Completed" in section A to K refers to the kind named in that row's evidence column.

