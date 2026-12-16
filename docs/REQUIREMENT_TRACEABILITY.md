# Requirement Traceability Matrix

> **Generated file — do not edit by hand.** Produced by `scripts/srs_trace.py render` from `docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md` (sha256 `4647b82694aec0b9…`) and the hand-authored mapping `docs/traceability/map.toml`. Edit the mapping, then re-render. `scripts/srs_trace.py check` fails if this file is stale.

## How to read this matrix

| Column | Meaning |
|---|---|
| **Req ID** | The SRS identifier, exactly as defined. Every row is class **SRS-REQ** (normative SRS text). |
| **§ (line)** | SRS section and line number of the definition, for spot-checking. |
| **Summary** | First sentence of the requirement, abridged. The SRS text governs. |
| **Origin** | Appendix A decisions (`A-xx`, binding) and Appendix B builder's calls (`B-xx`, with status) that this requirement derives from. Explicit citations are parsed from Appendix A/B; the remainder are mapped by hand in `map.toml` `[origins]`. Overruled and superseded calls are excluded. |
| **Module** | The SRS §1.7 module that owns it (cross-cutting rows say so). |
| **DB entity** | The §16 entity that holds it. `PROPOSED: … (TB-xx)` marks an entity the SRS does **not** define — an engineering recommendation registered in `OPEN_DECISIONS.md`, pending approval. |
| **API** | The §15 endpoint(s). `PROPOSED: … (TB-xx)` marks an endpoint the SRS does not list. `None (…)` marks a deliberate absence the SRS requires. |
| **Permission / role** | §2.4 matrix cell(s) or §2.1.1 named permission; `System` = no human actor (job, consequence, webhook). |
| **Acceptance tests** | AT IDs whose §17 Req column cites this requirement (explicit citations only). `No SRS AT` = the SRS gives no acceptance test; Phase 6 must add one. |
| **Status** | Read from the test suite (`backend/tests`): a test named `test_AT_<AREA>_<NN>_…`, or an `@pytest.mark.srs(...)` marker, cites what it proves. **`Tested`** = complete evidence: every SRS acceptance test citing the requirement is fully tested, or, where the SRS gives none, a full-scope test cites it directly. **`Partial`** = some evidence only (infrastructure-scope tests, or not all of its ATs). **`Pending`** = no test yet. `Partial` is never reported as done. |
| **Held at Partial: NFR-SEC-5** | SD-96/R-1 implemented (header trusted only with TF_TRUSTED_PROXY_COUNT >= 1), but production terminates TLS at a proxy: rejection of plain HTTP reaching the app directly, and a proxy that overwrites X-Forwarded-Proto, depend on deployment topology; held until the Phase 7 deployment check. |
| **Held at Partial: FR-RBAC-3d** | Task 11 review, updated after slice 4.8a: grants carry an event scope (4.3) and a lab-session scope (4.8a, SQB-15), and no production route yet confers a denied matrix cell through a named permission (the named permissions gate result upload and review, which 4.8b and 4.8c build). |
| **Held at Partial: NFR-SEC-8** | 4.2a: the public content routes are now limited per address (CS-9, SD-112: fail-open behind a circuit breaker, the one exception to SD-40); 4.12a RD-15: QR scans and redemption starts are limited per participant and code misses per stall, failing closed; top-up and result upload are rate-limited when their endpoints arrive in Phase 4 |
| **Held at Partial: FR-TEAM-3** | AUD-08: its only acceptance test (AT-ACC-08) proves the SAP ID digit count. The campus must come 'from the Admin-maintained campus list', and no Admin campus management exists until Phase 4.1 (OD-14); the conditional gender field is untested. |
| **Held at Partial: FR-TEAM-9** | TD-24: the external signup tests prove the required fields, but the SRS makes the gender field conditional (required only for accommodation, SRS L1440), which is untested until Phase 4.13 (OD-15); held with FR-TEAM-3, which has the same clause. |
| **Held at Partial: FR-TEAM-18** | AUD-08: the SRS gives it no acceptance test. The only full-scope evidence (the AT-ACC-15 test in test_profile_reverification.py, which also cites FR-TEAM-18) proves the Unique User ID stays the same through an email change. 'Displayed on the participant's dashboard' (Team A) and 'safe to share with a team leader' are not yet proven. |
| **Held at Partial: FR-RBAC-6** | 4.3 plan H M-4: AT-RBAC-02 proves a Coordinator cannot view or modify foreign events on the event, schedule, staff and blocker routes; the registrations view (4.6a), check-in (4.6e), results (4.6f) and exports (4.14, FR-ANL-23) must each re-prove it before it is Tested. |
| **Held at Partial: NFR-PRIV-3** | 4.15a (RT-13): retention jobs SD-90/SD-92 built in 4.15a; export, purge and the Admin-configurable period are 4.15b (SD-94). |
| **Held at Partial: FR-CNT-13** | 4.7a ET-19, 4.11a TU-17, 4.6d1, 4.6f, 4.6d2, 4.6b2, 4.6c2: templates and registry cover OTP, password changed, staff credentials, external decision, accommodation, top-up, announcements, Admin cancel, winner, roster-lock void, registration confirmed (with QR), payment confirmed, and the three team emails; the remaining rows arrive with their slices. Released when every row of FR_CNT_13_TRIGGERS names a registered template. |
| **Held at Partial: FR-API-10** | 4.2a CS-22 (TD-24), reworded by 4.2b EF-16: every public route built so far, the event feed and the schedule included, is cacheable with strong ETags and 304s; announcements joined it in 4.7b1, and 'survive a traffic spike' needs load evidence (AT-SYS-04, Phase 6). |
| **Held at Partial: FR-LDG-8** | 4.4a LG-23 (TD-24): the engine proves its own postings are atomic with their audit row (AT-PAY-09 at the engine); 4.12a re-proves 'one transaction' for redemption (hold, reserve, settle and expiry); the other consumer slices (4.9 to 4.11) must each re-prove it (4.6b1a proves it for the registration confirmation: AT-PAY-09 with a real event), so the requirement is not yet fully evidenced. |
| **Held at Partial: FR-TOP-19b** | 4.4a review M-7: unset means spendable and the configuration shows null (proven at the API), but the 'clear warning' clause is the Admin portal's, proven by Vitest, which srs_trace does not read. |
| **Held at Partial: FR-RBAC-4** | 4.4b plan section 1 (TD-24), updated by 4.11a2: every 4.4b Coin Manager action is audited with the five facts, 4.12a audits every stock adjustment, and 4.11a2 proves the top-up exception view and top-up reversal actions; the Challenges pool actions (4.9) are still to come. |
| **Held at Partial: FR-RBAC-5** | 4.4b review M-3, updated by 4.11a2: both halves are proven for manual credit, debit, adjustment, regular reversal and top-up reversal paths (`TOPUP_REVERSAL` via `4.11a2`), and an AST guard plus the ledger_verify converse check confine correction postings to the approval workflow; remains held until any remaining module reversal paths complete. |
| **Held at Partial: FR-PAY-7** | 4.5 plan PY-21 (TD-24): the webhook is idempotent at the payments core (one receipt per event, one transition, one callback; AT-PAY-04 at infrastructure scope), but 'no duplicate coins, confirmations or registrations' are consumer effects: 4.11a re-proved the coins for the TOPUP flow (AT-TOP-04, race R1) and 4.6b1a re-proves them for registration orders (one PAID, one reward per registration). |
| **Held at Partial: FR-PAY-11** | 4.5 plan PY-21 (TD-24): the expiry job moves PENDING and INITIATED payments to EXPIRED (AT-PAY-05 at infrastructure scope), but 'any entity awaiting it remains unconfirmed' is each payable's own callback, proven per slice by the payable contract suite: re-proved for TOPUP by 4.11a (C-1 to C-7, race R2) and for registration orders by 4.6b1a; still to come for accommodation (4.13). |
| **Held at Partial: FR-TOP-5** | 4.11a adoption M-5 (OD-01): ACTIVE is required to start a top-up and the TOPUP flow runs end to end with the signed fake gateway, but the live-gateway clause is FR-PAY-4's, which stays Partial until a real gateway is chosen. |
| **Held at Partial: FR-TOP-22** | 4.11a plan section 1 (TD-24): the API terms (four statements, the expiry date) and the confirmation email are proven; 'the top-up screen must state' is Team A's screen (Phase 5). |
| **Held at Partial: FR-LDG-17** | 4.4b review M-3, updated by 4.11a2: a Coin Manager's reversal is held for an Admin and a direct reversal is refused (AT-PAY-16), now proven for 4.4b paths and top-up reversals (4.11a2; AT-TOP-08); remains held while remaining module reversal paths complete. |
| **Held at Partial: FR-REG-4** | 4.6a1 plan section 1 (TD-24): AT-REG-02 passes (one registration, reservation and line item per event) and 4.6b1a adds the Base Coin award and the QR, but the per-record team association comes with 4.6c. |
| **Held at Partial: FR-REG-6b** | 4.6b plan section 1 (TD-24): AT-REG-03b and AT-REG-21 pass for solo registrations, but step 4's 'PENDING_TEAM_CONFIRMATION where invitations remain' needs teams (slice 4.6c). |
| **Held at Partial: FR-REG-29** | 4.6e plan section 1 (TD-24): the card (name, Unique User ID, event, registration, the scanned participant's own flag and state) is proven for solo registrations; the team name and members come with 4.6c1, which registers `attendance.card.team_provider`. |
| **Held at Partial: FR-REG-31** | 4.6e plan section 1 (TD-24): the per-event counts are proven; the section 14.2 funnel that reads them is 4.14a. |
| **Held at Partial: FR-API-31a** | 4.6e plan section 1 (TD-24): check-in is proven; lab check-in, attempt start and redemption are 4.8 and 4.12. |
| **Held at Partial: FR-API-31b** | 4.6e plan section 1 (TD-24): the check-in degraded mode (key lookup and key check-in) is proven; the lab, attempt and redemption degraded modes are 4.8 and 4.12. |
| **Held at Partial: FR-LDG-9** | 4.12a plan section 1 (TD-24): AT-PAY-10 passes for two redemptions against one balance (route and race R2); 'a redemption concurrent with a prediction stake' needs slice 4.10's stake route. |
| **Held at Partial: NFR-PRIV-1** | 4.12a plan section 1 (TD-24): AT-RBAC-13 is its only acceptance test and passes for the redemption routes; every later slice that returns personal data must re-prove it. |
| **Held at Partial: FR-PRD-1** | 4.10 plan section 1 (TD-24): the Event Coin and Gamification SRS v1.1 was never supplied, so 'carried forward unchanged in substance' cannot be checked. |
| **Held at Partial: FR-PRD-2** | 4.10 review M-7: the market fields are built, but 'eligibility rules' is the FR-PRD-14 restriction only, and its registration checker is slices 4.6a and 4.6b's. |
| **Held at Partial: FR-PRD-5** | 4.10 adoption (SD-120 C3): markets close at their time and `close_open_markets(event)` closes the rest, but the call belongs inside the event's move to RESULTS_PENDING, which slice 4.6f builds. |
| **Held at Partial: FR-PRD-14** | 4.10 plan PR-10: the per-market restriction (default on, B-18 (a)) is enforced through a hook, and the registration checker that fills it is slices 4.6a and 4.6b's. |
| **Held at Partial: FR-ANL-1** | 4.14a1 plan A.1: the Admin dashboard; the scoped subsets of the other roles are the owner's (C-1). |
| **Held at Partial: FR-ANL-2** | 4.14a1 plan A.1: nine groups are built; Teams, Attendance, SideQuest and Challenges are 4.14a2's, after 4.6c, 4.6e, 4.8c and 4.9. |
| **Held at Partial: FR-ANL-5** | 4.14a1 plan A.1: the Registered stage is real; Paid, Confirmed and Checked in are produced by 4.6b1 and 4.6e (AT-ANL-01 re-runs in 4.14a2 on real transitions). |
| **Held at Partial: FR-ANL-6** | 4.14a1 plan A.1: drop-off arithmetic is proven on seeded states; real transitions in 4.14a2. |
| **Held at Partial: FR-ANL-12** | 4.14a1 plan A.1: the rounding-surplus line needs 4.6b1's team Base Coins (4.14a2). |
| **Held at Partial: FR-SEC-2** | 4.14a1 plan A.1: indicators 2, 3 and 4 are built; the terminal, lookup-key and Proctor indicators are 4.14a2's (4.8c). |
| **Held at Partial: FR-PRD-21** | 4.10 review M-7: 'open markets they are eligible for' needs the registration checker of slices 4.6a and 4.6b; until it exists every participant is eligible. |
| **Held at Partial: FR-LDG-19** | 4.10 review M-7: prediction holds never expire (AT-PRD-16) and redemption holds expire (AT-PAY-18), but 'returning the stock to inventory' is FR-RDM-14, slice 4.12. |
| **Held at Partial: FR-ACM-12** | 4.13a plan section 1: the API returns the computed charge and the verbatim notices before payment; the form that shows them is the participant website's (Team A). |
| **Held at Partial: FR-ACM-12c** | 4.13a plan section 1: the config route carries the 'not pro-rated' statement verbatim; the form that states it is the participant website's (Team A). |
| **Held at Partial: FR-ANL-16a** | 4.14b1 plan B.1: the six order checks are built and proven; rows 2 and 5 can only arise through 4.6b1's PAID path (AT-PAY-24, AT-REG-22, 4.14b2). |
| **Held at Partial: FR-ANL-17** | 4.14b1 plan B.1: the Admin apply route is proven on the ACCOMMODATION flow; the REGISTRATION effect needs 4.6b1's payable (AT-PAY-26). |
| **Held at Partial: FR-ANL-20** | 4.14b1 plan B.1: the close-out engine, the marker and every check whose source exists are built; the SETTLED, flag, vendor-reconciliation and expiry checks are 4.14b2 and answer NOT_BUILT, which blocks. |
| **Held at Partial: FR-ANL-21** | 4.14b1 plan B.1: registrations, participants, payments, the ledger and predictions are exported; attendance (4.6e), SideQuest attempts (4.8) and challenge assignments (4.9) are later. |
| **Held at Partial: FR-ANL-23** | 4.14b1 plan C-2 (and 4.6e TD-24): the Event Coordinator scoped export (including attendance via `attendance.selectors`) is the owner's question; every 4.14 export is Admin only. |
| **Held at Partial (acceptance test): AT-ANL-01** | 4.14a1 plan A.1: stages and drop-off proven on seeded states; real transitions in 4.14a2. |
| **Held at Partial (acceptance test): AT-ANL-03** | 4.14a1 plan A.1: balances proven; the rounding surplus of team splitting is 4.14a2's. |
| **Held at Partial (acceptance test): AT-PRD-17** | 4.14a1 plan A.1: the active-holds half; the close-out half is 4.14b. |
| **Held at Partial (acceptance test): AT-SEC-01** | SD-96/R-1 implemented (header trusted only with TF_TRUSTED_PROXY_COUNT >= 1), but production terminates TLS at a proxy: rejection of plain HTTP reaching the app directly, and a proxy that overwrites X-Forwarded-Proto, depend on deployment topology; held until the Phase 7 deployment check. |
| **Held at Partial (acceptance test): AT-RBAC-20** | AUD-08, updated after slice 4.3: the SRS result is 'every permission held, with scope and expiry'; the grants view shows event scopes since 4.3, and the lab-session scope arrives in 4.8. |
| **Held at Partial (acceptance test): AT-TOP-11b** | 4.4a review M-7: the null expiry and the spendable result are proven at the API; the portal warning the AT also expects is proven by Vitest, which srs_trace does not read. |
| **Held at Partial (acceptance test): AT-RDM-15** | 4.12a plan section 1: the stock flags are proven per pool at the API; the portal banner the AT also expects is proven by Vitest, which srs_trace does not read. |
| **Held at Partial (acceptance test): AT-RDM-16** | 4.12a plan section 1: lookup returns name, item and reference and writes nothing, and confirm needs the reference; 'the preview comes before Confirm' is the portal's, proven by Vitest. |
| **Held at Partial (acceptance test): AT-RDM-20** | 4.12a plan section 1: no route takes a client time or a batch; 'Not confirmed' with nothing kept for later is the portal's, proven by Vitest, which srs_trace does not read. |
| **Held at Partial (acceptance test): AT-ACM-06** | 4.13a plan section 1: the total is computed by the server and returned before payment; 'shown' is the participant website's screen (Team A). |
| **Held at Partial (acceptance test): AT-ANL-09** | 4.14b1 plan B.1: the close-out engine is proven with stood-in checks; the full report needs 4.14b2. |
| **Held at Partial (acceptance test): AT-ANL-07** | 4.14b1 plan C-2: the Event Coordinator's scoped export is the owner's question (FR-ANL-23). |
| **Held at Partial (acceptance test): AT-TOP-12** | 4.11a plan section 1: the terms payload and the confirmation email carry the four statements; the top-up screen the AT also inspects is Team A's (Phase 5). |

**Coverage at generation time:** 652 requirements; 393 cited by at least one SRS acceptance test; 259 with `No SRS AT`; 409 `Tested`; 152 `Partial`; 91 `Pending`; 71 resting only on unconfirmed builder's calls (§5).

## Contents

1. Requirements by section
2. Acceptance-test index
3. Normative non-ID content (permission matrix, settings, endpoints, error codes, entities, checklist)
4. Appendix A / B register with linked requirements
5. Requirements resting only on unconfirmed builder's calls

## 1. Requirements by section


### §1 System Overview and Architecture

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-SYS-1 | 1.2 (L80) | The system must expose all participant-facing functionality as a JSON API consumed by Team A's frontend. | A-02 | Platform (cross-cutting) | — | All participant-facing endpoints (§15.3–§15.4) | — | No SRS AT | Pending |
| FR-SYS-2 | 1.2 (L82) | The system must provide its own administrative user interface (the Admin Portal) for Admin, Coin Manager, SideQuest Manager, Event Coordinator, Volunteer and Vendor… | A-02 | Platform (cross-cutting) | — | All participant-facing endpoints (§15.3–§15.4) | — | No SRS AT | Pending |
| FR-SYS-3 | 1.3 (L96) | The system must be implemented as a single application with a single primary database. | A-01 | Platform (cross-cutting) | All entities (single primary database) | — | — | No SRS AT | Partial |
| FR-SYS-12 | 1.4 (L104) | No requirement in this document must depend on a particular language, framework, database product, ORM or hosting platform. | — | Platform (cross-cutting) | — | — | — | No SRS AT | Pending |
| FR-SYS-13 | 1.4 (L106) | (Superseded — see Appendix A.) The technology stack has since been accepted (Django 5.2 LTS, Python 3.12/3.13, managed PostgreSQL 17 or 18, Celery + Redis). | A-78 | Platform (cross-cutting) | — | — | — | No SRS AT | Pending |
| NFR-SYS-1 | 1.4 (L116) | Whatever stack is chosen must provide: multi-statement ACID transactions with row-level locking; a stable public HTTPS endpoint for webhook delivery; and… | A-78 | Platform (cross-cutting) | — | — | — | No SRS AT | Partial |
| FR-SYS-4 | 1.5 (L122) | Admin must be able to configure: festival start date, festival end date, the resulting number of days, a display label per day, and a `provisional` flag indicating that… | A-04 | Configuration | PROPOSED: PlatformSettings, FestivalDay (TB-02, TB-03) | GET /api/fest; PATCH /api/admin/config | Admin (§2.4 Configure festival calendar) | No SRS AT | Tested |
| FR-SYS-5 | 1.5 (L124) | The number of festival days is derived from the configured start and end dates and must be variable. | A-04 | Configuration | PROPOSED: PlatformSettings, FestivalDay (TB-02, TB-03) | GET /api/fest; PATCH /api/admin/config | Admin (§2.4 Configure festival calendar) | AT-CFG-02 | Tested |
| FR-SYS-6 | 1.5 (L128) | Until a start date is set, the system must report dates as unannounced rather than substituting a placeholder date. | A-04 | Configuration | PROPOSED: PlatformSettings, FestivalDay (TB-02, TB-03) | GET /api/fest; PATCH /api/admin/config | Admin (§2.4 Configure festival calendar) | AT-CFG-03 | Tested |
| NFR-SYS-2 | 1.8.1 (L220) | The system must support: | A-65 | Platform (cross-cutting) | — | Public content endpoints (§15.3); registration and payment endpoints; staff endpoints (§15.4a) | — | AT-SYS-02 | Pending |
| NFR-SYS-2a | 1.8.1 (L233) | Traffic must be expected to spike at each of these points, and each must remain responsive under the figures above: | A-65 | Platform (cross-cutting) | — | Public content endpoints (§15.3); registration and payment endpoints; staff endpoints (§15.4a) | — | AT-SYS-03 | Pending |
| NFR-SYS-3 | 1.8.1 (L243) | At this scale, §14's reports may be computed synchronously. | — | Platform (cross-cutting) | — | Public content endpoints (§15.3); registration and payment endpoints; staff endpoints (§15.4a) | — | AT-SYS-06 | Pending |
| NFR-SYS-4 | 1.8.1 (L245) | Each spike above must be isolatable from the others. | B-42 (unconfirmed) | Platform (cross-cutting) | — | Public content endpoints (§15.3); registration and payment endpoints; staff endpoints (§15.4a) | — | AT-SYS-03, AT-SYS-04, AT-SYS-05 | Pending |
| FR-SYS-9 | 1.8.2 (L253) | The system must not implement offline queueing. | A-66; B-34 (confirmed) | Platform (cross-cutting) | — | Staff endpoints (§15.4a) | Staff | AT-RDM-20, AT-SYS-01 | Partial |
| FR-SYS-10 | 1.8.2 (L255) | Every staff action taken on the day must have a documented manual fallback for use when connectivity or a device fails: | A-66; B-34 (confirmed) | Platform (cross-cutting) | AttendanceRecord (§16.1 diagram only; fields PROPOSED TB-08), Attempt; PROPOSED: Attempt.entry_mode (TB-62) | POST /api/staff/checkin/manual; POST /api/staff/sidequest/attempts | Staff | AT-RDM-20 | Partial |
| FR-SYS-11 | 1.8.2 (L264) | A retrospectively entered attempt must be marked as such, must require review before any reward (§7.8), and must be visible as a distinct category in reporting, so that… | B-34 (confirmed) | SideQuest | Attempt; PROPOSED: Attempt.entry_mode field (TB-62) | POST /api/staff/sidequest/attempts; GET /api/admin/reports/* | SQ Mgr (enters); reviewer approves | AT-SQ-46 | Tested |

### §2 Roles and Role-Based Access Control

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-RBAC-1 | 2.1 (L290) | Every account must hold exactly one role. | A-05 | Access Control | Account (role) | PROPOSED: staff account endpoints (TB-32) | Admin (§2.4 Create staff accounts) | No SRS AT | Tested |
| FR-RBAC-2 | 2.1 (L292) | Staff accounts (Admin, Coin Manager, SideQuest Manager, Event Coordinator, Volunteer, Vendor) must be created by Admin. | — | Access Control | Account (role) | PROPOSED: staff account endpoints (TB-32) | Admin (§2.4 Create staff accounts) | No SRS AT | Tested |
| FR-RBAC-3 | 2.1 (L294) | Every authorisation decision must be enforced server-side. | — | Access Control | — | All endpoints | Enforced server-side on every request | AT-RBAC-01 | Tested |
| FR-RBAC-3a | 2.1.1 (L298) | Permissions must be a general catalogue, not a single Proctor flag. | B-21 (unconfirmed) | Access Control | PermissionGrant | POST /api/admin/permissions/grant · /revoke; PROPOSED: GET /api/admin/accounts/:id/grants (TB-42) | Admin; SQ Mgr and Event Coord for PROCTOR (§2.4 Grant / revoke Proctor permission) | No SRS AT | Tested |
| FR-RBAC-3b | 2.1.1 (L307) | `SIDEQUEST_MANAGE` and `SIDEQUEST_REVIEW` must be separately grantable. | A-08; B-21 (unconfirmed) | Access Control | PermissionGrant | POST /api/admin/permissions/grant · /revoke; PROPOSED: GET /api/admin/accounts/:id/grants (TB-42) | Admin; SQ Mgr and Event Coord for PROCTOR (§2.4 Grant / revoke Proctor permission) | AT-RBAC-18, AT-RBAC-19 | Tested |
| FR-RBAC-3c | 2.1.1 (L311) | Every permission grant must support an optional scope (event, or lab session) and an optional expiry, as `PermissionGrant` already models (§16.2). | B-21 (unconfirmed) | Access Control | PermissionGrant | POST /api/admin/permissions/grant · /revoke; PROPOSED: GET /api/admin/accounts/:id/grants (TB-42) | Admin; SQ Mgr and Event Coord for PROCTOR (§2.4 Grant / revoke Proctor permission) | No SRS AT | Tested |
| FR-RBAC-3d | 2.1.1 (L313) | The permission matrix in §2.4 expresses role-level capability. | B-21 (unconfirmed) | Access Control | PermissionGrant | POST /api/admin/permissions/grant · /revoke; PROPOSED: GET /api/admin/accounts/:id/grants (TB-42) | Admin; SQ Mgr and Event Coord for PROCTOR (§2.4 Grant / revoke Proctor permission) | AT-RBAC-20 | Partial |
| FR-RBAC-4 | 2.2.2 (L366) | Every Coin Manager action must be audited with actor identity, target participant, amount, reason and timestamp. | — | Coin Ledger | AuditLog, LedgerEntry | POST /api/admin/coins/adjust; POST /api/admin/coins/adjustments/:id/approve | Coin Mgr (A above threshold), Admin (§2.4 Manual credit / Large adjustment / Reverse) | No SRS AT | Partial |
| FR-RBAC-5 | 2.2.2 (L368) | Manual adjustments above an Admin-configurable threshold, and all reversals of settled transactions, must require explicit Admin approval before taking effect. | — | Coin Ledger | LedgerEntry; PROPOSED: AdjustmentRequest, ReversalRequest (TB-15) | POST /api/admin/coins/adjust; POST /api/admin/coins/adjustments/:id/approve | Coin Mgr (A above threshold), Admin (§2.4 Manual credit / Large adjustment / Reverse) | No SRS AT | Partial |
| FR-RBAC-6 | 2.2.4 (L418) | Admin must be able to scope an Event Coordinator to a specific set of events. | — | Access Control | RegisterableEvent (assigned Event Coordinators); PROPOSED: EventStaffAssignment (TB-07) | Event-scoped staff endpoints (§15.4a) | Admin assigns scope; Event Coord within scope (S) | AT-RBAC-02 | Partial |
| FR-RBAC-7 | 2.2.6 (L445) | Vendor accounts must be created by Admin only. | — | Redemption | Account (role VENDOR), Vendor | PROPOSED: staff account endpoints (TB-32); None (no vendor self-signup) | Admin only | AT-RBAC-16 | Tested |
| FR-RBAC-8 | 2.3 (L457) | The Proctor permission must be grantable to an existing SideQuest Manager, Event Coordinator or approved Volunteer account, and revocable at any time. | A-06 | Access Control | PermissionGrant (PROCTOR) | POST /api/admin/permissions/grant · /revoke | Admin; SQ Mgr; Event Coord (to Volunteers) | No SRS AT | Tested |
| FR-RBAC-9 | 2.3 (L459) | A Proctor grant may carry an expiry, after which it lapses automatically without an explicit revocation. | A-06 | Access Control | PermissionGrant (PROCTOR) | POST /api/admin/permissions/grant · /revoke | Admin; SQ Mgr; Event Coord (to Volunteers) | AT-RBAC-11 | Tested |
| FR-RBAC-10 | 2.3 (L485) | Every Proctor action must be recorded immutably with proctor identity, terminal ID, session ID, event ID, participant ID, timestamp, action and reason. | — | Access Control | AuditLog | Proctor endpoints (§15.4a) | PROCTOR | AT-SQ-29 | Tested |
| FR-RBAC-11 | 2.3 (L487) | Proctor actions must be strictly additive. | — | Access Control | ProctorFlag (append-only), AuditLog | POST /api/staff/sidequest/attempts/:id/flag | PROCTOR (additive only) | AT-RBAC-07, AT-RBAC-08, AT-RBAC-09 | Tested |
| FR-RBAC-12 | 2.3 (L491) | A clean automated or external-software result must not override a valid physical Proctor flag. | — | SideQuest | Attempt, ProctorFlag | POST /api/staff/sidequest/attempts/:id/review | SQ Mgr; Event Coord with SIDEQUEST_REVIEW | AT-SQ-25 | Tested |
| FR-RBAC-13 | 2.4 (L556) | The bottom two rows are absolute. | — | Access Control | LedgerEntry, AuditLog (database privileges) | None (no update/delete path) | No role, including Admin | AT-RBAC-14 | Tested |
| FR-RBAC-14 | 2.5 (L560) | Staff and participants authenticate with credentials issued to their account. | — | Identity & Accounts | Account | POST /api/auth/login | Public (unauthenticated) | No SRS AT | Tested |
| FR-RBAC-14a | 2.5.1 (L568) | Admin must be able to create a staff account without setting or seeing a password. | A-22c | Identity & Accounts | Account (security_state), CredentialSetupToken | PROPOSED: POST /api/admin/accounts (TB-32); POST /api/admin/accounts/:id/credential-setup; POST /api/auth/password/setup | Admin | AT-ACC-36 | Tested |
| FR-RBAC-14b | 2.5.1 (L570) | The setup link must be single-use, must expire within an Admin-configurable window (recommended 24 hours), must be stored hashed, and must be consumed in the same… | A-22c | Identity & Accounts | Account (security_state), CredentialSetupToken | POST /api/admin/accounts/:id/credential-setup; POST /api/auth/password/setup | Admin | AT-ACC-38, AT-ACC-39, AT-ACC-40 | Tested |
| FR-RBAC-14c | 2.5.1 (L572) | Admin must be able to reissue a setup link, which must invalidate any previous one for that account. | A-22c | Identity & Accounts | Account (security_state), CredentialSetupToken | POST /api/admin/accounts/:id/credential-setup; POST /api/auth/password/setup | Admin | AT-ACC-41 | Tested |
| FR-RBAC-14d | 2.5.1 (L574) | Until the link is used, the account must hold the security state `PENDING_PASSWORD_SETUP` (§2.5.2) and must be unable to authenticate. | A-22c | Identity & Accounts | Account (security_state), CredentialSetupToken | POST /api/admin/accounts/:id/credential-setup; POST /api/auth/password/setup | Admin | AT-ACC-36, AT-ACC-37 | Tested |
| FR-RBAC-14e | 2.5.1 (L582) | A temporary password must be generated by the system using a cryptographically secure random source. | A-22c | Identity & Accounts | Account (security_state), CredentialSetupToken | POST /api/admin/accounts/:id/credential-setup; POST /api/auth/password/setup | Admin | AT-ACC-42 | Tested |
| FR-RBAC-14f | 2.5.1 (L584) | Every temporary password must be unique to that issuance. | A-22c | Identity & Accounts | Account (security_state), CredentialSetupToken | POST /api/admin/accounts/:id/credential-setup; POST /api/auth/password/setup | Admin | AT-ACC-43 | Tested |
| FR-RBAC-14g | 2.5.1 (L586) | A temporary password must carry an expiry. | A-22c | Identity & Accounts | Account (security_state), CredentialSetupToken | POST /api/admin/accounts/:id/credential-setup; POST /api/auth/password/setup | Admin | AT-ACC-45 | Tested |
| FR-RBAC-14h | 2.5.1 (L588) | The temporary password must be displayed to Admin once, at the moment of creation, and must not be retrievable afterwards. | A-22c | Identity & Accounts | Account (security_state), CredentialSetupToken | POST /api/admin/accounts/:id/credential-setup; POST /api/auth/password/setup | Admin | AT-ACC-44 | Tested |
| FR-RBAC-14i | 2.5.1 (L590) | An account issued a temporary password must hold the security state `MUST_CHANGE_PASSWORD` (§2.5.2) until the staff member has changed it. | A-22c | Identity & Accounts | Account (security_state), CredentialSetupToken | POST /api/admin/accounts/:id/credential-setup; POST /api/auth/password/setup | Admin | No SRS AT | Tested |
| FR-RBAC-14j | 2.5.1 (L594) | A staff member must be required to set or change their password before any other action is possible (§2.5.2). | A-22c; B-61 (unconfirmed) | Identity & Accounts | Account (security_state), CredentialSetupToken | POST /api/auth/password/setup; POST /api/auth/password/change | Staff (self) | No SRS AT | Tested |
| FR-RBAC-14k | 2.5.1 (L596) | Staff must be able to use the participant password-reset flow (§6.2.3), since every staff account has an email address. | — | Identity & Accounts | EmailOtp, PasswordResetToken | POST /api/auth/password/reset/request · /verify · /complete | Staff (self) | AT-ACC-55 | Tested |
| FR-RBAC-14l | 2.5.1 (L598) | Admin must be able to force a password reset on any staff account — for a suspected compromise, a shared credential, or a departing volunteer. | — | Identity & Accounts | Account (security_state); PROPOSED: AccountSession (TB-10) | POST /api/admin/accounts/:id/force-password-reset | Admin | AT-ACC-52 | Tested |
| FR-RBAC-14m | 2.5.1 (L600) | Account creation, setup-link issue and consumption, temporary-password issue, the forced change, every later password change, and every Admin-forced reset must be… | — | Identity & Accounts | AuditLog | — | System | AT-ACC-44 | Tested |
| FR-RBAC-14n | 2.5.2 (L606) | Every account must carry a security state: | A-22d | Access Control | Account (security_state); PROPOSED: AccountSession (TB-10) | All authenticated endpoints; allowlist: GET /api/auth/me, POST /api/auth/password/change, POST /api/auth/password/reset/*, POST /api/auth/logout | Single server-side enforcement layer (deny-by-default) | No SRS AT | Tested |
| FR-RBAC-14o | 2.5.2 (L615) | Enforcement must be deny-by-default and applied in one place — a single middleware or globally-applied permission class that every authenticated endpoint passes through. | A-22d; B-68 (unconfirmed) | Access Control | Account (security_state); PROPOSED: AccountSession (TB-10) | All authenticated endpoints; allowlist: GET /api/auth/me, POST /api/auth/password/change, POST /api/auth/password/reset/*, POST /api/auth/logout | Single server-side enforcement layer (deny-by-default) | AT-ACC-46, AT-ACC-47 | Tested |
| FR-RBAC-14p | 2.5.2 (L621) | Only this narrow allowlist must remain reachable in a restricted state: | A-22d; B-68 (unconfirmed) | Access Control | Account (security_state); PROPOSED: AccountSession (TB-10) | All authenticated endpoints; allowlist: GET /api/auth/me, POST /api/auth/password/change, POST /api/auth/password/reset/*, POST /api/auth/logout | Single server-side enforcement layer (deny-by-default) | AT-ACC-48 | Tested |
| FR-RBAC-14q | 2.5.2 (L630) | Enforcement must not depend on each endpoint opting in. | A-22d; B-68 (unconfirmed) | Access Control | Account (security_state); PROPOSED: AccountSession (TB-10) | All authenticated endpoints; allowlist: GET /api/auth/me, POST /api/auth/password/change, POST /api/auth/password/reset/*, POST /api/auth/logout | Single server-side enforcement layer (deny-by-default) | AT-ACC-49 | Tested |
| FR-RBAC-14r | 2.5.2 (L634) | Redirecting the frontend to a password-change screen must not be treated as enforcement. | A-22d | Access Control | Account (security_state); PROPOSED: AccountSession (TB-10) | All authenticated endpoints; allowlist: GET /api/auth/me, POST /api/auth/password/change, POST /api/auth/password/reset/*, POST /api/auth/logout | Single server-side enforcement layer (deny-by-default) | AT-ACC-46, AT-ACC-50 | Tested |
| FR-RBAC-14s | 2.5.2 (L636) | Clearing a security state must happen only as a consequence of the password actually changing, in the same transaction as the new password hash. | A-22d | Access Control | Account (security_state); PROPOSED: AccountSession (TB-10) | All authenticated endpoints; allowlist: GET /api/auth/me, POST /api/auth/password/change, POST /api/auth/password/reset/*, POST /api/auth/logout | Single server-side enforcement layer (deny-by-default) | AT-ACC-51 | Tested |
| FR-RBAC-14t | 2.5.2 (L638) | On a security state being set or cleared, the account's existing sessions must be invalidated server-side (NFR-SEC-2), so a session established before the state changed… | A-22d | Access Control | Account (security_state); PROPOSED: AccountSession (TB-10) | All authenticated endpoints; allowlist: GET /api/auth/me, POST /api/auth/password/change, POST /api/auth/password/reset/*, POST /api/auth/logout | Single server-side enforcement layer (deny-by-default) | AT-ACC-52 | Tested |
| NFR-SEC-1 | 2.5.2 (L640) | Passwords must be stored using a purpose-built password hashing function with a per-user salt and a deliberate work factor (bcrypt, scrypt or Argon2). | B-17 (unconfirmed) | Identity & Accounts | Account (password_hash, password_salt) | — | — | AT-ACC-14 | Tested |
| NFR-SEC-2 | 2.5.2 (L644) | Sessions must carry the account's role and active permissions, must expire after an Admin-configurable period of inactivity, and must be invalidated server-side on… | — | Access Control | PROPOSED: AccountSession (TB-10) | POST /api/auth/logout; all authenticated endpoints | System | No SRS AT | Tested |
| NFR-SEC-2a | 2.5.2 (L646) | Session invalidation must be destructive on the server — the session record is deleted or marked unusable, so a subsequent request bearing that session identifier is… | A-22e | Access Control | PROPOSED: AccountSession (TB-10) | All authenticated endpoints | System | AT-ACC-54 | Tested |
| NFR-SEC-3 | 2.5.2 (L648) | Staff sessions used on shared festival devices must support explicit sign-out and must have a shorter default inactivity timeout than participant sessions. | — | Access Control | PROPOSED: AccountSession (TB-10); PROPOSED: PlatformSettings (TB-02) | POST /api/auth/logout | Staff | No SRS AT | Tested |
| FR-RBAC-15 | 2.5.2 (L650) | Failed authentication attempts must be rate-limited per account and per source address, and must be audited. | — | Identity & Accounts | AuditLog | POST /api/auth/login | Public | AT-RBAC-17 | Tested |
| FR-RBAC-16 | 2.5.2 (L652) | A role change, permission grant or permission revocation must take effect on the target account's next request. | — | Access Control | Account, PermissionGrant | All authenticated endpoints | System | AT-RBAC-10 | Partial |

### §3 Shared Payment, Ledger, Audit and Security Rules

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-PAY-1 | 3.1 (L663) | Coins must not be usable to pay any event registration fee, accommodation charge, or any other real-money obligation. | A-10 | Payments | Payment | POST /api/payments/initiate | Participant (own) | AT-PAY-01 | Partial |
| FR-PAY-2 | 3.1 (L665) | Real money flows must be accounted for in three isolated categories, each with its own payment records, gateway transaction identifiers, reconciliation report and policy: | A-10; B-06 (unconfirmed) | Payments | Payment | POST /api/payments/initiate | Participant (own) | No SRS AT | Partial |
| FR-PAY-3 | 3.1 (L673) | A single payment must belong to exactly one flow. | A-10 | Payments | Payment | POST /api/payments/initiate | Participant (own) | AT-PAY-06 | Partial |
| FR-PAY-3a | 3.1.1 (L677) | A participant selecting several paid events in one submission must pay once, through a single combined checkout. | A-58 | Payments | RegistrationOrder, OrderLineItem, Payment | POST /api/registrations; POST /api/payments/initiate | Participant (own) | AT-PAY-21 | Tested |
| FR-PAY-3b | 3.1.1 (L687) | The system must model this as a `RegistrationOrder` holding one payment and one line item per selected event. | A-58 | Payments | RegistrationOrder, OrderLineItem, Payment | POST /api/registrations; POST /api/payments/initiate | Participant (own) | AT-PAY-21 | Tested |
| FR-PAY-3c | 3.1.1 (L696) | The order must record: order ID, participant (payer) ID, line items, total amount, gateway order ID, gateway payment ID, payment state and full state history. | A-58 | Payments | RegistrationOrder, OrderLineItem, Payment | POST /api/registrations; POST /api/payments/initiate | Participant (own) | No SRS AT | Partial |
| FR-PAY-3d | 3.1.1 (L698) | Each line item must record: event ID, the child registration ID, the event fee at the time of checkout, and whether participation is solo or team (with the team… | A-58 | Payments | RegistrationOrder, OrderLineItem, Payment | POST /api/registrations; POST /api/payments/initiate | Participant (own) | No SRS AT | Partial |
| FR-PAY-3e | 3.1.1 (L700) | One payment belongs to one order. | A-58 | Payments | RegistrationOrder, OrderLineItem, Payment | POST /api/registrations; POST /api/payments/initiate | Participant (own) | AT-PAY-22 | Tested |
| FR-PAY-3f | 3.1.1 (L702) | A free event may appear as a line item with a zero fee. | — | Payments | RegistrationOrder, OrderLineItem, Payment | POST /api/registrations; POST /api/payments/initiate | Participant (own) | AT-REG-03j | Tested |
| FR-PAY-4 | 3.2 (L710) | All real-money collection must go through a configured payment gateway (Razorpay, UPI or equivalent). | — | Payments | Payment | POST /api/payments/initiate | Participant (own) | No SRS AT | Partial |
| FR-PAY-5 | 3.2 (L712) | Only a verified server-side gateway callback (webhook) may confirm a payment. | A-11 | Payments | Payment | POST /api/webhooks/payment | Gateway (signature-verified) | AT-PAY-02 | Tested |
| FR-PAY-6 | 3.2 (L714) | Every incoming webhook must have its signature verified against the gateway's shared secret before any part of its payload is trusted. | — | Payments | Payment | POST /api/webhooks/payment | Gateway (signature-verified) | AT-PAY-03 | Tested |
| FR-PAY-7 | 3.2 (L716) | Webhook processing must be idempotent. | — | Payments | Payment | POST /api/webhooks/payment | Gateway (signature-verified) | AT-PAY-04 | Partial |
| FR-PAY-8 | 3.2 (L718) | Payment states must be: | — | Payments | Payment | POST /api/webhooks/payment | Gateway (signature-verified) | No SRS AT | Tested |
| FR-PAY-9 | 3.2 (L729) | Each payment record must store: internal payment ID, flow category, participant (payer) ID, target entity — a registration order for the `REGISTRATION` flow (never an… | — | Payments | Payment | POST /api/webhooks/payment | Gateway (signature-verified) | No SRS AT | Partial |
| FR-PAY-10 | 3.2 (L731) | The system must reconcile against the gateway rather than trusting its own record alone. | — | Payments | Payment | GET /api/admin/reports/* (reconciliation) | Admin | AT-PAY-19 | Partial |
| FR-PAY-11 | 3.2 (L733) | A payment that remains `PENDING` beyond an Admin-configurable timeout must be moved to `EXPIRED` by a scheduled job, and any entity awaiting it must remain unconfirmed. | — | Payments | Payment | — (scheduled job) | System | AT-PAY-05 | Partial |
| NFR-SEC-4 | 3.2 (L735) | Gateway secrets, webhook signing keys and database credentials must be supplied as environment configuration. | — | Security (cross-cutting) | — | All endpoints and logs | — | AT-SEC-08 | Partial |
| FR-LDG-1 | 3.3.1 (L741) | The coin ledger must be an append-only transaction log. | A-12 | Coin Ledger | LedgerEntry | GET /api/coins/balance; GET /api/coins/history | System (ledger service) | No SRS AT | Tested |
| FR-LDG-2 | 3.3.1 (L743) | A participant's coin balance must be derived from their ledger entries, never stored as an independently mutable number. | A-12 | Coin Ledger | LedgerEntry; PROPOSED: ParticipantBalance cache (TB-16; built as ledger_balance, 4.4a) | GET /api/coins/balance; GET /api/coins/history | System (ledger service) | AT-PAY-07 | Tested |
| FR-LDG-3 | 3.3.1 (L745) | Every ledger entry must carry: | — | Coin Ledger | LedgerEntry | GET /api/coins/balance; GET /api/coins/history | System (ledger service) | AT-AUD-03 | Partial |
| FR-LDG-4 | 3.3.1 (L762) | Coins must be whole numbers. The ledger must not store fractional coin amounts. | — | Coin Ledger | LedgerEntry | GET /api/coins/balance; GET /api/coins/history | System (ledger service) | No SRS AT | Tested |
| FR-LDG-5 | 3.3.3 (L793) | Every ledger write must carry an idempotency key, unique across the ledger and enforced by a database-level unique constraint — not by an application-level check. | A-12 | Coin Ledger | LedgerEntry (idempotency_key, unique) | — | System (ledger service) | AT-PAY-08 | Tested |
| FR-LDG-6 | 3.3.3 (L795) | An attempt to write an entry whose idempotency key already exists must succeed silently, returning the existing transaction, and must not create a second entry or move… | — | Coin Ledger | LedgerEntry (idempotency_key, unique) | — | System (ledger service) | AT-PAY-08 | Tested |
| FR-LDG-7 | 3.3.3 (L797) | Idempotency keys must be derived deterministically from the business event, so that a retry of the same event generates the same key. | — | Coin Ledger | LedgerEntry (idempotency_key, unique) | — | System (ledger service) | No SRS AT | Tested |
| FR-LDG-8 | 3.3.4 (L803) | A coin movement and the business event that causes it must be committed in a single database transaction. | — | Coin Ledger | LedgerEntry, Hold; PROPOSED: ParticipantBalance lock row (TB-16) | All coin-moving endpoints | System (ledger service) | AT-PAY-09 | Partial |
| FR-LDG-9 | 3.3.4 (L805) | Any operation that reads a balance and then writes based on it must acquire a row-level lock on the participant's balance for the duration of the transaction. | — | Coin Ledger | LedgerEntry, Hold; PROPOSED: ParticipantBalance lock row (TB-16) | All coin-moving endpoints | System (ledger service) | AT-PAY-10 | Partial |
| FR-LDG-10 | 3.3.4 (L807) | A debit must not reduce a participant's balance below zero. | — | Coin Ledger | LedgerEntry, Hold; PROPOSED: ParticipantBalance lock row (TB-16) | All coin-moving endpoints | System (ledger service) | AT-REG-19, AT-PAY-11 | Partial |
| FR-LDG-11 | 3.3.4 (L809) | "Available balance" must be computed as confirmed balance minus all active holds. | — | Coin Ledger | LedgerEntry, Hold; PROPOSED: ParticipantBalance lock row (TB-16) | All coin-moving endpoints | System (ledger service) | AT-PAY-12 | Tested |
| FR-LDG-12 | 3.3.5 (L813) | A ledger entry, once written, must never be updated or deleted. | A-12 | Coin Ledger | LedgerEntry (append-only) | — | No role may update or delete | AT-PAY-13 | Tested |
| FR-LDG-13 | 3.3.5 (L815) | A mistake is corrected by appending a compensating entry of type `REVERSAL` or `ADJUSTMENT`, carrying a mandatory reason and a `linked_transaction_id` pointing at the… | — | Coin Ledger | LedgerEntry (append-only) | POST /api/admin/coins/adjust; POST /api/admin/coins/reversals (4.4b) | Coin Mgr (A), Admin | AT-PAY-14 | Tested |
| FR-LDG-14 | 3.3.5 (L817) | The original entry must remain visible in the participant's history, alongside its reversal. | — | Coin Ledger | LedgerEntry (append-only) | — | No role may update or delete | AT-PAY-14 | Tested |
| FR-LDG-15 | 3.3.6 (L821) | Manual credits and debits must require: a target participant resolved by Unique User ID, an amount, a mandatory free-text reason, and the acting staff member's identity. | — | Coin Ledger | LedgerEntry; AdjustmentRequest, ReversalRequest (TB-15; built as ledger_adjustmentrequest and ledger_reversalrequest, 4.4b) | POST /api/admin/coins/adjust; POST /api/admin/coins/adjustments/:ref/approve (and reject, cancel); POST /api/admin/coins/reversals and .../reversals/:ref/approve (and reject, cancel); GET /api/admin/coins/adjustments, /reversals, /participants/:unique_user_id (and /history), /entries/:transaction_id (4.4b) | Coin Mgr (A above threshold), Admin; reversals need Admin authorisation (capabilities VIEW_COIN_LEDGER, ADJUST_COINS, APPROVE_COIN_ADJUSTMENTS) | AT-PAY-17 | Tested |
| FR-LDG-16 | 3.3.6 (L823) | A manual adjustment whose absolute amount exceeds an Admin-configurable threshold must enter a `PENDING_APPROVAL` state, must not affect any balance while pending, and… | — | Coin Ledger | LedgerEntry; AdjustmentRequest, ReversalRequest (TB-15; built as ledger_adjustmentrequest and ledger_reversalrequest, 4.4b) | POST /api/admin/coins/adjust; POST /api/admin/coins/adjustments/:ref/approve (and reject, cancel); POST /api/admin/coins/reversals and .../reversals/:ref/approve (and reject, cancel); GET /api/admin/coins/adjustments, /reversals, /participants/:unique_user_id (and /history), /entries/:transaction_id (4.4b) | Coin Mgr (A above threshold), Admin; reversals need Admin authorisation (capabilities VIEW_COIN_LEDGER, ADJUST_COINS, APPROVE_COIN_ADJUSTMENTS) | AT-PAY-15 | Tested |
| FR-LDG-17 | 3.3.6 (L825) | Reversal of an already-settled transaction must require Admin authorisation regardless of amount. | — | Coin Ledger | LedgerEntry; AdjustmentRequest, ReversalRequest (TB-15; built as ledger_adjustmentrequest and ledger_reversalrequest, 4.4b) | POST /api/admin/coins/adjust; POST /api/admin/coins/adjustments/:ref/approve (and reject, cancel); POST /api/admin/coins/reversals and .../reversals/:ref/approve (and reject, cancel); GET /api/admin/coins/adjustments, /reversals, /participants/:unique_user_id (and /history), /entries/:transaction_id (4.4b) | Coin Mgr (A above threshold), Admin; reversals need Admin authorisation (capabilities VIEW_COIN_LEDGER, ADJUST_COINS, APPROVE_COIN_ADJUSTMENTS) | AT-PAY-16 | Partial |
| FR-LDG-18 | 3.3.6 (L827) | A reversal must be possible even where the coins concerned have already been spent. | — | Coin Ledger | LedgerEntry; AdjustmentRequest, ReversalRequest (TB-15; built as ledger_adjustmentrequest and ledger_reversalrequest, 4.4b) | POST /api/admin/coins/adjust; POST /api/admin/coins/adjustments/:ref/approve (and reject, cancel); POST /api/admin/coins/reversals and .../reversals/:ref/approve (and reject, cancel); GET /api/admin/coins/adjustments, /reversals, /participants/:unique_user_id (and /history), /entries/:transaction_id (4.4b) | Coin Mgr (A above threshold), Admin; reversals need Admin authorisation (capabilities VIEW_COIN_LEDGER, ADJUST_COINS, APPROVE_COIN_ADJUSTMENTS) | No SRS AT | Tested |
| FR-LDG-19 | 3.3.7 (L852) | Hold expiry must be configurable per hold type, not as one global value, because the two types have very different lifetimes: | B-29 (unconfirmed) | Coin Ledger | Hold, LedgerEntry | — (hold-expiry job ledger.release_expired_holds, 4.4a) | System (scheduled release of redemption holds) | AT-PAY-18, AT-PRD-16 | Partial |
| FR-LDG-19a | 3.3.7 (L859) | Where a prediction market is never settled, Admin must resolve it by voiding it (FR-PRD-7), which returns every stake in full. | B-29 (unconfirmed) | Predictions | PredictionMarket, Hold | GET /api/admin/reports/*; PROPOSED: market void action (TB-36) | Admin | AT-PRD-17 | Partial |
| FR-LDG-20 | 3.3.7 (L863) | Every hold must reach a terminal state. | — | Coin Ledger | Hold, LedgerEntry | GET /api/admin/reports/* (active holds) | Admin | No SRS AT | Tested |
| FR-AUD-1 | 3.4.1 (L869) | The system must retain an immutable audit record for every one of the following: | — | Audit | AuditLog | — | System | AT-SQ-29, AT-AUD-01 | Partial |
| FR-AUD-2 | 3.4.2 (L888) | Every audit record must carry: | — | Audit | AuditLog | — | System | AT-AUD-02, AT-AUD-03 | Partial |
| FR-AUD-3 | 3.4.3 (L909) | Audit records must never be updated or deleted by any role, Admin included. | — | Audit | AuditLog | — | No role, including Admin (database privileges) | AT-RBAC-15 | Tested |
| FR-AUD-4 | 3.4.3 (L911) | Admin must be able to view, filter and export the full audit history: by actor, by participant, by action type, by module, by correlation ID and by date range. | — | Audit | AuditLog | GET /api/admin/audit; GET /api/admin/audit/export | Admin (§2.4 View full audit log) | No SRS AT | Tested |
| FR-AUD-5 | 3.4.3 (L913) | Every staff role must be able to view their own action history, so that staff can account for their own work. | — | Audit | AuditLog | GET /api/audit/mine | Every role (§2.4 View own action history) | AT-AUD-04 | Tested |
| FR-AUD-6 | 3.4.3 (L915) | The audit log must support "watching the watchers" review: Admin must be able to see per-actor action counts and flag rates, so that an outlier — one Proctor flagging a… | — | Analytics | AuditLog | GET /api/admin/reports/* | Admin | AT-AUD-05 | Pending |
| NFR-SEC-5 | 3.5 (L919) | All traffic must be served over HTTPS. The system must reject plaintext HTTP. | — | Security (cross-cutting) | — | All endpoints | — | AT-SEC-01 | Partial |
| NFR-SEC-6 | 3.5 (L921) | All input must be validated server-side against an explicit schema. | — | Security (cross-cutting) | — | All endpoints | — | AT-SEC-02 | Partial |
| NFR-SEC-7 | 3.5 (L923) | The system must be protected against SQL injection (parameterised queries only), cross-site scripting (output encoding on all admin-rendered views), and cross-site… | — | Security (cross-cutting) | — | All endpoints | — | AT-SEC-03, AT-SEC-04, AT-SEC-05 | Partial |
| NFR-SEC-8 | 3.5 (L925) | Rate limits must apply to: authentication, OTP requests and verification, QR scanning, redemption initiation, top-up initiation, result upload, and all public content… | — | Security (cross-cutting) | — | Auth, OTP, QR scan, redemption, top-up, result upload and public content endpoints | — | No SRS AT | Partial |
| NFR-SEC-9 | 3.5 (L927) | OTP codes must be single-use, must expire within an Admin-configurable window (recommended 10 minutes), and must be invalidated on successful verification. | — | Identity & Accounts | EmailOtp | POST /api/auth/otp/verify; POST /api/auth/otp/resend; POST /api/auth/password/reset/* | Public | AT-ACC-03, AT-ACC-04, AT-ACC-05 | Tested |
| FR-SEC-1 | 3.5 (L929) | Uploaded files (result files, evidence, ID documents, sponsor logos) must be validated for type and size, must be stored outside the web root, and must not be served… | — | Security (cross-cutting) | PROPOSED: StoredFile (TB-11); *_ref fields | Upload endpoints (signup/external, results/import, evidence, sponsor logos, speaker photos) | — | AT-SEC-06, AT-SEC-07 | Tested |
| FR-SEC-2 | 3.5 (L931) | The system must detect and surface the following fraud indicators for Admin review: | — | Security (cross-cutting) | PROPOSED: ReviewFlag (TB-24) | GET /api/admin/reports/* | Admin | No SRS AT | Partial |
| FR-SEC-3 | 3.5 (L940) | Suspicious-pattern detection must raise a flag for human review. | — | Security (cross-cutting) | PROPOSED: ReviewFlag (TB-24) | GET /api/admin/reports/* | Admin (human decision) | AT-SEC-09 | Tested |
| NFR-PRIV-1 | 3.5 (L942) | Personal data collected (name, email, mobile, SAP ID, college, year, gender for accommodation, uploaded ID documents) must be visible only to roles whose function… | — | Security (cross-cutting) | Account (personal fields) | Every response that returns personal data | Scoped per §2.4 | AT-RBAC-13 | Partial |
| NFR-PRIV-2 | 3.5 (L944) | The signup and accommodation forms must state what data is collected and why, and must require explicit consent before submission. | — | Security (cross-cutting) | PROPOSED: consent fields on Account and AccommodationApplication (TB-64) | POST /api/auth/signup/nmims; POST /api/auth/signup/external; POST /api/accommodation/applications | Participant | No SRS AT | Tested |
| NFR-PRIV-3 | 3.5 (L946) | Participant personal data must be retained only as long as the festival and its reconciliation require. _[Note: 4.15a: retention jobs SD-90/SD-92 built. 4.15b1-b5: export, gated purge and the Admin-configurable period built and tested with synthetic data (SD-94); the purge is off and not enabled. Partial: live enablement (4.15b6), the retention value, C-8 to C-11 and ED-C22 are open.]_ | — | Security (cross-cutting) | Account (pseudonymisation); LedgerEntry and AuditLog retained | GET /api/admin/exports/*; /api/admin/privacy/purge/preview, attestations and purge-runs (4.15b, purge off by default); scheduled jobs accounts.delete_due_pending_changes (SD-90), accounts.delete_due_id_documents (SD-92), privacy.delete_expired_exports, privacy.begin_due_purges, privacy.resume_stalled_purges | Admin | No SRS AT | Partial |

### §4 Admin and Event Configuration

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-CFG-1 | 4.1 (L954) | The system must not hardcode events, exhibits, fees, team sizes, capacities, coin rewards, schedules, venues, eligibility rules, deadlines or the festival calendar. | A-56 | Configuration | RegisterableEvent, ParentExhibit; PROPOSED: PlatformSettings (TB-02) | PROPOSED: admin configuration CRUD (TB-36); PATCH /api/admin/config | Admin | AT-CFG-01 | Tested |
| FR-CFG-2 | 4.2 (L965) | The system must support a two-level event structure. | A-09 | Configuration | ParentExhibit, RegisterableEvent; PROPOSED: ParentExhibit fields (TB-30) | PROPOSED: event and exhibit CRUD (TB-36); GET /api/events | Admin (§2.4 Create / delete events) | AT-CFG-04 | Tested |
| FR-CFG-3 | 4.2 (L967) | A Parent Exhibit may contain one or many Registerable Events. | A-09 | Configuration | ParentExhibit, RegisterableEvent; PROPOSED: ParentExhibit fields (TB-30) | PROPOSED: event and exhibit CRUD (TB-36); GET /api/events | Admin (§2.4 Create / delete events) | No SRS AT | Tested |
| FR-CFG-4 | 4.2 (L969) | Admin must decide, per exhibit, whether its sub-activities are separate Registerable Events or a single combined one. | A-09 | Configuration | ParentExhibit, RegisterableEvent; PROPOSED: ParentExhibit fields (TB-30) | PROPOSED: event and exhibit CRUD (TB-36); GET /api/events | Admin (§2.4 Create / delete events) | AT-CFG-04 | Tested |
| FR-CFG-5 | 4.3 (L977) | For every Registerable Event, Admin must be able to configure: | — | Configuration | RegisterableEvent; PROPOSED: ScheduleSlot, EventCategory (TB-04, TB-05) | PROPOSED: event CRUD (TB-36); GET /api/events; GET /api/events/:slug; GET /api/schedule | Admin; Event Coord within scope (§2.4 Edit event parameters: S) | No SRS AT | Tested |
| FR-CFG-6 | 4.3 (L1005) | An event must support multiple schedule slots. | — | Configuration | RegisterableEvent; PROPOSED: ScheduleSlot, EventCategory (TB-04, TB-05) | PROPOSED: event CRUD (TB-36); GET /api/events; GET /api/events/:slug; GET /api/schedule | Admin; Event Coord within scope (§2.4 Edit event parameters: S) | No SRS AT | Tested |
| FR-CFG-7 | 4.3 (L1007) | An open-ended slot (no end time) must be representable and must be rendered as "onwards" rather than a fabricated end time. | — | Configuration | RegisterableEvent; PROPOSED: ScheduleSlot, EventCategory (TB-04, TB-05) | PROPOSED: event CRUD (TB-36); GET /api/events; GET /api/events/:slug; GET /api/schedule | Admin; Event Coord within scope (§2.4 Edit event parameters: S) | AT-CFG-08 | Tested |
| FR-CFG-8 | 4.3 (L1009) | Editorial and presentation fields that Team A owns — paradox name, one-line hook, illustration key, short title — must not be required in the Admin Portal. | — | Configuration | RegisterableEvent; PROPOSED: ScheduleSlot, EventCategory (TB-04, TB-05) | GET /api/events (editorial fields excluded) | — | No SRS AT | Tested |
| FR-CFG-9 | 4.4 (L1013) | Admin must be able to attach eligibility constraints to an event, evaluated server-side at registration time: | — | Configuration | RegisterableEvent; PROPOSED: EligibilityRule (TB-06) | POST /api/registrations/validate; POST /api/registrations | Admin configures; System evaluates | No SRS AT | Tested |
| FR-CFG-10 | 4.4 (L1023) | An eligibility failure must reject the registration with a message naming the unmet constraint, in a form the frontend can display against the relevant field (§15.5). | — | Configuration | RegisterableEvent; PROPOSED: EligibilityRule (TB-06) | POST /api/registrations/validate; POST /api/registrations | Admin configures; System evaluates | AT-REG-14 | Tested |
| FR-CFG-11 | 4.4 (L1025) | For team events, eligibility must be evaluated against every member, not the leader alone. | — | Configuration | RegisterableEvent; PROPOSED: EligibilityRule (TB-06) | POST /api/registrations/validate; POST /api/registrations | Admin configures; System evaluates | AT-REG-15 | Tested |
| FR-CFG-12 | 4.5 (L1029) | Admin must be able to configure, outside any individual event: | — | Configuration | Configuration — PROPOSED: PlatformSettings + history (TB-02) | GET /api/admin/config; PATCH /api/admin/config | Admin | No SRS AT | Partial |
| FR-CFG-13 | 4.5 (L1059) | Every configuration change must be audited with before and after values and the acting Admin's identity (FR-AUD-1). | — | Configuration | AuditLog; PROPOSED: PlatformSettings history (TB-02) | GET /api/admin/config; PATCH /api/admin/config | Admin | AT-CFG-07 | Partial |
| FR-CFG-14 | 4.5 (L1061) | Configuration changes must not retroactively alter settled records. | — | Configuration | config_version on Registration, RegistrationOrder, Attempt, ChallengeAssignment; rate on PROPOSED TopUp (TB-14) | — | System | AT-CFG-05 | Tested |
| FR-CFG-15 | 4.5 (L1063) | Every ledger entry, attempt, challenge assignment and registration must store the version or effective values of the configuration that governed it, so that historical… | — | Configuration | config_version on LedgerEntry, Attempt, ChallengeAssignment, Registration | — | System | No SRS AT | Tested |
| FR-CFG-16 | 4.6 (L1094) | State transitions must follow the sequence above. | — | Configuration | RegisterableEvent (state) | PROPOSED: event state-transition actions (TB-36); POST /api/admin/events/:id/finalize | Admin | No SRS AT | Partial |
| FR-CFG-17 | 4.6 (L1096) | An event must not reach `ADMIN_FINALIZED` while it has unresolved flagged SideQuest attempts, pending team confirmations or unsettled holds. | — | Configuration | RegisterableEvent (state) | PROPOSED: event state-transition actions (TB-36); POST /api/admin/events/:id/finalize | Admin | AT-CFG-11 | Tested |
| FR-CFG-18 | 4.6 (L1098) | Registration must be refused unless the event is in `REGISTRATION_OPEN` and the current time is between its registration-open and registration-close timestamps. | — | Configuration | RegisterableEvent (state) | POST /api/registrations; POST /api/registrations/validate | System | AT-CFG-09, AT-CFG-10 | Tested |

### §5 Events and Registration

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-REG-1 | 5.1 (L1105) | A participant must have an account in state `ACTIVE` before they can register for any event. | — | Registration | Account (state), Registration | POST /api/registrations | Participant (ACTIVE) | No SRS AT | Tested |
| FR-REG-2 | 5.1 (L1107) | Registration must be refused for accounts in state `PENDING_OTP`, `PENDING_APPROVAL`, `REJECTED` or `SUSPENDED` (§6.1). | — | Registration | Account (state), Registration | POST /api/registrations | Participant (ACTIVE) | AT-REG-01 | Tested |
| FR-REG-3 | 5.2 (L1113) | A participant must be able to select one or many Registerable Events in a single submission and submit once. | A-13 | Registration | Registration, RegistrationOrder | POST /api/registrations | Participant (own) | No SRS AT | Pending |
| FR-REG-4 | 5.2 (L1115) | The backend must create a separate registration record for each selected event. | A-13 | Registration | Registration, RegistrationOrder | POST /api/registrations | Participant (own) | AT-REG-02 | Partial |
| FR-REG-4a | 5.2 (L1128) | All registrations created by one submission must be grouped under a single `RegistrationOrder` (§3.1.1), which carries the one combined payment covering them all. | A-13; A-58 | Registration | Registration, RegistrationOrder | POST /api/registrations | Participant (own) | AT-REG-03a | Tested |
| FR-REG-5 | 5.2.1 (L1132) | Before the checkout begins, the system must validate every selected event, in one transaction: | A-59 | Registration | RegistrationOrder, CapacityReservation, RegisterableEvent | POST /api/registrations/validate; POST /api/registrations | System | No SRS AT | Tested |
| FR-REG-5a | 5.2.1 (L1144) | If any selected event is full or otherwise invalid, the entire checkout must be blocked. | A-59 | Registration | RegistrationOrder, CapacityReservation, RegisterableEvent | POST /api/registrations/validate; POST /api/registrations | System | AT-REG-03 | Tested |
| FR-REG-5b | 5.2.1 (L1146) | On successful validation, the system must reserve capacity for every selected event before the payment begins, holding those places against the order. | A-59 | Registration | RegistrationOrder, CapacityReservation, RegisterableEvent | POST /api/registrations/validate; POST /api/registrations | System | AT-REG-03a | Tested |
| FR-REG-5c | 5.2.1 (L1148) | A capacity reservation must expire if the payment is not confirmed within the Admin-configurable provisional-hold period (FR-REG-13), releasing every reserved place at… | A-59; B-13 (unconfirmed) | Registration | RegistrationOrder, CapacityReservation, RegisterableEvent | POST /api/registrations/validate; POST /api/registrations | System | AT-REG-03e | Tested |
| FR-REG-5d | 5.2.1 (L1150) | Reservation must occur inside a single transaction with locks on every affected event's capacity counter, so two simultaneous multi-event checkouts cannot both reserve… | A-59 | Registration | RegistrationOrder, CapacityReservation, RegisterableEvent | POST /api/registrations/validate; POST /api/registrations | System | AT-REG-03f | Partial |
| FR-REG-6 | 5.2.1 (L1154) | After payment, the child registrations must become independent. | A-60 | Registration | Registration | GET /api/orders/:id | System | AT-REG-03h | Tested |
| FR-REG-6a | 5.2.1 (L1156) | The submission response must report the order plus per-event outcomes, so the frontend can show what was created and, where the checkout was blocked, which events caused… | — | Registration | RegistrationOrder, CapacityReservation, RegisterableEvent | POST /api/registrations/validate; POST /api/registrations | System | No SRS AT | Tested |
| FR-REG-6b | 5.2a (L1187) | On a verified successful webhook for an order, the system must, in one transaction: | — | Registration | RegistrationOrder, Registration, CapacityReservation | POST /api/webhooks/payment | Gateway → System | AT-REG-03b, AT-REG-21 | Partial |
| FR-REG-6c | 5.2a (L1194) | Confirmation must remain independent per child registration after payment. | A-60 | Registration | RegistrationOrder, Registration, CapacityReservation | POST /api/webhooks/payment | Gateway → System | AT-REG-03c | Tested |
| FR-REG-6d | 5.2a (L1196) | Base Coins must be credited per event, only once that event's own registration reaches `CONFIRMED` — never on payment of the order as a whole. | A-60 | Registration | RegistrationOrder, Registration, CapacityReservation | POST /api/webhooks/payment | Gateway → System | AT-REG-03d | Tested |
| FR-REG-6e | 5.2a (L1198) | One QR code must be issued per confirmed child registration, not per order (§5.6). | A-60 | Registration | Registration (qr_token) | GET /api/registrations | Gateway → System | No SRS AT | Tested |
| FR-REG-6f | 5.2a (L1200) | Where a child registration becomes `VOID` at roster lock or is cancelled, no Base Coins are issued for that event and no refund is made, in whole or in part, of the… | — | Registration | RegistrationOrder, Registration, CapacityReservation | POST /api/webhooks/payment | Gateway → System | AT-REG-03h | Tested |
| FR-REG-7 | 5.3 (L1236) | A registration must reach `CONFIRMED` only when all of the following hold: | B-46 (unconfirmed) | Registration | Registration, Team, TeamMember / Invitation | POST /api/invitations/:id/accept | System | AT-REG-05, AT-REG-08 | Tested |
| FR-REG-8 | 5.3 (L1245) | Payment alone must not confirm a registration. | — | Registration | Registration, Team, TeamMember / Invitation | POST /api/invitations/:id/accept | System | AT-REG-04 | Tested |
| FR-REG-9 | 5.4 (L1249) | Where an event has a capacity limit, the system must count: registrations for `SOLO` events, and teams for `TEAM` events. | — | Registration | CapacityReservation, RegisterableEvent | POST /api/registrations; GET /api/events (places_remaining) | System | No SRS AT | Tested |
| FR-REG-10 | 5.4 (L1251) | Capacity must be reserved before payment, inside the validating transaction, with a lock on each affected event's capacity counter (FR-REG-5b, FR-REG-5d). | A-59 | Registration | CapacityReservation, RegisterableEvent | POST /api/registrations; GET /api/events (places_remaining) | System | No SRS AT | Partial |
| FR-REG-10a | 5.4 (L1253) | A reservation must become a confirmed occupancy when the order is paid (FR-REG-6b), and must be released when the order expires or fails. | A-59 | Registration | CapacityReservation, RegisterableEvent | POST /api/registrations; GET /api/events (places_remaining) | System | AT-REG-08 | Tested |
| FR-REG-10b | 5.4 (L1255) | Available capacity must be computed as the configured limit minus confirmed occupancies minus active reservations. | A-59 | Registration | CapacityReservation, RegisterableEvent | POST /api/registrations; GET /api/events (places_remaining) | System | AT-REG-03g | Tested |
| FR-REG-11 | 5.4 (L1257) | When capacity is reached, the event must refuse further registrations, and any checkout including it must be blocked (FR-REG-5a). | A-27; B-12 (unconfirmed) | Registration | CapacityReservation, RegisterableEvent | POST /api/registrations; GET /api/events (places_remaining) | System; Admin may raise the cap | AT-REG-09, AT-REG-10 | Tested |
| FR-REG-12 | 5.4 (L1259) | A cancelled or voided registration must return its place to the available capacity. | — | Registration | CapacityReservation, RegisterableEvent | POST /api/registrations; GET /api/events (places_remaining) | System | AT-REG-11 | Partial |
| FR-REG-13 | 5.4 (L1261) | A capacity reservation must not persist beyond an Admin-configurable provisional-hold period. | B-13 (unconfirmed) | Registration | CapacityReservation, RegisterableEvent | POST /api/registrations; GET /api/events (places_remaining) | System | AT-REG-03e, AT-REG-12 | Tested |
| FR-REG-14 | 5.5 (L1265) | On a registration reaching `CONFIRMED`, the system must credit the event's configured Base Coin reward, as a `REGISTRATION_REWARD` ledger entry, in the same transaction… | — | Registration | LedgerEntry (REGISTRATION_REWARD), Registration (base_coins_awarded) | — | System | No SRS AT | Tested |
| FR-REG-15 | 5.5 (L1267) | For a solo registration, the full Base Coin reward goes to the participant. | — | Registration | LedgerEntry (REGISTRATION_REWARD), Registration (base_coins_awarded) | — | System | AT-REG-07 | Tested |
| FR-REG-16 | 5.5 (L1269) | For a team registration, the Base Coin reward must be divided equally among all team members. | A-21 | Registration | LedgerEntry (REGISTRATION_REWARD), Registration (base_coins_awarded) | — | System | AT-REG-06 | Tested |
| FR-REG-17 | 5.5 (L1273) | Each member's share must be a separate ledger entry against that member's own balance, sharing one correlation ID, so that every participant's history shows their own… | — | Registration | LedgerEntry (REGISTRATION_REWARD), Registration (base_coins_awarded) | — | System | AT-REG-06 | Tested |
| FR-REG-18 | 5.5 (L1275) | Base Coins must not be credited to a registration that is `PENDING_PAYMENT`, `PENDING_TEAM_CONFIRMATION`, `CANCELLED` or `VOID`. | — | Registration | LedgerEntry (REGISTRATION_REWARD), Registration (base_coins_awarded) | — | System | AT-REG-04 | Tested |
| FR-REG-19 | 5.6 (L1279) | On confirmation, the system must issue a QR code per registration. | A-24 | Registration | Registration (qr_token, qr_invalidated_at) | GET /api/registrations; GET /api/registrations/:id; confirmation email | Participant (own) | No SRS AT | Tested |
| FR-REG-20 | 5.6 (L1281) | Each QR must be delivered both to the participant's dashboard (via API) and by email. | — | Registration | Registration (qr_token, qr_invalidated_at) | GET /api/registrations; GET /api/registrations/:id; confirmation email | Participant (own) | AT-CNT-05 | Tested |
| FR-REG-21 | 5.6 (L1283) | A QR must encode an opaque, signed, single-purpose token identifying the registration. | — | Registration | Registration (qr_token, qr_invalidated_at) | GET /api/registrations; GET /api/registrations/:id; confirmation email | Participant (own) | No SRS AT | Tested |
| FR-REG-22 | 5.6 (L1285) | A QR must be scoped to its own event. | — | Registration | Registration (qr_token, qr_invalidated_at) | GET /api/registrations; GET /api/registrations/:id; confirmation email | Participant (own) | No SRS AT | Tested |
| FR-REG-23 | 5.6 (L1287) | A QR must be invalidated when its registration is cancelled or voided, and must be reissued if the registration is subsequently reinstated. | — | Registration | Registration (qr_token, qr_invalidated_at) | GET /api/registrations; GET /api/registrations/:id; confirmation email | Participant (own) | No SRS AT | Tested |
| FR-REG-24 | 5.6 (L1289) | For a team registration, each member receives their own QR for that event. | — | Registration | Registration (qr_token, qr_invalidated_at) | GET /api/registrations; GET /api/registrations/:id; confirmation email | Participant (own) | No SRS AT | Pending |
| FR-REG-25 | 5.7 (L1293) | An Event Coordinator assigned to an event, or a Volunteer the Coordinator has assigned to it, must be able to scan a participant's QR for that event. | — | Registration | Registration; PROPOSED: AttendanceRecord fields (TB-08) | POST /api/staff/checkin/scan; POST /api/staff/checkin/manual | Admin; Event Coord (S); Volunteer (S) (§2.4 Scan QR for check-in) | No SRS AT | Partial |
| FR-REG-26 | 5.7 (L1295) | A successful scan must mark the registration `CHECKED_IN` and record attendance with: participant ID, event ID, scanning staff member's ID, timestamp and device or… | — | Registration | Registration; PROPOSED: AttendanceRecord fields (TB-08) | POST /api/staff/checkin/scan; POST /api/staff/checkin/manual | Admin; Event Coord (S); Volunteer (S) (§2.4 Scan QR for check-in) | No SRS AT | Partial |
| FR-REG-27 | 5.7 (L1297) | Check-in must award no coins. It exists for attendance data only. | A-26 | Registration | Registration; PROPOSED: AttendanceRecord fields (TB-08) | POST /api/staff/checkin/scan; POST /api/staff/checkin/manual | Admin; Event Coord (S); Volunteer (S) (§2.4 Scan QR for check-in) | No SRS AT | Partial |
| FR-REG-28 | 5.7 (L1299) | A second scan of an already-checked-in registration must be reported as already checked in, with the original check-in time, and must not create a duplicate attendance… | — | Registration | Registration; PROPOSED: AttendanceRecord fields (TB-08) | POST /api/staff/checkin/scan; POST /api/staff/checkin/manual | Admin; Event Coord (S); Volunteer (S) (§2.4 Scan QR for check-in) | No SRS AT | Partial |
| FR-REG-29 | 5.7 (L1301) | The scan result must display to the scanning staff member: participant name, Unique User ID, event, registration status, team name and members where applicable, and any… | — | Registration | Registration; PROPOSED: AttendanceRecord fields (TB-08) | POST /api/staff/checkin/scan; POST /api/staff/checkin/manual | Admin; Event Coord (S); Volunteer (S) (§2.4 Scan QR for check-in) | No SRS AT | Partial |
| FR-REG-30 | 5.7 (L1303) | Scanning a QR whose registration is not `CONFIRMED` must be refused with the reason — unpaid, awaiting team confirmation, cancelled or void. | — | Registration | Registration; PROPOSED: AttendanceRecord fields (TB-08) | POST /api/staff/checkin/scan; POST /api/staff/checkin/manual | Admin; Event Coord (S); Volunteer (S) (§2.4 Scan QR for check-in) | No SRS AT | Partial |
| FR-REG-31 | 5.7 (L1305) | The system must report, per event: registered, paid, confirmed, and checked-in counts, so that the gap between confirmed registration and actual attendance is measurable… | — | Analytics | Registration; PROPOSED: AttendanceRecord fields (TB-08) | GET /api/admin/reports/* | Admin; Event Coord (S) | No SRS AT | Partial |
| FR-REG-32 | 5.7 (L1307) | Admin and Event Coordinators must be able to record a manual check-in where a participant cannot present a QR, with a mandatory reason and the staff member's identity… | — | Registration | Registration; PROPOSED: AttendanceRecord fields (TB-08) | POST /api/staff/checkin/scan; POST /api/staff/checkin/manual | Admin; Event Coord (S); Volunteer (S) (§2.4 Scan QR for check-in) | No SRS AT | Partial |
| FR-REG-33 | 5.8 (L1311) | Participants cannot cancel a registration. | A-29; A-70 | Registration | Registration, LedgerEntry (REVERSAL) | None (no participant cancellation endpoint) | — | AT-REG-16 | Partial |
| FR-REG-34 | 5.8 (L1313) | No refunds are issued for event registration payments under any circumstances. | A-29; A-70 | Registration | Registration, LedgerEntry (REVERSAL) | None (no refund endpoint) | — | AT-REG-17 | Partial |
| FR-REG-35 | 5.8 (L1315) | Admin must be able to cancel a registration — for a cancelled event, a disqualification, or an administrative correction — with a mandatory reason. | A-30; B-02 (unconfirmed) | Registration | Registration, LedgerEntry (REVERSAL) | POST /api/admin/registrations/:id/cancel | Admin only (§2.4 Cancel a registration) | No SRS AT | Tested |
| FR-REG-36 | 5.8 (L1317) | On Admin cancellation, the system must: | A-30; B-02 (unconfirmed) | Registration | Registration, LedgerEntry (REVERSAL) | POST /api/admin/registrations/:id/cancel | Admin only (§2.4 Cancel a registration) | AT-REG-18 | Partial |
| FR-REG-37 | 5.8 (L1327) | Where a Base Coin reversal cannot be recovered in full because the coins were already spent, the shortfall must be recorded on the reversal entry and reported in… | — | Registration | Registration, LedgerEntry (REVERSAL) | POST /api/admin/registrations/:id/cancel | Admin only (§2.4 Cancel a registration) | AT-REG-19 | Partial |
| FR-REG-38 | 5.9 (L1331) | An Event Coordinator assigned to an event must be able to submit its results: placed participants or teams, in order, with optional notes. | B-07 (unconfirmed) | Registration | LedgerEntry (WINNER_REWARD); PROPOSED: EventResult fields (TB-09) | POST /api/admin/events/:id/results; POST /api/admin/events/:id/finalize | Event Coord (S) submits; Admin finalises (§2.4) | No SRS AT | Partial |
| FR-REG-39 | 5.9 (L1333) | Submitting results must move the event to `RESULTS_PENDING`. | B-07 (unconfirmed) | Registration | LedgerEntry (WINNER_REWARD); PROPOSED: EventResult fields (TB-09) | POST /api/admin/events/:id/results; POST /api/admin/events/:id/finalize | Event Coord (S) submits; Admin finalises (§2.4) | No SRS AT | Partial |
| FR-REG-40 | 5.9 (L1335) | Only Admin must be able to finalise winners. | B-07 (unconfirmed) | Registration | LedgerEntry (WINNER_REWARD); PROPOSED: EventResult fields (TB-09) | POST /api/admin/events/:id/results; POST /api/admin/events/:id/finalize | Event Coord (S) submits; Admin finalises (§2.4) | No SRS AT | Partial |
| FR-REG-41 | 5.9 (L1337) | For a winning team, the winner reward must be divided equally with fractional shares rounded up, exactly as Base Coins are (FR-REG-16). | A-21 | Registration | LedgerEntry (WINNER_REWARD); PROPOSED: EventResult fields (TB-09) | POST /api/admin/events/:id/results; POST /api/admin/events/:id/finalize | Event Coord (S) submits; Admin finalises (§2.4) | No SRS AT | Partial |
| FR-REG-42 | 5.9 (L1339) | Finalisation must be blocked while the event has unresolved flagged SideQuest attempts, unconfirmed teams or active holds (FR-CFG-17). | — | Registration | LedgerEntry (WINNER_REWARD); PROPOSED: EventResult fields (TB-09) | POST /api/admin/events/:id/results; POST /api/admin/events/:id/finalize | Event Coord (S) submits; Admin finalises (§2.4) | No SRS AT | Tested |
| FR-REG-43 | 5.9 (L1341) | A finalisation must be reversible only by Admin, with a mandatory reason, and must reverse winner rewards by appending linked `REVERSAL` entries. | — | Registration | LedgerEntry (WINNER_REWARD); PROPOSED: EventResult fields (TB-09) | POST /api/admin/events/:id/results; POST /api/admin/events/:id/finalize | Event Coord (S) submits; Admin finalises (§2.4) | No SRS AT | Partial |
| FR-REG-44 | 5.10 (L1345) | The system must not detect, block or warn about scheduling clashes between events a participant registers for. | A-28 | Registration | — | None (no clash detection) | — | AT-REG-20 | Tested |

### §6 Teams and Identity Verification

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-TEAM-1 | 6.1 (L1387) | Only an account in state `ACTIVE` counts as activated for the purposes of team confirmation (FR-REG-7). | — | Identity & Accounts | Account (state) | GET /api/auth/me | System | No SRS AT | Tested |
| FR-TEAM-2 | 6.2.1 (L1393) | Signup must begin by asking whether the applicant is an NMIMS student. | A-22 | Identity & Accounts | Account, EmailOtp | POST /api/auth/signup/nmims; POST /api/auth/otp/verify; POST /api/auth/otp/resend | Public | No SRS AT | Partial |
| FR-TEAM-3 | 6.2.1 (L1395) | For an NMIMS applicant, the system must collect: | A-22 | Identity & Accounts | Account; PROPOSED: Campus (TB-01) | POST /api/auth/signup/nmims; POST /api/auth/otp/verify; POST /api/auth/otp/resend | Public | AT-ACC-08 | Partial |
| FR-TEAM-4 | 6.2.1 (L1409) | On submission, the account is created in `PENDING_OTP` and an OTP is sent to the college email address. | A-22 | Identity & Accounts | Account, EmailOtp | POST /api/auth/signup/nmims; POST /api/auth/otp/verify; POST /api/auth/otp/resend | Public | AT-ACC-01, AT-ACC-02 | Partial |
| FR-TEAM-5 | 6.2.1 (L1411) | OTP handling must follow NFR-SEC-9: single-use, Admin-configurable expiry, invalidated on use, request-rate-limited, with a cooling-off lock after repeated failures. | — | Identity & Accounts | Account, EmailOtp | POST /api/auth/signup/nmims; POST /api/auth/otp/verify; POST /api/auth/otp/resend | Public | No SRS AT | Tested |
| FR-TEAM-6 | 6.2.1 (L1413) | An account in `PENDING_OTP` must be able to request a fresh OTP, subject to rate limits. | — | Identity & Accounts | Account, EmailOtp | POST /api/auth/signup/nmims; POST /api/auth/otp/verify; POST /api/auth/otp/resend | Public | No SRS AT | Tested |
| FR-TEAM-7 | 6.2.1 (L1415) | Email addresses and SAP IDs must each be unique platform-wide. | — | Identity & Accounts | Account, EmailOtp | POST /api/auth/signup/nmims; POST /api/auth/otp/verify; POST /api/auth/otp/resend | Public | AT-ACC-06, AT-ACC-07 | Tested |
| FR-TEAM-8 | 6.2.2 (L1419) | An applicant who is not an NMIMS student must be presented a separate form. | A-22a | Identity & Accounts | Account, EmailOtp; PROPOSED: StoredFile (TB-11) | POST /api/auth/signup/external; POST /api/auth/otp/verify | Public | AT-ACC-10 | Partial |
| FR-TEAM-8a | 6.2.2 (L1421) | External signup must follow the same OTP email-verification process as the NMIMS path (FR-TEAM-4 to FR-TEAM-6, NFR-SEC-9): the account is created `PENDING_OTP`, an OTP… | A-22a | Identity & Accounts | Account, EmailOtp; PROPOSED: StoredFile (TB-11) | POST /api/auth/signup/external; POST /api/auth/otp/verify | Public | AT-ACC-18, AT-ACC-19 | Tested |
| FR-TEAM-8b | 6.2.2 (L1423) | An external application must not appear in the Admin approval queue until its email is verified. | A-22a | Identity & Accounts | Account, EmailOtp; PROPOSED: StoredFile (TB-11) | POST /api/auth/signup/external; POST /api/auth/otp/verify | Public | AT-ACC-18 | Tested |
| FR-TEAM-9 | 6.2.2 (L1427) | The external form must collect: | A-22 | Identity & Accounts | Account, EmailOtp; PROPOSED: StoredFile (TB-11) | POST /api/auth/signup/external; POST /api/auth/otp/verify | Public | No SRS AT | Partial |
| FR-TEAM-10 | 6.2.2 (L1442) | The ID card upload must be mandatory. | A-22 | Identity & Accounts | Account, EmailOtp; PROPOSED: StoredFile (TB-11) | POST /api/auth/signup/external; POST /api/auth/otp/verify | Public | AT-ACC-09 | Tested |
| FR-TEAM-11 | 6.2.2 (L1444) | Admin must have a queue of pending external requests — those in `PENDING_APPROVAL`, so email-verified — showing all submitted details and the uploaded ID, with Approve… | A-22; B-01 (unconfirmed) | Identity & Accounts | Account, EmailOtp; PROPOSED: StoredFile (TB-11) | PROPOSED: GET /api/admin/accounts/external (TB-34); POST /api/admin/accounts/external/:id/decision | Admin (§2.4 Approve external participants) | AT-ACC-10 | Partial |
| FR-TEAM-12 | 6.2.2 (L1446) | On approval the account becomes `ACTIVE`, a Unique User ID is issued, and the applicant is notified by email. | A-22 | Identity & Accounts | Account, EmailOtp; PROPOSED: StoredFile (TB-11) | POST /api/admin/accounts/external/:id/decision | Admin | AT-ACC-11, AT-ACC-20 | Tested |
| FR-TEAM-13 | 6.2.2 (L1448) | On rejection the account becomes `REJECTED` and the applicant is notified by email, including any Admin note. | B-01 (unconfirmed) | Identity & Accounts | Account, EmailOtp; PROPOSED: StoredFile (TB-11) | POST /api/admin/accounts/external/:id/decision | Admin | AT-ACC-12 | Tested |
| FR-TEAM-14 | 6.2.2 (L1450) | Every approval and rejection must be audited with the acting Admin, decision, reason and timestamp. | B-01 (unconfirmed) | Identity & Accounts | AuditLog, Account (approved_by, approved_at, approval_reason) | POST /api/admin/accounts/external/:id/decision | Admin | No SRS AT | Tested |
| FR-TEAM-15 | 6.2.2 (L1452) | No payment is possible before approval, so a rejected applicant has nothing at financial risk. | — | Payments | Account (state), Payment | POST /api/payments/initiate (refused before approval) | Participant (ACTIVE only) | AT-ACC-13 | Pending |
| FR-TEAM-16 | 6.2.2 (L1454) | External participants have no SAP ID. Every identity check, team invitation and staff lookup that accepts a SAP ID must equally accept a Unique User ID (§6.3), so that… | — | Identity & Accounts | Account (unique_user_id) | GET /api/teams/lookup; staff lookup endpoints (§15.4a) | — | No SRS AT | Partial |
| FR-TEAM-15a | 6.2.3 (L1458) | A participant who has forgotten their password must be able to reset it themselves, without staff involvement. | A-22b | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | No SRS AT | Tested |
| FR-TEAM-15b | 6.2.3 (L1460) | The flow must be: | A-22b | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-25 | Tested |
| FR-TEAM-15c | 6.2.3 (L1479) | The OTP must be sent only to the email address registered on the account, never to an address supplied in the reset request. | A-22b | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-21 | Tested |
| FR-TEAM-15d | 6.2.3 (L1481) | The new password must be entered twice and both entries must match. | A-22b; B-64 (unconfirmed) | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-23 | Tested |
| FR-TEAM-15e | 6.2.3 (L1483) | The new password must satisfy the same minimum requirements as at signup (FR-TEAM-3). | — | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | No SRS AT | Tested |
| FR-TEAM-15f | 6.2.3 (L1485) | On successful completion the system must, in one transaction: write the new password hash (NFR-SEC-1); invalidate every existing session for that account server-side… | A-22b | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-24, AT-ACC-26 | Tested |
| FR-TEAM-15g | 6.2.3 (L1487) | The participant must not be signed in automatically after a reset. | A-22b; B-65 (owner-backed) | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-24 | Tested |
| FR-TEAM-15h | 6.2.3 (L1489) | The participant must be notified by email that their password was changed, including the time. | B-66 (unconfirmed) | Identity & Accounts | PROPOSED: EmailLog (TB-12) | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-33 | Tested |
| FR-TEAM-15i | 6.2.3 (L1493) | The response to a reset request must be identical whether or not an account exists for the supplied identifier — the same message, the same status code, the same… | B-62 (unconfirmed) | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-22 | Tested |
| FR-TEAM-15j | 6.2.3 (L1497) | Reset OTPs and signup OTPs must be distinct in purpose and must not be interchangeable. | B-63 (unconfirmed) | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-27, AT-ACC-28 | Tested |
| FR-TEAM-15k | 6.2.3 (L1499) | Reset OTPs must follow NFR-SEC-9 in full: single-use, Admin-configurable expiry, invalidated on use, and a cooling-off lock after repeated failed verification. | — | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-29 | Tested |
| FR-TEAM-15l | 6.2.3 (L1501) | Reset requests and verification attempts must be rate-limited per account and per source address (NFR-SEC-8). | — | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-34 | Tested |
| FR-TEAM-15m | 6.2.3 (L1503) | Every reset request, OTP issue, verification attempt — successful or not — and completed password change must be audited with the account, timestamp, source address and… | — | Identity & Accounts | AuditLog | POST /api/auth/password/reset/request · /verify · /complete | Public | No SRS AT | Tested |
| FR-TEAM-15n | 6.2.3 (L1505) | A reset must be refused for accounts in state `PENDING_OTP`, `PENDING_APPROVAL`, `REJECTED` or `SUSPENDED`. | — | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Public | AT-ACC-31, AT-ACC-32 | Tested |
| FR-TEAM-15o | 6.2.3 (L1507) | Staff accounts must use the same reset flow (§2.5.1). | — | Identity & Accounts | EmailOtp (PASSWORD_RESET), PasswordResetToken, Account | POST /api/auth/password/reset/request · /verify · /complete | Staff (self) | AT-ACC-55 | Tested |
| FR-TEAM-17 | 6.3 (L1511) | The system must issue a Unique User ID to every participant on activation, NMIMS and external alike. | A-23 | Identity & Accounts | Account (unique_user_id) | GET /api/auth/me | System | AT-ACC-02 | Tested |
| FR-TEAM-18 | 6.3 (L1521) | The Unique User ID must be stable for the life of the account, must be displayed on the participant's dashboard, and must be safe to share with a team leader who needs… | — | Identity & Accounts | Account (unique_user_id) | GET /api/auth/me | System | No SRS AT | Partial |
| FR-TEAM-19 | 6.3 (L1523) | The Unique User ID must not be sequential in a way that reveals participant counts or permits enumeration of other accounts. | — | Identity & Accounts | Account (unique_user_id) | GET /api/auth/me | System | AT-ACC-16 | Tested |
| FR-TEAM-20 | 6.4 (L1527) | For an event in `TEAM` mode, the registering participant becomes the team leader. | — | Teams | Team, TeamMember / Invitation | POST /api/registrations; POST /api/teams/:id/members; GET /api/teams/lookup | Participant (team leader) | No SRS AT | Tested |
| FR-TEAM-21 | 6.4 (L1529) | The leader must add members by entering each member's SAP ID (NMIMS) or Unique User ID (external). | A-14 | Teams | Team, TeamMember / Invitation | POST /api/registrations; POST /api/teams/:id/members; GET /api/teams/lookup | Participant (team leader) | No SRS AT | Tested |
| FR-TEAM-22 | 6.4 (L1531) | Name-only team members are not permitted. | A-14 | Teams | Team, TeamMember / Invitation | POST /api/registrations; POST /api/teams/:id/members; GET /api/teams/lookup | Participant (team leader) | AT-TEAM-01 | Tested |
| FR-TEAM-23 | 6.4 (L1537) | On entry of a member's key, the system must: | — | Teams | Team, TeamMember / Invitation | POST /api/registrations; POST /api/teams/:id/members; GET /api/teams/lookup | Participant (team leader) | AT-TEAM-03 | Tested |
| FR-TEAM-24 | 6.4 (L1546) | Where the key resolves to no account, the system must report that no account exists for it. | — | Teams | Team, TeamMember / Invitation | POST /api/registrations; POST /api/teams/:id/members; GET /api/teams/lookup | Participant (team leader) | AT-TEAM-02 | Tested |
| FR-TEAM-25 | 6.4 (L1548) | The lookup response must not disclose more personal data than is needed to confirm identity — name and account state only. | — | Teams | Team, TeamMember / Invitation | GET /api/teams/lookup | Participant (team leader) | AT-TEAM-04 | Tested |
| NFR-SEC-10 | 6.4 (L1550) | The member lookup endpoint must be rate-limited per leader account, to prevent it being used to enumerate valid SAP IDs. | — | Teams | Team, TeamMember / Invitation | GET /api/teams/lookup | Participant (team leader) | AT-TEAM-05 | Tested |
| FR-TEAM-26 | 6.5 (L1574) | Adding a member must create an invitation in state `INVITED` and notify that member by email and on their dashboard. | A-14 | Teams | TeamMember / Invitation | POST /api/teams/:id/members | Participant (team leader) | AT-TEAM-03 | Tested |
| FR-TEAM-27 | 6.5 (L1576) | A team registration must not confirm until every invitation is `ACCEPTED`. | A-14 | Teams | TeamMember / Invitation | GET /api/invitations; POST /api/invitations/:id/accept; POST /api/invitations/:id/decline | Participant (invitee) | No SRS AT | Tested |
| FR-TEAM-28 | 6.5 (L1578) | An invited member must be able to accept or decline their invitation. | — | Teams | TeamMember / Invitation | GET /api/invitations; POST /api/invitations/:id/accept; POST /api/invitations/:id/decline | Participant (invitee) | No SRS AT | Pending |
| FR-TEAM-29 | 6.5 (L1580) | A declined invitation must notify the leader, and the slot must become available for the leader to fill with someone else, until roster lock. | — | Teams | TeamMember / Invitation | GET /api/invitations; POST /api/invitations/:id/accept; POST /api/invitations/:id/decline | Participant (invitee) | AT-TEAM-10 | Tested |
| FR-TEAM-30 | 6.5 (L1582) | An invited member must be able to see, before accepting: the event, the team name, the leader's name, the other members, and whether a fee has been paid. | — | Teams | TeamMember / Invitation | GET /api/invitations; POST /api/invitations/:id/accept; POST /api/invitations/:id/decline | Participant (invitee) | No SRS AT | Tested |
| FR-TEAM-31 | 6.6 (L1586) | A participant may be on teams for different events simultaneously — on a hackathon team and a robotics team at once. | A-17 | Teams | Team, TeamMember / Invitation | POST /api/teams/:id/members; DELETE /api/teams/:id/members/:memberId | Participant (team leader) | AT-TEAM-09 | Tested |
| FR-TEAM-32 | 6.6 (L1588) | A participant must not be on two teams for the same event. | A-17 | Teams | Team, TeamMember / Invitation | POST /api/teams/:id/members; DELETE /api/teams/:id/members/:memberId | Participant (team leader) | AT-TEAM-08 | Tested |
| FR-TEAM-33 | 6.6 (L1590) | A team must not mix NMIMS and external participants. | A-15 | Teams | Team, TeamMember / Invitation | POST /api/teams/:id/members; DELETE /api/teams/:id/members/:memberId | Participant (team leader) | AT-TEAM-06 | Tested |
| FR-TEAM-34 | 6.6 (L1592) | Consequently an all-external team is led by an external participant, and external participants may be team leaders and pay for their own team. | A-16 | Teams | Team, TeamMember / Invitation | POST /api/teams/:id/members; DELETE /api/teams/:id/members/:memberId | Participant (team leader) | AT-TEAM-07 | Pending |
| FR-TEAM-35 | 6.6 (L1594) | Only the team leader must be able to add or remove members. | A-18 | Teams | Team, TeamMember / Invitation | POST /api/teams/:id/members; DELETE /api/teams/:id/members/:memberId | Participant (team leader) | AT-TEAM-12 | Tested |
| FR-TEAM-36 | 6.6 (L1596) | A team member cannot leave a team voluntarily. | A-18 | Teams | Team, TeamMember / Invitation | None (no leave-team endpoint) | Participant (team leader) | AT-TEAM-11 | Tested |
| FR-TEAM-37 | 6.6 (L1598) | Removal of a member must notify them by email. | — | Teams | Team, TeamMember / Invitation | POST /api/teams/:id/members; DELETE /api/teams/:id/members/:memberId | Participant (team leader) | AT-TEAM-13 | Tested |
| FR-TEAM-38 | 6.6 (L1600) | The leader must not be removable. | — | Teams | Team, TeamMember / Invitation | POST /api/teams/:id/members; DELETE /api/teams/:id/members/:memberId | Participant (team leader) | AT-TEAM-14 | Tested |
| FR-TEAM-39 | 6.6 (L1602) | Team size must remain within the event's configured minimum and maximum at all times. | — | Teams | Team, TeamMember / Invitation | POST /api/teams/:id/members; DELETE /api/teams/:id/members/:memberId | Participant (team leader) | AT-TEAM-15 | Tested |
| FR-TEAM-40 | 6.7 (L1606) | Admin must set a roster lock timestamp per event (§4.3). | A-19; B-08 (unconfirmed) | Teams | Team (locked_at), Registration (VOID), RegisterableEvent (roster lock) | PROPOSED: event CRUD (TB-36) | Admin | No SRS AT | Partial |
| FR-TEAM-41 | 6.7 (L1608) | Until roster lock, the leader may freely add members, remove members and replace a member who declined or was removed. | A-19 | Teams | Team (locked_at), Registration (VOID), RegisterableEvent (roster lock) | — (scheduled roster-lock job); DELETE /api/teams/:id/members/:memberId refused after lock | System; Admin may intervene with a reason | No SRS AT | Pending |
| FR-TEAM-42 | 6.7 (L1610) | At roster lock, the team must freeze. | A-19 | Teams | Team (locked_at), Registration (VOID), RegisterableEvent (roster lock) | — (scheduled roster-lock job); DELETE /api/teams/:id/members/:memberId refused after lock | System; Admin may intervene with a reason | AT-TEAM-16 | Tested |
| FR-TEAM-43 | 6.7 (L1612) | At roster lock, any registration still in `PENDING_TEAM_CONFIRMATION` — because an invitation was never accepted, an account never activated, or the team is below… | A-19 | Teams | Team (locked_at), Registration (VOID), RegisterableEvent (roster lock) | — (scheduled roster-lock job); DELETE /api/teams/:id/members/:memberId refused after lock | System; Admin may intervene with a reason | AT-TEAM-17, AT-TEAM-18 | Tested |
| FR-TEAM-44 | 6.7 (L1614) | A registration becoming `VOID` must: issue no Base Coins; issue no refund of any fee paid; return its place to event capacity; invalidate any issued QR; and notify the… | A-19 | Teams | Team (locked_at), Registration (VOID), RegisterableEvent (roster lock) | — (scheduled roster-lock job); DELETE /api/teams/:id/members/:memberId refused after lock | System; Admin may intervene with a reason | AT-TEAM-17 | Tested |
| FR-TEAM-45 | 6.7 (L1618) | The Admin Portal must provide a pre-lock report of every registration at risk of voiding — teams with outstanding invitations, inactive member accounts, or sizes below… | — | Teams | Team (locked_at), Registration (VOID), RegisterableEvent (roster lock) | GET /api/admin/events/:id/teams/at-risk | Admin; Event Coord (S) | AT-TEAM-19 | Tested |
| FR-TEAM-46 | 6.8 (L1622) | The team leader pays the entire event fee for the team. | A-20 | Teams | RegistrationOrder (payer_account_id), Payment | POST /api/payments/initiate | Participant (team leader) | AT-TEAM-20 | Pending |
| FR-TEAM-47 | 6.8 (L1624) | How members reimburse their leader is outside the system. | — | Teams | RegistrationOrder (payer_account_id), Payment | POST /api/payments/initiate | Participant (team leader) | No SRS AT | Pending |
| FR-TEAM-48 | 6.8 (L1626) | Payment may be made while invitations are still outstanding. | — | Teams | RegistrationOrder (payer_account_id), Payment | POST /api/payments/initiate | Participant (team leader) | No SRS AT | Pending |
| FR-TEAM-49 | 6.8 (L1628) | Where a paid registration later becomes `VOID` or is cancelled, no refund is issued (FR-REG-34, FR-TEAM-44). | — | Teams | RegistrationOrder (payer_account_id), Payment | POST /api/payments/initiate | Participant (team leader) | No SRS AT | Tested |
| FR-TEAM-50 | 6.9 (L1632) | A participant must be able to edit their own profile. | — | Identity & Accounts | Account, EmailOtp (EMAIL_CHANGE); PROPOSED: PendingProfileChange (TB-29) | PATCH /api/auth/profile | Participant (own) | AT-ACC-15 | Tested |
| FR-TEAM-51 | 6.9 (L1634) | A profile change that would break an event's eligibility rule for a registration already `CONFIRMED` must be flagged for Admin review rather than silently invalidating… | — | Identity & Accounts | Registration; RegistrationReviewFlag | GET /api/admin/registrations/review-flags; POST /api/admin/registrations/review-flags/:ref/resolve | System flags; Admin reviews | No SRS AT | Tested |
| FR-TEAM-52 | 6.9 (L1636) | Name, campus, programme and year changes must propagate to team rosters and staff lookups immediately, and must be audited. | — | Identity & Accounts | Account, EmailOtp (EMAIL_CHANGE); PROPOSED: PendingProfileChange (TB-29) | PATCH /api/auth/profile | Participant (own) | No SRS AT | Tested |

### §7 SideQuest and Typing Quest

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-SQ-1 | 7.1 (L1652) | The system must not assume that scoring or anti-cheat is automated. | — | SideQuest | Attempt, ResultFile | POST /api/staff/sidequest/results/import | Staff | AT-SQ-25 | Tested |
| FR-SQ-2 | 7.1 (L1654) | SideQuest is itself a Registerable Event (§4.2), configured by Admin like any other. | A-25; B-09 (unconfirmed) | SideQuest | RegisterableEvent (requires SideQuest linkage), Registration | POST /api/registrations | Participant (registration); Admin (configuration) | No SRS AT | Tested |
| FR-SQ-3 | 7.1 (L1656) | The external typing platform is responsible for calculating the result. | A-31 | SideQuest | Attempt, ResultFile | POST /api/staff/sidequest/results/import | Staff | No SRS AT | Pending |
| FR-SQ-3a | 7.1 (L1658) | The external platform is not fixed by this document and may be selected later. | A-67 | SideQuest | Attempt, ResultFile | POST /api/staff/sidequest/results/import | Staff | AT-SQ-47 | Partial |
| FR-SQ-3b | 7.1 (L1660) | Excel file upload is mandatory for the first implementation. | A-67 | SideQuest | Attempt, ResultFile | POST /api/staff/sidequest/results/import | Staff | AT-SQ-50 | Pending |
| FR-SQ-3c | 7.1 (L1662) | The import pipeline must be built so that its input source is replaceable — a future platform API pull substituting for file upload must not require redesigning… | A-67 | SideQuest | Attempt, ResultFile | POST /api/staff/sidequest/results/import | Staff | AT-SQ-48 | Pending |
| FR-SQ-3d | 7.1 (L1664) | Imported results must carry the fields leaderboard ranking depends on (FR-SQ-62), so that any chosen platform's export can drive the boards without a schema change. | — | SideQuest | Attempt, ResultFile | POST /api/staff/sidequest/results/import | Staff | AT-SQ-49 | Tested |
| FR-SQ-4 | 7.2 (L1668) | The SideQuest operating window must be Admin-configurable and must be editable by the SideQuest Manager. | A-36 | SideQuest | PROPOSED: FestivalDay operating window (TB-03) | PROPOSED: SideQuest configuration endpoints (TB-36); POST /api/staff/sidequest/attempts | Admin; SQ Mgr (§2.4 Configure operating window) | No SRS AT | Tested |
| FR-SQ-5 | 7.2 (L1670) | The window must be configurable per festival day, so lab hours can differ from one day to the next. | A-36 | SideQuest | PROPOSED: FestivalDay operating window (TB-03) | PROPOSED: SideQuest configuration endpoints (TB-36); POST /api/staff/sidequest/attempts | Admin; SQ Mgr (§2.4 Configure operating window) | AT-SQ-10 | Tested |
| FR-SQ-6 | 7.2 (L1674) | Outside the configured window, the system must refuse to start new attempts. | — | SideQuest | PROPOSED: FestivalDay operating window (TB-03) | PROPOSED: SideQuest configuration endpoints (TB-36); POST /api/staff/sidequest/attempts | Admin; SQ Mgr (§2.4 Configure operating window) | AT-SQ-08, AT-SQ-09 | Tested |
| FR-SQ-7 | 7.3 (L1678) | The default daily attempt limit must be one attempt per participant per day, and must be Admin-configurable. | — | SideQuest | Attempt; PROPOSED: AttemptLimitRule (TB-21) | POST /api/staff/sidequest/checkin; POST /api/staff/sidequest/attempts | Admin; SQ Mgr (A) (§2.4 Configure attempt limits) | AT-SQ-01, AT-SQ-02 | Tested |
| FR-SQ-8 | 7.3 (L1680) | Attempt limits must be configurable along each of these dimensions: | — | SideQuest | Attempt; PROPOSED: AttemptLimitRule (TB-21) | POST /api/staff/sidequest/checkin; POST /api/staff/sidequest/attempts | Admin; SQ Mgr (A) (§2.4 Configure attempt limits) | No SRS AT | Tested |
| FR-SQ-9 | 7.3 (L1690) | Where limits from several dimensions apply, the most restrictive governs. | — | SideQuest | Attempt; PROPOSED: AttemptLimitRule (TB-21) | POST /api/staff/sidequest/checkin; POST /api/staff/sidequest/attempts | Admin; SQ Mgr (A) (§2.4 Configure attempt limits) | AT-SQ-06 | Tested |
| FR-SQ-10 | 7.3 (L1692) | A participant-specific override must require a mandatory reason and must be audited with the granting staff member's identity. | — | SideQuest | Attempt; PROPOSED: AttemptLimitRule (TB-21) | POST /api/staff/sidequest/checkin; POST /api/staff/sidequest/attempts | Admin or SQ Mgr, with mandatory reason | AT-SQ-07 | Tested |
| FR-SQ-11 | 7.3 (L1694) | The attempt-limit check must be performed at check-in, before a terminal is assigned, and again inside the transaction that starts the attempt. | — | SideQuest | Attempt; PROPOSED: AttemptLimitRule (TB-21) | POST /api/staff/sidequest/checkin; POST /api/staff/sidequest/attempts | Admin; SQ Mgr (A) (§2.4 Configure attempt limits) | No SRS AT | Tested |
| FR-SQ-12 | 7.3 (L1696) | "Day" must be evaluated in Asia/Kolkata (IST) and must align to the festival day boundaries Admin configures, not to UTC midnight. | B-14 (unconfirmed) | SideQuest | Attempt (festival_day) | POST /api/staff/sidequest/checkin; POST /api/staff/sidequest/attempts | System | AT-SQ-36 | Tested |
| FR-SQ-13 | 7.4 (L1700) | A Proctor, SideQuest Manager or Event Coordinator must be able to check a participant in by: | — | SideQuest | Attempt, Registration, AuditLog | POST /api/staff/sidequest/checkin | PROCTOR, SQ Mgr, Event Coord | No SRS AT | Tested |
| FR-SQ-14 | 7.4 (L1706) | On check-in the system must display: | — | SideQuest | Attempt, Registration, AuditLog | POST /api/staff/sidequest/checkin | PROCTOR, SQ Mgr, Event Coord | AT-SQ-03 | Tested |
| FR-SQ-15 | 7.4 (L1720) | Where the participant has reached their limit, the system must block a new attempt and say which limit was reached. | — | SideQuest | Attempt, Registration, AuditLog | POST /api/staff/sidequest/checkin | PROCTOR, SQ Mgr, Event Coord | AT-SQ-01 | Tested |
| FR-SQ-16 | 7.4 (L1722) | Where the participant has no `CONFIRMED` SideQuest registration, or is ineligible, or is `SUSPENDED`, check-in must be refused with the reason. | — | SideQuest | Attempt, Registration, AuditLog | POST /api/staff/sidequest/checkin | PROCTOR, SQ Mgr, Event Coord | AT-SQ-04, AT-SQ-05 | Partial |
| FR-SQ-17 | 7.4 (L1724) | Every check-in, QR scan and lookup must be audited (FR-AUD-1), whether it succeeded or was refused. | — | SideQuest | Attempt, Registration, AuditLog | POST /api/staff/sidequest/checkin | PROCTOR, SQ Mgr, Event Coord | No SRS AT | Tested |
| FR-SQ-18 | 7.5 (L1728) | The Proctor, SideQuest Manager or Event Coordinator must assign the participant to a specific terminal before the attempt starts. | — | SideQuest | Attempt; PROPOSED: Terminal, LabSession (TB-18, TB-19) | POST /api/staff/sidequest/attempts | Admin, SQ Mgr, PROCTOR (§2.4 Start an attempt / Assign a terminal) | No SRS AT | Tested |
| FR-SQ-19 | 7.5 (L1730) | Admin or SideQuest Manager must be able to maintain the list of lab terminals, each with an identifier and status (available, occupied, out of service). | — | SideQuest | Attempt; PROPOSED: Terminal, LabSession (TB-18, TB-19) | PROPOSED: terminal CRUD (TB-36) | Admin, SQ Mgr | No SRS AT | Tested |
| FR-SQ-20 | 7.5 (L1732) | On attempt start the system must record: | — | SideQuest | Attempt; PROPOSED: Terminal, LabSession (TB-18, TB-19) | POST /api/staff/sidequest/attempts | Admin, SQ Mgr, PROCTOR (§2.4 Start an attempt / Assign a terminal) | AT-SQ-11 | Tested |
| FR-SQ-21 | 7.5 (L1746) | The participant must complete the attempt on the assigned terminal. | — | SideQuest | Attempt; PROPOSED: Terminal, LabSession (TB-18, TB-19) | POST /api/staff/sidequest/attempts | Admin, SQ Mgr, PROCTOR (§2.4 Start an attempt / Assign a terminal) | AT-SQ-12 | Tested |
| FR-SQ-22 | 7.5 (L1748) | A terminal must not host two concurrent in-progress attempts. | — | SideQuest | Attempt; PROPOSED: Terminal, LabSession (TB-18, TB-19) | POST /api/staff/sidequest/attempts | Admin, SQ Mgr, PROCTOR (§2.4 Start an attempt / Assign a terminal) | AT-SQ-13 | Tested |
| FR-SQ-23 | 7.5 (L1750) | The attempt enters state `STARTED`, then `RESULT_PENDING` once the participant finishes at the terminal and the result file is awaited. | — | SideQuest | Attempt; PROPOSED: Terminal, LabSession (TB-18, TB-19) | POST /api/staff/sidequest/attempts | Admin, SQ Mgr, PROCTOR (§2.4 Start an attempt / Assign a terminal) | No SRS AT | Tested |
| FR-SQ-24 | 7.6 (L1754) | The Typing Quest must support difficulty tiers. | A-33 | SideQuest | Attempt (difficulty_tier); PROPOSED: QuestTier (TB-22) | PROPOSED: SideQuest configuration endpoints (TB-36) | Admin, SQ Mgr (§2.4 Configure SideQuest activities) | No SRS AT | Tested |
| FR-SQ-25 | 7.6 (L1756) | Each tier must carry its own configurable coin reward, and may carry its own attempt limit (FR-SQ-8). | — | SideQuest | Attempt (difficulty_tier); PROPOSED: QuestTier (TB-22) | PROPOSED: SideQuest configuration endpoints (TB-36) | Admin, SQ Mgr (§2.4 Configure SideQuest activities) | No SRS AT | Tested |
| FR-SQ-26 | 7.6 (L1758) | The tier attempted must be recorded on the attempt and must be carried in the imported result data, so that a result cannot be credited against the wrong tier's reward. | — | SideQuest | Attempt (difficulty_tier); PROPOSED: QuestTier (TB-22) | PROPOSED: SideQuest configuration endpoints (TB-36) | Admin, SQ Mgr (§2.4 Configure SideQuest activities) | AT-SQ-20 | Tested |
| FR-SQ-27 | 7.6 (L1760) | Tiers are played on the external platform. | — | SideQuest | Attempt (difficulty_tier); PROPOSED: QuestTier (TB-22) | PROPOSED: SideQuest configuration endpoints (TB-36) | Admin, SQ Mgr (§2.4 Configure SideQuest activities) | No SRS AT | Pending |
| FR-SQ-28 | 7.7 (L1764) | Within an Admin-configurable window after completion (recommended 5–10 minutes), the result file must be uploaded by a SideQuest Manager, Event Coordinator, or Proctor. | — | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | No SRS AT | Tested |
| FR-SQ-29 | 7.7 (L1766) | Participants must not be able to upload their own results. | A-32 | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | AT-SQ-14 | Tested |
| FR-SQ-28a | 7.7.0 (L1772) | For v1 the result pipeline must be exactly this, and must not assume any automated feed: | A-72 | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | No SRS AT | Pending |
| FR-SQ-28b | 7.7.0 (L1783) | Step 2 is manual by design in v1. | A-72 | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | No SRS AT | Pending |
| FR-SQ-28c | 7.7.0 (L1785) | Step 5 must occur on import, from the stored result, so rankings are available before review completes. | A-72; A-77; B-51 (unconfirmed) | SideQuest | Attempt; PROPOSED: LeaderboardStanding (TB-23) | POST /api/staff/sidequest/results/import; GET /api/sidequest/leaderboard?day= | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | No SRS AT | Pending |
| FR-SQ-30 | 7.7.0 (L1787) | The uploaded file must contain, at minimum, these fields: | A-73 | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | No SRS AT | Pending |
| FR-SQ-30a | 7.7.0 (L1802) | The following may additionally be carried where the chosen platform supplies them, and must be stored when present: score, typing speed, error count, and the external… | B-50 (unconfirmed) | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | No SRS AT | Pending |
| FR-SQ-30b | 7.7.0 (L1804) | A file missing any minimum required field must be rejected with that field named. | — | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | No SRS AT | Pending |
| FR-SQ-30c | 7.7.0 (L1806) | The original uploaded Excel file must be stored immutably for audit and linked to every attempt it produced (FR-SQ-33). | — | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | No SRS AT | Pending |
| FR-SQ-31 | 7.7.0 (L1826) | Identity matching must not rely on participant name alone. | — | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | AT-SQ-15, AT-SQ-16 | Tested |
| FR-SQ-32 | 7.7.0 (L1828) | The import must support a file containing multiple rows, matching each row to its attempt independently, and must report a per-row outcome so a partial import is… | — | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | AT-SQ-18 | Tested |
| FR-SQ-33 | 7.7.0 (L1830) | The raw uploaded file must be retained immutably and linked to every attempt it produced, so a reviewer can see exactly what was submitted. | — | SideQuest | ResultFile, Attempt | POST /api/staff/sidequest/results/import | SQ Mgr, Event Coord (S), PROCTOR (§2.4 Upload results); never Participant | AT-SQ-19 | Tested |
| FR-SQ-35a | 7.7.1 (L1836) | The system must resolve imported rows to attempts by an operator-recorded external identity, captured at attempt start. | B-24 (unconfirmed) | SideQuest | Attempt; PROPOSED: ExternalHandleMapping (TB-20) | POST /api/staff/sidequest/attempts; POST /api/staff/sidequest/results/import | PROCTOR, SQ Mgr | No SRS AT | Tested |
| FR-SQ-35b | 7.7.1 (L1838) | The import must join each result row to an attempt on the triple: external handle + session + attempt date. | B-24 (unconfirmed) | SideQuest | Attempt; PROPOSED: ExternalHandleMapping (TB-20) | POST /api/staff/sidequest/attempts; POST /api/staff/sidequest/results/import | PROCTOR, SQ Mgr | No SRS AT | Tested |
| FR-SQ-35c | 7.7.1 (L1840) | Admin and SideQuest Manager must be able to maintain a persistent mapping of participant to external platform handle, so a returning participant's handle is pre-filled… | B-24 (unconfirmed) | SideQuest | Attempt; PROPOSED: ExternalHandleMapping (TB-20) | PROPOSED: handle mapping endpoints (TB-36) | Admin, SQ Mgr | AT-SQ-42 | Tested |
| FR-SQ-35d | 7.7.1 (L1842) | A result row whose external handle matches no attempt in the session must be reported as unmatched and must be resolvable by a SideQuest Manager, who may manually bind… | B-24 (unconfirmed) | SideQuest | Attempt; PROPOSED: ExternalHandleMapping (TB-20) | PROPOSED: manual bind action (TB-36) | SQ Mgr, with mandatory reason | AT-SQ-40 | Tested |
| FR-SQ-35e | 7.7.1 (L1844) | The system must not fall back to matching on participant name (FR-SQ-31), even where an external handle is missing. | B-24 (unconfirmed) | SideQuest | Attempt; PROPOSED: ExternalHandleMapping (TB-20) | POST /api/staff/sidequest/attempts; POST /api/staff/sidequest/results/import | PROCTOR, SQ Mgr | AT-SQ-41 | Tested |
| FR-SQ-34 | 7.7.2 (L1850) | The system must record, and the Admin Portal must display, the following known limitation: because results are produced by external software and arrive as a file, the… | B-16 (unconfirmed) | SideQuest | ResultFile | Admin Portal display (limitation notice) | Staff | No SRS AT | Tested |
| FR-SQ-35 | 7.7.2 (L1852) | Where the external platform exposes a result API, the system should be able to replace file import with a direct API pull without redesigning the attempt, review or… | B-16 (unconfirmed) | SideQuest | ResultFile | POST /api/staff/sidequest/results/import (input source replaceable) | — | AT-SQ-48 | Pending |
| FR-SQ-36 | 7.8 (L1858) | On import the system must validate: | — | SideQuest | Attempt, ResultFile | POST /api/staff/sidequest/results/import | System validation | AT-SQ-20 | Tested |
| FR-SQ-37 | 7.8 (L1874) | A failed validation must place the submission in `REJECTED` or `REVIEW_REQUIRED` according to the failure, and must record which check failed. | — | SideQuest | Attempt, ResultFile | POST /api/staff/sidequest/results/import | System validation | No SRS AT | Pending |
| FR-SQ-38 | 7.8 (L1876) | A terminal mismatch must never auto-reject or auto-approve. | — | SideQuest | Attempt, ResultFile | POST /api/staff/sidequest/results/import | System validation | AT-SQ-12 | Tested |
| FR-SQ-39 | 7.8.2 (L1915) | Proctors and Event Coordinators must be able to report observing: | — | SideQuest | ProctorFlag, Attempt | POST /api/staff/sidequest/attempts/:id/flag; POST /api/staff/sidequest/attempts/:id/review | PROCTOR, Event Coord (flag); SQ Mgr or SIDEQUEST_REVIEW (review) | No SRS AT | Tested |
| FR-SQ-40 | 7.8.2 (L1927) | On flagging, the system must: set the attempt `FLAGGED`; require a reason; permit optional evidence upload; withhold any reward; and route the attempt to the SideQuest… | — | SideQuest | ProctorFlag, Attempt | POST /api/staff/sidequest/attempts/:id/flag; POST /api/staff/sidequest/attempts/:id/review | PROCTOR, Event Coord (flag); SQ Mgr or SIDEQUEST_REVIEW (review) | AT-SQ-22 | Tested |
| FR-SQ-41 | 7.8.2 (L1929) | A reviewer must be able to attach: notes, a reason code, evidence, a supporting file, terminal information and observed behaviour. | — | SideQuest | ProctorFlag, Attempt | POST /api/staff/sidequest/attempts/:id/flag; POST /api/staff/sidequest/attempts/:id/review | PROCTOR, Event Coord (flag); SQ Mgr or SIDEQUEST_REVIEW (review) | No SRS AT | Tested |
| FR-SQ-42 | 7.8.2 (L1931) | The reviewing SideQuest Manager or Event Coordinator may: approve, reject, disqualify, or escalate to Admin. | — | SideQuest | ProctorFlag, Attempt | POST /api/staff/sidequest/attempts/:id/flag; POST /api/staff/sidequest/attempts/:id/review | PROCTOR, Event Coord (flag); SQ Mgr or SIDEQUEST_REVIEW (review) | No SRS AT | Tested |
| FR-SQ-43 | 7.8.2 (L1933) | A Proctor must not be able to issue or remove coins, directly or indirectly (FR-RBAC-11, §2.3). | — | SideQuest | ProctorFlag, Attempt | None (no coin endpoint reachable with PROCTOR) | PROCTOR denied | AT-RBAC-07 | Tested |
| FR-SQ-44 | 7.8.3 (L1937) | An unresolved flagged attempt must never be automatically rewarded. | A-37 | SideQuest | Attempt, ProctorFlag | POST /api/staff/sidequest/attempts/:id/force-settle; POST /api/staff/sidequest/days/:day/settle | Admin (force-settle, §2.4) | AT-SQ-23 | Tested |
| FR-SQ-45 | 7.8.3 (L1939) | Daily settlement (§7.11) must be blocked while unresolved flagged attempts exist for that day. | — | SideQuest | Attempt, ProctorFlag | POST /api/staff/sidequest/attempts/:id/force-settle; POST /api/staff/sidequest/days/:day/settle | Admin (force-settle, §2.4) | AT-SQ-23 | Tested |
| FR-SQ-46 | 7.8.3 (L1941) | Admin must be able to force-settle an unresolved flagged attempt as approved or denied, with a mandatory reason and a full audit record. | A-37 | SideQuest | Attempt, ProctorFlag | POST /api/staff/sidequest/attempts/:id/force-settle; POST /api/staff/sidequest/days/:day/settle | Admin (force-settle, §2.4) | AT-SQ-24 | Tested |
| FR-SQ-47 | 7.8.4 (L1945) | A Proctor must be able to report suspicious behaviour after coins have been credited. | A-38 | SideQuest | ProctorFlag (is_post_reward), LedgerEntry; PROPOSED: ReversalRequest (TB-15) | POST /api/staff/sidequest/attempts/:id/flag; POST /api/admin/coins/adjustments/:id/approve | PROCTOR (flag); Admin authorises reversal | AT-SQ-26 | Tested |
| FR-SQ-48 | 7.8.4 (L1947) | A post-hoc flag must: | A-38 | SideQuest | ProctorFlag (is_post_reward), LedgerEntry; PROPOSED: ReversalRequest (TB-15) | POST /api/staff/sidequest/attempts/:id/flag; POST /api/admin/coins/adjustments/:id/approve | PROCTOR (flag); Admin authorises reversal | AT-SQ-26, AT-SQ-27 | Tested |
| FR-SQ-49 | 7.8.4 (L1956) | The original transaction must never be deleted or edited, whatever the outcome of the review. | A-38 | SideQuest | ProctorFlag (is_post_reward), LedgerEntry; PROPOSED: ReversalRequest (TB-15) | POST /api/staff/sidequest/attempts/:id/flag; POST /api/admin/coins/adjustments/:id/approve | PROCTOR (flag); Admin authorises reversal | AT-SQ-27 | Tested |
| FR-SQ-50 | 7.9 (L1962) | Where an attempt is approved and no unresolved flag exists, the system must, in one transaction: | — | SideQuest | LedgerEntry (QUEST_REWARD), Attempt | POST /api/staff/sidequest/attempts/:id/review | System (consequence of approval) | AT-SQ-21 | Tested |
| FR-SQ-51 | 7.9 (L1970) | The first approved SideQuest completion must earn the configured first-completion reward, once only per participant for the whole festival — not once per day. | A-69 | SideQuest | LedgerEntry (QUEST_REWARD), Attempt | POST /api/staff/sidequest/attempts/:id/review | System (consequence of approval) | AT-SQ-28, AT-SQ-39, AT-SQ-39a | Tested |
| FR-SQ-51d | 7.9 (L1981) | The first-completion reward and the tier reward must be written as two separate ledger entries sharing one correlation ID, each with its own idempotency key, so that the… | A-69; B-40 (unconfirmed) | SideQuest | LedgerEntry (QUEST_REWARD), Attempt | POST /api/staff/sidequest/attempts/:id/review | System (consequence of approval) | AT-SQ-39a | Tested |
| FR-SQ-51e | 7.9 (L1983) | The first-completion reward must be issued exactly once per participant across the whole festival, enforced by an idempotency key constructed on the participant alone —… | A-69 | SideQuest | LedgerEntry (QUEST_REWARD), Attempt | POST /api/staff/sidequest/attempts/:id/review | System (consequence of approval) | AT-SQ-39 | Tested |
| FR-SQ-51a | 7.9.1 (L1987) | A SideQuest attempt passes when it reaches state `APPROVED` and, where Admin has configured a performance threshold for that quest and tier, the result meets it. | B-22 (unconfirmed) | SideQuest | LedgerEntry (QUEST_REWARD), Attempt | POST /api/staff/sidequest/attempts/:id/review | System (consequence of approval) | AT-SQ-37 | Tested |
| FR-SQ-51b | 7.9.1 (L1989) | Admin and SideQuest Manager must be able to configure an optional performance threshold per quest and tier — minimum score, minimum speed, minimum accuracy, or any… | B-22 (unconfirmed) | SideQuest | PROPOSED: PassThreshold (TB-22) | PROPOSED: SideQuest configuration endpoints (TB-36) | Admin, SQ Mgr | No SRS AT | Pending |
| FR-SQ-51c | 7.9.1 (L1991) | A result that fails a configured threshold must reach `REJECTED` with the unmet threshold named, and must earn no reward. | B-22 (unconfirmed) | SideQuest | LedgerEntry (QUEST_REWARD), Attempt | POST /api/staff/sidequest/attempts/:id/review | System (consequence of approval) | AT-SQ-38 | Tested |
| FR-SQ-52 | 7.9.1 (L1995) | A reward must not be issued twice for the same approved attempt. | — | SideQuest | LedgerEntry (QUEST_REWARD), Attempt | POST /api/staff/sidequest/attempts/:id/review | System (consequence of approval) | AT-SQ-17, AT-SQ-21 | Tested |
| FR-SQ-53 | 7.9.1 (L1997) | The SideQuest Manager must not credit coins directly. | — | SideQuest | LedgerEntry (QUEST_REWARD), Attempt | None (no direct-credit endpoint for SQ Mgr) | SQ Mgr denied | AT-RBAC-06 | Tested |
| FR-SQ-54 | 7.10 (L2001) | The Mystery Quest is part of SideQuest and is in scope for v1. | A-34; A-64 | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | No SRS AT | Pending |
| FR-SQ-54a | 7.10 (L2003) | The Mystery Quest must support its own difficulty level, independent of the Typing Quest's tiers — for example Easy, Medium, or Level 2. | A-64 | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | AT-SQ-35a | Partial |
| FR-SQ-55 | 7.10 (L2005) | Admin and SideQuest Manager must be able to configure, per festival day: | — | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | AT-SQ-33 | Partial |
| FR-SQ-55a | 7.10 (L2021) | The system must support each of the following Mystery Quest activity kinds, because the verification path differs for each: | A-64 | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | AT-SQ-35e | Partial |
| FR-SQ-55b | 7.10.1 (L2035) | Each Mystery Quest configuration must declare its verification method: `IN_SYSTEM` (automatic, such as a checked answer), `STAFF_VERIFIED`, or `FILE_IMPORT`. | A-64 | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | AT-SQ-35e | Pending |
| FR-SQ-55c | 7.10.1 (L2037) | `IN_SYSTEM` verification must still produce an attempt record and must still be reversible and auditable like any other attempt. | — | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | AT-SQ-35b | Tested |
| FR-SQ-55d | 7.10.1 (L2039) | `STAFF_VERIFIED` and `FILE_IMPORT` methods must follow the same proctoring, flagging and review rules as the Typing Quest (§7.8), including that a clean result does not… | — | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | AT-SQ-35c | Tested |
| FR-SQ-56 | 7.10.1 (L2041) | Coin Manager may propose Mystery Quest definitions, and SideQuest Manager may create and maintain them. | A-64 | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | AT-SQ-35 | Tested |
| FR-SQ-56a | 7.10.1 (L2043) | An unapproved Mystery Quest configuration must not be offered to participants, however it is scheduled. | — | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | AT-SQ-35, AT-SQ-51 | Tested |
| FR-SQ-56b | 7.10.1 (L2045) | Mystery Quest configurations must be versioned, and every attempt must record the version in force when it was made (FR-CFG-15), so a later edit cannot change the terms… | — | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | AT-SQ-35d, AT-SQ-52 | Partial |
| FR-SQ-57 | 7.10.1 (L2047) | Mystery Quest attempts must use the same attempt state machine (§7.8.1), the same proctoring and review rules where staff verification applies, and the same reward path… | — | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | No SRS AT | Tested |
| FR-SQ-58 | 7.10.1 (L2049) | The Mystery Quest is described to participants as a fresh daily task. | — | SideQuest | MysteryQuestConfig, MysteryQuestConfigVersion, Attempt | GET/POST /api/admin/sidequest/mystery/levels; GET/POST /api/admin/sidequest/mystery; GET/PATCH /api/admin/sidequest/mystery/:ref; POST /api/admin/sidequest/mystery/:ref/submit · /approve · /reject · /activate · /retire; POST /api/staff/sidequest/mystery/verify; POST /api/staff/sidequest/mystery/:ref/import; GET /api/sidequest/mystery/today; POST /api/sidequest/mystery/answer · /photo | Coin Mgr (own DRAFT) / SQ Mgr / Admin author; Admin approves/rejects; SQ Mgr / Admin activate/retire; PROCTOR / SIDEQUEST_REVIEW verify; Participant plays | AT-SQ-34 | Partial |
| FR-SQ-59 | 7.11 (L2053) | The system must maintain a daily leaderboard per SideQuest activity and difficulty tier. | A-35 | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | No SRS AT | Tested |
| FR-SQ-60 | 7.11 (L2055) | Each day's leaderboard must be isolated to that day. | A-35 | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | AT-SQ-30 | Tested |
| FR-SQ-61 | 7.11 (L2057) | Only attempts in state `APPROVED` or `REWARDED` must appear on a leaderboard. | — | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | AT-SQ-31 | Tested |
| FR-SQ-62 | 7.11 (L2059) | Leaderboard ranking must use this order: | A-74 | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | AT-SQ-49 | Tested |
| FR-SQ-62a | 7.11 (L2067) | Accuracy must be the primary ranking field and time taken must be the first tie-breaker. | A-74 | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | No SRS AT | Tested |
| FR-SQ-62b | 7.11 (L2069) | Admin must be able to configure how a tie surviving both is resolved — for example by earlier submission time, by a shared rank, or by a named additional field where the… | A-74 | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | No SRS AT | Tested |
| FR-SQ-62c | 7.11 (L2071) | Because accuracy and time taken are the ranking basis, both are minimum required import fields (FR-SQ-30). | — | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | No SRS AT | Pending |
| FR-SQ-63 | 7.11 (L2073) | A day's leaderboard must be settled at end of day. | — | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | No SRS AT | Tested |
| FR-SQ-59a | 7.11 (L2075) | Leaderboard results must be calculable per festival day, per SideQuest activity, and per difficulty tier, in that nesting: | — | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | No SRS AT | Pending |
| FR-SQ-63a | 7.11 (L2085) | Admin must be able to configure, per board: | B-25 (unconfirmed) | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | PROPOSED: leaderboard configuration endpoints (TB-36) | Admin | AT-SQ-43, AT-SQ-44, AT-SQ-45 | Tested |
| FR-SQ-63b | 7.11 (L2099) | Where no reward table is configured for a board, settlement must finalise the standings and issue no coins. | B-25 (unconfirmed) | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | AT-SQ-43 | Tested |
| FR-SQ-64 | 7.11 (L2103) | On settlement, the system must finalise the standings, issue any configured leaderboard rewards as `LEADERBOARD_REWARD` ledger entries, and mark the day closed. | — | SideQuest | LedgerEntry (LEADERBOARD_REWARD); PROPOSED: LeaderboardBoard (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | No SRS AT | Tested |
| FR-SQ-64a | 7.11 (L2105) | Leaderboard rewards must use the dedicated `LEADERBOARD_REWARD` transaction type, not `QUEST_REWARD` and not `WINNER_REWARD`, so that leaderboard payouts are separable… | A-63 | SideQuest | LedgerEntry (LEADERBOARD_REWARD) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | AT-SQ-45a, AT-SQ-45e | Tested |
| FR-SQ-64b | 7.11 (L2107) | Each `LEADERBOARD_REWARD` entry must carry: participant, festival day, activity, tier, rank achieved, the reward configuration version, and an idempotency key… | — | SideQuest | LedgerEntry (LEADERBOARD_REWARD); PROPOSED: LeaderboardBoard (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | AT-SQ-45b, AT-SQ-45d | Tested |
| FR-SQ-64c | 7.11 (L2109) | Leaderboard rewards must be issued after the day closes and every flagged attempt for that day is resolved or force-settled (FR-SQ-45, FR-SQ-46). | — | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | AT-SQ-45c | Tested |
| FR-SQ-65 | 7.11 (L2111) | Where an attempt is reversed after its day has settled (§7.8.4), the settled leaderboard must remain as published, and the correction must be recorded as an amendment… | — | SideQuest | PROPOSED: LeaderboardAmendment (TB-23) | GET /api/sidequest/leaderboard?day=; POST /api/staff/sidequest/days/:day/settle | Participant (view); SQ Mgr, Admin (settle) | AT-SQ-32 | Tested |
| FR-SQ-66 | 7.11 (L2113) | Participants must be able to view the current day's leaderboard and the settled standings of previous days. | — | SideQuest | Attempt; PROPOSED: LeaderboardBoard, LeaderboardStanding (TB-23) | GET /api/sidequest/leaderboard?day= | Participant | No SRS AT | Tested |

### §8 Challenges and Rewards

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-CHL-1 | 8.2 (L2125) | Challenges must be organised into daily pools. | — | Challenges | ChallengePool, ChallengeDefinition | POST /api/admin/sidequest/pools/:id/submit · /approve; PROPOSED: pool CRUD (TB-36) | Coin Mgr, SQ Mgr create; Admin approves (§2.4) | No SRS AT | Pending |
| FR-CHL-2 | 8.2 (L2127) | Coin Manager and SideQuest Manager may create and maintain challenge pools and propose rewards and deadlines. | — | Challenges | ChallengePool, ChallengeDefinition | POST /api/admin/sidequest/pools/:id/submit · /approve; PROPOSED: pool CRUD (TB-36) | Coin Mgr, SQ Mgr create; Admin approves (§2.4) | No SRS AT | Pending |
| FR-CHL-3 | 8.2 (L2129) | A pool must be approved by Admin before it is activated. | — | Challenges | ChallengePool, ChallengeDefinition | POST /api/admin/sidequest/pools/:id/submit · /approve; PROPOSED: pool CRUD (TB-36) | Coin Mgr, SQ Mgr create; Admin approves (§2.4) | AT-CHL-02, AT-CHL-24 | Pending |
| FR-CHL-4 | 8.2 (L2131) | Pool definitions must be versioned. | — | Challenges | ChallengePool, ChallengeDefinition | POST /api/admin/sidequest/pools/:id/submit · /approve; PROPOSED: pool CRUD (TB-36) | Coin Mgr, SQ Mgr create; Admin approves (§2.4) | AT-CHL-16 | Pending |
| FR-CHL-5 | 8.2 (L2133) | Example pool contents, for illustration only — the actual pool is Admin's to define: | — | Challenges | ChallengePool, ChallengeDefinition | POST /api/admin/sidequest/pools/:id/submit · /approve; PROPOSED: pool CRUD (TB-36) | Coin Mgr, SQ Mgr create; Admin approves (§2.4) | No SRS AT | Pending |
| FR-CHL-6 | 8.3 (L2143) | Each challenge must define: | — | Challenges | ChallengeDefinition | PROPOSED: pool CRUD (TB-36) | Coin Mgr, SQ Mgr; Admin approves | No SRS AT | Pending |
| FR-CHL-7 | 8.4 (L2165) | The acceptance fee must be configurable per challenge or per challenge pool, as a whole-coin amount, through this approval chain: | A-39; A-68 | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | AT-CHL-08a | Pending |
| FR-CHL-7a | 8.4 (L2172) | A fee must not take effect until Admin has approved the pool it belongs to. | A-68 | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | AT-CHL-08a, AT-CHL-23 | Pending |
| FR-CHL-7b | 8.4 (L2174) | Changing a fee on an approved pool must return that pool to `PENDING_APPROVAL`, because the participant-facing terms have changed. | B-41 (unconfirmed) | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | AT-CHL-08b | Pending |
| FR-CHL-7c | 8.4 (L2176) | The acceptance fee must be separate from the final challenge reward. | A-68 | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | AT-CHL-08c | Pending |
| FR-CHL-7d | 8.4 (L2178) | The fee must be a whole number of coins. | A-75 | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | AT-CHL-05c | Pending |
| FR-CHL-7e | 8.4 (L2180) | A zero fee is permitted only where the challenge is explicitly marked free. | A-75 | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | AT-CHL-05, AT-CHL-05a | Pending |
| FR-CHL-7f | 8.4 (L2187) | There is no default fee. A challenge must not reach `APPROVED` unless it either carries `is_free: true`, or carries `is_free: false` with a positive fee. The Admin… | A-75; B-52 (unconfirmed) | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | AT-CHL-05b | Pending |
| FR-CHL-8 | 8.4 (L2191) | Where the fee is non-zero, accepting the challenge must debit it as a `CHALLENGE_ACCEPT_FEE` entry, in the same transaction as the acceptance. | — | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | AT-CHL-06 | Pending |
| FR-CHL-9 | 8.4 (L2193) | Where the participant's available balance is below the fee, acceptance must be refused (FR-LDG-10). | — | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | AT-CHL-07 | Pending |
| FR-CHL-10 | 8.4 (L2195) | The acceptance fee is forfeit and is never refunded in any of these cases: | A-68 | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | AT-CHL-08, AT-CHL-08d | Pending |
| FR-CHL-10a | 8.4 (L2206) | The participant receives the final challenge reward only after every configured requirement is verified (FR-CHL-24). | — | Challenges | ChallengeDefinition (is_free, acceptance_fee), LedgerEntry (CHALLENGE_ACCEPT_FEE) | POST /api/challenges/:id/accept; POST /api/admin/sidequest/pools/:id/approve | SQ Mgr proposes; Admin approves; Participant accepts | No SRS AT | Pending |
| FR-CHL-11 | 8.5 (L2212) | A challenge must be assigned to a participant after they complete and pass their first SideQuest of the day (§7.9.1). | — | Challenges | ChallengeAssignment | GET /api/challenges/current | System (assignment) | AT-CHL-03 | Pending |
| FR-CHL-11a | 8.5 (L2214) | Assignment must be triggered only once the attempt has been approved by human review and reached state `APPROVED` (§7.8). | A-61 | Challenges | ChallengeAssignment | GET /api/challenges/current | System (assignment) | AT-CHL-19 | Pending |
| FR-CHL-11b | 8.5 (L2216) | The governing sequence is: | A-61 | Challenges | ChallengeAssignment | GET /api/challenges/current | System (assignment) | AT-CHL-22 | Pending |
| FR-CHL-11c | 8.5 (L2227) | Because approval may occur well after the attempt, challenge deadlines must be stored as absolute timestamps computed relative to the moment of assignment, from… | A-61 | Challenges | ChallengeAssignment | GET /api/challenges/current | System (assignment) | AT-CHL-20 | Pending |
| FR-CHL-11d | 8.5 (L2229) | An Admin-configured offset must be able to extend beyond the end of the festival day on which the attempt was made, where the configuration permits it. | A-61 | Challenges | ChallengeAssignment | GET /api/challenges/current | System (assignment) | AT-CHL-20 | Pending |
| FR-CHL-11e | 8.5 (L2231) | Where a configured offset would extend beyond the end of the festival, the deadline must be clamped to the festival end. | B-38 (unconfirmed) | Challenges | ChallengeAssignment | GET /api/challenges/current | System (assignment) | AT-CHL-21 | Pending |
| FR-CHL-12 | 8.5 (L2235) | The system must select one challenge at random from the active, approved daily pool, filtered to those the participant is eligible for and has not already been assigned. | — | Challenges | ChallengeAssignment | GET /api/challenges/current | System (assignment) | AT-CHL-01 | Pending |
| FR-CHL-13 | 8.5 (L2237) | The system must record, on assignment: the pool version, the random selection, the assignment timestamp, and the challenge's full terms as they stood. | — | Challenges | ChallengeAssignment | GET /api/challenges/current | System (assignment) | AT-CHL-01 | Pending |
| FR-CHL-14 | 8.5 (L2239) | One challenge per participant per day. | B-10 (unconfirmed) | Challenges | ChallengeAssignment | GET /api/challenges/current | System; Admin may raise the allowance | AT-CHL-04 | Pending |
| FR-CHL-15 | 8.5 (L2241) | The participant must receive the challenge with its description, requirements, acceptance deadline and completion deadline. | — | Challenges | ChallengeAssignment | GET /api/challenges/current | System (assignment) | No SRS AT | Pending |
| FR-CHL-16 | 8.6 (L2274) | The participant may accept or reject an assigned challenge. | — | Challenges | ChallengeAssignment, Payment, Registration | POST /api/challenges/:id/accept; POST /api/challenges/:id/reject; POST /api/challenges/:id/evidence | Participant (own) | AT-CHL-11 | Pending |
| FR-CHL-17 | 8.6 (L2276) | Rejection is final for that challenge instance. | — | Challenges | ChallengeAssignment, Payment, Registration | POST /api/challenges/:id/accept; POST /api/challenges/:id/reject; POST /api/challenges/:id/evidence | Participant (own) | AT-CHL-09 | Pending |
| FR-CHL-18 | 8.6 (L2278) | Accepting a challenge does not earn coins. | — | Challenges | ChallengeAssignment, Payment, Registration | POST /api/challenges/:id/accept; POST /api/challenges/:id/reject; POST /api/challenges/:id/evidence | Participant (own) | No SRS AT | Pending |
| FR-CHL-19 | 8.6 (L2280) | Where the challenge requires registration or payment, the participant must complete those requirements before the completion deadline. | — | Challenges | ChallengeAssignment, Payment, Registration | POST /api/challenges/:id/accept; POST /api/challenges/:id/reject; POST /api/challenges/:id/evidence | Participant (own) | No SRS AT | Pending |
| FR-CHL-20 | 8.6 (L2282) | Payment satisfying a challenge must be webhook-confirmed before the deadline (FR-PAY-5). | — | Challenges | ChallengeAssignment, Payment, Registration | POST /api/webhooks/payment | Gateway → System | AT-CHL-12, AT-CHL-13 | Pending |
| FR-CHL-21 | 8.6 (L2291) | A successful payment satisfying a challenge must be linked to both the participant and the challenge assignment. | — | Challenges | ChallengeAssignment, Payment, Registration | POST /api/webhooks/payment | System | AT-CHL-14 | Pending |
| FR-CHL-22 | 8.6 (L2293) | Where the challenge requires evidence, the participant must upload it before the completion deadline, and it must be reviewed by a SideQuest Manager or Event Coordinator… | — | Challenges | ChallengeAssignment, Payment, Registration | POST /api/challenges/:id/accept; POST /api/challenges/:id/reject; POST /api/challenges/:id/evidence | SQ Mgr, Event Coord (review) | AT-CHL-18 | Pending |
| FR-CHL-23 | 8.6 (L2295) | A challenge whose completion deadline passes without all conditions verified must become `FAILED`. | — | Challenges | ChallengeAssignment, Payment, Registration | POST /api/challenges/:id/accept; POST /api/challenges/:id/reject; POST /api/challenges/:id/evidence | System (deadline job) | AT-CHL-17 | Pending |
| FR-CHL-24 | 8.7 (L2299) | A challenge reward must issue only when every configured condition is verified. | — | Challenges | LedgerEntry (CHALLENGE_REWARD), ChallengeAssignment | — | System; reversals need Admin authorisation | No SRS AT | Pending |
| FR-CHL-25 | 8.7 (L2301) | The reward transaction must include: | — | Challenges | LedgerEntry (CHALLENGE_REWARD), ChallengeAssignment | — | System; reversals need Admin authorisation | AT-CHL-15 | Pending |
| FR-CHL-26 | 8.7 (L2315) | A completed challenge must be rewarded exactly once. | — | Challenges | LedgerEntry (CHALLENGE_REWARD), ChallengeAssignment | — | System; reversals need Admin authorisation | AT-CHL-15 | Pending |
| FR-CHL-27 | 8.7 (L2317) | A `REJECTED`, `EXPIRED` or `FAILED` challenge must never later be rewarded, whatever subsequent state changes occur. | — | Challenges | LedgerEntry (CHALLENGE_REWARD), ChallengeAssignment | — | System; reversals need Admin authorisation | AT-CHL-10 | Pending |
| FR-CHL-28 | 8.7 (L2319) | Challenge rewards must be reversible by the same mechanism as any other coin movement — appended linked reversal with authorised approval (§3.3.6). | — | Challenges | LedgerEntry (CHALLENGE_REWARD), ChallengeAssignment | — | System; reversals need Admin authorisation | No SRS AT | Pending |

### §9 Predictions

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-PRD-1 | 9.1 (L2327) | The prediction mechanism specified in Event Coin & Gamification System SRS v1.1 is carried forward into this document unchanged in substance. | A-40 | Predictions | PredictionMarket, Stake | — | — | No SRS AT | Pending |
| FR-PRD-2 | 9.2 (L2333) | Admin must be able to create a prediction market against an event, defining: | — | Predictions | PredictionMarket; PROPOSED: MarketOutcome (TB-27) | PROPOSED: market CRUD (TB-36); GET /api/predictions/markets | Admin | No SRS AT | Partial |
| FR-PRD-3 | 9.2 (L2347) | Only Admin must be able to set or change a prediction bonus. | — | Predictions | PredictionMarket; PROPOSED: MarketOutcome (TB-27) | PROPOSED: market CRUD (TB-36); GET /api/predictions/markets | Admin; Coin Mgr may propose (needs Admin approval) | AT-PRD-13 | Tested |
| FR-PRD-4 | 9.2 (L2349) | A market's bonus basis, once a stake has been placed against it, must not be changed. | — | Predictions | PredictionMarket; PROPOSED: MarketOutcome (TB-27) | PROPOSED: market CRUD (TB-36); GET /api/predictions/markets | Admin | AT-PRD-12 | Tested |
| FR-PRD-5 | 9.3 (L2367) | A market must close automatically at its configured close time, and in any case must be closed before the event it concerns reaches `RESULTS_PENDING`. | — | Predictions | PredictionMarket (state) | — (scheduled close); PROPOSED: market void action (TB-36) | System; Admin (void) | AT-PRD-04 | Partial |
| FR-PRD-6 | 9.3 (L2369) | A market must not be settled before the underlying event reaches `ADMIN_FINALIZED` (§5.9). | — | Predictions | PredictionMarket (state) | — (scheduled close); PROPOSED: market void action (TB-36) | System; Admin (void) | AT-PRD-06 | Tested |
| FR-PRD-7 | 9.3 (L2371) | Admin must be able to void a market — because the event was cancelled, the outcome was ambiguous, or the market was misconfigured. | — | Predictions | PredictionMarket (state) | — (scheduled close); PROPOSED: market void action (TB-36) | System; Admin (void) | AT-PRD-09 | Tested |
| FR-PRD-8 | 9.4 (L2375) | A participant must be able to stake coins on one outcome of an `OPEN` market, within the configured minimum and maximum. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_HOLD) | POST /api/predictions/markets/:id/stake | Participant (own) | No SRS AT | Tested |
| FR-PRD-9 | 9.4 (L2377) | Placing a stake must write a `PREDICTION_HOLD` entry debiting the stake from available balance, in the same transaction as the stake record. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_HOLD) | POST /api/predictions/markets/:id/stake | Participant (own) | AT-PRD-01 | Tested |
| FR-PRD-10 | 9.4 (L2379) | A stake must be refused where the participant's available balance (confirmed minus active holds, FR-LDG-11) is below the stake amount. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_HOLD) | POST /api/predictions/markets/:id/stake | Participant (own) | AT-PRD-02 | Tested |
| FR-PRD-11 | 9.4 (L2381) | The per-participant maximum must be enforced as a total across all stakes by that participant on that market, not per individual stake. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_HOLD) | POST /api/predictions/markets/:id/stake | Participant (own) | AT-PRD-03 | Tested |
| FR-PRD-12 | 9.4 (L2383) | A participant must not stake on more than one outcome of the same market, unless Admin has configured the market to permit it. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_HOLD) | POST /api/predictions/markets/:id/stake | Participant (own) | No SRS AT | Tested |
| FR-PRD-13 | 9.4 (L2385) | A stake cannot be withdrawn or amended once placed. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_HOLD) | POST /api/predictions/markets/:id/stake | Participant (own) | AT-PRD-05 | Tested |
| FR-PRD-14 | 9.4 (L2387) | A participant must not be able to stake on a market concerning an event in which they are a registered participant, where Admin has set that restriction on the market. | B-18 (unconfirmed) | Predictions | Stake, Hold, LedgerEntry (PREDICTION_HOLD) | POST /api/predictions/markets/:id/stake | Admin configures per market; System enforces | No SRS AT | Partial |
| FR-PRD-15 | 9.5 (L2391) | On settlement Admin declares the winning outcome. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_RETURN / BONUS / LOSS) | PROPOSED: market settle action (TB-36) | Admin | AT-PRD-07, AT-PRD-08 | Tested |
| FR-PRD-16 | 9.5 (L2399) | Every settlement entry must carry a `linked_transaction_id` pointing at the `PREDICTION_HOLD` it resolves, and the market's bonus basis version. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_RETURN / BONUS / LOSS) | PROPOSED: market settle action (TB-36) | Admin | AT-PRD-07 | Tested |
| FR-PRD-17 | 9.5 (L2401) | Bonus amounts must be whole coins. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_RETURN / BONUS / LOSS) | PROPOSED: market settle action (TB-36) | Admin | AT-PRD-11 | Tested |
| FR-PRD-18 | 9.5 (L2403) | Settlement must be idempotent. Re-running settlement for an already-settled market must change no balance. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_RETURN / BONUS / LOSS) | PROPOSED: market settle action (TB-36) | Admin | AT-PRD-10 | Tested |
| FR-PRD-19 | 9.5 (L2405) | Every `PREDICTION_HOLD` must reach a terminal state — loss on settlement, or return on a winning outcome or a void. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_RETURN / BONUS / LOSS) | PROPOSED: market settle action (TB-36) | Admin | AT-PRD-15, AT-PRD-16 | Tested |
| FR-PRD-20 | 9.5 (L2407) | A settlement must be reversible only by Admin, with a mandatory reason, by appending linked reversal entries. | — | Predictions | Stake, Hold, LedgerEntry (PREDICTION_RETURN / BONUS / LOSS) | PROPOSED: market settle action (TB-36) | Admin | No SRS AT | Tested |
| FR-PRD-21 | 9.6 (L2411) | A participant must be able to see: open markets they are eligible for, their own active stakes with amounts and chosen outcomes, their settled stakes with outcomes and… | — | Predictions | Stake, PredictionMarket | GET /api/predictions/markets; GET /api/predictions/mine | Participant (own) | No SRS AT | Partial |
| FR-PRD-22 | 9.6 (L2413) | A participant must not be able to see other participants' individual stakes. | — | Predictions | Stake, PredictionMarket | GET /api/predictions/markets; GET /api/predictions/mine | Participant (own) | AT-PRD-14 | Tested |

### §10 Coin Top-ups and Expiry

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-TOP-1 | 10.1 (L2420) | The rupee-to-coin conversion rate must be an Admin-configurable setting of the form "₹1 = ___ coins". | A-41 | Top-ups | PROPOSED: PlatformSettings (TB-02), TopUp (TB-14) | PATCH /api/admin/config; POST /api/topups/initiate | Admin (§2.4 Set conversion rate / expiry / caps) | No SRS AT | Partial |
| FR-TOP-2 | 10.1 (L2422) | This specification deliberately does not fix the rate. | A-41 | Top-ups | PROPOSED: PlatformSettings (TB-02), TopUp (TB-14) | PATCH /api/admin/config; POST /api/topups/initiate | Admin (§2.4 Set conversion rate / expiry / caps) | No SRS AT | Partial |
| FR-TOP-3 | 10.1 (L2424) | The system must refuse to open top-ups while the conversion rate is unset. | — | Top-ups | PROPOSED: PlatformSettings (TB-02), TopUp (TB-14) | PATCH /api/admin/config; POST /api/topups/initiate | Admin (§2.4 Set conversion rate / expiry / caps) | AT-TOP-01 | Tested |
| FR-TOP-4 | 10.1 (L2426) | Changing the rate must not revalue coins already issued (FR-CFG-14). | — | Top-ups | PROPOSED: PlatformSettings (TB-02), TopUp (TB-14) | PATCH /api/admin/config; POST /api/topups/initiate | Admin (§2.4 Set conversion rate / expiry / caps) | AT-CFG-06 | Tested |
| FR-TOP-5 | 10.2 (L2430) | A participant with an `ACTIVE` account must be able to purchase coins with real money through the payment gateway, as its own payment flow (FR-PAY-2). | — | Top-ups | Payment; PROPOSED: TopUp (TB-14) | POST /api/topups/initiate; POST /api/payments/initiate | Participant (ACTIVE) | No SRS AT | Partial |
| FR-TOP-6 | 10.2 (L2432) | Admin must be able to configure a minimum top-up amount and a maximum total top-up per participant, both defaulting to no limit. | B-05 (unconfirmed) | Top-ups | Payment; PROPOSED: TopUp (TB-14) | PATCH /api/admin/config | Admin | AT-TOP-14 | Tested |
| FR-TOP-6a | 10.2.1 (L2440) | The dashboard must report coins in circulation against the coin value of remaining inventory (§14.4), so organisers can see whether outstanding coins are still spendable. | B-26 (unconfirmed) | Analytics | LedgerEntry, InventoryItem | GET /api/admin/reports/* | Admin | AT-TOP-15 | Tested |
| FR-TOP-6b | 10.2.1 (L2442) | Admin must be able to set a stock-aware top-up guard: a threshold at which top-ups close automatically because the coin value of remaining inventory has fallen below… | B-26 (unconfirmed) | Top-ups | Payment, LedgerEntry (TOPUP_CREDIT), InventoryItem; PROPOSED: TopUp (TB-14) | PATCH /api/admin/config | Admin | AT-TOP-16, AT-TOP-17 | Pending |
| FR-TOP-6c | 10.2.1 (L2444) | Admin must be able to close top-ups manually at any time, independently of the guard. | B-26 (unconfirmed) | Top-ups | Payment, LedgerEntry (TOPUP_CREDIT), InventoryItem; PROPOSED: TopUp (TB-14) | PATCH /api/admin/config | Admin | No SRS AT | Pending |
| FR-TOP-7 | 10.2.1 (L2448) | The top-up flow must be: | — | Top-ups | Payment, LedgerEntry (TOPUP_CREDIT), InventoryItem; PROPOSED: TopUp (TB-14) | POST /api/topups/initiate; POST /api/webhooks/payment | Participant initiates; Gateway confirms | No SRS AT | Tested |
| FR-TOP-8 | 10.2.1 (L2470) | `TOPUP_PENDING` must have no effect on the participant's balance. | — | Top-ups | Payment, LedgerEntry (TOPUP_CREDIT), InventoryItem; PROPOSED: TopUp (TB-14) | POST /api/topups/initiate; POST /api/webhooks/payment | Participant initiates; Gateway confirms | AT-TOP-02 | Tested |
| FR-TOP-9 | 10.2.1 (L2472) | Coins must be credited only on a signature-verified webhook reporting `SUCCESS` (FR-PAY-5, FR-PAY-6). | — | Top-ups | Payment, LedgerEntry (TOPUP_CREDIT), InventoryItem; PROPOSED: TopUp (TB-14) | POST /api/topups/initiate; POST /api/webhooks/payment | Participant initiates; Gateway confirms | AT-TOP-03 | Tested |
| FR-TOP-10 | 10.2.1 (L2474) | Top-up webhook processing must be idempotent. | — | Top-ups | Payment, LedgerEntry (TOPUP_CREDIT), InventoryItem; PROPOSED: TopUp (TB-14) | POST /api/topups/initiate; POST /api/webhooks/payment | Participant initiates; Gateway confirms | AT-TOP-04 | Tested |
| FR-TOP-11 | 10.2.1 (L2476) | The coin amount credited must be computed from the rate stored on the `TOPUP_PENDING` record, not from the rate current at the time the webhook arrives. | — | Top-ups | Payment, LedgerEntry (TOPUP_CREDIT), InventoryItem; PROPOSED: TopUp (TB-14) | POST /api/topups/initiate; POST /api/webhooks/payment | Participant initiates; Gateway confirms | AT-TOP-05 | Tested |
| FR-TOP-12 | 10.2.1 (L2478) | The participant must receive an email confirmation of every successful top-up, stating the amount paid, the coins credited, the rate applied, and the Transaction ID. | — | Top-ups | PROPOSED: EmailLog (TB-12), TopUp (TB-14) | — (confirmation email) | System | No SRS AT | Tested |
| FR-TOP-13 | 10.3 (L2482) | Top-ups are non-refundable. There is no participant-initiated refund path, and the system must not provide one. | A-42; A-70 | Top-ups | LedgerEntry (TOPUP_REVERSAL) | None participant-facing; POST /api/admin/coins/adjust (gateway-side reversal) | Coin Mgr or Admin, with Admin authorisation | AT-TOP-06 | Tested |
| FR-TOP-14 | 10.3 (L2484) | A participant must not be able to convert coins back into money, in whole or in part, whether the coins were purchased or earned. | A-42 | Top-ups | LedgerEntry (TOPUP_REVERSAL) | None participant-facing; POST /api/admin/coins/adjust (gateway-side reversal) | Coin Mgr or Admin, with Admin authorisation | AT-TOP-07 | Tested |
| FR-TOP-15 | 10.3 (L2486) | `TOPUP_REVERSAL` must exist only for gateway-side exceptions handled by Coin Manager or Admin — a duplicate charge, a gateway-initiated chargeback, or a payment the… | A-70 | Top-ups | LedgerEntry (TOPUP_REVERSAL) | None participant-facing; POST /api/admin/coins/adjust (gateway-side reversal) | Coin Mgr or Admin, with Admin authorisation | AT-TOP-08 | Tested |
| FR-TOP-16 | 10.3 (L2488) | A `TOPUP_REVERSAL` must not drive the balance negative (FR-LDG-10). | — | Top-ups | LedgerEntry (TOPUP_REVERSAL) | None participant-facing; POST /api/admin/coins/adjust (gateway-side reversal) | Coin Mgr or Admin, with Admin authorisation | AT-TOP-09 | Tested |
| FR-TOP-17 | 10.4 (L2492) | Coin expiry must be governed solely by an Admin-configured expiry timestamp. | A-43; A-62 | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | PATCH /api/admin/config; — (expiry sweep job) | Admin only | No SRS AT | Tested |
| FR-TOP-18 | 10.4 (L2494) | Expiry must be applied by a scheduled job writing `EXPIRY` ledger entries at that timestamp. | — | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | PATCH /api/admin/config; — (expiry sweep job) | Admin only | AT-TOP-10 | Tested |
| FR-TOP-19 | 10.4 (L2496) | Coins must not expire merely because the festival's end date has passed. | A-62 | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | PATCH /api/admin/config; — (expiry sweep job) | Admin only | AT-TOP-11 | Tested |
| FR-TOP-19a | 10.4 (L2498) | Where Admin wants coins to stop being spendable at the close of the festival, Admin must achieve that by setting the expiry timestamp to that moment. | A-62 | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | PATCH /api/admin/config; — (expiry sweep job) | Admin only | No SRS AT | Tested |
| FR-TOP-19b | 10.4 (L2500) | Where no expiry timestamp is configured, coins must remain spendable indefinitely. | A-62 | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | PATCH /api/admin/config; — (expiry sweep job) | Admin only | AT-TOP-11b | Partial |
| FR-TOP-19c | 10.4 (L2502) | Once the configured expiry has passed, the system must refuse all redemptions, all prediction stakes and all other coin spending, with `COIN_SPENDING_CLOSED`. | A-62 | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | All coin-spending endpoints (COIN_SPENDING_CLOSED) | System | AT-TOP-11a | Partial |
| FR-TOP-20 | 10.4 (L2506) | Only Admin must be able to set, change, extend or apply an expiry. | A-43; A-62 | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | PATCH /api/admin/config; — (expiry sweep job) | Admin only | AT-RBAC-05, AT-TOP-11c, AT-TOP-11f | Tested |
| FR-TOP-20a | 10.4 (L2515) | Coin Manager must not be able to set, change or extend any expiry (§2.2.2). | — | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | PATCH /api/admin/config; — (expiry sweep job) | Admin only | AT-TOP-11e | Tested |
| FR-TOP-20b | 10.4 (L2517) | Every expiry configuration change must be audited with before and after values, the acting Admin and a mandatory reason, because it changes the value of coins… | — | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | PATCH /api/admin/config; — (expiry sweep job) | Admin only | AT-TOP-11c | Tested |
| FR-TOP-20c | 10.4 (L2519) | An extension must be applied before the expiry job has run. | B-39 (unconfirmed) | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | PATCH /api/admin/config; — (expiry sweep job) | Admin only | AT-TOP-11d | Tested |
| FR-TOP-21 | 10.4 (L2521) | A participant must be able to see their balance and, where an expiry timestamp is configured, when it applies. | — | Top-ups | LedgerEntry (EXPIRY); PROPOSED: PlatformSettings (TB-02) | GET /api/coins/balance | Participant (own) | No SRS AT | Tested |
| FR-TOP-22 | 10.4.1 (L2525) | The top-up screen and the top-up confirmation email must both state, in plain language, that: | A-44 | Top-ups | PROPOSED: TopUp terms acknowledgement (TB-14) | POST /api/topups/initiate | Participant | AT-TOP-12, AT-TOP-18 | Partial |
| FR-TOP-23 | 10.4.1 (L2532) | The participant must acknowledge these terms before the payment is initiated. | A-44 | Top-ups | PROPOSED: TopUp terms acknowledgement (TB-14) | POST /api/topups/initiate | Participant | AT-TOP-13 | Tested |
| FR-TOP-24 | 10.5 (L2538) | The ledger must distinguish coins credited by purchase (`TOPUP_CREDIT`) from coins credited by earning (all reward types), through the transaction type already recorded… | — | Top-ups | LedgerEntry (transaction type) | GET /api/admin/reports/* | Admin | No SRS AT | Tested |
| FR-TOP-25 | 10.5 (L2540) | Reconciliation must report purchased and earned coins separately (§14.4), because purchased coins correspond to real money received and earned coins do not. | — | Top-ups | LedgerEntry (transaction type) | GET /api/admin/reports/* | Admin | No SRS AT | Tested |
| FR-TOP-26 | 10.5 (L2542) | Spending must not distinguish between purchased and earned coins. | — | Top-ups | LedgerEntry (transaction type) | All coin-spending endpoints | System | No SRS AT | Tested |

### §11 Redemption and Vendor Portal

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-RDM-1 | 11.1 (L2550) | Vendors at Techfiesta '26 are the volunteer team running stalls. | A-45 | Redemption | Vendor, LedgerEntry (VENDOR_SETTLEMENT) | — | — | No SRS AT | Partial |
| FR-RDM-2 | 11.1 (L2552) | No real money flows to vendors. | A-45 | Redemption | Vendor, LedgerEntry (VENDOR_SETTLEMENT) | — | — | No SRS AT | Pending |
| FR-RDM-3 | 11.2 (L2558) | A Vendor account represents a stall, not a person. | A-46; B-03 (unconfirmed) | Redemption | Vendor, Account (role VENDOR) | PROPOSED: vendor CRUD (TB-36) | Admin only | No SRS AT | Partial |
| FR-RDM-4 | 11.2 (L2560) | Vendor accounts must be created by Admin only (FR-RBAC-7). | A-46 | Redemption | Vendor, Account (role VENDOR) | PROPOSED: vendor CRUD (TB-36) | Admin only | No SRS AT | Partial |
| FR-RDM-5 | 11.2 (L2562) | Whichever Volunteers are on shift operate the stall through its Vendor account. | B-03 (unconfirmed) | Redemption | Redemption (operator_account_id) | POST /api/vendor/redemptions/confirm | Vendor | No SRS AT | Tested |
| FR-RDM-6 | 11.2 (L2564) | Admin must be able to configure, per vendor: stall name, location, operating hours, assigned inventory items, and active/suspended status. | — | Redemption | Vendor, Account (role VENDOR) | PROPOSED: vendor CRUD (TB-36) | Admin only | No SRS AT | Partial |
| FR-RDM-7 | 11.2 (L2566) | A suspended Vendor account must be unable to accept redemptions, and its QR must stop working immediately. | — | Redemption | Vendor, Account (role VENDOR) | PROPOSED: vendor CRUD (TB-36) | Admin only | AT-RDM-10 | Partial |
| FR-RDM-8 | 11.3 (L2570) | The QR code belongs to the vendor, and the participant scans it. | A-47 | Redemption | Vendor (qr_token) | POST /api/redemptions/scan; PROPOSED: QR rotate action (TB-36) | Participant scans; Admin rotates | AT-RDM-01 | Partial |
| FR-RDM-9 | 11.3 (L2574) | A vendor's QR must encode an opaque signed token identifying the stall. | — | Redemption | Vendor (qr_token) | POST /api/redemptions/scan; PROPOSED: QR rotate action (TB-36) | Participant scans; Admin rotates | AT-RDM-02 | Partial |
| FR-RDM-10 | 11.3 (L2576) | Admin must be able to rotate a vendor's QR token, invalidating the previous one, in case a printed code is copied or misused. | — | Redemption | Vendor (qr_token) | POST /api/redemptions/scan; PROPOSED: QR rotate action (TB-36) | Participant scans; Admin rotates | AT-RDM-03 | Partial |
| FR-RDM-11 | 11.4 (L2607) | On the participant confirming an item, the system must, in one transaction: verify available balance (FR-LDG-11), verify inventory stock, write a `REDEMPTION_HOLD`, and… | — | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | AT-RDM-04 | Partial |
| FR-RDM-12 | 11.4 (L2609) | The redemption must be refused where the available balance is insufficient, where the item is out of stock, where the vendor is suspended, or where the configured coin… | — | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | AT-RDM-10 | Partial |
| FR-RDM-12a | 11.4 (L2611) | Handover must be confirmed by the stall operator entering the participant's short-lived redemption code into the vendor portal. | B-27 (unconfirmed) | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | AT-RDM-16 | Partial |
| FR-RDM-12b | 11.4 (L2613) | The redemption code must be short enough to read aloud and type (6 alphanumeric characters is sufficient), must be unique among active holds, must expire with its hold,… | B-27 (unconfirmed) | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | AT-RDM-17, AT-RDM-18 | Partial |
| FR-RDM-12c | 11.4 (L2615) | The vendor portal must also show a live list of the stall's pending holds, so an operator can confirm by selection where reading a code is impractical. | B-27 (unconfirmed) | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | AT-RDM-19 | Tested |
| FR-RDM-12d | 11.4 (L2617) | Where the stall device is signed in as the Vendor (stall) account, the operating Volunteer should additionally identify themselves at the start of a shift, so FR-RDM-5's… | B-27 (unconfirmed) | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | No SRS AT | Tested |
| FR-RDM-13 | 11.4 (L2621) | On confirmation of handover by the stall, the system must, in one transaction: write a `REDEMPTION_DEBIT` settling the hold, confirm the inventory decrement, and record… | — | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | AT-RDM-05 | Partial |
| FR-RDM-14 | 11.4 (L2623) | A hold not confirmed within its configured expiry must be released automatically, returning both the coins to available balance and the stock to inventory (FR-LDG-19). | — | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | AT-RDM-06 | Partial |
| FR-RDM-15 | 11.4 (L2625) | A participant must be able to cancel an unconfirmed redemption, releasing the hold and the stock. | — | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | No SRS AT | Partial |
| FR-RDM-16 | 11.4 (L2627) | Redemption must be idempotent per hold. | — | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | AT-RDM-07 | Partial |
| FR-RDM-17 | 11.4 (L2629) | The vendor-side view must show the participant's name and the item redeemed, and must not show the participant's balance, coin history, contact details or any other… | — | Redemption | Redemption, Hold, InventoryItem, LedgerEntry (REDEMPTION_HOLD / REDEMPTION_DEBIT) | POST /api/redemptions/scan; POST /api/redemptions; DELETE /api/redemptions/:id; GET /api/vendor/holds; POST /api/vendor/redemptions/confirm | Participant initiates (§2.4 Scan to redeem); Vendor confirms | AT-RDM-11 | Tested |
| FR-RDM-18 | 11.5 (L2633) | The system must track stock per item. | A-48 | Redemption | InventoryItem; PROPOSED: VendorStockAllocation (TB-25) | GET /api/vendor/inventory; PROPOSED: inventory CRUD (TB-36) | Coin Mgr, Admin; Vendor (S) (§2.4 Manage inventory) | No SRS AT | Partial |
| FR-RDM-19 | 11.5 (L2635) | Each inventory item must carry: name, description, category (merchandise, swag, food coupon, other), price in coins, total stock, stock remaining, and the vendors it is… | — | Redemption | InventoryItem; PROPOSED: VendorStockAllocation (TB-25) | GET /api/vendor/inventory; PROPOSED: inventory CRUD (TB-36) | Coin Mgr, Admin; Vendor (S) (§2.4 Manage inventory) | No SRS AT | Partial |
| FR-RDM-20 | 11.5 (L2637) | Redemption must be blocked when stock reaches zero. | A-48 | Redemption | InventoryItem; PROPOSED: VendorStockAllocation (TB-25) | POST /api/redemptions (OUT_OF_STOCK) | System | AT-RDM-08 | Partial |
| FR-RDM-21 | 11.5 (L2639) | Stock must be decremented inside the redemption transaction with a lock on the item, so two concurrent redemptions cannot both take the last unit. | — | Redemption | InventoryItem (row lock) | POST /api/redemptions | System | AT-RDM-09 | Partial |
| FR-RDM-22 | 11.5 (L2641) | Coin Manager and Admin must be able to adjust stock — restocking, correcting a miscount, writing off damage — with a mandatory reason, and every adjustment must be… | — | Redemption | InventoryItem; PROPOSED: VendorStockAllocation (TB-25) | GET /api/vendor/inventory; PROPOSED: inventory CRUD (TB-36) | Coin Mgr, Admin; Vendor (S) (§2.4 Manage inventory) | AT-RDM-12 | Partial |
| FR-RDM-23 | 11.5 (L2643) | The same item may be assigned to several vendors. | — | Redemption | InventoryItem; PROPOSED: VendorStockAllocation (TB-25) | GET /api/vendor/inventory; PROPOSED: inventory CRUD (TB-36) | Coin Mgr, Admin; Vendor (S) (§2.4 Manage inventory) | No SRS AT | Partial |
| FR-RDM-24 | 11.5 (L2645) | Admin and Coin Manager must be able to see live stock levels across all items and stalls, with low-stock warnings at an Admin-configurable threshold. | — | Redemption | InventoryItem; PROPOSED: VendorStockAllocation (TB-25) | GET /api/vendor/inventory; PROPOSED: inventory CRUD (TB-36) | Coin Mgr, Admin; Vendor (S) (§2.4 Manage inventory) | AT-RDM-15 | Partial |
| FR-RDM-25 | 11.6 (L2649) | `VENDOR_SETTLEMENT` entries must record, per stall: redemptions completed, coins redeemed, and items dispensed by type. | — | Redemption | LedgerEntry (VENDOR_SETTLEMENT), Redemption | GET /api/vendor/settlement; GET /api/admin/reports/*; GET /api/admin/exports/* | Vendor (own only); Coin Mgr, Admin | No SRS AT | Tested |
| FR-RDM-26 | 11.6 (L2651) | A Vendor account must be able to view its own settlement report: its redemption count, coins redeemed, items dispensed, and stock remaining. | — | Redemption | LedgerEntry (VENDOR_SETTLEMENT), Redemption | GET /api/vendor/settlement; GET /api/admin/reports/*; GET /api/admin/exports/* | Vendor (own only); Coin Mgr, Admin | AT-RDM-13 | Partial |
| FR-RDM-27 | 11.6 (L2653) | Coin Manager and Admin must be able to view settlement across all stalls, and to reconcile coins redeemed against stock dispensed (§14.5). | — | Redemption | LedgerEntry (VENDOR_SETTLEMENT), Redemption | GET /api/vendor/settlement; GET /api/admin/reports/*; GET /api/admin/exports/* | Vendor (own only); Coin Mgr, Admin | AT-RDM-14 | Partial |
| FR-RDM-28 | 11.6 (L2655) | Admin must be able to export vendor settlement and inventory reports. | — | Redemption | LedgerEntry (VENDOR_SETTLEMENT), Redemption | GET /api/vendor/settlement; GET /api/admin/reports/*; GET /api/admin/exports/* | Vendor (own only); Coin Mgr, Admin | No SRS AT | Tested |

### §12 Accommodation

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-ACM-1 | 12.1 (L2665) | The system must not assign rooms. | A-51 | Accommodation | — | None (no room assignment) | — | AT-ACM-15 | Tested |
| FR-ACM-2 | 12.2 (L2671) | An accommodation application must support 1 to 4 people. | A-49 | Accommodation | AccommodationApplication, Occupant | POST /api/accommodation/applications | Participant (applicant) | AT-ACM-01, AT-ACM-02 | Tested |
| FR-ACM-3 | 12.2 (L2673) | One participant submits the application as the applicant, naming the others. | — | Accommodation | AccommodationApplication, Occupant | POST /api/accommodation/applications | Participant (applicant) | No SRS AT | Tested |
| FR-ACM-4 | 12.2 (L2675) | Every person named on an application must be linked to an `ACTIVE` platform account, identified by SAP ID or Unique User ID — consistent with the team rule (FR-TEAM-22). | — | Accommodation | AccommodationApplication, Occupant | POST /api/accommodation/applications | Participant (applicant) | AT-ACM-04 | Tested |
| FR-ACM-5 | 12.2 (L2677) | A participant must not appear on more than one accommodation application. | — | Accommodation | AccommodationApplication, Occupant | POST /api/accommodation/applications | Participant (applicant) | AT-ACM-05 | Tested |
| FR-ACM-6 | 12.3 (L2681) | The application must collect gender for every person named on it. | A-50 | Accommodation | Account (gender), AccommodationApplication (gender) | POST /api/accommodation/applications | Participant submits; gender visible to Admin and warden export only | No SRS AT | Tested |
| FR-ACM-7 | 12.3 (L2683) | An accommodation group must be single-gender. | A-50; B-04 (unconfirmed) | Accommodation | Account (gender), AccommodationApplication (gender) | POST /api/accommodation/applications | Participant submits; gender visible to Admin and warden export only | AT-ACM-03 | Tested |
| FR-ACM-8 | 12.3 (L2687) | Where gender was not captured at signup, the system must collect it on the accommodation form, and must store it against the participant's profile for reuse (FR-TEAM-3,… | — | Accommodation | Account (gender), AccommodationApplication (gender) | POST /api/accommodation/applications | Participant submits; gender visible to Admin and warden export only | No SRS AT | Tested |
| FR-ACM-9 | 12.3 (L2689) | Gender must be treated as restricted personal data, visible only to Admin and to the warden export (NFR-PRIV-1). | — | Accommodation | Account (gender), AccommodationApplication (gender) | POST /api/accommodation/applications | Participant submits; gender visible to Admin and warden export only | No SRS AT | Tested |
| FR-ACM-10 | 12.4 (L2693) | Admin must be able to configure: | B-04 (unconfirmed) | Accommodation | PROPOSED: AccommodationSettings (TB-26) | GET /api/accommodation/config; PATCH /api/admin/config | Admin | No SRS AT | Tested |
| FR-ACM-11 | 12.4 (L2705) | Admin must be able to configure whether NMIMS participants may apply. | — | Accommodation | PROPOSED: AccommodationSettings (TB-26) | GET /api/accommodation/config; PATCH /api/admin/config | Admin | No SRS AT | Tested |
| FR-ACM-12 | 12.4 (L2707) | The total charge must be computed as charge per person × number of people, flat for the whole covered period, and must be shown before payment. | — | Accommodation | AccommodationApplication (charge_per_person, total_charge) | POST /api/accommodation/applications | System | AT-ACM-06 | Partial |
| FR-ACM-12a | 12.4 (L2709) | The charge is flat regardless of how many of the covered nights a person actually stays. | B-30 (unconfirmed) | Accommodation | AccommodationApplication (total_charge) | POST /api/accommodation/applications | System | AT-ACM-16 | Tested |
| FR-ACM-12b | 12.4 (L2711) | Arrival and departure dates must still be collected, because the warden needs them for planning, and must be validated to fall within the configured covered period. | B-30 (unconfirmed) | Accommodation | AccommodationApplication (arrival_date, departure_date) | POST /api/accommodation/applications | System | AT-ACM-17 | Tested |
| FR-ACM-12c | 12.4 (L2713) | The form must state that the charge covers the configured period in full and is not pro-rated. | B-30 (unconfirmed) | Accommodation | PROPOSED: AccommodationSettings (TB-26) | GET /api/accommodation/config; PATCH /api/admin/config | Admin | No SRS AT | Partial |
| FR-ACM-12d | 12.4 (L2717) | Where Admin has set a capacity limit, it must be hard-enforced at submission, with a provisional hold on places while payment is pending, expiring on the same basis as… | B-31 (unconfirmed) | Accommodation | PROPOSED: AccommodationReservation (TB-26) | POST /api/accommodation/applications | System | AT-ACM-18 | Tested |
| FR-ACM-13 | 12.5 (L2754) | The application must collect: each person's identity key, name (resolved from their account), gender, college, mobile number, arrival date and departure date. | — | Accommodation | AccommodationApplication, Occupant, Payment | POST /api/accommodation/applications; POST /api/payments/initiate; POST /api/webhooks/payment | Participant; Gateway | No SRS AT | Partial |
| FR-ACM-14 | 12.5 (L2756) | Accommodation payment must be its own real-money flow (FR-PAY-2), with its own payment records and reconciliation, never mixed with registration fees or top-ups. | B-06 (unconfirmed) | Accommodation | AccommodationApplication, Occupant, Payment | POST /api/accommodation/applications; POST /api/payments/initiate; POST /api/webhooks/payment | Participant; Gateway | AT-ACM-08 | Partial |
| FR-ACM-15 | 12.5 (L2758) | An application must reach `CONFIRMED` only on a verified payment webhook (FR-PAY-5). | — | Accommodation | AccommodationApplication, Occupant, Payment | POST /api/accommodation/applications; POST /api/payments/initiate; POST /api/webhooks/payment | Participant; Gateway | AT-ACM-07 | Tested |
| FR-ACM-16 | 12.5 (L2760) | Admin must be able to review and reject an application after payment, with a mandatory reason — for example where an uploaded ID proves invalid or eligibility was… | B-47 (unconfirmed) | Accommodation | AccommodationApplication, Occupant, Payment | PROPOSED: accommodation decision action (TB-36) | Admin | No SRS AT | Tested |
| FR-ACM-17 | 12.5 (L2762) | The applicant and every named occupant must receive email confirmation on `CONFIRMED`, stating the nights covered, the amount paid and the group members. | — | Accommodation | PROPOSED: EmailLog (TB-12) | — (confirmation email) | System | No SRS AT | Partial |
| FR-ACM-18 | 12.6 (L2766) | Accommodation payments are non-refundable, both inside and outside the system. | A-52; A-70; A-76 | Accommodation | AccommodationApplication | None (no refund path) | — | AT-ACM-09 | Tested |
| FR-ACM-19 | 12.6 (L2768) | Where Admin rejects a paid application, the system must: | A-76 | Accommodation | AccommodationApplication | PROPOSED: accommodation decision action (TB-36) | Admin | AT-ACM-10, AT-ACM-10b | Tested |
| FR-ACM-19a | 12.6 (L2775) | The system must not contain an automated gateway-refund path for accommodation. | A-76 | Accommodation | AccommodationApplication | None (no refund path) | — | AT-ACM-10a | Tested |
| FR-ACM-20 | 12.7 (L2779) | Admin must be able to export all `CONFIRMED` accommodation applications as a spreadsheet (Excel) for the hostel warden. | A-51 | Accommodation | AccommodationApplication, Occupant, AuditLog | GET /api/admin/exports/* | Admin | AT-ACM-11 | Tested |
| FR-ACM-21 | 12.7 (L2781) | The export must contain one row per person, with: | — | Accommodation | AccommodationApplication, Occupant, AuditLog | GET /api/admin/exports/* | Admin | AT-ACM-11 | Tested |
| FR-ACM-22 | 12.7 (L2800) | The export must be sortable and groupable by gender and by group, since that is how the warden allocates. | — | Accommodation | AccommodationApplication, Occupant, AuditLog | GET /api/admin/exports/* | Admin | AT-ACM-11 | Tested |
| FR-ACM-23 | 12.7 (L2802) | Each export must be timestamped and audited, recording who generated it and when, because it contains personal data leaving the system. | — | Accommodation | AccommodationApplication, Occupant, AuditLog | GET /api/admin/exports/* | Admin | AT-ACM-13 | Tested |
| FR-ACM-24 | 12.7 (L2804) | The export must include only `CONFIRMED` applications. | — | Accommodation | AccommodationApplication, Occupant, AuditLog | GET /api/admin/exports/* | Admin | AT-ACM-12 | Tested |
| FR-ACM-25 | 12.7 (L2806) | Admin must be able to regenerate the export at any time, and must be able to export a delta — applications confirmed since a given date — so the warden can be sent… | — | Accommodation | AccommodationApplication, Occupant, AuditLog | GET /api/admin/exports/* | Admin | AT-ACM-14 | Tested |

### §13 Sponsors, Speakers, Announcements and FAQ

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-CNT-1 | 13.1 (L2816) | The system must be the source of truth for all content that changes, and must expose it through read-only public APIs (§15.3) that Team A's frontend fetches. | A-53 | Content | RegisterableEvent, Sponsor, Speaker, FAQEntry, Announcement | Public content endpoints (§15.3) | Public read; Admin write | No SRS AT | Tested |
| FR-CNT-2 | 13.1 (L2818) | The boundary must be as follows: | A-53; A-54 | Content | RegisterableEvent, Sponsor, Speaker, FAQEntry, Announcement | Public content endpoints (§15.3) | Public read; Admin write | No SRS AT | Tested |
| FR-CNT-3 | 13.1 (L2831) | Static editorial text that never changes during the festival — the About page story, club descriptions — must not require an Admin CRUD screen. | A-54 | Content | RegisterableEvent, Sponsor, Speaker, FAQEntry, Announcement | Public content endpoints (§15.3) | Public read; Admin write | No SRS AT | Tested |
| FR-CNT-4 | 13.2 (L2835) | Admin must be able to configure and publish: festival name, edition, theme, tagline, former name, host, city, contact email, social links, and the campus list. | — | Content | PROPOSED: PlatformSettings (TB-02), Campus (TB-01) | GET /api/fest; PATCH /api/admin/config | Admin | No SRS AT | Tested |
| FR-CNT-5 | 13.2 (L2837) | The festival info API must return dates as unannounced until Admin sets them (FR-SYS-6), so that Team A's countdown, calendar export and day labels activate… | — | Content | PROPOSED: PlatformSettings (TB-02), Campus (TB-01) | GET /api/fest; PATCH /api/admin/config | Admin | No SRS AT | Tested |
| FR-CNT-6 | 13.3 (L2841) | Admin must be able to publish announcements — schedule updates, venue changes, emergency notices. | — | Content | Announcement; PROPOSED: EmailLog (TB-12) | GET /api/announcements; PROPOSED: announcement CRUD (TB-36) | Admin (§2.4 Publish announcements) | No SRS AT | Tested |
| FR-CNT-7 | 13.3 (L2843) | An announcement must carry: title, body, severity (`INFO`, `IMPORTANT`, `URGENT`), optional event scope, publish timestamp, optional expiry timestamp, and pinned flag. | — | Content | Announcement; PROPOSED: EmailLog (TB-12) | GET /api/announcements; PROPOSED: announcement CRUD (TB-36) | Admin (§2.4 Publish announcements) | No SRS AT | Tested |
| FR-CNT-8 | 13.3 (L2845) | Announcements must be deliverable by: | — | Content | Announcement; PROPOSED: EmailLog (TB-12) | GET /api/announcements; PROPOSED: announcement CRUD (TB-36) | Admin (§2.4 Publish announcements) | AT-CNT-01 | Tested |
| FR-CNT-9 | 13.3 (L2851) | Where an announcement is scoped to an event, email delivery must go only to participants with a `CONFIRMED` registration for that event. | — | Content | Announcement; PROPOSED: EmailLog (TB-12) | GET /api/announcements; PROPOSED: announcement CRUD (TB-36) | Admin (§2.4 Publish announcements) | AT-CNT-02 | Tested |
| FR-CNT-10 | 13.3 (L2853) | Admin must be able to edit and unpublish an announcement. | — | Content | Announcement; PROPOSED: EmailLog (TB-12) | GET /api/announcements; PROPOSED: announcement CRUD (TB-36) | Admin (§2.4 Publish announcements) | AT-CNT-03 | Tested |
| FR-CNT-11 | 13.3 (L2855) | Announcement email sending must be rate-controlled and queued, and must record per-recipient delivery outcome so a failed send is visible. | — | Content | Announcement; PROPOSED: EmailLog (TB-12) | GET /api/announcements; PROPOSED: announcement CRUD (TB-36) | Admin (§2.4 Publish announcements) | No SRS AT | Tested |
| FR-CNT-12 | 13.4 (L2859) | Email is the only outbound notification channel. | A-55 | Content (notifications) | EmailLog (email is the only channel: no SMS, push or WhatsApp component exists) | — (outbound email) | System | AT-CNT-04 | Tested |
| FR-CNT-13 | 13.4 (L2861) | The system must send email for: | — | Content (notifications) | EmailLog; code registry apps.notifications.templates (TemplateSpec, FR_CNT_13_TRIGGERS) | — (outbound email) | System | AT-CNT-05 | Partial |
| FR-CNT-14 | 13.4 (L2884) | Every email must be recorded with recipient, template, trigger, timestamp and delivery outcome, and must be auditable. | — | Content (notifications) | EmailLog (recipient, template, template_version, trigger, state, timestamps) | GET /api/admin/email-log | Admin (VIEW_FULL_AUDIT) | AT-CNT-07 | Tested |
| FR-CNT-15 | 13.4 (L2886) | Email templates must be configurable by Admin without a code change. | — | Content (notifications) | EmailTemplateVersion (append-only), code registry | GET, PUT /api/admin/email-templates/:key; POST .../reset, .../preview; GET .../versions | Admin (CONFIGURE_PLATFORM) | No SRS AT | Tested |
| FR-CNT-16 | 13.4 (L2888) | Transactional email — OTP, QR delivery, payment confirmation — must not be suppressible by a participant preference. | — | Content (notifications) | PROPOSED: NotificationPreference (TB-13) | PROPOSED: notification preference endpoint (TB-40) | Participant (own) | AT-CNT-06 | Tested |
| FR-CNT-17 | 13.5 (L2892) | Admin must be able to manage sponsors: name, tier, logo upload, website link, display order, and active flag. | — | Content | Sponsor, SponsorTier, ContentImage (logo) | GET /api/sponsors; GET /api/content/images/:name; /api/admin/sponsor-tiers[/:id]; /api/admin/sponsors[/:id]; PUT, DELETE /api/admin/sponsors/:id/logo (TB-36) | Admin (§2.4 Manage sponsors / speakers; MANAGE_CONTENT) | No SRS AT | Tested |
| FR-CNT-18 | 13.5 (L2894) | Admin must be able to manage the sponsor tier list — its names, descriptions and display order. | — | Content | Sponsor, SponsorTier, ContentImage (logo) | GET /api/sponsors; GET /api/content/images/:name; /api/admin/sponsor-tiers[/:id]; /api/admin/sponsors[/:id]; PUT, DELETE /api/admin/sponsors/:id/logo (TB-36) | Admin (§2.4 Manage sponsors / speakers; MANAGE_CONTENT) | No SRS AT | Tested |
| FR-CNT-19 | 13.5 (L2896) | The sponsors API must return sponsors grouped by tier in display order, so Team A's logo wall and tier sections populate from configuration. | — | Content | Sponsor, SponsorTier, ContentImage (logo) | GET /api/sponsors; GET /api/content/images/:name; /api/admin/sponsor-tiers[/:id]; /api/admin/sponsors[/:id]; PUT, DELETE /api/admin/sponsors/:id/logo (TB-36) | Admin (§2.4 Manage sponsors / speakers; MANAGE_CONTENT) | AT-CNT-08 | Tested |
| FR-CNT-20 | 13.5 (L2898) | Logo uploads must be validated for type and size and stored per FR-SEC-1. | — | Content | Sponsor, SponsorTier, ContentImage (logo) | GET /api/sponsors; GET /api/content/images/:name; /api/admin/sponsor-tiers[/:id]; /api/admin/sponsors[/:id]; PUT, DELETE /api/admin/sponsors/:id/logo (TB-36) | Admin (§2.4 Manage sponsors / speakers; MANAGE_CONTENT) | No SRS AT | Tested |
| FR-CNT-21 | 13.6 (L2902) | Admin must be able to manage speakers and judges: name, title, organisation, biography, photo, associated event or session, session time, and display order. | — | Content | Speaker, ContentImage (photo) | GET /api/speakers; GET /api/content/images/:name; /api/admin/speakers[/:id]; PUT, DELETE /api/admin/speakers/:id/photo (TB-36) | Admin (§2.4 Manage sponsors / speakers; MANAGE_CONTENT) | No SRS AT | Tested |
| FR-CNT-22 | 13.6 (L2904) | A speaker or judge record may be linked to an event, so Team A can show the panel on an event's page. | — | Content | Speaker, ContentImage (photo) | GET /api/speakers; GET /api/content/images/:name; /api/admin/speakers[/:id]; PUT, DELETE /api/admin/speakers/:id/photo (TB-36) | Admin (§2.4 Manage sponsors / speakers; MANAGE_CONTENT) | No SRS AT | Tested |
| FR-CNT-23 | 13.6 (L2906) | Photo uploads must follow FR-SEC-1. | — | Content | Speaker, ContentImage (photo) | GET /api/speakers; GET /api/content/images/:name; /api/admin/speakers[/:id]; PUT, DELETE /api/admin/speakers/:id/photo (TB-36) | Admin (§2.4 Manage sponsors / speakers; MANAGE_CONTENT) | No SRS AT | Tested |
| FR-CNT-24 | 13.7 (L2910) | Admin must be able to manage FAQ entries: question, answer, search keywords, category, and display order. | — | Content | FAQEntry | GET /api/faq; /api/admin/faq[/:id] (TB-36) | Admin (§2.4 Manage FAQ; MANAGE_CONTENT) | No SRS AT | Tested |
| FR-CNT-25 | 13.7 (L2912) | The FAQ API must return keywords alongside each entry, because Team A's on-site assistant answers by keyword matching against them. | — | Content | FAQEntry | GET /api/faq; /api/admin/faq[/:id] (TB-36) | Admin (§2.4 Manage FAQ; MANAGE_CONTENT) | AT-CNT-09 | Tested |
| FR-CNT-26 | 13.7 (L2914) | FAQ entries must be reorderable and individually publishable, so an entry can be drafted before it goes live. | — | Content | FAQEntry | GET /api/faq; /api/admin/faq[/:id] (TB-36) | Admin (§2.4 Manage FAQ; MANAGE_CONTENT) | No SRS AT | Tested |

### §14 Analytics and Reconciliation

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-ANL-1 | 14.1 (L2922) | The Admin Portal must present a dashboard giving the festival's state at a glance. | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | No SRS AT | Partial |
| FR-ANL-2 | 14.1 (L2924) | The dashboard must show: | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | No SRS AT | Partial |
| FR-ANL-3 | 14.1 (L2942) | Every dashboard figure must be drillable to the underlying records, so a number can be investigated rather than merely read. | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | AT-ANL-06 | Tested |
| FR-ANL-4 | 14.1 (L2944) | Dashboard figures must state the time they were computed, and must be refreshable. | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | No SRS AT | Tested |
| FR-ANL-5 | 14.2 (L2948) | The system must report, per event, a funnel: | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | AT-ANL-01 | Partial |
| FR-ANL-6 | 14.2 (L2954) | Drop-off between each pair of stages must be shown as both a count and a percentage, so the stage where participants are lost is visible. | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | AT-ANL-01 | Partial |
| FR-ANL-7 | 14.2 (L2956) | For team events, the funnel must additionally show teams that paid but never confirmed, and the reason — invitations outstanding, accounts not activated, or size below… | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | AT-ANL-02 | Pending |
| FR-ANL-8 | 14.3 (L2962) | Admin must be able to see per-staff-member activity: actions taken, by type, over a period. | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | No SRS AT | Tested |
| FR-ANL-9 | 14.3 (L2964) | The system must report, per Proctor and reviewer: attempts started, attempts approved, attempts flagged, and flag rate as a proportion of attempts handled (FR-AUD-6). | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | AT-AUD-05 | Pending |
| FR-ANL-10 | 14.3 (L2966) | Proctors whose flag or approval rate deviates markedly from the peer median must be surfaced for Admin attention. | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | AT-AUD-05 | Pending |
| FR-ANL-11 | 14.3 (L2970) | Admin must be able to report per Coin Manager: manual credits and debits issued, total value, approvals requested, and approvals granted or refused. | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin | No SRS AT | Tested |
| FR-ANL-12 | 14.4 (L2974) | The system must produce a coin circulation report: | B-15 (unconfirmed) | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | AT-ANL-03, AT-SQ-45e | Partial |
| FR-ANL-13 | 14.4 (L2989) | The report must balance: coins issued, minus coins removed by every route, must equal coins in circulation. | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | AT-ANL-03, AT-ANL-04 | Partial |
| FR-ANL-14 | 14.4 (L2991) | The system must report all active holds with their type, participant, amount and age, so that no hold is left unresolved (FR-LDG-20, FR-PRD-19). | — | Analytics | Read models over operational entities | GET /api/admin/reports/* | Admin; other roles scoped (§2.4 View analytics dashboard) | AT-ANL-05 | Tested |
| FR-ANL-15 | 14.4 (L2993) | Admin must be able to view any participant's complete coin history: every entry, type, amount, balance after, reason, actor and linked transaction. | — | Analytics | LedgerEntry | GET /api/admin/reports/* | Admin (Coin Mgr may also view coin history, §2.4) | No SRS AT | Tested |
| FR-ANL-16 | 14.5 (L2997) | The system must provide a payment reconciliation report per flow, listing: | — | Analytics | Payment, RegistrationOrder, OrderLineItem, CapacityReservation, Registration, LedgerEntry, Redemption, InventoryItem | GET /api/admin/reports/* | Admin | AT-PAY-19 | Partial |
| FR-ANL-16a | 14.5 (L3007) | The `REGISTRATION` flow's reconciliation must additionally report, per order: | — | Analytics | Payment, RegistrationOrder, OrderLineItem, CapacityReservation, Registration, LedgerEntry, Redemption, InventoryItem | GET /api/admin/reports/* | Admin | AT-PAY-23, AT-PAY-24, AT-PAY-25, AT-REG-21, AT-REG-22 | Partial |
| FR-ANL-17 | 14.5 (L3018) | Admin must be able to resolve a reconciliation discrepancy by applying the missed effect — for example processing a confirmed-but-unapplied top-up, or advancing the… | — | Analytics | Payment, RegistrationOrder, OrderLineItem, CapacityReservation, Registration, LedgerEntry, Redemption, InventoryItem | PROPOSED: reconciliation resolve action (TB-36) | Admin | AT-PAY-20, AT-PAY-26 | Partial |
| FR-ANL-18 | 14.5 (L3020) | The system must provide a vendor reconciliation report comparing, per stall: coins debited by redemption against stock dispensed. | — | Analytics | Payment, RegistrationOrder, OrderLineItem, CapacityReservation, Registration, LedgerEntry, Redemption, InventoryItem | GET /api/admin/reports/* | Admin | AT-RDM-14 | Partial |
| FR-ANL-19 | 14.5 (L3022) | The system must report every unrecovered reversal shortfall — reversals that could not reclaim their full amount because the coins were already spent (FR-LDG-18,… | — | Analytics | Payment, RegistrationOrder, OrderLineItem, CapacityReservation, Registration, LedgerEntry, Redemption, InventoryItem | GET /api/admin/reports/* | Admin | No SRS AT | Partial |
| FR-ANL-20 | 14.5 (L3024) | The system must provide an end-of-festival close-out report combining: all three payment flows reconciled; the coin circulation report; all holds resolved or explained;… | — | Analytics | Payment, RegistrationOrder, OrderLineItem, CapacityReservation, Registration, LedgerEntry, Redemption, InventoryItem | GET /api/admin/reports/* | Admin | AT-ANL-09 | Partial |
| FR-ANL-21 | 14.6 (L3028) | Admin must be able to export, as spreadsheet files: registrations (all or per event), participants, payments per flow, the full ledger, attendance, SideQuest attempts,… | — | Analytics | AuditLog (export audit) | GET /api/admin/exports/* | Admin; Event Coord for assigned events only | No SRS AT | Partial |
| FR-ANL-22 | 14.6 (L3030) | Every export must be audited with the requesting Admin, scope and timestamp (FR-ACM-23 generalised), because exports move personal data out of the system. | — | Analytics | AuditLog (export audit) | GET /api/admin/exports/* | Admin; Event Coord for assigned events only | AT-ANL-08 | Partial |
| FR-ANL-23 | 14.6 (L3032) | Event Coordinators must be able to export registrations and attendance for their assigned events only (FR-RBAC-6). | — | Analytics | AuditLog (export audit) | GET /api/admin/exports/* | Admin; Event Coord for assigned events only | AT-ANL-07 | Pending |
| NFR-ANL-1 | 14.6 (L3034) | Reports must remain responsive at festival scale. | — | Analytics | AuditLog (export audit) | GET /api/admin/exports/* | Admin; Event Coord for assigned events only | No SRS AT | Tested |

### §15 API Requirements

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-API-1 | 15.1 (L3041) | All APIs must be JSON over HTTPS, under the base path `/api`. | — | API (cross-cutting) | — | All endpoints | — | No SRS AT | Tested |
| FR-API-2 | 15.1 (L3043) | Endpoints must fall into three access classes: | — | API (cross-cutting) | — | All endpoints | — | No SRS AT | Partial |
| FR-API-3 | 15.1 (L3051) | Every state-changing request must be authorised server-side against the caller's role and permissions (FR-RBAC-3). | — | API (cross-cutting) | — | All endpoints | Server-side role and permission check on every state-changing request | No SRS AT | Partial |
| FR-API-4 | 15.1 (L3053) | Errors must return per-field messages keyed to the same field names as the request payload, plus a general `message`, so the frontend can display errors against the… | — | API (cross-cutting) | — | All endpoints | — | No SRS AT | Tested |
| FR-API-5 | 15.1 (L3067) | Error responses must carry a machine-readable `code` from the catalogue in §15.5, so the frontend can distinguish failure kinds without parsing prose. | B-20 (unconfirmed) | API (cross-cutting) | — | All endpoints | — | No SRS AT | Tested |
| FR-API-6 | 15.1 (L3069) | Mutating endpoints that could be retried — registration submission, payment initiation, redemption confirmation, result import — must accept a client-supplied… | — | API (cross-cutting) | PROPOSED: IdempotencyRecord (TB-17) | POST /api/registrations; POST /api/payments/initiate; POST /api/vendor/redemptions/confirm; POST /api/staff/sidequest/results/import | — | No SRS AT | Tested |
| FR-API-7 | 15.1 (L3071) | List endpoints must support pagination, and must return a stable total count. | — | API (cross-cutting) | — | All endpoints | — | No SRS AT | Tested |
| FR-API-8 | 15.1 (L3073) | All timestamps must be ISO 8601 with offset. | — | API (cross-cutting) | — | All endpoints | — | No SRS AT | Tested |
| FR-API-9 | 15.1 (L3075) | Monetary amounts must be integers in paise. | — | API (cross-cutting) | — | All endpoints | — | No SRS AT | Partial |
| FR-API-10 | 15.1 (L3077) | Public content endpoints must be cacheable, with cache headers and ETags, because they are hit by every visitor on every page load. | — | API (cross-cutting) | — | GET /api/fest, /api/sponsors, /api/speakers, /api/faq, /api/content/images/:name, /api/events, /api/events/:slug, /api/schedule (core.public_content) | Public | No SRS AT | Partial |
| FR-API-11 | 15.2 (L3081) | Authentication endpoints must preserve the response shape Team A's `src/lib/auth.js` already assumes — `{ ok, error, field }` — so that swapping their localStorage… | — | Identity & Accounts | Account | §15.2 authentication endpoints | Public / authenticated self | No SRS AT | Tested |
| FR-API-12 | 15.2 (L3101) | `GET /api/auth/me` must return the account state (§6.1), so the frontend can tell a `PENDING_OTP` account why it cannot register. | — | Identity & Accounts | Account | GET /api/auth/me | Authenticated (any state) | No SRS AT | Tested |
| FR-API-13 | 15.3.1 (L3118) | `GET /api/events` must return per event: id, slug, parent exhibit, title, category, organising club, description, participation mode, min and max team size, fee type,… | — | Content | RegisterableEvent, ScheduleSlot (PROPOSED, TB-05) | GET /api/events; GET /api/events/:slug; GET /api/schedule | Public | No SRS AT | Tested |
| FR-API-14 | 15.3.1 (L3120) | `end` on a slot must be nullable, and null must mean open-ended ("onwards"), matching Team A's existing data shape. | — | Content | RegisterableEvent, ScheduleSlot (PROPOSED, TB-05) | GET /api/events; GET /api/schedule | Public | AT-CFG-08 | Tested |
| FR-API-15 | 15.3.1 (L3122) | The payload must include `places_remaining` so the frontend can show an event as full without attempting a registration first. | — | Content | RegisterableEvent, ScheduleSlot (PROPOSED, TB-05) | GET /api/events; GET /api/events/:slug; GET /api/schedule | Public | No SRS AT | Tested |
| FR-API-16 | 15.3.2 (L3126) | `GET /api/fest` must return `days` as an array derived from the configured start and end dates, each with a day number and a label. | — | Content | PROPOSED: PlatformSettings, FestivalDay (TB-02, TB-03) | GET /api/fest | Public | AT-CFG-02 | Tested |
| FR-API-17 | 15.3.2 (L3128) | Where dates are unset, `start` must be `null` and each day's label must be `null`. | — | Content | PROPOSED: PlatformSettings, FestivalDay (TB-02, TB-03) | GET /api/fest | Public | AT-CFG-03 | Tested |
| NFR-API-1 | 15.3.3 (L3132) | Public content endpoints must respond within 300 ms at the 95th percentile under the load assumption in §1.8, and must be served from cache where possible. | — | Content | — | Public content endpoints (§15.3) | Public | AT-CNT-10, AT-SYS-02 | Partial |
| FR-API-18 | 15.3.4 (L3136) | The event payload must not include Team A's editorial fields — paradox name, one-line hook, illustration key, short title. | — | Content | RegisterableEvent, ScheduleSlot (PROPOSED, TB-05) | GET /api/events; GET /api/events/:slug; GET /api/schedule | Public | AT-CNT-11 | Tested |
| FR-API-19 | 15.3.4 (L3138) | The `slug` must therefore be stable once an event is published, because it is the join key between Team B's facts and Team A's presentation. | — | Content | RegisterableEvent, ScheduleSlot (PROPOSED, TB-05) | PATCH /api/admin/events/:id (confirm_slug_change, TB-36); GET /api/events | Public read; Admin confirms slug change | AT-CNT-12 | Tested |
| FR-API-19a | 15.4.1 (L3158) | The system must expose a pre-checkout validation endpoint, `POST /api/registrations/validate`, which runs every check in §5.2.1 and returns the computed total without… | B-36 (unconfirmed) | Registration | RegistrationOrder, OrderLineItem, Registration, CapacityReservation | POST /api/registrations/validate | Participant (own) | AT-REG-03i | Partial |
| FR-API-20 | 15.4.1 (L3160) | `POST /api/registrations` must accept a multi-event payload and must, on success, create a `RegistrationOrder` with one line item per event, reserve capacity for all of… | — | Registration | RegistrationOrder, OrderLineItem, Registration, CapacityReservation | POST /api/registrations | Participant (own) | AT-REG-03a | Tested |
| FR-API-20a | 15.4.1 (L3179) | Where any selected event fails validation, the endpoint must return `409` with code `CHECKOUT_BLOCKED`, must not create an order or reserve capacity, and must list every… | — | Registration | RegistrationOrder, OrderLineItem, Registration, CapacityReservation | POST /api/registrations | Participant (own) | AT-REG-03 | Tested |
| FR-API-20b | 15.4.1 (L3193) | Payment initiation for the `REGISTRATION` flow must take the order ID as its target, never a registration ID (FR-PAY-3e). | — | Payments | Payment, RegistrationOrder | POST /api/payments/initiate | Participant (own) | No SRS AT | Tested |
| FR-API-20c | 15.4.1 (L3195) | `GET /api/orders/:id` must return the order, its state, its line items and each child registration's current state, so the frontend can show that two events confirmed… | — | Registration | RegistrationOrder, OrderLineItem, Registration, CapacityReservation | GET /api/orders/:id | Participant (own) | No SRS AT | Partial |
| FR-API-21 | 15.4.1 (L3197) | The registration payload must identify team members by SAP ID or Unique User ID, never by free-text name (FR-TEAM-22). | — | Teams | TeamMember / Invitation | POST /api/registrations | Participant (own) | No SRS AT | Tested |
| FR-API-22 | 15.4.1 (L3199) | `GET /api/teams/lookup` must return only name and account state, must be rate-limited per caller (NFR-SEC-10), and must not return email, mobile or other profile fields… | — | Teams | Account | GET /api/teams/lookup | Participant (own) | No SRS AT | Tested |
| FR-API-23 | 15.4.2 (L3209) | `POST /api/webhooks/payment` must verify the gateway signature before trusting any field (FR-PAY-6), must be idempotent (FR-PAY-7), and must return success to the… | — | Payments | Payment | POST /api/webhooks/payment | Gateway (signature-verified) | No SRS AT | Tested |
| FR-API-24 | 15.4.2 (L3211) | No participant-facing endpoint must be able to mark a payment successful. | — | Payments | Payment | POST /api/payments/initiate; GET /api/payments/:id (cannot mark success) | Participant (own) | No SRS AT | Tested |
| FR-API-25 | 15.4.3 (L3230) | `GET /api/coins/balance` must return confirmed balance, total active holds, and available balance as distinct values (FR-LDG-11), so the frontend never offers a… | — | Coin Ledger | LedgerEntry, Hold | GET /api/coins/balance | Participant (own) | No SRS AT | Tested |
| FR-API-26 | 15.4.3 (L3232) | `POST /api/topups/initiate` must return the terms required by FR-TOP-22 and must require their acknowledgement in the request. | — | Top-ups | PROPOSED: TopUp (TB-14) | POST /api/topups/initiate | Participant (own) | No SRS AT | Tested |
| FR-API-27 | 15.4.4 (L3245) | `POST /api/redemptions` must be refused where available balance is insufficient, stock is zero, the vendor is suspended, or the configured coin expiry has passed — each… | — | Redemption | Redemption, Hold, InventoryItem, Vendor | POST /api/redemptions | Participant (own) | No SRS AT | Partial |
| FR-API-31a | 15.4a (L3280) | Staff endpoints used on the day — check-in scanning, lab check-in, attempt start, redemption confirmation — must be usable from a mobile web browser on a volunteer's own… | B-28 (unconfirmed) | API (cross-cutting) | — | Staff endpoints (§15.4a) | Staff (role-checked) | AT-API-02 | Partial |
| FR-API-31b | 15.4a (L3282) | Every staff endpoint that scans or looks up a participant must degrade to manual key entry (SAP ID or Unique User ID), so a failed camera or an unreadable code never… | B-28 (unconfirmed) | API (cross-cutting) | — | Staff endpoints (§15.4a) | Staff (role-checked) | AT-API-01 | Partial |
| FR-API-28 | 15.5 (L3288) | The system must distinguish at least these failure kinds by `code`: | B-20 (unconfirmed) | API (cross-cutting) | — | All endpoints (error code catalogue) | — | No SRS AT | Partial |
| FR-API-29 | 15.6 (L3338) | Every rule Team A's form enforces must be independently enforced server-side. | — | API (cross-cutting) | — | POST /api/registrations; POST /api/registrations/validate; POST /api/auth/signup/*; PATCH /api/auth/profile | System | AT-SEC-02 | Partial |
| FR-API-30 | 15.6 (L3356) | The server must additionally enforce what the frontend cannot: duplicate registration, capacity, eligibility from configuration, account activation state, team type… | — | API (cross-cutting) | — | POST /api/registrations; POST /api/registrations/validate; POST /api/auth/signup/*; PATCH /api/auth/profile | System | No SRS AT | Tested |
| FR-API-31 | 15.7 (L3378) | Until items 1, 2, 3 and 10 are implemented on the frontend, registration cannot function end to end. | B-11 (unconfirmed) | API (cross-cutting) | — | §15.7 items 1, 2, 3 and 10 (Team A frontend) | Team A (frontend change) | No SRS AT | Pending |

### §16 Data Model

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-DATA-28 | 16.2 (L3486) | `security_state` must be read on every authenticated request by the single enforcement layer of FR-RBAC-14o. | B-69 (unconfirmed) | Access Control | Account (security_state) | All authenticated endpoints | — | AT-ACC-53 | Tested |
| FR-DATA-25 | 16.2 (L3502) | An OTP must be stored as a hash. | B-67 (unconfirmed) | Identity & Accounts | EmailOtp (code_hash) | — | — | AT-ACC-35 | Tested |
| FR-DATA-26 | 16.2 (L3504) | A unique partial constraint must prevent more than one unconsumed, unexpired OTP per `(account, purpose)`, so a fresh request supersedes rather than accumulates. | — | Identity & Accounts | EmailOtp (partial unique constraint) | — | — | No SRS AT | Tested |
| FR-DATA-29 | 16.2 (L3520) | The token or temporary password must be stored only as a hash. | — | Identity & Accounts | CredentialSetupToken (token_hash) | — | — | AT-ACC-56 | Tested |
| FR-DATA-30 | 16.2 (L3522) | At most one `CredentialSetupToken` per account must be unconsumed and unexpired at a time; issuing a new one supersedes the previous. | B-70 (unconfirmed) | Identity & Accounts | CredentialSetupToken (one live token per account) | — | — | No SRS AT | Tested |
| FR-DATA-27 | 16.2 (L3533) | The reset token must be single-use and short-lived, and must be consumed in the same transaction that writes the new password hash. | B-67 (unconfirmed) | Identity & Accounts | PasswordResetToken | — | — | AT-ACC-30 | Tested |
| FR-DATA-1 | 16.2 (L3550) | `slug` must be unique and stable once published (FR-API-19). | — | Configuration | RegisterableEvent (slug) | — | — | No SRS AT | Tested |
| FR-DATA-2 | 16.2 (L3570) | A unique constraint must prevent two active registrations for the same participant and event (`DUPLICATE_REGISTRATION`). | — | Registration | Registration (unique active per participant and event) | — | — | AT-REG-13 | Tested |
| FR-DATA-2a | 16.2 (L3607) | An order's line items must be unique per event. | — | Payments | OrderLineItem (unique per order and event) | — | — | AT-REG-03k | Tested |
| FR-DATA-2b | 16.2 (L3609) | `RegistrationOrder.total_amount` must equal the sum of its line items' `fee_amount`. | — | Payments | RegistrationOrder (total_amount), OrderLineItem (fee_amount) | — | — | AT-PAY-23 | Partial |
| FR-DATA-2c | 16.2 (L3611) | Available capacity must be computable as limit minus confirmed occupancies minus `ACTIVE` reservations, efficiently enough to evaluate on every checkout validation… | B-37 (unconfirmed) | Registration | CapacityReservation, RegisterableEvent | — | — | No SRS AT | Tested |
| FR-DATA-2d | 16.2 (L3613) | A unique constraint must prevent two `ACTIVE` reservations for the same order and event. | B-37 (unconfirmed) | Registration | CapacityReservation (unique ACTIVE per order and event) | — | — | No SRS AT | Pending |
| FR-DATA-3 | 16.2 (L3621) | A unique constraint must prevent one account holding an active membership on two teams for the same event (`MEMBER_ALREADY_ON_TEAM`, FR-TEAM-32). | — | Teams | TeamMember / Invitation (unique active membership per event) | — | — | AT-TEAM-08 | Tested |
| FR-DATA-3a | 16.2 (L3627) | For the `REGISTRATION` flow, `target_type` must be `REGISTRATION_ORDER` and `target_id` the order's ID — never an individual registration (FR-PAY-3e). | — | Payments | Payment (target_type, target_id) | — | — | AT-PAY-22 | Tested |
| FR-DATA-4 | 16.2 (L3629) | A unique constraint on `gateway_payment_id` must prevent duplicate processing of one gateway payment. | — | Payments | Payment (gateway_payment_id unique) | — | — | No SRS AT | Tested |
| FR-DATA-5 | 16.2 (L3635) | `idempotency_key` must carry a unique constraint (FR-LDG-5). | — | Coin Ledger | LedgerEntry (idempotency_key unique) | — | — | AT-PAY-08 | Tested |
| FR-DATA-6 | 16.2 (L3637) | The ledger table must be append-only at the database privilege level: the application's role has `INSERT` and `SELECT`, and no `UPDATE` or `DELETE` (FR-LDG-12). | — | Coin Ledger | LedgerEntry (INSERT/SELECT only for app role) | — | No role may update or delete | AT-RBAC-14, AT-PAY-13 | Tested |
| FR-DATA-7 | 16.2 (L3639) | Indexes must support: entries by participant ordered by time; lookup by idempotency key; lookup by correlation ID; aggregation by transaction type and date for §14. | — | Coin Ledger | LedgerEntry (indexes) | — | — | No SRS AT | Tested |
| FR-DATA-8 | 16.2 (L3654) | Available balance must be computable as confirmed balance minus the sum of `ACTIVE` holds, efficiently enough to evaluate on every spend (FR-LDG-11). | — | Coin Ledger | Hold, LedgerEntry | — | — | No SRS AT | Tested |
| FR-DATA-9 | 16.2 (L3681) | A unique constraint must prevent two reward entries for one attempt (FR-SQ-52). | — | SideQuest | Attempt (reward_entry_id unique) | — | — | AT-SQ-17 | Tested |
| FR-DATA-10 | 16.2 (L3689) | `ProctorFlag` must be append-only. | — | SideQuest | ProctorFlag (append-only) | — | — | No SRS AT | Tested |
| FR-DATA-11a | 16.2 (L3715) | A `MysteryQuestConfig` must not be offered to participants unless its state is `ACTIVE` and it has an `approved_by` (FR-SQ-56a). | B-44 (unconfirmed) | SideQuest | MysteryQuestConfig (state, approved_by) | — | — | AT-SQ-51 | Tested |
| FR-DATA-11b | 16.2 (L3717) | Every Mystery Quest `Attempt` must reference the `MysteryQuestConfig` and its version in force when the attempt began, so a later edit cannot change the terms already… | B-44 (unconfirmed) | SideQuest | Attempt (mystery_config_id, mystery_config_version) | — | — | AT-SQ-52 | Tested |
| FR-DATA-11c | 16.2 (L3719) | `expected_answer` must never appear in any participant-facing API response. | B-44 (unconfirmed) | SideQuest | MysteryQuestConfig (expected_answer) | Every participant-facing response (field excluded) | — | AT-SQ-53 | Tested |
| FR-DATA-11d | 16.2 (L3727) | A constraint must enforce the `is_free` invariant: `is_free = true` requires `acceptance_fee = 0`; `is_free = false` requires `acceptance_fee > 0`. | B-49 (unconfirmed) | Challenges | ChallengeDefinition (is_free, acceptance_fee check constraint) | — | — | No SRS AT | Pending |
| FR-DATA-11 | 16.2 (L3731) | `terms_snapshot` must capture the challenge's terms as at assignment, so a later edit to the definition cannot change what the participant accepted (FR-CHL-4). | — | Challenges | ChallengeAssignment (terms_snapshot) | — | — | AT-CHL-16 | Pending |
| FR-DATA-12 | 16.2 (L3733) | A unique constraint must prevent two reward entries for one assignment (FR-CHL-26). | — | Challenges | ChallengeAssignment (reward_entry_id unique) | — | — | AT-CHL-15 | Pending |
| FR-DATA-13 | 16.2 (L3749) | Stock decrement must occur under a row lock on `InventoryItem` inside the redemption transaction (FR-RDM-21). | — | Redemption | InventoryItem (row lock) | — | — | No SRS AT | Partial |
| FR-DATA-14 | 16.2 (L3757) | A unique constraint on `Occupant.account_id` across active applications must prevent double accommodation (FR-ACM-5). | — | Accommodation | Occupant (account unique across active applications) | — | — | AT-ACM-05 | Tested |
| FR-DATA-15 | 16.2 (L3759) | A check constraint or equivalent must enforce that all occupants of one application share one gender (FR-ACM-7). | — | Accommodation | AccommodationApplication (gender), Occupant | — | — | AT-ACM-03 | Tested |
| FR-DATA-16 | 16.2 (L3773) | The audit table must be append-only at the database privilege level, as the ledger is (FR-AUD-3, FR-DATA-6). | — | Audit | AuditLog (INSERT/SELECT only for app role) | — | No role may update or delete | AT-RBAC-15 | Tested |
| FR-DATA-17 | 16.2 (L3775) | Indexes must support retrieval by actor, by participant, by correlation ID, by action type and by date range (FR-AUD-4). | — | Audit | AuditLog (indexes) | — | — | No SRS AT | Tested |
| FR-DATA-18 | 16.2 (L3779) | Configuration must be versioned. | — | Configuration | Configuration — PROPOSED: PlatformSettings + history (TB-02) | — | — | No SRS AT | Partial |
| FR-DATA-19 | 16.3 (L3783) | Every monetary value must be stored as an integer in paise. | — | Data (cross-cutting) | All entities | — | — | No SRS AT | Partial |
| FR-DATA-20 | 16.3 (L3785) | Every timestamp must be stored with timezone information. | B-14 (unconfirmed) | Data (cross-cutting) | All entities | — | — | No SRS AT | Partial |
| FR-DATA-21 | 16.3 (L3787) | Soft deletion must be used for configuration entities that settled records reference — events, challenge definitions, inventory items — so that history remains… | B-19 (unconfirmed) | Data (cross-cutting) | All entities | — | — | No SRS AT | Partial |
| FR-DATA-22 | 16.3 (L3789) | Every table whose rows are created by a user action must carry `created_at` and, where mutable, `updated_at`. | — | Data (cross-cutting) | All entities | — | — | No SRS AT | Partial |
| FR-DATA-23 | 16.3 (L3791) | Uploaded file references (`*_ref` fields) must point to storage outside the web root, with system-generated filenames (FR-SEC-1). | — | Data (cross-cutting) | *_ref fields; PROPOSED: StoredFile (TB-11) | — | — | No SRS AT | Tested |
| FR-DATA-24 | 16.3 (L3793) | The database must enforce referential integrity with foreign keys. | — | Data (cross-cutting) | All entities | — | — | No SRS AT | Partial |

### §18 Deployment and Release Checklist

| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |
|---|---|---|---|---|---|---|---|---|---|
| FR-SYS-7 | 18.7 (L4432) | Any deployment must be rollback-capable. | — | Platform (deployment) | LedgerEntry, AuditLog | — | — | No SRS AT | Pending |
| FR-SYS-8 | 18.7 (L4434) | Database migrations must be forward-only in effect: a migration that cannot be reversed without data loss must be applied only outside registration and festival hours,… | — | Platform (deployment) | LedgerEntry, AuditLog | — | — | No SRS AT | Pending |

## 2. Acceptance-test index

Every §17 acceptance test, with the requirements its Req column cites (ranges expanded) and any section-only references.


### §17.1 Accounts and identity

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-ACC-01 | L3804 | NMIMS signup with valid details | FR-TEAM-4 | Partial |
| AT-ACC-02 | L3805 | Correct OTP entered | FR-TEAM-4, FR-TEAM-17 | Tested |
| AT-ACC-03 | L3806 | Expired OTP entered | NFR-SEC-9 | Tested |
| AT-ACC-04 | L3807 | Same OTP reused after success | NFR-SEC-9 | Tested |
| AT-ACC-05 | L3808 | OTP requested repeatedly | NFR-SEC-9 | Tested |
| AT-ACC-06 | L3809 | Signup with an email already registered | FR-TEAM-7 | Tested |
| AT-ACC-07 | L3810 | Signup with a SAP ID already registered | FR-TEAM-7 | Tested |
| AT-ACC-08 | L3811 | SAP ID of 7 digits submitted | FR-TEAM-3 | Tested |
| AT-ACC-09 | L3812 | External signup without ID document | FR-TEAM-10 | Tested |
| AT-ACC-10 | L3813 | External signup with all details | FR-TEAM-8, FR-TEAM-11 | Partial |
| AT-ACC-11 | L3814 | Admin approves an external request | FR-TEAM-12 | Tested |
| AT-ACC-12 | L3815 | Admin rejects an external request | FR-TEAM-13 | Tested |
| AT-ACC-13 | L3816 | `PENDING_APPROVAL` account attempts to pay | FR-TEAM-15 | Pending |
| AT-ACC-14 | L3817 | Password stored | NFR-SEC-1 | Tested |
| AT-ACC-15 | L3818 | Participant changes email | FR-TEAM-50 | Tested |
| AT-ACC-16 | L3819 | Unique User IDs of several accounts compared | FR-TEAM-19 | Tested |
| AT-ACC-17 | L3820 | `SUSPENDED` account attempts to register, earn or spend | §6.1 | Partial |
| AT-ACC-18 | L3821 | External signup submitted | FR-TEAM-8a, FR-TEAM-8b | Tested |
| AT-ACC-19 | L3822 | External OTP verified | FR-TEAM-8a | Tested |
| AT-ACC-20 | L3823 | External account approved | FR-TEAM-12 | Tested |
| AT-ACC-21 | L3824 | Password reset requested with a registered identifier | FR-TEAM-15c | Tested |
| AT-ACC-22 | L3825 | Reset requested for an identifier that does not exist | FR-TEAM-15i | Tested |
| AT-ACC-23 | L3826 | Reset completed with mismatched password confirmation | FR-TEAM-15d | Tested |
| AT-ACC-24 | L3827 | Reset completed successfully | FR-TEAM-15f, FR-TEAM-15g | Tested |
| AT-ACC-25 | L3828 | Login attempted with the new credentials after reset | FR-TEAM-15b step 7 | Tested |
| AT-ACC-26 | L3829 | Login attempted with the old password after reset | FR-TEAM-15f | Tested |
| AT-ACC-27 | L3830 | A signup OTP is offered to the reset endpoint | FR-TEAM-15j | Tested |
| AT-ACC-28 | L3831 | A reset OTP is offered to the signup-verification endpoint | FR-TEAM-15j | Tested |
| AT-ACC-29 | L3832 | Reset OTP reused after a successful reset | FR-TEAM-15k | Tested |
| AT-ACC-30 | L3833 | Reset token reused | FR-DATA-27 | Tested |
| AT-ACC-31 | L3834 | Reset attempted on a `SUSPENDED` account | FR-TEAM-15n | Tested |
| AT-ACC-32 | L3835 | Reset attempted on a `PENDING_OTP` account | FR-TEAM-15n | Tested |
| AT-ACC-33 | L3836 | Password successfully changed | FR-TEAM-15h | Tested |
| AT-ACC-34 | L3837 | Reset requests fired repeatedly | FR-TEAM-15l | Tested |
| AT-ACC-35 | L3838 | OTP row inspected in the database | FR-DATA-25 | Tested |
| AT-ACC-36 | L3839 | Staff account created with a setup link | FR-RBAC-14a, FR-RBAC-14d | Tested |
| AT-ACC-37 | L3840 | Login attempted while `PENDING_PASSWORD_SETUP` | FR-RBAC-14d | Tested |
| AT-ACC-38 | L3841 | Setup link used | FR-RBAC-14b | Tested |
| AT-ACC-39 | L3842 | Setup link reused | FR-RBAC-14b | Tested |
| AT-ACC-40 | L3843 | Setup link used after its expiry | FR-RBAC-14b | Tested |
| AT-ACC-41 | L3844 | Admin reissues a setup link | FR-RBAC-14c | Tested |
| AT-ACC-42 | L3845 | Temporary password issued | FR-RBAC-14e | Tested |
| AT-ACC-43 | L3846 | Two temporary passwords issued, to different accounts and to the same account twice | FR-RBAC-14f | Tested |
| AT-ACC-44 | L3847 | Temporary password shown to Admin, then the page reloaded | FR-RBAC-14h, FR-RBAC-14m | Tested |
| AT-ACC-45 | L3848 | Unused temporary password after its expiry window | FR-RBAC-14g | Tested |
| AT-ACC-46 | L3849 | Account in `MUST_CHANGE_PASSWORD` calls a participant endpoint directly, bypassing the frontend | FR-RBAC-14o, FR-RBAC-14r | Tested |
| AT-ACC-47 | L3850 | Same account calls a staff endpoint, an admin endpoint and a read-only account-scoped endpoint | FR-RBAC-14o | Tested |
| AT-ACC-48 | L3851 | Same account calls each of the four allowlisted endpoints | FR-RBAC-14p | Tested |
| AT-ACC-49 | L3852 | A newly added authenticated endpoint is tested without any annotation | FR-RBAC-14q | Tested |
| AT-ACC-50 | L3853 | Frontend redirect to the password screen ignored; the API called directly instead | FR-RBAC-14r | Tested |
| AT-ACC-51 | L3854 | An endpoint attempts to clear `security_state` without a password change | FR-RBAC-14s | Tested |
| AT-ACC-52 | L3855 | Session established, then Admin forces a reset | FR-RBAC-14l, FR-RBAC-14t | Tested |
| AT-ACC-53 | L3856 | Admin forces a reset while the target is mid-session | FR-DATA-28 | Tested |
| AT-ACC-54 | L3857 | Session invalidated server-side, then its cookie replayed verbatim from a saved request | NFR-SEC-2a | Tested |
| AT-ACC-55 | L3858 | Staff member uses the participant reset flow | FR-RBAC-14k, FR-TEAM-15o | Tested |
| AT-ACC-56 | L3859 | Setup token and temporary password rows inspected in the database | FR-DATA-29 | Tested |

### §17.2 Access control

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-RBAC-01 | L3865 | Participant calls an Admin configuration endpoint directly | FR-RBAC-3 | Tested |
| AT-RBAC-02 | L3866 | Event Coordinator edits an event outside their assigned scope | FR-RBAC-6 | Tested |
| AT-RBAC-03 | L3867 | Event Coordinator attempts SideQuest configuration without SideQuest Manager permission | §2.2.4 | Tested |
| AT-RBAC-04 | L3868 | Coin Manager attempts to change a coin rule | §2.2.2 | Partial |
| AT-RBAC-05 | L3869 | Coin Manager attempts to change an expiry date | FR-TOP-20 | Tested |
| AT-RBAC-06 | L3870 | SideQuest Manager attempts to credit coins directly | FR-SQ-53 | Tested |
| AT-RBAC-07 | L3871 | Proctor attempts to credit, debit or reverse coins | FR-RBAC-11, FR-SQ-43 | Tested |
| AT-RBAC-08 | L3872 | Proctor attempts to delete an attempt or an audit record | FR-RBAC-11 | Tested |
| AT-RBAC-09 | L3873 | Proctor attempts to edit their own earlier flag | FR-RBAC-11 | Tested |
| AT-RBAC-10 | L3874 | Proctor permission revoked mid-session | FR-RBAC-16 | Partial |
| AT-RBAC-11 | L3875 | Proctor grant with an expiry passes its expiry | FR-RBAC-9 | Tested |
| AT-RBAC-12 | L3876 | Volunteer attempts any coin or configuration action | §2.2.5 | Tested |
| AT-RBAC-13 | L3877 | Vendor attempts to view a participant's coin history | §2.2.6, NFR-PRIV-1 | Pending |
| AT-RBAC-14 | L3878 | Admin attempts to delete a ledger entry | FR-RBAC-13, FR-DATA-6 | Tested |
| AT-RBAC-15 | L3879 | Admin attempts to delete an audit record | FR-AUD-3, FR-DATA-16 | Tested |
| AT-RBAC-16 | L3880 | Vendor self-signup attempted | FR-RBAC-7 | Tested |
| AT-RBAC-17 | L3881 | Repeated failed logins | FR-RBAC-15 | Tested |

### §17.3 Configuration

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-CFG-01 | L3887 | Search the codebase for hardcoded events, fees, team sizes or capacities | FR-CFG-1 | Tested |
| AT-CFG-02 | L3888 | Admin sets festival to 4 days | FR-SYS-5, FR-API-16 | Tested |
| AT-CFG-03 | L3889 | Festival dates unset | FR-SYS-6, FR-API-17 | Tested |
| AT-CFG-04 | L3890 | Admin creates a Parent Exhibit with 5 sub-events, each with its own cap | FR-CFG-2, FR-CFG-4 | Tested |
| AT-CFG-05 | L3891 | Admin changes a Base Coin reward after coins were issued | FR-CFG-14 | Tested |
| AT-CFG-06 | L3892 | Admin changes the conversion rate after top-ups exist | FR-TOP-4 | Tested |
| AT-CFG-07 | L3893 | Any configuration change | FR-CFG-13 | Partial |
| AT-CFG-08 | L3894 | Event with an open-ended slot (`end: null`) | FR-CFG-7, FR-API-14 | Tested |
| AT-CFG-09 | L3895 | Registration attempted on an event in `PUBLISHED` | FR-CFG-18 | Tested |
| AT-CFG-10 | L3896 | Registration attempted outside the registration window | FR-CFG-18 | Tested |
| AT-CFG-11 | L3897 | Admin finalises an event with an unresolved flagged attempt | FR-CFG-17 | Tested |

### §17.4 Registration

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-REG-01 | L3903 | Participant with `PENDING_OTP` account attempts registration | FR-REG-2 | Tested |
| AT-REG-02 | L3904 | One submission selecting 3 events | FR-REG-4 | Tested |
| AT-REG-03 | L3905 | One submission where one of three events is full | FR-REG-5a, FR-API-20a | Tested |
| AT-REG-03a | L3906 | Submission of three valid paid events | FR-REG-4a, FR-REG-5b, FR-API-20 | Tested |
| AT-REG-03b | L3907 | Order's combined payment confirmed by webhook | FR-REG-6b | Tested |
| AT-REG-03c | L3908 | Order containing one solo and one team event, paid | FR-REG-6c | Tested |
| AT-REG-03d | L3909 | Base Coins checked after an order is paid but before a team event confirms | FR-REG-6d | Tested |
| AT-REG-03e | L3910 | Order left unpaid past the provisional-hold period | FR-REG-5c, FR-REG-13 | Tested |
| AT-REG-03f | L3911 | Two simultaneous multi-event checkouts competing for one event's last place | FR-REG-5d | Partial |
| AT-REG-03g | L3912 | Capacity queried while another order holds an active reservation | FR-REG-10b | Tested |
| AT-REG-03h | L3913 | One child registration voids at roster lock; order checked | FR-REG-6, FR-REG-6f | Tested |
| AT-REG-03i | L3914 | `POST /api/registrations/validate` called | FR-API-19a | Pending |
| AT-REG-03j | L3915 | Order with a zero total (all events free) | FR-PAY-3f | Tested |
| AT-REG-03k | L3916 | Order containing two line items for the same event | FR-DATA-2a | Tested |
| AT-REG-04 | L3917 | Paid team registration with one invitation outstanding | FR-REG-8, FR-REG-18 | Tested |
| AT-REG-05 | L3918 | Last invitation accepted on a paid team registration | FR-REG-7 | Tested |
| AT-REG-06 | L3919 | Team of 4 confirms on an event with a 50-coin Base reward | FR-REG-16, FR-REG-17 | Tested |
| AT-REG-07 | L3920 | Solo registration confirms | FR-REG-15 | Tested |
| AT-REG-08 | L3921 | Confirmation of a registration whose reservation was already converted | FR-REG-7, FR-REG-10a | Tested |
| AT-REG-09 | L3922 | Capacity reached | FR-REG-11 | Tested |
| AT-REG-10 | L3923 | Admin raises a capacity limit | FR-REG-11 | Tested |
| AT-REG-11 | L3924 | A confirmed registration is cancelled | FR-REG-12 | Partial |
| AT-REG-12 | L3925 | Registration left in `PENDING_PAYMENT` past the provisional-hold period | FR-REG-13 | Tested |
| AT-REG-13 | L3926 | Duplicate registration attempted for the same event | FR-DATA-2 | Tested |
| AT-REG-14 | L3927 | Event requires third-year students; second-year registers | FR-CFG-10 | Tested |
| AT-REG-15 | L3928 | Team event where one member fails eligibility | FR-CFG-11 | Tested |
| AT-REG-16 | L3929 | Participant attempts to cancel their own registration | FR-REG-33 | Partial |
| AT-REG-17 | L3930 | Refund requested for a registration payment | FR-REG-34 | Partial |
| AT-REG-18 | L3931 | Admin cancels a confirmed registration | FR-REG-36 | Partial |
| AT-REG-19 | L3932 | Admin cancels a registration whose Base Coins were already spent | FR-REG-37, FR-LDG-10 | Partial |
| AT-REG-20 | L3933 | Participant registers for two events in the same time slot | FR-REG-44 | Tested |

### §17.5 Teams

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-TEAM-01 | L3939 | Team member submitted as a free-text name | FR-TEAM-22 | Tested |
| AT-TEAM-02 | L3940 | Leader enters a SAP ID with no account | FR-TEAM-24 | Tested |
| AT-TEAM-03 | L3941 | Leader enters a valid SAP ID | FR-TEAM-23, FR-TEAM-26 | Tested |
| AT-TEAM-04 | L3942 | Member lookup response inspected | FR-TEAM-25 | Tested |
| AT-TEAM-05 | L3943 | Leader performs many lookups rapidly | NFR-SEC-10 | Tested |
| AT-TEAM-06 | L3944 | External participant invited to an NMIMS team | FR-TEAM-33 | Tested |
| AT-TEAM-07 | L3945 | All-external team led by an external participant | FR-TEAM-34 | Pending |
| AT-TEAM-08 | L3946 | Participant invited to a second team for the same event | FR-TEAM-32, FR-DATA-3 | Tested |
| AT-TEAM-09 | L3947 | Participant joins teams for two different events | FR-TEAM-31 | Tested |
| AT-TEAM-10 | L3948 | Member declines an invitation | FR-TEAM-29 | Tested |
| AT-TEAM-11 | L3949 | Member attempts to leave a team | FR-TEAM-36 | Tested |
| AT-TEAM-12 | L3950 | Non-leader member attempts to add someone | FR-TEAM-35 | Tested |
| AT-TEAM-13 | L3951 | Leader removes a member | FR-TEAM-37 | Tested |
| AT-TEAM-14 | L3952 | Attempt to remove the leader | FR-TEAM-38 | Tested |
| AT-TEAM-15 | L3953 | Addition exceeding the event's maximum team size | FR-TEAM-39 | Tested |
| AT-TEAM-16 | L3954 | Roster change attempted after roster lock | FR-TEAM-42 | Tested |
| AT-TEAM-17 | L3955 | Roster lock passes with an invitation still outstanding | FR-TEAM-43, FR-TEAM-44 | Tested |
| AT-TEAM-18 | L3956 | Roster lock passes with a team below minimum size | FR-TEAM-43 | Tested |
| AT-TEAM-19 | L3957 | Pre-lock at-risk report requested | FR-TEAM-45 | Tested |
| AT-TEAM-20 | L3958 | Member attempts to pay their own share | FR-TEAM-46 | Pending |

### §17.6 Payments and ledger

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-PAY-01 | L3964 | Coins offered as payment for a registration fee | FR-PAY-1 | Partial |
| AT-PAY-02 | L3965 | Client-side success page reported without a webhook | FR-PAY-5 | Tested |
| AT-PAY-03 | L3966 | Webhook with an invalid signature | FR-PAY-6 | Tested |
| AT-PAY-04 | L3967 | Same webhook delivered three times | FR-PAY-7 | Partial |
| AT-PAY-05 | L3968 | Payment left `PENDING` past the timeout | FR-PAY-11 | Partial |
| AT-PAY-06 | L3969 | Attempt to apply a top-up payment to a registration | FR-PAY-3 | Partial |
| AT-PAY-07 | L3970 | Ledger balance recomputed from entries | FR-LDG-2 | Tested |
| AT-PAY-08 | L3971 | Two ledger writes with the same idempotency key | FR-LDG-5, FR-LDG-6, FR-DATA-5 | Tested |
| AT-PAY-09 | L3972 | Ledger write fails inside a business transaction | FR-LDG-8 | Tested |
| AT-PAY-10 | L3973 | Two concurrent redemptions against one balance sufficient for only one | FR-LDG-9 | Partial |
| AT-PAY-11 | L3974 | Debit exceeding available balance | FR-LDG-10 | Tested |
| AT-PAY-12 | L3975 | Participant with coins under hold attempts to spend them elsewhere | FR-LDG-11 | Tested |
| AT-PAY-13 | L3976 | `UPDATE` or `DELETE` issued against the ledger table as the application role | FR-LDG-12, FR-DATA-6 | Tested |
| AT-PAY-14 | L3977 | A transaction is corrected | FR-LDG-13, FR-LDG-14 | Tested |
| AT-PAY-15 | L3978 | Manual credit above the approval threshold | FR-LDG-16 | Tested |
| AT-PAY-16 | L3979 | Coin Manager attempts to reverse a settled transaction without Admin | FR-LDG-17 | Tested |
| AT-PAY-17 | L3980 | Manual adjustment without a reason | FR-LDG-15 | Tested |
| AT-PAY-18 | L3981 | Hold left unsettled past its expiry | FR-LDG-19 | Tested |
| AT-PAY-19 | L3982 | Reconciliation run against the gateway | FR-PAY-10, FR-ANL-16 | Partial |
| AT-PAY-20 | L3983 | A gateway-confirmed payment the system never processed, resolved by Admin | FR-ANL-17 | Partial |

### §17.7 SideQuest

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-SQ-01 | L3989 | Participant with a 1-attempt limit starts a second attempt the same day | FR-SQ-7, FR-SQ-15 | Tested |
| AT-SQ-02 | L3990 | Admin changes the daily attempt limit | FR-SQ-7 | Tested |
| AT-SQ-03 | L3991 | Participant with attempts remaining checks in | FR-SQ-14 | Tested |
| AT-SQ-04 | L3992 | Participant without a `CONFIRMED` SideQuest registration checks in | FR-SQ-16 | Tested |
| AT-SQ-05 | L3993 | Ineligible participant checks in | FR-SQ-16 | Pending |
| AT-SQ-06 | L3994 | Limits set by day, event and campaign all apply | FR-SQ-9 | Tested |
| AT-SQ-07 | L3995 | Participant-specific limit override applied | FR-SQ-10 | Tested |
| AT-SQ-08 | L3996 | Attempt started outside the configured operating window | FR-SQ-6 | Tested |
| AT-SQ-09 | L3997 | Window closes mid-attempt | FR-SQ-6 | Tested |
| AT-SQ-10 | L3998 | Operating window configured differently per day | FR-SQ-5 | Tested |
| AT-SQ-11 | L3999 | Attempt start recorded | FR-SQ-20 | Tested |
| AT-SQ-12 | L4000 | Result reports a terminal other than the assigned one | FR-SQ-21, FR-SQ-38 | Tested |
| AT-SQ-13 | L4001 | Two concurrent attempts on one terminal | FR-SQ-22 | Tested |
| AT-SQ-14 | L4002 | Participant attempts to upload their own result file | FR-SQ-29 | Tested |
| AT-SQ-15 | L4003 | Result file with an invalid SAP ID | FR-SQ-31 | Tested |
| AT-SQ-16 | L4004 | Result file matched on name alone | FR-SQ-31 | Tested |
| AT-SQ-17 | L4005 | Duplicate result upload for one attempt | FR-SQ-52, FR-DATA-9 | Tested |
| AT-SQ-18 | L4006 | Multi-row result file where one row is invalid | FR-SQ-32 | Tested |
| AT-SQ-19 | L4007 | Result file retained after import | FR-SQ-33 | Tested |
| AT-SQ-20 | L4008 | Result tier differs from the attempt's recorded tier | FR-SQ-26, FR-SQ-36 | Tested |
| AT-SQ-21 | L4009 | Approved attempt | FR-SQ-50, FR-SQ-52 | Tested |
| AT-SQ-22 | L4010 | Flagged attempt | FR-SQ-40 | Tested |
| AT-SQ-23 | L4011 | Unresolved flagged attempt left at end of day | FR-SQ-44, FR-SQ-45 | Tested |
| AT-SQ-24 | L4012 | Admin force-settles an unresolved flag | FR-SQ-46 | Tested |
| AT-SQ-25 | L4013 | Clean external result with a valid proctor flag | FR-RBAC-12, FR-SQ-1 | Tested |
| AT-SQ-26 | L4014 | Post-reward flag raised | FR-SQ-47, FR-SQ-48 | Tested |
| AT-SQ-27 | L4015 | Post-reward reversal approved | FR-SQ-48, FR-SQ-49 | Tested |
| AT-SQ-28 | L4016 | Participant's first approved SideQuest completion | FR-SQ-51 | Tested |
| AT-SQ-29 | L4017 | Every proctor action inspected in audit history | FR-RBAC-10, FR-AUD-1 | Tested |
| AT-SQ-30 | L4018 | Day 1 and Day 2 leaderboards compared | FR-SQ-60 | Tested |
| AT-SQ-31 | L4019 | Flagged and disqualified attempts checked against the leaderboard | FR-SQ-61 | Tested |
| AT-SQ-32 | L4020 | Settled leaderboard inspected after a later reversal | FR-SQ-65 | Tested |
| AT-SQ-33 | L4021 | Mystery Quest configured as inactive for a day | FR-SQ-55 | Pending |
| AT-SQ-34 | L4022 | Mystery Quest requested before its opening time | FR-SQ-58 | Pending |
| AT-SQ-35 | L4023 | Coin Manager proposes a Mystery Quest and activates it without Admin | FR-SQ-56, FR-SQ-56a | Tested |
| AT-SQ-35a | L4024 | Mystery Quest configured at a different difficulty level from the Typing Quest's tiers | FR-SQ-54a | Pending |
| AT-SQ-35b | L4025 | `IN_SYSTEM` Mystery Quest completed automatically | FR-SQ-55c | Tested |
| AT-SQ-35c | L4026 | `STAFF_VERIFIED` Mystery Quest with a proctor flag raised | FR-SQ-55d | Tested |
| AT-SQ-35d | L4027 | Mystery Quest configuration edited after an attempt was made | FR-SQ-56b | Pending |
| AT-SQ-35e | L4028 | Each of the seven activity kinds exercised | FR-SQ-55a, FR-SQ-55b | Pending |
| AT-SQ-36 | L4029 | Attempt counted at 23:50 IST vs 00:10 IST | FR-SQ-12 | Tested |

### §17.8 Challenges

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-CHL-01 | L4035 | Challenge assigned | FR-CHL-12, FR-CHL-13 | Pending |
| AT-CHL-02 | L4036 | Unapproved pool used for assignment | FR-CHL-3 | Pending |
| AT-CHL-03 | L4037 | Challenge assigned before the participant's first passed SideQuest | FR-CHL-11 | Pending |
| AT-CHL-04 | L4038 | Participant completes their daily challenge and seeks another | FR-CHL-14 | Pending |
| AT-CHL-05 | L4039 | Challenge marked `is_free: true` | FR-CHL-7e | Pending |
| AT-CHL-05a | L4040 | Challenge with `is_free: false` and a fee of 0 | FR-CHL-7e | Pending |
| AT-CHL-05b | L4041 | Challenge with neither `is_free: true` nor a positive fee | FR-CHL-7f | Pending |
| AT-CHL-05c | L4042 | Fractional fee configured | FR-CHL-7d | Pending |
| AT-CHL-06 | L4043 | Acceptance fee configured at 5 | FR-CHL-8 | Pending |
| AT-CHL-07 | L4044 | Acceptance attempted with balance below the fee | FR-CHL-9 | Pending |
| AT-CHL-08 | L4045 | Challenge fails after a fee was paid | FR-CHL-10 | Pending |
| AT-CHL-08a | L4046 | Fee proposed by SideQuest Manager, pool not yet Admin-approved | FR-CHL-7, FR-CHL-7a | Pending |
| AT-CHL-08b | L4047 | Fee changed on an already-approved pool | FR-CHL-7b | Pending |
| AT-CHL-08c | L4048 | Fee and reward inspected in the ledger | FR-CHL-7c | Pending |
| AT-CHL-08d | L4049 | Each of the six forfeit cases exercised | FR-CHL-10 | Pending |
| AT-CHL-09 | L4050 | Rejected challenge | FR-CHL-17 | Pending |
| AT-CHL-10 | L4051 | Rejected or expired challenge later satisfied | FR-CHL-27 | Pending |
| AT-CHL-11 | L4052 | Acceptance after the acceptance deadline | FR-CHL-16, §8.6 | Pending |
| AT-CHL-12 | L4053 | Challenge requiring payment by 09:00; browser shows success 08:59, webhook arrives 09:02 | FR-CHL-20 | Pending |
| AT-CHL-13 | L4054 | Challenge requiring payment, webhook confirmed before the deadline | FR-CHL-20 | Pending |
| AT-CHL-14 | L4055 | Duplicate payment callback on a challenge | FR-CHL-21 | Pending |
| AT-CHL-15 | L4056 | Completed challenge | FR-CHL-25, FR-CHL-26, FR-DATA-12 | Pending |
| AT-CHL-16 | L4057 | Challenge definition edited after assignment | FR-CHL-4, FR-DATA-11 | Pending |
| AT-CHL-17 | L4058 | Completion deadline passes with conditions unmet | FR-CHL-23 | Pending |
| AT-CHL-18 | L4059 | Evidence-required challenge completed without review | FR-CHL-22 | Pending |

### §17.9 Predictions

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-PRD-01 | L4065 | Stake placed on an open market | FR-PRD-9 | Tested |
| AT-PRD-02 | L4066 | Stake exceeding available balance | FR-PRD-10 | Tested |
| AT-PRD-03 | L4067 | Stakes totalling above the per-participant maximum | FR-PRD-11 | Tested |
| AT-PRD-04 | L4068 | Stake attempted on a closed market | FR-PRD-5 | Tested |
| AT-PRD-05 | L4069 | Attempt to withdraw or amend a placed stake | FR-PRD-13 | Tested |
| AT-PRD-06 | L4070 | Market settled before the event is `ADMIN_FINALIZED` | FR-PRD-6 | Tested |
| AT-PRD-07 | L4071 | Winning stake settled | FR-PRD-15, FR-PRD-16 | Tested |
| AT-PRD-08 | L4072 | Losing stake settled | FR-PRD-15 | Tested |
| AT-PRD-09 | L4073 | Market voided | FR-PRD-7 | Tested |
| AT-PRD-10 | L4074 | Settlement re-run on a settled market | FR-PRD-18 | Tested |
| AT-PRD-11 | L4075 | Bonus calculation yields a fraction | FR-PRD-17 | Tested |
| AT-PRD-12 | L4076 | Bonus basis changed after a stake was placed | FR-PRD-4 | Tested |
| AT-PRD-13 | L4077 | Coin Manager attempts to change a prediction bonus | FR-PRD-3 | Tested |
| AT-PRD-14 | L4078 | Participant views the market | FR-PRD-22 | Tested |
| AT-PRD-15 | L4079 | Every hold after settlement | FR-PRD-19 | Tested |

### §17.10 Top-ups and expiry

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-TOP-01 | L4085 | Top-up attempted with the conversion rate unset | FR-TOP-3 | Tested |
| AT-TOP-02 | L4086 | `TOPUP_PENDING` recorded | FR-TOP-8 | Tested |
| AT-TOP-03 | L4087 | Top-up webhook confirms success | FR-TOP-9 | Tested |
| AT-TOP-04 | L4088 | Top-up webhook delivered twice | FR-TOP-10 | Tested |
| AT-TOP-05 | L4089 | Rate changed between initiation and webhook | FR-TOP-11 | Tested |
| AT-TOP-06 | L4090 | Refund requested for a top-up | FR-TOP-13 | Tested |
| AT-TOP-07 | L4091 | Coins offered for conversion back to money | FR-TOP-14 | Tested |
| AT-TOP-08 | L4092 | `TOPUP_REVERSAL` attempted by a participant | FR-TOP-15 | Tested |
| AT-TOP-09 | L4093 | `TOPUP_REVERSAL` where coins were already spent | FR-TOP-16 | Tested |
| AT-TOP-10 | L4094 | Expiry sweep runs | FR-TOP-18 | Tested |
| AT-TOP-11 | L4095 | Redemption attempted after the festival end date, with no expiry timestamp reached | FR-TOP-19 | Tested |
| AT-TOP-11a | L4096 | Redemption or stake attempted after the configured expiry timestamp | FR-TOP-19c | Partial |
| AT-TOP-11b | L4097 | No expiry timestamp configured | FR-TOP-19b | Partial |
| AT-TOP-11c | L4098 | Admin extends the expiry before the job runs | FR-TOP-20, FR-TOP-20b | Tested |
| AT-TOP-11d | L4099 | Admin extends the expiry after coins were already expired by a run | FR-TOP-20c | Tested |
| AT-TOP-11e | L4100 | Coin Manager attempts to set or extend an expiry | FR-TOP-20a | Tested |
| AT-TOP-11f | L4101 | Expiry applied to one campaign or coin group | FR-TOP-20 | Tested |
| AT-TOP-12 | L4102 | Top-up screen and confirmation email inspected | FR-TOP-22 | Partial |
| AT-TOP-13 | L4103 | Top-up initiated without acknowledging the terms | FR-TOP-23 | Tested |
| AT-TOP-14 | L4104 | Top-up above the configured per-participant maximum | FR-TOP-6 | Tested |

### §17.11 Redemption and inventory

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-RDM-01 | L4110 | Redemption flow inspected | FR-RDM-8 | Pending |
| AT-RDM-02 | L4111 | Vendor QR inspected | FR-RDM-9 | Pending |
| AT-RDM-03 | L4112 | Admin rotates a vendor's QR token | FR-RDM-10 | Pending |
| AT-RDM-04 | L4113 | Redemption started | FR-RDM-11 | Pending |
| AT-RDM-05 | L4114 | Redemption confirmed by the stall | FR-RDM-13 | Pending |
| AT-RDM-06 | L4115 | Hold expires unconfirmed | FR-RDM-14 | Pending |
| AT-RDM-07 | L4116 | Confirmation retried | FR-RDM-16 | Pending |
| AT-RDM-08 | L4117 | Redemption attempted with stock at zero | FR-RDM-20 | Pending |
| AT-RDM-09 | L4118 | Two concurrent redemptions for the last unit | FR-RDM-21 | Pending |
| AT-RDM-10 | L4119 | Redemption at a suspended vendor | FR-RDM-7, FR-RDM-12 | Pending |
| AT-RDM-11 | L4120 | Vendor-side redemption view inspected | FR-RDM-17 | Tested |
| AT-RDM-12 | L4121 | Stock adjusted by Coin Manager | FR-RDM-22 | Pending |
| AT-RDM-13 | L4122 | Vendor views settlement | FR-RDM-26 | Pending |
| AT-RDM-14 | L4123 | Vendor reconciliation run | FR-RDM-27, FR-ANL-18 | Pending |
| AT-RDM-15 | L4124 | Stock falls below the low-stock threshold | FR-RDM-24 | Pending |

### §17.12 Accommodation

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-ACM-01 | L4130 | Solo accommodation application | FR-ACM-2 | Tested |
| AT-ACM-02 | L4131 | Application for 5 people | FR-ACM-2 | Tested |
| AT-ACM-03 | L4132 | Application mixing genders | FR-ACM-7, FR-DATA-15 | Tested |
| AT-ACM-04 | L4133 | Occupant named by free-text name | FR-ACM-4 | Tested |
| AT-ACM-05 | L4134 | Person already on another application named again | FR-ACM-5, FR-DATA-14 | Tested |
| AT-ACM-06 | L4135 | Total charge computed | FR-ACM-12 | Partial |
| AT-ACM-07 | L4136 | Application confirmed without a verified webhook | FR-ACM-15 | Tested |
| AT-ACM-08 | L4137 | Accommodation payment inspected | FR-ACM-14 | Partial |
| AT-ACM-09 | L4138 | Refund requested for accommodation | FR-ACM-18 | Tested |
| AT-ACM-10 | L4139 | Admin rejects a paid application | FR-ACM-19 | Tested |
| AT-ACM-10a | L4140 | Codebase and templates searched for an accommodation gateway-refund path | FR-ACM-19a | Tested |
| AT-ACM-10b | L4141 | Rejection email text inspected | FR-ACM-19 step 3 | Tested |
| AT-ACM-11 | L4142 | Warden export generated | FR-ACM-20, FR-ACM-21, FR-ACM-22 | Tested |
| AT-ACM-12 | L4143 | Export contents checked | FR-ACM-24 | Tested |
| AT-ACM-13 | L4144 | Export generated twice | FR-ACM-23 | Tested |
| AT-ACM-14 | L4145 | Delta export requested | FR-ACM-25 | Tested |
| AT-ACM-15 | L4146 | Room assignment sought in the system | FR-ACM-1 | Tested |

### §17.13 Content and notifications

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-CNT-01 | L4152 | Admin publishes an announcement | FR-CNT-8 | Tested |
| AT-CNT-02 | L4153 | Event-scoped announcement emailed | FR-CNT-9 | Tested |
| AT-CNT-03 | L4154 | Announcement unpublished after email was sent | FR-CNT-10 | Tested |
| AT-CNT-04 | L4155 | SMS or push notification sought | FR-CNT-12 | Tested |
| AT-CNT-05 | L4156 | Registration confirmed | FR-CNT-13, FR-REG-20 | Tested |
| AT-CNT-06 | L4157 | Participant disables announcement email | FR-CNT-16 | Tested |
| AT-CNT-07 | L4158 | Every email sent | FR-CNT-14 | Tested |
| AT-CNT-08 | L4159 | Sponsors API called | FR-CNT-19 | Tested |
| AT-CNT-09 | L4160 | FAQ API called | FR-CNT-25 | Tested |
| AT-CNT-10 | L4161 | Admin changes a venue | NFR-API-1 | Tested |
| AT-CNT-11 | L4162 | Event payload inspected | FR-API-18 | Tested |
| AT-CNT-12 | L4163 | Attempt to change a published event's slug | FR-API-19 | Tested |

### §17.14 Security, audit and analytics

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-SEC-01 | L4169 | Plain HTTP request | NFR-SEC-5 | Partial |
| AT-SEC-02 | L4170 | Every frontend validation rule bypassed by calling the API directly | NFR-SEC-6, FR-API-29 | Pending |
| AT-SEC-03 | L4171 | SQL injection attempted in every text input | NFR-SEC-7 | Pending |
| AT-SEC-04 | L4172 | Script tag submitted and rendered in an admin view | NFR-SEC-7 | Pending |
| AT-SEC-05 | L4173 | State-changing request without a CSRF token | NFR-SEC-7 | Tested |
| AT-SEC-06 | L4174 | Executable uploaded as a result file or evidence | FR-SEC-1 | Tested |
| AT-SEC-07 | L4175 | Uploaded filename inspected after storage | FR-SEC-1 | Tested |
| AT-SEC-08 | L4176 | Secrets searched for in source control, logs and API responses | NFR-SEC-4 | Partial |
| AT-SEC-09 | L4177 | Suspicious pattern detected | FR-SEC-3 | Tested |
| AT-AUD-01 | L4178 | Each audited category in FR-AUD-1 exercised | FR-AUD-1 | Pending |
| AT-AUD-02 | L4179 | Audit record inspected | FR-AUD-2 | Tested |
| AT-AUD-03 | L4180 | One business event traced by correlation ID | FR-AUD-2, FR-LDG-3 | Partial |
| AT-AUD-04 | L4181 | Staff member views their own history | FR-AUD-5 | Tested |
| AT-AUD-05 | L4182 | Per-actor flag rates reviewed | FR-AUD-6, FR-ANL-9, FR-ANL-10 | Pending |
| AT-ANL-01 | L4183 | Registration funnel requested per event | FR-ANL-5, FR-ANL-6 | Partial |
| AT-ANL-02 | L4184 | Team-event funnel inspected | FR-ANL-7 | Pending |
| AT-ANL-03 | L4185 | Coin circulation report balances | FR-ANL-12, FR-ANL-13 | Partial |
| AT-ANL-04 | L4186 | Circulation report deliberately broken | FR-ANL-13 | Tested |
| AT-ANL-05 | L4187 | Active holds report requested | FR-ANL-14 | Tested |
| AT-ANL-06 | L4188 | Dashboard figure drilled into | FR-ANL-3 | Tested |
| AT-ANL-07 | L4189 | Event Coordinator exports registrations | FR-ANL-23 | Pending |
| AT-ANL-08 | L4190 | Any export generated | FR-ANL-22 | Partial |
| AT-ANL-09 | L4191 | Close-out report requested | FR-ANL-20 | Partial |

### §17.15 Review-added requirements

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-RBAC-18 | L4197 | Event Coordinator granted `SIDEQUEST_MANAGE` only | FR-RBAC-3b | Tested |
| AT-RBAC-19 | L4198 | Event Coordinator granted `SIDEQUEST_REVIEW` only | FR-RBAC-3b | Tested |
| AT-RBAC-20 | L4199 | Admin views an account's grants | FR-RBAC-3d | Partial |
| AT-SQ-37 | L4200 | No pass threshold configured; attempt approved | FR-SQ-51a | Tested |
| AT-SQ-38 | L4201 | Threshold configured; result below it | FR-SQ-51c | Tested |
| AT-SQ-39 | L4202 | Participant's second festival day, first SideQuest passed | FR-SQ-51, FR-SQ-51e | Tested |
| AT-SQ-39a | L4203 | First approved completion with a 50-coin tier reward and a 25-coin first-completion reward | FR-SQ-51, FR-SQ-51d | Tested |
| AT-SQ-40 | L4204 | Result row whose external handle matches no attempt | FR-SQ-35d | Tested |
| AT-SQ-41 | L4205 | Result file matched after the external handle is removed | FR-SQ-35e | Tested |
| AT-SQ-42 | L4206 | Returning participant checked in | FR-SQ-35c | Tested |
| AT-SQ-43 | L4207 | Board with prizes disabled settled | FR-SQ-63a, FR-SQ-63b | Tested |
| AT-SQ-44 | L4208 | Tie for a paying rank, `SHARE` configured | FR-SQ-63a | Tested |
| AT-SQ-45 | L4209 | Tier with fewer approved attempts than the minimum-participation setting | FR-SQ-63a | Tested |
| AT-SQ-45a | L4210 | Leaderboard reward entry inspected in the ledger | FR-SQ-64a | Tested |
| AT-SQ-45b | L4211 | Leaderboard reward entry fields inspected | FR-SQ-64b | Tested |
| AT-SQ-45c | L4212 | Settlement attempted with a flagged attempt unresolved for that day | FR-SQ-64c | Tested |
| AT-SQ-45d | L4213 | Settlement re-run for an already-settled board | FR-SQ-64b | Tested |
| AT-SQ-45e | L4214 | Circulation report inspected | FR-SQ-64a, FR-ANL-12 | Tested |
| AT-SQ-46 | L4215 | Attempt entered retrospectively after a connectivity failure | FR-SYS-11 | Tested |
| AT-CHL-19 | L4216 | Clean import with no flag, review not yet done | FR-CHL-11a | Pending |
| AT-CHL-20 | L4217 | Attempt approved at 19:00 | FR-CHL-11c, FR-CHL-11d | Pending |
| AT-CHL-21 | L4218 | Attempt approved so late that the configured window would be clamped below the usable minimum | FR-CHL-11e | Pending |
| AT-CHL-22 | L4219 | Order of operations traced for an approved attempt | FR-CHL-11b | Pending |
| AT-PRD-16 | L4220 | Prediction hold left while its market is unsettled for days | FR-LDG-19, FR-PRD-19 | Tested |
| AT-PRD-17 | L4221 | Market never settled | FR-LDG-19a | Partial |
| AT-TOP-15 | L4222 | Coins in circulation exceed the coin value of remaining stock | FR-TOP-6a | Tested |
| AT-TOP-16 | L4223 | Stock-aware guard enabled and its threshold crossed | FR-TOP-6b | Pending |
| AT-TOP-17 | L4224 | Stock-aware guard left at its default | FR-TOP-6b | Pending |
| AT-TOP-18 | L4225 | Top-up disclosure text inspected | FR-TOP-22 | Tested |
| AT-RDM-16 | L4226 | Operator enters a participant's redemption code | FR-RDM-12a | Pending |
| AT-RDM-17 | L4227 | Same redemption code entered twice | FR-RDM-12b | Pending |
| AT-RDM-18 | L4228 | Redemption code after its hold expires | FR-RDM-12b | Pending |
| AT-RDM-19 | L4229 | Confirmation by pending-holds selection | FR-RDM-12c | Tested |
| AT-RDM-20 | L4230 | Connectivity lost at a stall | FR-SYS-9, FR-SYS-10 | Pending |
| AT-ACM-16 | L4231 | Applicant tries to pay for 2 of 3 covered nights | FR-ACM-12a | Tested |
| AT-ACM-17 | L4232 | Arrival date outside the configured covered period | FR-ACM-12b | Tested |
| AT-ACM-18 | L4233 | Application submitted when accommodation capacity is exhausted | FR-ACM-12d | Tested |
| AT-PAY-21 | L4234 | Four paid events selected in one submission | FR-PAY-3a, FR-PAY-3b | Tested |
| AT-PAY-22 | L4235 | Payment record inspected for a registration order | FR-PAY-3e, FR-DATA-3a | Tested |
| AT-PAY-23 | L4236 | Order total compared against its line items | FR-DATA-2b, FR-ANL-16a | Partial |
| AT-PAY-24 | L4237 | Order paid but a child registration left unmarked | FR-ANL-16a | Partial |
| AT-PAY-25 | L4238 | Expired order checked for stale reservations | FR-ANL-16a | Partial |
| AT-PAY-26 | L4239 | Missed webhook on a paid order resolved by Admin | FR-ANL-17 | Partial |
| AT-API-01 | L4240 | Staff QR scan attempted with the camera unavailable | FR-API-31b | Pending |
| AT-API-02 | L4241 | Staff endpoints opened on a mobile browser | FR-API-31a | Partial |
| AT-SYS-01 | L4242 | Offline queueing sought for any staff action | FR-SYS-9 | Tested |

### §17.16 Scale, platform neutrality and approval gates

| AT ID | Line | Test (abridged) | Req (as cited) | Status |
|---|---|---|---|---|
| AT-SYS-02 | L4248 | Load test at the confirmed figures — 2,000 accounts, 5,000 registrations, 300 concurrent users | NFR-SYS-2, NFR-API-1 | Pending |
| AT-SYS-03 | L4249 | Each of the five named spike points driven at peak | NFR-SYS-2a, NFR-SYS-4 | Pending |
| AT-SYS-04 | L4250 | Public browsing traffic driven at peak while registration opens | NFR-SYS-4 | Pending |
| AT-SYS-05 | L4251 | Staff check-in, lab and redemption traffic driven alongside participant browsing | NFR-SYS-4 | Pending |
| AT-SYS-06 | L4252 | Reports computed at the confirmed data volumes | NFR-SYS-3 | Pending |
| AT-SQ-47 | L4253 | Codebase searched for a hardcoded external typing platform | FR-SQ-3a | Pending |
| AT-SQ-48 | L4254 | Import pipeline's input source swapped from file upload to a stub API pull | FR-SQ-3c, FR-SQ-35 | Pending |
| AT-SQ-49 | L4255 | Imported result fields checked against the leaderboard ranking basis | FR-SQ-3d, FR-SQ-62 | Tested |
| AT-SQ-50 | L4256 | Excel upload exercised as the v1 ingest path | FR-SQ-3b | Pending |
| AT-SQ-51 | L4257 | Mystery Quest config left in `PENDING_APPROVAL` | FR-SQ-56a, FR-DATA-11a | Tested |
| AT-SQ-52 | L4258 | Mystery Quest attempt inspected | FR-SQ-56b, FR-DATA-11b | Tested |
| AT-SQ-53 | L4259 | `IN_SYSTEM` clue-solving config fetched through a participant endpoint | FR-DATA-11c | Tested |
| AT-CHL-23 | L4260 | Pool submitted with fees, then Admin approves | FR-CHL-7a | Pending |
| AT-CHL-24 | L4261 | SideQuest Manager attempts to approve their own pool | FR-CHL-3, §2.4 | Pending |
| AT-REG-21 | L4262 | Child registration's paid marker checked after its order's payment confirms | FR-REG-6b, FR-ANL-16a | Tested |
| AT-REG-22 | L4263 | A child registration seeded as paid with no paid parent order | FR-ANL-16a | Partial |

## 3. Normative non-ID content

These items are normative but carry no FR/NFR identifier. They are traced to their governing requirement so nothing is lost.

### 3.1 Permission matrix (§2.4) — 48 capability rows

Governing requirements: FR-RBAC-3, FR-RBAC-3d (role-level capability), FR-RBAC-13 (absolute rows). Legend: `Y` permitted · `A` needs Admin approval · `S` within assigned scope · `—` denied.

| Group | Capability | Admin | Coin Mgr | SQ Mgr | Event Coord | Volunteer | Vendor | Participant | Proctor perm. | Line |
|---|---|---|---|---|---|---|---|---|---|---|
| Configuration | Configure festival calendar | Y | — | — | — | — | — | — | — | L500 |
| Configuration | Create / delete events | Y | — | — | — | — | — | — | — | L501 |
| Configuration | Edit event parameters | Y | — | — | S | — | — | — | — | L502 |
| Configuration | Set Base Coin reward | Y | — | — | — | — | — | — | — | L503 |
| Configuration | Set conversion rate / expiry / caps | Y | — | — | — | — | — | — | — | L504 |
| Configuration | Configure SideQuest activities | Y | — | Y | — | — | — | — | — | L505 |
| Configuration | Propose a SideQuest activity for approval | Y | Y | Y | — | — | — | — | — | L506 |
| Configuration | Configure attempt limits | Y | — | A | — | — | — | — | — | L507 |
| Configuration | Configure operating window | Y | — | Y | — | — | — | — | — | L508 |
| Accounts & access | Create staff accounts | Y | — | — | — | — | — | — | — | L510 |
| Accounts & access | Approve external participants | Y | — | — | — | — | — | — | — | L511 |
| Accounts & access | Add / remove Volunteers | Y | — | — | Y | — | — | — | — | L512 |
| Accounts & access | Grant / revoke Proctor permission | Y | — | Y | Y | — | — | — | — | L513 |
| Registration & events | Register for an event | — | — | — | — | — | — | Y | — | L515 |
| Registration & events | View registrations | Y | Y | S | S | — | — | own | — | L516 |
| Registration & events | Scan QR for check-in | Y | — | — | S | S | — | — | — | L517 |
| Registration & events | Cancel a registration | Y | — | — | — | — | — | — | — | L518 |
| Registration & events | Submit event results | Y | — | — | S | — | — | — | — | L519 |
| Registration & events | Finalise winners | Y | — | — | — | — | — | — | — | L520 |
| Coins | Manual credit | Y | Y | — | — | — | — | — | — | L522 |
| Coins | Manual debit | Y | Y | — | — | — | — | — | — | L523 |
| Coins | Large adjustment above threshold | Y | A | — | — | — | — | — | — | L524 |
| Coins | Reverse a settled transaction | Y | A | — | — | — | — | — | — | L525 |
| Coins | View any participant's coin history | Y | Y | — | — | — | — | own | — | L526 |
| Coins | Change coin rules | Y | — | — | — | — | — | — | — | L527 |
| SideQuest | Start an attempt | Y | — | Y | — | — | — | — | Y | L529 |
| SideQuest | Assign a terminal | Y | — | Y | — | — | — | — | Y | L530 |
| SideQuest | Upload results | Y | — | Y | S | — | — | — | Y | L531 |
| SideQuest | Flag an attempt | Y | — | Y | Y | — | — | — | Y | L532 |
| SideQuest | Approve an attempt | Y | — | Y | S | — | — | — | — | L533 |
| SideQuest | Force-settle an unresolved flag | Y | — | — | — | — | — | — | — | L534 |
| SideQuest | Create challenge pool | Y | Y | Y | — | — | — | — | — | L535 |
| SideQuest | Propose acceptance fee | Y | Y | Y | — | — | — | — | — | L536 |
| SideQuest | Approve pool and its fees | Y | — | — | — | — | — | — | — | L537 |
| SideQuest | Activate challenge pool | Y | — | A | — | — | — | — | — | L538 |
| SideQuest | Propose Mystery Quest config | Y | Y | Y | — | — | — | — | — | L539 |
| SideQuest | Approve Mystery Quest config | Y | — | — | — | — | — | — | — | L540 |
| Redemption | Display stall QR | — | — | — | — | — | Y | — | — | L542 |
| Redemption | Scan to redeem | — | — | — | — | — | — | Y | — | L543 |
| Redemption | Manage inventory | Y | Y | — | — | — | S | — | — | L544 |
| Content | Manage sponsors / speakers | Y | — | — | — | — | — | — | — | L546 |
| Content | Publish announcements | Y | — | — | — | — | — | — | — | L547 |
| Content | Manage FAQ | Y | — | — | — | — | — | — | — | L548 |
| Audit & analytics | View full audit log | Y | — | — | — | — | — | — | — | L550 |
| Audit & analytics | View own action history | Y | Y | Y | Y | Y | Y | Y | Y | L551 |
| Audit & analytics | View analytics dashboard | Y | S | S | S | — | S | — | — | L552 |
| Audit & analytics | Delete / edit audit records | — | — | — | — | — | — | — | — | L553 |
| Audit & analytics | Delete / edit ledger records | — | — | — | — | — | — | — | — | L554 |

### 3.2 Platform-wide settings (§4.5) — 25 rows

Governing requirements: FR-CFG-12 (configurable), FR-CFG-13 (audited), FR-CFG-14/15 (non-retroactive, versioned). Entity: `PROPOSED: PlatformSettings + history (TB-02)` — the SRS names a versioned `Configuration` entity (FR-DATA-18) but defines no fields.

| Setting | SRS default | Notes / cited requirement | Line |
|---|---|---|---|
| Festival start date | unset | §1.5 | L1033 |
| Festival end date | unset | §1.5 | L1034 |
| Day labels | unset | Per day | L1035 |
| Provisional timings flag | true | — | L1036 |
| Festival name, edition, theme, tagline, host, city, contact email | per §13.2 | Feeds the public content API | L1037 |
| Social links | per §13.2 | — | L1038 |
| Campus list | 8 NMIMS campuses + "Other" | Admin-maintained | L1039 |
| Rupee-to-coin conversion rate | **unset** | "₹1 = ___ coins". Admin enters the value; the field is deliberately left blank in this specification (§10.1) | L1040 |
| Minimum top-up amount | none | §10.2 | L1041 |
| Maximum top-up per participant | none | §10.2 | L1042 |
| Coin expiry timestamp | **unset** — no expiry until Admin sets one | FR-TOP-17, FR-TOP-19b | L1043 |
| Manual adjustment approval threshold | Admin-defined | FR-LDG-16 | L1044 |
| Default daily SideQuest attempt limit | 1 | §7.3 | L1045 |
| SideQuest operating window | Admin-defined | §7.2 | L1046 |
| Challenge acceptance fee | **no default** — set per challenge or pool; 0 only with `is_free` | FR-CHL-7e, FR-CHL-7f | L1047 |
| Redemption hold expiry | Admin-defined, minutes | FR-LDG-19 | L1048 |
| Prediction hold expiry | **None** — survives to settlement | FR-LDG-19 | L1049 |
| SideQuest pass threshold, per quest and tier | none (approval = pass) | FR-SQ-51b | L1050 |
| Leaderboard reward table, per activity and tier | none (no prize) | FR-SQ-63a | L1051 |
| Challenge acceptance and completion offsets | Admin-defined | FR-CHL-11c | L1052 |
| Stock-aware top-up guard | **off** | FR-TOP-6b | L1053 |
| Payment pending timeout | Admin-defined | FR-PAY-11 | L1054 |
| Session inactivity timeouts | Admin-defined | NFR-SEC-2 | L1055 |
| OTP validity window | 10 minutes | NFR-SEC-9 | L1056 |
| Personal data retention period | Admin-defined | NFR-PRIV-3 | L1057 |

### 3.3 Endpoints listed in §15 — 85 method/path pairs

Endpoints absent from this list but needed by a requirement appear in §1 as `PROPOSED: … (TB-xx)`.

| Method | Path | § | Purpose / role (as written) | Line |
|---|---|---|---|---|
| POST | `/api/auth/signup/nmims` | 15.2 | NMIMS signup; creates `PENDING_OTP`, sends OTP to college email | L3085 |
| POST | `/api/auth/signup/external` | 15.2 | External signup; creates `PENDING_APPROVAL` with ID upload | L3086 |
| POST | `/api/auth/otp/verify` | 15.2 | Verify OTP; activates account | L3087 |
| POST | `/api/auth/otp/resend` | 15.2 | Request a fresh OTP, rate-limited | L3088 |
| POST | `/api/auth/login` | 15.2 | Sign in by college email, SAP ID or Unique User ID | L3089 |
| POST | `/api/auth/logout` | 15.2 | Invalidate session | L3090 |
| GET | `/api/auth/me` | 15.2 | Current account, role, permissions, account state | L3091 |
| PATCH | `/api/auth/profile` | 15.2 | Update own profile; email or SAP ID change triggers re-verification | L3092 |
| POST | `/api/auth/password/change` | 15.2 | Change password while signed in | L3093 |
| POST | `/api/auth/password/reset/request` | 15.2 | Begin a reset by college email, SAP ID or Unique User ID. Always returns the same response (FR-TEAM-15i) | L3094 |
| POST | `/api/auth/password/reset/verify` | 15.2 | Verify the reset OTP; returns a short-lived single-use reset token | L3095 |
| POST | `/api/auth/password/reset/complete` | 15.2 | Reset token + `new_password` + `new_password_confirm`. | L3096 |
| POST | `/api/auth/password/setup` | 15.2 | Setup token + `new_password` + `new_password_confirm`. | L3097 |
| POST | `/api/admin/accounts/:id/credential-setup` | 15.2 | Admin only. Issue or reissue a setup link, or generate a temporary password. The temporary password is returned once in this response and… | L3098 |
| POST | `/api/admin/accounts/:id/force-password-reset` | 15.2 | Admin only. Sets `FORCE_PASSWORD_RESET` and invalidates sessions (FR-RBAC-14l) | L3099 |
| GET | `/api/fest` | 15.3 | Festival info: name, edition, theme, tagline, former name, host, city, email, socials, campus list, start date (nullable), day labels… | L3107 |
| GET | `/api/events` | 15.3 | All publicly visible Registerable Events, with parent exhibit grouping | L3108 |
| GET | `/api/events/:slug` | 15.3 | One event in full | L3109 |
| GET | `/api/schedule` | 15.3 | Events grouped by festival day, with slots and venues | L3110 |
| GET | `/api/sponsors` | 15.3 | Sponsors grouped by tier, in display order | L3111 |
| GET | `/api/speakers` | 15.3 | Speakers and judges, optionally filtered by event | L3112 |
| GET | `/api/faq` | 15.3 | FAQ entries with answers and search keywords | L3113 |
| GET | `/api/announcements` | 15.3 | Active announcements, pinned first | L3114 |
| POST | `/api/registrations/validate` | 15.4.1 | Dry-run validation and total, no order created (FR-API-19a) | L3146 |
| POST | `/api/registrations` | 15.4.1 | Submit a multi-event registration; creates one order with one registration per event | L3147 |
| GET | `/api/orders` | 15.4.1 | Own orders, line items and child registration states | L3148 |
| GET | `/api/orders/:id` | 15.4.1 | Own orders, line items and child registration states | L3148 |
| GET | `/api/registrations` | 15.4.1 | Own registrations with state, team, order, QR | L3149 |
| GET | `/api/registrations/:id` | 15.4.1 | One registration in full | L3150 |
| POST | `/api/teams/:id/members` | 15.4.1 | Invite a member by SAP ID or Unique User ID | L3151 |
| DELETE | `/api/teams/:id/members/:memberId` | 15.4.1 | Remove a member (leader only, before roster lock) | L3152 |
| GET | `/api/teams/lookup?key=` | 15.4.1 | Resolve a SAP ID or Unique User ID to name and account state | L3153 |
| GET | `/api/invitations` | 15.4.1 | Own pending and historical invitations | L3154 |
| POST | `/api/invitations/:id/accept` | 15.4.1 | Accept | L3155 |
| POST | `/api/invitations/:id/decline` | 15.4.1 | Decline | L3156 |
| POST | `/api/payments/initiate` | 15.4.2 | Begin a payment for a registration order, a top-up, or an accommodation application | L3205 |
| GET | `/api/payments/:id` | 15.4.2 | Payment state | L3206 |
| POST | `/api/webhooks/payment` | 15.4.2 | Gateway → server. Signature-verified. The only path that confirms a payment | L3207 |
| GET | `/api/coins/balance` | 15.4.3 | Confirmed balance, active holds, available balance | L3217 |
| GET | `/api/coins/history` | 15.4.3 | Own ledger entries, paginated | L3218 |
| POST | `/api/topups/initiate` | 15.4.3 | Start a top-up; returns coins computed at the current rate and the terms to acknowledge | L3219 |
| GET | `/api/challenges/current` | 15.4.3 | Today's assignment, with terms and deadlines | L3220 |
| POST | `/api/challenges/:id/accept` | 15.4.3 | Accept; debits the acceptance fee where non-zero | L3221 |
| POST | `/api/challenges/:id/reject` | 15.4.3 | Reject; final | L3222 |
| POST | `/api/challenges/:id/evidence` | 15.4.3 | Upload completion evidence | L3223 |
| GET | `/api/predictions/markets` | 15.4.3 | Open markets the participant is eligible for | L3224 |
| POST | `/api/predictions/markets/:id/stake` | 15.4.3 | Place a stake | L3225 |
| GET | `/api/predictions/mine` | 15.4.3 | Own stakes, active and settled | L3226 |
| GET | `/api/sidequest/leaderboard?day=` | 15.4.3 | Daily leaderboard | L3227 |
| GET | `/api/sidequest/attempts` | 15.4.3 | Own attempts and their states | L3228 |
| POST | `/api/redemptions/scan` | 15.4.4 | Resolve a scanned vendor QR token to the stall and its available items | L3238 |
| POST | `/api/redemptions` | 15.4.4 | Begin a redemption for an item; writes the hold | L3239 |
| DELETE | `/api/redemptions/:id` | 15.4.4 | Cancel an unconfirmed redemption | L3240 |
| GET | `/api/accommodation/config` | 15.4.4 | Whether open, charge per person, nights covered, rules | L3241 |
| POST | `/api/accommodation/applications` | 15.4.4 | Submit an application for 1–4 people | L3242 |
| GET | `/api/accommodation/applications` | 15.4.4 | Own application and its state | L3243 |
| POST | `/api/staff/checkin/scan` | 15.4a | Event Coordinator (scoped), Volunteer (assigned) | L3253 |
| POST | `/api/staff/checkin/manual` | 15.4a | Event Coordinator, Admin — mandatory reason (FR-REG-32) | L3254 |
| POST | `/api/staff/sidequest/checkin` | 15.4a | `PROCTOR`, SideQuest Manager, Event Coordinator | L3255 |
| POST | `/api/staff/sidequest/attempts` | 15.4a | Start an attempt: terminal, tier, external handle (FR-SQ-35a) | L3256 |
| POST | `/api/staff/sidequest/results/import` | 15.4a | Upload a result file — staff only (FR-SQ-29) | L3257 |
| POST | `/api/staff/sidequest/attempts/:id/flag` | 15.4a | `PROCTOR` — reason, optional evidence | L3258 |
| POST | `/api/staff/sidequest/attempts/:id/review` | 15.4a | `SIDEQUEST_REVIEW`, SideQuest Manager | L3259 |
| POST | `/api/staff/sidequest/attempts/:id/force-settle` | 15.4a | Admin only — mandatory reason (FR-SQ-46) | L3260 |
| POST | `/api/staff/sidequest/days/:day/settle` | 15.4a | SideQuest Manager, Admin | L3261 |
| GET | `/api/vendor/holds` | 15.4a | Vendor — the stall's pending holds (FR-RDM-12c) | L3262 |
| POST | `/api/vendor/redemptions/confirm` | 15.4a | Vendor — by code or by selection (FR-RDM-12a) | L3263 |
| GET | `/api/vendor/inventory` | 15.4a | Vendor — own assigned stock | L3264 |
| GET | `/api/vendor/settlement` | 15.4a | Vendor — own figures only (FR-RDM-26) | L3265 |
| POST | `/api/admin/sidequest/pools/:id/submit` | 15.4a | SideQuest Manager, Coin Manager — submit a pool, its rewards and its fees for approval | L3266 |
| POST | `/api/admin/sidequest/pools/:id/approve` | 15.4a | Admin only — approves the pool, its rewards and its acceptance fees as one package (FR-CHL-3, FR-CHL-7a) | L3267 |
| POST | `/api/admin/sidequest/mystery/:id/submit` | 15.4a | SideQuest Manager, Coin Manager | L3268 |
| POST | `/api/admin/sidequest/mystery/:id/approve` | 15.4a | Admin only — required before a Mystery Quest configuration becomes active (FR-SQ-56, FR-SQ-56a) | L3269 |
| POST | `/api/admin/coins/adjust` | 15.4a | Coin Manager, Admin — mandatory reason | L3270 |
| POST | `/api/admin/coins/adjustments/:id/approve` | 15.4a | Admin only (FR-LDG-16) | L3271 |
| POST | `/api/admin/accounts/external/:id/decision` | 15.4a | Admin only — approve or reject with reason | L3272 |
| POST | `/api/admin/permissions/grant` | 15.4a | Admin; SideQuest Manager and Event Coordinator for `PROCTOR` | L3273 |
| POST | `/api/admin/permissions/revoke` | 15.4a | Admin; SideQuest Manager and Event Coordinator for `PROCTOR` | L3273 |
| POST | `/api/admin/events/:id/results` | 15.4a | Event Coordinator (scoped) | L3274 |
| POST | `/api/admin/events/:id/finalize` | 15.4a | Admin only (FR-REG-40) | L3275 |
| POST | `/api/admin/registrations/:id/cancel` | 15.4a | Admin only — mandatory reason (FR-REG-35) | L3276 |
| GET | `/api/admin/reports/*` | 15.4a | Role-scoped (§14.6) | L3277 |
| GET | `/api/admin/exports/*` | 15.4a | Role-scoped (§14.6) | L3277 |
| GET | `/api/admin/config` | 15.4a | Admin only — audited with before/after (FR-CFG-13) | L3278 |
| PATCH | `/api/admin/config` | 15.4a | Admin only — audited with before/after (FR-CFG-13) | L3278 |

### 3.4 Error codes (§15.5) — 47 codes

Governing requirements: FR-API-5, FR-API-28 (at least these codes).

| Code | Meaning (as written) | Line |
|---|---|---|
| `VALIDATION_FAILED` | Payload failed schema or field validation | L3292 |
| `ACCOUNT_NOT_ACTIVE` | Caller's account is not `ACTIVE` | L3293 |
| `OTP_INVALID` | OTP verification failed | L3294 |
| `OTP_EXPIRED` | OTP verification failed | L3294 |
| `OTP_PURPOSE_MISMATCH` | A signup OTP was offered for a reset, or vice versa (FR-TEAM-15j) | L3295 |
| `PASSWORD_MISMATCH` | The two new-password entries differ (FR-TEAM-15d) | L3296 |
| `RESET_TOKEN_INVALID` | The short-lived reset token is unusable | L3297 |
| `RESET_TOKEN_EXPIRED` | The short-lived reset token is unusable | L3297 |
| `PASSWORD_CHANGE_REQUIRED` | The account is in a restricted security state and must set or change its password first. | L3298 |
| `PASSWORD_SETUP_PENDING` | A setup link was issued and not yet used; the account cannot authenticate (FR-RBAC-14d) | L3299 |
| `SETUP_TOKEN_INVALID` | The setup link is unusable or superseded | L3300 |
| `SETUP_TOKEN_EXPIRED` | The setup link is unusable or superseded | L3300 |
| `TEMPORARY_PASSWORD_EXPIRED` | An unused temporary password has lapsed; Admin must reissue (FR-RBAC-14g) | L3301 |
| `APPROVAL_PENDING` | External account not approved | L3302 |
| `APPROVAL_REJECTED` | External account not approved | L3302 |
| `DUPLICATE_REGISTRATION` | Already registered for this event | L3303 |
| `EVENT_FULL` | Capacity reached, including reservations held by other checkouts | L3304 |
| `CHECKOUT_BLOCKED` | One or more selected events failed validation; no order created, nothing reserved (FR-API-20a) | L3305 |
| `RESERVATION_EXPIRED` | The order's capacity reservation lapsed before payment confirmed; resubmit (FR-REG-13) | L3306 |
| `ORDER_ALREADY_PAID` | Payment attempted against an order already confirmed | L3307 |
| `REGISTRATION_CLOSED` | Outside the registration window, or event not open | L3308 |
| `ELIGIBILITY_FAILED` | An eligibility rule is unmet; names the rule | L3309 |
| `TEAM_SIZE_INVALID` | Below minimum or above maximum | L3310 |
| `MEMBER_NOT_FOUND` | No account for the supplied key | L3311 |
| `MEMBER_NOT_ACTIVE` | Member's account is not `ACTIVE` | L3312 |
| `MEMBER_ALREADY_ON_TEAM` | Already on another team for this event | L3313 |
| `TEAM_TYPE_MISMATCH` | Would mix NMIMS and external members | L3314 |
| `ROSTER_LOCKED` | Past roster lock | L3315 |
| `NOT_TEAM_LEADER` | Only the leader may do this | L3316 |
| `PAYMENT_REQUIRED` | Action needs a confirmed payment | L3317 |
| `PAYMENT_NOT_CONFIRMED` | Payment exists but is not webhook-confirmed | L3318 |
| `INSUFFICIENT_COINS` | Available balance too low | L3319 |
| `COIN_SPENDING_CLOSED` | The configured coin expiry has passed; coins no longer spendable (not triggered by the festival end date alone) | L3320 |
| `OUT_OF_STOCK` | Inventory exhausted | L3321 |
| `VENDOR_SUSPENDED` | Stall not accepting redemptions | L3322 |
| `ATTEMPT_LIMIT_REACHED` | Daily or campaign limit reached; names which | L3323 |
| `OUTSIDE_OPERATING_WINDOW` | SideQuest closed for now | L3324 |
| `TERMINAL_MISMATCH` | Result terminal differs from the assigned one | L3325 |
| `DUPLICATE_SUBMISSION` | This result was already imported | L3326 |
| `CHALLENGE_DEADLINE_PASSED` | Acceptance or completion deadline passed | L3327 |
| `CHALLENGE_ALREADY_RESOLVED` | Already accepted, rejected, expired or failed | L3328 |
| `MARKET_CLOSED` | Prediction market not open | L3329 |
| `STAKE_LIMIT_EXCEEDED` | Over the per-participant market maximum | L3330 |
| `ALREADY_ACCOMMODATED` | Person already on an accommodation application | L3331 |
| `GENDER_MIX_NOT_ALLOWED` | Accommodation group would mix genders | L3332 |
| `FORBIDDEN` | Role or permission does not allow this | L3333 |
| `RATE_LIMITED` | Too many requests | L3334 |

### 3.5 Entities defined in §16.2 — 37 names

Entities drawn only in the §16.1 diagram (`AttendanceRecord`, `EventResult`, `Configuration`) or referenced without definition are analysed in `SRS_ANALYSIS.md` §6.

| Entity | §16.2 heading | Line |
|---|---|---|
| Account | Account | L3464 |
| EmailOtp | EmailOtp | L3491 |
| CredentialSetupToken | CredentialSetupToken | L3506 |
| PasswordResetToken | PasswordResetToken | L3524 |
| PermissionGrant | PermissionGrant | L3535 |
| RegisterableEvent | ParentExhibit / RegisterableEvent | L3548 |
| ParentExhibit | ParentExhibit / RegisterableEvent | L3546 |
| Registration | Registration | L3552 |
| RegistrationOrder | RegistrationOrder / OrderLineItem / CapacityReservation | L3574 |
| OrderLineItem | RegistrationOrder / OrderLineItem / CapacityReservation | L3587 |
| CapacityReservation | RegistrationOrder / OrderLineItem / CapacityReservation | L3598 |
| Team | Team / TeamMember / Invitation | L3617 |
| TeamMember / Invitation | Team / TeamMember / Invitation | L3619 |
| Payment | Payment | L3623 |
| LedgerEntry | LedgerEntry | L3631 |
| Hold | Hold | L3641 |
| Attempt | Attempt (SideQuest) | L3656 |
| ResultFile | ResultFile / ProctorFlag | L3685 |
| ProctorFlag | ResultFile / ProctorFlag | L3687 |
| MysteryQuestConfig | MysteryQuestConfig | L3691 |
| ChallengePool | ChallengePool / ChallengeDefinition / ChallengeAssignment | L3723 |
| ChallengeDefinition | ChallengePool / ChallengeDefinition / ChallengeAssignment | L3725 |
| ChallengeAssignment | ChallengePool / ChallengeDefinition / ChallengeAssignment | L3729 |
| PredictionMarket | PredictionMarket / Stake | L3737 |
| Stake | PredictionMarket / Stake | L3739 |
| Vendor | Vendor / InventoryItem / Redemption | L3743 |
| InventoryItem | Vendor / InventoryItem / Redemption | L3745 |
| Redemption | Vendor / InventoryItem / Redemption | L3747 |
| AccommodationApplication | AccommodationApplication / Occupant | L3753 |
| Occupant | AccommodationApplication / Occupant | L3755 |
| Sponsor | Content entities | L3763 |
| SponsorTier | Content entities | L3764 |
| Speaker | Content entities | L3765 |
| FAQEntry | Content entities | L3766 |
| Announcement | Content entities | L3767 |
| AuditLog | AuditLog | L3769 |
| Configuration | Configuration | L3777 |

### 3.6 Deployment and release checklist (§18) — 129 items

| § | Item (as written) | Line |
|---|---|---|
| 18.1 | Technology stack chosen and recorded (§1.4), satisfying NFR-SYS-1 | L4275 |
| 18.1 | Repository created, with this document committed under `docs/` | L4276 |
| 18.1 | Database provisioned, with a separate instance or schema for development | L4277 |
| 18.1 | Payment gateway account created in test mode; test keys obtained | L4278 |
| 18.1 | Email sending provider configured, with a verified sender domain | L4279 |
| 18.1 | File storage location decided, outside the web root (FR-SEC-1) | L4280 |
| 18.1 | Secret management decided; no secrets in source control (NFR-SEC-4) | L4281 |
| 18.1 | Team A given §15 (API requirements) and §15.7 (changes required of them) | L4282 |
| 18.2 | Ledger table created with a unique constraint on `idempotency_key` (FR-DATA-5) | L4288 |
| 18.2 | Application database role has `INSERT`/`SELECT` but no `UPDATE`/`DELETE` on the ledger (FR-DATA-6) | L4289 |
| 18.2 | Same append-only privileges applied to the audit table (FR-DATA-16) | L4290 |
| 18.2 | Unique constraint preventing duplicate active registration per participant and event (FR-DATA-2) | L4291 |
| 18.2 | Unique constraint preventing two line items for the same event in one order (FR-DATA-2a) | L4292 |
| 18.2 | Unique constraint preventing two `ACTIVE` capacity reservations per order and event (FR-DATA-2d) | L4293 |
| 18.2 | `Registration.is_paid` present and set from the parent order's payment, not inferred from `state` (FR-REG-6b) | L4294 |
| 18.2 | `MysteryQuestConfig` present, versioned, with an approval state and `approved_by` (FR-DATA-11a) | L4295 |
| 18.2 | `Attempt` carries difficulty for both quest types, plus Mystery config reference, version, activity kind and verification method | L4296 |
| 18.2 | `expected_answer` excluded from every participant-facing response (FR-DATA-11c) | L4297 |
| 18.2 | Order total equals the sum of its line items, checked in code and in reconciliation (FR-DATA-2b) | L4298 |
| 18.2 | Payment `target_type` for the registration flow is `REGISTRATION_ORDER`, never an individual registration (FR-DATA-3a) | L4299 |
| 18.2 | Available capacity computable as limit minus occupancies minus `ACTIVE` reservations (FR-DATA-2c) | L4300 |
| 18.2 | Unique constraint preventing two active team memberships per participant and event (FR-DATA-3) | L4301 |
| 18.2 | Unique constraint on `gateway_payment_id` (FR-DATA-4) | L4302 |
| 18.2 | Unique constraints preventing double reward per attempt and per challenge assignment (FR-DATA-9, FR-DATA-12) | L4303 |
| 18.2 | Unique constraint preventing double accommodation per person (FR-DATA-14) | L4304 |
| 18.2 | Gender uniformity enforced per accommodation application (FR-DATA-15) | L4305 |
| 18.2 | Foreign keys in place throughout (FR-DATA-24) | L4306 |
| 18.2 | All money stored as integer paise; all coins as integers; no floating point (FR-DATA-19) | L4307 |
| 18.2 | Indexes created per FR-DATA-7 and FR-DATA-17 | L4308 |
| 18.2 | Ledger-replay check: balances recomputed from entries match reported balances (AT-PAY-07) | L4309 |
| 18.3 | Festival start and end dates set, or deliberately left unannounced | L4315 |
| 18.3 | Day labels set; `provisional` flag set correctly | L4316 |
| 18.3 | Parent exhibits and Registerable Events created, replacing the placeholder list | L4317 |
| 18.3 | Per event: mode, team sizes, fee, capacity, Base Coins, winner coins, slots, venue, eligibility, registration window, roster lock | L4318 |
| 18.3 | Event Coordinators assigned to their events (FR-RBAC-6) | L4319 |
| 18.3 | Rupee-to-coin conversion rate entered — top-ups are refused until it is (FR-TOP-3) | L4320 |
| 18.3 | Top-up minimum and per-participant maximum set | L4321 |
| 18.3 | Coin expiry timestamp set, or deliberately left unset (FR-TOP-19b) | L4322 |
| 18.3 | Manual adjustment approval threshold set | L4323 |
| 18.3 | SideQuest configured as a Registerable Event (FR-SQ-2) | L4324 |
| 18.3 | SideQuest operating window set per day | L4325 |
| 18.3 | Daily attempt limits set; difficulty tiers and their rewards configured | L4326 |
| 18.3 | SideQuest pass thresholds set per tier, or deliberately left unset (FR-SQ-51b) | L4327 |
| 18.3 | Leaderboard reward table configured per activity and level, or rewards deliberately disabled (FR-SQ-63a) | L4328 |
| 18.3 | Ranking confirmed as accuracy-then-time — not reconfigured, since it is fixed (FR-SQ-62a) | L4329 |
| 18.3 | External platform chosen (deferred — FR-SQ-3a); a real export obtained and the importer tested against it (FR-SQ-35a) | L4330 |
| 18.3 | Excel template published to staff carrying all ten minimum fields (FR-SQ-30), so hand-prepared files match on the first attempt | L4331 |
| 18.3 | Importer tested against a hand-edited file, not only a clean vendor export (FR-SQ-28b) | L4332 |
| 18.3 | Accuracy and time taken confirmed present in every import, since the ranking depends on them (FR-SQ-62c) | L4333 |
| 18.3 | Tie handling beyond accuracy and time configured per board (FR-SQ-62b) | L4334 |
| 18.3 | Lab terminals registered (FR-SQ-19) | L4335 |
| 18.3 | Challenge pools created, approved by Admin, and activated | L4336 |
| 18.3 | Every challenge carries either `is_free: true` or a positive whole-coin fee — no challenge left unset (FR-CHL-7f) | L4337 |
| 18.3 | Challenge acceptance and completion offsets set (FR-CHL-11c) | L4338 |
| 18.3 | Accommodation: open/closed, charge per person, nights covered, eligibility, capacity | L4339 |
| 18.3 | Inventory items created with stock, coin prices and vendor assignments | L4340 |
| 18.3 | Vendor accounts created and QR codes printed | L4341 |
| 18.3 | Staff accounts created; roles assigned; Proctor permissions ready to grant | L4342 |
| 18.3 | Sponsors, speakers, FAQ populated | L4343 |
| 18.3 | Email templates reviewed | L4344 |
| 18.3 | Session timeouts, OTP window, redemption hold expiry, payment timeout, data retention period set | L4345 |
| 18.3 | Stock-aware top-up guard deliberately enabled or left off (FR-TOP-6b) | L4346 |
| 18.3 | Hosting sized against the confirmed scale figures in §1.8.1 (NFR-SYS-2) | L4347 |
| 18.3 | Venue connectivity assessed; stall siting and manual fallbacks agreed with staff (§1.8.2) | L4348 |
| 18.4 | Every acceptance test in §17 passes | L4354 |
| 18.4 | Payment gateway exercised end to end in test mode for all three flows | L4355 |
| 18.4 | Webhook signature verification confirmed to reject a forged webhook (AT-PAY-03) | L4356 |
| 18.4 | Webhook replayed three times; single effect confirmed (AT-PAY-04) | L4357 |
| 18.4 | Concurrency tested: simultaneous last-place confirmation, simultaneous redemption of the last unit, simultaneous spend of one balance (AT-REG-08, AT-RDM-09, AT-PAY-10) | L4358 |
| 18.4 | Two simultaneous multi-event checkouts competing for one last place — exactly one reserves it (AT-REG-03f) | L4359 |
| 18.4 | Combined checkout exercised end to end: three events, one payment, three child registrations advancing independently (AT-REG-03a–d) | L4360 |
| 18.4 | Blocked checkout confirmed to persist no order and reserve nothing (AT-REG-03) | L4361 |
| 18.4 | Expired order confirmed to release every reserved place at once (AT-REG-03e) | L4362 |
| 18.4 | Challenge assignment confirmed to wait for review approval, not fire on import (AT-CHL-19) | L4363 |
| 18.4 | Coins confirmed still spendable after the festival end date where no expiry timestamp has been reached (AT-TOP-11) | L4364 |
| 18.4 | Leaderboard payouts confirmed to use `LEADERBOARD_REWARD` (AT-SQ-45a) | L4365 |
| 18.4 | No external typing platform hardcoded anywhere (AT-SQ-47) | L4366 |
| 18.4 | Import source confirmed swappable against a stub API pull (AT-SQ-48) | L4367 |
| 18.4 | Load test at the confirmed scale figures, with the five spike points driven (AT-SYS-02, AT-SYS-03) | L4368 |
| 18.4 | Approval gates confirmed: unapproved pool and unapproved Mystery Quest config both unofferable (AT-CHL-24, AT-SQ-51) | L4369 |
| 18.4 | Email delivery confirmed for OTP, QR delivery and payment confirmation | L4370 |
| 18.4 | Password reset exercised end to end on both an NMIMS and an external account (AT-ACC-21 to AT-ACC-26) | L4371 |
| 18.4 | Reset endpoint confirmed not to leak account existence, including response timing (AT-ACC-22) | L4372 |
| 18.4 | OTP purposes confirmed non-interchangeable (AT-ACC-27, AT-ACC-28) | L4373 |
| 18.4 | Staff setup-link flow exercised: link issued, used, reused, expired, reissued (AT-ACC-36 to AT-ACC-41) | L4374 |
| 18.4 | Temporary passwords confirmed random and non-repeating across accounts and reissues (AT-ACC-42, AT-ACC-43) | L4375 |
| 18.4 | Security-state enforcement verified by calling the API directly, bypassing the frontend, on a participant endpoint, a staff endpoint and an admin endpoint (AT-ACC-46, AT-ACC-47, AT-ACC-50) | L4376 |
| 18.4 | Deny-by-default confirmed: a newly added authenticated endpoint is blocked for a restricted account with no annotation (AT-ACC-49) | L4377 |
| 18.4 | Server-side session invalidation confirmed by cookie replay (AT-ACC-54) | L4378 |
| 18.4 | QR generation, scanning and event-scoping confirmed (FR-REG-21, FR-REG-22) | L4379 |
| 18.4 | Result import exercised with a real file from the external platform | L4380 |
| 18.4 | Participant result upload confirmed to be rejected (AT-SQ-14) | L4381 |
| 18.4 | Role matrix (§2.4) verified cell by cell against the running system | L4382 |
| 18.4 | Ledger and audit delete attempts confirmed to fail at the database level (AT-RBAC-14, AT-RBAC-15) | L4383 |
| 18.4 | Coin circulation report balances (AT-ANL-03) | L4384 |
| 18.4 | Warden export generated and reviewed by the hostel office before it is needed | L4385 |
| 18.4 | Backups configured and a restore tested | L4386 |
| 18.4 | Monitoring and error alerting in place | L4387 |
| 18.4 | Scheduled jobs verified: hold release, expiry sweep, payment timeout, daily settlement, leaderboard rollover | L4388 |
| 18.4 | Team A integrated against the real API; §15.7 items 1, 2, 3 and 10 complete (FR-API-31) | L4389 |
| 18.4 | Load check on public content endpoints (NFR-API-1) | L4390 |
| 18.4 | Gateway switched from test to live keys; one small live payment verified and reconciled | L4391 |
| 18.5 | Operating window for the day confirmed | L4397 |
| 18.5 | Mystery Quest for the day configured and Admin-approved, if any (FR-SQ-56) | L4398 |
| 18.5 | Challenge pool for the day active and approved | L4399 |
| 18.5 | Proctor permissions granted for the day's shifts | L4400 |
| 18.5 | Terminal list checked; out-of-service terminals marked | L4401 |
| 18.5 | Mid-day: unresolved flagged attempts reviewed | L4402 |
| 18.5 | End of day: all flags resolved or force-settled, then daily settlement run (FR-SQ-45) | L4403 |
| 18.5 | End of day: leaderboard settled | L4404 |
| 18.5 | End of day: payment reconciliation run for all three flows | L4405 |
| 18.5 | End of day: active holds reviewed; aged holds investigated | L4406 |
| 18.5 | End of day: stock levels reviewed; low-stock items restocked or withdrawn | L4407 |
| 18.5 | End of day: failed email deliveries reviewed | L4408 |
| 18.5 | Before roster lock: at-risk teams report run and outstanding members chased (FR-TEAM-45) | L4409 |
| 18.6 | All events moved to `ADMIN_FINALIZED`, winners finalised, winner rewards issued | L4415 |
| 18.6 | All events moved to `SETTLED` | L4416 |
| 18.6 | All flagged attempts resolved or force-settled with reasons | L4417 |
| 18.6 | All holds in a terminal state (FR-ANL-14) | L4418 |
| 18.6 | Coin expiry timestamp reached or deliberately extended; spending state confirmed (FR-TOP-19c) | L4419 |
| 18.6 | Expiry sweep run, if an expiry timestamp was configured | L4420 |
| 18.6 | Close-out report produced (FR-ANL-20) | L4421 |
| 18.6 | All three payment flows reconciled against the gateway, discrepancies resolved or documented | L4422 |
| 18.6 | Vendor reconciliation complete; coins-versus-stock divergences explained | L4423 |
| 18.6 | Unrecovered reversal shortfalls documented (FR-ANL-19) | L4424 |
| 18.6 | Final exports taken: registrations, attendance, payments, ledger, attempts, challenges, predictions, vendor settlements, accommodation, audit log | L4425 |
| 18.6 | Data retention period applied; participant personal data purged on schedule, ledger and audit retained pseudonymised (NFR-PRIV-3) | L4426 |
| 18.6 | Gateway live keys rotated or revoked | L4427 |
| 18.6 | Post-festival review: defects found, decisions that did not work, notes for next year | L4428 |

## 4. Appendix A / B register with linked requirements

`Linked requirements` = IDs cited in the decision column (parsed, ranges expanded) plus hand-mapped IDs from `map.toml` `[origins]`. Analyst notes flag conflicts recorded in `SRS_ANALYSIS.md` §4.

| ID | Status | Decision / call (abridged) | Linked requirements | Analyst note | Line |
|---|---|---|---|---|---|
| A-01 | BINDING | Unified backend: one codebase, one database, SideQuest included | FR-SYS-3 | — | L4444 |
| A-02 | BINDING | Team B builds no participant-facing UI; Team A consumes APIs | FR-SYS-1, FR-SYS-2 | — | L4445 |
| A-03 | BINDING | Technology stack deferred until implementation begins | — | Superseded by A-78 (stack accepted) — C-01. | L4446 |
| A-04 | BINDING | Festival dates Admin-configurable; number of days variable | FR-SYS-4, FR-SYS-5, FR-SYS-6 | — | L4447 |
| A-05 | BINDING | Roles: Admin, Coin Manager, SideQuest Manager, Event Coordinator, Volunteer, Vendor, Participant | FR-RBAC-1 | — | L4448 |
| A-06 | BINDING | Proctor is a grantable permission, not a role | FR-RBAC-8, FR-RBAC-9 | — | L4449 |
| A-07 | BINDING | SideQuest Manager is a distinct role | — | — | L4450 |
| A-08 | BINDING | Event Coordinator has no SideQuest config rights without an explicit grant | FR-RBAC-3b | — | L4451 |
| A-09 | BINDING | Two-level event hierarchy: Parent Exhibit → Registerable Event; Admin decides the grouping | FR-CFG-2, FR-CFG-3, FR-CFG-4 | — | L4452 |
| A-10 | BINDING | Coins cannot pay registration fees; three isolated real-money flows | FR-PAY-1, FR-PAY-2, FR-PAY-3 | — | L4453 |
| A-11 | BINDING | Only verified gateway webhooks confirm payment | FR-PAY-5 | — | L4454 |
| A-12 | BINDING | Append-only ledger with database-enforced idempotency keys | FR-LDG-1, FR-LDG-2, FR-LDG-5, FR-LDG-12 | — | L4455 |
| A-13 | BINDING | Multi-event registration in one submission, fanned out into one record per event, grouped under one `RegistrationOrder` | FR-REG-3, FR-REG-4, FR-REG-4a | — | L4456 |
| A-14 | BINDING | Every team member must have an activated account, invited by SAP ID or Unique User ID, and must accept | FR-TEAM-21, FR-TEAM-22, FR-TEAM-26, FR-TEAM-27 | — | L4457 |
| A-15 | BINDING | Teams must not mix NMIMS and external participants | FR-TEAM-33 | — | L4458 |
| A-16 | BINDING | External participants may lead teams and pay | FR-TEAM-34 | — | L4459 |
| A-17 | BINDING | A participant may be on teams for different events, never two teams for one event | FR-TEAM-31, FR-TEAM-32 | — | L4460 |
| A-18 | BINDING | Only the leader manages the roster; members cannot leave voluntarily | FR-TEAM-35, FR-TEAM-36 | — | L4461 |
| A-19 | BINDING | Admin-set roster lock; unconfirmed registrations become `VOID` at lock, with no coins and no refund | FR-TEAM-40, FR-TEAM-41, FR-TEAM-42, FR-TEAM-43, FR-TEAM-44 | — | L4462 |
| A-20 | BINDING | Team leader pays the whole fee | FR-TEAM-46 | — | L4463 |
| A-21 | BINDING | Team coin rewards split equally, fractions rounded up | FR-REG-16, FR-REG-41 | — | L4464 |
| A-22 | BINDING | Two signup paths: NMIMS by SAP ID with email OTP; external by Admin approval with ID upload | FR-TEAM-2, FR-TEAM-3, FR-TEAM-4, FR-TEAM-9, FR-TEAM-10, FR-TEAM-11, FR-TEAM-12 | Amended by A-22a: external path verifies email by OTP before Admin approval — C-03. | L4465 |
| A-22a | BINDING | Both paths verify the email by OTP first. | FR-TEAM-8, FR-TEAM-8a, FR-TEAM-8b | — | L4466 |
| A-22b | BINDING | Password reset: request → OTP to the registered email → new password entered twice → sessions invalidated → redirect to login → sign in with new… | FR-TEAM-15a, FR-TEAM-15b, FR-TEAM-15c, FR-TEAM-15d, FR-TEAM-15f, FR-TEAM-15g | — | L4467 |
| A-22c | BINDING | Staff credentials are created by Admin. | FR-RBAC-14a, FR-RBAC-14b, FR-RBAC-14c, FR-RBAC-14d, FR-RBAC-14e, FR-RBAC-14f, FR-RBAC-14g, FR-RBAC-14h, FR-RBAC-14i, FR-RBAC-14j | — | L4468 |
| A-22d | BINDING | `PENDING_PASSWORD_SETUP`, `MUST_CHANGE_PASSWORD` and `FORCE_PASSWORD_RESET` are account-level security states enforced server-side on every protected… | FR-RBAC-14n, FR-RBAC-14o, FR-RBAC-14p, FR-RBAC-14q, FR-RBAC-14r, FR-RBAC-14s, FR-RBAC-14t | — | L4469 |
| A-22e | BINDING | Session invalidation is destructive server-side. | NFR-SEC-2a | — | L4470 |
| A-23 | BINDING | Unique User ID issued to every participant as the universal key | FR-TEAM-17 | — | L4471 |
| A-24 | BINDING | One QR per event registration | FR-REG-19 | — | L4472 |
| A-25 | BINDING | SideQuest is itself a Registerable Event with its own QR | FR-SQ-2 | — | L4473 |
| A-26 | BINDING | Check-in marks attendance only; no coins | FR-REG-27 | — | L4474 |
| A-27 | BINDING | No waitlist at capacity; Admin may raise the cap | FR-REG-11 | — | L4475 |
| A-28 | BINDING | No clash detection between concurrent events | FR-REG-44 | — | L4476 |
| A-29 | BINDING | No participant cancellation; no refunds on registration | FR-REG-33, FR-REG-34 | — | L4477 |
| A-30 | BINDING | Admin may cancel with a mandatory reason; Base Coins reversed; no refund | FR-REG-35, FR-REG-36 | — | L4478 |
| A-31 | BINDING | Typing Quest scored by external software, results imported from file | FR-SQ-3 | — | L4479 |
| A-32 | BINDING | Participants cannot upload results; staff only | FR-SQ-29 | — | L4480 |
| A-33 | BINDING | Difficulty tiers retained (Easy, Medium, Programmer), played externally | FR-SQ-24 | — | L4481 |
| A-34 | BINDING | Mystery Quest is in scope for v1, with its own difficulty levels, seven supported activity kinds and three verification methods; content… | FR-SQ-54 | — | L4482 |
| A-35 | BINDING | Daily leaderboards retained, isolated per day | FR-SQ-59, FR-SQ-60 | — | L4483 |
| A-36 | BINDING | Operating window Admin- and SideQuest-Manager-configurable per day | FR-SQ-4, FR-SQ-5 | — | L4484 |
| A-37 | BINDING | Unresolved flags never auto-rewarded; Admin may force-settle with a mandatory reason | FR-SQ-44, FR-SQ-46 | — | L4485 |
| A-38 | BINDING | Post-reward flags create reversal requests; original transaction never deleted | FR-SQ-47, FR-SQ-48, FR-SQ-49 | — | L4486 |
| A-39 | BINDING | Challenge acceptance fee Admin-configurable, default 0 | FR-CHL-7 | 'default 0' conflicts with A-75 and FR-CHL-7e/7f ('no default'); SRS body follows A-75 — C-04. | L4487 |
| A-40 | BINDING | Predictions carried over from the Event Coin SRS unchanged | FR-PRD-1 | — | L4488 |
| A-41 | BINDING | Conversion rate Admin-configurable, deliberately unset in this document | FR-TOP-1, FR-TOP-2 | — | L4489 |
| A-42 | BINDING | Top-ups non-refundable; coins never convertible to money | FR-TOP-13, FR-TOP-14 | — | L4490 |
| A-43 | BINDING | Expiry governed solely by an Admin-configured timestamp. | FR-TOP-17, FR-TOP-20 | 'scope it to a campaign' is undefined against the single-pool ledger (FR-TOP-26) — C-11, OD-06. | L4491 |
| A-44 | BINDING | Expiry and non-refundability disclosed at the point of purchase | FR-TOP-22, FR-TOP-23 | — | L4492 |
| A-45 | BINDING | Vendors are the volunteer team; no real money flows to vendors | FR-RDM-1, FR-RDM-2 | — | L4493 |
| A-46 | BINDING | Vendor account represents a stall, not a person; Admin-created | FR-RDM-3, FR-RDM-4 | — | L4494 |
| A-47 | BINDING | Vendor owns the QR; the participant scans it | FR-RDM-8 | — | L4495 |
| A-48 | BINDING | Inventory tracked per item; redemption blocked at zero stock | FR-RDM-18, FR-RDM-20 | — | L4496 |
| A-49 | BINDING | Accommodation for 1 to 4 people; solo permitted | FR-ACM-2 | — | L4497 |
| A-50 | BINDING | Gender collected per person; groups must be single-gender | FR-ACM-6, FR-ACM-7 | — | L4498 |
| A-51 | BINDING | No in-system room assignment; Excel export for the warden | FR-ACM-1, FR-ACM-20 | — | L4499 |
| A-52 | BINDING | Accommodation non-refundable through the system | FR-ACM-18 | — | L4500 |
| A-53 | BINDING | Admin manages sponsors, speakers, announcements and FAQ via API | FR-CNT-1, FR-CNT-2 | — | L4501 |
| A-54 | BINDING | Team A keeps the About narrative and all editorial/visual fields | FR-CNT-2, FR-CNT-3 | — | L4502 |
| A-55 | BINDING | Email is the only notification channel | FR-CNT-12 | — | L4503 |
| A-56 | BINDING | One release, not a demo release; placeholder events replaced by configuration | FR-CFG-1 | — | L4504 |
| A-57 | BINDING | One monolithic SRS as the single source of truth | — | — | L4505 |
| A-58 | BINDING | One combined checkout per submission, modelled as a `RegistrationOrder` with one line item and one child registration per event (§3.1.1, §5.2a) | FR-PAY-3a, FR-PAY-3b, FR-PAY-3c, FR-PAY-3d, FR-PAY-3e, FR-REG-4a | — | L4511 |
| A-59 | BINDING | All-or-nothing pre-payment validation. | FR-REG-5, FR-REG-5a, FR-REG-5b, FR-REG-5c, FR-REG-5d, FR-REG-10, FR-REG-10a, FR-REG-10b | — | L4512 |
| A-60 | BINDING | Confirmation, Base Coins and QR codes remain independent per child registration after the combined payment | FR-REG-6, FR-REG-6c, FR-REG-6d, FR-REG-6e | — | L4513 |
| A-61 | BINDING | Daily challenge assigned only after human review approval, with deadlines relative to assignment (§8.5) | FR-CHL-11a, FR-CHL-11b, FR-CHL-11c, FR-CHL-11d | — | L4514 |
| A-62 | BINDING | Coin expiry governed solely by the Admin-configured timestamp; the festival end date has no implicit effect. | FR-TOP-17, FR-TOP-19, FR-TOP-19a, FR-TOP-19b, FR-TOP-19c, FR-TOP-20 | 'campaign or coin group' is undefined against the single-pool ledger (FR-TOP-26) — C-11, OD-06. | L4515 |
| A-63 | BINDING | Dedicated `LEADERBOARD_REWARD` ledger type for leaderboard payouts, separable from attempt and winner rewards | FR-SQ-64a | — | L4516 |
| A-64 | BINDING | Mystery Quest is in scope for v1, with its own difficulty levels, seven supported activity kinds, three verification methods, and Admin approval… | FR-SQ-54, FR-SQ-54a, FR-SQ-55a, FR-SQ-55b, FR-SQ-56 | — | L4517 |
| A-65 | BINDING | Scale confirmed: 2,000 accounts, 5,000 registrations, 300 peak concurrent users, ≥1,000 expected registrations, with named spike points (NFR-SYS-2,… | NFR-SYS-2, NFR-SYS-2a | — | L4518 |
| A-66 | BINDING | Venue internet is available. No offline queueing; redemption stops if connectivity fails | FR-SYS-9, FR-SYS-10 | — | L4519 |
| A-67 | BINDING | External typing platform deferred and not hardcoded. | FR-SQ-3a, FR-SQ-3b, FR-SQ-3c | — | L4520 |
| A-68 | BINDING | Challenge acceptance fee approval chain: SideQuest Manager proposes, Admin approves the pool and its fees before activation. | FR-CHL-7, FR-CHL-7a, FR-CHL-7c, FR-CHL-10 | 'default 0' conflicts with A-75 and FR-CHL-7f — C-04. 'Forfeit on every failure path' includes cases that cannot occur — C-12. | L4521 |
| A-69 | BINDING | First-completion reward once per participant for the whole festival, paid in addition to the tier reward, as two separate ledger entries | FR-SQ-51, FR-SQ-51d, FR-SQ-51e | — | L4522 |
| A-70 | BINDING | Participant-requested refunds must not exist in the UI or the API for any of the three flows. | FR-REG-33, FR-REG-34, FR-TOP-13, FR-TOP-15, FR-ACM-18 | — | L4523 |
| A-71 | BINDING | Document status: "Functionally baselined; technology stack pending final selection." §1.4 stays explicitly deferred; the candidate table is not a… | — | Status wording superseded by A-78 and the document header — C-01. | L4524 |
| A-72 | BINDING | Mandatory v1 result process (§7.7.0): participant completes → staff prepare/update the Excel by hand → staff upload → validate and store →… | FR-SQ-28a, FR-SQ-28b, FR-SQ-28c | — | L4525 |
| A-73 | BINDING | Minimum Excel fields fixed (FR-SQ-30): Unique User ID, SAP ID where applicable, name, SideQuest/Event ID, festival day, attempt number, difficulty… | FR-SQ-30 | — | L4526 |
| A-74 | BINDING | Leaderboard ranking fixed: accuracy first, time taken as tie-breaker, Admin-configured handling only for ties surviving both | FR-SQ-62, FR-SQ-62a, FR-SQ-62b | — | L4527 |
| A-75 | BINDING | Acceptance fee is a whole-coin amount, with no default. | FR-CHL-7d, FR-CHL-7e, FR-CHL-7f | — | L4528 |
| A-76 | BINDING | Accommodation payments non-refundable both inside and outside the system. | FR-ACM-18, FR-ACM-19, FR-ACM-19a | — | L4529 |
| A-77 | BINDING | Rankings are published before coins are paid — ranking on import, reward on review approval | FR-SQ-28c | — | L4530 |
| A-78 | BINDING | Technology stack accepted (supersedes FR-SYS-13's original wording, §1.4): Django 5.2 LTS + DRF, Python 3.12/3.13, managed PostgreSQL 17 or 18,… | FR-SYS-13, NFR-SYS-1 | — | L4531 |
| B-01 | UNCONFIRMED | External-applicant rejection: email with optional Admin note; reapplication permitted; Admin queue has approve/reject with a reason field; all audited | FR-TEAM-11, FR-TEAM-13, FR-TEAM-14 | — | L4539 |
| B-02 | UNCONFIRMED | Admin-initiated cancellation exists, with mandatory reason, Base Coin reversal and no refund | FR-REG-35, FR-REG-36 | — | L4540 |
| B-03 | UNCONFIRMED | Vendor is a distinct role whose account represents the stall; Volunteers on shift operate it | FR-RDM-3, FR-RDM-5 | — | L4541 |
| B-04 | UNCONFIRMED | Accommodation groups must be single-gender; per-person charge and nights Admin-configurable | FR-ACM-7, FR-ACM-10 | — | L4542 |
| B-05 | UNCONFIRMED | Top-up minimum and per-participant maximum, Admin-configurable, defaulting to no cap | FR-TOP-6 | — | L4543 |
| B-06 | UNCONFIRMED | Accommodation payment is a third isolated money flow | FR-PAY-2, FR-ACM-14 | — | L4544 |
| B-07 | UNCONFIRMED | Event Coordinator submits results; Admin finalises and `WINNER_REWARD` issues on finalisation | FR-REG-38, FR-REG-39, FR-REG-40 | — | L4545 |
| B-08 | UNCONFIRMED | Registration deadline and roster lock are separate Admin settings | FR-TEAM-40 | — | L4546 |
| B-09 | UNCONFIRMED | SideQuest participation needs an activated account and a confirmed SideQuest registration, but no other paid event | FR-SQ-2 | — | L4547 |
| B-10 | UNCONFIRMED | One challenge per participant per day, Admin able to raise it | FR-CHL-14 | — | L4548 |
| B-11 | UNCONFIRMED | The API contract in §15 is authoritative; Team A adapts | FR-API-31 | — | L4549 |
| B-12 | UNCONFIRMED | No waitlist at capacity | FR-REG-11 | — | L4550 |
| B-13 | UNCONFIRMED | Provisional capacity holds expire so unpaid registrations do not block others | FR-REG-5c, FR-REG-13 | — | L4551 |
| B-14 | UNCONFIRMED | Festival-day boundaries follow Asia/Kolkata and Admin's configured days, not UTC midnight | FR-SQ-12, FR-DATA-20 | — | L4552 |
| B-15 | UNCONFIRMED | Rounding surplus from team coin splitting is reported in reconciliation | FR-ANL-12 | — | L4553 |
| B-16 | UNCONFIRMED | Stated integrity limitation on file-imported results, with a platform API pull as a future option | FR-SQ-34, FR-SQ-35 | — | L4554 |
| B-17 | UNCONFIRMED | Password hashing must be Argon2, bcrypt or scrypt | NFR-SEC-1 | — | L4555 |
| B-18 | UNCONFIRMED | Participants prohibited by default from staking on predictions concerning events they are competing in | FR-PRD-14 | — | L4556 |
| B-19 | UNCONFIRMED | Soft deletion for configuration entities referenced by settled records | FR-DATA-21 | — | L4557 |
| B-20 | UNCONFIRMED | Per-field error codes and a machine-readable error catalogue (§15.5) | FR-API-5, FR-API-28 | — | L4558 |
| B-21 | UNCONFIRMED | Permissions are a catalogue (`PROCTOR`, `SIDEQUEST_MANAGE`, `SIDEQUEST_REVIEW`, `EVENT_MANAGE`), with configure and review split (§2.1.1) | FR-RBAC-3a, FR-RBAC-3b, FR-RBAC-3c, FR-RBAC-3d | — | L4564 |
| B-22 | UNCONFIRMED | "Passing" a SideQuest = `APPROVED`, plus an optional Admin-configured per-tier threshold (§7.9.1) | FR-SQ-51a, FR-SQ-51b, FR-SQ-51c | — | L4565 |
| B-23 | OVERRULED | Daily challenge assigned on clean import — OVERRULED. Assignment now waits for human review approval (FR-CHL-11a). | FR-CHL-11c, FR-CHL-11d, FR-CHL-11e, FR-CHL-11a | Overruled by A-61. | L4566 |
| B-24 | UNCONFIRMED | External-platform identity resolved by an operator-recorded handle captured at attempt start, joined on handle + session + date (§7.7.1) | FR-SQ-35a, FR-SQ-35b, FR-SQ-35c, FR-SQ-35d, FR-SQ-35e | — | L4567 |
| B-25 | UNCONFIRMED | Leaderboard reward table per activity and tier: paying ranks, amounts, tie handling, minimum participation (FR-SQ-63a) | FR-SQ-63a, FR-SQ-63b | — | L4568 |
| B-26 | UNCONFIRMED | Circulation-versus-stock reporting plus an optional, default-off stock-aware top-up guard (§10.2.1) | FR-TOP-6a, FR-TOP-6b, FR-TOP-6c | — | L4569 |
| B-27 | UNCONFIRMED | Handover confirmed by the operator entering the participant's short code, with a pending-holds list as fallback (FR-RDM-12a–d) | FR-RDM-12a, FR-RDM-12b, FR-RDM-12c, FR-RDM-12d | — | L4570 |
| B-28 | UNCONFIRMED | Staff and vendor endpoints specified (§15.4a), with mobile-web and manual-entry requirements | FR-API-31a, FR-API-31b | — | L4571 |
| B-29 | UNCONFIRMED | Hold expiry is per type: redemption holds expire in minutes, prediction holds never expire (FR-LDG-19) | FR-LDG-19, FR-LDG-19a | — | L4572 |
| B-30 | UNCONFIRMED | Accommodation charge is flat, not pro-rated by nights stayed (FR-ACM-12a–c) | FR-ACM-12a, FR-ACM-12b, FR-ACM-12c | — | L4573 |
| B-31 | UNCONFIRMED | Accommodation capacity hard-enforced at submission with provisional holds (FR-ACM-12d) | FR-ACM-12d | — | L4574 |
| B-32 | OVERRULED | One payment per registration — OVERRULED. Replaced by one combined checkout per submission with a `RegistrationOrder` parent entity (§3.1.1, §5.2a) | — | Overruled by A-58. | L4575 |
| B-33 | SUPERSEDED | Load assumption — SUPERSEDED by confirmed figures. | NFR-SYS-2 | Superseded by A-65. | L4576 |
| B-34 | CONFIRMED | No offline queueing; manual fallback for every staff action except redemption, which stops (§1.8.2) | FR-SYS-9, FR-SYS-10, FR-SYS-11 | — | L4577 |
| B-35 | UNCONFIRMED | Order state machine: `VALIDATING` → `AWAITING_PAYMENT` → `PAID` → `COMPLETED`, with `BLOCKED`, `EXPIRED` and `FAILED` (§5.2a) | — | Origin of the §5.2a order state table (non-ID content). | L4583 |
| B-36 | UNCONFIRMED | Pre-checkout validation endpoint `POST /api/registrations/validate`, dry-run with no order and no reservation (FR-API-19a) | FR-API-19a | — | L4584 |
| B-37 | UNCONFIRMED | `CapacityReservation` as a first-class entity with `ACTIVE`/`CONVERTED`/`RELEASED` states (§16.2) | FR-DATA-2c, FR-DATA-2d | — | L4585 |
| B-38 | UNCONFIRMED | Challenge deadlines clamped to the festival end, and assignment refused where the usable window falls below an Admin-configurable minimum — with the… | FR-CHL-11e | — | L4586 |
| B-39 | UNCONFIRMED | An expiry extension after the sweep has run is applied by appending compensating credits, never by deleting `EXPIRY` entries (FR-TOP-20c) | FR-TOP-20c | — | L4587 |
| B-40 | UNCONFIRMED | First-completion and tier rewards written as two separate ledger entries sharing one correlation ID (FR-SQ-51d) | FR-SQ-51d | — | L4588 |
| B-41 | UNCONFIRMED | Changing a fee on an approved pool returns the pool to `PENDING_APPROVAL` (FR-CHL-7b) | FR-CHL-7b | — | L4589 |
| B-42 | UNCONFIRMED | Spike points isolatable from each other — public browsing must not degrade registration, and staff paths must not contend with participant traffic… | NFR-SYS-4 | — | L4590 |
| B-43 | UNCONFIRMED | `Registration.is_paid` as an explicit marker, not inferred from `state` (§16.2) | — | Origin of the Registration.is_paid field (§16.2). | L4591 |
| B-44 | UNCONFIRMED | `MysteryQuestConfig` as a first-class versioned, Admin-approved entity (§16.2), modelled on `ChallengePool` | FR-DATA-11a, FR-DATA-11b, FR-DATA-11c | — | L4592 |
| B-45 | UNCONFIRMED | `difficulty_tier` generalised to both quest types; Mystery attempts additionally carry config reference, version, activity kind and verification… | — | Origin of the generalised Attempt.difficulty_tier field (§16.2). | L4593 |
| B-46 | UNCONFIRMED | Capacity not re-tested at confirmation (FR-REG-7 condition 6 rewritten) | FR-REG-7 | Makes the §18.4 'simultaneous last-place confirmation (AT-REG-08)' checklist item stale — C-18. | L4594 |
| B-47 | UNCONFIRMED | Capacity exhaustion removed as a valid post-payment accommodation rejection reason (FR-ACM-16) | FR-ACM-16 | — | L4595 |
| B-48 | UNCONFIRMED | §3.2.1 renumbered §3.1.1 | — | Editorial renumbering; no requirement. | L4596 |
| B-49 | UNCONFIRMED | `is_free` as a stored flag with a database constraint (FR-DATA-11d) | FR-DATA-11d | — | L4597 |
| B-50 | UNCONFIRMED | Optional import fields enumerated (FR-SQ-30a) — score, speed, error count, external result ID stored when present, never required | FR-SQ-30a | — | L4598 |
| B-51 | UNCONFIRMED | Leaderboard rankings generated on import, before review (FR-SQ-28c) | FR-SQ-28c | — | L4599 |
| B-52 | UNCONFIRMED | Approval blocked for a pool containing an unset fee (FR-CHL-7f) | FR-CHL-7f | — | L4600 |
| B-61 | UNCONFIRMED | Forced password change before any other action (FR-RBAC-14j) | FR-RBAC-14j | — | L4601 |
| B-68 | UNCONFIRMED | Deny-by-default enforcement in one layer, with a four-endpoint allowlist (FR-RBAC-14o to FR-RBAC-14q) | FR-RBAC-14o, FR-RBAC-14p, FR-RBAC-14q | — | L4602 |
| B-69 | UNCONFIRMED | `security_state` read per request, never cached across requests (FR-DATA-28) | FR-DATA-28 | — | L4603 |
| B-70 | UNCONFIRMED | At most one live credential-setup token per account (FR-DATA-30) | FR-DATA-30 | — | L4604 |
| B-62 | UNCONFIRMED | Reset responses identical whether the account exists (FR-TEAM-15i) | FR-TEAM-15i | — | L4605 |
| B-63 | UNCONFIRMED | OTPs carry a purpose and are not interchangeable (FR-TEAM-15j) | FR-TEAM-15j | — | L4606 |
| B-64 | UNCONFIRMED | A mismatched password confirmation does not consume the OTP (FR-TEAM-15d) | FR-TEAM-15d | — | L4607 |
| B-65 | OWNER-BACKED | No automatic sign-in after reset; redirect to login (FR-TEAM-15g) | FR-TEAM-15g | Reasoning column states 'The owner's decision'; corroborated by A-22b. | L4608 |
| B-66 | UNCONFIRMED | Password-changed confirmation email (FR-TEAM-15h) | FR-TEAM-15h | — | L4609 |
| B-67 | UNCONFIRMED | OTP codes and reset tokens stored hashed (FR-DATA-25, FR-DATA-27) | FR-DATA-25, FR-DATA-27 | — | L4610 |

## 5. Requirements resting only on unconfirmed builder's calls

These are normative SRS text, but the only decision behind each is an Appendix B call the owner has not confirmed (no Appendix A decision corroborates it). They are buildable as written; they are listed so the owner can confirm or override them before the module that implements them is planned.

| Req ID | § | Builder's call | Summary |
|---|---|---|---|
| NFR-SYS-4 | 1.8.1 | B-42 | Each spike above must be isolatable from the others. |
| FR-RBAC-3a | 2.1.1 | B-21 | Permissions must be a general catalogue, not a single Proctor flag. |
| FR-RBAC-3c | 2.1.1 | B-21 | Every permission grant must support an optional scope (event, or lab session) and an optional expiry, as… |
| FR-RBAC-3d | 2.1.1 | B-21 | The permission matrix in §2.4 expresses role-level capability. |
| NFR-SEC-1 | 2.5.2 | B-17 | Passwords must be stored using a purpose-built password hashing function with a per-user salt and a deliberate work… |
| FR-LDG-19 | 3.3.7 | B-29 | Hold expiry must be configurable per hold type, not as one global value, because the two types have very different… |
| FR-LDG-19a | 3.3.7 | B-29 | Where a prediction market is never settled, Admin must resolve it by voiding it (FR-PRD-7), which returns every stake… |
| FR-REG-7 | 5.3 | B-46 | A registration must reach `CONFIRMED` only when all of the following hold: |
| FR-REG-13 | 5.4 | B-13 | A capacity reservation must not persist beyond an Admin-configurable provisional-hold period. |
| FR-REG-38 | 5.9 | B-07 | An Event Coordinator assigned to an event must be able to submit its results: placed participants or teams, in order,… |
| FR-REG-39 | 5.9 | B-07 | Submitting results must move the event to `RESULTS_PENDING`. |
| FR-REG-40 | 5.9 | B-07 | Only Admin must be able to finalise winners. |
| FR-TEAM-13 | 6.2.2 | B-01 | On rejection the account becomes `REJECTED` and the applicant is notified by email, including any Admin note. |
| FR-TEAM-14 | 6.2.2 | B-01 | Every approval and rejection must be audited with the acting Admin, decision, reason and timestamp. |
| FR-TEAM-15h | 6.2.3 | B-66 | The participant must be notified by email that their password was changed, including the time. |
| FR-TEAM-15i | 6.2.3 | B-62 | The response to a reset request must be identical whether or not an account exists for the supplied identifier — the… |
| FR-TEAM-15j | 6.2.3 | B-63 | Reset OTPs and signup OTPs must be distinct in purpose and must not be interchangeable. |
| FR-SQ-12 | 7.3 | B-14 | "Day" must be evaluated in Asia/Kolkata (IST) and must align to the festival day boundaries Admin configures, not to… |
| FR-SQ-30a | 7.7.0 | B-50 | The following may additionally be carried where the chosen platform supplies them, and must be stored when present:… |
| FR-SQ-35a | 7.7.1 | B-24 | The system must resolve imported rows to attempts by an operator-recorded external identity, captured at attempt start. |
| FR-SQ-35b | 7.7.1 | B-24 | The import must join each result row to an attempt on the triple: external handle + session + attempt date. |
| FR-SQ-35c | 7.7.1 | B-24 | Admin and SideQuest Manager must be able to maintain a persistent mapping of participant to external platform handle,… |
| FR-SQ-35d | 7.7.1 | B-24 | A result row whose external handle matches no attempt in the session must be reported as unmatched and must be… |
| FR-SQ-35e | 7.7.1 | B-24 | The system must not fall back to matching on participant name (FR-SQ-31), even where an external handle is missing. |
| FR-SQ-34 | 7.7.2 | B-16 | The system must record, and the Admin Portal must display, the following known limitation: because results are produced… |
| FR-SQ-35 | 7.7.2 | B-16 | Where the external platform exposes a result API, the system should be able to replace file import with a direct API… |
| FR-SQ-51a | 7.9.1 | B-22 | A SideQuest attempt passes when it reaches state `APPROVED` and, where Admin has configured a performance threshold for… |
| FR-SQ-51b | 7.9.1 | B-22 | Admin and SideQuest Manager must be able to configure an optional performance threshold per quest and tier — minimum… |
| FR-SQ-51c | 7.9.1 | B-22 | A result that fails a configured threshold must reach `REJECTED` with the unmet threshold named, and must earn no… |
| FR-SQ-63a | 7.11 | B-25 | Admin must be able to configure, per board: |
| FR-SQ-63b | 7.11 | B-25 | Where no reward table is configured for a board, settlement must finalise the standings and issue no coins. |
| FR-CHL-7b | 8.4 | B-41 | Changing a fee on an approved pool must return that pool to `PENDING_APPROVAL`, because the participant-facing terms… |
| FR-CHL-11e | 8.5 | B-38 | Where a configured offset would extend beyond the end of the festival, the deadline must be clamped to the festival end. |
| FR-CHL-14 | 8.5 | B-10 | One challenge per participant per day. |
| FR-PRD-14 | 9.4 | B-18 | A participant must not be able to stake on a market concerning an event in which they are a registered participant,… |
| FR-TOP-6 | 10.2 | B-05 | Admin must be able to configure a minimum top-up amount and a maximum total top-up per participant, both defaulting to… |
| FR-TOP-6a | 10.2.1 | B-26 | The dashboard must report coins in circulation against the coin value of remaining inventory (§14.4), so organisers can… |
| FR-TOP-6b | 10.2.1 | B-26 | Admin must be able to set a stock-aware top-up guard: a threshold at which top-ups close automatically because the coin… |
| FR-TOP-6c | 10.2.1 | B-26 | Admin must be able to close top-ups manually at any time, independently of the guard. |
| FR-TOP-20c | 10.4 | B-39 | An extension must be applied before the expiry job has run. |
| FR-RDM-5 | 11.2 | B-03 | Whichever Volunteers are on shift operate the stall through its Vendor account. |
| FR-RDM-12a | 11.4 | B-27 | Handover must be confirmed by the stall operator entering the participant's short-lived redemption code into the vendor… |
| FR-RDM-12b | 11.4 | B-27 | The redemption code must be short enough to read aloud and type (6 alphanumeric characters is sufficient), must be… |
| FR-RDM-12c | 11.4 | B-27 | The vendor portal must also show a live list of the stall's pending holds, so an operator can confirm by selection… |
| FR-RDM-12d | 11.4 | B-27 | Where the stall device is signed in as the Vendor (stall) account, the operating Volunteer should additionally identify… |
| FR-ACM-10 | 12.4 | B-04 | Admin must be able to configure: |
| FR-ACM-12a | 12.4 | B-30 | The charge is flat regardless of how many of the covered nights a person actually stays. |
| FR-ACM-12b | 12.4 | B-30 | Arrival and departure dates must still be collected, because the warden needs them for planning, and must be validated… |
| FR-ACM-12c | 12.4 | B-30 | The form must state that the charge covers the configured period in full and is not pro-rated. |
| FR-ACM-12d | 12.4 | B-31 | Where Admin has set a capacity limit, it must be hard-enforced at submission, with a provisional hold on places while… |
| FR-ACM-14 | 12.5 | B-06 | Accommodation payment must be its own real-money flow (FR-PAY-2), with its own payment records and reconciliation,… |
| FR-ACM-16 | 12.5 | B-47 | Admin must be able to review and reject an application after payment, with a mandatory reason — for example where an… |
| FR-ANL-12 | 14.4 | B-15 | The system must produce a coin circulation report: |
| FR-API-5 | 15.1 | B-20 | Error responses must carry a machine-readable `code` from the catalogue in §15.5, so the frontend can distinguish… |
| FR-API-19a | 15.4.1 | B-36 | The system must expose a pre-checkout validation endpoint, `POST /api/registrations/validate`, which runs every check… |
| FR-API-31a | 15.4a | B-28 | Staff endpoints used on the day — check-in scanning, lab check-in, attempt start, redemption confirmation — must be… |
| FR-API-31b | 15.4a | B-28 | Every staff endpoint that scans or looks up a participant must degrade to manual key entry (SAP ID or Unique User ID),… |
| FR-API-28 | 15.5 | B-20 | The system must distinguish at least these failure kinds by `code`: |
| FR-API-31 | 15.7 | B-11 | Until items 1, 2, 3 and 10 are implemented on the frontend, registration cannot function end to end. |
| FR-DATA-28 | 16.2 | B-69 | `security_state` must be read on every authenticated request by the single enforcement layer of FR-RBAC-14o. |
| FR-DATA-25 | 16.2 | B-67 | An OTP must be stored as a hash. |
| FR-DATA-30 | 16.2 | B-70 | At most one `CredentialSetupToken` per account must be unconsumed and unexpired at a time; issuing a new one supersedes… |
| FR-DATA-27 | 16.2 | B-67 | The reset token must be single-use and short-lived, and must be consumed in the same transaction that writes the new… |
| FR-DATA-2c | 16.2 | B-37 | Available capacity must be computable as limit minus confirmed occupancies minus `ACTIVE` reservations, efficiently… |
| FR-DATA-2d | 16.2 | B-37 | A unique constraint must prevent two `ACTIVE` reservations for the same order and event. |
| FR-DATA-11a | 16.2 | B-44 | A `MysteryQuestConfig` must not be offered to participants unless its state is `ACTIVE` and it has an `approved_by`… |
| FR-DATA-11b | 16.2 | B-44 | Every Mystery Quest `Attempt` must reference the `MysteryQuestConfig` and its version in force when the attempt began,… |
| FR-DATA-11c | 16.2 | B-44 | `expected_answer` must never appear in any participant-facing API response. |
| FR-DATA-11d | 16.2 | B-49 | A constraint must enforce the `is_free` invariant: `is_free = true` requires `acceptance_fee = 0`; `is_free = false`… |
| FR-DATA-20 | 16.3 | B-14 | Every timestamp must be stored with timezone information. |
| FR-DATA-21 | 16.3 | B-19 | Soft deletion must be used for configuration entities that settled records reference — events, challenge definitions,… |

