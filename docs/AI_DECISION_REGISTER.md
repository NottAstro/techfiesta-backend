# Engineering decision register (delegated authority, from 11 December 2026)

**Why this file exists.** On 11 December 2026 the owner delegated decision authority to the engineering team:
- **Category A** (technical) and **Category B** (ambiguous requirement, conservative default) are decided by the team and implemented without waiting.
- **Category C** (institutional, legal, financial or policy) stays with the owner. Even then the team recommends an option and builds whatever can be configured or isolated.

**Status labels used here.**
- **OWNER-APPROVED:** an existing owner decision (`SD-nn` in `docs/OPEN_DECISIONS.md`). Never relabelled.
- **TEAM DECISION:** Category A, final.
- **AI-RECOMMENDED — PENDING OWNER REVIEW:** Category B, implemented as the default and open to the owner's or Dean's change without blocking work.
- **ESCALATED:** Category C, the owner's; only the affected function waits.

**Process.** For every open item, two agents evaluated the alternatives independently: architecture and feasibility, and security and data integrity. The coordinator compared them and decided; no item was debated twice. Historical records in `docs/OPEN_DECISIONS.md` are preserved. This register adds `ED-nn` entries and points back to the original IDs.

## Part 1. The blockers named in the takeover directive (audited against the repository, 11 December)

| Decision | Current status | Blocked tasks | Resolution | Class | Implementation | Verification |
|---|---|---|---|---|---|---|
| **OD-33** permission revocation and open sessions | **Resolved** (OWNER-APPROVED, SD-101 (1), 9 Dec) | was Task 11 | Revoking a permission ends the holder's sessions; granting or expiry does not (NFR-SEC-2 over FR-RBAC-16; errata note OD-24) | B → owner-ratified | Completed (Task 11) | `tests/access/test_revocation_sessions.py` (AT-RBAC-10 probe; a refused revocation ends no session) |
| **OD-34** permission catalogue (B-21) | **Resolved** (OWNER-APPROVED, SD-101 (2)) | was Task 11 | `PROCTOR`, `SIDEQUEST_MANAGE`, `SIDEQUEST_REVIEW` grantable; `EVENT_MANAGE` implicit; an Event Coordinator grants PROCTOR to Volunteers only; no self-grant | B → owner-ratified | Completed (Task 11) | `tests/access/test_access_schema.py::test_the_catalogue_has_four_permissions_and_three_are_grantable`; `tests/access/test_grants.py` |
| **OD-35** temporary password over a pending setup link | **Resolved** (OWNER-APPROVED, SD-101 (3)) | was Task 10 | A temporary password supersedes a pending setup link (errata note vs FR-RBAC-14d) | B → owner-ratified | Completed | `tests/accounts/test_owner_rulings_cpz.py` |
| **OD-36** reset OTP queued around a suspension | **Resolved** (committee C-10, accepted with CP-Z, SD-101) | was Task 10 | Fixed in code: the reset request re-checks eligibility under the account row lock before queueing | A | Completed | `tests/accounts/test_password_reset.py` (AT-ACC-31); `tests/accounts/test_staff_account_lifecycle.py::test_a_setup_link_reset_token_and_otp_issued_before_suspension_never_work_again` |
| **OD-37** pending accounts' allowlist | **Open → decided here as ED-01** | Phase 2 polish (signed-in `PENDING_OTP` cannot verify or resend; signed-in `REJECTED` cannot reapply) | See Part 2 | B | See Part 2 | See Part 2 |
| **OD-40** reapplication password guesses | **Resolved** (committee C-12, accepted with CP-Z) | was Task 8 follow-up | Reapplication password failures share the per-account login limit and are audited (C-12a: also for an ACTIVE account's taken email) | A | Completed | `tests/accounts/test_reapplication_limits.py`; `tests/accounts/test_limiter_reservation.py` |
| **OD-41** activation and the account's other sessions | **Resolved** (TD-18) | — | Activation (NMIMS OTP verification, external approval) ends the account's other sessions | A | Completed | `tests/accounts/test_phase2_fix_batch.py` (OD-41 section) |
| **OD-42** no notice to the old address on an email change | **Open → decided here as ED-02** | Phase 2 polish (security, medium) | See Part 2 | B | See Part 2 | See Part 2 |
| **Tasks 12 and 13 CP-0** (OD-38 P-1..P-10, OD-39 P-1..P-8) | **Resolved** (committee C-13, C-14, C-16; owner SD-101 (4), (6), (7), (8)) | were Tasks 12 and 13 | As recorded in `docs/phase-2/TASK-12-IMPLEMENTATION-PLAN.md` and `TASK-13-IMPLEMENTATION-PLAN.md` | — | Completed (Phase 2 signed off at CP-Z, SD-101) | `tests/accounts/test_profile*.py`; `tests/audit/test_audit_read*.py`; `tests/accounts/test_owner_rulings_cpz.py` |
| **SD-70 to SD-87** (Task 10 D-1..D-11; F1–F3; Milestone A SD-81..SD-87) | **Accepted** (owner, Task 10 CP-0 on 8 Dec; Milestone A and B accepted with the CP-Z sign-off, SD-101) | — | As recorded | — | Completed (Task 10, Phase 2) | Phase 2 close: main 1910, race 67, walk 34/34 (`docs/phase-2/PHASE-2-CLOSE-REPORT.md`, acceptance package §19); the suites have stayed green since (latest: main 4483, race 188, walk 107, 10 Dec) |

## Part 2. Decisions made under delegated authority (11 December 2026)

*Entries ED-01 and ED-02 and the later-slice items are being filled from the two independent evaluations. Each entry gives the question, the decision, the alternatives, the rationale, the security notes, what it unblocks, the implementation and the test evidence.*

### ED-01 — Signed-in pending accounts may verify, resend or reapply (OD-37)
- **Question.** The SD-26 allowlist for signed-in pending accounts omits `auth-otp-verify`, `auth-otp-resend` and `auth-signup-external`. A signed-in `PENDING_OTP` account therefore cannot verify or resend its own code, and a signed-in `REJECTED` applicant cannot reapply.
- **Decision.** Per-state extras; the shared SD-26 set is unchanged:
  - `PENDING_OTP` gains verify and resend.
  - `REJECTED` gains external signup (reapplication).
  - Each call is **bound to the session's own account email**. A mismatch gets the state's 403 before any limiter, service, audit or file write, and the answer does not depend on whether the other email exists.
  - A successful signed-in signup verification **ends the calling session**, so the client signs in again (I-11).
  - A signed-in, not-ACTIVE caller sending a profile-change purpose is refused before the code check, so the signup code is not burned (TD-07).
  - `PENDING_APPROVAL` gains nothing; `auth-login` is on no list (FR-RBAC-14p).
- **Alternatives considered.**
  - (a) Status quo: no risk, but real friction; the fork already signs pending sessions out to work around it.
  - (b) Add the routes to the shared set. This exposes them to `PENDING_APPROVAL` and `REJECTED` and enables the cross-purpose burn.
  - (c) Per-state without email binding. A pending session could then act on another account's email, and the session survives activation.
- **Rationale.** Both evaluations agreed on per-state with binding. The security review's conditions (rotate or end the session on verify) are met.
- **Security.** No new reach for restricted security states, CSRF still required (I-3), reapplication still needs the password (C-12 counting kept), row-lock re-checks unchanged.
- **Class A (security implementation)**, recorded for owner visibility because it amends SD-26's literal list. **AI-RECOMMENDED — PENDING OWNER REVIEW.**
- **Unblocks:** Phase 2 polish; Team A's pending-account flows.
- **Implementation:** branch `wip/phase2-security-polish`.
- **Evidence:** recorded at integration.

### ED-02 — A security notice to the old address when an email change is confirmed (OD-42)
- **Question.** No notice reaches the old address when a participant's email change is confirmed. A hijacked session plus the password could move the email and then reset the password silently.
- **Decision.** At confirmation, inside the transaction, queue one plain **security notice** (`email_changed`, kind SECURITY) to the old address. It contains:
  - the time of the change;
  - no new address and no part of it;
  - no link, no code and no name;
  - "contact the organisers immediately" if it was not you.

  Nothing is sent on a refused, expired or superseded code, or on a SAP ID change. The notice is not a credential template, so later cancellations do not withdraw it.
- **Alternatives considered.**
  - (a) No notice. Takeovers stay silent.
  - (b) A notice showing a masked new address. It leaks part of the attacker's or user's address, and the template rules refuse domains anyway.
  - (c) An "undo" link. That is a second recovery credential and a phishing template.
- **Rationale.** FR-TEAM-15h's purpose (tell the owner of a security-relevant change), applied to the analogous change. FR-CNT-13 is a minimum list.
- **Security.** Closes the silent-takeover gap. Residual risk: no self-service way to restore the original email. An Admin can suspend the account (SD-80); restoring an address after identity checks is an institutional policy (Category C, below).
- **Privacy.** The old address stays in `EmailLog` until the SD-91 purge (new retention, stated here).
- **Class B: AI-RECOMMENDED — PENDING OWNER REVIEW.**
- **Unblocks:** Phase 2 polish.
- **Implementation:** branch `wip/phase2-security-polish`.
- **Evidence:** recorded at integration.

### ED-06 — Cap on waiting redemptions per participant (4.12 RD-16; 4.12a review M-6)
- **Question.** How many PENDING (reserved, not yet collected) redemptions may one participant hold at once? FR-RDM-12 lists no such refusal.
- **Decision:** at most **5**. A sixth start is refused with 409 `errors.item`. The cap is one named constant.
- **Alternatives considered.**
  - (b) No cap. One QR photo plus a large balance could then reserve a stall's whole stock for the 10-minute hold window, repeatedly.
  - (c) A per-stall cap. More complex, and it does not bound cross-stall hoarding.
- **Rationale.** It is the conservative default against stock hoarding. A real participant rarely has more than one or two collections waiting.
- **Security.** It bounds abuse from a leaked or photographed stall QR (plan K-6) together with the scan and start rate limits.
- **Class B: AI-RECOMMENDED — PENDING OWNER REVIEW.** The owner may change the number, or remove the cap.
- **Unblocks** 4.12a.
- **Implementation:** 4.12a.
- **Evidence:** recorded in the 4.12a slice record.

### ED-03 — Registration opening while a prerequisite event is unannounced (4.6a OQ-1; 4.2b K-3)
- **Question.** May an event open registration while one of its prerequisite events is not yet announced (not live)?
- **Decision: (a) no.** Opening is refused while any prerequisite is unannounced; the Admin announces the prerequisite first.
- **Alternatives considered.**
  - (b) Allow opening, so the prerequisite cannot be satisfied until announced. The unsatisfiable rule is then shown to participants.
  - (c) Allow opening and drop the prerequisite silently. Rejected: it changes the configured rule.
- **Rationale.** No participant can meet an invisible prerequisite, so (b) produces refusals that cannot be explained. (a) keeps FR-REG eligibility truthful at the moment registration opens.
- **Security.** None beyond no information leak about hidden events: the refusal names the field, not the hidden event.
- **Class B: AI-RECOMMENDED — PENDING OWNER REVIEW.**
- **Unblocks** 4.6a1.
- **Implementation:** 4.6a1 (`wip/4.6a1-checkout`).
- **Evidence:** recorded at integration.

### ED-04 — A prerequisite chosen in the same checkout (4.6a OQ-2)
- **Question.** If a participant puts both the prerequisite event and the dependent event into one checkout, does the prerequisite count?
- **Decision: (a) no.** A prerequisite counts only as a *confirmed* registration that existed before this checkout.
- **Alternatives considered.** (b) Count it within the same order, which needs an all-or-nothing confirmation chain and complicates expiry and partial failure.
- **Rationale.** FR-REG prerequisites mean "registered for", and 4.3 defined them as confirmed (SD-106 E-8). (a) also keeps checkout validation single-pass and the expiry logic simple.
- **Class B: AI-RECOMMENDED — PENDING OWNER REVIEW.**
- **Unblocks** 4.6a1.
- **Implementation:** 4.6a1.
- **Evidence:** recorded at integration.

### ED-05 — Re-reserving the last place after an unpaid expiry (new 4.6a OQ-3, hoarding)
- **Question.** One account could hold the last place indefinitely by resubmitting each time its unpaid order lapses; N accounts could hold N places. Should there be a cooldown?
- **Decision: (a) no cooldown** (a cooldown would be a new business rule). Team controls instead:
  - a per-account submission limit (AttemptLimiter, 429 with `Retry-After`, fails closed);
  - a `registrations_verify` report counting repeated unpaid expiries per payer, so staff can act.
- **Alternatives considered.** (b) A cooldown on re-reserving the same event after an unpaid expiry. That is a business rule, recorded for the owner if abuse appears.
- **Rationale.** It is conservative: it changes no SRS behaviour, it bounds automation, and it makes abuse visible.
- **Security.** Limits are fail-closed per SD-40.
- **Class B: AI-RECOMMENDED — PENDING OWNER REVIEW.**
- **Unblocks** 4.6a1.
- **Implementation:** 4.6a1.
- **Evidence:** recorded at integration.

### ED-07 to ED-20 — Later-slice decisions (decided 11 December; implemented when each slice is built)

Both evaluations agreed on direction for every row below. Where they differed, the stricter or more literal option was taken, and the "Rationale" cell says so. **Implementation for all rows: not started** (the slices have no adopted plan yet). Each slice's CP-0 plan cites the ED id. **Test evidence** is the "Must-have tests" each plan inherits from the security evaluation.

| ED | Original | Decision | Alternatives considered | Rationale | Security / integrity | Unblocks | Class | Status |
|---|---|---|---|---|---|---|---|---|
| ED-07 | OD-13 team registration rows; slots held for keys with no account | **One row per member** (TB-43). The leader's row carries the line item and the reservation; member rows are created on acceptance, share the order, and each has its own QR and coin share. **Capacity counts teams** (leader rows) under the event lock. **A held slot** is an `Invitation(account NULL, held_sap_id)` (SAP ID only, since a Unique User ID exists only after activation) with a CHECK that exactly one of the two is set. It is bound inside the activation transaction and **never auto-accepted** (FR-TEAM-24). Held slots ≤ team maximum − members; held keys are purged at roster lock or VOID; the leader sees name and state only (FR-TEAM-25) | One row per team (no per-member QR or credits); members counted against capacity | FR-REG-16/17/24/26; §16.2 `qr_token`, `base_coins_awarded`; both evaluators agreed | Partial unique (event, account) over live registrations; acceptance re-checked under lock; lookup rate limits stop squatting with a victim's SAP ID | 4.6c → 4.6d → 4.6f → 4.14 | A (rows) / B (held slots) | AI-RECOMMENDED — PENDING OWNER REVIEW (departs from the §6.5 "Account found, ACTIVE" diagram; OD-24 errata) |
| ED-08 | OD-27 Event Coordinator roster powers | **Read-only.** A scoped Coordinator reads rosters, invitation states and the FR-TEAM-45 at-risk report, with minimal fields (name, Unique User ID, state; no email or mobile, as TD-40). No roster writes | Roster edits | FR-TEAM-35/42; SD-103 O-2 precedent; both agreed | Prevents adding friends past capacity or voiding rival teams | 4.6c | B | AI-RECOMMENDED — PENDING OWNER REVIEW (narrows §2.2.4) |
| ED-09 | O-6 roster intervention after lock | **Admin only, reason, audited, emailed.** May remove a non-leader member (refused below the minimum: cancel the team under FR-REG-35 instead); may transfer leadership to an accepted member (FR-TEAM-38); may cancel the whole team. **No additions after lock in v1.** Refused from RESULTS_PENDING on. A removed member's registration gets FR-REG-36 steps 1–6 (Base Coins reversed, shortfall recorded, QR invalidated, notified) | Full edits including additions (the security evaluation's variant allowed replacements with consent) | The narrower set is safer; additions bring consent and eligibility questions | Lock order event → registrations → ledger; capacity unchanged | 4.6d | B | AI-RECOMMENDED — PENDING OWNER REVIEW (narrows FR-TEAM-42) |
| ED-10 | O-7 event cancellation | **Columns** `cancelled_at`/`cancelled_by`/`cancel_reason` (the 4.3 E-15 archive precedent; the 8 lifecycle states unchanged). Admin only, reason, typed confirmation, dry-run counts. Allowed from PUBLISHED up to LIVE. A **terminal marker** blocks reopening and new orders. Each active registration is cancelled under FR-REG-36 in **its own transaction** (resumable); open orders voided; open markets voided. **No refund path is built** (FR-REG-34; refunds are ED-C3) | A ninth lifecycle state | Both agreed on mechanics; columns keep the state machine intact | Reversal key per registration; resume after a crash with no double reversal; reopening refused | 4.6d | B (mechanics) / C (refunds) | AI-RECOMMENDED — PENDING OWNER REVIEW (FR-ANL-20 and AT-ANL-09 read as "SETTLED or cancelled": OD-24 errata) |
| ED-11 | O-8 what moves an event to SETTLED | **An explicit Admin `settle`, with a reason** (SD-103 O-3, SD-106 (6)), in one transaction under the event lock. Refused while any of these remain: unresolved prediction markets (SD-120 C3); incomplete winner rewards; a CONFIRMED or CHECKED_IN registration lacking its Base Coin entry; active holds linked to the event; pending adjustment requests; open flags; an FR-CFG-17 item. After SETTLED, event-linked postings are refused unless an Admin reverts it with a reason | Automatic or timer-based | Already decided in substance (SD-103, SD-106, SD-120); only the blocker set is chosen here | No SETTLED with coins still moving | 4.6f | A | TEAM DECISION |
| ED-12 | OD-08 the expiry sweep and held coins | The sweep expires **balance − active holds** only. Each later release, stake return or bonus from a hold placed before the sweep triggers a **linked EXPIRY** of min(amount, available), keyed `EXPIRY:after:<entry>`. Staff corrections are not re-expired (SD-114 (2)) | Expire the whole balance (breaks FR-LDG-10 under OD-05 (a)); never sweep afterwards (hold laundering) | Security's linked-expiry design is auditable and prevents parking coins in holds to escape expiry | Runs under the ledger lock; `ledger_verify` checks exactly one linked EXPIRY per such release; balance never negative | 4.11b | B | AI-RECOMMENDED — PENDING OWNER REVIEW |
| ED-13 | OD-09 two forfeit cases that cannot occur as written | **(a) Add a withdraw transition:** a participant may withdraw from ACCEPTED, PAYMENT_PENDING or COMPLETION_PENDING to `REJECTED` (final, FR-CHL-17). The fee is kept and `rejected_after_accept` is set, under the assignment row lock, refused once completion is submitted. "Missed acceptance deadline" means ASSIGNED → EXPIRED, with tests asserting no fee entry and no refund | (b) No transition, and amend AT-CHL-08d (the security evaluation preferred this) | Keeps FR-CHL-10 and AT-CHL-08d word for word (A-68: forfeit on every failure path). The race the security evaluation raised is closed by the row lock and the state guard | No refund entry type exists anywhere | 4.9 | B | AI-RECOMMENDED — PENDING OWNER REVIEW (adds an edge to the §8.6 diagram: OD-24 errata) |
| ED-14 | OD-10 challenge deadlines | **Offsets on the definition** (acceptance and completion, from assignment); **absolute deadlines and a terms snapshot on the assignment** (FR-CHL-11c, FR-CHL-13), computed with database time and clamped to the festival end. Below a minimum window (`challenge_min_window_minutes`, initial 60, Admin-editable as TB-54) nothing is assigned and the reward is still paid (FR-CHL-11e). Deadlines are immutable once assigned | Absolute fields on the definition | Settled in substance by FR-CHL-11c–e and the §4.5 offsets row (C-13) | Accept and complete check the deadline under the assignment lock | 4.9 | A | TEAM DECISION |
| ED-15 | OD-16 human review of SideQuest attempts | **Every APPROVED attempt has a recorded reviewer action**; imports never yield APPROVED. A clean import waits as SUBMITTED; `REVIEW_REQUIRED` is UNDER_REVIEW with `review_reason` set to the failed check; hard failures go to REJECTED. **Exception, per the SRS:** Mystery `IN_SYSTEM` attempts auto-approve (FR-SQ-55b/c). Bulk approval only for clean rows, audited per attempt. CHECK: APPROVED implies a reviewer, except IN_SYSTEM | Clean imports auto-approve | FR-CHL-11a/b, A-72, AT-CHL-19; §7.8.1 defines SUBMITTED as awaiting review | A forged or imported file cannot mint rewards; key `QUEST_REWARD:attempt:<id>` | 4.8a–c, 4.9 | B | AI-RECOMMENDED — PENDING OWNER REVIEW (departs from §7.8.1's "validation passed → APPROVED" edge) |
| ED-16 | OD-17 import identity | **Both identities must resolve to the same account**, and that account must be checked in for the session. A handle and session with no checked-in match → REJECTED (FR-SQ-31). A disagreement → UNDER_REVIEW `IDENTITY_MISMATCH`, never auto-approved or auto-rejected (FR-SQ-38). Handles are case-insensitively unique and set by staff; an unmatched handle uses the manual bind (FR-SQ-35d) | Handle wins; Unique User ID wins | FR-SQ-30, 31 and 35b together; both agreed | Unique handle index; duplicate-submission key | 4.8b | B | AI-RECOMMENDED — PENDING OWNER REVIEW |
| ED-17 | OD-20 "first SideQuest" | **Either quest type counts**, Mystery included (FR-SQ-57). The first-completion reward goes to the first APPROVED attempt of either type (key `FIRST:<participant>`, once per festival). The daily challenge is triggered only by the first passing attempt of the day **approved by a human** (IN_SYSTEM auto-approvals never trigger it); key `<participant>:<festival day>` | Typing Quest only | FR-SQ-57; FR-CHL-11a literal | Unique keys make concurrent approvals pay once and assign once | 4.8c, 4.9 | B | AI-RECOMMENDED — PENDING OWNER REVIEW |
| ED-18 | OD-26 Proctor powers | **A Proctor may set FLAGGED or UNDER_REVIEW with a reason** and may recommend disqualification (`recommended_outcome=DISQUALIFY`). Only a `SIDEQUEST_REVIEW` holder or an Admin sets DISQUALIFIED (FR-SQ-42). Disqualifying after REWARDED means a linked REVERSAL through the 4.4b approvals | The Proctor disqualifies directly | A Volunteer-level grant must not remove rewards (FR-SQ-43); both agreed | Proctor DISQUALIFIED → 403; a flagged attempt is never rewarded | 4.8c | B | AI-RECOMMENDED — PENDING OWNER REVIEW (narrows §2.3) |
| ED-19 | OD-19 accommodation gaps (except the late capture, ED-C2) | (1) Setting `accommodation_review_required`, default **off** (PAID → CONFIRMED on the webhook, FR-ACM-15); an Admin may reject from PAID or CONFIRMED (FR-ACM-16). (2) A new terminal `EXPIRED` state for a lapsed provisional hold; the hold is released exactly once. (3) "Uploaded ID" = the external signup document, visible to Admin only; NMIMS applicants have none | Review on by default; using REJECTED for a lapse | Follows FR-ACM-15 literally; REJECTED would misstate an Admin decision | The gateway order expires before the hold; no refund path at all (FR-ACM-19a) | 4.13 | B | AI-RECOMMENDED — PENDING OWNER REVIEW (adds a state and a setting: OD-24 errata). Note: the SD-92 90-day deletion may remove the document before a late review |
| ED-20 | 4.6a OQ-1 and OQ-2, extensions | ED-03 extended: while an event is REGISTRATION_OPEN or later, adding a non-public prerequisite is refused, and archiving or hiding an event that is a prerequisite of such an event is refused (G8 locks; a hidden title never appears in a response). ED-04 extended: the prerequisite's CONFIRMED registration is held FOR SHARE at submission; a later cancellation does not cascade automatically | — | Both evaluators; FR-CFG-9 "a confirmed registration" | Archive-versus-open and concurrent-cancel races closed | 4.6a1 (in progress) | B | AI-RECOMMENDED — PENDING OWNER REVIEW; sent to the 4.6a1 engineer |

## Part 3. Category C: owner decisions (escalated; only the affected function waits)

| ID | Decision needed | Recommendation | Consequence if left open | Configurable or isolated build |
|---|---|---|---|---|
| ED-C1 (O-9) | Backup expiry period; personal data inside append-only audit rows (SD-94 items) | Backup expiry = the provider's point-in-time-recovery window, documented. Keep `source_address` as security data, with no audit redaction path (TB-49 stays). `personal_data_retention_days` must be set before any purge. The pre-purge export goes to private storage and is deleted after 30 days | 4.15b cannot purge | The purge refuses while the retention setting is unset |
| ED-C2 (OD-19 late capture) | A late accommodation capture: FR-ACM-18 forbids refunds "inside and outside the system", but SD-120 B3 sends late captures to refunds outside the system | Decide which rule wins for accommodation. Interim: listed for Admin follow-up, never auto-confirmed | Money taken with no place | Listed only |
| ED-C3 (O-7 refunds) | Refunds when the organisers cancel an event (FR-REG-34 says no refunds) | A legal and consumer-protection call. Build no refund path until decided | Participants of a cancelled paid event | Cancellation mechanics (ED-10) built without refunds |
| ED-C4 (after OD-42) | How an Admin restores an account's email after a takeover (identity checks) | Institutional identity-verification policy, then an Admin-only, audited restore route | Recovery after a takeover is manual and outside the system | Suspension already ends sessions and revokes credentials (SD-80) |
| ED-C5 (OD-15) | Gender option **values** for accommodation. **Owner decided 11 December 16:44 (ACC-3): gender is mandatory**, from the Admin-maintained list; only the values wait | The hostel office's list | Accommodation cannot open | An Admin-maintained `GenderOption` list; opening refuses while it is empty |
| ED-C6 (OD-06) | What a "campaign or coin group" is for scoped expiry | If it means a set of participants: Admin-only cohorts defined by stored attributes (participant type, campus), never named lists; reason and dry run required | AT-TOP-11f stays Partial | Global expiry policy only (no groups) until decided |
| ED-C7 (OD-21) | The SideQuest typing platform | Choose before the festival and supply a real export for a dry run (§18.3) | The importer is tested only on synthetic files | A vendor-neutral importer around the FR-SQ-30 fields |
| ED-C8 (OD-02, OD-03, OD-04, OD-22) | Production email provider, file storage, domain layout and hosting (procurement) | OD-02: a transactional provider with DKIM, SPF and DMARC; check outbound SMTP blocking. OD-03: an encrypted block volume. OD-04: one institution-owned domain, with a CORS allow-list and the CSRF cookie domain. OD-22: a Droplet with managed PostgreSQL 17, the TB-50 roles tested | Go-live (Phase 7) | All are environment settings |
| ED-C9 (OD-24) | Issuing the SRS v1.5 errata | The owner issues it after Phase 4 closes. Candidates: OD-30, OD-33, OD-35, REDEMPTION_RETURN, 4.5 OQ-P3, AT-PRD-12, and the departures flagged above (ED-07, ED-08, ED-09, ED-10, ED-13, ED-15, ED-18, ED-19) | Documentation drift | — |

### ED-21 to ED-26 — Readings adopted from the 4.6b1 and 4.11a1 plans (11 December)

| ED | Original | Decision | Alternatives | Rationale | Class | Status |
|---|---|---|---|---|---|---|
| ED-21 | 4.6b B-1: a payer suspended between checkout and capture | The order becomes PAID; each registration stays PENDING_TEAM_CONFIRMATION with no coins and no QR until re-evaluated after reinstatement (the 4.6c sweep owns the exit) | Confirm anyway; refund | §6.1 "SUSPENDED: cannot register, earn or spend" (SRS L1385); §5.3; the reviewer found it sound and SRS-compatible | B | AI-RECOMMENDED — PENDING OWNER REVIEW |
| ED-22 | 4.6b B-2: the payment timeout lapses before the reservation hold | The order becomes FAILED (cannot happen at the default settings) | Keep the order AWAITING under its FR-REG-13 hold | Both are SRS-compatible (§5.2a "gateway reported…"; FR-PAY-11 "remain unconfirmed"); (a) is the simpler terminal state. The rationale is reworded per the review | B | AI-RECOMMENDED — PENDING OWNER REVIEW |
| ED-23 | 4.11a B-1: coins per rupee | A whole number of coins per ₹1 | Fractional rates with a rounding rule | Narrows the Admin's range rather than invent a rounding rule | B | AI-RECOMMENDED — PENDING OWNER REVIEW |
| ED-24 | 4.11a B-2: top-up amounts | Whole rupees | Paise amounts | Simplest exact arithmetic | B | AI-RECOMMENDED — PENDING OWNER REVIEW |
| ED-25 | 4.11a B-3: sales after the coin cut-off | No top-ups are sold once spending has closed | Sell unspendable coins | Refuses to sell coins that would be worthless | B | AI-RECOMMENDED — PENDING OWNER REVIEW |
| ED-26 | 4.11a B-5: the disclosure wording | The four disclosure statements render the SRS text, versioned in code; the request echoes the terms version | Admin-editable wording | Renders the SRS's own text | A | TEAM DECISION |

Dropped: 4.11a B-6 (at most 3 unpaid top-ups). It is an unlisted refusal, and the per-participant cap counted by state already bounds growth.

| ID | Decision needed | Recommendation | Interim (built) |
|---|---|---|---|
| ED-C10 (4.11a B-4) | A top-up captured **in time** that cannot be credited because the coin cut-off was moved earlier (or applied after the cut-off): credit unspendable coins anyway (the FR-TOP-7 literal), or list the payment for a refund outside the system? Is the participant told (FR-TOP-12)? | List it for refund and email the participant that the coins could not be credited | Never credit; listed as SUCCESS_NOT_APPLIED; `expire_due` closes AWAITING top-ups at the cut-off so most such captures fall under SD-120 B3 |

### ED-27 to ED-31 and ED-C11 to ED-C13 — The accommodation booking directive (11 December, 13:00)

Full design: `docs/phase-4/4.13-ACCOMMODATION-PRODUCT-DESIGN.md`. SRS §12 governs. The directive's journey is built on top of it.

| ED | Question | Decision | Alternatives | Rationale | Class | Status |
|---|---|---|---|---|---|---|
| ED-27 | Where the profile's "Do you require accommodation?" answer lives | One preference record per account in the accommodation app (`YES` / `NO` / absent). It never creates or changes an application; `NO` is refused while an application is active or confirmed | A column on Account; derive it from applications only | Keeps `accounts` untouched; the answer persists, as the directive asks | B | AI-RECOMMENDED — PENDING OWNER REVIEW |
| ED-29 | Rooms, properties, categories, nightly rates (directive §2 step 4, §5) | Not built: the SRS settings (charge per person, covered nights, capacity) are the inventory | Build the directive's inventory model | FR-ACM-1 (the system must not assign rooms); FR-ACM-12 and 12a (a flat charge per person) | A (the SRS governs) | TEAM DECISION |
| ED-30 | Receipt and download | A printable confirmation page built from stored records (browser print) | A generated PDF | No new dependency; the records are the source of truth | A | TEAM DECISION |
| ED-31 | Payment gateway integration | A Razorpay adapter (OD-01, SD-120 B1) on 4.5's adapter interface: order creation, webhook HMAC-SHA256 over the raw body, payment fetch; standard-library HTTP; mocked-HTTP tests with test secrets. The test adapter is refused under production settings (a system-check error); with no real adapter, initiation fails closed | Cashfree; build the fake only | OD-01 is already decided; the directive says reuse a selected provider; no simulated success in production code | A | TEAM DECISION |

| ID | Decision needed | Recommendation | Interim (built) |
|---|---|---|---|
| ED-C11 | Refunds for accommodation (the directive lists refund states) | Keep the SRS: no refunds (FR-ACM-18, 19, 19a). If refunds are wanted, change the SRS first | No refund path, state or wording anywhere |
| ED-C12 | Extra booking fields: special requirements, emergency contact, room or occupancy preference (not in FR-ACM-13) | **Owner decided 11 December 16:44 (ACC-2): medical information, accessibility requirements and an emergency contact are REQUIRED. Room or occupancy preference: not requested** | Built per ED-33. The institutional privacy approval and retention period remain Category C (ED-C14) |
| ED-C13 | A separate accommodation-management permission, so that not every Admin has it | If wanted: a grantable `ACCOMMODATION_MANAGE` held by named Admins (a change to the owner-ratified catalogue, SD-101 (2)) | Admin role, as SRS §2.4 states |

### ED-32 — Gender declared for someone else (4.13a review H-1 and its owner question)

- **Question.** When an applicant names another person, may that person's gender be saved on their profile without their consent? The plan's B-1 saved a "declared" gender permanently. A stranger could then poison it at no cost, and the victim could neither see nor fix it.
- **Decision.**
  - A gender declared for someone else is stored **only on that application's occupant row** (for the single-gender rule and the warden export). It is **never written to their profile**.
  - **Only a person's own declaration is stored on their profile** (FR-ACM-8) and reused.
  - The group rule (FR-ACM-7) uses each occupant's own profile gender where one exists, otherwise the declared value on that row.
  - An Admin correction route (with a reason, audited) is core.
- **Alternatives considered.**
  - (a) The plan's permanent DECLARED value: unsafe.
  - (b) The reviewer's fix: save it only once the application is paid, with SELF replacing DECLARED. Safer than (a), but it still records a third party's gender without consent.
- **Rationale.**
  - It is the most conservative reading. FR-ACM-8 means the participant whose gender was not captured, and that participant declares it themself.
  - NFR-PRIV-2 consent covers only the person submitting the form.
  - FR-ACM-9 restricts gender visibility.
  - The ED records SRS A-50: one group gender field changes the form's shape.
- **Security and privacy.** No third-party writes to a profile, and no gender inference beyond the existing `GENDER_MIX_NOT_ALLOWED` refusal (which never names the person).
- **Class B: AI-RECOMMENDED — PENDING OWNER REVIEW.**
- **Unblocks** 4.13a1.
- **Implementation:** `wip/4.13-accommodation`.
- **Evidence:** at integration.

### ED-33 — Required welfare information in a paid booking (owner ACC-2, 11 December 16:44)

- **Owner requirement.** Gender, medical information, accessibility requirements and an emergency contact are required in accommodation registration. They must not be removed, omitted or made optional.
- **Decision (Class B, the shape; the requirement itself is the owner's).**
  - **One declaration per occupant**, all four parts required:
    - **Medical:** `NONE` or `DECLARED`. `DECLARED` requires a description (1–500 characters).
    - **Accessibility:** `NONE` or `DECLARED`, same rule.
    - **Emergency contact:**
      - name (2–100 characters);
      - relationship (1–50 characters);
      - number: Indian mobile `^[6-9][0-9]{9}$` after removing spaces and an optional `+91`.
    - The contact must differ from the occupant's own registered mobile, so the participant cannot be their own contact.
  - **Who enters it:** the applicant enters every occupant's declaration at submission and must tick an attestation that each named person agreed to share it, for accommodation and safety only.
    - Each occupant can view and correct their own declaration from My Accommodation until the stay ends; corrections are audited.
    - This keeps the provisional hold (FR-ACM-12d) workable.
    - The alternative, each occupant declaring before payment can start, would let one absent friend block the whole group past the hold.
  - **Storage:** a separate table, `OccupantWelfare`, linked to the occupant row. It is **never** written to the profile, and **never** stored in an append-only table, so it can be purged (review M-8).
  - **Access** (least privilege):
    - Only `MANAGE_ACCOMMODATION` (Admin), through one dedicated detail endpoint. **Every read is audited** (`accommodation.welfare_viewed`, ids only).
    - It is not included in any list endpoint, email, log line or audit metadata.
    - The participant sees only their own declaration.
  - **Purpose disclosure:** shown on the form before submission and versioned with the accepted terms.
  - **Retention:** an Admin setting gives the days after the covered period's end. A purge job then deletes the welfare rows and records one audit row per application.
  - **Launch gate (fail-closed):** BOOKING intake cannot open while either of these is empty:
    - the institutional privacy-approval reference (an Admin setting, free text, for example the approval memo number);
    - the retention period.
- **Not claimed:** access controls do not make the collection legally compliant. The institution's approval (ED-C14) is required before launch, and the gate enforces it.
- **Jay's PR #4 free-request flow** already stores medical, accessibility and emergency text on `HostelRequest`. It is kept unchanged, and its records stay Admin-only. Harmonising it with ED-33 (structured fields, purge) is a recorded follow-up.
- **Class B: AI-RECOMMENDED — PENDING OWNER REVIEW** (the shape). The requirement is the owner's (ACC-2).

### ED-34 — Intake mode (owner ACC-1, 11 December 16:44)

- **Owner position.** The intended TechFiesta workflow is the **paid booking**. The free request flow must not be treated as the approved participant experience, and no unapproved intake mode may launch.
- **Decision.**
  - An Admin setting `intake_mode` takes `CLOSED`, `REQUESTS` or `BOOKING`, and **defaults to `CLOSED`**. This replaces the earlier `REQUESTS` default.
  - Changing it takes a reason and is audited.
  - `BOOKING` additionally requires the ED-C5 values, the institutional settings (charge, nights, window, capacity) and the ED-33 launch gate.
  - The participant API answers only in the active mode, and each mode's participant capability still applies. Both modes' records stay readable by Admin.
- **Class A** (the mechanism). Opening either mode is an Admin action that needs the owner's approval: ED-C15.

| ID | Decision needed | Interim (built) |
|---|---|---|
| ED-C14 | Institutional privacy approval and the retention period for accommodation welfare data (ED-33) | BOOKING cannot open until an Admin records both |
| ED-C15 | Approval to open accommodation intake (the owner intends BOOKING) | `intake_mode` defaults to `CLOSED` |

### ED-35 — Admin Portal access policy (OWNER REQUIREMENT, 11 December 17:30)

- **Owner requirement (binding):**
  - The Admin Portal is used only by the **President and Vice President of NMIMS TechFiesta**. Credentials are issued only to these two people.
  - There are no other administrator accounts, no shared accounts, and no portal access for Tech Heads, Convenors, volunteers or Hostel Wardens.
  - Student medical, accessibility, gender and emergency-contact information is accessible only to these two.
  - A Hostel Warden who needs information for an emergency or a hostel operation receives it directly from the President or Vice President, never through system access.
- **Already in force (verified in code, 11 December):**
  - Every Admin capability is enforced server-side (`apps/access/capabilities.py`, DRF permission classes, the URL walk and route-registry tests).
  - `MANAGE_ACCOMMODATION`, which gates every accommodation record including gender and the ED-33 welfare data, is held by the ADMIN role only (FR-ACM-9).
- **Gap fixed:**
  - Nothing limited the number of Admin accounts: an Admin could create, promote or reinstate a third.
  - **SD-121:** at most **two** non-suspended Admin accounts (a code constant, not an Admin setting), enforced under the Admin-set lock on create, promote and reinstate.
  - Branch `wip/admin-access-policy`.
- **Welfare access controls (ED-33 amended):**
  - Every Admin read states a purpose (`EMERGENCY` or `ACCOMMODATION_OPERATIONS`, plus a note) and is audited.
  - An emergency lookup returns one person per call, rate-limited, with no export.
  - A **disclosure record** notes when the President or VP shares information with a Warden outside the system (ids, purpose and recipient description only).
- **Independent security review:** commissioned, covering server-side enforcement on every Admin route, sensitive-data exposure and IDOR.
- **Class:** owner requirement; the cap and the access controls are Class A implementations of it.

| ID | Decision needed | Interim (built) |
|---|---|---|
| ED-C16 | SRS staff roles other than Admin (Coin Manager, Event Coordinator, Volunteer, SideQuest Manager, Vendor) remain in the code because SRS workflows depend on them, for example a Vendor confirming a redemption at its stall. Under ED-35 no credentials are issued for them. Does the President or VP operate those workflows themselves, or will specific vendor or coordinator credentials be authorised later? | No code change. Those roles exist, but accounts are created only by an Admin, so none exist unless the President or VP creates them |

**ED-C16 — DECIDED by the owner, 11 December 17:33: APPROVED WITH RESTRICTIONS (binding).**

1. Only the President and Vice President (Admin) access the full Admin Portal.
2. Vendor, Event Coordinator, Volunteer, Coin Manager and SideQuest Manager accounts may exist only for their own operational duties.
3. Each has individual credentials and strictly least-privilege, role-based access.
4. A Vendor reaches only its assigned stall's redemption operations.
5. An Event Coordinator reaches only its assigned events' operational functions.
6. A Volunteer reaches only explicitly assigned tasks.
7. A Coin Manager or SideQuest Manager reaches only their own module's workflows.
8. No staff account ever gets full Admin Portal access or any student medical, accessibility, gender or emergency-contact data.
9. No staff role creates, promotes, reinstates or modifies any account. The President and Vice President have exclusive control of staff accounts.
10. Every sensitive action is audited, and unauthorised API access is denied server-side.

**Implementation:**
- **SD-122:** OD-11's Coordinator-managed Volunteers are withdrawn. `MANAGE_VOLUNTEERS` becomes Admin only, and every account route refuses a Coordinator server-side (branch `wip/admin-access-policy`).
- **Verification:** items 4–7 are checked by the independent security review against the existing scoping (redemption stall ownership, event coordinator scope, module capabilities), and any gap is fixed with the smallest change.
- **Unchanged:** PROCTOR permission grants by SideQuest Managers and Event Coordinators (FR-RBAC-8) are permission grants, not account actions, and stay as the SRS states.

**ED-C17 — DECIDED by the owner, 11 December 17:38: PROCTOR permission management is Admin-only (binding).**
- Only the President and Vice President (Admin) may grant, revoke or modify the PROCTOR permission of other users. SideQuest Managers, Event Coordinators and every other staff role may not.
- Enforced server-side: `GRANT_PROCTOR` becomes Admin-only, and the grant and revoke services refuse non-Admins before any write.
- Every grant and revocation is audited with the acting Admin, the affected user, the time and a reason.
- Tests cover every staff role being refused.
- SideQuest Managers keep their own SideQuest operational workflows (none are built yet).
- Supersedes the FR-RBAC-8 delegation (OD-31, committee C-1..C-8) as SD-123 (branch `wip/admin-access-policy`).
- The CADO log's offline-emergency-copy question, provisionally numbered ED-C17 there, is renumbered **ED-C18**: whether any offline copy of welfare data is allowed (default: no).

| ID | Decision needed | Recommendation | Interim |
|---|---|---|---|
| ED-C19 | Team confirmation rule (4.6c1 review H-1). The plan's B-1 lets the system confirm a "ready" team and then stops the leader changing a CONFIRMED team before roster lock. FR-TEAM-41 lets a leader change the team until lock, and FR-TEAM-43 says every pending registration becomes VOID at lock. B-1 is a business-rule deviation, not a technical reading | Keep the SRS: a team stays changeable until roster lock, and anything not complete at lock becomes VOID. Do not add an early "confirmed and frozen" state unless the owner wants one | 4.6c1 is not started. The answer is needed before its CP-3 |

### ED-36 — Retention of accommodation gender and welfare-access notes (security review M-3, M-4; 11 December)
- **Gender:**
  - Gender is booking data (FR-ACM-6/7), not ED-33 welfare data. Its retention follows the institutional retention decision (ED-C14).
  - It is kept until then; the append-only booking triggers are not weakened.
  - PR #4's hostel-request purge now also clears `HostelRequest.gender`.
  - `decision_note` is kept as a staff reason.
- **Welfare-access notes:**
  - The free-text note on every welfare read, lookup and disclosure is capped at 120 characters, and the UI warns "Do not enter health details".
  - Notes are stored only in the purgeable `accommodation_welfareaccessnote` table, keyed by the audit row's `audit_id`, and deleted after the welfare retention period.
  - Audit rows keep ids and the purpose only.
- **Class B: AI-RECOMMENDED — PENDING OWNER REVIEW.**
- **Implemented:** `wip/4.13-accommodation`, commits `2fdff36` and `cd1c3fd`; verified at `f1795bd` (main 5475 passed, 1 not applicable; race 261/261; walk with every migration round trip).

### Owner decisions of 11 December 2026, 22:10 IST: ED-C19, ED-C6 and ED-C1 APPROVED as recommended

**ED-C19 — DECIDED, option (c): the team confirmation rule.**
- A team that is ready (every member accepted, at least the minimum size) **confirms at payment**: QR and Base Coins as 4.6b.
- **Until roster lock the leader may still add, remove and replace members** (FR-TEAM-41, literal).
- If a removal or a withdrawal takes a confirmed team **below its minimum size**, the team returns to `PENDING_TEAM_CONFIRMATION`.
- The removed member gets the FR-REG-36 steps that ED-09 defines: Base Coins reversed, QR invalidated, notified.
- The team re-confirms when it is back at the minimum.
- **At roster lock, every registration still in `PENDING_TEAM_CONFIRMATION` becomes `VOID`** (FR-TEAM-43, literal).
- The added CONFIRMED → PENDING_TEAM_CONFIRMATION transition is recorded for the SRS v1.5 errata (ED-C9).
- This replaces the 4.6c plan's B-1 and the review's option (b).
- **Unblocks** 4.6c1 CP-3, after 4.6b1.

**ED-C6 — DECIDED, option (a): scoped coin expiry by cohort.**
- A "campaign or coin group" is an **Admin-only cohort of participants defined by stored attributes** (participant type, campus), never a named list.
- Applying an expiry to a cohort needs a reason and a dry run (affected count and total). It is audited.
- It uses the ED-12 sweep: balance minus active holds, plus linked expiry.
- Per-source coin lots (option b) are rejected, because they contradict FR-TOP-26.
- The expiry timestamps remain Admin settings.
- **Unblocks** AT-TOP-11f in 4.11b.

**ED-C1 — DECIDED, option (i): purge details for 4.15b.**
- `source_address` stays in audit rows as documented security data, and TB-49 is unchanged: no audit redaction path. Staff reason fields carry a "no personal or health data" hint.
- Backup expiry is the hosting provider's point-in-time-recovery window, documented when production hosting is chosen.
- `personal_data_retention_days` is an Admin setting, and the purge refuses while it is unset.
- The pre-purge export goes to private storage and is deleted after 30 days.
- An Admin handling rule for downloaded copies goes into the runbook.
- **The retention period itself** remains the institution's value (ED-C14 privacy approval). The system enforces the fail-closed gate.
- **Unblocks** 4.15b.

### ED-37 to ED-39 and ED-C20 to ED-C22: decisions from the plan reviews (11 December, 23:00)

Coordinator decisions under delegated authority, from the independent reviews of the 4.6d/e/f, 4.14, 4.15b and small-slice plans. Class B: **AI-RECOMMENDED — PENDING OWNER REVIEW**.

- **ED-37 — Base Coins on team demotion (4.6d review H2).**
  - Reversing every remaining member's share when a confirmed team drops below its minimum would, on re-confirmation, credit nothing, because the reward key replays the original entry. Innocent members would end at zero.
  - **Decision:** on demotion, only the **removed** member's reward is reversed (FR-REG-36, as ED-C19 states). Remaining members keep their coins, and re-confirmation is an idempotent replay.
  - If the team is later voided at lock, or cancelled, each reward is reversed exactly once at that point.
  - The invariant becomes "every VOID or CANCELLED row has its reward reversed once". The earlier "a pending row never carries an unreversed reward" is withdrawn.
- **ED-38 — one coin-reversal function (4.6d RL-6 and 4.6f RF-9).** `corrections.reverse_linked` is the only reversal function, with a replay rule and `ReversalPending`. It never raises an IntegrityError when a request is already open.
- **ED-39 — 4.6f never voids registrations with a payment in flight (4.6f B1).**
  - 4.6d owns the end-of-event VOID hook.
  - Submitting results is refused with a blocker while any order has a live payment, until it is closed or cancelled.

| ID | Decision needed | Recommendation | Interim (built) |
|---|---|---|---|
| ED-C20 | A team that was ready before lock but whose confirmation the system was still finishing at lock | Confirm it instead of voiding it | Literal void; `held_at` is stored so the answer is one branch. Confirm-after-lock (4.6d B-2(a)) is **not** built until you decide |
| ED-C21 | Who may start the irreversible 4.15b purge (governance) | Keep the stricter default | A 24 h cooling-off after the export notice, the other Admin can halt or cancel, password re-entry at start, and start refused when no other active Admin exists |
| ED-C22 | Clear accommodation gender after retention? | Keep it until ED-C14 sets the institutional retention | Gender is kept. Clearing it needs a trigger change that ED-36 says is not made without your decision |

### ED-41, ED-42 and ED-C27: from the 4.8e Mystery Quest repair and review (16 December)

- **ED-41 (Class B, AI-RECOMMENDED — PENDING OWNER REVIEW): a Mystery Quest pays a participant at most once.**
  - Any attempt on the quest that is not `REJECTED` (a wrong answer) blocks another, whatever the attempt limit allows.
  - The SRS does not settle it. FR-SQ-8's "Mystery Quest 1/day" supports this reading, and it is the choice that cannot overpay.
- **ED-42 (Class A): 4.8e implementation choices.**
  - A staff verification is approved directly only with `approve: true` (stricter than MQ-05); otherwise it goes to review.
  - A `CLUE` quest requires `attempt_limit`, which bounds guessing (MQ-08). There is no separate per-request answer limit.
  - The answer, photo and verify routes carry no quest ref: one quest is `ACTIVE` per day, and Volunteers cannot list quests.
  - `completion_rules` must be empty, and only `require_event_checkin`, `required_event_ids` and `max_bytes` are accepted: a rule that is not enforced is refused.
  - Clue answers are stored as keyed digests under `CREDENTIAL_HMAC_KEY`. **Rotating that key invalidates every configured answer**; re-enter the answers and re-approve those quests.
  - `manage.py sidequest_mystery_reconcile` repairs a missed attendance completion. Run it before settling a day.
  - If a result import stops part-way (crash or revoked grant), **re-run the same import** to recover: it fills the attempts it had already opened.
  - Follow-ups (Low, not built): an optional `quest_ref` on answer and photo; a cheap pre-check before the locks once a participant has used the quest; a `ReviewDecision` row for in-system approvals; a 403 for a Volunteer with no grant before the verify body is read (today they can learn whether a quest is open, never anything about a participant).

| ID | Decision needed | Recommendation | Interim (built) |
|---|---|---|---|
| ED-C27 | May one participant be rewarded more than once for the same Mystery Quest when the attempt limit is above 1? | No | Once per quest (ED-41) |

### ED-43: rate limit on the staff result-file upload (16 December)

- **ED-43 (Class A, team technical decision): 30 result-file uploads per staff account per 10 minutes, fail-closed (SD-40).**
  - NFR-SEC-8 names result upload; neither the SRS nor an owner decision gives a number. The participant evidence limit (10 an hour) is sized for one person's own photos and could block a manager correcting files across several lab sessions.
  - 30 in 10 minutes is above a manual correction loop and bounds a runaway script, each request of which may parse a file up to the configured maximum size.
  - Every request by an account that may upload counts, refused files and idempotent replays included, and it is counted before the body is read. A code constant (`throttles.RESULT_UPLOADS`), as for check-in (CI-14): no setting, no migration.
  - The same review found staff Mystery Quest verification (QR or typed identifier) unlimited. It now counts against the operator's existing lab lookup limit (`SideQuestSettings.lookup_limit_per_window`, plan I-10); no new number.

### ED-44: challenge conditions and evidence, readings from the 4.9c plan (16 December)

**Class B, AI-RECOMMENDED — PENDING OWNER REVIEW. None of these is approved.** Each is the conservative reading; the CL numbers are those of `phase-4/4.9c-PLAN.md`.

- **CL-17:** a payment condition is met only by a signed webhook capture, judged on the earliest such receipt time. An Admin-applied missed capture does not meet it (FR-CHL-20 says "webhook-confirmed"), even when the gateway's own time was in time. As built, a receipt the payment refused (order or amount mismatch, late or second capture) does not count either.
- **CL-19:** registration and payment must fall between assignment and the completion deadline. Before acceptance but after assignment counts.
- **CL-20:** an Event Coordinator may verify and view evidence only with a live `SIDEQUEST_REVIEW` that covers the challenge's required event, or an unscoped one when it has none.
- **CL-21:** the participant must be the payer. A team member whose leader paid does not meet a payment condition.
- **CL-22:** one evidence submission (1 to 3 files) per assignment; later uploads are refused.
- **CL-23:** no event resolver for the challenge ledger source, so reversing a challenge reward is not blocked by a settled event.
- **CL-24:** the Coin Manager may read the assignments monitor but never an evidence file.

Team technical choices made while building 4.9c (Class A, not owner decisions):

- The monitor also admits an Event Coordinator, who sees only what a grant lets them review (they are the reviewer and need a queue).
- A missing condition answers 409 `VALIDATION_FAILED` with `reason` `CONDITIONS_UNMET`; no error code was added.
- Verification takes no `version`: the row lock and the state decide the one winner.
- The minute job re-judges open assignments directly instead of inserting signals, so it also sees a re-confirmation and a webhook applied late.
- `completed_at` is the SRS `verified_at`; no second column.
- The deadline sweep waits for an unprocessed payment capture for 24 hours past the deadline and its margin, then fails the challenge (review M-3). Only a payment condition waits.

### ED-C28: OWNER decisions on the daily challenge after a late approval (17 December, 4.9b)

**ED-C28 (OWNER decision).** As relayed to the 4.9b slice, in two parts.

1. Eligibility for the daily challenge is judged on the original SideQuest submission, never the approval time. A valid
   in-period submission approved on any later day still gets its challenge: no day cutoff on approval.
2. Keep the submission's original festival day (pool selection, allowance).
3. Deadlines stay as configured (relative to assignment, FR-CHL-11c); never extend them for slow review.
4. No duplicate challenge or reward (idempotency).
5. Audit submission, approval and issuance.
6. A submission originally outside its eligible period gets nothing.

Second part, "Option 1, retain SRS v1.4": if approval arrives after the festival ends, or too late to leave the minimum
usable window, do **not** assign; preserve the eligibility record, the original submission timestamp, the approval
timestamp and the non-assignment reason; the SideQuest reward is still processed independently. With enough time left,
assign normally with the existing deadline rules. No deadline extension, no uncompletable challenge, no challenge coins
for unassigned challenges. FR-CHL-11c, 11d, 11e and AT-CHL-21 stay as written; no SRS change.

How 4.9b reads and builds it (team choices, Class A unless stated):

- "Eligible period" is the existing attempt rules applied when the attempt is created: a Lab start inside the operating
  window of a festival day, or a retrospective record whose `started_at` falls on a festival day, with the eligibility
  and limit checks, and the event not `SETTLED`. Outside it there is no attempt and so no trigger.
- The preserved record is the `ChallengeTrigger` and its attempt: `completed_at`, `started_at`, `submitted_at`,
  `reviewed_at`, and `skip_reason`. The audit log holds the submission, approval and issuance or skip actions.
- A day with no `ACTIVE` pool is waited for until the end (IST) of the day on which the approval was seen.
- A challenge with a required event is not drawn once that event has finished (`RESULTS_PENDING` or later), or the last
  slot of its schedule has ended. A `LIVE` event is still attended; where the challenge needs a registration, there must
  still be a way to register, which includes a pending team invitation before roster lock (no payment condition).
  An event with no schedule is not taken to be over.

Open items (not built):

| ID | Decision needed | Recommendation | Interim (built) |
|---|---|---|---|
| ED-C29 | At a late approval the original day's pool is retired, or has no eligible candidate: should another pool or challenge be offered? Retiring a day's pool therefore decides whether a late approval still gets its challenge. | No; keep the reason on record | Skipped (`NO_ACTIVE_POOL` or `NO_ELIGIBLE_CHALLENGE`) |
| ED-C30 | What is the "eligible period" for a retrospective paper record? | The existing attempt rules | `started_at` on a festival day |
| ED-C31 | Should a skipped but eligible trigger be issuable later (an operator re-issue)? | Decide with the festival-end wording in ED-C28 | No re-issue path; a skipped trigger is final, its data is kept |
| ED-C32 (OWNER, open) | Reconciliation backfills every approval made before the feature went live. The late-approval rule (ED-C28) does not cover this. Should those approvals get a challenge? | OWNER to decide; the alternative is a challenges-live-since marker, with no trigger for an earlier approval | Every human-approved attempt without a trigger gets one, whatever its date |
| ED-C33 | A challenge tied to a day but naming no event (its description refers to something that has passed): may it be drawn on a later day for a late approval? | Admin words day-pool challenges so they stay completable, or marks the event they need | Drawn like any other; nothing tells the system it is day-tied |

### ED-C34: a required event that can no longer be joined (17 December, 4.9c)

SRS v1.4 gives no rule for an event that goes live, ends, is cancelled or fills up after a challenge is assigned.
**AI-RECOMMENDED, PENDING OWNER REVIEW:**

- Built: acceptance is refused (409, reason `NO_LONGER_COMPLETABLE`), so no fee is taken; the challenge stays
  `ASSIGNED` and expires at its acceptance deadline. A registration already held counts. An event that needs no
  registration may still be attended while `LIVE`.
- Built: a `LIVE` event with less than `challenge_min_window_minutes` left before its last slot ends is neither drawn
  nor accepted, also where a registration is already held (B-38 read as applying to the event's own end). An event
  with no schedule has no end to measure.
- **Open (not built):** a challenge already accepted, whose event becomes unavailable before the condition is met,
  ends `FAILED` at its deadline and keeps the fee (FR-CHL-23, ED-13). Should the fee be returned, for example on a
  cancellation? Until decided, a coin correction (4.4b) is the only way to return it.

### ED-C35: a condition met, then cancelled or refunded before the reward (17 December, 4.9c review M-1)

**OWNER question, open. Behaviour not changed.**

- FR-CHL-20: "**Payment satisfying a challenge must be webhook-confirmed before the deadline** (FR-PAY-5). A client-side payment success page **must not** satisfy it. Late, failed, cancelled, expired or unverified payment means the challenge **fails** and **no reward is issued**."
- FR-CHL-24: "A challenge reward **must** issue **only when every configured condition is verified**."

As built, a registration or payment condition is recorded once, when met in the window. A later cancellation or refund
before the reward (while evidence or a staff check is outstanding, or a reward is blocked) does not clear it. Should the
challenge then fail, or the reward stand?


## Entries carried over from `phase-4/business-modules` (17 December)

Copied unchanged; they were missing from this branch.

| ID | Decision needed | Recommendation | Interim (built) |
|---|---|---|---|
| ED-C23 | The coin value of inventory and the "margin" for the top-up stock guard (FR-TOP-6a to 6c). The SRS gives neither | Admin-set settings: a coin value per inventory item, and a margin percentage. Build nothing until you supply the rule | 4.11b2 (the stock guard) is not built; top-ups work without it |

### ED-40, ED-C24 and ED-C25: from the 4.11b integrity review (11 December, 23:45)

- **ED-40 (Class B, AI-RECOMMENDED — PENDING OWNER REVIEW): a coin-expiry extension never debits participants afterwards.**
  - Linked expiry from hold releases and bonuses fires only for marks of runs that are not SUPERSEDED, and only while the `coin_expiry_at` currently in force is not later than the marking run's timestamp.
  - Unsure cases favour participants.
  - Setting the timestamp back to a superseded value starts a new run (a partial unique key excludes SUPERSEDED runs).
  - Implemented on `wip/4.11b-expiry-sweep`.

| ID | Decision needed | Recommendation | Interim (built) |
|---|---|---|---|
| ED-C24 | Should a linked expiry still fire after a COMPLETED run, when the Admin later extends the expiry? | No: after an extension nothing is expired (ED-40) | As recommended |
| ED-C25 | The minimum size of an expiry cohort. A campus cohort can currently hold a single NMIMS participant | A minimum of 10 participants (a cohort that small is effectively an individual) | **No minimum is enforced.** Every apply shows the count in its dry run, needs a reason and is audited. You set the minimum |

### ED-C26: team registration reward cap (12 December, 20:10) — OWNER DECISION (Class C, APPROVED by the owner)

- **Decision (owner, 12 December 2026):** the total coin reward issued for a team registration is capped at the configured reward amount `R` (the event's configured registration reward). The reward is distributed equally among the eligible team members. SRS v1.4 is not modified; this is a decision under FR-REG-16 ("divided equally among all team members"), which it reads as an upper bound on the team total.
- **Rationale:** total reward issuance for one team must never exceed its configured reward, however the team grows or changes. It closes the 4.6c1 review finding M-1 (a newcomer who joined an already-confirmed team received the earlier full share, so a team could issue up to `max_team_size x ceil(R/min_team_size)` coins).
- **Rounding (deterministic; never exceeds `R`):** with `n` eligible members at the moment of an issuance, each gets `floor(R / n)`, and the remainder `R mod n` is given one coin each to the first `R mod n` members in ascending registration id order (leader first when the leader's registration has the lowest id). The old `ceil(R / n)` rule, which could issue more than `R` (50 over 4 members gave 52), is retired. The rule depends only on `R`, `n` and the registration ids, so a replay computes the same shares.
- **Invariant:** at every moment the team's net issuance (`REGISTRATION_REWARD` credits minus the linked reversals of those rewards) is at most `R`. The invariant covers initial confirmation, new members joining a confirmed team (they share only what is still unissued; nobody already confirmed is debited retroactively), removal and replacement (a removal reverses that member's reward exactly once and returns that amount to the unissued pool), size changes, reconfirmation after a demotion below the minimum (no second issuance for rows that kept their coins, ED-37), repeated requests (idempotent per registration reference) and concurrent membership changes (all computed under the ledger and order locks).
- **Audit:** every issuance and reversal stays an append-only ledger entry linked to the registration reference and the team's correlation id. The detailed mechanics (pool accounting for joiners and replacements) are written in `docs/phase-4/4.6c1-SLICE-RECORD.md` and reviewed independently before `TEAM_CHECKOUT_ENABLED` can be switched on.
- **Flag:** `TEAM_CHECKOUT_ENABLED` stays False until the 4.6c1 follow-up findings and this decision are implemented, 4.6d1 passes, independent security and business-logic reviews approve, and a full integrated regression passes. It is never enabled automatically.

## Phase 4 decision status (17 December, 13:35)

Owner instruction of 17 December, 13:32: build everything that can safely be built, keep unapproved settings inactive, and ask only for decisions on business rules, financial values, institutional policy or participant entitlements. Nothing below is marked approved by that instruction except where stated.

Classes: **A** build fully from approved requirements; **B** build configurable, inactive until approved; **C** safe reversible default; **D** needs an owner decision before it can be built.

| ID | Status | Class | Engineering interpretation and safe approach | Setting | Owner approval needed | Modules | Remaining dependency |
|---|---|---|---|---|---|---|---|
| ED-C23 | Open | B | Coin value of stock is `InventoryItem.price_coins`. Guard per the literal FR-TOP-6b reading: closes when spendable coins minus free stock value reaches the margin, in coins. Evaluated on request; an already started top-up is honoured; figures and formula as 4.11b2 record Q3 to Q7 | Margin, no default; unset means off | Formula basis, margin value, and whether to enable | topups, festival, portal Settings | None for the build |
| ED-C26 | Owner approved (12 Dec) | A | Code unchanged. Draft the SRS v1.5 erratum; v1.4 untouched | None | Issuing the erratum | registrations, docs, traceability | AT-REG-06 stays held until issued |
| C-1 | Owner instructed build (17 Dec) | A | Scoped figures per role on the existing Home page, server-enforced within ED-35 and ED-C16. `VIEW_ANALYTICS` stays Admin only. No student personal or welfare data | None | None further | analytics, access, portal | None |
| C-2 | Owner instructed build (17 Dec) | A, columns C | Assigned events only, audited. Columns (AI-recommended): Unique User ID, name, registration state, checked-in. Never email, mobile or welfare data | None | Only to widen the columns | reconciliation exports, access, portal | None |
| ED-C32 | Open | B | Optional challenges-live-since marker; unset keeps today's backfill | Marker | Whether pre-launch approvals earn a challenge, before launch | challenges | None for the build |
| ED-C35 | Open | B | Re-check of conditions at reward time behind a switch, off keeps today's behaviour | Switch | Whether a later cancellation or refund forfeits the reward | challenges | None for the build |
| ED-C34 | Open (fee return) | C | Keep the stricter built default; a coin correction returns a fee | None | Whether a fee is returned automatically | challenges | Automatic return is not built without it |
| ED-C24, ED-C25, ED-40 | AI-recommended | C | As built | None | Review; a minimum cohort size if wanted | ledger | None |
| ED-44 and other AI-recommended entries | Pending review | C | As built | None | Review | various | None |
| ED-C14, ED-C21, ED-C22 | Open | B | Purge built; no real export or purge | Retention period | Institutional retention and purge governance | privacy | Activation only |
| ED-C13, ED-C15 | Open | B | Accommodation built; intake CLOSED | Intake mode | Permission and opening | accommodation | Activation only |
| ED-C8, OD-01 to OD-04 | Open | B | Adapters configurable; no live gateway, email or hosting | Deployment settings | Providers and accounts | payments, notifications | Activation only |

## Owner decisions of 17 December 2026, 17:00 IST

The owner answered `PHASE-4-OWNER-DECISIONS.md`: every recommendation in Parts 1 and 2 is accepted except the payment gateway. These entries supersede the earlier "pending owner review" and "open" labels; the earlier text is kept as history. Institutional items (Part 3) are NOT approved by this. Part 4 stays deferred.

**Payment gateway (OD-01; numbers 27 and 36): OPEN.** No provider is selected. ED-31 and SD-120 B1 naming Razorpay are not approval of any provider. Build provider-neutral payment engineering only; no live payments.

### Choices (Part 1)

| No. | ID and question | Decision | Engineering |
|---|---|---|---|
| 1 | ED-C35 A challenge condition was met, then the registration or payment was cancelled or refunded before the reward (REG:478) | OWNER-APPROVED: Re-check at reward time; the challenge fails | To build |
| 2 | ED-C34 The required event becomes unavailable after the fee is paid (REG:466) | OWNER-APPROVED: Return the fee automatically when the organisers cancel the event | To build |
| 3 | ED-C32 Approvals made before the challenge feature went live (REG:463) | OWNER-APPROVED: No challenge for them; add a go-live marker | To build |
| 4 | ED-C23 Formula of the top-up stock guard (REG:496, P4/4.11b2 §3 Q1) | OWNER-APPROVED: Close when spendable coins minus stock value reaches a margin in coins | In build |
| 5 | ED-C23/Q3 to Q9 Guard details (P4/4.11b2 §3) | OWNER-APPROVED: Q3 spendable coins; Q4 judge current figures; Q5 same stock as the dashboard; Q6 reopen automatically; Q7 honour a started top-up; Q8 credit a capture after a manual close; Q9 generic participant message | In build |
| 6 | ED-C25 Minimum size of a coin-expiry group (REG:509) | OWNER-APPROVED: Minimum of 10 | To build |
| 7 | ED-C20 A team ready before roster lock but not yet confirmed by the system (REG:375) | OWNER-APPROVED: Confirm it | To build |
| 8 | ED-C20b (= 4.6d/B-2) A team whose payment lands after roster lock (P4/4.6d §0.5) | OWNER-APPROVED: Confirm if the team was complete at lock | To build |
| 9 | ED-C2 An accommodation payment captured too late (REG:150) | OWNER-APPROVED: Refund outside the system | Per current behaviour |
| 10 | ED-C10 A top-up paid in time that can no longer be credited (REG:174) | OWNER-APPROVED: Refund outside the system and email the participant | To build |
| 11 | 4.6f/C-1 Who gets the winner coin reward (P4/4.6f §0.4) | OWNER-APPROVED: First place only | Per current behaviour |
| 12 | 4.6f/C-2 Must a winner have checked in? | OWNER-APPROVED: No, keep the warning | Per current behaviour |
| 13 | 4.14b2 A coin reversal that was filed and rejected blocks festival close-out (P4/4.14b2 record) | OWNER-APPROVED: An Admin waiver with a reason, audited | To build |
| 14 | ED-C27 (= ED-41) More than one reward per Mystery Quest | OWNER-APPROVED: Once only | Per current behaviour |
| 15 | ED-C24 (= ED-40) Expiry date extended after a sweep | OWNER-APPROVED: Nothing more is expired | Per current behaviour |
| 16 | Payment on time, processed late (new; `payments/processing.py:265`) | OWNER-APPROVED: Judge by when the verified notice was received | To build |
| 17 | N-6 Suspending a staff account leaves its permission grants (acceptance package:845) | OWNER-APPROVED: Revoke grants on suspension | To build |
| 18 | N-3 Expired temporary password (acceptance package:842) | OWNER-APPROVED: Require a fresh issue, as FR-RBAC-14g says | To build |
| 19 | N-5 Sign-ups never verified (acceptance package:844) | OWNER-APPROVED: Expire after 7 days (you may change the number) | To build |
| 20 | N-7 One Admin can set the other's temporary password | OWNER-APPROVED: Allow, and notify the affected Admin | To build |
| 21 | 4.6a2/I2 A Coordinator of two events can see they share one order (P4/4.6a2 §2a) | OWNER-APPROVED: Remove the order reference from staff views | To build |
| 22 | SQC-7 May a reviewer decide a flag they raised? | OWNER-APPROVED: Yes, audited | Per current behaviour |
| 23 | Coin Manager reads all Mystery Quest set-ups (new; `mystery_views.py:135`) | OWNER-APPROVED: Only their own proposals | To build |
| 24 | LB-C1 Names on public leaderboards | OWNER-APPROVED: None until the institution approves | Per current behaviour |
| 25 | MQ-C1 May Vendors confirm booth visits? (P4/4.8d-e-4.9 plan) | OWNER-APPROVED: No, unless limited to their own stall visit | Per current behaviour |
| 26 | FR-PRD-1 It cites a gamification SRS v1.1 that was never supplied | OWNER-APPROVED: Treat SRS v1.4 as complete and record it | Per current behaviour |
| 27 | Live payment adapter (ED-31 says built; only the fake one exists) | **OPEN**: payment gateway deferred by the owner | Not to be built for any provider |
| 28 | C-2 columns Coordinator export (your 17 Dec instruction; columns are mine) | OWNER-APPROVED: User ID, name, state, checked-in | In build |
| 29 | Backup push. 55+ commits exist only on this laptop; history contains a handover note with your name, email and a local path | OWNER-APPROVED: Push `int/final` and the three work branches to the private GitHub repository | Per current behaviour |
| 30 | 4.15b/C-8 May the purge delete immutable result files and clear IDs in result rows? | OWNER-APPROVED: Yes, through a purge-only guard | To build |
| 31 | 4.15b/C-10 Clear external handles stored on attempts? | OWNER-APPROVED: Yes, same guard | To build |
| 32 | 4.15b/C-11 Replace team names chosen by participants? | OWNER-APPROVED: Yes | To build |
| 33 | 4.15b/verification_reason Clear staff free text on accounts? | OWNER-APPROVED: Yes, like other mutable reasons | To build |
| 34 | 4.15b/L-8 Delete the export copy at completion? | OWNER-APPROVED: Keep 30 days | Per current behaviour |
| 35 | 4.15b/approver Must a different Admin record the institutional approval? | OWNER-APPROVED: Yes | To build |
| 36 | 4.15b/C-9 Drop the raw payment webhook payload? | **OPEN**: payment gateway deferred by the owner | Not to be built for any provider |

Notes: ED-C2 (no. 9) records the owner's position; finance agreement and an SRS v1.5 erratum are still needed. LB-C1 (no. 24) publishes no names until the institution approves. No. 29 authorises the backup push of `int/final` and the three named work branches, including the history holding the handover note.

### Built defaults confirmed (Part 2): OWNER-APPROVED as built

| ID | Approved behaviour |
|---|---|
| ED-01 | Signed-in pending or rejected users may verify, resend, reapply |
| ED-02 | Email change sends a notice to the old address |
| ED-03 | Registration cannot open while a prerequisite is unannounced |
| ED-04 | A prerequisite bought in the same checkout does not count |
| ED-05 | No cooldown after an unpaid expiry |
| ED-06 | At most 5 redemptions waiting per participant |
| ED-07 | One registration per team member; held slots for people without accounts |
| ED-08 | Coordinator roster access is read-only |
| ED-09 | After lock only an Admin changes a team; no additions |
| ED-10 | Event cancellation is a marker with no refund path |
| ED-12 | Expiry takes balance minus holds, then expires later releases |
| ED-13 | Participants may withdraw; the fee is kept |
| ED-15 | Every SideQuest approval needs a human, except in-system Mystery |
| ED-16 | Both import identities must match, else review |
| ED-17 | Mystery Quest counts as a first SideQuest |
| ED-18 | Proctor flags; only a reviewer disqualifies |
| ED-19 | Accommodation review off by default; lapsed holds expire |
| ED-20 | Prerequisite rules extended to edits, archive and concurrency |
| ED-21 | A payer suspended before capture is paid but not confirmed |
| ED-22 | Payment timeout before hold lapse fails the order |
| ED-23 | Whole coins per rupee |
| ED-24 | Top-ups in whole rupees |
| ED-25 | No top-ups after spending closes |
| ED-27 | One accommodation yes/no preference per account |
| ED-32 | Gender declared for someone else is not saved to their profile |
| ED-33 | Welfare data shape: per occupant, purgeable, Admin-only, audited |
| ED-36 | Gender kept with booking; welfare access notes purged |
| ED-37 | Team demotion reverses only the removed member's coins |
| ED-38 | One coin reversal function (technical) |
| ED-39 | Submitting results never voids a registration mid-payment |
| ED-44/CL-17 | A challenge payment counts only from a signed webhook |
| ED-44/CL-19 | Registration and payment count from assignment to the deadline |
| ED-44/CL-20 | A Coordinator needs review permission to verify evidence |
| ED-44/CL-21 | Only the payer meets a payment condition |
| ED-44/CL-22 | One evidence submission per assignment |
| ED-44/CL-23 | Challenge reward reversal is not blocked by a settled event |
| ED-44/CL-24 | Coin Manager sees assignments, never evidence files |
| ED-C29 | Retired or empty pool at late approval: no challenge |
| ED-C30 | Paper record eligibility follows existing attempt rules |
| ED-C31 | A skipped challenge is never re-issued |
| ED-C33 | A day-tied challenge with no event may be drawn later |
| ED-C21 | 24-hour purge cooling-off, other Admin can halt |
| ED-C22 | Gender kept until retention is set |
| 4.6c/B-2 | An invite to an unverified account is held until activation |
| 4.6c/B-3 | No team checkout at or after roster lock |
| 4.6c/B-4 | A held slot binds when an account takes that SAP ID |
| 4.6d/B-1 | Plan's cancellable states and phases |
| 4.6d/B-3 | Unconfirmed rows are voided when results are pending |
| 4.6d/B-4 | Admin may intervene before lock too |
| 4.6d/B-5 | Payer is emailed when cancellation closes an unpaid order |
| 4.6d/B-6 | A cancelled event stays listed, flagged; the cascade continues |
| 4.6d/B-8 | Closing a cancelled event's order also voids sibling items |
| 4.6e/B-1 | Volunteers may check in by typed key |
| 4.6e/B-2 | QR check-in only while live; manual also after |
| 4.6e/B-3 | A restricted account's QR is refused |
| 4.6e/B-4 | No team check-in before roster lock |
| 4.6e/B-5 | No check-in undo |
| 4.6f/B-1 | No ties |
| 4.6f/B-2 | Events with no placings need a note |
| 4.6f/B-3 | Results may be revised before finalisation |
| 4.6f/B-5 | A cancelled winner blocks finalisation |
| 4.7b1/B-1 | Platform emails go to active participants not opted out |
| 4.7b1/B-2 | Unpublishing cancels unsent emails |
| 4.7b1/B-3 | Email preference is on until turned off |
| 4.11b/B-1 | Global expiry includes suspended participants |
| 4.11b/B-2 | Coins credited after a sweep are not expired by that run |
| 4.11b/B-3 | Expiring a group does not close its spending |
| 4.12b1/B-1 | Settlement divergence tolerance is zero |
| 4.12b1/B-2 | Stall corrections are flagged, not divergent |
| 4.12b1/B-3 | Coin Manager views and reconciles but cannot export |
| 4.13/B-2 | No participant cancellation of accommodation |
| 4.13/B-3 | A failed payment may be retried until the hold ends |
| 4.13/B-4 | Eligibility judged at submission |
| 4.13/B-5 | Rejected or expired applicants may apply again |
| 4.13/B-6 | The applicant is always one of the occupants |
| 4.13b/B-1 | Warden export includes completed stays |
| 4.13b/B-2 | Delta export lists later removals |
| 4.13b/B-3 | "Other" campus shown without the typed name |
| 4.15b/B-1 | Retention counts from reconciliation close-out |
| 4.15b/B-2 | Purge is Admin-started, never automatic |
| 4.15b/B-3 | Export excludes welfare data and ID files |
| 4.15b/B-4 | Staff free text in editable rows is cleared |
| 4.15b/B-6 | Purge covers every participant, not staff |
| 4.15b/B-8 | Consent and type fields are kept; campus cleared |
| 4.15b/B-9 | A purged person may sign up again |
| 4.12b2/C-1 | Each stall is run by its Vendor account holder |
| 4.12b2/C-2 | Each Vendor login belongs to one named person |
| SQC-4 | Staff duty accounts are individual, created by you |
| B-22 (SRS) | A pass is an approval plus an optional tier threshold |
| B-24 (SRS) | External identity is a staff-recorded handle |
| B-25 (SRS) | Leaderboard rewards are a table per activity and tier |
| B-27 (SRS) | Handover by short redemption code, pending list as fallback |

## Owner clarifications of 17 December 2026, 17:15 IST

Source: the owner's written instruction (the owner states he is President of NMIMS TechFiesta'27 and the developer overseeing the platform). "Owner" decisions are recorded as such; none of them is an institutional approval. Earlier entries are kept unchanged.

| Existing ID | Type | Record | Still open |
|---|---|---|---|
| ED-C14 | Institutional fact, reported by the owner | The college has granted permission to store data. This is not blanket approval of sensitive-data collection, retention, deletion, export, access or offline copies. The launch gate is unchanged: the approval reference and retention period are not set | Written reference, retention period, and the other items above |
| ED-C5, OD-15 | Owner decision | Gender values are Male and Female | None for the values |
| ED-33 (ACC-2), ED-C12 | Owner requirement, additional | The accommodation form collects: whether accommodation is required; number of days (calculated from or validated against the dates); check-in date and time; check-out date and time; city travelling from; emergency contact name, relationship and phone. Collected only when accommodation is requested | **Contradiction:** this list omits the medical and accessibility declarations that ACC-2 made required and not removable. They stay required until the owner says otherwise |
| ED-35, ED-36 | Owner, unchanged | Emergency contact details are sensitive: not in public views, exports, URLs, analytics or logs; only authorised accommodation personnel. Today that means the two Admins (ED-35); no new role is created | Whether anyone else is meant by "accommodation personnel" |
| ED-C15, ED-34 | Unchanged | Accommodation intake stays CLOSED | Institutional requirements |
| ED-C3 | **Proposed** by the owner for Finance and Legal | Organiser cancels a paid event: full refund of the event fee | Institutional approval |
| ED-C2 | **Proposed** | Accommodation payment received and no place available: full refund | Institutional approval |
| ED-C11 | **Proposed** | A participant who cancels accommodation independently gets no refund, with clear disclosure before payment. No participant cancel route exists (4.13/B-2) | Institutional approval |
| ED-C10 | **Proposed** | A top-up paid but not creditable: refund of the amount paid | Institutional approval |
| ED-C2, C3, C10, C11 | Owner | All refunds stay outside the portal until the gateway and the institutional refund process are approved. Gateway OPEN; no live payments | |
| N-4 | Owner decision | The official student email domain is `nmims.in`; NMIMS sign-up and the OTP use that address. External participants are not affected | None |
| ED-35, SD-121 | Owner, adds detail | President and Vice President hold separate administrator accounts on individual official college addresses (the cap of two already exists) | The exact staff domain is taken to be `nmims.in` |
| SD-97 (b) | Owner decision, supersedes the pending "institutional recovery process" | No two-person institutional lockout workflow. Recovery stays with verified identity and official email; no permanent bypass | A written procedure for the case where both Admins lose their mailboxes |

OTP rules (single use, configurable expiry, attempt limit, resend throttle, no enumeration, no code in audit or logs) restate existing requirements and need no new decision ID.

## Owner decisions of 17 December 2026, evening (20:30 to 22:55 IST)

Source: the owner's written instructions, as recorded in the Phase 4 handover (`PHASE-4-HANDOVER.md`, kept outside the repository). The owner states they head the institution. Every row is an **OWNER DECISION**. None is recorded here as a separate institutional, finance or legal approval, and no approval reference has been supplied. Earlier entries are kept as history; where this section differs, this section is later.

Some answers were given against item letters (D1 to D8, F2 to F9) from a question list that is not in the repository. Where the handover does not say what a letter refers to, only the letter and the answer are recorded.

| ID | Time (IST) | Record | State in code (`3c53d95`) | Still open |
|---|---|---|---|---|
| ED-C36 | 20:30 | Execution, commits and pushes of the Phase 4 branches and of the verified `int/final` are authorised. **Not** authorised: `main`, deploy, a payment gateway, live payments, team checkout, real accommodation intake, the purge. No force-push, history rewrite or branch deletion | No application change | The items not authorised |
| ED-C37 | 22:10 to 22:14 | Accommodation is free through the portal: the portal takes no payment from anyone and computes no amount. NMIMS students from the university's other campuses stay free. External participants are eligible and pay **cash to the warden, who decides the amount**; food (breakfast, lunch, dinner) is included. An Admin sets the number of places separately for boys and girls, counted in persons. Check-in and check-out date and time are collected; the details go to the warden for room allotment. Intake stays CLOSED. The interim readings of 22:11 and 22:12 (a portal-computed per-day charge, cash-received tracking) are superseded by the 22:14 answer | Built (4.13d, `accommodation.0010`) | The values: places, eligible campuses, window, nights |
| ED-C38 | 22:33, 22:39, 22:55 | Retention (D2, D3): keep all student and participant data, welfare data included, at least **180 days**; the owner may delete manually if required. D6: purge uploads after 180 days. D8: exports 30 days, logs 180 days. The existing shorter clean-ups stay (never-verified sign-ups 7 days, the SD-90 and SD-92 retention jobs, the export copy) | Settings are unset until an Admin enters them. The code accepts 1 to 3650 days and does **not** enforce a minimum of 180. No age-based deletion of logs exists in the application | Written approval reference; who enforces the 180-day log period (hosting) |
| ED-C39 | 22:33 | Refunds R1 to R5 approved as recommended. R2 and R3 now concern only the external cash the warden handles. All refunds stay outside the portal. This replaces the "Proposed" label of 17:15 for the owner's part; finance and legal agreement is not recorded | No refund code, as before | Finance and legal agreement |
| ED-C40 | 22:33 | Account recovery I1 to I3 approved: identity checked in person (college ID card; external participants a government photo ID), then **one** Admin restores the account with a written, audited reason | Built (4.4R record) | SRS v1.5 errata |
| ED-C41 | 22:39 | D1 approved. D4 approved: two Admins (the purge approval is recorded by a different Admin from the one who starts; see decision 35) | D4 built. D1: the question text is not in the handover | What D1 refers to, for the record |
| ED-C42 | 22:39 | D5: an Admin can download an emergency sheet to keep offline or print. **Replaces ED-C18** ("no offline copy of welfare data") | Built (4.13d section 4) | None |
| ED-C43 | 22:39, 22:55 | D7: no new ID upload. Students and external students bring their student ID card and Aadhaar (or another government photo ID) when visiting campus, and are told so. Aadhaar must not be the only accepted option. The message is also in the registration confirmation email | Built: accommodation config and both accommodation emails, and the registration confirmation email | Whether this removes the existing mandatory ID upload at external sign-up (FR-TEAM-10, AT-ACC-09). Unchanged until answered |
| ED-C44 | 22:39, 22:55 | F4: staff review on. F5: approved the accommodation terms and the emergency procedure wording. F9: no names on leaderboards | Terms built. **The emergency procedure wording is not built**: the module has no field for it or for a warden telephone number (4.13d section 5). F4 is a setting an Admin must switch on. F9 matches the build | Confirm that F4 means the accommodation review setting; whether to build the emergency procedure field |
| ED-C45 | 22:39 | F2: values to be supplied later. F6 and F7: approved, values entered later | Nothing assumed | The F2, F6 and F7 values |
| ED-C46 | 18 Dec 03:12 | The warden phone number will be hard-coded later; no field is built now | No warden number is shown yet | The number |
| ED-C47 | 18 Dec 03:13 | "Travelling from" (city) stays in the data download made before deletion | No code change | - |
| ED-C48 | 18 Dec 11:42 | **Example A, team registration: approved.** Proceed with the existing team registration rules as defined in the SRS unless a specific conflict is found. Map related requirements and acceptance tests. A business approval only; no requirement is marked fully tested because of it | **Conflict found:** the SRS v1.4 FR-REG-16 rounds each share up (50 over 4 = 13 each, 52 issued), while the build follows the owner's cap of 12 December (ED-C26: 13, 13, 12, 12, total 50). AT-REG-06 stays held at Partial | Which rule stands for the registration reward (question 1 in the owner summary) |
| ED-C49 | 18 Dec 11:42 | **Example B, accommodation payment policy: approved with a rule.** NMIMS participants pay nothing. Participants from other colleges pay, in cash handed directly to the hostel warden. No online accommodation payment. The system must tell the two groups apart and **record cash collection: status, amount, date, and who collected or verified it**, with accountability and an audit trail | Group split and no online payment: built (ED-C37, 4.13d). **Cash record: not built.** 4.13d removed every amount, status and payment field from the portal; the warden export has no amount column; the portal computes no amount | **Needs a new slice (proposed 4.13e).** It reverses part of ED-C37 ("the portal ... computes no amount"), so the points in question 2 of the owner summary must be decided first |
| ED-C50 | 18 Dec 11:42 | **Example C, account recovery: approved.** Proceed with the recovery workflow; keep identity verification, authorisation, audit and protection against unauthorised access; complete the related acceptance tests and security checks | Built (4.4R). Acceptance tests AT-ACC-15, AT-ACC-48, AT-ACC-52 are Tested; the security review found nothing critical or high in it | No penetration test has been run. The owner states this is a business decision, not a security certification |
| ED-C51 | 18 Dec 11:52 | **Owner answers to ED-C48 and ED-C49.** (1) **Team reward split: Option 2.** The reward is never exceeded by rounding (50 over 4 = 13, 13, 12, 12). The cap-based build stays. Where possible the extra coins rotate across members in later distributions, and the allocation is recorded clearly. The errata resolves the conflict with FR-REG-16. (2) **Accommodation cash record: approved with conditions.** An Admin records cash on the hostel warden's behalf; **no warden login**. The warden decides each external participant's amount; the system only records the amount the warden confirms and never calculates or imposes a charge. NMIMS participants are shown as 0 rupees. External participants pay cash to the warden. Statuses: Not Collected, Collected, Cancelled. Each record holds the amount, collection date, recording Admin and the warden's confirmation. Records are never edited or deleted: a wrong entry is cancelled with a mandatory reason and a corrected entry is made. Cash refunds are recorded too (amount, date, reason, responsible person). Retention at least 180 days, or longer where an institutional or legal rule requires. No online accommodation payment. Built as a separate slice, 4.13e | (1) Cap built; rotation of extra coins not built. (2) Not built; 4.13e | Business approval only: not technical sign-off or deployment authorisation. Finance and legal agreement to the cash handling is not recorded |

Still unanswered at 22:55: errata approval (ED-C9), the exception list (acceptance of requirements without full test evidence), and the institutional approval reference. The payment gateway stays OPEN.

ED-C49 amends ED-C37 once the cash record is specified: until then ED-C37 stands as built. ED-C48 to ED-C50 are the owner's business approvals of 18 December and are not technical sign-off, security certification or authorisation to deploy.

Effect on earlier entries: ED-C2 (late accommodation capture) and ED-C11 cannot arise for new applications, since no accommodation payment can be started; historic charged rows keep their old rules. ED-C18 is replaced by ED-C42. The 17:15 note that the accommodation form list omitted the medical and accessibility declarations is unchanged: they stay required.

## Implementation choices made by the engineering agents (17 and 18 December 2026)

These are **not** owner decisions. The agents made them while building the decisions above. Each was checked against the code at `3c53d95`. **AI-RECOMMENDED, PENDING OWNER REVIEW: the owner may overrule any of them.**

| ID | Relates to | Choice as built | Consequence to weigh | Where |
|---|---|---|---|---|
| ED-45 | Decisions 7, 8 | A team with a member suspended at roster lock is not complete: it is voided. A later reinstatement does not confirm it. The same applies if a member is suspended after lock but before the lock job or a late capture has processed the team, because current account state is checked too | A suspension can cost the whole team its place | `registrations/readiness.py` (`reason_at_lock`, `_suspended_at`, `cheap_reason`), `roster_lock.py` |
| ED-46 | Decision 16 | An undecided on-time capture notice holds its payment open only until **24 hours after the payment deadline**. Then the payment expires, an error is logged and reconciliation lists the receipt | Narrows decision 16: a payment made in time whose processing fails for that long is treated as expired and needs an Admin | `payments/notices.py` (`GIVE_UP_AFTER`) |
| ED-47 | Decisions 7, 8 | Eligibility is **not** judged as of lock, because eligibility values have no history. It is judged as it stands when the team is processed. Membership, team size limits and suspensions are judged as of lock | A profile change after lock can void, or complete, a team | `registrations/readiness.py` |
| ED-48 | Decision 1 (ED-C35) | Any `REFUNDED` receipt on the registration's successful payment blocks an unissued challenge reward; the refunded amount is not compared | A partial refund fails the challenge | `challenges/facts.py` (`condition_withdrawn`) |
| ED-49 | Decision 2 (ED-C34) | A challenge left `COMPLETED` with its reward blocked because the account is suspended is ended if the organisers cancel the required event, and the fee is returned | The participant gets the fee back, not the reward | `challenges/cancellation.py`, `rewards.py` |
| ED-50 | FR-ANL-3 | The "Housed: <gender>" dashboard figures have **no drill-down**, and the housed list carries no gender and has no gender filter | These figures cannot be reconciled from the portal | `analytics/reports/dashboard.py`, `datasets.py` |
| ED-51 | Decision 33 | The purge also clears the reviewer's `verification_reason` on challenge assignments | Reviewer free text about a purged participant is not kept | `challenges/purge_hooks.py`, `privacy.0003` |
| ED-52 | Security review, 18 December | Everyone named on someone else's accommodation booking is emailed. No accept or remove-myself step was built (open for the owner) | A named person can object to the organisers but cannot leave the booking alone | `accommodation/submission.py`, `emails.py` |
| ED-53 | Security review, D5 | The emergency sheet lists only stays departing today or later; each download emails the other Admins; warden exports are limited to 5 per Admin per hour | Past stays are not in the offline copy | `accommodation/emergency_sheet.py`, `export_views.py` |
| ED-54 | ED-C36 retention | A new retention value under 180 days is refused for personal and welfare data. No database check (it needs a migration the owner has not approved) | An older stored value under 180 would still be used | `accommodation/configuration.py`, `festival` settings |
| ED-55 | Owner, 18 December: Admins may edit a tier | A SideQuest attempt keeps the reward and pass thresholds its tier had when the attempt was made; an edit applies to later attempts only (before this, the reward in force at approval was paid) | An Admin who raises a reward does not raise it for attempts already waiting | `sidequest/tier_terms.py` (FR-CFG-15) |
