# SRS v1.5 errata

**Status: DRAFT AWAITING APPROVAL. Not issued.** SRS v1.4 (`TECHFIESTA26-ADMIN-PORTAL-SRS.md`) is unchanged and stays in force. Only the owner issues an errata (ED-C9, OD-24). Nothing here is an institutional approval.

Sources: `AI_DECISION_REGISTER.md` (ED rows, and "Owner decisions of 17 December 2026, 17:00 IST") and `OPEN_DECISIONS.md`. Updated 18 December 2026. A decision recorded as the owner's is not an institutional, finance or legal approval. The wording below is proposed by the team for the owner to edit.

## 1. Team registration reward (ED-C26, owner decision of 12 December)

> **18 December (ED-C48, ED-C51): resolved by the owner.** The cap below stands: the reward is never exceeded by rounding. The owner also asks that the extra coins rotate across members in later distributions where possible and that the allocation is recorded clearly. The rotation wording is added to the FR-REG-16 row below. SRS v1.4 is unchanged.

| Clause | v1.4 says | Proposed for v1.5 |
|---|---|---|
| FR-REG-16 | The Base Coin reward is divided equally among all team members; each share is rounded **up** | The configured reward `R` is the most a team can ever be issued. With `n` members, each receives `floor(R / n)`, and the remainder `R mod n` is given one coin each to `R mod n` members. Members who have received fewer extra coins in earlier distributions come first; ties go to the lower registration ID. Each ledger entry records whether it carries an extra coin |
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
| 2 | ED-C34 | FR-CHL-10 (forfeit, never refunded, including an incomplete required registration) | The fee is returned automatically when the organisers cancel the required event | Built |
| 7 | ED-C20 | FR-TEAM-43 | A team that was ready before roster lock but not yet confirmed by the system is confirmed, not voided | Built |
| 8 | ED-C20b | FR-TEAM-43 | A team whose payment lands after roster lock is confirmed if it was complete at lock | Built |
| 9 | ED-C2 | FR-ACM-18 (non-refundable inside and outside the system) | An accommodation payment captured too late is refunded outside the system | **Awaiting finance agreement.** No new accommodation payment can arise (section 6) |
| 10 | ED-C10 | FR-TOP-7 | A top-up paid in time that can no longer be credited is refunded outside the system and the participant is emailed | Built |
| 14 | ED-C27 | FR-SQ-51 ("subsequent rewards follow Admin's configured rules") | A Mystery Quest rewards a participant once only, whatever the attempt limit | Narrows Admin configuration |
| 30 | 4.15b/C-8 | FR-SQ-30c, FR-SQ-33 (raw uploaded file retained immutably) | The NFR-PRIV-3 purge may delete result files and clear IDs in result rows, through a purge-only guard | Built |

Accepted decisions that add a rule v1.4 does not state (no wording is contradicted; list them in v1.5 if wanted): no. 6 (minimum expiry group of 10), 13 (audited Admin waiver for a rejected reversal at close-out), 19 (unverified sign-ups expire after 7 days), 26 (v1.4 is treated as complete for FR-PRD-1; the gamification SRS v1.1 will not be supplied).

The payment gateway (OD-01; nos. 27 and 36) stays open.

## 5. Refunds, form and email domain

The 17:15 proposals were followed by the owner's approval at 22:33 (refunds R1 to R5, ED-C39). Finance and legal agreement is not recorded.

### 5.1 Refunds (approved by the owner; for Finance and Legal)

| ID | Clause affected | Wording for v1.5 | Status |
|---|---|---|---|
| ED-C3 | FR-REG-34, FR-REG-36 step 5 | Full refund of the event fee when the organisers cancel a paid event | Owner approved |
| ED-C2 | FR-ACM-18, FR-ACM-19, FR-ACM-19a | Full refund when accommodation is paid and no place exists | Owner approved; now concerns only cash handled by the warden |
| ED-C11 | FR-ACM-18 | No refund when a participant cancels accommodation independently, disclosed clearly before payment | Owner approved; now concerns only cash handled by the warden. No participant cancel route exists (4.13/B-2) |
| ED-C10 | FR-TOP-7 | Refund of the amount paid for a top-up that cannot be credited | Owner approved |

All refunds stay outside the portal. No automated refund path exists (FR-ACM-19a stands). No live payments. The handover numbers these R1 to R5; it does not list the text of each number, so the rows above are identified by ED entry.

### 5.2 Accommodation form (extra stay fields)

| ID | Clause affected | Wording for v1.5 | Status |
|---|---|---|---|
| ED-33 (ACC-2), ED-C12 | FR-ACM-12b, FR-ACM-13 | Also collect check-in date and time, check-out date and time, and city travelling from. The medical and accessibility declarations stay required | Owner requirement; built |
| ED-C5, OD-15 | FR-ACM-6, FR-ACM-7 | Gender values are Male and Female | Owner decision; built |

### 5.3 Student email domain

| ID | Clause affected | Wording for v1.5 | Status |
|---|---|---|---|
| N-4 | NMIMS sign-up, email change and Admin accounts | The official NMIMS email domain is `nmims.in`. External participants are not affected | Owner decision; built |

## 6. Accommodation is free in the portal; places by gender (ED-C37, ED-C42, ED-C43)

> **18 December, 11:42 (ED-C49), conditions added at 11:52 (ED-C51):** the owner approved the policy (NMIMS participants pay nothing; other colleges pay cash to the warden; no online payment) and added: the system must record cash collection status, amount, date and who collected or verified it. The "no amount" wording in the FR-ACM-12 row and the removal of "Amount paid" from FR-ACM-21 below therefore describe the build as of 17 December and will change if the owner confirms the cash record. Not built; see the owner summary.

| Clause | v1.4 subject | Proposed for v1.5 |
|---|---|---|
| FR-ACM-12, 12a, 12c | Server-computed flat charge, shown before payment | The portal takes no accommodation payment and computes no amount. NMIMS students from the university's other campuses pay nothing. External participants pay cash to the hostel warden, who decides the amount; food is included |
| FR-ACM-12d | One capacity | A limit of persons for each gender, set by an Admin. A gender with no limit accepts nobody |
| FR-ACM-13 to 15 | Pay, then confirm only on a verified payment | No payment step: confirmed on submission, or after staff review when review is on |
| FR-ACM-11 | Eligibility | An Admin chooses the eligible campuses; external participants are eligible |
| FR-ACM-18, 19a | Non-refundable notice; no refunds | No money is taken by the portal; no refund route exists |
| FR-ACM-21 | Warden export columns | Remove "Amount paid" and "Payment Transaction ID". Add "Category", "Arrival time" and "Departure time". No medical or emergency value |
| ED-C18 (no clause) | No offline copy of welfare data | Add an audited, Admin-only emergency sheet that can be downloaded and printed, to be deleted after 180 days |
| FR-ACM-16, FR-ACM-17 notices | Confirmation wording | Applicants are told to bring a student ID card and Aadhaar or another government photo ID. The same message is in the registration confirmation email. Nothing new is uploaded |

## 7. Restoring a taken-over participant account (ED-C4, ED-C40)

> **18 December, 11:42 (ED-C50):** the owner approved this workflow as a business decision. Built; tests AT-ACC-15, AT-ACC-48 and AT-ACC-52 pass. Not a security certification.

| Clause | v1.4 says | Proposed for v1.5 |
|---|---|---|
| FR-TEAM-50 | An email change takes effect only after OTP re-verification | Except an Admin recovery after an in-person identity check: the address is set at once, and control of it is proved by the reset code before the account can be used again |
| FR-RBAC-14l and section 15 | Forced password reset is for staff accounts | A recovery also forces a password reset on a participant |
| Section 2.4 and section 15 | No permission row or route for recovery | Add "Restore a taken-over participant account": Admin only, one Admin, written reason, audited. Identity is checked in person (college ID card; external participants a government photo ID) |

## 8. Cash record for external participants (ED-C49, ED-C51)

| Clause | v1.4 says | Proposed for v1.5 |
|---|---|---|
| FR-ACM-12, 12a, 12c (as changed in section 6) | A server-computed flat charge, shown before payment | The portal still computes and imposes no charge. For an external participant who pays the hostel warden in cash, an Admin records, on the warden's behalf, the amount the warden confirms. NMIMS participants carry 0 rupees. There is no warden login |
| FR-ACM-18, 19, 19a | Non-refundable; no refunds | No refund is made through the portal. A refund the warden pays in cash is recorded: amount, date, reason, responsible person |
| FR-ACM-21 | Warden export columns (section 6 removes the amount) | The export still has no payment column. The cash record is a separate Admin-only list |
| New requirement | None | Cash records have the statuses Not Collected, Collected and Cancelled. A record holds the amount, collection date, recording Admin and the warden's confirmation. A record is never edited or deleted: a wrong entry is cancelled with a mandatory reason and a corrected entry is made. Kept at least 180 days, or longer where an institutional or legal rule requires |
