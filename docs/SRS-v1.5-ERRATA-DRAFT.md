# SRS v1.5 errata

**Status: DRAFT, not issued.** SRS v1.4 (`TECHFIESTA26-ADMIN-PORTAL-SRS.md`) is unchanged and stays in force. Only the owner issues an errata (ED-C9, OD-24). Nothing here is an institutional approval.

Sources: `AI_DECISION_REGISTER.md` (ED rows, and "Owner decisions of 17 December 2026, 17:00 IST") and `OPEN_DECISIONS.md`. The wording below is proposed by the team for the owner to edit.

## 1. Team registration reward (ED-C26, owner decision of 12 December)

| Clause | v1.4 says | Proposed for v1.5 |
|---|---|---|
| FR-REG-16 | The Base Coin reward is divided equally among all team members; each share is rounded **up** | The configured reward `R` is the most a team can ever be issued. With `n` members, each receives `floor(R / n)`, and the remainder `R mod n` is given one coin each to the first `R mod n` members in ascending registration ID order |
| Worked example under FR-REG-16 (§5.5) | 50 over 4 = 13 each, 52 issued; the excess is accepted and reported | 50 over 4 = 13, 13, 12, 12; 50 issued. Remove the sentence on the deliberate excess |
| AT-REG-06 | 13 coins to each member; 4 ledger entries sharing one correlation ID | 13, 13, 12, 12 in ascending registration ID order; 4 ledger entries sharing one correlation ID |

To check when issuing:

- FR-REG-41 (winner reward) and FR-PRD-17 (prediction bonus) refer to FR-REG-16 for rounding up. ED-C26 changes the registration reward only, so each needs its own "rounded up" wording instead of the reference.
- The reconciliation row "Rounding surplus from team coin splitting (FR-REG-16)" no longer has a registration surplus to report.

## 2. Other candidates named under ED-C9

| Source | Clause | Proposed correction |
|---|---|---|
| OD-30 | FR-RBAC-14p | `FORCE_PASSWORD_RESET` is cleared only by the password-reset flow; password change answers `PASSWORD_CHANGE_REQUIRED` in that state |
| OD-33, SD-101 (1) | FR-RBAC-16 with NFR-SEC-2 | Revoking a permission ends the holder's sessions; granting or expiry does not |
| OD-35, SD-101 (3) | FR-RBAC-14d | A temporary password supersedes a pending setup link |
| `REDEMPTION_RETURN` (SD-114 (1), OD-05 (a)) | §3.3.7 ledger types | A hold moves no coins; a released redemption hold is recorded by the zero-effect type `REDEMPTION_RETURN` |
| 4.5 OQ-P3 | FR-PAY-8 | Add the edges `INITIATED` to `EXPIRED` (timeout) and to `CANCELLED` (target closed) |
| AT-PRD-12 | AT-PRD-12, FR-PRD-4 | FR-PRD-4 forbids changing the basis after a stake, so the AT's precondition cannot occur through the product. Restate as: the change is refused, and settlement pays the basis recorded on the stake |
| ED-33 and team rules | §5 registration states | Record the edge `CONFIRMED` to `PENDING_TEAM_CONFIRMATION` when a team drops below its minimum before roster lock |

## 3. Departures flagged in the register and confirmed by the owner on 17 December ("Part 2", approved as built)

| ID | Clause | Approved behaviour that departs from the wording |
|---|---|---|
| ED-07 | §6.5 "Account found, ACTIVE" diagram | One registration row per team member; capacity counts teams; a slot held for a SAP ID with no account is bound at activation and never auto-accepted |
| ED-08 | §2.2.4 | The Event Coordinator's roster access is read-only |
| ED-09 | FR-TEAM-42 | After roster lock only an Admin changes a team, and no member can be added |
| ED-10 | FR-ANL-20, AT-ANL-09 | A cancelled event is a marker, not a ninth state; close-out reads "`SETTLED` or cancelled" |
| ED-13 | §8.6 challenge diagram | Add a participant withdrawal edge from `ACCEPTED`, `PAYMENT_PENDING` or `COMPLETION_PENDING` to `REJECTED`; the fee is kept |
| ED-15 | §7.8.1 | No "validation passed to `APPROVED`" edge: every approval has a reviewer, except in-system Mystery Quest |
| ED-18 | §2.3 | A Proctor may flag or put an attempt under review, and may only recommend disqualification |
| ED-19 | §12 | Accommodation review is a setting, off by default; a lapsed hold moves to a new terminal state `EXPIRED` |

## 4. Accepted decisions of 17 December that depart from v1.4 wording

The classification is the team's reading of the clauses; the owner should confirm it.

| No. | ID | Clause | Decision | Note |
|---|---|---|---|---|
| 2 | ED-C34 | FR-CHL-10 (forfeit, never refunded, including an incomplete required registration) | The fee is returned automatically when the organisers cancel the required event | To build |
| 7 | ED-C20 | FR-TEAM-43 | A team that was ready before roster lock but not yet confirmed by the system is confirmed, not voided | To build |
| 8 | ED-C20b | FR-TEAM-43 | A team whose payment lands after roster lock is confirmed if it was complete at lock | To build |
| 9 | ED-C2 | FR-ACM-18 (non-refundable inside and outside the system) | An accommodation payment captured too late is refunded outside the system | **Awaiting finance agreement** |
| 10 | ED-C10 | FR-TOP-7 | A top-up paid in time that can no longer be credited is refunded outside the system and the participant is emailed | To build |
| 14 | ED-C27 | FR-SQ-51 ("subsequent rewards follow Admin's configured rules") | A Mystery Quest rewards a participant once only, whatever the attempt limit | Narrows Admin configuration |
| 30 | 4.15b/C-8 | FR-SQ-30c, FR-SQ-33 (raw uploaded file retained immutably) | The NFR-PRIV-3 purge may delete result files and clear IDs in result rows, through a purge-only guard | To build |

Accepted decisions that add a rule v1.4 does not state (no wording is contradicted; list them in v1.5 if wanted): no. 6 (minimum expiry group of 10), 13 (audited Admin waiver for a rejected reversal at close-out), 19 (unverified sign-ups expire after 7 days), 26 (v1.4 is treated as complete for FR-PRD-1; the gamification SRS v1.1 will not be supplied).

The payment gateway (OD-01; nos. 27 and 36) stays open.

## 5. PROPOSED, not institutionally approved (owner clarifications of 17 December 2026, 17:15 IST)

Every row below is a proposal or an owner requirement awaiting the institution. None is approved by the institution.

### 5.1 Refunds (for Finance and Legal)

| ID | Clause affected | Proposal | Status |
|---|---|---|---|
| ED-C3 | FR-REG-34, FR-REG-36 step 5 | Full refund of the event fee when the organisers cancel a paid event | **PROPOSED** |
| ED-C2 | FR-ACM-18, FR-ACM-19, FR-ACM-19a | Full refund when accommodation is paid and no place exists | **PROPOSED**; also awaiting finance agreement |
| ED-C11 | FR-ACM-18 | No refund when a participant cancels accommodation independently, disclosed clearly before payment. No participant cancel route exists (4.13/B-2) | **PROPOSED**; agrees with the v1.4 wording |
| ED-C10 | FR-TOP-7 | Refund of the amount paid for a top-up that cannot be credited | **PROPOSED** |

All refunds stay outside the portal until the payment gateway and the institutional refund process are approved. No automated refund path is added (FR-ACM-19a stands). No live payments.

### 5.2 Accommodation form

| ID | Clause affected | Proposal | Status |
|---|---|---|---|
| ED-33 (ACC-2), ED-C12 | FR-ACM-12b, FR-ACM-13 | Also collect check-in date and time, check-out date and time, and city travelling from | **PROPOSED** |
| ED-C5, OD-15 | FR-ACM-6, FR-ACM-7 | Gender values are Male and Female | **PROPOSED** |

The owner's list for this form omits the medical and accessibility declarations that ACC-2 made required; they stay required until the owner says otherwise. Intake stays closed.

### 5.3 Student email domain

| ID | Clause affected | Proposal | Status |
|---|---|---|---|
| N-4 | NMIMS sign-up and OTP (college email) | The official NMIMS student email domain is `nmims.in`. External participants are not affected | **PROPOSED** |
