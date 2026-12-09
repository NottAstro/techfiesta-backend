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
| OD-04 | Team A production origin(s) and domain layout | 2 (cookie and CSRF settings); 5 | Serve the API and both frontends under one registrable domain, e.g. `api.` / `www.` / `admin.` **Interim header targets recorded 2026-12-09 for Phase 7.** These are security-review recommendations, not decisions: CSP `default-src 'self'; script-src 'self'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'`. `Permissions-Policy: camera=(self)` on the Admin Portal origin; a blanket `camera=()` would break FR-API-31a scanning. The QR `srcObject` needs no `media-src`. The portal must never be framed (`frame-ancestors 'none'`), so camera permission cannot be clickjacked. `CSRF_COOKIE_HTTPONLY` and `CSRF_USE_SESSIONS` must stay off unless the portal client changes; a `__Host-` cookie prefix is recommended. **Note (2026-12-09, AUD-02):** if Team A's site relays API calls through its own server, every participant shares that server's address: one combined per-address rate-limit bucket and the wrong audit source address. Recorded, not resolved. |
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
| OD-22 | DigitalOcean deployment shape: App Platform or Droplet(s); managed Redis-compatible store | 7 | Decide during Phase 7 planning; confirm current DO offerings then. **Note (2026-12-09, AUD-02; SD-89):** production now requires `TF_TRUSTED_PROXY_COUNT`, the number of proxies that append to `X-Forwarded-For` (0 = none). The right value depends on this decision (App Platform, Droplet, any CDN in front) and must be measured on the chosen platform; how DigitalOcean sets the header has not been verified. |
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
| OD-33 | Permission revocation and open sessions: FR-RBAC-16 ("must not require the target to sign out and back in") vs NFR-SEC-2 (sessions "invalidated server-side on … permission revocation"); `SECURITY_ARCHITECTURE.md` states both | 2 (Task 11) | **Open (raised 2026-12-08).** Engineering recommendation: an explicit revocation deletes the target's sessions (as a role change already does); an expired grant only stops working on the next request; a grant never ends sessions **Committee resolution 2026-12-09 (C-1; not owner-ratified):** an explicit revocation deletes the target's sessions; a grant or an expiry does not. Fully supported for revocation and grant; provisional for expiry. See `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3. |
| OD-34 | Confirm B-21 (permission catalogue: `PROCTOR`, `SIDEQUEST_MANAGE`, `SIDEQUEST_REVIEW` grantable; `EVENT_MANAGE` implicit, never stored; only Admin grants `SIDEQUEST_*`) before Task 11 is planned (§B: High calls are confirmed first) | 2 (Task 11) | **Open (raised 2026-12-08).** Recommendation: confirm as registered; no migration needed **Committee resolution 2026-12-09 (C-2; not owner-ratified):** catalogue confirmed (FR-RBAC-3a/3b are normative); only Admin grants `SIDEQUEST_*`. Event Coordinator → Volunteers only and the self-grant ban are provisional. See `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3. |
| OD-35 | May a temporary password replace a pending setup link? Today `credential-setup` with `TEMPORARY_PASSWORD` moves a `PENDING_PASSWORD_SETUP` account to `MUST_CHANGE_PASSWORD` (Task 9 behaviour; FR-RBAC-14a/14e) although FR-RBAC-14d says the account holds the pending state until the link is used | 2 (Task 10 acceptance) | **Open (raised 2026-12-08 by the Milestone A code review).** Recommendation: allow it (an Admin choosing the other FR-RBAC-14a mechanism supersedes the link, FR-RBAC-14c); record it as an interpretation **Committee resolution 2026-12-09 (C-9; provisional interpretation):** allowed. Departs from FR-RBAC-14d's literal wording; added to the v1.5 errata candidates (OD-24). See `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3. |
| OD-36 | A reset request checked just before a suspension can queue its OTP email after the suspension's cancellation; if the account is reinstated before the worker runs, the OTP is sent to the registered address | 2 (Task 10 acceptance) | **Open (raised 2026-12-08 by the Milestone A security review; low).** Recommendation: accept (the OTP goes only to the registered address and a fresh request would be allowed anyway) **Committee resolution 2026-12-09 (C-10):** closed by a code fix. The reset request re-checks eligibility under the account row lock before queueing the OTP email. See `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3. |
| OD-37 | The OD-12 / SD-26 allowlist for signed-in pending accounts (`ACCOUNT_STATE_ALLOWED_VIEWS`, `backend/apps/accounts/middleware.py`) omits `auth-otp-verify`, `auth-otp-resend` and `auth-signup-external`: a signed-in `PENDING_OTP` account cannot verify or resend its signup OTP, and a signed-in `REJECTED` applicant cannot reapply (OD-12 b), until they sign out. `auth-login` is on neither allowlist either, so a caller holding a restricted or pending session must log out before signing in again (found while drafting `docs/api/CONVENTIONS.md` v1) | 2 | **Open (raised 2026-12-09 by the architect during Task 12 planning; not changed).** Recommendation: add the route names per state, not to the shared set (`PENDING_OTP`: verify and resend; `REJECTED`: external signup). Security review conditions: rotate or end the session when a signed-in `PENDING_OTP` session verifies (the account becomes `ACTIVE`); keep `auth-login` out of the FR-RBAC-14p restricted-session allowlist; optionally require the body email to match the session account. Today's workaround (log out first) carries no security risk **Committee position 2026-12-09 (C-11):** allowlist unchanged (SD-26). The security auditor's per-state proposal is recorded. **Any change remains an owner decision.** Related: OD-41. See `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3. |
| OD-38 | Task 12 (profile) CP-0 decisions P-1 to P-10 | 2 (Task 12) | **Open.** See `docs/phase-2/TASK-12-IMPLEMENTATION-PLAN.md` §4 (draft) **Committee position 2026-12-09 (C-13):** P-1, P-4, P-5, P-6 and P-8 to P-10 resolved. **P-2 and P-3 need the owner.** Interim: the plan's option (a) for both. **P-7 decided by the owner (2026-12-09, after audit finding AUD-01): field names only; no personal value, old or new, in any audit row (NFR-PRIV-3; SD-88).** Raised for the owner: FR-TEAM-11 (details edited while under Admin review). See `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3. |
| OD-39 | Task 13 (audit reading) CP-0 decisions P-1 to P-8 | 2 (Task 13) | **Open.** See `docs/phase-2/TASK-13-IMPLEMENTATION-PLAN.md` §4 (draft) **Committee resolution 2026-12-09 (C-14, plus ruling C-16 on P-5):** resolved as recorded. A date-only `to` covers the whole Kolkata day. The export cap is a setting; the export stays `GET` (TB-33); the security auditor's `POST` recommendation is recorded as debt. See `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3. |
| OD-40 | Reapplication by a `REJECTED` applicant checks the account's password (OD-12 b), but that guess is limited only per source address, not per account, and is not counted as a failed login | 2 | **Open (raised 2026-12-09 by the Milestone B security review; low).** Recommendation: add a per-account limit (reuse the login-failure scope) **Committee resolution 2026-12-09 (C-12):** adopted. Reapplication password failures share the per-account login limit and are audited. **C-12a (provisional):** every taken-email refusal on external signup is counted and audited for that account (outcome `email_taken` or `invalid_credentials`). Otherwise the point at which 429 starts would reveal `REJECTED` applicants. Accepted by the security and code reviews. See `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md` §3. |
| OD-41 | An anonymous OTP verification that activates a `PENDING_OTP` account does not end that account's other (pending) sessions, which then become fully active without a session-key rotation | 2 | **Open (raised 2026-12-09 by the security auditor; low).** Recommendation: delete the account's other sessions on activation. Recorded as debt; not implemented |
| OD-42 | No notice reaches the old address when a participant's email change is confirmed (Task 12). A hijacked session plus the password can move the email to an attacker's address and then reset the password, and the owner gets no signal; NFR-SEC-2 does not end sessions on a profile change | 2 | **Open (raised 2026-12-09 by the Task 12 security review; medium).** This was the plan's P-4(b), deferred. Recommendation: at confirmation, send a non-credential notice to the old address that does not reveal the new address in full. It needs a new email template, which is new user-facing behaviour, so the owner decides. Mitigations already in place: the current password is required (P-4a), and credential emails to the old address are cancelled (P-5) |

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
| SD-34 | Task 4 CP-0 (D-1, 2026-12-08): the Task 4 plan is kept in the repository at `docs/phase-2/TASK-4-IMPLEMENTATION-PLAN.md`. The Phase 2 master plan is not committed or modified as part of Task 4 | Phase 2 Task 4 |
| SD-35 | Task 4 CP-0 (D-2): `GET` and `PATCH /api/admin/config` are authorised by a minimal Admin-role permission class, with an interface that is easy to replace. Task 11's capability table and capability management are not brought into Task 4; Task 11 replaces this class with its configuration capability | Phase 2 Task 4; FR-RBAC-3 |
| SD-36 | Task 4 CP-0 (D-3): a configuration change is audited as one `config.changed` record whose metadata is `{"settings_version": n, "changes": [{"field": "<setting>", "before": <old>, "after": <new>}]}`, one entry per changed setting. Setting names are values, never metadata keys, so the existing credential-key guard of the audit service (which seven setting names would trip, e.g. `reset_token_validity_minutes`) stays unchanged, unweakened and unbypassed; a test proves that all 19 settings can be audited | Phase 2 Task 4; FR-CFG-13, FR-RBAC-14m |
| SD-37 | Task 4 CP-0 (D-4): every configuration change writes one append-only `PlatformSettingsHistory` row holding full before and after snapshots of all 19 settings | Phase 2 Task 4; FR-DATA-18, FR-CFG-13 |
| SD-38 | Task 4 CP-0 (D-5): `PATCH /api/admin/config` must carry the configuration `version` the client edited. A stale version is refused with HTTP 409 in the standard error envelope, and nothing is written | Phase 2 Task 4; FR-CFG-13 |
| SD-39 | Task 4 CP-0 (D-6): rate limits use fixed windows aligned to the clock, counted with atomic increments; a refusal is 429 `RATE_LIMITED` with a `Retry-After` equal to the seconds left in the current window (TB-41). A burst of up to twice the limit across a window boundary is accepted | Phase 2 Task 4; FR-RBAC-15, NFR-SEC-8, NFR-SEC-9, FR-TEAM-15l |
| SD-40 | Task 4 CP-0 (D-7): when the rate-limit store (Redis) is unavailable, a rate-limited request fails closed with HTTP 503 `SERVER_ERROR`, as the health check reports an unavailable dependency. There is no fallback to an in-memory limiter outside tests | Phase 2 Task 4; FR-RBAC-15, NFR-SEC-8 |
| SD-41 | Task 4 CP-0 (D-8): rate-limit and lockout keys never contain a raw identifier: email addresses, SAP IDs and Unique User IDs are normalised and then HMAC-hashed with Django's `salted_hmac` (privacy hardening; no SRS requirement mandates it) | Phase 2 Task 4 |
| SD-42 | Task 4 CP-0 (D-9): the rate-limit store is the Django cache, configured by a new `TF_CACHE_URL` setting (Redis database 1; required in production) and an in-memory cache in tests. Only the documented tracked configuration files change (`config/settings/base.py`, `config/settings/test.py`, `config/urls.py`, `.env.example`); the owner adds the new line to the local `.env`, which is never edited for them | Phase 2 Task 4 |
| SD-43 | Task 4 CP-0 (D-10): a `PATCH /api/admin/config` that changes no value is refused `VALIDATION_FAILED`; the version does not change and no history row or audit record is written | Phase 2 Task 4; FR-CFG-13 |
| SD-44 | Task 4 CP-0 (D-11): AT-RBAC-01 and FR-RBAC-3 are marked Tested only once their complete acceptance tests pass against the real `/api/admin/config`. FR-CFG-12, FR-CFG-13, AT-CFG-07, FR-DATA-18, FR-RBAC-15, AT-RBAC-17, NFR-SEC-8, NFR-SEC-9 and FR-TEAM-15l stay Partial until the tasks they depend on are implemented | Phase 2 Task 4 |
| SD-45 | Phase 2 Tasks 4–8 accepted at the consolidated milestone review (owner, 2026-12-08), on the evidence of the milestone acceptance report: 655 tests passing, no migration, every change listed in `docs/phase-2/PROGRESS-LOG-TASKS-4-8.md`. The seven changes to previously approved code and tests listed there (C-1 to C-7) are accepted with it. Implementation decisions IMP-01 to IMP-16 are recorded below as SD-46 to SD-61; their IMP labels stay valid references in code and documents. Task 9 is not started | Phase 2 Tasks 4–8 |
| SD-46 | IMP-01 (accepted at the Tasks 4–8 milestone review, 2026-12-08): A stale `version` on `PATCH /api/admin/config` is answered with HTTP 409 and the existing code `VALIDATION_FAILED`, with `errors.version` naming the current version | Phase 2 Task 4; SD-38, FR-CFG-13; **Accepted** |
| SD-47 | IMP-02 (accepted at the Tasks 4–8 milestone review, 2026-12-08): Without `TF_CACHE_URL` outside production, the cache is a backend that refuses every operation (`apps.core.cache.UnavailableCache`), so rate-limited endpoints answer 503 instead of running unlimited | Phase 2 Task 4; SD-40, NFR-SEC-8; **Accepted** |
| SD-48 | IMP-03 (accepted at the Tasks 4–8 milestone review, 2026-12-08): The OTP failure counter (NFR-SEC-9) counts failures within one cooling-off period: `otp_max_failed_verifications` failures within `otp_cooldown_minutes` set the lock for `otp_cooldown_minutes` | Phase 2 Task 4; NFR-SEC-9, FR-TEAM-15k; **Accepted** |
| SD-49 | IMP-04 (accepted at the Tasks 4–8 milestone review, 2026-12-08): `tests/conftest.py` defaults `TF_CACHE_URL` to the local cache URL so that tests importing production settings in-process still load them; a subprocess test proves production refuses to start without it. **Amended 2026-12-09 (owner-authorised; acceptance package §17.6 O-1):** the default is no longer the development Redis (`127.0.0.1:56379/1`). It is now the deliberately unreachable `redis://tf-test-cache-unset.invalid:1/1` (`.invalid` never resolves, RFC 6761; port 1 is not a Redis port). A value set explicitly in the environment is kept, as before | Phase 2 Task 4; SD-42; **Accepted** (amendment owner-authorised) |
| SD-50 | IMP-05 (accepted at the Tasks 4–8 milestone review, 2026-12-08): `update_settings` gained an optional `source_address`, recorded on the `config.changed` audit row | Phase 2 Task 4; FR-AUD-2, FR-CFG-13; **Accepted** |
| SD-51 | IMP-06 (accepted at the Tasks 4–8 milestone review, 2026-12-08): Setup-link tokens minted by the email worker (TB-47) carry no `issued_by`; the issuing Admin is on the audit record sharing the email's correlation id | Phase 2 Task 6; TB-47, FR-RBAC-14a; **Accepted** |
| SD-52 | IMP-07 (accepted at the Tasks 4–8 milestone review, 2026-12-08): The OTP request counter is keyed by account; a resend for an email with no pending account consumes a counter keyed by that email, so known and unknown emails behave identically (429 after the same count) | Phase 2 Task 7; NFR-SEC-9, FR-TEAM-6; **Accepted** |
| SD-53 | IMP-08 (accepted at the Tasks 4–8 milestone review, 2026-12-08): On reapplication (OD-12 b) the earlier ID document file is kept, not deleted; its reference is on the `approval_requested` audit record | Phase 2 Task 8; OD-12 (b), FR-TEAM-13, NFR-PRIV-3; **Accepted, provisional** pending the ID-document retention policy (NFR-PRIV-3) |
| SD-54 | IMP-09 (accepted at the Tasks 4–8 milestone review, 2026-12-08): A campus not on the active `Campus` list, including "Other" with `campusOther` free text, is refused on `campus` | Phase 2 Task 7; FR-TEAM-3, OD-14; **Accepted, interim** pending OD-14 |
| SD-55 | IMP-10 (accepted at the Tasks 4–8 milestone review, 2026-12-08): Consent notice version is the code constant `CONSENT_NOTICE_VERSION = "2026-12-v1"`, stored with `consent_at` | Phase 2 Task 7; NFR-PRIV-2, TB-64; **Accepted**; the consent notice text must be agreed with Team A |
| SD-56 | IMP-11 (accepted at the Tasks 4–8 milestone review, 2026-12-08): `write_password` also retires every other outstanding credential of the account (live setup links and temporary passwords superseded, live reset tokens and reset OTPs consumed) | Phase 2 Task 6; FR-RBAC-14b, FR-RBAC-14c, FR-DATA-27; **Accepted** |
| SD-57 | IMP-12 (accepted at the Tasks 4–8 milestone review, 2026-12-08): Email retry policy: 5 attempts, backing off 1, 2, 4 and 8 minutes; then `FAILED`. Only the exception type is stored as the error | Phase 2 Task 5; FR-CNT-14; **Accepted** |
| SD-58 | IMP-13 (accepted at the Tasks 4–8 milestone review, 2026-12-08): A login refused for `PENDING_PASSWORD_SETUP`, `SUSPENDED` or an expired temporary password is audited as `login_failed` (with its outcome) and counts towards the failure limits | Phase 2 Task 7; FR-RBAC-15, I-5; **Accepted** |
| SD-59 | IMP-14 (accepted at the Tasks 4–8 milestone review, 2026-12-08): A rejection records `approval_reason` and the audit record but leaves `approved_by` / `approved_at` empty | Phase 2 Task 8; FR-TEAM-13, FR-TEAM-14; **Accepted** |
| SD-60 | IMP-15 (accepted at the Tasks 4–8 milestone review, 2026-12-08): Production now also requires `TF_CREDENTIAL_HMAC_KEY`, `TF_SETUP_LINK_BASE_URL` and `TF_PRIVATE_MEDIA_ROOT` (fail fast at startup); `TF_EMAIL_*` stay optional until OD-02 | Phase 2 Task 6, 8; NFR-SEC-4, FR-SEC-1; **Accepted** |
| SD-61 | IMP-16 (accepted at the Tasks 4–8 milestone review, 2026-12-08): Password and identifier inputs are capped at 4096 / 254 characters | Phase 2 Task 7; NFR-SEC-6; **Accepted** |
| SD-62 | Required Task 9 security fix (milestone finding D-1, low severity): OTP verification must count failures for an email that names no account under an email-keyed lock, exactly as failures for a known account are counted, so a lock (429) no longer distinguishes registered from unregistered emails; and OTP verification must also be limited per source address | Phase 2 Task 9 (before its other work); NFR-SEC-8, NFR-SEC-9. Until then NFR-SEC-8 stays Partial. **Resolved: implemented and tested in Task 9 (2026-12-08), accepted with Task 9 (SD-65)** (`docs/phase-2/TASK-9-IMPLEMENTATION-PLAN.md` §6) |
| SD-63 | Tracked findings (milestone review): D-2, development only: the console email backend writes OTP codes and setup links to the worker's output; production uses SMTP, so this never applies to production, and worker logs must not be shared. D-3, Phase 7: there is no request-level upload size cap, so an oversized file is streamed to temporary disk before it is refused; to be closed with `DATA_UPLOAD_MAX_*` settings and proxy limits in deployment | D-2: development only; D-3: Phase 7 |
| SD-64 | Technical debt recorded at the milestone review: (1) the email worker sends inside an open transaction that locks the `EmailLog` row, for up to the 10-second SMTP timeout; (2) the Redis counter is created by `add` and then incremented, and a counter that expires between the two is recreated without an expiry; it cannot cause wrong limiting, because keys name their window, but it is never removed; (3) earlier ID documents are retained on reapplication (SD-53 / IMP-08) until an ID-document retention policy exists (NFR-PRIV-3) | Open debt; to be scheduled |
| SD-65 | Phase 2 Task 9 accepted at its final review (owner, 2026-12-08): password change, reset request / verify / complete, password setup, Admin credential issue and forced reset, on the evidence in `docs/phase-2/TASK-9-IMPLEMENTATION-PLAN.md` (§6–§8): 726 tests passing, no migration. Accepted with it: the SD-62 fix; the fix of the check-then-write race in `change_password` found by the two-connection test (the account row is locked before `current` is checked); and implementation decisions IMP-17 to IMP-26 as written in that plan (§3, re-checked in §7.1), IMP-20 and IMP-23 as amended by SD-66 and SD-67 and IMP-22 as fixed by SD-68. Task 10 is not started | Phase 2 Task 9 |
| SD-66 | IMP-20 as amended (owner decision at the Task 9 review, 2026-12-08): a password reset is unavailable to an account in `PENDING_PASSWORD_SETUP`, which keeps that state until its setup link is used (FR-RBAC-14d); the Admin reissues the link. The reset request answers with the same generic response as for any other identifier and issues no OTP; verification issues no reset token and completion refuses any reset token (`RESET_TOKEN_INVALID`), so a reset OTP or token issued before the setup link cannot be used. A reset stays available to `ACTIVE` accounts in any other security state (OD-30 b) | Phase 2 Task 9; FR-RBAC-14d, FR-TEAM-15i, FR-TEAM-15n; **Accepted** |
| SD-67 | IMP-23 as amended (owner decision at the Task 9 review, 2026-12-08): an Admin may force a password reset on any staff account, suspended ones included (FR-RBAC-14l). The operation sets only `FORCE_PASSWORD_RESET` and ends sessions; it never changes the suspension, so a suspended account still cannot sign in (`ACCOUNT_NOT_ACTIVE`) or reset its password (FR-TEAM-15n). Credential issue (setup link, temporary password) still requires an `ACTIVE` staff account | Phase 2 Task 9; FR-RBAC-14l, FR-TEAM-15n, I-6; **Accepted** |
| SD-68 | `SETUP_LINK` response contract of `POST /api/admin/accounts/:id/credential-setup` (owner decision at the Task 9 review, 2026-12-08; fixes IMP-22's variance from the master plan §7.1 row 14). `SETUP_LINK` → `{ok, mechanism: "SETUP_LINK", expires_at: null, validity_hours: <int>}`: the email worker mints the link when it sends it (TB-47), so its expiry starts then and no expiry timestamp is generated in advance. `TEMPORARY_PASSWORD` → `{ok, mechanism: "TEMPORARY_PASSWORD", expires_at: "<ISO 8601>", temporary_password}`. `expires_at` is always present; clients must handle `null` | Phase 2 Task 9; FR-RBAC-14a, FR-RBAC-14h, TB-47; **Accepted** |
| SD-69 | `HELD_PARTIAL` (owner decision at the Task 9 review, 2026-12-08): `scripts/srs_trace.py` holds a requirement at Partial, with a recorded reason shown in the matrix, even when every SRS acceptance test citing it passes; an entry naming an ID the SRS does not define fails `srs_trace check`. FR-RBAC-14m is held at Partial until Task 10 implements account-creation auditing; AT-ACC-44 alone does not cover it. *(2026-12-09: the hold was lifted at T10-E on full-scope evidence, `tests/accounts/test_credential_audit_trail.py`; subject to Task 10 acceptance)* | Phase 2 Task 9 (until Task 10); FR-RBAC-14m; **Accepted** |
| SD-70 | Task 10 D-1 (owner, Task 10 CP-0, 2026-12-08): an active Admin is a staff account with role `ADMIN`, state `ACTIVE` and security state other than `PENDING_PASSWORD_SETUP`; `MUST_CHANGE_PASSWORD` and `FORCE_PASSWORD_RESET` do not disqualify it (TB-69) | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-71 | Task 10 D-2 (owner, CP-0, 2026-12-08): every operation that can change active-Admin membership (creating an Admin, `create_first_admin`, initial setup completion, temporary-password and setup-link issue, suspension, reinstatement, role change) is serialised by one transaction-scoped PostgreSQL advisory lock with a stable namespaced key (`techfiesta.accounts.admin_set`, `apps/accounts/admin_set.py`), taken as the first lock of its transaction and held until it ends; removals are guarded against leaving zero active Admins, including a setup link issued to the last active Admin. The email worker cannot change membership and takes no advisory lock (SD-81) | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-72 | Task 10 D-3 (owner, CP-0, 2026-12-08): Admin may suspend and reinstate any account, participants included; an Event Coordinator only Volunteers; reason and audit mandatory; only `ACTIVE → SUSPENDED` and `SUSPENDED → ACTIVE` | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-73 | Task 10 D-4 (owner, CP-0, 2026-12-08): Event Coordinators list Volunteers only, enforced in the service | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-74 | Task 10 D-5 (owner, CP-0, 2026-12-08): Admins list all accounts with `role`, `state` and search filters through a strict field allowlist (no credential, hash, ID document or private security metadata) | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-75 | Task 10 D-6 (owner, CP-0, 2026-12-08): `create_first_admin` refuses if any Admin account exists; `--reissue-setup-link` only for a sole Admin that is staff, `ACTIVE`, `PENDING_PASSWORD_SETUP`, with the supplied normalised email; it reuses the setup-link service, invalidates the previous link, never creates an account or changes a role. A concurrent insert of the same email is reported as a refusal, never a traceback (SD-87) | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-76 | Task 10 D-7 (owner, CP-0, 2026-12-08): a last-Admin refusal is HTTP 409 `VALIDATION_FAILED` in the standard envelope | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-77 | Task 10 D-8 (owner, CP-0, 2026-12-08): a role change to the current role is refused `VALIDATION_FAILED` with no audit record and no session invalidation (independent of SD-43) | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-78 | Task 10 D-9 (owner, CP-0, 2026-12-08): the optional staff phone reuses the participant phone validation; no uniqueness or mandatory rule | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-79 | Task 10 D-10 (owner, CP-0, 2026-12-08): Event Coordinators reissue Volunteer setup links through the existing `credential-setup` endpoint, `SETUP_LINK` only and Volunteer targets only; Admin authority unchanged | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-80 | Task 10 D-11 (owner, CP-0, 2026-12-08): suspension atomically revokes credentials issued before it (setup links, temporary passwords, whose password becomes unusable, reset tokens, live OTPs) in its own transaction, through `passwords.py`; security state is unchanged; a user-chosen password is kept. Since Milestone A it also cancels every queued credential email of the account (SD-81) | Phase 2 Task 10; **Decided at CP-0; Task 10 acceptance pending** |
| SD-81 | F1, stale credential emails (owner authorisation, 2026-12-08, T10-D remediation "Milestone A"): only the latest valid request may produce a usable credential. The email worker locks the account `FOR NO KEY UPDATE SKIP LOCKED` before claiming a credential email (a busy account leaves the row `PENDING` for the sweep, no attempt used) and mints only if the row is the newest for (account, template, purpose) and the locked account still qualifies: setup link = staff, `ACTIVE`, `PENDING_PASSWORD_SETUP`; reset OTP = reset-eligible (SD-66); signup OTP = `PENDING_OTP`; profile OTP never until Task 12 defines it (OD-28). A stale row ends `FAILED` with `last_error` `not-current`. Queued setup-link and reset-OTP emails are cancelled (`FAILED`, `last_error` `cancelled`) under the account lock by a password write, a security-state change and a temporary-password issue; a first-Admin reissue cancels earlier setup-link emails; suspension cancels every credential email. `complete_setup` also requires `PENDING_PASSWORD_SETUP`. No new email state and no migration. Amends SD-57: these two fixed markers are stored in place of an exception type | Phase 2 T10-D remediation; FR-RBAC-14c, FR-RBAC-14d, FR-CNT-14, NFR-SEC-2; **Implemented; independent code review ACCEPT, security review conditions closed; owner acceptance pending** |
| SD-82 | F2 (owner authorisation, 2026-12-08): an Admin cannot force a password reset on an account in `PENDING_PASSWORD_SETUP` (400 `VALIDATION_FAILED`, `errors.account`; nothing written or audited); setup must complete first, or the link is reissued. `set_security_state` never moves an account out of `PENDING_PASSWORD_SETUP`, and `write_password` releases it only through the setup link (see OD-35 for the temporary-password path). Amends SD-67 ("any staff account"): FR-RBAC-14d and FR-RBAC-14s prevail over FR-RBAC-14l's "any" for this state | Phase 2 T10-D remediation; FR-RBAC-14d, FR-RBAC-14l, FR-RBAC-14s; **Implemented and reviewed; owner acceptance pending** |
| SD-83 | F3 (owner authorisation, 2026-12-08): an issued temporary password that has expired or been superseded is refused at login (`TEMPORARY_PASSWORD_EXPIRED`) whatever the account's security state. Implementation detail (architect review): the refusal applies only while the account's password is still that issued one (`password_changed_at` absent or earlier than the record), so a password the user later chooses is never refused even if it equals an old temporary value | Phase 2 T10-D remediation; FR-RBAC-14g, AT-ACC-45; **Implemented and reviewed; owner acceptance pending** |
| SD-84 | Hardening found by the Milestone A security review (implementation decisions, need owner confirmation at Milestone A acceptance): `change_password` re-checks the account under its row lock and refuses `PENDING_PASSWORD_SETUP` (401 `PASSWORD_SETUP_PENDING`) and `SUSPENDED` (403 `ACCOUNT_NOT_ACTIVE`), so a request in flight cannot bypass setup or a suspension; while `MUST_CHANGE_PASSWORD`, a new password equal to the current temporary one is refused (400 `VALIDATION_FAILED`, `errors.next`, FR-RBAC-14i) | Phase 2 T10-D remediation; FR-RBAC-14d, FR-RBAC-14i; **Implemented and reviewed; owner confirmation pending** |
| SD-85 | Test isolation (owner authorisation, 2026-12-08; deviation from Task 10 plan §9.4): `backend/tests_committed/` refuses `--reuse-db`, refuses a session that also collects `tests/`, and asserts the database is a `test_*` database other than `TF_DB_NAME` before its raw Admin-demotion cleanup; `tests/` refuses `tests_committed/` items. Rate-limit tests pin the limiter clock (`throttles._now`); the reset-request floor is measured with `time.perf_counter` | Phase 2 tests; **Implemented and reviewed; owner acceptance pending** |
| SD-86 | Debt and operations notes (extends SD-64 (1)): the email worker now also holds the account row (`FOR NO KEY UPDATE`) during the SMTP send, bounded by `EMAIL_TIMEOUT = 10` s per socket operation, set in every environment; a membership-changing operation on that account waits for it while holding the advisory lock. Two credential emails for one account in quick succession: the second may wait up to one sweep interval. Deploy note: drain old email workers before new business code runs (an old worker locks the email row before the account, which can deadlock with the new cancellation) | Open debt; Phase 7 deployment runbook |
| SD-87 | Integrity mapping (owner authorisation, 2026-12-08): a creation path turns a concurrent duplicate into a field error by the violated constraint's name only (`apps/accounts/integrity.py`: `accounts_account_email_key`, `accounts_account_email_ci_unique` → `email`; `accounts_account_sap_id_key` → `sap`); any other integrity error is re-raised (500), never reported as a taken email. Applies to staff creation, NMIMS and external signup, and `create_first_admin`; temporary-password issue retries only on its token-hash collision | Phase 2 T10-D remediation; **Implemented and reviewed; owner acceptance pending** |
| SD-88 | OD-38 P-7 (owner decision, 2026-12-09, after audit finding AUD-01): the audit row of a profile change names the changed fields only (`metadata.fields`); a held email or SAP ID change also carries the `PendingProfileChange` id (and, under P-5, the ids of the pending changes it retired). No personal value, old or new, is written to the audit rows of a profile change (`identity.profile_changed`, `identity.otp_issued`, `identity.otp_verified`, and `identity.login_failed` for a wrong current password). Passwords, OTPs and setup or reset tokens are never recorded in any audit row. Apart from free-text `reason` values that staff type, personal data sits in mutable tables and files (`Account`, `PendingProfileChange.new_value`, `EmailLog.recipient`, the stored ID documents), so an NFR-PRIV-3 purge stays possible; what that purge covers and how long each table keeps data are open owner policy questions (Task 12 plan §6, retention note). No retention or deletion rule was introduced. Code: `apps/accounts/services/profile.py`; test: `tests/accounts/test_profile_audit_privacy.py` | Phase 2 Task 12; NFR-PRIV-3, FR-TEAM-52, FR-AUD-1; **Owner decision; implemented and independently reviewed; backend tests executed and passing (2026-12-09, Option B: main 1779, race 59; acceptance package §17)** |
| SD-89 | Deployment requirements from the authorised remediation (2026-12-09; audit findings AUD-02 and AUD-03): (1) production refuses to start without `TF_TRUSTED_PROXY_COUNT` (no default; 0 = no proxy). The client address for rate limits and the audit `source_address` is the Nth `X-Forwarded-For` entry from the right, falling back to `REMOTE_ADDR` (N = 0 uses `REMOTE_ADDR` only; a fallback with N ≥ 1 logs one warning); one function (`apps.audit.service.client_address`) is the only reader. (2) Importing `config` (WSGI, ASGI, the Celery worker and beat) without `DJANGO_SETTINGS_MODULE` fails at startup; there is no default, so a production web, worker or beat process can no longer run the development settings by accident. `manage.py` still defaults to the development settings, and the console email backend is still the default in `base.py` (residuals, recorded for the Phase 7 runbook). (3) Open (proposal, needs approval; SR-5): `prod.py` always sets `SECURE_PROXY_SSL_HEADER`, so with `TF_TRUSTED_PROXY_COUNT=0` a directly reachable app would trust a client-sent `X-Forwarded-Proto: https` and skip the NFR-SEC-5 rejection. Options: refuse 0 in production, or set the header only when N ≥ 1. To be resolved before any internet-facing deployment | Phase 7 deployment runbook; OD-22; **Implementation decisions; owner confirmation pending. Item (3) resolved by SD-96. Backend tests executed and passing (2026-12-09, Option B; acceptance package §17)** |
| SD-90 | **D-1, owner decision (2026-12-09): retention of pending profile changes.** A `PendingProfileChange` row is deleted once it is resolved, and no row is kept longer than **30 days**. Resolved means: verified and applied; cancelled (superseded, retired, or refused as taken); or expired (its OTP lapsed unconfirmed). **Reading to confirm:** the 30 days count from the resolving event and are a maximum, so a shorter period is allowed. The model has no expiry column, so "expired" is derived from the linked OTP's validity. **Not decided:** whether the period is Admin-configurable. The acceptance package (§16.1) proposed a setting; a fixed 30-day ceiling needs none | NFR-PRIV-3, FR-TEAM-50. Limits the OD-42 trail to 30 days. **Decided; not implemented**: needs a scheduled task and tests, plus a schema CP if a setting is added. Gate: before real participant data |
| SD-91 | **D-2, owner decision (2026-12-09): email-log recipients.** When a participant's personal data is purged, `EmailLog.recipient` on their rows is redacted to a fixed placeholder. The row stays, with its template, trigger, purpose, timestamps and outcome. From the §16.1 proposal, not separately decided: queued emails are cancelled before the redaction, so a purge never sends mail | FR-CNT-14 holds until the purge; NFR-PRIV-3 takes precedence after it (an interpretation; errata candidate, OD-24). **Decided; not implemented** (part of the purge module, SD-94) |
| SD-92 | **D-3, owner decision (2026-12-09): ID-document retention.** ID documents are deleted within **90 days** after verification closes, subject to documented institutional requirements. **Readings to confirm:** "verification closes" means the Admin's approve or reject decision on the external application, and a reapplication reopens it; the rule covers the current document and any earlier one alike. **Differs from the §16.1 proposal**, which kept the current document until the purge. **Consequences:** after deletion an Admin can no longer re-check the document; a reapplication made after deletion must carry a new document; the download route must answer 404 for a missing file (AUD-17, P1, a prerequisite). Amends SD-53. **Open:** which institutional requirements exist, and where they are documented (the owner supplies them; until then the 90-day rule applies) | NFR-PRIV-1, NFR-PRIV-3, FR-TEAM-9/10/11, FR-SEC-1. **Decided; not implemented.** Gate: before real external applicants |
| SD-93 | **D-4, owner decision (2026-12-09): staff free-text reasons** must be concise and factual, with no credentials and no unnecessary sensitive personal information. **Mechanism:** guidance, as proposed in §16.1: helper text under every reason field, staff onboarding, and a `docs/api/CONVENTIONS.md` line. No automated filter has been decided | FR-AUD-2, FR-AUD-3, NFR-PRIV-3. **Decided; not implemented** (Phase 3 helper text and the docs line). Residual: anything typed stays permanent (FR-AUD-3) |
| SD-94 | **D-5, owner decision (2026-12-09): purge scope.** The NFR-PRIV-3 purge covers primary records, pending changes, audit-related personal data, email logs, ID documents, exports, application logs and derived copies; backup expiry must be defined. **Open items:** (1) **The backup expiry period:** not yet given. (2) **Audit-related personal data vs the append-only audit log.** No role can change an audit row (FR-AUD-3: REVOKE plus the TB-49 trigger), and NFR-PRIV-3 itself keeps audit records "intact in pseudonymised form". Personal data that audit rows reach through the account is purged by clearing the account fields they reference. The values stored inside audit rows (`source_address`, staff-typed `reason`) cannot be cleared without reversing TB-49. **The owner must choose:** keep `source_address` as documented security data; store truncated addresses from now on; or approve a sanctioned redaction path, which reverses TB-49 and needs its own decision. (3) The retention-period setting, and where the pre-purge export is stored (§16.1 D-5 table). (4) **Derived copies:** downloaded audit CSVs and the pre-purge export leave the system, so they need an Admin handling rule | NFR-PRIV-1, NFR-PRIV-3, FR-AUD-3, FR-CNT-14. **Scope decided; not implemented.** A separate module with its own plan and schema approval (TB-36). Gate: scope before real data; the module before the end-of-festival purge |
| SD-95 | **D-6, owner decision (2026-12-09): the FR-TEAM-18 hold** is lifted only with implementation, independent review and executed regression evidence for the three clauses of §16.1 D-6 (stable, displayed, safe to share) | FR-TEAM-18 stays in `scripts/srs_trace.py` `HELD_PARTIAL` (Partial) until then. **Decided; no change needed now** |
| SD-96 | **R-1, owner decision (2026-12-09): `X-Forwarded-Proto` is trusted only through trusted proxies, failing closed.** A client-supplied `X-Forwarded-Proto` counts only when the request comes through explicitly trusted proxy infrastructure, meaning all three of: `TF_TRUSTED_PROXY_COUNT` ≥ 1; a proxy that overwrites the header; an app reachable only through that proxy. Otherwise the header is ignored and the real connection decides. A misconfiguration refuses requests rather than treating them as secure. Resolves SD-89 (3) and SR-5 | NFR-SEC-5, AT-SEC-01. **Decided; not implemented.** About 10 lines in `prod.py` plus tests (§16.1); needs implementation authorisation. Gate: before any internet-facing deployment. **Update (2026-12-09): implemented under the delegation (SD-99), TD-15; NFR-SEC-5 / AT-SEC-01 stay held at Partial until the Phase 7 deployment check (TD-24)** |
| SD-97 | **R-7, owner decision (2026-12-09): no self-issued temporary passwords.** The server refuses a `TEMPORARY_PASSWORD` issue whose target is the acting Admin, and the portal does not offer it on the Admin's own row. An Admin who needs new credentials asks another Admin or uses the normal reset. **Added by the owner:** a sole Admin must have an independently verified institutional recovery process. It is to be designed and documented; nothing is built (`create_first_admin` refuses while an Admin exists; Phase 2 plan risk R14). **Not decided:** the other self-targeted actions (AUD-24) | FR-RBAC-14e, FR-RBAC-14h; SR-10. **Decided; not implemented.** Gate: before Phase 3 acceptance; the recovery process before real use. **Update (2026-12-09): the server refusal is implemented (TD-16); the portal hiding and the recovery process are open** |
| SD-98 | **R-3, owner decision (2026-12-09): durable OTP lockout.** P2 is the approved design direction: a nullable `last_failed_at` on `EmailOtp`; the count carried over on a resend inside the cooling-off period; the lock checked and updated under the existing row lock (§16.2). Redis `maxmemory-policy noeviction` is the interim safeguard (`docs/ARCHITECTURE.md` §14). **No implementation is authorised.** The migration will need its own CP with its SQL | NFR-SEC-9, FR-TEAM-5, FR-TEAM-15k; AUD-33. **Hard gate before Phase 4 adds guessable codes.** **Update (2026-12-09): the owner's delegation (SD-99) named this design and its implementation as the team's; implemented with B-01 under TD-07, migration `accounts/0004` (applied to disposable test databases only; applying it to the development database needs the owner's authorisation)** |
| SD-99 | **Owner decision (2026-12-09, 17:40 IST): technical authority delegated.** All technical decisions for Phase 2 closure, Phase 3 and Phase 4 (architecture, database design, API contracts, security implementation including the OTP lockout design, test strategy, frontend structure, performance, refactoring, sequencing) are taken by the engineering team of specialist agents after independent and adversarial review, and recorded with rationale as **TD-nn** in §F, never as owner approvals. The owner keeps: changes to or contradictions of an approved SRS requirement; new or changed business rules and workflows; institutional policy, retention and official campus data; significant scope, budget or operational change; authorisations under the Git, database and deployment restrictions; phase acceptance | Governance for Phases 2–4; owner questions are batched with one recommendation each |
| SD-100 | **Owner authorisations (2026-12-09, about 17:45 IST):** (1) standing approval, until the Phase 4 report, for isolated test runs on two disposable containers only (PostgreSQL 17 on 127.0.0.1:55433, Redis 7 on 127.0.0.1:56380; tmpfs; fresh test-only credentials; no `.env`; only those containers removed), now `scripts/test-isolated.sh`; (2) **local commits only**, never pushed, at verified milestones, authored per SD-11, on the current branch, and a new branch per phase from the previous tip; (3) gate Z-4 on the development database: `migrate --plan`, `check_db_privileges`, and the scripted runtime walk; (4) phase gates: one CP-Z sign-off package from the team; Phase 3 completion and Phase 4 planning may proceed in parallel; no Phase 4 code before the owner signs CP-Z | Done so far: commits `f60a689`, `e399a3a`, `6a9174f`, `47d15ae`, `d449664`; Z-4a passed on the development database (no pending migration; privileges OK); the walk ran on an isolated live stack instead (TD-03) |
| SD-101 | **Owner rulings for CP-Z (2026-12-09, 18:46 IST), all as the team recommended (acceptance package §19.4):** (1) ruling C-1 / OD-33 ratified: revoking a permission ends the holder's sessions; granting or expiry does not (errata note OD-24: NFR-SEC-2 over FR-RBAC-16); (2) ruling C-2 / OD-34 ratified and **B-21 confirmed**: the permission catalogue; an Event Coordinator may grant PROCTOR to Volunteers only; no self-grant; (3) ruling C-9 / OD-35 ratified: a temporary password supersedes a pending setup link (errata note vs FR-RBAC-14d's wording); (4) ruling C-13 P-4 ratified: the current password is required to change email or SAP ID; (5) SD-82 confirmed: no forced reset while `PENDING_PASSWORD_SETUP`; (6) OD-38 P-2, option (a): email and SAP ID changes only for `ACTIVE` accounts with security state `NONE`; (7) OD-38 P-3, option (a): institution and city are not self-editable; (8) **FR-TEAM-11: profile edits are frozen while `PENDING_APPROVAL`**, so an approval covers exactly what the Admin saw; (9) **OD-30 amended (N-2):** an Admin credential issue is a second legitimate way out of `FORCE_PASSWORD_RESET` (the compromised password is replaced). **CP-Z sign-off:** the owner signs CP-Z on the condition that items 8 and 9 are implemented and the isolated re-verification is green | Closes Z-5b, Z-6 and N-2; implementation and verification recorded in the acceptance package §19 |
| SD-102 | **Owner authorisation (2026-12-09):** apply migration `accounts/0004` (nullable `EmailOtp.last_failed_at` plus CHECK `accounts_emailotp_failed_at_has_count`) to the **development** database with `migrate` as the owner role, then re-check `migrate --plan` and `check_db_privileges` | SD-98 / TD-07; this one migration only |
| SD-103 | **Owner rules to start Phase 4 (2026-12-09), as recommended:** O-1 (4.1, DP-12; amends SD-26/OD-12): the public festival endpoints answer a signed-in `PENDING_*` or `REJECTED` account exactly as an anonymous caller; accounts in a security state stay refused (FR-RBAC-14p). O-2 (4.3): a scoped Event Coordinator may edit only the schedule slots and venues of assigned events; state, windows, roster lock, fee, capacity, eligibility, coin rewards and slug stay Admin-only (§2.2.4). O-3 (4.3): event lifecycle moves are explicit Admin actions, except result submission by the Event Coordinator (to RESULTS_PENDING) and Admin finalisation; nothing moves on a timer; LIVE gates §5.7 event check-in only, not SideQuest lab check-in | Unblocks slices 4.1 and 4.3 after CP-Z; OD-14 (campus list) still to be supplied, not blocking the start |
| SD-104 | **Owner ruling (2026-12-09), AUD-24:** the server refuses any actor suspending their own account or changing their own role; self force-reset and self setup-link stay allowed (recoverable by email) | Phase 3 acceptance item; the portal hides these actions on the actor's own row (`is_self`, TD-16) |
| SD-105 | **Owner decision (2026-12-09, about 19:50 IST): Phase 3 (Admin Portal foundation) is ACCEPTED**, on the evidence in `docs/phase-3/PHASE-3-COMPLETION-RECORD.md` (commits `6a9174f`, `6f90169`, `f232fdb`); the real screen-reader pass stays recorded as an open manual check before go-live | Phase 3 closed; Phase 4 branch from the Phase 3 tip |
| SD-106 | **Owner rulings for slice 4.3 (2026-12-09), as the team recommended:** (1) eligibility constraints combine with AND; a campus restriction means NMIMS-only; every listed prerequisite event is required; (2) capacity cannot be lowered below places taken or reserved (close registration to stop sign-ups); (3) roster lock and registration close are independent (FR-TEAM-40 "may differ"; no ordering constraint); (4) a Coordinator's slot and venue edits end when the event goes LIVE; every edit is frozen once the Admin finalises; (5) a Coordinator's PROCTOR grants are always limited to events they are assigned to; (6) a reason is required for every event lifecycle change, archive and restore, not for routine detail edits; (7) programme restrictions match case-insensitively after normalising spaces, with no programme list for now; (8) the SRS single winner-reward amount is paid to each placement the Admin finalises as a winner | Slice 4.3 plan (and 4.6f for item 8) |
| SD-107 | **Owner authorisation (2026-12-09): standing approval for the rest of Phase 4** to apply each Phase 4 migration to the development database as the owner role, only after it passes the full isolated suites, with `migrate --plan` and `check_db_privileges` before and after and the SQL recorded in the slice record; never reverse a migration on the development database without asking | Replaces per-migration authorisations like SD-102 for Phase 4 |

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

## F. Technical decisions under delegated authority (TD-nn, from 2026-12-09)

Taken by the engineering team under SD-99 after independent specialist review and adversarial review (Agent H). **None of these is an owner approval.** Status: **Implemented** (with tests run on isolated services), **Decided** (awaiting implementation), **Deferred** (gate named). Owner questions that arose are listed in the acceptance package §19, never here. Citation rule (TD-01): only register IDs are cited bare (SD, OD, TB, B, I, AUD, TD); scoped labels carry their register ID, e.g. "SD-90 (package D-1)", "SD-72 (Task 10 D-3)", "T12/P-2"; committee rulings are written "ruling C-n".

| TD | Decision | Rationale and evidence | Status |
|---|---|---|---|
| TD-01 | Citation and ID convention above; no renumbering of history | Agent A found D-n, R-n, P-n, C-n, I-n and A-n reused across tasks and reports | Implemented (this register) |
| TD-02 | One authoritative CP-Z checklist (acceptance package §19) supersedes §16.3 A, §17.8 and the close report §5 | Agent A: three lists disagreed; Agent H confirmed | Implemented (package §19) |
| TD-03 | Gate Z-4: read-only checks on the development database (SD-100 (3)), and the runtime walk on an **isolated live stack** (`scripts/test-isolated.sh walk`) instead of the development database | The development worker container still runs code loaded at 10:46 IST and restarting it is not authorised; the isolated stack runs the current code end to end over real HTTP and writes no development data | Implemented: Z-4a passed (no pending migration; privileges OK); walk 34/34 steps |
| TD-04 | Repository procedure for isolated test runs: `scripts/test-isolated.sh` (all, main, race, static, walk) and `scripts/runtime_walk.py` | Agent F (F-2): the Option B procedure was not reproducible from the repository | Implemented (`d449664`) |
| TD-05 | `.gitignore` re-includes `admin-portal/src/**`, ignores `.env.*` (not `.env.example`), `.claude/settings.local.json`, `/.test-runs/`; `.gitattributes` pins `*.sh` to LF | Agents F and H: unanchored Python patterns could hide portal source; local settings only ignored globally | Implemented (`f60a689`, `d449664`) |
| TD-06 | Phase 3 work, built during the Phase 2 window (ruling C-22), stays on `phase-2/identity-security`; the Phase 4 branch is created from the tip after CP-Z | SD-100 (2); merges are not authorised, so splitting Phase 3 onto another branch now would strand the Phase 2 fixes | Implemented |
| TD-07 | **SD-98 + B-01 lockout rules** (Agent H's adjudication of the security and backend designs): (1) `EmailOtp.last_failed_at` + CHECK `last_failed_at IS NULL OR attempt_count >= 1` (migration `accounts/0004`); (2) one sliding failure window for Redis and the row (Redis `OtpLockout.fail()` touches the counter on every non-locking failure; refunds never touch); (3) a durably locked row is never compared and answers `OTP_INVALID` with no Retry-After, counted in Redis like an unknown identifier: **the database never produces a 429**, so no account-existence oracle, even after a cache loss; (4) miss updates the row, success resets it; (5) a resend carries the count from the newest row inside the cooldown; (6) a cross-purpose hit **burns** the other code (conditional autocommit UPDATE) and answers `OTP_PURPOSE_MISMATCH`; misses are not charged to other purposes | B-01 closed: at most 5 usable guesses per code per cooldown; SD-62 parity kept. Residuals: a code typed into the wrong form is invalidated; a durably locked user with the right code sees "incorrect" after a cache loss; a guess racing a resend is counted in Redis only; the sliding window is stricter than the old fixed window | Implemented |
| TD-08 | AUD-28: `issue_reset_token` decides eligibility and OTP liveness under account → OTP → token locks in one transaction | Closes the live-token-after-reset, IntegrityError-500 and deadlock paths | Implemented |
| TD-09 | AUD-29: `write_password` refuses keeping the Admin-issued temporary password while `MUST_CHANGE_PASSWORD` (FR-RBAC-14i), for change and reset alike | Single password writer holds the invariant (FR-RBAC-14s) | Implemented |
| TD-10 | AUD-30: `services/actors.current_actor` re-reads the acting account under the locks; staff operations, approvals, settings updates and staff creation judge scope and audit on the re-read actor | A demoted or suspended actor's queued request must not complete with old authority | Implemented |
| TD-11 | AUD-32: forced reset takes the active-Admin advisory lock first | Removes a cross-Admin deadlock; serialises authority reductions for TD-10 | Implemented |
| TD-12 | AUD-17: a missing ID-document file answers 404; other storage errors stay 500 | Prerequisite for SD-92 deletion | Implemented |
| TD-13 | AUD-20: approval and rejection emails are checked for currency at send time under the account lock (state matches; no newer decision email) | A stale reason or a post-suspension approval email must not be sent | Implemented |
| TD-14 | AUD-21 tier A: per-field upper bounds on Admin-editable settings (minutes ≤ 525,600; hours ≤ 8,760; counts ≤ 100,000; OTP failures ≤ 20; ID document ≤ 50 MiB) | Prevents datetime overflow and 500s; keeps NFR-SEC-9 meaningful. Tighter business ranges (tier B) are an owner question (package §19) | Implemented |
| TD-15 | SD-96 implementation: `SECURE_PROXY_SSL_HEADER` is set only when `TF_TRUSTED_PROXY_COUNT >= 1` | Owner decision SD-96 | Implemented |
| TD-16 | SD-97 (a): the server refuses a self-issued temporary password; admin account rows carry a server-computed `is_self` (no internal id added to `/me`) | Owner decision SD-97; Agent B: a sequential id in `/me` would reveal account counts to participants | Implemented (portal hiding: Phase 3) |
| TD-17 | B-02: the redaction filter also redacts exception text, stack info and every PostgreSQL `DETAIL:` tail; an explicit `django` logger; `CELERY_WORKER_HIJACK_ROOT_LOGGER = False`; in development only, `CELERY_WORKER_REDIRECT_STDOUTS = False` so the console mailbox shows setup links | Tracebacks and constraint errors could carry personal data and hashes; the development change keeps the console email usable once worker logs are redacted (found by the runtime walk) | Implemented |
| TD-18 | OD-41 (a): activation (NMIMS OTP verification, external approval) ends the account's other sessions | Within NFR-SEC-2's minimum event list; no entitlement changes | Implemented |
| TD-19 | DR-4: the profile OTP-request unit is reserved before the account row lock; over the limit a request now answers 429 before the current-password check | No store call under a row lock; visible ordering change accepted and recorded | Implemented |
| TD-20 | M-1: the grants view adds `effective` per grant, from the single effective-permission selector | Ruling C-3 amendment M-1 | Implemented |
| TD-21 | Tests: one shared database-name guard for every raw test connection (E-2, 10 files plus a lint test); AUD-42 deterministic non-enumerability test; AUD-46 exact restore; AUD-47 deterministic AT-ACC-22 | Agent E and H: vacuous, flaky or unguarded tests | Implemented |
| TD-22 | Database `lock_timeout` / `statement_timeout` / idle-in-transaction timeouts and a deadlock retry helper: **deferred to slice 4.4** (with TB-66) | Agent H: a 10 s lock timeout would make the race suite flaky and turn waits behind the SMTP hold (SD-86) into 503s | Deferred (4.4) |
| TD-23 | Revised Phase 4 slice plan (Agent G; 29 slices) adopted as the technical sequencing; see `docs/IMPLEMENTATION_ROADMAP.md` | 4.2 depended on 4.3/4.6; 4.6 emailed before 4.7 templates; LIVE→SETTLED and the NFR-PRIV-3 purge had no slice; 4.6 and 4.8 too large | Implemented (roadmap) |
| TD-24 | Traceability holds for over-claims: NFR-SEC-5 and AT-SEC-01 held Partial until the Phase 7 deployment check; FR-API-9 and FR-API-28 evidence marked infrastructure scope (no money endpoint yet; the catalogue is not yet emitted by endpoints); FR-TEAM-9 held with FR-TEAM-3 (conditional gender field) | Agents A, E and H: statuses must not claim more than the tests prove | Implemented |
| TD-25 | Committee rulings and items classified technical are recorded as **technically decided (delegated authority)**: rulings C-3 (+M-1), C-4 (+M-3), C-5, C-6, C-7, C-8 (+M-2), C-10, C-11, C-12, C-12a, C-13 P-1/P-5/P-6/P-8/P-9/P-10, C-14, C-15, C-16 (+M-7), C-17, C-18, C-19, C-21, C-22, C-23 (+M-4), C-24, C-25; SD-81, SD-83 to SD-87 accepted; SD-89 (1)(2) accepted; N-8 (a minimal in-authority staff lookup, Phase 3 exit); N-9; SD-90 period fixed at 30 days (no setting); SD-91 queued emails cancelled before redaction; SD-93 guidance mechanism | Agent A's classification, challenged by Agent H. Owner-authority items (rulings C-1, C-2 with B-21, C-9, C-13 P-4; SD-82; OD-38 P-2, P-3 and the FR-TEAM-11 freeze; N-2) are in the package §19 | Recorded |
| TD-26 | N-9: the audit `participant` column holds only a participant subject; grant, revoke and expiry audits of staff holders record the holder id in metadata instead | Agent A (N-9); correctness of participant-scoped audit queries | Implemented |
| TD-27 | AUD-24 race-test redesign: the ten admin-set races that relied on self-suspension now use either a reachable two-Admin variant (the second operation is refused 403 after the AUD-30 re-read) or a guarded removal under the active-Admin lock (the service's guard without the actor checks). After AUD-24 and AUD-30 the last-active-Admin guard is a backstop: the only service path still able to trigger it is a self-issued setup link by the last active Admin | No assertion weakened; four success tests check the suspended state instead of the service's audit row, which the helper deliberately does not write. Follow-up (Low): a race test for the self setup-link path | Implemented |
| TD-28 | The Phase 3 implementation plan is approved by the team under SD-99; Phase 3 completion is recorded in `docs/phase-3/PHASE-3-COMPLETION-RECORD.md`; Phase 3 acceptance stays with the owner | Plan header still says "Draft" (kept for history) | Implemented |
| TD-29 | One shared grant-eligibility rule (`apps/access/eligibility.py`: role may hold the permission, ACTIVE, Volunteers only with security state NONE per OD-31) used by the grant service, the effective-permission selector and the N-8 lookup; a test proves the lookup returns exactly what the grant endpoint accepts | Agent H (B-1): the rule existed in three places and could drift | Implemented |
| TD-30 | Layout: the 1,024 px grid uses `15rem minmax(0, 1fr)` with `min-width: 0` on `main`; table cells (not headers) use `overflow-wrap: anywhere` | Found in the real-browser check: wide forms and tables widened the page by 19 px | Implemented |
| TD-31 | `scripts/test-isolated.sh serve` and `scripts/seed_demo_accounts.py` for real-browser checks: the seed refuses anything but the disposable server (environment and resolved Django settings), the demo password is per run and written only to the git-ignored run directory; Ctrl+C, TERM and HUP exit and clean up once | Agent H (S-1 to S-3) | Implemented |
| TD-32 | Slice 4.1 CP-0 plan (revised after CP-Z and review round 1: Agent C database review, Agent H adversarial review) approved by the team; owner items resolved by SD-103 O-1 and the FR-API-17 interpretation recorded for the owner; OD-14 campus data still to be supplied | `docs/phase-4/4.1-FESTIVAL-CONFIG-CP0-PLAN.md` | Approved (implementation next) |
| TD-33 | Slice 4.3 CP-0 plan approved by the team after review round 1 (scoped-grant security H-1 to H-3, write-skew and lock-order fixes, honest statuses) with the owner rulings SD-106; team calls: a published slug change still needs a reason (FR-API-19 confirmation); a Coordinator cannot revoke unscoped grants (follows SD-106 (5)); `config.event_state_changed` requires a reason (SD-106 (6)). Open: Team A confirms Markdown descriptions through the owner-shared contract before CP-2 | `docs/phase-4/4.3-EVENTS-CP0-PLAN.md` | Approved (implementation after 4.1) |
