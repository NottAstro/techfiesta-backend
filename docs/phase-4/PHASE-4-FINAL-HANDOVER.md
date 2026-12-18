# Phase 4 final handover, 18 December 2026

For the project owner and the engineers who take over. Code: `int/final`. SRS v1.4 is unchanged. Nothing is merged into `main` or deployed.

## 1. Completion
All planned Phase 4 slices are built and integrated, except the live payment gateway, which was excluded. Test evidence is not complete: of 652 SRS requirements, **523 (80%) are fully tested, 93 (14%) partly and 36 (6%) have no test** citing them. Phase 4 is therefore engineering-complete with the exceptions in item 5, not 100% verified.

## 2. Slices
4.1 to 4.15 and their sub-slices are integrated (records in this folder; board section 0). Later additions: 4.4R account recovery, 4.13c and 4.13d accommodation, 4.14c challenge close-out, 4.14d scoped roles, and the tier edit screen.

## 3. Requirements
523 tested, 93 partial, 36 pending (652). The count was 188 open on 17 December and is 129 now. List: `PHASE-4-OPEN-ITEMS.md`; matrix: `../REQUIREMENT_TRACEABILITY.md`.

## 4. Fixes in the final wave
- Accommodation fields added to the privacy inventory; free-stay decision races; three ledger guard tests.
- Security findings (item 7); a 180-day floor on retention settings.
- "Bring your student ID and Aadhaar or other government photo ID" in the registration confirmation email.
- An Admin can edit a SideQuest tier; an attempt keeps the reward and thresholds it was made under.
- Purge-run creation reports the right reason when two Admins start at once.

## 5. Exceptions and reasons
| Exception | Reason |
|---|---|
| 129 requirements partial or untested | Awaiting the owner's acceptance of the exception list |
| SRS v1.5 errata | Draft, awaiting owner approval |
| Accommodation: a named person cannot decline or leave a booking | Owner decision |
| No warden phone field; emergency procedure text not in the app | Owner: hard-code the number later |
| Log deletion after 180 days | Nothing in the app does it; hosting must |
| 180-day retention floor has no database check | Needs a migration the owner has not approved; confirm no stored value is under 180 |
| Accommodation cash record (owner, 18 Dec 11:42, ED-C49): status, amount, date, collector | Not built; needs the owner's answers on who enters it and how corrections work, then a new slice |
| Team registration reward: SRS v1.4 rounds up, the build keeps the owner's cap (ED-C48) | Owner to confirm which rule stands |
| F2, F6, F7 festival values | Entered later by the owner |
| Intermittent test: `test_credential_audit_trail` can find an empty outbox | The test database clock can run slightly ahead of the host clock; it passes alone. Not changed |
| Intermittent portal test: result upload can select before options load | Timing in the test; passes on rerun. Not changed |

## 6. Test results
Run on the integrated code at `dff4160`, synthetic data only.

| Gate | Result |
|---|---|
| Backend main suite | 8360 tests: 8357 passed, 0 failed, 3 skipped |
| Backend race suite | 493 tests: 492 passed, 1 skipped |
| Static checks | passed |
| End-to-end walk | 682 checks passed, 0 failed |
| Admin portal tests | 1312 passed |
| Portal typecheck, build, bundle check | passed |

Commits after `dff4160` change documents only.

## 7. Security
No critical or high findings; see `PHASE-4-SECURITY-REVIEW.md` for the two medium and five low findings and what was not inspected.

## 8. Branches
Working branches `wip/*` and `int/wave2` are kept. `int/final` holds the integration. No history was rewritten and no branch deleted.

## 9 and 10. Final commit and remote
Verified code: `dff4160269e356bf6cdc64c5637b3615ed617a58`. These reports are committed on top of it, so the branch tip is a later, documents-only commit (`git log -1 origin/int/final`). `dff4160` was pushed and its remote hash confirmed. Also pushed: `wip/p4-tier-edit` (`6c843e4`), `wip/p4-purge-gate-order` (`487bdcc`), `wip/p4-security-fixes` (`1d6200d`). `main` is at `e14d315` and was not changed.

## 11. Institutional approvals
The owner states they head the institution and records the retention, welfare, refund and recovery decisions as owner decisions (register, ED-C36 onward). Still to be entered in the running system: the accommodation privacy approval reference, the purge "no institutional hold" statement and the purge approval (by a second Admin).

## 12. Payment gateway
Deferred. No provider chosen, no live payment, no production credential, team checkout off. See `PAYMENT-GATEWAY-READINESS.md`.

## 13. Before go-live
`GO-LIVE-CHECKLIST.md`, plus: deployment environment and backups, migration rehearsal on a copy of real structure, penetration test and dependency audit, Team A site changes (no accommodation payment step), and the merge to `main`.
