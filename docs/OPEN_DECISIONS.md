# Open Decisions, Builder's Calls and Engineering Recommendations

**Phase 0 deliverable · Techfiesta '26 Backend & Admin Portal · SRS v1.4 (sha256 `4647b826…d8d6520e`)**

This register keeps the five kinds of statement apart. Nothing here changes the SRS. Where an item proposes something, it is labelled as a proposal and waits for the owner's approval.

| Class | Where it lives | Meaning |
|---|---|---|
| **SRS-REQ** | SRS body; traced in `REQUIREMENT_TRACEABILITY.md` | Normative requirement text |
| **SRS-DECISION** | SRS Appendix A (A-01 … A-78, 83 entries) | Owner-approved and binding |
| **SESSION-DECISION** | §D below (SD-xx) | Approved by the Team B lead during the 2026-12-06 planning session |
| **INTERPRETATION** | §E below (I-xx) | An engineering reading of SRS text, accepted by the owner. None changes SRS meaning |
| **BUILDER-CALL** | §B below (B-xx, from SRS Appendix B) | The SRS author's call. Status is as stated in the SRS |
| **ENG-RECOMMENDATION** | §C below (TB-xx) | **Proposed by the engineering analysis; not established by the SRS.** Pending approval |
| **UNRESOLVED** | §A below (OD-xx) | Needs an owner decision; no safe inference exists |

Conflict IDs (`C-xx`) and gap IDs (`G-xx`) refer to `SRS_ANALYSIS.md` §4 and §5.

---

## A. Unresolved owner decisions (OD-xx)

**Blocks** names the earliest roadmap phase that cannot complete without the answer (see `IMPLEMENTATION_ROADMAP.md`). Every **Recommendation** is an engineering opinion, not a decision.

| ID | Decision needed | Blocks | Recommendation |
|---|---|---|---|
| OD-01 | Payment gateway selection and merchant onboarding | 4.5 live integration (provider-neutral build can proceed) | Keep the provider-neutral adapter (ARCHITECTURE §12); choose before Phase 4.5 ends |
| OD-02 | Email provider and verified sender domain | 2 (production email only; dev uses a console backend) | Any transactional provider with SMTP or API and delivery webhooks |
| OD-03 | Production file storage | 2 (external signup ID upload in production) | Private DigitalOcean Spaces bucket, served only through authenticated download views |
| OD-04 | Team A production origin(s) and domain layout | 2 (cookie and CSRF settings); 5 | Serve the API and both frontends under one registrable domain, e.g. `api.` / `www.` / `admin.` |
| OD-05 | Ledger hold accounting, and the status of `TOPUP_PENDING` / `VENDOR_SETTLEMENT` as ledger entries | 4.4 | See detail |
| OD-06 | What a "campaign or coin group" is for scoped expiry | 4.11 (AT-TOP-11f) | See detail |
| OD-07 | Prediction payout formula ("bonus multiplier or payout basis") | 4.10 | See detail |
| OD-08 | What the expiry sweep does to coins under an active hold | 4.11 | See detail |
| OD-09 | Two acceptance-fee forfeit cases that cannot occur as written | 4.9 (AT-CHL-08d) | See detail |
| OD-10 | Challenge deadline model: absolute fields vs offsets from assignment | 4.9 | Store offsets on the definition; compute absolute deadlines at assignment |
| OD-11 | May an Event Coordinator create Volunteer accounts? | 2 | **Decided 2026-12-06** (SD-10): see detail |
| OD-12 | Sign-in for SUSPENDED and REJECTED accounts; how a REJECTED applicant reapplies | 2 | **Decided 2026-12-06** (SD-10): see detail |
| OD-13 | Team registration row model, and slots held for keys with no account | 4.6 | See detail |
| OD-14 | The NMIMS campus list | 2 (seed data only) | **Open: the owner will supply the authoritative list** (SD-13). Team A's seven-campus list is not the production list |
| OD-15 | Gender option values for accommodation | 4.13 | Owner to supply the list the hostel office uses |
| OD-16 | Is human review mandatory for every SideQuest attempt? What is `REVIEW_REQUIRED`? | 4.8 | See detail |
| OD-17 | Import identity: precedence between the file's Unique User ID and the external-handle join | 4.8 | Both must agree; on disagreement, route the row to review |
| OD-18 | Payment retry on a `FAILED` order; the state of children when an order `EXPIRED`s | 4.6 | See detail |
| OD-19 | Accommodation "Admin review (where configured)"; expiry state for the provisional hold; "uploaded ID" reference | 4.13 | See detail |
| OD-20 | Does "first SideQuest" (first-completion reward, daily-challenge trigger) include the Mystery Quest? | 4.8 / 4.9 | See detail |
| OD-21 | External typing platform | Not blocking v1 (Excel upload mandatory, A-67) | Choose before the festival; test the importer on a real export (§18.3) |
| OD-22 | DigitalOcean deployment shape: App Platform or Droplet(s); managed Redis-compatible store | 7 | Decide during Phase 7 planning; confirm current DO offerings then |
| OD-23 | Python 3.13 (not installed; stale launcher entry) or 3.12 (installed) for development | 1 | **Decided 2026-12-06: Python 3.12** (SD-08) |
| OD-24 | Issue an SRS v1.5 errata for stale or defective text | None (documentation) | See detail. Engineering will follow the resolutions in `SRS_ANALYSIS.md` §4 meanwhile |
| OD-25 | The empty nested `techfiesta-backend/techfiesta-backend/` folder seen at planning time | — | **Closed.** The folder was no longer present when Phase 0 began (removed outside this session). Phase 0 deleted nothing |
| OD-26 | May a Proctor set an attempt to `DISQUALIFIED` directly, or only flag it? (C-28) | 4.8 | See detail |
| OD-27 | What roster powers does an Event Coordinator have? (C-29) | 4.6 | See detail |
| OD-28 | Profile re-verification: where an email-change OTP goes; the OTP purpose for a SAP ID change; the confirming endpoint | 2 | **Decided 2026-12-06**: see detail |
| OD-29 | Reinstating a SUSPENDED account; what "delete" means for staff accounts | 2 | **Decided 2026-12-06**: see detail |
| OD-30 | Which action clears `FORCE_PASSWORD_RESET` | 2 | **Decided 2026-12-06**: see detail |
| OD-31 | What an "approved Volunteer" is, for Proctor grants | 2 | **Decided 2026-12-06**: see detail |
| OD-32 | When the password-reset OTP is consumed | 2 | **Decided 2026-12-06**: see detail |

### Details

**OD-05 — Ledger hold accounting** (C-08, C-09, C-10)
- *SRS text:* §3.3.2 types `PREDICTION_HOLD` and `REDEMPTION_HOLD` as "Debit (held)", `PREDICTION_RETURN` as "Credit", and `PREDICTION_LOSS` / `REDEMPTION_DEBIT` as "Settles hold". FR-LDG-11, FR-DATA-8 and FR-API-25 define *available = confirmed balance − active holds*.
- *Problem:* if a HOLD entry debits the balance, then subtracting active holds again double-counts them. If it does not, a RETURN "credit" on release inflates the balance. `TOPUP_PENDING` ("None") and `VENDOR_SETTLEMENT` ("Internal") are ledger types with no balance effect, and the latter has no natural participant. FR-LDG-3 requires both a participant and a positive amount.
- *Options:*
  - **(a)** HOLD entries move nothing. `balance_after` is unchanged, and the hold's effect lives in `Hold` rows (available = balance − active holds). LOSS/DEBIT entries perform the debit at settlement, and RETURN records the release with zero balance effect.
  - **(b)** HOLD entries debit the balance. Then "confirmed balance" in FR-API-25 means the ledger balance plus active holds, and LOSS/DEBIT entries are zero-amount settlement markers.
  - In both cases `TOPUP_PENDING` and `VENDOR_SETTLEMENT` become records outside the participant ledger, or zero-effect entries.
- *Recommendation:* **(a)**. It matches FR-LDG-11, FR-DATA-8 and FR-API-25 literally, keeps `balance_after` meaningful, and makes AT-PAY-07 (balance recomputed from entries) unambiguous. It needs explicit zero-effect semantics for HOLD and RETURN.

**OD-06 — Scoped coin expiry** (C-11)
- FR-TOP-20, A-43 and A-62 let Admin "apply an expiry policy to a campaign or coin group rather than globally", and AT-TOP-11f expects "only that group's coins expire".
- FR-TOP-26 says the balance is a single pool and "the system does not track which specific coins are being spent". No coin group, campaign or tagging concept is defined anywhere.
- *Options:*
  - (a) A group is a set of participants, so the expiry applies to their whole balances.
  - (b) A group is a set of credit transaction types or sources, which requires per-source lots and contradicts FR-TOP-26.
  - (c) Defer AT-TOP-11f.
- *Recommendation:* (a) if the owner intends participant cohorts; otherwise (c). (b) changes the ledger model.

**OD-07 — Prediction payout formula.** FR-PRD-1 carries the mechanism forward "unchanged in substance" from *Event Coin & Gamification System SRS v1.1*, which was not supplied. FR-PRD-2 names a "bonus multiplier or payout basis per outcome", and FR-PRD-17 rounds up. Whether the multiplier applies to the stake to give the total payout or the bonus alone is not stated. *Needed:* the formula from the Event Coin SRS v1.1, or an owner statement.

**OD-08 — Expiry and active holds.** The expiry sweep (FR-TOP-18) writes `EXPIRY` entries. The SRS doesn't say whether coins under an active prediction hold, which never expires (FR-LDG-19), are expired, or what happens when a market settles after expiry: does a returned stake or bonus land in an expired balance? *Recommendation:* expire only available coins; for holds that settle afterwards, expire the returned amounts in a follow-up sweep. This needs owner confirmation.

**OD-09 — Impossible forfeit cases** (C-12). FR-CHL-10 forfeits the fee when the participant "rejects the challenge after accepting" or "misses the acceptance deadline". The §8.6 state machine has no ACCEPTED→REJECTED transition, and no fee is debited before acceptance, so a missed acceptance deadline has nothing to forfeit. AT-CHL-08d requires "each of the six forfeit cases" to lose the fee. *Options:*
- (a) Add an ACCEPTED→REJECTED (abandon) transition.
- (b) Read the two rows as "no refund arises" and amend AT-CHL-08d.

**OD-11 — Volunteer creation** (C-05). FR-RBAC-2 says staff accounts, Volunteer included, "must be created by Admin". §2.2.4, §2.2.5 and the §2.4 row "Add / remove Volunteers: Event Coord Y" say Event Coordinators create and manage Volunteers. *Recommendation:* allow Event Coordinators to create **Volunteer** accounts only, using the same setup-link mechanism (FR-RBAC-14a). FR-RBAC-2's stated purpose is to ban self-registration, which this preserves.

**OD-12 — Sign-in by state** (TB-44)
- §6.1 says what each state cannot do (register, earn, spend), not whether it can sign in. FR-API-12 implies PENDING_OTP accounts can call `/api/auth/me`.
- NFR-SEC-2 invalidates sessions on suspension, which implies SUSPENDED accounts should not hold sessions.
- FR-TEAM-13 and B-01 say a REJECTED applicant "may reapply" but define no mechanism.
- *Recommendation:* PENDING_OTP, PENDING_APPROVAL and REJECTED may sign in with read-only access to their own state. SUSPENDED is refused with `ACCOUNT_NOT_ACTIVE`. Reapplication reuses the account: the applicant updates details and a new ID document, and the account returns to `PENDING_APPROVAL`.

**OD-13 — Team registration rows and held slots** (C-06, C-07; TB-43)
- FR-PAY-3d, FR-API-20 and §16.2 `OrderLineItem` give one line item and one child registration per event. But FR-REG-24 (each member's own QR, attendance per person), FR-REG-17 (each member's own credit), `Registration.base_coins_awarded` ("this participant's share") and the single `Registration.qr_token` field only work with one Registration row per **member**.
- Separately, the §6.5 diagram and FR-TEAM-22 require an ACTIVE account before an invitation exists. FR-TEAM-24 and AT-TEAM-02 let the leader "hold the slot" for a key with no account.
- *Recommendation:* one Registration per team member (TB-43). The leader's row is linked to the line item; member rows are created on acceptance, share the order, and do not count separately against capacity (FR-REG-9 counts teams). Store a held slot as an invitation in a `PENDING_ACCOUNT` sub-state keyed by the SAP ID or Unique User ID, resolved when that account activates.

**OD-14 — Campus list.** §4.5 defaults to "8 NMIMS campuses + 'Other'" without naming them. Team A's `src/data/fest.js@7411561` lists 7 named campuses plus "Other": Mumbai, Navi Mumbai, Shirpur, Indore, Bengaluru, Hyderabad, Chandigarh. It also collects free text (`campusOther`) when "Other" is chosen, which the SRS NMIMS form ("from the Admin-maintained campus list") does not mention. *Needed:* the authoritative list, and whether "Other" with free text is allowed on the NMIMS path.

**OD-16 — SideQuest approval path** (C-14; TB-59). The §7.8.1 state machine shows `SUBMITTED → APPROVED` on "validation passed, no flag", which reads as automatic. FR-CHL-11a ("approved by human review"), A-72 step 6, FR-CHL-11b and AT-CHL-19 require a reviewer. FR-SQ-37 introduces a `REVIEW_REQUIRED` state that the state machine lacks. *Recommendation:* every attempt needs a reviewer action to reach `APPROVED`. Treat `REVIEW_REQUIRED` as `UNDER_REVIEW`, or add it explicitly.

**OD-18 — Order payment retry** (C-19). When a payment fails, the order goes to `FAILED` and its reservations are released (§5.2a), but the SRS doesn't say whether the participant may retry payment on the same order or must resubmit. `RESERVATION_EXPIRED` says "resubmit". On expiry, children are "voided", but `VOID` is defined as "roster lock passed while still unconfirmed". *Recommendation:* no retry on the same order (resubmit; capacity is re-validated). Expired or failed children take `VOID` with `void_reason` `ORDER_EXPIRED` or `ORDER_FAILED`.

**OD-19 — Accommodation flow gaps** (C-20). Three gaps:
- §12.5 shows "Admin review (where configured)" between `PAID` and `CONFIRMED`, but FR-ACM-10 has no such setting.
- No state exists for an application whose provisional capacity hold expired (FR-ACM-12d).
- FR-ACM-16 cites "an uploaded ID", but the accommodation form collects no upload (it presumably means the external signup ID).

*Recommendation:* add an Admin setting `accommodation_review_required` (default off), an `EXPIRED` application state, and read "uploaded ID" as the account's signup ID document.

**OD-20 — "First SideQuest" scope.** FR-SQ-51 (first-completion reward) and FR-CHL-11 (challenge after "first SideQuest of the day") don't say whether a Mystery Quest completion counts. FR-SQ-57 gives Mystery attempts "the same reward path". *Recommendation:* any approved SideQuest attempt of either quest type counts, consistent with FR-SQ-57.

**OD-26 — Proctor and `DISQUALIFIED`** (C-28)
- §2.3 says a Proctor can "Mark an attempt `FLAGGED`, `UNDER_REVIEW` or `DISQUALIFIED`".
- FR-SQ-40 makes flagging set `FLAGGED` and route to review. FR-SQ-42 gives disqualification to the reviewing SideQuest Manager or Event Coordinator, and §7.8.1 reaches `DISQUALIFIED` only from review.
- *Recommendation:* a Proctor may set `FLAGGED` or `UNDER_REVIEW` and may *recommend* disqualification. `DISQUALIFIED` is set by a reviewer. This keeps FR-RBAC-11's "strictly additive" stance and the reviewer's authority.

**OD-27 — Event Coordinator roster powers** (C-29)
- §2.2.4 says an Event Coordinator can "Manage teams and rosters for their assigned events".
- FR-TEAM-35 says "Only the team leader must be able to add or remove members", and FR-TEAM-42 allows only Admin to intervene after roster lock.
- *Recommendation:* Event Coordinators get read access to rosters and the at-risk report for their events; roster changes stay with the leader, and with Admin after lock.

**OD-24 — SRS errata.** The text to correct in a v1.5 is listed in `SRS_ANALYSIS.md` §4 (resolved conflicts) and §8 (editorial defects): stale stack wording, the external signup state in §15.2 and AT-ACC-10, "default 0" in A-39/A-68, the §7.7 reference field table, the scoping of AT-PAY-18, the §18.4 AT-REG-08 item, six `---` heading defects, the split Account table and three cross-reference errors.

**OD-11 — decision (2026-12-06).** An Event Coordinator may create Volunteer accounts (setup link only, FR-RBAC-14a), reissue their setup links, and suspend or reinstate them. Nothing else: temporary passwords, role changes and every other role stay Admin-only. FR-RBAC-2's purpose, no self-registration, is preserved.

**OD-12 — decision (2026-12-06).**
- `PENDING_OTP`, `PENDING_APPROVAL` and `REJECTED` accounts may sign in, but reach only `GET /api/auth/me`, `POST /api/auth/logout`, `POST /api/auth/password/*` and `PATCH /api/auth/profile`. Every other endpoint refuses them with `ACCOUNT_NOT_ACTIVE`, `APPROVAL_PENDING` or `APPROVAL_REJECTED` (deny-by-default).
- `SUSPENDED` accounts are refused at login with `ACCOUNT_NOT_ACTIVE`, and suspension deletes their sessions (NFR-SEC-2).
- A `REJECTED` applicant reapplies by resubmitting `POST /api/auth/signup/external` with the same email, the account's current password and new details or a new ID document. The account returns to `PENDING_APPROVAL`; its email is already verified (FR-TEAM-8a). A wrong password gets the ordinary "email already registered" error.

*Status (2026-12-06), OD-14:* the owner will supply the authoritative list separately. No campus data is invented. Team A's seven-campus list is not used as the production list, and tests use neutral, test-only campuses (SD-13).

**OD-28 — Profile re-verification** (FR-TEAM-50; §16.2 `EmailOtp`).
- *Problem:* FR-TEAM-50 requires OTP re-verification for an email or SAP ID change. `EmailOtp.purpose` lists only `EMAIL_CHANGE`, and the SRS names neither the receiving address nor the confirming endpoint.
- *Decision (2026-12-06):*
  - An email-change OTP is sent to the **new** address.
  - A SAP ID change uses a new purpose, `SAP_CHANGE` (an owner-approved addition to the §16.2 list), sent to the registered email.
  - Both are confirmed by a signed-in call to `POST /api/auth/otp/verify` with a `purpose` field.
  - Pending values are held in `PendingProfileChange` (TB-29).

**OD-29 — Suspension lifecycle** (§6.1, §2.2.1, FR-AUD-3, FR-DATA-24).
- *Problem:* §6.1 has no way back from `SUSPENDED`. §2.2.1 lets Admin "delete" staff accounts, but audit rows hold foreign keys to the account and can never be deleted.
- *Decision (2026-12-06):*
  - Admin may reinstate a suspended account (`SUSPENDED → ACTIVE`), with a mandatory reason, audited.
  - "Delete" means suspend; accounts are never hard-deleted.

**OD-30 — Clearing `FORCE_PASSWORD_RESET`** (FR-RBAC-14l, FR-RBAC-14p).
- *Problem:* a forced reset answers a suspected compromise. Yet FR-RBAC-14p names `password/change`, which needs only the current password, as the action that clears the state, so whoever holds a stolen password could clear it.
- *Decision (2026-12-06):*
  - `FORCE_PASSWORD_RESET` is cleared **only** by the password-reset flow (OTP to the registered email).
  - `POST /api/auth/password/change` stays reachable, as FR-RBAC-14p requires, but answers `PASSWORD_CHANGE_REQUIRED` for this state and points to the reset.
  - `MUST_CHANGE_PASSWORD` is still cleared by `password/change`.
  - This deliberately narrows FR-RBAC-14p; it is a candidate for the v1.5 errata (OD-24).

**OD-31 — "Approved Volunteer"** (§2.1, FR-RBAC-8).
- *Problem:* Volunteers have no approval step.
- *Decision (2026-12-06):* an approved Volunteer is a Volunteer account in state `ACTIVE` with security state `NONE`.

**OD-32 — When the reset OTP is consumed** (NFR-SEC-9, AT-ACC-23, §15.2).
- *Problem:* NFR-SEC-9 invalidates an OTP "on successful verification". AT-ACC-23 says that after a mismatched confirmation at completion, "the OTP is not consumed and can be reused". §15.2's verify step returns a reset token.
- *Decision (2026-12-06):*
  - Verify issues (or replaces) the reset token without consuming the OTP.
  - Completion consumes the OTP and the token together, in the transaction that writes the new password hash (FR-DATA-27).
  - "Successful verification" in NFR-SEC-9 is read as the completed reset.

---

## B. Builder's Calls register (SRS Appendix B)

Status is read from the SRS:
- **CONFIRMED:** "CONFIRMED by the owner".
- **OWNER-BACKED:** the reasoning states it was the owner's decision.
- **OVERRULED / SUPERSEDED:** as marked in the SRS.
- **UNCONFIRMED:** everything else, which Appendix B says "can be overridden on review".

*Corroborating A-decision* is the analyst's reading of whether an Appendix A decision states the same rule (in full, or "partial"). *Review priority* indicates how much a reversal would cost once built. **High** calls should be confirmed before the module that implements them is planned.

Appendix B has **62** entries. B-53 … B-60 do not exist, and B-61 … B-70 appear out of order (verified by `srs_trace.py stats`). Linked requirements for each call are in `REQUIREMENT_TRACEABILITY.md` §4. Requirements resting only on unconfirmed calls are listed in its §5.

| B | Status | Call (short) | Corroborating A-decision | Review priority |
|---|---|---|---|---|
| B-01 | UNCONFIRMED | External rejection: email with note; reapplication allowed | — | Medium (OD-12) |
| B-02 | UNCONFIRMED | Admin cancellation with reason, Base Coin reversal, no refund | A-30 | Low |
| B-03 | UNCONFIRMED | Vendor account = stall, operated by volunteers on shift | A-46 | Low |
| B-04 | UNCONFIRMED | Single-gender accommodation groups; charge and nights configurable | A-50 | Low |
| B-05 | UNCONFIRMED | Top-up minimum and per-participant maximum, default no cap | — | Low |
| B-06 | UNCONFIRMED | Accommodation is a third isolated money flow | A-10 | Low |
| B-07 | UNCONFIRMED | Event Coordinator submits results; Admin finalises; winner reward on finalisation | — | Low |
| B-08 | UNCONFIRMED | Registration close and roster lock are separate settings | — | Low |
| B-09 | UNCONFIRMED | SideQuest needs only an ACTIVE account and a confirmed SideQuest registration | A-25 (partial) | Low |
| B-10 | UNCONFIRMED | One challenge per participant per day, Admin may raise | — | Low |
| B-11 | UNCONFIRMED | §15 contract authoritative; Team A adapts | — | Medium |
| B-12 | UNCONFIRMED | No waitlist | A-27 | Low |
| B-13 | UNCONFIRMED | Provisional capacity holds expire | A-59 (partial) | Low |
| B-14 | UNCONFIRMED | Festival-day boundaries in IST, not UTC | — | Low |
| B-15 | UNCONFIRMED | Rounding surplus reported in reconciliation | A-21 (partial) | Low |
| B-16 | UNCONFIRMED | File-import integrity limitation stated; API pull as future option | A-67 (partial) | Low |
| B-17 | UNCONFIRMED | Argon2 / bcrypt / scrypt password hashing | — | Low |
| B-18 | UNCONFIRMED | Default ban on staking on events one competes in | — | Medium |
| B-19 | UNCONFIRMED | Soft deletion for referenced configuration entities | — | Low |
| B-20 | UNCONFIRMED | Per-field errors and machine-readable error catalogue | — | Low |
| B-21 | UNCONFIRMED | Permission catalogue; configure and review split | A-08 (partial) | **High** |
| B-22 | UNCONFIRMED | "Pass" = APPROVED plus optional per-tier threshold | — | **High** |
| B-23 | OVERRULED | (Challenge on clean import) | A-61 | — |
| B-24 | UNCONFIRMED | External identity via operator-recorded handle | — | **High** |
| B-25 | UNCONFIRMED | Leaderboard reward table per activity and tier | — | **High** |
| B-26 | UNCONFIRMED | Circulation-vs-stock report and default-off top-up guard | — | Medium |
| B-27 | UNCONFIRMED | Handover by short redemption code; pending-holds list as fallback | — | **High** |
| B-28 | UNCONFIRMED | Minimum staff and vendor endpoint set; mobile web | — | Medium |
| B-29 | UNCONFIRMED | Hold expiry per type; prediction holds never expire | — | **High** (OD-05, OD-08) |
| B-30 | UNCONFIRMED | Flat accommodation charge, not pro-rated | — | Medium |
| B-31 | UNCONFIRMED | Accommodation capacity hard-enforced at submission | — | Medium |
| B-32 | OVERRULED | (One payment per registration) | A-58 | — |
| B-33 | SUPERSEDED | (Load assumption) | A-65 | — |
| B-34 | CONFIRMED | No offline queueing; redemption stops | A-66 | — |
| B-35 | UNCONFIRMED | Order state machine | A-58 (partial) | **High** (OD-18) |
| B-36 | UNCONFIRMED | Dry-run validation endpoint | — | Medium |
| B-37 | UNCONFIRMED | CapacityReservation as an entity | A-59 (partial) | Medium |
| B-38 | UNCONFIRMED | Challenge deadline clamped; assignment refused below a minimum window | A-61 (partial) | Medium |
| B-39 | UNCONFIRMED | Expiry extension after the sweep via compensating credits | A-62 (partial) | Low |
| B-40 | UNCONFIRMED | First-completion and tier rewards as two entries | A-69 | Low |
| B-41 | UNCONFIRMED | Fee change returns the pool to PENDING_APPROVAL | A-68 (partial) | Low |
| B-42 | UNCONFIRMED | Spike points isolatable | A-65 (partial) | Medium |
| B-43 | UNCONFIRMED | Explicit `Registration.is_paid` | — | Low |
| B-44 | UNCONFIRMED | `MysteryQuestConfig` entity | A-64 (partial) | Low |
| B-45 | UNCONFIRMED | `difficulty_tier` for both quest types | A-64 (partial) | Low |
| B-46 | UNCONFIRMED | Capacity not re-tested at confirmation | A-59 (consistent) | Medium |
| B-47 | UNCONFIRMED | Capacity exhaustion not a post-payment rejection reason | A-76 (partial) | Low |
| B-48 | UNCONFIRMED | §3.2.1 renumbered §3.1.1 (editorial) | — | None |
| B-49 | UNCONFIRMED | `is_free` stored flag with constraint | A-75 | Low |
| B-50 | UNCONFIRMED | Optional import fields enumerated | A-73 (partial) | Low |
| B-51 | UNCONFIRMED | Rankings generated on import, before review | A-77 | Low |
| B-52 | UNCONFIRMED | Pool approval blocked while a fee is unset | A-75 (partial) | Low |
| B-61 | UNCONFIRMED | Forced password change before any other action | A-22c | Low |
| B-62 | UNCONFIRMED | Reset response identical whether or not the account exists | — | Medium |
| B-63 | UNCONFIRMED | OTPs carry a purpose; not interchangeable | — | Low |
| B-64 | UNCONFIRMED | Mismatched confirmation does not consume the OTP | — | Low |
| B-65 | OWNER-BACKED | No automatic sign-in after reset | A-22b | — |
| B-66 | UNCONFIRMED | Password-changed confirmation email | — | Low |
| B-67 | UNCONFIRMED | OTP codes and reset tokens stored hashed | — | Low |
| B-68 | UNCONFIRMED | Deny-by-default enforcement in one layer, four-endpoint allowlist | A-22d | Low |
| B-69 | UNCONFIRMED | `security_state` read per request, never cached | A-22d (partial) | Low |
| B-70 | UNCONFIRMED | At most one live credential-setup token per account | A-22c (partial) | Low |

---

## C. Engineering recommendations (TB-xx) — not established by the SRS

Every item below is a **proposal** unless §C.0 records its approval. Where the traceability matrix shows `PROPOSED: … (TB-xx)`, it refers to this table. **Owner decision?** is `Yes (OD-xx)` where the proposal embodies a business rule and needs explicit approval; `No` where it is an implementation choice within the latitude the SRS gives Team B ("the shapes are Team B's to settle", §15.4a). Even `No` items are open to your veto.

### C.0 Approval status (rule SD-07: nothing is implemented from a TB unless approved here, or independently required by the SRS)

Approvals dated 2026-12-06 were given in the Phase 2 decision checklist and take effect with CP-0 approval of the Phase 2 plan.

| TB | Status | Approved | Scope of approval | Implemented |
|---|---|---|---|---|
| TB-37 | **Approved, extended** | 2026-12-06 | Codes `NOT_FOUND`, `AUTHENTICATION_REQUIRED`, `SERVER_ERROR`, plus `METHOD_NOT_ALLOWED` (added at approval) | Phase 1: `backend/apps/core/errors.py` |
| TB-50 | **Approved** | 2026-12-06 | Migration-owner and restricted runtime roles from Phase 1, treated as required by FR-DATA-6/16, FR-LDG-12, FR-AUD-3 | Phase 1: Compose init, `core.0001`, privilege reconciliation |
| TB-57 | **Approved** | 2026-12-06 | Django project in `backend/` beside `admin-portal/`, `docs/`, `scripts/` | Phase 1 |
| TB-01 | **Approved** | 2026-12-06 | `Campus` table; content only from the owner's list (OD-14) | Phase 2 (planned) |
| TB-02 | **Approved, Phase 2 subset** | 2026-12-06 | Versioned `PlatformSettings` + append-only history, holding the Phase 2 security fields; other fields arrive in Phase 4.1 | Phase 2 (planned) |
| TB-10 | **Approved, trimmed** | 2026-12-06 | `AccountSession` with account FK, kind and timestamps; no IP or user-agent columns | Phase 2 (planned) |
| TB-12 | **Approved, log only** | 2026-12-06 | `EmailLog` now (FR-CNT-14); `EmailTemplate` later (FR-CNT-15) | Phase 2 (planned) |
| TB-29 | **Approved** | 2026-12-06 | `PendingProfileChange` (OD-28) | Phase 2 (planned) |
| TB-32 | **Approved** | 2026-12-06 | Staff account endpoints: create, list, suspend, reinstate, role | Phase 2 (planned) |
| TB-33 | **Approved** | 2026-12-06 | `GET /api/audit/mine`, `GET /api/admin/audit`, CSV export (the export is audited) | Phase 2 (planned) |
| TB-34 | **Approved** | 2026-12-06 | External approval queue and ID-document download | Phase 2 (planned) |
| TB-38 | **Approved** | 2026-12-06 | Auth error union `{ok, message, code, errors, error, field}`; Team A payload names | Phase 2 (planned) |
| TB-41 | **Approved** | 2026-12-06 | HTTP status map (Phase 2 plan §4.R.6) | Phase 2 (planned) |
| TB-42 | **Approved** | 2026-12-06 | `GET /api/admin/accounts/:id/grants` | Phase 2 (planned) |
| TB-45 | **Approved** | 2026-12-06 | A password change ends all of the account's sessions, the current one included; the user signs in again | Phase 2 (planned) |
| TB-46 | **Approved** | 2026-12-06 | Fixed 500 ms minimum response time on the reset request | Phase 2 (planned) |
| TB-47 | **Approved** | 2026-12-06 | OTPs and setup tokens generated inside the email worker; only their hashes are stored | Phase 2 (planned) |
| TB-48 | **Approved** | 2026-12-06 | Django admin not installed (formalises Phase 1 assumption A5) | Phase 1 (in effect) |
| TB-49 | **Approved, with condition** | 2026-12-06 | Row trigger rejecting UPDATE/DELETE on audit rows for every role. Corrections only by appending compensating `audit.correction` entries that reference the original `audit_id`, with a mandatory reason (§2.2.1) | Phase 2 (planned) |
| TB-51 | **Approved** | 2026-12-06 | Database sessions behind an HttpOnly cookie with CSRF; role, permissions and security state read on every request | Phase 2 (planned) |
| TB-52 | **Approved** | 2026-12-06 | `create_first_admin` command; refuses while an Admin exists | Phase 2 (planned) |
| TB-53 | **Approved** | 2026-12-06 | Unique User ID format `TF26-` + 8 Crockford-base32 characters (40 random bits), an approved design proposal. The SRS requires only a unique, non-sequential ID (FR-TEAM-17–19) | Phase 2 (planned) |
| TB-54 | **Approved, Phase 2 initial values** | 2026-12-06 | Values in the table below; every window and limit is Admin-editable and validated by the server | Phase 2 (planned) |
| TB-58 | **Approved** | 2026-12-06 | `.gitattributes` with LF line endings for `docs/**`, applied only if nothing renormalises | Phase 2 Task 0 (planned) |
| TB-63 | **Approved** | 2026-12-06 | Tests run on real PostgreSQL (formalises practice) | Phase 1 (in effect) |
| TB-64 | **Approved** | 2026-12-06 | Consent timestamp and notice version recorded on signup | Phase 2 (planned) |
| TB-65 | **Approved, narrowed** | 2026-12-06 | `EmailLog` doubles as the email outbox (claimed with `SKIP LOCKED`); the general outbox is deferred | Phase 2 (planned) |
| TB-67 | **Approved** | 2026-12-06 | Error code `INVALID_CREDENTIALS` | Phase 2 (planned) |
| TB-68 | **Approved, local only** | 2026-12-06 | Celery beat service in local Compose; production scheduling is decided in Phase 7 | Phase 2 (planned) |
| TB-69 | **Approved, amended** | 2026-12-06 | The last active Admin cannot be suspended, demoted or deleted; an authorised, audited forced reset of them stays possible | Phase 2 (planned) |
| TB-31 | **Withdrawn** | 2026-12-06 | `GET /api/auth/me` issues the CSRF cookie | — |
| TB-11, TB-66 | **Deferred** | 2026-12-06 | TB-11 to Phase 4.8; TB-66 to Phase 4.4 | — |
| All others (incl. TB-56) | Proposal | — | — | Not implemented |

TB-54 Phase 2 initial values:

| Setting | Initial value | Admin-editable |
|---|---|---|
| OTP validity | 10 min (SRS §4.5) | Yes |
| Failed OTP verifications before cooling-off | 5 | Yes |
| Cooling-off period | 15 min | Yes |
| OTP requests per account | 3 per 15 min | Yes |
| Setup-link validity | 24 h (FR-RBAC-14b recommendation) | Yes |
| Temporary-password validity | 24 h | Yes |
| Reset-token validity | 10 min | Yes |
| Session inactivity | staff 30 min; participant 24 h (staff must stay shorter, NFR-SEC-3) | Yes |
| Failed logins | 5 per account / 15 min; 100 per IP / 15 min | Yes |
| Reset requests | 3 per account / 15 min; 30 per IP / 15 min | Yes |
| Signups | 50 per IP / hour | Yes |
| ID-document maximum size | 5 MB | Yes |
| ID-document types | JPEG, PNG, PDF (checked by file signature) | No (code constant) |
| OTP format | 6 digits | No (code constant) |
| Temporary password | 16 characters, about 93 bits | No (code constant) |
| Setup and reset tokens | 32 random bytes | No (code constant) |
| Reset-request minimum response time (TB-46) | 500 ms | No (code constant) |

### C.1 Proposed data entities and fields

| TB | Proposal | Serves | If rejected | Owner decision? |
|---|---|---|---|---|
| TB-01 | `Campus` table (Admin-maintained list) | FR-CFG-12, FR-TEAM-3, FR-CFG-9 | Campus becomes free text; eligibility-by-campus is unreliable | Content: Yes (OD-14) |
| TB-02 | `PlatformSettings` singleton with a `version` counter plus an append-only `PlatformSettingsHistory` (before/after, actor, reason). These are the fields for the SRS's unnamed-field `Configuration` entity | FR-CFG-12–15, FR-DATA-18, FR-TOP-20b | Config versioning needs another design | No |
| TB-03 | `FestivalDay` rows (day number, label, SideQuest operating window) derived from the start and end dates | FR-SYS-4–6, FR-SQ-4–5, FR-API-16 | Day labels and windows held as JSON on settings | No |
| TB-04 | `EventCategory` (Admin-maintained list) | FR-CFG-5 | Category becomes free text | No |
| TB-05 | `ScheduleSlot` rows (day, start, nullable end, venue, note) | FR-CFG-5–7, FR-API-13–14 | Slots stored as JSON on the event | No |
| TB-06 | `EligibilityRule` as typed rows, or validated JSON with a schema | FR-CFG-9–11 | — | No |
| TB-07 | `EventStaffAssignment` (Event Coordinator or Volunteer → event) | FR-RBAC-6, FR-REG-25, FR-ANL-23 | Volunteer-to-event assignment cannot be recorded | No |
| TB-08 | Fields for `AttendanceRecord` (named only in the §16.1 diagram): registration, participant, event, staff, method QR/MANUAL, reason, device/session, timestamp | FR-REG-26, FR-REG-28, FR-REG-32 | — | No |
| TB-09 | Fields for `EventResult` (named only in §16.1): event, ordered placements, notes, submitted_by, finalised_by | FR-REG-38–43 | — | No |
| TB-10 | `AccountSession` server-side session store with account FK, kind (staff/participant), last activity | NFR-SEC-2, 2a, 3; FR-RBAC-14l, 14t | Cannot invalidate "every session for an account" efficiently | No |
| TB-11 | `StoredFile` metadata (system-generated name, type, size, owner, purpose) for all `*_ref` fields | FR-SEC-1, FR-DATA-23 | — | No |
| TB-12 | `EmailTemplate` (Admin-editable) and `EmailLog` (recipient, template, trigger, outcome; **no body stored**) | FR-CNT-11, 14, 15 | — | No |
| TB-13 | `NotificationPreference` (announcement opt-out only) | FR-CNT-16 | — | No |
| TB-14 | `TopUp` record (rupee amount, rate at initiation, coins, terms acknowledgement, payment link). Referenced by FR-PAY-9 and FR-TOP-11 but never defined | FR-TOP-7–12, 22–23 | — | No |
| TB-15 | `AdjustmentRequest` and `ReversalRequest` (pending-approval workflow). `ProctorFlag.reversal_request_id` already references the latter | FR-LDG-16–17, FR-RBAC-5, FR-SQ-48 | — | No |
| TB-16 | `ParticipantBalance` row: a cached balance used as the row-level lock target | FR-LDG-2, FR-LDG-9 | Locking must target the Account row instead | No |
| TB-17 | `IdempotencyRecord` (key, account, endpoint, request hash, stored response) | FR-API-6 | — | No |
| TB-18 | `Terminal` (identifier, status) | FR-SQ-19, FR-SQ-22 | — | No |
| TB-19 | `LabSession`, the referent of `Attempt.session_id` and of a lab-session-scoped `PermissionGrant` | FR-SQ-20, FR-RBAC-3c | — | No |
| TB-20 | `ExternalHandleMapping` (participant → platform handle) | FR-SQ-35c | — | No |
| TB-21 | `AttemptLimitRule` (dimension, scope, limit, reason, granted_by) | FR-SQ-7–10 | — | No |
| TB-22 | `QuestTier` / Mystery level configuration with reward, limit and optional `PassThreshold` | FR-SQ-24–25, 51b, 54a | — | No |
| TB-23 | `LeaderboardBoard` (reward table), `LeaderboardStanding` (snapshot), `LeaderboardAmendment` | FR-SQ-59–66, 63a | — | No |
| TB-24 | `ReviewFlag` for fraud indicators and eligibility-break flags (human review only) | FR-SEC-2–3, FR-TEAM-51 | — | No |
| TB-25 | `VendorStockAllocation` for `PER_VENDOR` stock (`InventoryItem` has a single `stock_remaining`) | FR-RDM-23 | Per-stall allocation cannot be represented | No |
| TB-26 | `AccommodationSettings` and `AccommodationReservation` (provisional capacity hold) | FR-ACM-10–12d | — | Partly (OD-19) |
| TB-27 | `MarketOutcome` rows with a per-outcome bonus basis | FR-PRD-2, FR-PRD-4 | Outcomes stored as JSON | Formula: Yes (OD-07) |
| TB-28 | Order state history (FR-PAY-3c requires "full state history"; `RegistrationOrder` has no such field) | FR-PAY-3c, FR-PAY-9 | — | No |
| TB-29 | `PendingProfileChange` (email or SAP ID awaiting OTP) | FR-TEAM-50 | — | No |
| TB-30 | Fields for `ParentExhibit` (named in §16.2 without fields): title, slug, description, display order | FR-CFG-2–4 | — | No |
| TB-61 | `EventOption` (participant choice inside one combined Registerable Event, e.g. a game), with an exhibit-level "requires sub-activity" flag | FR-CFG-4, FR-REG-5 ("sub-activity selected") | Sub-activity selection unsupported | No |
| TB-62 | `Attempt.entry_mode` (`LIVE` / `RETROSPECTIVE`) | FR-SYS-10–11 | Retrospective entries indistinguishable | No |
| TB-64 | Consent fields (timestamp and notice version) on signup and accommodation submissions | NFR-PRIV-2 | Consent not provable | No |

### C.2 Proposed API behaviours

| TB | Proposal | Serves | Owner decision? |
|---|---|---|---|
| TB-31 | `GET /api/auth/csrf` to issue the CSRF cookie before the first state-changing call | NFR-SEC-7 | No |
| TB-32 | Staff account endpoints: create (no password field), list/search, suspend, reinstate, change role | FR-RBAC-2, §2.2.1, NFR-SEC-2 | Scope: Yes (OD-11) |
| TB-33 | `GET /api/audit/mine` (own history, every role) and `GET /api/admin/audit` (filter + export) | FR-AUD-4, FR-AUD-5, §2.4 | No |
| TB-34 | `GET /api/admin/accounts/external` — the approval queue (§15.4a lists only the decision action) | FR-TEAM-11 | No |
| TB-35 | Participant Mystery Quest endpoints: today's quest (after opening time), answer submission, photo upload | FR-SQ-55a, FR-SQ-58 | No |
| TB-36 | Admin CRUD and action endpoints the SRS implies but does not list (events, exhibits, content, SideQuest config, terminals, pools, markets, inventory, vendors, accommodation decisions, templates, reconciliation resolve, purge) | B-28 ("shapes are Team B's to settle") | No |
| TB-37 | Error codes beyond §15.5: `AUTHENTICATION_REQUIRED`, `NOT_FOUND`, `SERVER_ERROR` (FR-API-28 says "at least") | FR-API-5, FR-API-28 | No |
| TB-38 | Auth responses return the union `{ok, error, field, code, message, errors}`. Payload field names follow Team A (`sap`, `phone`, `program`, `id` for the login identifier); the data model keeps `mobile` / `programme` | FR-API-4, FR-API-11, AT-ACC-07 | No |
| TB-39 | No `/api/v1` prefix (the SRS fixes `/api/...` paths); versioning via the OpenAPI document version and an additive-only change policy | FR-API-1, §15 | No |
| TB-40 | Participant notification-preference endpoint | FR-CNT-16 | No |
| TB-41 | HTTP status conventions: 400 validation, 401 unauthenticated, 403 forbidden / `PASSWORD_CHANGE_REQUIRED`, 404, 409 conflicts (SRS fixes 409 only for `CHECKOUT_BLOCKED`), 429 | FR-API-4–5 | No |
| TB-42 | `GET /api/admin/accounts/:id/grants` (grant-management view) | FR-RBAC-3d | No |
| TB-67 | Error code `INVALID_CREDENTIALS` (401, `field: "password"`), the same for an unknown identifier and a wrong password | FR-API-5, FR-API-28 ("at least"), FR-RBAC-15 | No |

### C.3 Proposed rule interpretations and engineering conventions

| TB | Proposal | Serves | Owner decision? |
|---|---|---|---|
| TB-43 | One `Registration` row per team member (see OD-13) | FR-REG-17, 24, 26; §16.2 | **Yes (OD-13)** |
| TB-44 | Sign-in allowed for PENDING_OTP, PENDING_APPROVAL and REJECTED (read-only self); refused for SUSPENDED | FR-API-12, NFR-SEC-2 | **Yes (OD-12)** |
| TB-45 | A successful password change invalidates **all** the account's sessions, including the current one; the client signs in again | NFR-SEC-2, FR-RBAC-14t | No |
| TB-46 | The reset-request endpoint pads to a fixed minimum response time so existing and non-existing identifiers are indistinguishable | FR-TEAM-15i, AT-ACC-22 | No |
| TB-47 | OTPs, setup tokens and reset tokens are generated inside the email-sending worker and only their hashes are stored, so plaintext never reaches the database, logs, audit or API (temporary passwords excepted: shown once, by FR-RBAC-14h) | FR-DATA-25, 29; FR-RBAC-14m | No |
| TB-48 | Django's built-in admin site is not installed, because it would bypass the service layer and audit; the Admin Portal is the only admin UI | FR-AUD-1, FR-LDG-12, FR-SYS-2 | No |
| TB-49 | Append-only tables (ledger, audit, proctor flags) enforced by `REVOKE UPDATE, DELETE, TRUNCATE` from the app role (SRS-required) **plus** a row-level trigger that rejects UPDATE and DELETE for every role (defence in depth) | FR-LDG-12, FR-AUD-3, FR-DATA-6, 10, 16 | No |
| TB-50 | Two database roles: a migration/owner role and a runtime application role with restricted privileges | FR-DATA-6, FR-DATA-16 | No |
| TB-51 | Server-side database sessions with HttpOnly cookies and CSRF tokens (not stateless JWTs); role, permissions and `security_state` read from the database on every request | NFR-SEC-2a, FR-RBAC-16, FR-DATA-28 | No |
| TB-52 | The first Admin is bootstrapped by a management command that issues a setup link (no Admin exists to create one) | FR-RBAC-2, FR-RBAC-14a | No |
| TB-53 | Unique User ID format: `TF26-` + 8 random Crockford base32 characters | FR-TEAM-18–19 | Display only: confirm with Team A |
| TB-54 | Defaults for Admin-configurable values the SRS leaves unset or unlisted in §4.5 (rate limits, fraud thresholds, provisional-hold period, setup-link / temp-password / reset-token windows, minimum challenge window), all editable at runtime | §4.5, FR-SEC-2, FR-REG-13, FR-CHL-11e | No |
| TB-55 | Ledger entries carry an explicit signed direction for `REVERSAL` and `ADJUSTMENT`, which are typed "Either" | FR-LDG-3, §3.3.2 | No |
| TB-56 | The correlation ID defaults to the request ID when no business correlation is supplied | FR-AUD-2, FR-LDG-3 | No |
| TB-57 | Monorepo layout: `backend/` (Django), `admin-portal/` (React SPA), `docs/`, `scripts/` | SD-02 | No |
| TB-58 | `.gitattributes` pinning LF line endings for `docs/**`, so Windows checkouts (`core.autocrlf=true` here) keep the SRS byte-identical | Document integrity | No |
| TB-59 | Every SideQuest attempt reaches `APPROVED` only through a reviewer action (see OD-16) | FR-CHL-11a, A-72 | **Yes (OD-16)** |
| TB-60 | "Maximum total top-up per participant" is measured in rupees (paise), not coins | FR-TOP-6 | No |
| TB-63 | Automated tests run against real PostgreSQL 17, never SQLite, because constraints, locks and triggers are Postgres-specific | FR-LDG-5, 9, 12 | No |
| TB-68 | A Celery beat service in local Compose (profile `workers`) for scheduled jobs: permission-expiry auditing, email retry, session purge | FR-AUD-1, FR-CNT-14, NFR-SEC-2 | No |
| TB-69 | The last active Admin cannot be suspended, demoted or deleted; an authorised, audited forced reset of them stays possible (as amended) | Platform availability; FR-RBAC-2 | Yes (approved as amended) |

### C.4 Reliability proposals (registered in Phase 1; designs in `docs/design/RELIABILITY_AND_LOCKING.md`)

| TB | Proposal | Serves | If rejected | Owner decision? |
|---|---|---|---|---|
| TB-65 | Transactional outbox: messages written in the business transaction, dispatched with `SKIP LOCKED`, at-least-once delivery to idempotent handlers, backoff and dead-letter; no secrets in payloads | FR-CNT-11, FR-CNT-14, FR-LDG-8, FR-PAY-7 | `on_commit` enqueueing plus a pending email log; lost messages become visible rather than impossible | No |
| TB-66 | Locking helpers: ordered `select_for_update`, advisory locks for singleton jobs, lock and statement timeouts, bounded deadlock/serialization retry | FR-LDG-9, FR-REG-5d, FR-REG-10, FR-RDM-21, FR-DATA-13, FR-PRD-18 | Each module implements its own locking; the lock-order rule still applies | No |

---

## D. Session decisions (2026-12-06)

| SD | Decision | Effect |
|---|---|---|
| SD-01 | Local PostgreSQL 17 and Redis 7 run through Docker Compose | Phase 1 prerequisite: Docker Desktop's engine must be running |
| SD-02 | The Admin Portal is a React + TypeScript + Vite SPA in this repository, served same-origin with the API (session cookie + CSRF) | Phase 3 stack |
| SD-03 | The owner supplies the original SRS file; it is committed unmodified | Done: commit `35d2267`, sha256 verified |
| SD-04 | Execution scope limited to Phase 0; no Django, database, Redis or application code | This phase |
| SD-05 | Work on the local branch `phase-0/srs-analysis`; no merge to `main`, no push | This phase |
| SD-06 | Phase 1 *designs* the audit foundation, server-side sessions and the security-state middleware; they are *built* in Phase 2 | `docs/design/SECURITY_ARCHITECTURE.md` |
| SD-07 | Every TB stays an unapproved proposal unless explicitly approved (§C.0) or independently required by the SRS. Approved: TB-37 (extended), TB-50, TB-57 | §C.0 |
| SD-08 | OD-23: develop on Python 3.12 (installed); A-78 allows 3.12/3.13 | `backend/.python-version` |
| SD-09 | CP-1: first migrations (`core.0001_runtime_role_privileges`, `accounts.0001_initial`) approved as generated, keeping Django's `last_login` column | Phase 1 Task 5 |
| SD-10 | The Phase 2 decision checklist was answered: OD-11, OD-12 and OD-28–OD-32 decided; TB approvals in §C.0; interpretations in §E | Phase 2 plan §4.0; effective at CP-0 |
| SD-11 | Commit identity: every commit is authored and committed as `Arindam Gogoi` with the configured email, via `git -c user.name=…` per commit. Git config is never changed; no AI co-author trailer; author and committer are verified after each commit. The first commit waits for the owner's confirmation that the email is linked to GitHub | All phases from Phase 2 |
| SD-12 | Before CP-0, this register's Phase 2 update was kept as a draft outside the repository. It is applied as the first commit on `phase-2/identity-security` | Phase 2 Task 0 |
| SD-13 | Campus data: the owner supplies the authoritative NMIMS list. Nothing is invented, Team A's seven-campus list is not the production list, and tests use neutral, test-only campuses | OD-14 |
| SD-14 | Task 2 (Q1): `festival_platformsettingshistory` is protected by privilege removal only (runtime role SELECT and INSERT; REVOKE in the creating transaction, re-asserted by reconciliation). No append-only triggers; TB-49's triggers stay audit-only | Phase 2 Task 2 |
| SD-15 | Task 2 (Q2): `access_permissiongrant.permission` stores only `PROCTOR`, `SIDEQUEST_MANAGE` and `SIDEQUEST_REVIEW`. `EVENT_MANAGE` stays implicit in the Event Coordinator role and is never stored | Phase 2 Task 2; FR-RBAC-3a |
| SD-16 | Task 2 (Q3): every persisted server-side session belongs to an account (`accounts_accountsession.account_id NOT NULL`) | Phase 2 Tasks 2–3; NFR-SEC-2 |
| SD-17 | Task 2 (Q4): database CHECKs for role/participant-type agreement, campus only on NMIMS accounts, and the Unique User ID format `TF26-` + 8 Crockford-base32 characters (TB-53) | Phase 2 Task 2 |
| SD-18 | Task 2 (Q5): the two Task 1 audit test fixtures that create ACTIVE participants receive valid Unique User IDs; their assertions and intent are unchanged | Phase 2 Task 2 |
| SD-19 | Task 2 (Q6): no reset-token-to-OTP relationship. Successful reset completion consumes the account's single live reset OTP and its reset token atomically, in one transaction (OD-32 (a)) | Phase 2 Tasks 2 and 9 |
| SD-20 | Task 2 (Q7): `festival.0001` inserts settings version 1, its history entry and one permanent SYSTEM `config.changed` audit record in a single migration transaction, using the existing audit schema | Phase 2 Task 2 |
| SD-21 | Task 2 (CP-1 finding R-1, 2026-12-08): privilege reconciliation skips a registered append-only table that does not currently exist (checked with `to_regclass`), so an unapplied or rolled-back migration no longer makes `migrate` fail after a rollback or partial run. Every registered table that exists still receives its REVOKE inside the same reconciliation transaction. System check `core.E002` detects a misspelled registration by comparing the registered table names with the installed models' `db_table` names, so the skip cannot silently leave a real table unprotected. Approved by the project owner; independently reviewed by Gemini Hydrogen | Phase 2 Task 2; FR-AUD-3, FR-DATA-16 |
| SD-22 | Task 2 test corrections approved by the project owner (2026-12-07/08). D1: the Task 1 audit-service tests compare the set of audit primary keys before and after a refused operation, because `festival.0001` seeds one permanent audit event. D2: the Phase 1 account-model test uses a format-valid Unique User ID (SD-17). The Task 1 all-or-nothing reconciliation test triggers its failure with an existing index (SQLSTATE 42809) instead of a missing table (SD-21). CP-1 finding R-2: a migration test proves that a newly inserted seed audit event rolls back with the rest of `festival.0001` | Phase 2 Task 2 |
| SD-23 | Task 3 CP-0 (D-1, 2026-12-08): session expiry slides. Every session write sets `last_activity_at` to the current instant and `expire_date` to that same instant plus the account kind's inactivity timeout from `PlatformSettings`, in the same statement, so the two always agree (amended by SD-32: activity is recorded on every signed-in request; there is no write limit). A shortened timeout applies on the next request (I-14); a lengthened one applies from the session's next activity write | Phase 2 Task 3; NFR-SEC-2, NFR-SEC-3 |
| SD-24 | Task 3 CP-0 (D-2): an anonymous session is never persisted. The session engine holds a new key in memory only, and inserts the account-bound row only once the request is authenticated (SD-16). An attempt to persist session data with no authenticated account is refused as an error | Phase 2 Task 3; NFR-SEC-2 |
| SD-25 | Task 3 CP-0 (D-3): when an account is restricted by both its security state and its account state, the security state is enforced first | Phase 2 Task 3; FR-RBAC-14o |
| SD-26 | Task 3 CP-0 (D-4): the OD-12 account-state allowlist is exactly eight URL names: `auth-me`, `auth-logout`, `auth-password-change`, `auth-password-reset-request`, `auth-password-reset-verify`, `auth-password-reset-complete`, `auth-password-setup`, `auth-profile`. The security-state allowlist stays the six FR-RBAC-14p names (I-4). No prefix or wildcard matching; tests cover every applicable state and HTTP method | Phase 2 Task 3; FR-RBAC-14p, OD-12 |
| SD-27 | Task 3 CP-0 (D-5): the business action that ends sessions is audited (FR-AUD-1: login, logout, password change, security-state set and cleared, Admin-forced reset and the others). The session-invalidation helper and routine inactivity expiry write no audit record of their own | Phase 2 Task 3; FR-AUD-1 |
| SD-28 | Task 3 CP-0 (D-6): a `handler400` returns the standard JSON error envelope, including when Django refuses a request because its session was deleted while the request was using it (`SessionInterrupted`) | Phase 2 Task 3; FR-API-4, FR-API-5 |
| SD-29 | Task 3 CP-0 (D-7): in Phase 1 files, Task 3 changes only `config/settings/base.py` (session and authentication middleware, the Task 3 middleware, session and CSRF settings, the DRF authentication class), `config/urls.py` (`handler400`) and `apps/core/views.py` (the 400 view) | Phase 2 Task 3 |
| SD-30 | Task 3 CP-0 (D-8): the Task 3 plan is kept in the repository at `docs/phase-2/TASK-3-IMPLEMENTATION-PLAN.md` | Phase 2 Task 3 |
| SD-31 | Task 7 requirement (owner decision at the T3-A review, 2026-12-08): after every successful login the login endpoint rotates the session key explicitly, including when the same account is already signed in on the current session; a login as a different account replaces the previous session. Task 7 must test that same-account re-login rotates the key, that a different-account login rotates or replaces the previous session, that the previous key cannot be replayed, and that the new session stays bound to the authenticated account | Phase 2 Task 7 |
| SD-32 | Task 3 (owner decision at the T3-B review, 2026-12-08; Option A): the inactivity timeout is exact. Every signed-in request records its activity at its server-side arrival time (no client timestamp is ever used), in one conditional update on that session row that both records the activity and decides liveness: a session is live if and only if it has been idle for less than its kind's timeout at that instant. The update is forward-only (an older concurrent request never moves `last_activity_at` backwards), keeps `expire_date` equal to `last_activity_at` plus the timeout, and never re-creates a deleted session or revives an expired one; once a session is deleted, that is final. This withdraws the one-minute activity-write limit of the Phase 2 plan (§5.3, risk R7), which made a session expire up to a minute early; the cost is one single-row update per signed-in request | Phase 2 Task 3; NFR-SEC-2, NFR-SEC-3 |
| SD-33 | Task 3 (owner decision before T3-C, 2026-12-08): the checkpoint order stays as planned, T3-C being the CSRF-enforcing DRF authentication class, the CSRF walk and the 401 replay test, and T3-D the security-state gate and URL walk. Until real authenticated endpoints exist (Task 7), the AT-ACC-54 replay test runs against a test-only DRF view with no annotation of its own, protected only by the project's global DRF defaults (the real authentication class, `IsAuthenticated` and the real exception handler), and counts as full evidence for AT-ACC-54 and NFR-SEC-2a. With an authentication class in place, an unauthenticated API request is answered 401 `AUTHENTICATION_REQUIRED` (TB-41), so the two Phase 1 tests that pinned the "no authentication class yet" state were updated: the contract test that expected 403 now expects 401, and the settings test that expected an empty authentication list now expects exactly the CSRF-enforcing session class | Phase 2 Task 3; NFR-SEC-2a, NFR-SEC-7 |

## E. Phase 2 interpretations (accepted 2026-12-06)

Engineering readings of SRS text, accepted by the owner. None changes SRS meaning.

| I | Interpretation | SRS basis |
|---|---|---|
| I-1 | External signup creates `PENDING_OTP`, not `PENDING_APPROVAL` as the §15.2 table row says | FR-TEAM-8a, AT-ACC-18/19; C-03 |
| I-2 | Reset refusal for non-`ACTIVE` accounts happens internally: no OTP is sent and the response stays identical | FR-TEAM-15n vs FR-TEAM-15i |
| I-3 | CSRF is required on anonymous state-changing requests too; `GET /api/auth/me` issues the cookie | NFR-SEC-7 ("all state-changing requests") |
| I-4 | A restricted session passes only the six allowlisted route names; every other route, public ones included, is refused | FR-RBAC-14p ("Only") |
| I-5 | Login checks `PENDING_PASSWORD_SETUP` before the password, so it can return `PASSWORD_SETUP_PENDING` | AT-ACC-37, FR-RBAC-14d |
| I-6 | `credential-setup` and `force-password-reset` apply to staff accounts only | FR-RBAC-14a, FR-RBAC-14l |
| I-7 | Staff accounts get no Unique User ID and sign in by email | FR-TEAM-17 ("participant") |
| I-8 | Admin endpoints address accounts by internal `id`; participant-facing responses never expose internal ids | FR-TEAM-19; pending accounts have no Unique User ID |
| I-9 | The password rule is a minimum of 8 characters; no other complexity rule is added | FR-TEAM-3, FR-TEAM-15e |
| I-10 | Password change requires the current password (`current` + `next`); the confirmation field applies to reset and setup | FR-TEAM-15d; Team A `auth.js` |
| I-11 | No automatic sign-in after password setup | Mirrors FR-TEAM-15g |
| I-12 | Approve and reject both require a reason | §15.4a ("approve or reject with reason") |
| I-13 | A new staff account is `ACTIVE`, `STAFF`, with security state `PENDING_PASSWORD_SETUP` | FR-RBAC-14d, §16.2 |
| I-14 | Inactivity expiry deletes the session row on the next request; a change to the timeout applies immediately | NFR-SEC-2, NFR-SEC-2a; FR-CFG-14 (sessions are not settled records) |
| I-15 | Every role, including Participant, may view its own action history | §2.4 ("View own action history: Participant Y"); FR-AUD-5 |
| I-16 | Audit rows hold foreign keys for actor and participant, and a typed `(target_type, target_id)` reference for later-phase entities, so the audit app never depends on business apps | FR-AUD-2; partial reading of FR-DATA-24 (decision D-AUD) |
