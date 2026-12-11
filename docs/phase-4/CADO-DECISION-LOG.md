# CADO decision log: Phase 4 (11 December 2026, from 17:30 IST)

**Author:** Chief Approval & Decision Officer (CADO), acting under the owner's delegation of routine technical decisions (`docs/AI_DECISION_REGISTER.md`, header; memory "delegated technical authority").

**Scope of this file:**
- the slice inventory;
- the dependency graph;
- the CADO decisions (CADO-01 onwards);
- the welfare-access workflow;
- the institutional gates for accommodation intake;
- the agent allocation until 23:45 IST.

**Labels:**
- **[SRS]:** `docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md`. It is read, never modified.
- **[OWNER]:** an owner decision (SD-nn, ACC-n, or the clarification of 11 December 17:30).
- **[ED]:** the decision register.
- **[CADO]:** decided here.
- **NEEDS INDEPENDENT REVIEW:** a significant architecture, security or data-model decision. It is built as decided, and it does not count as accepted until a separate reviewer agent (security-auditor, or architect plus database-engineer) has reported on it.

**Not decided here.** Institutional matters stay with the owner and the institution: privacy approval, official prices, capacity, gender values, the retention period, opening intake, and publishing student data. §5 lists what each one needs. No institutional value is invented anywhere in this file.

---

## 1. Phase 4 slice inventory (verified from git, 11 December 17:29 IST)

**Status key:**
- **VERIFIED-INTEGRATED:** committed on `phase-4/business-modules`, with recorded verification.
- **COMMITTED-NOT-INTEGRATED:** a slice commit exists, but it is not on the line branch.
- **IN-PROGRESS:** an agent is working on it.
- **NOT-STARTED.**
- **BLOCKED:** its dependencies are unfinished.

**Line-branch head:** `phase-4/business-modules` @ `fd9d550`.

**Integration branch:** `int/4.10` @ `92b2fb8` contains `int/4.5` (`dd6fa86`) on top of `fd9d550`. Its full `all` run, `20261211T172123-28d12e` on lane 3, was in the main suite at 58% at 17:29 (static checks and `srs_trace check` passed).

| Slice | Status | Evidence | Depends on |
|---|---|---|---|
| 4.1 Festival configuration | VERIFIED-INTEGRATED | `4f68776`; `4.1-SLICE-RECORD.md` | CP-Z |
| 4.2a Sponsors, speakers, FAQ, cache | VERIFIED-INTEGRATED | `79aa1c2`; record | 4.1 |
| 4.2b Public event feed and schedule | VERIFIED-INTEGRATED | `e2b6a11`; record | 4.3, 4.2a |
| 4.3 Event catalogue and lifecycle core | VERIFIED-INTEGRATED | `f596195`; record | 4.1 |
| 4.4a Coin ledger core | VERIFIED-INTEGRATED | `7869c57`; record | 4.1 |
| 4.4b Adjustments, approvals, reversals | VERIFIED-INTEGRATED | `e3e5562`; record (main 4463, race 188, walk 107) | 4.4a |
| 4.7a Email template core | VERIFIED-INTEGRATED | `095328d`; record | CP-Z |
| 4.15a Retention jobs | VERIFIED-INTEGRATED | `4fcc9d8`; record | CP-Z |
| 4.12a Redemption, inventory, vendors | VERIFIED-INTEGRATED | `f747d8a`; integrated tree `e12224c`: main 4679/4679, race 207/207 (board log 16:50) | 4.4 |
| 4.5 Payments core | COMMITTED-NOT-INTEGRATED (on `int/4.10`, verification running) | `a4cc795`; merged `3e91aaf` + fix `dd6fa86`; run `20261211T172123-28d12e` lane 3 | 4.1 |
| 4.10 Predictions (backend) | COMMITTED-NOT-INTEGRATED (on `int/4.10`, verification running) | `ac9861d`; merged `081f7a5`; `4.10-SLICE-RECORD.md` on `int/4.10` | 4.4, 4.3 |
| 4.10-P Predictions portal screens | NOT-STARTED (unblocked) | the 4.10 record says "Portal screens still needed" | 4.10 |
| 4.6a1 Checkout and capacity reservation | IN-PROGRESS (agent, `wt-4.6a1-checkout`, lane 5) | base `a57a76e` (= `c1f2f62` + `int/4.10` `081f7a5`); 22 uncommitted paths incl. `registrations/0003_order_payment_link.py`, `payable.py`; festival `0008_registration_hold` | 4.3, 4.5 seam |
| 4.6a2 Staff registration views | BLOCKED (plan outline only) | `4.6a-CHECKOUT-CP0-PLAN.md` §22 | 4.6a1 CP-4 |
| 4.6b1a / 4.6b1b Payment confirmation, Base Coins, QR | BLOCKED (plan adopted) | `4.6b-4.11a-CP0-ADOPTION.md` | 4.4, 4.5 integrated, 4.6a1, 4.7a |
| 4.6b2 | BLOCKED (outlined) | `4.6b-PAYMENT-CONFIRMATION-CP0-PLAN.md` | 4.6b1 |
| 4.6c1 Teams engine | BLOCKED (plan DRAFT, not reviewed) | `4.6c-TEAMS-CP0-PLAN.md` (board log 13:25) | 4.6b1 |
| 4.6c2 Rosters, at-risk report, team emails | BLOCKED (outlined) | 4.6c plan §21 | 4.6c1 CP-3 |
| 4.6d Roster lock, VOID, Admin cancellation | BLOCKED (no plan) | ED-09, ED-10 decided | 4.6c |
| 4.6e Check-in and attendance | BLOCKED (no plan) | board §2 | 4.6b |
| 4.6f Results, finalisation, settlement | BLOCKED (no plan) | ED-11 decided | 4.6d |
| 4.7b Announcements and preferences | NOT-STARTED. Split by CADO-09: **4.7b1 unblocked**; 4.7b2 BLOCKED on 4.6b1 | board §2 (needs 4.7a, 4.6b) | 4.7a; 4.6b1 for the FR-CNT-9 email |
| 4.8a–4.8e SideQuest | BLOCKED (no plans) | ED-15 to ED-18 decided | 4.6b, 4.4; then in order |
| 4.9 Challenges | BLOCKED (no plan) | ED-13, ED-14 decided | 4.8c, 4.8e |
| 4.11a1a Top-ups core | NOT-STARTED (**unblocked** on the `int/4.10` base) | plan adopted (`4.6b-4.11a-CP0-ADOPTION.md`) | 4.4, 4.5, 4.7a |
| 4.11a1b Top-ups portal, races, verify | BLOCKED | same | 4.11a1a |
| 4.11a2 Reversals and exceptions view | BLOCKED (outlined) | `4.11a-TOPUPS-CP0-PLAN.md` §21 | 4.11a1 |
| 4.11b Expiry sweep and stock guard | BLOCKED (no plan) | ED-12 decided; ED-C6 open | 4.11a, 4.12 |
| 4.12b Settlement, reconciliation, exports, shift operators | NOT-STARTED. Split by CADO-10: **4.12b1 unblocked** (needs CP-0); 4.12b2 deferred | `4.12-REDEMPTION-CP0-PLAN.md` §21 | 4.12a (done) |
| 4.13a1/4.13a2 Accommodation booking backend | IN-PROGRESS (agent, `wt-4.13-accommodation`, lane 6) | snapshot `ccf6b4d`; **mid-merge of `081f7a5`** (MERGE_HEAD), accommodation `0002_booking`, `0003_composite_keys`, `0004_welfare`, festival `0008_accommodation_limits`; `welfare.py`, `booking_admin_views.py` | 4.5, 4.7a, PR #4 `0001` |
| 4.13a-P Accommodation portal | COMMITTED-NOT-INTEGRATED (agent done) | `wip/4.13-portal` @ `dfedffd` (`ff3f7b5` + review fixes) | 4.13a API |
| 4.13-UI Participant accommodation (website) | COMMITTED-NOT-INTEGRATED (agent done; separate repository) | `wt-ui-accommodation` `feat/accommodation-booking` @ `595444b` | 4.13a API |
| 4.13w Welfare-access hardening (new, §4) | NOT-STARTED; BLOCKED on 4.13a commit (same files) | this file, §4 | 4.13a; two-Admin cap (CADO-08) |
| 4.13b Warden export and COMPLETED | BLOCKED (outlined) | 4.13 plan §21 | 4.13a CP-Z |
| 4.14a Dashboard, funnels, oversight | BLOCKED | board §2 | 4.6f, 4.8c, 4.12 |
| 4.14b Reconciliation, close-out, exports | BLOCKED | board §2 | all above |
| 4.15b Export and purge | BLOCKED | ED-C1 open | 4.14b |

**Other work:**
- **PR #4** (hostel requests) is integrated: `e14d315` merged into `fd9d550`.
- **Phase 2 polish** (ED-01, ED-02) is integrated as `09033d0`.

**Matrix status counts.** These are counts of status cells across all rows (requirements and ATs), grepped from the generated matrix. They are indicative only; `scripts/srs_trace.py` is authoritative.

| Tree | Tested | Partial | Pending |
|---|---|---|---|
| `phase-4/business-modules` | 177 | 109 | 569 |
| `int/4.10` | 217 | 127 | 511 |

**Registry sizes** (for pinned-count tests at integration):

| Tree | Capabilities | Audit actions |
|---|---|---|
| Line branch | 24 | 70 |
| `int/4.10` | 27 | 85 |
| 4.6a1 tree | 29 (+`REGISTER_FOR_EVENTS`, `VIEW_OWN_REGISTRATIONS`) | 89 |
| 4.13a tree | 28 (+`APPLY_ACCOMMODATION`) | 101 |

---

## 2. Dependency graph and what can start now

```
DONE (line):  4.1  4.2a  4.2b  4.3  4.4a  4.4b  4.7a  4.15a  4.12a  [PR#4, ED-01/02]
ON int/4.10:  4.5 ── 4.10                     (lane-3 full run in progress)
IN PROGRESS:  4.6a1 (<- 4.3, 4.5)   4.13a (<- 4.5, 4.7a, PR#4)
DONE, WAITING: 4.13a-P (portal), 4.13-UI (site)   (<- 4.13a)

UNBLOCKED NOW:  4.11a1a (<- 4.4, 4.5, 4.7a)    4.7b1 (<- 4.7a)    4.12b1 (<- 4.12a)    4.10-P (<- 4.10)
                plan-only: 4.6c1 review, 4.13b CP-0, 4.6a2 CP-0, 4.8a CP-0

NEXT:   4.6a1 ─► 4.6a2
        4.6a1 + 4.5 ─► 4.6b1a ─► 4.6b1b ─► 4.6c1 ─► 4.6c2
                                 ├─► 4.6e
                                 ├─► 4.7b2 (FR-CNT-9)
                                 └─► 4.8a ─► 4.8b ─► 4.8c ─► 4.8d ─► 4.8e ─► 4.9
        4.6c ─► 4.6d ─► 4.6f ─► 4.14a ─► 4.14b ─► 4.15b
        4.11a1a ─► 4.11a1b ─► 4.11a2
        4.11a + 4.12 ─► 4.11b
        4.13a ─► 4.13w ─► (intake gates, §5)
        4.13a ─► 4.13b

CRITICAL PATH: 4.6a1 ─► 4.6b1 ─► 4.6c1 ─► 4.6d ─► 4.6f ─► 4.14a ─► 4.14b ─► 4.15b
```

### 2.1 Slices that can start now in parallel

Each one depends only on committed work. New worktrees use base `int/4.10` @ `92b2fb8` (CADO-03).

| Slice | Plan | Files and apps owned | Shared-registry touch points | Size |
|---|---|---|---|---|
| **4.11a1a** Top-ups core | `4.11a-TOPUPS-CP0-PLAN.md` + `4.6b-4.11a-CP0-ADOPTION.md` (ADOPTED) | new `backend/apps/topups/**`, `backend/tests/topups/**`, `backend/tests_committed/test_topup_races.py` | `capabilities.py` (+topup rows); `audit/actions.py` (+topup actions); `festival` migration `00NN_topup_settings` (CADO-01; regenerates `festival_ps_values_positive`); `SETTING_FIELDS`; `config/urls.py`; beat (`expire_due`); `notifications` template registration; `srs_trace.py` `HELD_PARTIAL` (FR-TOP-5); `map.toml`; CONVENTIONS **§9m** | about 4 to 5 h (adoption: 4.11a1 is 6.5 to 8 h in total) |
| **4.7b1** Announcements (without FR-CNT-9) | **needs CP-0 plan** (about 40 min, architect) | new `backend/apps/announcements/**`, its tests; portal `admin-portal/src/pages/announcements/**`, `api/announcements.ts` | `capabilities.py` (+`MANAGE_ANNOUNCEMENTS {ADMIN}`); audit (+created, edited, published, unpublished); `notifications` (queued announcement send, per-recipient outcome, FR-CNT-11; preference check, FR-CNT-16); settings (send rate); `config/urls.py`; public-content cache invalidation (4.2a); CONVENTIONS **§9n**; `srs_trace` FR-CNT-9 Pending | about 3.5 to 4.5 h |
| **4.12b1** Settlement, reconciliation, exports (no shift operator) | **needs CP-0 plan** (outline at `4.12` plan §21) | `backend/apps/redemption/{settlement,reports,exports}.py`, new views and urls inside `redemption`, tests; portal `pages/settlement/**` | `capabilities.py` (+`VIEW_SETTLEMENT {ADMIN, COIN_MANAGER}`, `EXPORT_REDEMPTION {ADMIN}`); audit (+`redemption.exported`); `config/urls.py` (via `redemption/urls.py`); CONVENTIONS **§9o**; `srs_trace` (AT-RDM-13, 14; FR-RDM-26–28); no migration expected (indexes exist: `redemption_movement_vendor_idx`) | about 3 to 4 h |
| **4.10-P** Predictions portal | 4.10 plan §12 (portal section) | `admin-portal/src/pages/predictions/**`, `admin-portal/src/api/predictions.ts`, its Vitest | `admin-portal/src/auth/capabilities.json` pins, `AppShell` nav entry, `shell.test.tsx` nav count, `backendDrift.test.ts` | about 2 to 3 h; **no backend lane** (Vitest only) |
| Plan-only: **4.6c1 review**, **4.13b CP-0**, (later) 4.6a2 CP-0, 4.8a CP-0 | existing drafts and outlines | read-only (architect); writes only the new plan or adoption file | none | 45 to 90 min each |

**Not startable tonight:**
- **4.13w:** it edits the files the active 4.13a agent owns. It starts after the 4.13a commit and is done by that same agent (§6).
- **4.13b:** needs 4.13a CP-Z.
- Everything that depends on 4.6b.

---

## 3. CADO decisions (Category A and B)

### CADO-01: Integration order and migration numbering (A, TEAM DECISION)

**Problem.** Two branches both use festival `0008`:
- 4.6a1 has `0008_registration_hold`;
- 4.13a has `0008_accommodation_limits`.

Both also regenerate `festival_ps_values_positive` from `SETTING_FIELDS`. New slices (4.11a1a, 4.7b1) will add further festival migrations.

**Options.**
- (a) First come, first served.
- (b) A fixed integration order, with each later migration renumbered and its CHECK regenerated on the integration leaf.

**Decision (b).** The order is:
1. `int/4.10`, once its lane-3 run is green, merged into `phase-4/business-modules`;
2. 4.6a1 (festival **0008**);
3. 4.13a (festival **0009**, regenerating the CHECK over the integrated `SETTING_FIELDS`; accommodation `0002`–`0004` unchanged);
4. 4.13a-P and 4.13w;
5. 4.11a1a (festival **0010**);
6. 4.7b1 (festival **0011**, if it needs settings);
7. 4.12b1 (no migration expected).

**How new slices name migrations.** On their branch they use `00NN_<name>`, with a comment saying "renumbered at integration". The reverse guards use `IS DISTINCT FROM` (the 4.13a adoption L-8 precedent).

**Rationale.** Critical path first, then the owner's accommodation priority. `dd6fa86` shows that the CHECK's field order must match the model, so the regeneration must happen on the leaf.

**Affected workstreams:** all backend.

### CADO-02: CONVENTIONS section letters (A)

The worktrees already claim:
- `9k` = 4.6a1, which `wt-4.6a1-checkout` placed between 9f and 9g. It moves to after 9j at integration.
- `9l` = 4.13a.

New letters:

| Section | Slice |
|---|---|
| 9m | 4.11a1 |
| 9n | 4.7b1 |
| 9o | 4.12b1 |
| 9p | 4.13w welfare access (or a subsection 9l.x if the 4.13a agent prefers) |
| 9q | reserved for 4.6b1 |

Prevents letter collisions at hand-merge time.

### CADO-03: Base commit for new worktrees (A)

**Decision.** New slices branch from `int/4.10` @ `92b2fb8` now, without waiting for the lane-3 run.
- If the run finds a defect, the fix lands on `int/4.10`, and each slice merges it before its final run.
- New slices do **not** branch from `fd9d550`: it lacks 4.5, which 4.11a1a needs.

### CADO-04: Shared-registry discipline (A)

Each slice adds only its own entries to:
- `capabilities.py`, `audit/actions.py`, `SETTING_FIELDS`, `config/urls.py`;
- the route registry and credential sweep;
- `srs_trace.py` `HELD_PARTIAL` and `map.toml`;
- the portal capability pins.

On its branch, a slice updates pinned counts to its own branch's truth. The coordinator recomputes them at integration and never takes a slice's number blindly; `e12224c` (`SETTING_KEYS` drift 23 vs 27) is the precedent.

No slice edits another slice's rows.

### CADO-05: PR #4 hostel-request list exposes welfare data (A/B). NEEDS INDEPENDENT REVIEW (privacy, security)

**Problem (verified):**
- `backend/apps/accommodation/views.py` `staff_payload()` (line 140) embeds `own_payload()` (lines 113–137). That payload includes `medical`, `accessibility`, `emergency_name`, `emergency_relation` and `emergency_phone`.
- `StaffListView` (line 237) returns it for every row of a paginated list: `page_size` 50, `max_page_size` 200 (`apps/core/pagination.py`).
- No read is audited. The list also searches free text (`travelling_from`).
- The same code is unchanged in `wt-4.13-accommodation` (lines 178–197).
- This breaks the owner's 17:30 policy: every read audited, no bulk access, an emergency path only. It also breaks the ED-33 "never in a list" rule, which so far applied only to the booking flow.

**Options:**
- (a) Leave it, because only two Admins exist.
- (b) Strip the welfare fields from list and summary, and serve them per record through the §4 audited, reason-bearing route.
- (c) Delete the REQUESTS flow.

**Decision (b).**
- The list and detail payloads for hostel requests keep a single flag, `welfare_declared: true|false`.
- The values come only from the §4 endpoints.
- `by_gender` counts in `StaffSummaryView` stay, because they are aggregates.

**Rationale.** (a) still allows silent bulk reading. (c) removes owner-merged work (PR #4, `e14d315`) that ED-34 keeps behind `intake_mode`.

**Affected:** 4.13w (backend), and the 4.13a-P portal `HostelRequests.tsx` (it must call the per-record route).

### CADO-06: The REQUESTS intake mode has no privacy gate (B). NEEDS INDEPENDENT REVIEW (data model)

**Problem.**
- `configuration.booking_blockers()` gates only `BOOKING`.
- Setting `intake_mode = REQUESTS` would open a flow that collects medical, accessibility and emergency text into `HostelRequest`, with:
  - no recorded privacy approval;
  - no retention period;
  - no purge (`welfare.purge_due` covers only `OccupantWelfare`).

**Decision.**
- `REQUESTS` gets the same two blockers as BOOKING (`PRIVACY_APPROVAL_UNSET`, `RETENTION_UNSET`) plus `NO_GENDER_OPTIONS`.
- The purge job blanks `HostelRequest.medical`, `accessibility` and `emergency_*` after `welfare_retention_days` past `check_out`, with one audit row per request (counts only).
- **Migration:** none if blanking satisfies the existing NOT NULL text columns. Otherwise a nullable alteration in accommodation `0005`.

**Rationale.** Same data, same rules (ED-33). ED-34 already says that no unapproved intake mode may launch.

**Affected:** 4.13w.

### CADO-07: The welfare emergency-access workflow (B; §4). NEEDS INDEPENDENT REVIEW (security, privacy, data model)

See §4.

### CADO-08: Hard cap of two non-suspended Admin accounts (A security control, recording the owner's 17:30 clarification). NEEDS INDEPENDENT REVIEW (in progress)

**Owner policy [OWNER].** The Admin Portal is used only by the President and the Vice President of NMIMS TechFiesta, who hold the only two Admin accounts.

**Decision (being implemented by the coordinator).**
- Creating an Admin, promoting an account to Admin, or reinstating a suspended Admin is refused when two non-suspended Admin accounts already exist.
- The check runs under the existing active-Admin advisory lock (`accounts.admin_set.ADMIN_SET_LOCK_KEY`), so two concurrent creations cannot both pass.
- Under that lock, "non-suspended" counts every Admin row whose state can sign in or will be able to, including `PENDING_PASSWORD_SETUP`.

**Review checklist (for the security review now running):**
- races on create/promote/reinstate, including one race test on two connections;
- interaction with the SD-71 last-active-Admin protection;
- the recovery path if one Admin is lost or compromised: suspend that account, then create its replacement, which the cap allows once the count is 1. This must be documented in the runbook;
- whether a server-side break-glass management command is needed if both accounts are locked out. Recommended: yes, operator-only, audited, with no HTTP route.

**Consequence.** Welfare data is reachable by at most two people (with §4 controls), which meets the owner's requirement without a new permission.

### CADO-09: Split 4.7b (B)

**Decision.**
- **4.7b1 (now)** covers:
  - FR-CNT-6, 7, 8, 10, 11 and 16;
  - announcements with event scope for *display*;
  - platform-wide email to all ACTIVE participants, queued and rate-controlled, with per-recipient outcomes;
  - preferences that may suppress announcement email but never transactional email.
- **4.7b2 (after 4.6b1)** covers FR-CNT-9: event-scoped email only to `CONFIRMED` registrations. It needs real CONFIRMED rows.

**Rationale.** FR-CNT-9 is the only clause that needs 4.6b, and the rest is independent work that can be done tonight.

### CADO-10: Split 4.12b (B)

**4.12b1 (now)** covers:
- FR-RDM-25, 26, 27 and 28;
- FR-RDM-12d, keeping the stated fallback "the Vendor account alone is recorded";
- AT-RDM-13 and 14;
- two CSV exports (Admin, audited, `no-store`, under `local_timeouts`).

**The plan's expected owner questions, decided as recommended:**
- divergence tolerance **zero**;
- a stall's own corrections are **listed and flagged**.

**4.12b2 (the shift operator) is deferred.** A Volunteer re-entering staff credentials on a stall device is security-sensitive and needs its own review. Under ED-C16, no Volunteer credentials may exist at all.

### CADO-11: BOOKING gate for the payment adapter (A)

**Decision.** Add a blocker, `PAYMENT_ADAPTER_NOT_LIVE`, to `booking_blockers()` when production settings are active and the configured adapter is not a live provider adapter.

**Rationale.**
- ED-31 refuses the fake adapter under production (`payments.E001`/`E002`), and initiation then fails closed.
- Without this blocker, an Admin could open BOOKING and every participant would hit a payment failure after the capacity hold.
- The gate makes the state visible before opening.

**Affected:** 4.13w.

### CADO-12: Test-lane and load policy (A)

**Lanes:**
- Lanes 3, 5 and 6 are in use (`int/4.10`, 4.6a1, 4.13a). Lane 4 is assumed in use by the coordinator's preview (`wt-int-preview`).
- Free lanes are 0, 1, 2 and 7. Lane 0 stays the coordinator's integration lane.

**Rules:**
- **At most three full `all` runs at any time.** The 4.10 run had 28 load-timing failures under parallel load (board §6c).
- Implementers run subset suites (`tests/<app>`, their race file) until CP-3.
- A failure that looks like a timing failure is re-run as a subset before anyone touches code.
- A full run is announced to the coordinator before it starts.

### CADO-13: Welfare is never in the warden export (B)

FR-ACM-21 [SRS] lists 14 columns, none of them welfare. **4.13b must not add medical, accessibility or emergency-contact columns.** A Warden is told what they need by the President or VP, through the §4 disclosure note [OWNER 17:30].

### CADO-14: ED-C13 is withdrawn (record)

**[OWNER 17:30]:**
- No grantable accommodation permission.
- Welfare access is the Admin role through `MANAGE_ACCOMMODATION` (already `_ADMIN` in `backend/apps/access/capabilities.py`), enforced server-side, together with CADO-08.

**Effects:**
- The B-21 catalogue (SD-101 (2)) is unchanged.
- No `access` migration is needed.

### CADO-15: Predictions portal as its own item (A)

4.10's record lists the portal as not built, so it becomes 4.10-P. It is frontend only, and its backend contract is CONVENTIONS §9j on `int/4.10`.

---

## 4. Welfare data: emergency-response access workflow (CADO-07). NEEDS INDEPENDENT REVIEW

**Policy inputs:**
- **[OWNER] ACC-2:** medical, accessibility and emergency contact are required.
- **[ED] ED-33:** separate purgeable table `OccupantWelfare`; one audited Admin read.
- **[OWNER 17:30]:** only the President and the VP (the two Admin accounts) may see gender, medical, accessibility or emergency-contact data. A Warden never has system access.
- **[SRS]:** FR-ACM-9 (gender is restricted), NFR-PRIV-1 and NFR-PRIV-2.

### 4.1 Authority

The authority checks are layered:
1. **Role check:** `IsAuthenticated` + `requires(Capability.MANAGE_ACCOMMODATION)`, which is Admin only. There is **no** grantable permission (CADO-14).
2. **Account check:** the existing gate requires account state `ACTIVE` and security state `NONE` on every request.
3. **Account cap:** CADO-08 bounds the Admin set to two people.

**Revocation.** Suspending an Admin ends their sessions (SD-80).

**No step-up re-authentication in v1.** The emergency path must be fast. Reviewers may recommend a password re-prompt for `ACCOMMODATION_OPERATIONS` reads only.

### 4.2 Endpoints (they replace the 4.13a `GET …/welfare`)

All endpoints are `POST`, so the reason travels in the body, never in a URL or log line. All responses are `Cache-Control: no-store`. Every request is refused before any lookup unless it has a valid `purpose` and `note`.

| Route | Returns | Notes |
|---|---|---|
| `POST /api/admin/accommodation/applications/<ref>/welfare/access` `{purpose, note}` | The welfare of that one application's occupants (at most the group maximum), plus an `access_id` | Booking flow (`OccupantWelfare`) |
| `POST /api/admin/accommodation/hostel-requests/<id>/welfare/access` `{purpose, note}` | One hostel request's welfare fields, plus an `access_id` | PR #4 flow (CADO-05) |
| `POST /api/admin/accommodation/welfare/lookup` `{unique_user_id | ref, purpose, note}` | **The emergency retrieval path** (details below) | Exactly one key (a 400 if both or neither are given) |
| `POST /api/admin/accommodation/welfare/access/<access_id>/disclosure` `{recipient_role, recipient_name, channel, note}` | `{}` | The "disclosed to" record (details below) |
| `GET /api/admin/accommodation/welfare/access-log?page=` | Who accessed whose record, when, purpose and disclosures, with **no welfare values and no note text** | Mutual oversight between the two Admins; also visible in the full audit log (`VIEW_FULL_AUDIT`) |

**The emergency lookup** returns one person's declaration. It is taken from their PAID, CONFIRMED or COMPLETED application, or else their latest hostel request, and it includes:
- name and Unique User ID;
- application ref and state;
- covered nights;
- medical, accessibility and emergency contact.

It does **not** depend on `intake_mode`. It works for a suspended participant and after the stay, until the purge. A miss answers 404 and is still audited.

**The disclosure record** has these fields:
- `recipient_role`: `WARDEN`, `MEDICAL`, `SECURITY` or `FAMILY`, or `OTHER` with text;
- `recipient_name`: 2–100 characters;
- `channel`: `IN_PERSON`, `PHONE` or `MESSAGE`;
- `note`: 0–300 characters.

Only the Admin who made the access can record its disclosure. It must be recorded within 24 h of the access.

**Unchanged:**
- Participants read and correct only their own declaration (`…/welfare/mine`, audited `accommodation.welfare_corrected` with field names only).
- **No list, search, export, print-all, email, log line or audit row ever carries a welfare value.** There is no free-text search on welfare fields.
- The portal never stores welfare in `localStorage`. It clears the values from memory when the panel closes.

### 4.3 Per-read reason capture

| Field | Values | Rule |
|---|---|---|
| `purpose` | `EMERGENCY` or `ACCOMMODATION_OPERATIONS` | Required, exact enum |
| `note` | Free text, 5–300 characters after NFKC and trimming | Required. The UI warns: "Describe why; do not copy medical details here." |

**Storage.** The purpose, note, actor, time, source address, subject ids and the access path go in a new **purgeable** table, `accommodation_welfareaccess`. It is not append-only, because the note may contain personal context. It is purged with the welfare rows it refers to, plus 30 days (team default; it never outlives `welfare_retention_days` by more than that).

The disclosure rows live in `accommodation_welfaredisclosure`, which has a foreign key to the access row and the same purge rule.

### 4.4 Audit fields (append-only `AuditLog`; ids, enums and counts only, per SD-88 / P-7)

| Action | Actor, target | Metadata |
|---|---|---|
| `accommodation.welfare_viewed` (exists; extended) | The Admin; target `accommodation_application:<ref>` or `hostel_request:<id>` | `access_id`, `purpose`, `path` (`APPLICATION`, `HOSTEL_REQUEST` or `LOOKUP`), `lookup_key_type` (`UUID` or `REF`, lookup only), `result` (`FOUND` or `NOT_FOUND`), `accounts` (ids), `occupant_count`, `note_length` |
| `accommodation.welfare_access_refused` (new) | The Admin | `reason_code` (`RATE_LIMITED`, `INVALID_PURPOSE`, `INVALID_NOTE` or `NOT_FOUND`), `path` |
| `accommodation.welfare_disclosed` (new) | The Admin | `access_id`, `recipient_role`, `channel` (the recipient's name stays in the purgeable table) |
| `accommodation.welfare_corrected` (exists) | The participant | Field names only |
| `accommodation.welfare_purged` (exists; also covers CADO-06) | SYSTEM | Counts |

Every audit row also carries `correlation_id` and `source_address`. The read and its audit row commit in one transaction (as `welfare.read_for_admin` does today): no audit row means no data.

### 4.5 Rate limits against bulk access

The limits use `AttemptLimiter` (`apps/accounts/throttles.py`). They **fail closed** (SD-40) and return 429 with `Retry-After`. Every refusal is audited.

| Scope | Default (team value, Category B, Admin-editable as TB-54 settings) |
|---|---|
| `welfare_ops` per Admin | 10 accesses per hour (`ACCOMMODATION_OPERATIONS`) |
| `welfare_emergency` per Admin | 20 accesses per hour (`EMERGENCY`) |
| `welfare_global` | 30 per hour across both Admins |
| `welfare_lookup_miss` per Admin | 5 misses per 15 min (stops enumeration by Unique User ID) |

**Rules:**
- Lowering a limit takes effect at once. Raising one requires a reason and is audited.
- Each `EMERGENCY` access, and any limiter refusal, queues a plain **security notice** email to the *other* Admin. The notice says who, when, the purpose and the application ref, and carries no welfare value. This gives mutual oversight between the two holders.

### 4.6 Incident-handling note (for the runbook)

1. **Suspected misuse of welfare data** (an unexplained access-log entry, or a disclosure without a record):
   - the other Admin reviews `welfare/access-log` and the audit log;
   - if needed, suspends the account (SD-80), which ends its sessions; CADO-08 then allows a replacement Admin;
   - the institution's incident contact is informed. That contact and the procedure are institutional (§5, gate G-13).
2. **Evidence preservation:** a setting `welfare_purge_hold` (Admin, reason, audited) pauses the purge during an investigation. The audit rows are append-only and unaffected.
3. **System unavailable during a medical emergency:** by design, no bulk copy exists (no export). The fallback is the participant's own phone and the on-site medical process. Whether the institution wants a sealed offline emergency sheet is an **owner question** (ED-C17 below). The system will not produce one unless approved.
4. **Wrong disclosure:** record it as a disclosure with `OTHER` and a note, then follow the institution's breach process.

### 4.7 Build slice 4.13w (after the 4.13a commit; same agent and worktree)

**Code:**
- accommodation migration `0005_welfare_access` (two tables, plus the hostel-request purge if CADO-06 needs a column change);
- `welfare_access.py` (a service, one transaction per read);
- routes in `booking_admin_views.py` and `booking_urls.py`;
- CADO-05 payload stripping in `views.py`;
- CADO-06 and CADO-11 blockers in `configuration.py`;
- three limiter scopes, two audit actions and four settings.

**Tests:**
- every role except Admin gets 403;
- no welfare value appears in any list, export, email, log or audit row (extend the existing planted-value sweep and AST test);
- the limiter fails closed;
- a miss is audited;
- disclosure works only by the accessing Admin;
- purge cascade.

**Portal:** the welfare panel with a purpose/note dialog (`ReasonDialog.tsx` exists), plus a disclosure form.

**Size:** about 2.5 to 3 h.

### 4.8 Owner questions recorded

- **ED-C16 (open, owner).** The other SRS staff roles (Coin Manager, Event Coordinator, Volunteer, SideQuest Manager, Vendor) remain in the code because SRS workflows depend on them. For example, a Vendor confirms a redemption at its stall (FR-RDM-12d), and Volunteers check participants in (4.6e) and proctor (4.8).
  - Under the owner's 17:30 policy, no credentials are issued for these roles.
  - **The question:** does the President or VP operate those workflows themselves, or will specific vendor or coordinator credentials be authorised later?
  - **No code blocks those roles today.** CADO-08 caps only Admins. Until the owner answers:
    - 4.12b2 (shift operator) is deferred (CADO-10);
    - 4.6e and 4.8 plans must state who operates them.
- **ED-C17 (open, owner).** Whether any offline emergency copy of welfare data is permitted (§4.6 step 3). The default is no.

---

## 5. Institutional gates before accommodation intake can open

**What the system enforces.**
- `configuration.booking_blockers()` (`wt-4.13-accommodation/backend/apps/accommodation/configuration.py`) refuses `intake_mode = BOOKING` while any blocker remains.
- CADO-06 extends this to `REQUESTS`.
- CADO-11 adds the payment adapter.
- Nothing below is set by engineering.

| # | Gate | Supplied by | What the system checks | Readiness work still to do |
|---|---|---|---|---|
| G-1 | **ED-C5** gender option values | Hostel office, via the owner | `NO_GENDER_OPTIONS` while the Admin list is empty; an option cannot be deactivated while BOOKING is open (`genders.py:108`) | 4.13a commit and integration; Admin enters the values |
| G-2 | **ED-C14** institutional privacy approval reference (for example a memo number) | Institution (privacy or Dean's office) | `PRIVACY_APPROVAL_UNSET` | Recommend that the reference cite the purpose-notice version `WELFARE_NOTICE_VERSION` (texts.py), so the approval covers the exact wording |
| G-3 | **ED-C14** retention period (days after the covered period) | Institution | `RETENTION_UNSET`; the purge job `accommodation-purge-welfare` (beat, hourly) | CADO-06 extends the purge to hostel requests; verify the beat entry on the integrated tree |
| G-4 | Official charge per person | Owner or finance | `CHARGE_UNSET`; bounds `MIN_CHARGE_PAISE`/`MAX_CHARGE_PAISE` | none |
| G-5 | Covered nights (first and last) | Owner or hostel | `NIGHTS_UNSET`; both or neither; ≤ `MAX_NIGHTS`; not before the day before the festival | none |
| G-6 | Application window (opens, closes) | Owner | `WINDOW_UNSET`; `NOT_YET_OPEN` / `CLOSED` | none |
| G-7 | Capacity (places) | Hostel office | `CAPACITY_UNSET`; `FULL` under the G11a capacity lock and trigger | none |
| G-8 | NMIMS-student eligibility (FR-ACM-11) and review on/off (ED-19, default off) | Owner | The stored values (not blockers) | Owner confirms both explicitly |
| G-9 | Disclosures: the NFR-PRIV-2 purpose and consent text, the welfare attestation, the no-refund statement (FR-ACM-18/19a; ED-C11 keeps "no refunds") and the late-capture rule (ED-C2) | Institution (wording approval); owner (ED-C2) | Texts versioned in code and echoed with the accepted terms version; refund-wording guard (adoption L-2) | Owner decides ED-C2; the institution approves the text version under G-2 |
| G-10 | Live payment provider (OD-01: Razorpay live keys, live adapter) | Owner or finance (keys); engineering (adapter follow-up, ED-31) | `payments.E001`/`E002` refuse the fake in production; CADO-11 `PAYMENT_ADAPTER_NOT_LIVE` | **The live adapter is not built.** It is a follow-up slice, and keys are never committed |
| G-11 | **Operating-process sign-off:** the President/VP emergency retrieval procedure (§4), the warden information-sharing procedure (disclosure records), the incident contact (§4.6) | Owner and institution | The disclosure and access log exist (4.13w) | Runbook section; owner sign-off; ED-C16 and ED-C17 answered |
| G-12 | **Admin set = the President and the VP only** | Owner | CADO-08 cap (≤ 2 non-suspended Admins) | Cap implemented by the coordinator; security review in progress |
| G-13 | **ED-C15** approval to open intake (BOOKING) | Owner | An Admin sets `intake_mode` with a reason (audited); refused while G-1 to G-7 and G-10 are open | Only after G-14 |
| G-14 | **Technical verification** | Engineering | — | (1) 4.13a committed; integrated after 4.6a1 (CADO-01); full main, race and walk with the CP-1 round trip green. (2) 4.13w built, with its independent review (CADO-05, 06, 07) closed. (3) CADO-08 reviewed. (4) Portal (`dfedffd` + 4.13w panel) and participant site (`595444b`) browser-checked against the integrated backend. (5) Development DB migrated (SD-107). (6) Email templates registered. (7) 4.13b warden export before the first stay (not required to open intake). |

---

## 6. Agent allocation, 17:30 to 23:45 IST (about 6 h)

**Constraints:**
- Lanes 3–6 are in use; 0, 1, 2 and 7 are free. Lane 0 is the coordinator's.
- At most three concurrent full runs (CADO-12).
- One owner per workstream; file ownership is disjoint except for the shared registries, which the coordinator merges (CADO-04).

### 6.1 Agents already running (do not disturb)

| Workstream | Owner (agent) | Worktree and lane | Files owned |
|---|---|---|---|
| B Registration | 4.6a1 backend engineer | `wt-4.6a1-checkout`, lane 5 | `backend/apps/registrations/**`, festival `0008_registration_hold`, its tests; the portal Settings rows it already touches |
| G Accommodation | 4.13a backend engineer, **then 4.13w (same agent)** | `wt-4.13-accommodation`, lane 6 | `backend/apps/accommodation/**`, festival `0008→0009_accommodation_limits`, accommodation tests |
| Integration | Coordinator | `wt-int-4.10` lane 3, lane 0; `wt-int-preview` | `int/*`, the board, `phase-4/business-modules` merges, CADO-08 cap code |

### 6.2 Launch now (four agents, in this order)

| # | Slice | Owner (agent type) | Worktree / branch / lane | Exclusive files | Expected by |
|---|---|---|---|---|---|
| 1 | **4.11a1a** Top-ups core | backend-engineer (workstream F) | new `wt-4.11a1-topups`, `wip/4.11a1-topups` from `92b2fb8`; **lane 1** | `backend/apps/topups/**`, `backend/tests/topups/**`, `tests_committed/test_topup_races.py`, festival `00NN_topup_settings` | CP-3 about 21:30; final run about 22:30 |
| 2 | **4.7b1 CP-0**, then build | architect (plan, about 40 min), then backend-engineer (workstream G2) | new `wt-4.7b1-announcements`, `wip/4.7b1-announcements` from `92b2fb8`; **lane 2** | `backend/apps/announcements/**` and tests; portal `pages/announcements/**`, `api/announcements.ts` | Plan 18:20; CP-3 about 22:00; commit about 23:15 if green |
| 3 | **4.10-P** Predictions portal | frontend-engineer (workstream E) | new `wt-4.10-portal`, `wip/4.10-portal` from `92b2fb8`; **no lane** (Vitest, tsc, build) | `admin-portal/src/pages/predictions/**`, `admin-portal/src/api/predictions.ts` | About 20:30 |
| 4 | **4.6c1 plan review + 4.13b CP-0** | architect (read-only; one agent, sequential) | main tree, docs only | `docs/phase-4/4.6c1-CP0-ADOPTION.md`, `docs/phase-4/4.13b-WARDEN-EXPORT-CP0-PLAN.md` | About 20:00 |

**Independent reviews (security-auditor, read-only; no lane).** These are launched as each item is ready:
- CADO-08: already running;
- CADO-05, 06, 07 and 11: on the 4.13w design (this file) now, then on its code;
- 4.11a1a: at CP-3.

### 6.3 Conditional (launch only if a lane frees by about 19:30)

| Slice | Owner | Lane | Trigger |
|---|---|---|---|
| **4.12b1** (CP-0 then build) | backend-engineer (workstream F2), `wt-4.12b1-settlement`, `apps/redemption/{settlement,reports,exports}.py` and its views and urls | Lane 7, or lane 3 after the `int/4.10` run | The `int/4.10` run finishes green and fewer than three full runs are active |

**Not tonight:** 4.6a2, 4.6b1, 4.6c1, 4.8, 4.9, 4.11b, 4.13b, 4.14 and 4.15b. All are blocked on unfinished slices; 4.8 also needs an ED-C16 answer.

### 6.4 Collision map (shared files merged by the coordinator only)

| File | Written by tonight | Rule |
|---|---|---|
| `backend/apps/access/capabilities.py` | 4.6a1, 4.13a/w, 4.11a1a, 4.7b1, 4.12b1 | Append-only rows; counts recomputed at integration |
| `backend/apps/audit/actions.py` | same | Append-only; the REASON-required set is merged by hand |
| `backend/apps/festival/models.py` and migrations | 4.6a1, 4.13a, 4.11a1a, (4.7b1) | CADO-01 numbering; CHECK regenerated on the leaf |
| `config/urls.py`, settings, beat | 4.11a1a, 4.7b1, 4.13w | One `include()` per app |
| `scripts/srs_trace.py`, `docs/traceability/map.toml`, `docs/REQUIREMENT_TRACEABILITY.md` | all | Matrix re-rendered only on the integration leaf |
| `docs/api/CONVENTIONS.md` | all | CADO-02 letters |
| `admin-portal/src/auth/capabilities.json`, `AppShell`, `shell.test.tsx` | 4.10-P, 4.7b1, 4.13w portal | One nav entry each; pins recomputed at integration |
| `docs/phase-4/PHASE-4-EXECUTION-BOARD.md`, `docs/AI_DECISION_REGISTER.md` | coordinator only | The coordinator copies CADO-xx and ED-C16/C17 into the register |

**Honest forecast.** Before 23:45 the realistic commits are:
- `int/4.10` merged into the line;
- 4.6a1;
- 4.13a, and probably 4.13w;
- 4.10-P;
- 4.11a1a, possible;
- 4.7b1, possible.

4.12b1 happens only if a lane frees early. Every unfinished item is reported with its exact state, and nothing is marked done without its slice record and run evidence.
