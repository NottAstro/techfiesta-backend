# Techfiesta '26 — Admin Portal & Backend Platform
## Software Requirements Specification

| | |
|---|---|
| **Document** | Admin Portal & Backend Platform SRS |
| **Version** | **1.4** |
| **Date** | 5 December 2026 |
| **Status** | **Functionally baselined; payment gateway selection and merchant onboarding pending.** The functional requirements, data model, APIs and acceptance criteria are settled and buildable. The technology stack has been accepted separately (Django 5.2 LTS, Python 3.12/3.13, managed PostgreSQL 17 or 18) and will be written into §1.4 once the gateway is onboarded; payment integration is provider-neutral in the meantime. v1.4 adds password reset, OTP verification on the external signup path, staff credential setup links, and server-side account security states; see Appendix A (A-22a to A-22c, A-58 to A-77) and Appendix B |
| **Owner** | Arindam — Team B (Backend / Admin Portal) lead |
| **Festival** | Techfiesta '26 (formerly *Ambiora*), theme **Paradox** |
| **Host** | NMIMS Shirpur Campus, Shirpur, Maharashtra |
| **Contact** | ambiora2026@gmail.com |

### Supersedes

This document is the **single authoritative source of truth** for the entire backend and admin portal. It consolidates and supersedes:

| Superseded document | Status |
|---|---|
| *Event Coin & Gamification System SRS v1.1* (2026-12-05) | Absorbed. Ledger, predictions, redemption, top-up and reconciliation requirements carried forward, some revised. |
| *SQCE — Side Quest & Dynamic Challenge Engine SRS v1.1* (2026-12-05) | **Substantially revised.** In-browser typing with keystroke anti-cheat is replaced by external-platform scoring with file import. Standalone-service architecture is replaced by a unified backend. See §7. |
| *SideQuest and Typing Quest — Final Requirements* (2026-12-05) | Absorbed as the governing specification for §7 and §8. |
| *Techfiesta '26 Frontend Implementation Plan v1.0* (Jay Naik, 2026-12-04) | Not superseded — it is Team A's own specification. Referenced throughout; conflicts with it are listed in §15.7. |

Where any superseded document disagrees with this one, **this document governs**.

---

## Table of Contents

| § | Section |
|---|---|
| **1** | [System Overview and Architecture](#1-system-overview-and-architecture) |
| **1.8** | [Planning Assumptions — load, venue conditions, offline posture](#18-planning-assumptions) |
| **2** | [Roles and Role-Based Access Control](#2-roles-and-role-based-access-control) |
| **3** | [Shared Payment, Ledger, Audit and Security Rules](#3-shared-payment-ledger-audit-and-security-rules) |
| **4** | [Admin and Event Configuration](#4-admin-and-event-configuration) |
| **5** | [Events and Registration](#5-events-and-registration) |
| **6** | [Teams and Identity Verification](#6-teams-and-identity-verification) |
| **7** | [SideQuest and Typing Quest](#7-sidequest-and-typing-quest) |
| **8** | [Challenges and Rewards](#8-challenges-and-rewards) |
| **9** | [Predictions](#9-predictions) |
| **10** | [Coin Top-ups and Expiry](#10-coin-top-ups-and-expiry) |
| **11** | [Redemption and Vendor Portal](#11-redemption-and-vendor-portal) |
| **12** | [Accommodation](#12-accommodation) |
| **13** | [Sponsors, Speakers, Announcements and FAQ](#13-sponsors-speakers-announcements-and-faq) |
| **14** | [Analytics and Reconciliation](#14-analytics-and-reconciliation) |
| **15** | [API Requirements](#15-api-requirements) |
| **16** | [Data Model](#16-data-model) |
| **17** | [Acceptance Tests](#17-acceptance-tests) |
| **18** | [Deployment and Release Checklist](#18-deployment-and-release-checklist) |
| **A** | [Appendix A — Decisions Log](#appendix-a--decisions-log) |
| **B** | [Appendix B — Builder's Calls](#appendix-b--builders-calls) |
| **C** | [Appendix C — Deferred and Out of Scope](#appendix-c--deferred-and-out-of-scope) |

### Requirement identifiers

Every normative requirement carries an identifier of the form `FR-<module>-<n>` (functional) or `NFR-<area>-<n>` (non-functional). Acceptance tests in §17 reference these identifiers. Module codes: `SYS`, `RBAC`, `PAY`, `LDG`, `AUD`, `CFG`, `REG`, `TEAM`, `SQ`, `CHL`, `PRD`, `TOP`, `RDM`, `ACM`, `CNT`, `ANL`, `API`.

The words **must**, **must not** and **may** are normative. "Admin-configurable" means the value is stored as configuration, editable through the Admin Portal at runtime, and **must not** be hardcoded.

---

# 1. System Overview and Architecture

## 1.1 Purpose

Techfiesta '26 is the inter-NMIMS technical festival hosted at NMIMS Shirpur Campus. This document specifies the **backend platform and administrative portal** that runs it: participant accounts, event configuration and registration, team formation, payments, a promotional coin economy, a side-quest and challenge engine, accommodation intake for visiting students, content management for the public website, and the operational tooling festival staff use during the event itself.

## 1.2 Team split and system boundary

Two teams build Techfiesta '26.

| Team | Responsibility | Repository |
|---|---|---|
| **Team A** (3 people, Jay Naik) | Public-facing website — all UI the participant sees | `github.com/Jay-Naik2526/techfiesta-ui` |
| **Team B** (Arindam, lead) | Everything in this document — backend, admin portal, database, APIs | This specification |

**FR-SYS-1.** The system **must** expose all participant-facing functionality as a JSON API consumed by Team A's frontend. Team B builds no participant-facing UI.

**FR-SYS-2.** The system **must** provide its own administrative user interface (the Admin Portal) for Admin, Coin Manager, SideQuest Manager, Event Coordinator, Volunteer and Vendor roles. This UI is Team B's responsibility and is not part of Team A's scope.

The boundary in one line: **Team B owns the facts, Team A owns their presentation.**

## 1.3 Architectural decision — unified backend

Three architectures were considered.

| Approach | Assessment |
|---|---|
| **A. Unified backend** — one codebase, one database; coin ledger, registration, SideQuest, accommodation and admin tooling all in one application | **Selected.** |
| **B. Separate SideQuest service** — SideQuest as a standalone application integrated over HTTP APIs, as the original SQCE SRS assumed | Rejected. It was designed for independent team ownership, which does not apply: Team B is one to three people with Arindam as the single lead. The cost — two deployments, versioned API contracts, and distributed-transaction handling for every coin movement SideQuest triggers — buys isolation nobody needs. |
| **C. Serverless / function-per-endpoint** | Rejected. The coin ledger requires multi-statement database transactions with row-level locking (§3.3), and payment gateway webhooks require a stable long-lived endpoint. Both are awkward on function platforms. |

**FR-SYS-3.** The system **must** be implemented as a single application with a single primary database. SideQuest, the coin ledger, registration, accommodation and content management share one transactional boundary.

**Consequence.** Because the coin ledger is in-process, every coin movement triggered by SideQuest, registration, prediction settlement or redemption **must** occur inside a single database transaction with its originating business event (§3.3). There is no eventual consistency anywhere in the coin economy.

## 1.4 Technology — DEFERRED

> **This section is deliberately unresolved.** The technology stack is **not** selected, not recommended as a decision, and not to be inferred from anything else in this document. It is the subject of a separate discussion to be held after this functional baseline is accepted.

**FR-SYS-12.** No requirement in this document **must** depend on a particular language, framework, database product, ORM or hosting platform. Every requirement here is stack-agnostic, and the document remains valid whichever stack is chosen.

**FR-SYS-13.** *(Superseded — see Appendix A.)* The technology stack has since been accepted (Django 5.2 LTS, Python 3.12/3.13, managed PostgreSQL 17 or 18, Celery + Redis). The document's status line now reads *"Functionally baselined; payment gateway selection and merchant onboarding pending"*; this section will be rewritten with the accepted stack once the gateway is onboarded.

The table below records **candidate options and the constraints that bear on them**, for use in the later discussion. It is **not** a recommendation, not a shortlist, and nothing in it is selected:

| Layer | Recommendation | Rationale |
|---|---|---|
| Database | PostgreSQL | ACID transactions and `SELECT … FOR UPDATE` row locking for the ledger; unique constraints for idempotency keys; `JSONB` for Admin-defined event configuration (§4) without schema migrations |
| Backend | Node.js with NestJS, or Django with DRF | NestJS: first-class guards/decorators suit the six-role plus grantable-permission model, and shares a language with Team A. Django: ships a usable admin CRUD interface, saving significant §13 work, at the cost of a second language in the project |
| Hosting | A platform providing a stable public HTTPS endpoint | Required for payment gateway webhooks (§3.2) |

**NFR-SYS-1.** Whatever stack is chosen **must** provide: multi-statement ACID transactions with row-level locking; a stable public HTTPS endpoint for webhook delivery; and scheduled/background job execution (for expiry sweeps, daily settlement and leaderboard rollover).

## 1.5 Festival calendar

Festival dates are **not confirmed**. They **must not** be hardcoded anywhere.

**FR-SYS-4.** Admin **must** be able to configure: festival start date, festival end date, the resulting number of days, a display label per day, and a `provisional` flag indicating that published timings are not yet final.

**FR-SYS-5.** The number of festival days is derived from the configured start and end dates and **must** be variable. The system **must not** assume three days.

> **Flag to Team A.** The frontend currently hardcodes three days — `Day 1 / 2 / 3` tabs on `/schedule` and `dates: {1, 2, 3}` in `src/data/fest.js`. If Admin configures four days, day 4 is silently dropped. Team A must drive day tabs from the API response (§15.3).

**FR-SYS-6.** Until a start date is set, the system **must** report dates as unannounced rather than substituting a placeholder date. Features that depend on known dates — countdown, calendar export, day labels — remain inactive and activate automatically when dates are configured.

## 1.6 Participant lifecycle, end to end

```
                        ┌─────────────────────────┐
                        │  Sign up (§6.1)         │
                        │  Both → OTP verify      │
                        │  External → + Admin OK  │
                        └───────────┬─────────────┘
                                    │  account ACTIVE
                                    │  Unique User ID issued
                                    ▼
                        ┌─────────────────────────┐
                        │  Browse events (§5)     │
                        │  Select one or many     │
                        └───────────┬─────────────┘
                                    ▼
          ┌──────────────────────────────────────────────────┐
          │  One submission → RegistrationOrder              │
          │   └─ one Registration per selected event         │
          │  Solo, or team with SAP ID / UUID invitations    │
          └───────────┬──────────────────────────────────────┘
                      ▼
          ┌──────────────────────────────────────────────────┐
          │  Validate ALL events, reserve ALL capacity       │
          │  Any event full or invalid → whole checkout blocked│
          └───────────┬──────────────────────────────────────┘
                      ▼
          ┌───────────────────────────┐     ┌──────────────────────┐
          │  ONE combined payment     │────▶│  Gateway webhook     │
          │  for the whole order      │     │  confirms payment    │
          └───────────────────────────┘     └──────────┬───────────┘
                                                       ▼
                      ┌────────────────────────────────────────────┐
                      │  Each registration CONFIRMED independently  │
                      │  when: order paid                           │
                      │   AND all invited teammates accepted        │
                      │   AND all members' accounts ACTIVE          │
                      └───────────────┬────────────────────────────┘
                                      ▼
                      ┌───────────────────────────────────────┐
                      │  Base Coins credited PER EVENT, only  │
                      │  once that event confirms (§5.5)      │
                      │  One QR per confirmed registration    │
                      └───────────────┬───────────────────────┘
                                      ▼
    ┌─────────────────────────────────────────────────────────────────┐
    │  During the festival                                            │
    │   • QR scanned at event check-in → marked PRESENT (§5.7)        │
    │   • SideQuest attempt at the lab → coins on approval (§7)       │
    │   • Daily challenge assigned → coins on verified completion (§8) │
    │   • Predictions staked and settled (§9)                          │
    │   • Coins topped up with real money (§10)                        │
    │   • Coins redeemed at vendor stalls for goods (§11)              │
    └─────────────────────────────────────────────────────────────────┘
                                      ▼
                      ┌───────────────────────────────┐
                      │  Festival closes               │
                      │  Coins expire at the Admin-set │
                      │  timestamp, if any (§10.4)     │
                      │  Reconciliation reports (§14)  │
                      └───────────────────────────────┘
```

## 1.7 Module map

| Module | Owns | Specified in |
|---|---|---|
| Identity & Accounts | Signup, OTP, external approval, Unique User ID, profiles | §6.1–6.3 |
| Access Control | Roles, permissions, grants, session management | §2 |
| Configuration | Festival calendar, exhibits, events, coin rates, deadlines | §4 |
| Registration | Per-event registrations, capacity, eligibility, confirmation | §5 |
| Teams | Invitations, acceptance, roster lock, coin splitting | §6.4–6.7 |
| Payments | Gateway integration, webhooks, three isolated money flows, combined checkout orders | §3.1.1, §3.2 |
| Coin Ledger | Append-only transaction log, balances, holds, reversals | §3.3 |
| SideQuest | Typing Quest, Mystery Quest, attempts, proctoring, result import | §7 |
| Challenges | Daily pools, assignment, acceptance, verification | §8 |
| Predictions | Markets, stakes, holds, settlement | §9 |
| Top-ups | Coin purchase, caps, expiry | §10 |
| Redemption | Vendor QR flow, holds, inventory | §11 |
| Accommodation | Group applications, payment, warden export | §12 |
| Content | Events feed, festival info, sponsors, speakers, announcements, FAQ | §13 |
| Analytics | Dashboards, funnels, reconciliation reports | §14 |
| Audit | Immutable action log across every module | §3.4 |

---

# 1.8 Planning assumptions

## 1.8.1 Scale — confirmed

**NFR-SYS-2.** The system **must** support:

| Figure | Value | Status |
|---|---|---|
| Total participant accounts | **2,000** | Confirmed |
| Total event registrations | **5,000** | Confirmed |
| Peak concurrent users | **300** | Confirmed |
| Expected registrations | **at least 1,000** | Confirmed |
| Peak request rate on public content endpoints | 100 requests/second | *Assumption, derived from 300 concurrent users* |
| SideQuest attempts per day | 400 | *Assumption* |
| Redemptions across the festival | 3,000 | *Assumption* |
| Ledger entries across the festival | 50,000 | *Assumption, derived from the confirmed figures above* |

**NFR-SYS-2a.** Traffic **must** be expected to spike at each of these points, and each **must** remain responsive under the figures above:

| Spike |
|---|
| **Registration opening** |
| **Payment** — combined checkouts and gateway callbacks |
| **Event check-in** — QR scanning at venue entrances |
| **SideQuest sessions** — lab check-in and attempt start during operating hours |
| **QR redemption** — stall activity |

**NFR-SYS-3.** At this scale, §14's reports **may** be computed synchronously. The asynchronous path NFR-ANL-1 permits **must** be built only if measurement shows a report exceeding an acceptable response time. Building a job queue for reports before that is premature.

**NFR-SYS-4.** Each spike above **must** be isolatable from the others. Public content endpoints **must** be cacheable independently of registration, so that browsing traffic cannot degrade the registration path; and the staff paths (check-in, lab, redemption) **must not** contend with participant browsing.

> **Sizing note.** These figures are small enough that no distributed caching, read replica or sharding is justified. A single database with sensible indexes and HTTP caching on the public endpoints is sufficient. The rows marked *Assumption* are the author's, derived from the confirmed figures; they affect capacity planning only, not behaviour.

## 1.8.2 Venue conditions and offline posture

**Venue internet is available** — confirmed. Check-in (§5.7), lab check-in and attempt start (§7.4–7.5) and redemption (§11.4) all happen on staff devices during the festival, and every one requires a server transaction. §1.3 rules out eventual consistency in the coin economy.

**FR-SYS-9.** The system **must not** implement offline queueing. Every staff action requires connectivity at the moment it is taken. The fallbacks below exist for an individual device or connection failing, not for a venue without connectivity.

**FR-SYS-10.** Every staff action taken on the day **must** have a documented **manual fallback** for use when connectivity or a device fails:

| Action | Fallback |
|---|---|
| Event check-in | Manual check-in with mandatory reason, entered later (FR-REG-32) |
| QR scan (any) | Manual entry of SAP ID or Unique User ID (FR-API-31b) |
| SideQuest attempt start | Paper record of participant, terminal and time, entered by a SideQuest Manager when connectivity returns, flagged as retrospectively entered and requiring review before reward |
| Redemption | **None. Redemption stops.** A stall **must not** hand over goods against an unrecorded promise |

**FR-SYS-11.** A retrospectively entered attempt **must** be marked as such, **must** require review before any reward (§7.8), and **must** be visible as a distinct category in reporting, so that manual entries are never indistinguishable from live ones.

> **Builder's call (B-34), confirmed.** Redemption deliberately has no fallback. Every other action can be reconstructed from a paper note because it records something that happened; a redemption *moves coins*, and an offline handover followed by a later entry would either double-spend or hand over goods the participant could not pay for. **Redemption stops if connectivity fails** — confirmed as the correct failure mode.

---

# 2. Roles and Role-Based Access Control

## 2.1 Role structure

```
Admin
├── Coin Manager
├── SideQuest Manager
├── Event Coordinator
├── Volunteer
├── Vendor
└── Participant

Proctor — a grantable permission, not a role.
          May be held by a SideQuest Manager, an Event Coordinator,
          or an approved Volunteer.
```

**There is no tier above Admin.** The term *Super Admin* appears in earlier drafts and is informal; this document uses **Admin** throughout.

**FR-RBAC-1.** Every account **must** hold exactly one role. Capabilities beyond that role are granted as named permissions (§2.3), never by assigning a second role.

**FR-RBAC-2.** Staff accounts (Admin, Coin Manager, SideQuest Manager, Event Coordinator, Volunteer, Vendor) **must** be created by Admin. There is no self-registration for any staff role.

**FR-RBAC-3.** Every authorisation decision **must** be enforced server-side. Hiding a control in the UI is not access control.

### 2.1.1 The permission catalogue

**FR-RBAC-3a.** Permissions **must** be a **general catalogue**, not a single Proctor flag. The catalogue is:

| Permission | Grantable to | Confers |
|---|---|---|
| `PROCTOR` | SideQuest Manager, Event Coordinator, Volunteer | Lab supervision (§2.3) |
| `SIDEQUEST_MANAGE` | Event Coordinator | SideQuest **configuration** rights — quest activities, tiers, operating window, pools (proposal only) |
| `SIDEQUEST_REVIEW` | Event Coordinator | Attempt **review** rights — approve, reject, disqualify |
| `EVENT_MANAGE` | — (implicit in Event Coordinator, scoped) | Event editing within assigned scope |

**FR-RBAC-3b.** `SIDEQUEST_MANAGE` and `SIDEQUEST_REVIEW` **must** be separately grantable. Granting an Event Coordinator the ability to configure SideQuest **must not** automatically confer the ability to approve attempts, and vice versa.

> **Builder's call (B-21).** §2.2.4 and AT-RBAC-03 referred to "SideQuest Manager permission" and "SideQuest permissions" without defining them, while §2.3 defined only `PROCTOR`. This resolves the inconsistency as a catalogue, because the role-plus-one-flag reading cannot express the distinction §2.2.4 and FR-SQ-42 both rely on. Splitting configure from review also matters operationally: a Coordinator may need to set up the lab without gaining authority over who gets paid.

**FR-RBAC-3c.** Every permission grant **must** support an optional **scope** (event, or lab session) and an optional expiry, as `PermissionGrant` already models (§16.2).

**FR-RBAC-3d.** The permission matrix in §2.4 expresses **role-level** capability. Where a cell is denied for a role, a named permission from the catalogue above **may** still confer it on an individual account. Admin **must** have a grant-management view showing, per account, every permission held, its scope and its expiry.

## 2.2 Role definitions

### 2.2.1 Admin

Full authority over the platform. Admin is the only role that can change rules, as distinct from operating within them.

Admin can:

- Configure the festival calendar, exhibits, events and all event parameters (§4)
- Create, suspend and delete all staff accounts; assign and revoke all permissions
- Approve or reject external participant account requests (§6.2)
- Configure coin rules: Base Coin rewards, conversion rate, expiry policy, top-up caps, challenge acceptance fees, prediction bonuses
- Approve challenge pools before activation (§8.2)
- Review, approve, reject or override any flagged SideQuest attempt, including force-settlement with a mandatory reason (§7.8)
- Authorise reversals and high-value coin corrections (§3.3.6)
- Finalise event winners, triggering winner rewards (§5.9)
- Manage all website content: sponsors, speakers, announcements, FAQ (§13)
- View all analytics, reconciliation reports and the complete audit history (§14)
- Cancel a registration, with a mandatory reason (§5.8)
- Export all operational data

Admin **cannot**:

- Delete or edit any ledger transaction or audit record. Corrections are made only by appending compensating entries (§3.3.5).

### 2.2.2 Coin Manager

Operates the coin economy within rules Admin sets.

Coin Manager can:

- Search participants by Unique User ID
- Manually credit coins
- Manually debit coins, **without ever creating a negative balance**
- Handle top-up exceptions
- View Transaction IDs and full participant coin history
- Manage merchandise, swag, food coupons and inventory (§11.5)
- Monitor vendor settlements and redemption records (§11.6)
- Request or process reversals within configured permission limits (§3.3.6)
- Review payment and redemption problems
- Propose challenges and maintain challenge pools, subject to Admin approval before activation (§8.2)

Coin Manager **cannot**:

- Change coin rules
- Change prediction bonuses without Admin approval
- Change expiry dates
- Finalise event winners
- Delete ledger records
- Edit audit history

**FR-RBAC-4.** Every Coin Manager action **must** be audited with actor identity, target participant, amount, reason and timestamp.

**FR-RBAC-5.** Manual adjustments above an Admin-configurable threshold, and all reversals of settled transactions, **must** require explicit Admin approval before taking effect. Such requests are held in a pending state and **must not** alter any balance until approved.

### 2.2.3 SideQuest Manager

Owns the operational SideQuest system.

SideQuest Manager can:

- Create and maintain challenge pools
- Propose challenge rewards, **acceptance fees** and deadlines, for Admin approval (FR-CHL-7)
- Manage daily challenge assignments
- Configure SideQuest activities, including Typing Quest tiers and Mystery Quest parameters
- Manage result uploads and the import pipeline (§7.5)
- Review Typing Quest submissions
- Approve or flag SideQuest attempts
- Monitor SideQuest progress and reports
- Assign and revoke the **Proctor** permission (§2.3)
- Configure the SideQuest operating window (§7.2)

SideQuest Manager **cannot**:

- Credit or debit coins directly. Approved rewards are issued by the central ledger as a consequence of approval (§3.3.4)
- Change reward values without Admin approval
- Activate a challenge pool without Admin approval
- Delete attempts or audit records

### 2.2.4 Event Coordinator

Owns general event operations.

Event Coordinator can:

- Manage event schedules and venues for events Admin has assigned to them
- Manage teams and rosters for their assigned events
- Run event check-in and scan participant QR codes (§5.7)
- Add, manage and remove Volunteers
- Grant the **Proctor** permission to a Volunteer
- Coordinate physical event logistics
- Submit event results for Admin finalisation (§5.9)
- Review and escalate flagged SideQuest attempts where they also hold SideQuest permissions
- Escalate disputes to Admin

Event Coordinator **cannot**:

- Create or configure events — Admin creates events and assigns which ones a Coordinator may modify
- Manage SideQuest configuration, unless Admin has also granted them SideQuest Manager permission
- Credit, debit or reverse coins
- Change coin rules or bypass the ledger
- Finalise winners

**FR-RBAC-6.** Admin **must** be able to scope an Event Coordinator to a specific set of events. A Coordinator **must not** be able to view or modify events outside their assigned scope.

### 2.2.5 Volunteer

Event-day help, created and managed by an Event Coordinator.

Volunteer can:

- Scan participant QR codes to mark attendance at events they are assigned to (§5.7)
- Hold the **Proctor** permission if granted (§2.3)
- Operate a Vendor stall account if assigned to one (§11.2)

Volunteer **cannot**: do anything else. No coin operations, no configuration, no result approval, no team changes.

### 2.2.6 Vendor

A Vendor account represents a **stall, not a person**. It owns the stall's redemption QR code, and whichever Volunteers are on shift operate it.

Vendor can:

- Display the stall's redemption QR code (§11.3)
- View redemptions made at that stall
- View and decrement the stall's assigned inventory (§11.5)
- View its own settlement report (§11.6)

Vendor **cannot**: credit coins, adjust balances, alter prices, or view any participant's wider coin history or personal data beyond what a redemption requires.

**FR-RBAC-7.** Vendor accounts **must** be created by Admin only. There is no vendor self-signup.

### 2.2.7 Participant

The end user. Participants can manage their own profile, register for events, lead or join teams, view their coin balance and complete history, attempt SideQuests, accept challenges, place predictions, top up coins, redeem at stalls, and apply for accommodation.

A Participant **must not** be able to read or modify any other participant's data, beyond the limited roster visibility their own team membership grants (§6.6).

## 2.3 The Proctor permission

Physical supervision of the SideQuest lab is a **grantable permission**, not a role. Across a multi-day festival the person supervising changes by shift; a permission can be granted and revoked in seconds, where a role would mean creating and deleting accounts all weekend.

**FR-RBAC-8.** The Proctor permission **must** be grantable to an existing SideQuest Manager, Event Coordinator or approved Volunteer account, and revocable at any time.

**FR-RBAC-9.** A Proctor grant **may** carry an expiry, after which it lapses automatically without an explicit revocation.

A Proctor can:

- Scan a participant's event QR code, or look them up by SAP ID or Unique User ID
- Verify registration and eligibility
- Check the participant's remaining daily attempt allowance
- Assign a computer terminal
- Start an attempt
- Observe the participant physically
- Report phone usage, seat changes, terminal sharing, outside assistance or other suspicious behaviour
- Upload or submit result data
- Flag an attempt, with a reason and optional evidence
- Mark an attempt `FLAGGED`, `UNDER_REVIEW` or `DISQUALIFIED`
- Add notes for the reviewing SideQuest Manager or Event Coordinator

A Proctor **cannot**:

- Credit or debit coins
- Change reward values
- Change attempt limits
- Approve payments
- Finalise winners
- Delete attempts or audit logs
- Automatically reverse a reward

**FR-RBAC-10.** Every Proctor action **must** be recorded immutably with proctor identity, terminal ID, session ID, event ID, participant ID, timestamp, action and reason.

**FR-RBAC-11.** Proctor actions **must** be strictly additive. A Proctor adds flags, notes and evidence; a Proctor **must not** be able to remove or alter any existing record, including their own earlier flags.

> **Design rationale.** A Proctor is typically a student volunteer, possibly a friend of the participants they supervise. The authority boundary is drawn so that a Proctor can affect *whether an attempt counts* but never *where coins go*, and so that nothing incriminating can be made to disappear by the person who recorded it.

**FR-RBAC-12.** A clean automated or external-software result **must not** override a valid physical Proctor flag. Where the two disagree, the attempt goes to human review.

## 2.4 Permission matrix

`Y` = permitted · `A` = permitted but requires Admin approval to take effect · `S` = permitted within assigned scope only · `—` = denied

| Capability | Admin | Coin Mgr | SQ Mgr | Event Coord | Volunteer | Vendor | Participant | *Proctor perm.* |
|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| **Configuration** | | | | | | | | |
| Configure festival calendar | Y | — | — | — | — | — | — | — |
| Create / delete events | Y | — | — | — | — | — | — | — |
| Edit event parameters | Y | — | — | S | — | — | — | — |
| Set Base Coin reward | Y | — | — | — | — | — | — | — |
| Set conversion rate / expiry / caps | Y | — | — | — | — | — | — | — |
| Configure SideQuest activities | Y | — | Y | — | — | — | — | — |
| Propose a SideQuest activity for approval | Y | Y | Y | — | — | — | — | — |
| Configure attempt limits | Y | — | A | — | — | — | — | — |
| Configure operating window | Y | — | Y | — | — | — | — | — |
| **Accounts & access** | | | | | | | | |
| Create staff accounts | Y | — | — | — | — | — | — | — |
| Approve external participants | Y | — | — | — | — | — | — | — |
| Add / remove Volunteers | Y | — | — | Y | — | — | — | — |
| Grant / revoke Proctor permission | Y | — | Y | Y | — | — | — | — |
| **Registration & events** | | | | | | | | |
| Register for an event | — | — | — | — | — | — | Y | — |
| View registrations | Y | Y | S | S | — | — | own | — |
| Scan QR for check-in | Y | — | — | S | S | — | — | — |
| Cancel a registration | Y | — | — | — | — | — | — | — |
| Submit event results | Y | — | — | S | — | — | — | — |
| Finalise winners | Y | — | — | — | — | — | — | — |
| **Coins** | | | | | | | | |
| Manual credit | Y | Y | — | — | — | — | — | — |
| Manual debit | Y | Y | — | — | — | — | — | — |
| Large adjustment above threshold | Y | A | — | — | — | — | — | — |
| Reverse a settled transaction | Y | A | — | — | — | — | — | — |
| View any participant's coin history | Y | Y | — | — | — | — | own | — |
| Change coin rules | Y | — | — | — | — | — | — | — |
| **SideQuest** | | | | | | | | |
| Start an attempt | Y | — | Y | — | — | — | — | Y |
| Assign a terminal | Y | — | Y | — | — | — | — | Y |
| Upload results | Y | — | Y | S | — | — | — | Y |
| Flag an attempt | Y | — | Y | Y | — | — | — | Y |
| Approve an attempt | Y | — | Y | S | — | — | — | — |
| Force-settle an unresolved flag | Y | — | — | — | — | — | — | — |
| Create challenge pool | Y | Y | Y | — | — | — | — | — |
| Propose acceptance fee | Y | Y | Y | — | — | — | — | — |
| **Approve pool and its fees** | Y | — | — | — | — | — | — | — |
| Activate challenge pool | Y | — | A | — | — | — | — | — |
| Propose Mystery Quest config | Y | Y | Y | — | — | — | — | — |
| **Approve Mystery Quest config** | Y | — | — | — | — | — | — | — |
| **Redemption** | | | | | | | | |
| Display stall QR | — | — | — | — | — | Y | — | — |
| Scan to redeem | — | — | — | — | — | — | Y | — |
| Manage inventory | Y | Y | — | — | — | S | — | — |
| **Content** | | | | | | | | |
| Manage sponsors / speakers | Y | — | — | — | — | — | — | — |
| Publish announcements | Y | — | — | — | — | — | — | — |
| Manage FAQ | Y | — | — | — | — | — | — | — |
| **Audit & analytics** | | | | | | | | |
| View full audit log | Y | — | — | — | — | — | — | — |
| View own action history | Y | Y | Y | Y | Y | Y | Y | Y |
| View analytics dashboard | Y | S | S | S | — | S | — | — |
| Delete / edit audit records | — | — | — | — | — | — | — | — |
| Delete / edit ledger records | — | — | — | — | — | — | — | — |

**FR-RBAC-13.** The bottom two rows are absolute. **No role, including Admin, may delete or edit any ledger transaction or audit record.** This is enforced at the database level (§3.4.3), not merely in application code.

## 2.5 Authentication and sessions

**FR-RBAC-14.** Staff and participants authenticate with credentials issued to their account. Participants may sign in with **college email, SAP ID or Unique User ID**, plus password.

### 2.5.1 Staff credentials

Staff accounts are created by Admin (FR-RBAC-2). Because any credential Admin hands over travels through a chat channel and persists in its history, the mechanism matters more than it appears to.

#### Preferred: a setup link, with no password transmitted

**FR-RBAC-14a.** Admin **must** be able to create a staff account **without setting or seeing a password**. The system **must** email the staff member a **short-lived, single-use password-setup link**, and the staff member sets their own password through it.

**FR-RBAC-14b.** The setup link **must** be single-use, **must** expire within an Admin-configurable window (recommended 24 hours), **must** be stored hashed, and **must** be consumed in the same transaction that writes the password hash.

**FR-RBAC-14c.** Admin **must** be able to reissue a setup link, which **must** invalidate any previous one for that account.

**FR-RBAC-14d.** Until the link is used, the account **must** hold the security state `PENDING_PASSWORD_SETUP` (§2.5.2) and **must** be unable to authenticate.

> **Why this is preferred.** No password exists to be shared, so none can sit in a chat history, be forwarded, or be reused. Admin never knows any staff member's password at any point. This is the same mechanism as password reset (§6.2.3) with a different trigger, so it is close to free to build.

#### Fallback: a generated temporary password

Where a setup link cannot be used — an address that does not receive mail, or an account created at a desk during the festival — Admin **may** issue a temporary password, subject to all of the following.

**FR-RBAC-14e.** A temporary password **must** be **generated by the system using a cryptographically secure random source**. Admin **must not** be able to choose or type it.

**FR-RBAC-14f.** Every temporary password **must** be unique to that issuance. The system **must not** reuse a temporary password across accounts, across reissues for the same account, or derive it from any account attribute — not the name, not the Unique User ID, not a shared pattern.

**FR-RBAC-14g.** A temporary password **must** carry an expiry. An unused temporary password **must** stop working after an Admin-configurable window, and the account **must** then require a fresh issuance.

**FR-RBAC-14h.** The temporary password **must** be displayed to Admin **once, at the moment of creation**, and **must not** be retrievable afterwards. It **must not** appear in any log, audit record, API response, email to Admin, or Admin Portal screen after that single display.

**FR-RBAC-14i.** An account issued a temporary password **must** hold the security state `MUST_CHANGE_PASSWORD` (§2.5.2) until the staff member has changed it.

#### Common to both

**FR-RBAC-14j.** A staff member **must** be required to set or change their password **before any other action is possible** (§2.5.2).

**FR-RBAC-14k.** Staff **must** be able to use the participant password-reset flow (§6.2.3), since every staff account has an email address.

**FR-RBAC-14l.** Admin **must** be able to **force a password reset** on any staff account — for a suspected compromise, a shared credential, or a departing volunteer. Doing so **must** set the security state `FORCE_PASSWORD_RESET` and **must** invalidate that account's sessions immediately, server-side.

**FR-RBAC-14m.** Account creation, setup-link issue and consumption, temporary-password issue, the forced change, every later password change, and every Admin-forced reset **must** be audited with actor, target account, mechanism and timestamp. The credential itself **must never** appear in the audit record.

### 2.5.2 Account security states, enforced server-side

Password setup, forced change and forced reset are **account-level security states**, not frontend navigation steps. An account in a restricted state is restricted at the API, whatever the client does.

**FR-RBAC-14n.** Every account **must** carry a security state:

| Security state | Meaning | What the account may do |
|---|---|---|
| `NONE` | Normal | Everything its role and permissions allow |
| `PENDING_PASSWORD_SETUP` | A setup link was issued and not yet used | **Cannot authenticate at all** |
| `MUST_CHANGE_PASSWORD` | Holding a temporary or Admin-issued password | **Only** the unblocking endpoints below |
| `FORCE_PASSWORD_RESET` | Admin forced a reset | **Only** the unblocking endpoints below |

**FR-RBAC-14o.** Enforcement **must** be **deny-by-default and applied in one place** — a single middleware or globally-applied permission class that every authenticated endpoint passes through. A request from an account in a restricted state **must** be refused with `PASSWORD_CHANGE_REQUIRED` on **every** protected endpoint, including:

- every participant endpoint (§15.4)
- every staff, admin and vendor endpoint (§15.4a)
- every read-only endpoint that returns account-scoped data

**FR-RBAC-14p.** Only this narrow allowlist **must** remain reachable in a restricted state:

| Reachable while restricted |
|---|
| `GET /api/auth/me` — so the client can discover the state and route accordingly |
| `POST /api/auth/password/change` — the action that clears the state |
| `POST /api/auth/password/reset/*` — the alternative route to clearing it |
| `POST /api/auth/logout` |

**FR-RBAC-14q.** Enforcement **must not** depend on each endpoint opting in. A newly added endpoint **must** be protected automatically by virtue of being authenticated; it **must not** become reachable because a developer forgot a decorator.

> **Why deny-by-default, specifically.** The opposite design — annotate each endpoint that should be blocked — fails silently and invisibly. Someone adds an endpoint in week eight, omits the annotation, and an account that has never set a password can reach it. Nothing errors, no test fails unless one was written for that specific endpoint, and the gap is found by whoever finds it first. Deny-by-default makes the failure mode "a new endpoint is unexpectedly blocked", which surfaces in development within minutes.

**FR-RBAC-14r.** Redirecting the frontend to a password-change screen **must not** be treated as enforcement. The state **must** be enforced by the server whether the client honours the redirect, ignores it, calls the API directly, or replays a stored request.

**FR-RBAC-14s.** Clearing a security state **must** happen only as a consequence of the password actually changing, in the same transaction as the new password hash. It **must not** be independently settable by any endpoint.

**FR-RBAC-14t.** On a security state being set or cleared, the account's existing sessions **must** be invalidated server-side (NFR-SEC-2), so a session established before the state changed cannot outlive it.

**NFR-SEC-1.** Passwords **must** be stored using a purpose-built password hashing function with a per-user salt and a deliberate work factor (bcrypt, scrypt or Argon2). Plain hashing with SHA-256 is **not** acceptable.

> **Note on Team A's implementation.** `src/lib/auth.js` currently stores accounts in `localStorage` with salted SHA-256 hashes, and documents itself as a stand-in for the real backend. Its function signatures (`{ ok, error, field }`) are designed so that swapping in real API calls touches one file. Team B's authentication API should preserve that response shape to keep Team A's integration cheap (§15.2).

**NFR-SEC-2.** Sessions **must** carry the account's role and active permissions, **must** expire after an Admin-configurable period of inactivity, and **must** be invalidated **server-side** on password change, password reset, role change, permission revocation, security-state change (§2.5.2), account suspension and logout.

**NFR-SEC-2a.** Session invalidation **must** be destructive on the server — the session record is deleted or marked unusable, so a subsequent request bearing that session identifier is rejected. **Clearing a cookie, redirecting the client, or discarding client-side state is not invalidation.** A session invalidated server-side **must** be rejected even when its cookie is replayed verbatim from a saved request.

**NFR-SEC-3.** Staff sessions used on shared festival devices **must** support explicit sign-out and **must** have a shorter default inactivity timeout than participant sessions.

**FR-RBAC-15.** Failed authentication attempts **must** be rate-limited per account and per source address, and **must** be audited.

**FR-RBAC-16.** A role change, permission grant or permission revocation **must** take effect on the target account's next request. It **must not** require the target to sign out and back in.
---

# 3. Shared Payment, Ledger, Audit and Security Rules

This section defines rules that every other module depends on. Where a later section describes a coin movement or a payment, the mechanics are governed here.

## 3.1 The two currencies, and the wall between them

The platform handles **real money** (Indian Rupees, through a payment gateway) and **promotional coins** (an internal unit with no cash value). They are deliberately separate systems.

**FR-PAY-1.** Coins **must not** be usable to pay any event registration fee, accommodation charge, or any other real-money obligation. The coin balance is not a payment method.

**FR-PAY-2.** Real money flows **must** be accounted for in three isolated categories, each with its own payment records, gateway transaction identifiers, reconciliation report and policy:

| Flow | Direction | Purpose | Refundable |
|---|---|---|---|
| **Event registration** | Participant → Festival | Registration fees for paid events | No (§5.8) |
| **Coin top-up** | Participant → Festival | Purchase of promotional coins | **No** (§10.3) |
| **Accommodation** | Participant → Festival | Hostel charges for visiting students | No (§12.6) |

**FR-PAY-3.** A single payment **must** belong to exactly one flow. The system **must not** permit a payment to be applied across flows, nor a balance in one flow to offset another.

### 3.1.1 Combined checkout — one payment, many registrations

**FR-PAY-3a.** A participant selecting several paid events in one submission **must** pay **once, through a single combined checkout**. Separate per-event checkouts **must not** be used.

```
Hackathon     ₹300
Quiz          ₹100
Drone Race    ₹200
─────────────────────
Total         ₹600   ← one gateway payment
```

**FR-PAY-3b.** The system **must** model this as a **`RegistrationOrder`** holding one payment and one line item per selected event. (`CheckoutOrder` is an acceptable alternative name; this document uses `RegistrationOrder` throughout and §16 defines only that one.)

```
RegistrationOrder                  one payment, one gateway order
├── OrderLineItem → Registration 1   event fee, team or solo
├── OrderLineItem → Registration 2
└── OrderLineItem → Registration 3
```

**FR-PAY-3c.** The order **must** record: order ID, participant (payer) ID, line items, total amount, gateway order ID, gateway payment ID, payment state and full state history.

**FR-PAY-3d.** Each **line item** **must** record: event ID, the child registration ID, the event fee at the time of checkout, and whether participation is solo or team (with the team reference where applicable).

**FR-PAY-3e.** **One payment belongs to one order.** The order is the payment's `target` (FR-PAY-9); the child registrations are reached through its line items, never by a payment pointing at several registrations directly.

**FR-PAY-3f.** A free event **may** appear as a line item with a zero fee. An order whose total is zero **must** skip the gateway entirely and proceed as if payment had succeeded.

> **Note on independence.** The combined payment does **not** merge the registrations. Each child registration retains its own confirmation state, team, QR code, Base Coin credit, cancellation state and capacity accounting (FR-REG-4). The order unifies *payment* only.

> **Rationale for the wall.** Keeping registration fees out of the coin economy means the coin float is never a claim on registration revenue, reconciliation for each flow is independent, and a bug in the coin ledger cannot corrupt the record of who paid to enter an event.

## 3.2 Payment gateway integration

**FR-PAY-4.** All real-money collection **must** go through a configured payment gateway (Razorpay, UPI or equivalent). The system **must not** handle, store or transmit card numbers, UPI PINs, CVVs or bank credentials at any point.

**FR-PAY-5.** **Only a verified server-side gateway callback (webhook) may confirm a payment.** A client-side success page, a redirect parameter, or any assertion originating from the participant's browser **must never** be treated as proof of payment.

**FR-PAY-6.** Every incoming webhook **must** have its signature verified against the gateway's shared secret before any part of its payload is trusted. An unverified webhook **must** be rejected and logged as a security event.

**FR-PAY-7.** Webhook processing **must** be idempotent. Gateways retry. Receiving the same webhook two or more times **must** produce exactly the same end state as receiving it once, and **must not** issue duplicate coins, duplicate confirmations or duplicate registrations.

**FR-PAY-8.** Payment states **must** be:

```
INITIATED → PENDING → ┬→ SUCCESS
                      ├→ FAILED
                      ├→ CANCELLED
                      └→ EXPIRED
```

Only `SUCCESS`, established by a verified webhook, satisfies a payment requirement anywhere in this system.

**FR-PAY-9.** Each payment record **must** store: internal payment ID, flow category, participant (payer) ID, **target entity — a registration *order* for the `REGISTRATION` flow (never an individual registration, FR-PAY-3e), a top-up record for `TOPUP`, an accommodation application for `ACCOMMODATION`** — amount in paise, currency, gateway order ID, gateway payment ID, gateway signature, state, state history with timestamps, and the raw verified webhook payload.

**FR-PAY-10.** The system **must** reconcile against the gateway rather than trusting its own record alone. An Admin-triggerable reconciliation **must** list: payments the system believes succeeded that the gateway does not confirm; payments the gateway confirms that the system did not process (missed webhooks); and amount mismatches. See §14.5.

**FR-PAY-11.** A payment that remains `PENDING` beyond an Admin-configurable timeout **must** be moved to `EXPIRED` by a scheduled job, and any entity awaiting it **must** remain unconfirmed.

**NFR-SEC-4.** Gateway secrets, webhook signing keys and database credentials **must** be supplied as environment configuration. They **must not** appear in source control, in logs, or in any API response.

## 3.3 The coin ledger

### 3.3.1 Canonical model

**FR-LDG-1.** The coin ledger **must** be an **append-only transaction log**. It is the single canonical record of every coin movement in the system.

**FR-LDG-2.** A participant's coin balance **must** be derived from their ledger entries, never stored as an independently mutable number. A cached or materialised balance **may** exist for performance, but the ledger **must** remain authoritative and the cache **must** be reconstructible from it at any time.

**FR-LDG-3.** Every ledger entry **must** carry:

| Field | Purpose |
|---|---|
| Transaction ID | Unique, human-referenceable identifier |
| Participant ID | Whose balance moves |
| Transaction type | From the enumeration in §3.3.2 |
| Amount | Positive integer; direction is implied by type |
| Balance after | The participant's balance immediately after this entry |
| Idempotency key | Unique; prevents duplicate application (§3.3.3) |
| Correlation ID | Links every entry arising from one business event |
| Source reference | The registration, attempt, challenge, prediction, redemption, payment or adjustment that caused it |
| Actor ID and type | Who or what caused it — participant, staff member, or system |
| Reason | Mandatory for manual and reversal entries |
| Created at | Immutable server timestamp |
| Linked transaction ID | For reversals and hold settlements, the entry this one resolves |

**FR-LDG-4.** Coins **must** be whole numbers. The ledger **must not** store fractional coin amounts.

### 3.3.2 Transaction types

| Type | Direction | Issued when |
|---|---|---|
| `REGISTRATION_REWARD` | Credit | A registration reaches `CONFIRMED` (§5.5) |
| `REFERRAL_REWARD` | Credit | A referral condition is met |
| `QUEST_REWARD` | Credit | A SideQuest attempt is approved (§7.9) |
| `CHALLENGE_REWARD` | Credit | A challenge is verified complete (§8.6) |
| `CHALLENGE_ACCEPT_FEE` | Debit | A challenge is accepted and the configured fee is non-zero (§8.4) |
| `WINNER_REWARD` | Credit | Admin finalises event winners (§5.9) |
| `LEADERBOARD_REWARD` | Credit | A daily SideQuest leaderboard is settled and a rewarded rank pays (§7.11) |
| `PREDICTION_HOLD` | Debit (held) | A prediction stake is placed (§9.4) |
| `PREDICTION_LOSS` | Settles hold | A prediction resolves against the participant (§9.5) |
| `PREDICTION_RETURN` | Credit | A stake is returned — correct prediction or voided market (§9.5) |
| `PREDICTION_BONUS` | Credit | Winnings above the returned stake (§9.5) |
| `REDEMPTION_HOLD` | Debit (held) | A redemption begins at a stall (§11.4) |
| `REDEMPTION_DEBIT` | Settles hold | A redemption completes (§11.4) |
| `TOPUP_PENDING` | None | A top-up is initiated; no balance effect (§10.2) |
| `TOPUP_CREDIT` | Credit | A top-up payment is webhook-confirmed (§10.2) |
| `TOPUP_REVERSAL` | Debit | A confirmed top-up is reversed for a gateway-side reason (§10.3) |
| `MANUAL_CREDIT` | Credit | Coin Manager or Admin credits manually (§3.3.4) |
| `MANUAL_DEBIT` | Debit | Coin Manager or Admin debits manually (§3.3.4) |
| `EXPIRY` | Debit | Scheduled expiry sweep removes coins (§10.4) |
| `REVERSAL` | Either | A prior transaction is compensated (§3.3.5) |
| `ADJUSTMENT` | Either | A reconciliation correction, with mandatory reason |
| `VENDOR_SETTLEMENT` | Internal | Records stall-level redemption totals for reconciliation (§11.6) |

### 3.3.3 Idempotency

**FR-LDG-5.** Every ledger write **must** carry an idempotency key, unique across the ledger and enforced by a **database-level unique constraint** — not by an application-level check.

**FR-LDG-6.** An attempt to write an entry whose idempotency key already exists **must** succeed silently, returning the existing transaction, and **must not** create a second entry or move the balance again.

**FR-LDG-7.** Idempotency keys **must** be derived deterministically from the business event, so that a retry of the same event generates the same key. Recommended construction: `<type>:<source-entity-type>:<source-entity-id>:<participant-id>` — for example `QUEST_REWARD:attempt:8821:u_4f2a`.

> **Why this matters.** Every duplicate-reward failure mode in this system — a webhook retried, a result file uploaded twice, a proctor double-tapping Approve, a network timeout retried by the client — is caught by this one constraint. It is the system's primary defence against paying twice.

### 3.3.4 Atomicity and locking

**FR-LDG-8.** A coin movement and the business event that causes it **must** be committed in a **single database transaction**. If the ledger write fails, the business event **must** roll back, and vice versa. There **must** be no path by which an attempt is marked `REWARDED` without a corresponding ledger entry, or a ledger entry exists for an attempt that is not approved.

**FR-LDG-9.** Any operation that reads a balance and then writes based on it **must** acquire a row-level lock on the participant's balance for the duration of the transaction. Two concurrent redemptions, or a redemption concurrent with a prediction stake, **must not** both succeed against the same coins.

**FR-LDG-10.** A debit **must not** reduce a participant's balance below zero. If the available balance is insufficient, the transaction **must** be rejected in full. Partial debits are not permitted.

**FR-LDG-11.** "Available balance" **must** be computed as confirmed balance **minus all active holds**. Coins under hold are not spendable elsewhere.

### 3.3.5 Immutability and corrections

**FR-LDG-12.** A ledger entry, once written, **must never** be updated or deleted. This **must** be enforced at the database level by revoking `UPDATE` and `DELETE` on the ledger table from the application's database role, with append-only access.

**FR-LDG-13.** A mistake is corrected by **appending a compensating entry** of type `REVERSAL` or `ADJUSTMENT`, carrying a mandatory reason and a `linked_transaction_id` pointing at the entry being corrected.

**FR-LDG-14.** The original entry **must** remain visible in the participant's history, alongside its reversal. History is never rewritten to look clean.

### 3.3.6 Manual adjustments and reversals

**FR-LDG-15.** Manual credits and debits **must** require: a target participant resolved by Unique User ID, an amount, a mandatory free-text reason, and the acting staff member's identity. All four are recorded in the ledger entry.

**FR-LDG-16.** A manual adjustment whose absolute amount exceeds an Admin-configurable threshold **must** enter a `PENDING_APPROVAL` state, **must not** affect any balance while pending, and **must** require Admin approval to be written to the ledger. Admin rejection records the refusal and its reason.

**FR-LDG-17.** Reversal of an already-settled transaction **must** require Admin authorisation regardless of amount.

**FR-LDG-18.** A reversal **must** be possible even where the coins concerned have already been spent. In that case the reversal may drive the participant's balance toward zero but **must not** take it negative (FR-LDG-10); where the full amount cannot be recovered, the shortfall **must** be recorded on the reversal entry and surfaced in reconciliation (§14.5).

### 3.3.7 The hold pattern

Predictions (§9) and redemptions (§11) both stake coins against an outcome that is not yet known. Both use holds.

```
   Participant initiates
           │
           ▼
   ┌───────────────────┐   coins leave available balance
   │  …_HOLD written   │   but are not yet spent
   └─────────┬─────────┘
             │
      ┌──────┴───────┐
      ▼              ▼
┌───────────┐  ┌──────────────────────┐
│ Completed │  │ Cancelled / expired  │
│ …_DEBIT   │  │ …_RETURN             │
│ or _LOSS  │  │ coins become         │
│ hold      │  │ available again      │
│ settles   │  │                      │
└───────────┘  └──────────────────────┘
```

**FR-LDG-19.** Hold expiry **must** be configurable **per hold type**, not as one global value, because the two types have very different lifetimes:

| Hold type | Expiry behaviour |
|---|---|
| `REDEMPTION` | Short, Admin-configurable in minutes. A hold not confirmed before expiry **must** be released automatically by a scheduled job, returning coins to available balance and stock to inventory, with the release recorded in the ledger |
| `PREDICTION` | **No automatic expiry.** A prediction hold survives until its market settles or is voided (§9.5). It **must not** be released by a timer, because releasing a stake before settlement would silently cancel the participant's bet |

**FR-LDG-19a.** Where a prediction market is never settled, Admin **must** resolve it by **voiding** it (FR-PRD-7), which returns every stake in full. A market left unsettled **must** appear in the active-holds report (§14.4) and in the close-out report (FR-ANL-20) until resolved, so it cannot be forgotten.

> **Builder's call (B-29).** §4.5 listed one global hold-expiry setting, which would have returned prediction stakes before their markets resolved. Per-type expiry with no timer on prediction holds is the only reading consistent with §9.

**FR-LDG-20.** Every hold **must** reach a terminal state. The system **must** provide Admin with a report of all active holds and their ages (§14.4).

## 3.4 Audit

### 3.4.1 What is audited

**FR-AUD-1.** The system **must** retain an immutable audit record for every one of the following:

| Category | Audited events |
|---|---|
| Identity | Signup, OTP issue and verification (with purpose), external approval request, approval, rejection, login, failed login, logout, **password reset request, reset OTP issue, reset verification attempt**, password change, **setup-link issue and consumption, temporary-password issue, security-state set and cleared, Admin-forced reset**, profile change. **Credentials themselves are never recorded** |
| Access | Role assignment, permission grant, permission revocation, permission expiry |
| Configuration | Any change to festival calendar, exhibit, event, coin rule, rate, cap, deadline, threshold or operating window — with before and after values |
| Registration | Creation, team invitation, acceptance, rejection, roster change, lock, confirmation, cancellation |
| Payment | Initiation, webhook receipt, signature verification result, state change, reconciliation action |
| Coins | Every ledger entry, every approval request, every approval or rejection |
| SideQuest | Check-in, QR scan, SAP ID or UUID lookup, attempt-limit check, terminal assignment, attempt start, attempt completion, result upload, validation outcome, reviewer decision, proctor flag, evidence upload, force-settlement |
| Challenges | Pool creation, pool approval, pool activation, assignment, acceptance, rejection, expiry, verification, completion |
| Predictions | Market creation, stake, settlement, void |
| Redemption | QR scan, hold, completion, cancellation, inventory decrement |
| Accommodation | Application, payment, approval, export generation |
| Content | Announcement publication, sponsor change, speaker change, FAQ change |

### 3.4.2 Audit record schema

**FR-AUD-2.** Every audit record **must** carry:

| Field | Notes |
|---|---|
| Audit ID | Unique |
| Actor ID | Account that acted, or `SYSTEM` for scheduled jobs |
| Actor type | Role at the time of acting, plus any permission exercised |
| Participant ID | Subject of the action, where applicable |
| Event ID | Where applicable |
| Attempt / challenge / registration / payment ID | Where applicable |
| Terminal ID | Where applicable |
| Action | Enumerated action code |
| Reason | Mandatory where the action requires one |
| Previous status | Where the action changed a status |
| New status | Where the action changed a status |
| Correlation ID | Groups all records arising from one business event |
| Timestamp | Immutable server time |
| Source address | Where the action came over the network |

### 3.4.3 Immutability

**FR-AUD-3.** Audit records **must never** be updated or deleted by any role, Admin included. As with the ledger (FR-LDG-12), this **must** be enforced by database privileges, not application logic alone.

**FR-AUD-4.** Admin **must** be able to view, filter and export the full audit history: by actor, by participant, by action type, by module, by correlation ID and by date range.

**FR-AUD-5.** Every staff role **must** be able to view their own action history, so that staff can account for their own work.

**FR-AUD-6.** The audit log **must** support "watching the watchers" review: Admin **must** be able to see per-actor action counts and flag rates, so that an outlier — one Proctor flagging a far higher proportion of attempts than their peers — is visible (§14.3).

## 3.5 Security and fraud controls

**NFR-SEC-5.** All traffic **must** be served over HTTPS. The system **must** reject plaintext HTTP.

**NFR-SEC-6.** All input **must** be validated server-side against an explicit schema. Client-side validation is a convenience and **must never** be the only check. Every business rule the frontend enforces **must** be re-enforced on the server (§15.6).

**NFR-SEC-7.** The system **must** be protected against SQL injection (parameterised queries only), cross-site scripting (output encoding on all admin-rendered views), and cross-site request forgery on all state-changing requests.

**NFR-SEC-8.** Rate limits **must** apply to: authentication, OTP requests and verification, QR scanning, redemption initiation, top-up initiation, result upload, and all public content endpoints.

**NFR-SEC-9.** OTP codes **must** be single-use, **must** expire within an Admin-configurable window (recommended 10 minutes), and **must** be invalidated on successful verification. OTP request frequency per account **must** be limited, and repeated failed verification **must** lock further attempts for a cooling-off period.

**FR-SEC-1.** Uploaded files (result files, evidence, ID documents, sponsor logos) **must** be validated for type and size, **must** be stored outside the web root, and **must not** be served back in a way that permits execution. Filenames **must** be generated by the system, never taken from the upload.

**FR-SEC-2.** The system **must** detect and surface the following fraud indicators for Admin review:

- A result submitted from a terminal other than the one assigned (FR-SQ-21, FR-SQ-36)
- Repeated redemption attempts against an insufficient balance
- A single account's redemptions concentrated at one stall beyond a configurable threshold
- Top-up velocity above a configurable threshold
- Attempt-limit circumvention patterns — the same participant appearing under different lookup keys
- A Proctor whose approval or flag rate deviates markedly from peers

**FR-SEC-3.** Suspicious-pattern detection **must** raise a flag for human review. It **must not** automatically block a participant, reverse coins or cancel a registration without a human decision.

**NFR-PRIV-1.** Personal data collected (name, email, mobile, SAP ID, college, year, gender for accommodation, uploaded ID documents) **must** be visible only to roles whose function requires it, as scoped by §2.4. A Vendor **must not** see a participant's personal data beyond what completing a redemption requires.

**NFR-PRIV-2.** The signup and accommodation forms **must** state what data is collected and why, and **must** require explicit consent before submission.

**NFR-PRIV-3.** Participant personal data **must** be retained only as long as the festival and its reconciliation require. Admin **must** be able to export and then purge participant personal data after an Admin-configurable retention period, leaving ledger and audit records intact in pseudonymised form (Unique User ID retained, personal fields cleared).

---

# 4. Admin and Event Configuration

## 4.1 Nothing is hardcoded

**FR-CFG-1.** The system **must not** hardcode events, exhibits, fees, team sizes, capacities, coin rewards, schedules, venues, eligibility rules, deadlines or the festival calendar. All are created and configured by Admin through the Admin Portal at runtime.

> **Context.** The events presently visible on Team A's site (`src/data/events.js` — Treasure Hunt, Pitch Your Own App, CineTech, Deep Fake Hisence, Tower of Stability, Code Vyuh 26, Tech Arena, Code Relay, Drone-O-Mania, Robotics, Aspire Quest) are **last year's list, used as demonstration placeholders**. The final event list is not decided. When Admin creates the real events, they appear on the public site for registration through the content API (§15.3). There is no separate "demo build" — the demo is simply the placeholder data that the configured events replace.

## 4.2 The event hierarchy

```
Parent Exhibit / Category
└── Registerable Event or Game
```

**FR-CFG-2.** The system **must** support a two-level event structure. A **Parent Exhibit** groups related activities for presentation. A **Registerable Event** is any independently registerable activity and is the unit against which registration, capacity, payment, teams, attendance, coins, results and leaderboards all attach.

**FR-CFG-3.** A Parent Exhibit **may** contain one or many Registerable Events. A Registerable Event **may** exist without a parent.

**FR-CFG-4.** Admin **must** decide, per exhibit, whether its sub-activities are separate Registerable Events or a single combined one.

> **Worked example.** Tech Arena in the placeholder data contains five tournaments — Valorant (teams of 5, cap 15 teams), BGMI (squads of 4, cap 20), F1 (solo), FIFA Singles (1v1, cap 32 players), FIFA Doubles (teams of 2, cap 20). Admin may configure this either as one Parent Exhibit "Tech Arena" with five Registerable Events, each with its own cap and team size — or as a single Registerable Event where the game is a participant choice. The hierarchy supports both; Admin decides.
>
> This also resolves the "11 exhibits or 15 events?" ambiguity in Team A's handoff. Neither number is fixed. **A Registerable Event is the unit of registration and capacity**, and how many exist is whatever Admin configures.

## 4.3 Configurable event parameters

**FR-CFG-5.** For every Registerable Event, Admin **must** be able to configure:

| Parameter | Type | Notes |
|---|---|---|
| Parent exhibit | reference, optional | Grouping for display |
| Title | text | |
| Slug | text, unique | Used in public URLs; must remain stable once published |
| Category | enumeration | Admin-maintained list (e.g. Competition, Hackathon, Gaming, Workshop) |
| Organising club | text | |
| Description | rich text | |
| Participation mode | `SOLO` \| `TEAM` | |
| Minimum team size | integer | `TEAM` mode only |
| Maximum team size | integer | `TEAM` mode only |
| Fee type | `FREE` \| `PAID` | |
| Fee amount | integer, paise | `PAID` only |
| Capacity limit | integer, nullable | Counted in registrations for solo events, teams for team events (§5.4); null = uncapped |
| Base Coin reward | integer | Credited on confirmation (§5.5) |
| Winner coin reward | integer | Credited on finalisation (§5.9) |
| Schedule slots | list | Each: day number, start time, end time (nullable = open-ended), optional note |
| Venue | text | Per slot |
| Eligibility rules | structured | See §4.4 |
| Registration opens at | timestamp | |
| Registration closes at | timestamp | |
| Roster lock at | timestamp | §6.7; may differ from registration close |
| Registration state | enumeration | §4.6 |
| Assigned Event Coordinators | list of references | Scopes who may manage it (FR-RBAC-6) |
| Requires SideQuest linkage | boolean | Marks this event as a SideQuest activity (§7.1) |

**FR-CFG-6.** An event **must** support multiple schedule slots. A single event may run across more than one day — a workshop on one day and its competition on another.

**FR-CFG-7.** An open-ended slot (no end time) **must** be representable and **must** be rendered as "onwards" rather than a fabricated end time.

**FR-CFG-8.** Editorial and presentation fields that Team A owns — paradox name, one-line hook, illustration key, short title — **must not** be required in the Admin Portal. Team A maintains those locally, keyed by event slug, and merges them with the API payload (§15.3.4). Team B owns the facts; Team A owns the flourish.

## 4.4 Eligibility rules

**FR-CFG-9.** Admin **must** be able to attach eligibility constraints to an event, evaluated server-side at registration time:

| Constraint | Example |
|---|---|
| Year of study | "Third-year students only" — as the placeholder Aspire Quest requires |
| Participant type | NMIMS only, external only, or both |
| Campus | Restricted to named campuses |
| Programme | Restricted to named programmes |
| Prior registration | Requires a confirmed registration in another named event |

**FR-CFG-10.** An eligibility failure **must** reject the registration with a message naming the unmet constraint, in a form the frontend can display against the relevant field (§15.5).

**FR-CFG-11.** For team events, eligibility **must** be evaluated against **every member**, not the leader alone. One ineligible member blocks team confirmation.

## 4.5 Platform-wide configuration

**FR-CFG-12.** Admin **must** be able to configure, outside any individual event:

| Setting | Default | Notes |
|---|---|---|
| Festival start date | unset | §1.5 |
| Festival end date | unset | §1.5 |
| Day labels | unset | Per day |
| Provisional timings flag | true | |
| Festival name, edition, theme, tagline, host, city, contact email | per §13.2 | Feeds the public content API |
| Social links | per §13.2 | |
| Campus list | 8 NMIMS campuses + "Other" | Admin-maintained |
| **Rupee-to-coin conversion rate** | **unset** | "₹1 = ___ coins". Admin enters the value; the field is deliberately left blank in this specification (§10.1) |
| Minimum top-up amount | none | §10.2 |
| Maximum top-up per participant | none | §10.2 |
| **Coin expiry timestamp** | **unset** — no expiry until Admin sets one | FR-TOP-17, FR-TOP-19b |
| Manual adjustment approval threshold | Admin-defined | FR-LDG-16 |
| Default daily SideQuest attempt limit | 1 | §7.3 |
| SideQuest operating window | Admin-defined | §7.2 |
| Challenge acceptance fee | **no default** — set per challenge or pool; 0 only with `is_free` | FR-CHL-7e, FR-CHL-7f |
| Redemption hold expiry | Admin-defined, minutes | FR-LDG-19 |
| Prediction hold expiry | **None** — survives to settlement | FR-LDG-19 |
| SideQuest pass threshold, per quest and tier | none (approval = pass) | FR-SQ-51b |
| Leaderboard reward table, per activity and tier | none (no prize) | FR-SQ-63a |
| Challenge acceptance and completion offsets | Admin-defined | FR-CHL-11c |
| Stock-aware top-up guard | **off** | FR-TOP-6b |
| Payment pending timeout | Admin-defined | FR-PAY-11 |
| Session inactivity timeouts | Admin-defined | NFR-SEC-2 |
| OTP validity window | 10 minutes | NFR-SEC-9 |
| Personal data retention period | Admin-defined | NFR-PRIV-3 |

**FR-CFG-13.** Every configuration change **must** be audited with before and after values and the acting Admin's identity (FR-AUD-1).

**FR-CFG-14.** Configuration changes **must not** retroactively alter settled records. Changing the conversion rate does not revalue coins already issued; changing a Base Coin reward does not adjust coins already credited; changing a fee does not alter payments already taken. Each settled record retains the configuration version under which it was created.

**FR-CFG-15.** Every ledger entry, attempt, challenge assignment and registration **must** store the version or effective values of the configuration that governed it, so that historical records remain explicable after rules change.

## 4.6 Event lifecycle

```
DRAFT ──▶ PUBLISHED ──▶ REGISTRATION_OPEN ──▶ REGISTRATION_CLOSED
                                                      │
                                                      ▼
                                                    LIVE
                                                      │
                                                      ▼
                                              RESULTS_PENDING
                                                      │
                                                      ▼
                                              ADMIN_FINALIZED
                                                      │
                                                      ▼
                                                   SETTLED
```

| State | Meaning |
|---|---|
| `DRAFT` | Admin is configuring it. Not visible on the public site. |
| `PUBLISHED` | Visible publicly, registration not yet open. |
| `REGISTRATION_OPEN` | Accepting registrations. |
| `REGISTRATION_CLOSED` | No new registrations. Roster changes may still be permitted until roster lock (§6.7). |
| `LIVE` | Running. Check-in active. |
| `RESULTS_PENDING` | Finished; Event Coordinator submitting results. |
| `ADMIN_FINALIZED` | Admin has finalised winners; `WINNER_REWARD` issued (§5.9). |
| `SETTLED` | All coin movements for this event complete; included in final reconciliation. |

**FR-CFG-16.** State transitions **must** follow the sequence above. Admin **may** move an event backward from `REGISTRATION_OPEN` to `PUBLISHED`, or reopen `REGISTRATION_CLOSED`, with a mandatory reason. Transitions from `ADMIN_FINALIZED` onward **must not** be reversible except by Admin with a mandatory reason and a full audit trail.

**FR-CFG-17.** An event **must not** reach `ADMIN_FINALIZED` while it has unresolved flagged SideQuest attempts, pending team confirmations or unsettled holds. The Admin Portal **must** list the blocking items.

**FR-CFG-18.** Registration **must** be refused unless the event is in `REGISTRATION_OPEN` **and** the current time is between its registration-open and registration-close timestamps. Both conditions are checked server-side.
---

# 5. Events and Registration

## 5.1 Registration prerequisites

**FR-REG-1.** A participant **must** have an account in state `ACTIVE` before they can register for any event. Profile creation precedes registration; there is no guest or anonymous registration path.

**FR-REG-2.** Registration **must** be refused for accounts in state `PENDING_OTP`, `PENDING_APPROVAL`, `REJECTED` or `SUSPENDED` (§6.1).

## 5.2 Multi-event selection, per-event records

The participant experience is a single form covering several events. The system's record-keeping is per event.

**FR-REG-3.** A participant **must** be able to select one or many Registerable Events in a single submission and submit once.

**FR-REG-4.** The backend **must** create a **separate registration record for each selected event**. Each record independently carries:

| Field | Independent per event |
|---|---|
| Payment status | Derived from the parent order's single combined payment (§3.1.1); each registration's own paid marker is set when that payment confirms (FR-REG-6b) |
| Capacity check | Evaluated against that event's own cap |
| Eligibility check | Evaluated against that event's own rules |
| Team association | Each event has its own team and roster |
| Confirmation status | One event may confirm while another does not |
| Cancellation status | Cancelled independently |
| Base Coin reward | Credited per confirmed event |
| QR code | One QR per registration (§5.6) |

**FR-REG-4a.** All registrations created by one submission **must** be grouped under a single **`RegistrationOrder`** (§3.1.1), which carries the one combined payment covering them all.

### 5.2.1 Validation and capacity reservation happen before payment

**FR-REG-5.** **Before** the checkout begins, the system **must** validate **every** selected event, in one transaction:

| Validated before payment |
|---|
| Event exists and is in `REGISTRATION_OPEN` |
| Current time is within the event's registration window |
| Participant is not already registered for that event |
| Eligibility rules satisfied for the participant and, for team events, every invited member (§4.4) |
| Team size within the event's configured minimum and maximum |
| Sub-activity selected where the exhibit requires one |
| **Capacity available** |

**FR-REG-5a.** **If any selected event is full or otherwise invalid, the entire checkout must be blocked.** No order is created, no payment is initiated, and the response names every event that failed and why.

**FR-REG-5b.** On successful validation, the system **must** **reserve capacity for every selected event** before the payment begins, holding those places against the order.

**FR-REG-5c.** A capacity reservation **must** expire if the payment is not confirmed within the Admin-configurable provisional-hold period (FR-REG-13), releasing every reserved place at once and voiding the order.

**FR-REG-5d.** Reservation **must** occur inside a single transaction with locks on every affected event's capacity counter, so two simultaneous multi-event checkouts cannot both reserve the same last place.

> **Why all-or-nothing.** A combined payment cannot be partially taken. If the participant pays ₹600 for three events and one turns out to be full, the festival is holding money for a place it cannot provide, and no refund path exists (§5.8). Validating and reserving everything up front means the participant either pays for exactly what they get, or pays nothing and is told which event to drop.

**FR-REG-6.** After payment, the child registrations **must** become independent. A cancellation, a void at roster lock, or a team that never confirms **must not** affect the others. One order may end with two registrations `CONFIRMED` and one `VOID`.

**FR-REG-6a.** The submission response **must** report the order plus **per-event outcomes**, so the frontend can show what was created and, where the checkout was blocked, which events caused it.

> **Rationale.** This keeps Team A's existing four-step form (select events → personal details → team → review) intact, gives the participant one payment, and still gives the backend the per-event granularity that capacity, attendance, coin accounting and confirmation all require.

## 5.2a Order state machine

```
            VALIDATING
                │ every event valid, capacity reserved
                ▼
         AWAITING_PAYMENT ───────────┐ total = 0
                │ verified webhook   │
                │ SUCCESS            │
                ▼                    ▼
              PAID ◀─────────────────┘
                │ each line item's registration
                │ advances independently
                ▼
            COMPLETED
```

| Order state | Meaning |
|---|---|
| `VALIDATING` | Pre-payment validation under way (§5.2.1). Transient |
| `BLOCKED` | Validation failed. **No order persisted**; the response names the failing events (FR-REG-5a) |
| `AWAITING_PAYMENT` | Capacity reserved; gateway payment initiated |
| `PAID` | Combined payment webhook-confirmed; every line item's registration marked paid |
| `EXPIRED` | Provisional hold lapsed before payment confirmed; all reservations released; children voided (FR-REG-5c) |
| `FAILED` | Gateway reported failure, cancellation or expiry; reservations released |
| `COMPLETED` | Every child registration has reached a terminal state |

**FR-REG-6b.** On a verified successful webhook for an order, the system **must**, in one transaction:

1. Mark the order `PAID`
2. Mark **each** child registration as paid
3. Convert each event's capacity reservation into a confirmed occupancy
4. Advance each child registration to `CONFIRMED` where nothing else is outstanding, or to `PENDING_TEAM_CONFIRMATION` where invitations remain

**FR-REG-6c.** Confirmation **must** remain **independent per child registration** after payment. A solo event in the order confirms immediately; a team event in the same order waits for its invitations (FR-REG-7).

**FR-REG-6d.** Base Coins **must** be credited **per event, only once that event's own registration reaches `CONFIRMED`** — never on payment of the order as a whole.

**FR-REG-6e.** One QR code **must** be issued per **confirmed child registration**, not per order (§5.6).

**FR-REG-6f.** Where a child registration becomes `VOID` at roster lock or is cancelled, **no Base Coins** are issued for that event and **no refund** is made, in whole or in part, of the combined payment (FR-REG-34, FR-TEAM-44).

## 5.3 Registration state machine

```
                  DRAFT
                    │ submitted
                    ▼
              PENDING_PAYMENT ──────────┐ order total = 0
                    │ webhook SUCCESS   │
                    ▼                   ▼
            PENDING_TEAM_CONFIRMATION ──┤
                    │                   │
                    │ all invitations   │ solo event
                    │ accepted, all     │
                    │ accounts ACTIVE   │
                    ▼                   │
                CONFIRMED ◀─────────────┘
                    │
        ┌───────────┼────────────┐
        ▼           ▼            ▼
    CHECKED_IN   CANCELLED     VOID
                 (Admin)    (lock passed,
                             never confirmed)
```

| State | Meaning |
|---|---|
| `DRAFT` | Created by submission, nothing settled yet |
| `PENDING_PAYMENT` | Its parent order is awaiting a webhook-confirmed payment (§5.2a). Skipped where the order total is zero |
| `PENDING_TEAM_CONFIRMATION` | Paid (or free), but one or more invited members have not accepted, or an account is not yet `ACTIVE` |
| `CONFIRMED` | Fully registered. Base Coins issued, QR issued |
| `CHECKED_IN` | QR scanned at the event; attendance recorded (§5.7) |
| `CANCELLED` | Admin cancelled it, with reason (§5.8) |
| `VOID` | Roster lock passed while still unconfirmed (§6.7) |

**FR-REG-7.** A registration **must** reach `CONFIRMED` only when **all** of the following hold:

1. The event's fee is paid and webhook-confirmed, **or** the event is free
2. Every invited team member has **accepted** their invitation
3. Every team member's account is in state `ACTIVE`
4. Every team member satisfies the event's eligibility rules
5. The team size is within the event's configured minimum and maximum
6. The registration's capacity reservation has been converted to a confirmed occupancy (FR-REG-10a) — capacity is settled before payment, not re-tested here

**FR-REG-8.** Payment alone **must not** confirm a registration. A paid team registration whose members have not all accepted remains `PENDING_TEAM_CONFIRMATION`.

## 5.4 Capacity

**FR-REG-9.** Where an event has a capacity limit, the system **must** count: **registrations** for `SOLO` events, and **teams** for `TEAM` events.

**FR-REG-10.** Capacity **must** be **reserved before payment**, inside the validating transaction, with a lock on each affected event's capacity counter (FR-REG-5b, FR-REG-5d). Two simultaneous checkouts **must not** both reserve the last place.

**FR-REG-10a.** A reservation **must** become a confirmed occupancy when the order is paid (FR-REG-6b), and **must** be released when the order expires or fails.

**FR-REG-10b.** Available capacity **must** be computed as the configured limit minus confirmed occupancies minus **active reservations**. A place under reservation is not available to another participant.

**FR-REG-11.** When capacity is reached, the event **must** refuse further registrations, and any checkout including it **must** be blocked (FR-REG-5a). **There is no waitlist.** Admin may raise the capacity limit, which immediately permits further registrations.

**FR-REG-12.** A cancelled or voided registration **must** return its place to the available capacity.

**FR-REG-13.** A capacity reservation **must not** persist beyond an Admin-configurable provisional-hold period. An order left in `AWAITING_PAYMENT` indefinitely **must not** block others from registering; the reservation expires, every place reserved by that order is released at once, and the order moves to `EXPIRED` (FR-REG-5c).

## 5.5 Base Coins on confirmation

**FR-REG-14.** On a registration reaching `CONFIRMED`, the system **must** credit the event's configured Base Coin reward, as a `REGISTRATION_REWARD` ledger entry, in the same transaction as the confirmation (FR-LDG-8).

**FR-REG-15.** For a **solo** registration, the full Base Coin reward goes to the participant.

**FR-REG-16.** For a **team** registration, the Base Coin reward **must** be divided **equally among all team members**. Where the division is not exact, each member's share **must** be rounded **up** to the next whole coin.

> **Worked example.** A team event with a Base Coin reward of 50 and a team of 4: 50 ÷ 4 = 12.5, rounded up = **13 coins each**, total 52 coins issued. The total issued deliberately exceeds the configured reward; this is accepted, and §14.5 reconciliation reports the rounding surplus so the coin float is explained rather than mysterious.

**FR-REG-17.** Each member's share **must** be a separate ledger entry against that member's own balance, sharing one correlation ID, so that every participant's history shows their own credit.

**FR-REG-18.** Base Coins **must not** be credited to a registration that is `PENDING_PAYMENT`, `PENDING_TEAM_CONFIRMATION`, `CANCELLED` or `VOID`.

## 5.6 Participant QR codes

**FR-REG-19.** On confirmation, the system **must** issue a **QR code per registration**. A participant registered for four events holds four QR codes, one per event. There is no single universal QR.

**FR-REG-20.** Each QR **must** be delivered both to the participant's dashboard (via API) and by **email**.

**FR-REG-21.** A QR **must** encode an opaque, signed, single-purpose token identifying the registration. It **must not** encode personal data, and **must not** be guessable or enumerable from another participant's QR.

**FR-REG-22.** A QR **must** be scoped to its own event. Presenting event A's QR at event B's check-in **must** be rejected with a clear message.

**FR-REG-23.** A QR **must** be invalidated when its registration is cancelled or voided, and **must** be reissued if the registration is subsequently reinstated.

**FR-REG-24.** For a team registration, **each member** receives their own QR for that event. Attendance is recorded per person, not per team.

## 5.7 Check-in and attendance

**FR-REG-25.** An Event Coordinator assigned to an event, or a Volunteer the Coordinator has assigned to it, **must** be able to scan a participant's QR for that event.

**FR-REG-26.** A successful scan **must** mark the registration `CHECKED_IN` and record attendance with: participant ID, event ID, scanning staff member's ID, timestamp and device or session.

**FR-REG-27.** Check-in **must** award **no coins**. It exists for attendance data only.

**FR-REG-28.** A second scan of an already-checked-in registration **must** be reported as already checked in, with the original check-in time, and **must not** create a duplicate attendance record.

**FR-REG-29.** The scan result **must** display to the scanning staff member: participant name, Unique User ID, event, registration status, team name and members where applicable, and any flag or restriction on the account.

**FR-REG-30.** Scanning a QR whose registration is not `CONFIRMED` **must** be refused with the reason — unpaid, awaiting team confirmation, cancelled or void.

**FR-REG-31.** The system **must** report, per event: registered, paid, confirmed, and checked-in counts, so that the gap between confirmed registration and actual attendance is measurable (§14.2).

**FR-REG-32.** Admin and Event Coordinators **must** be able to record a manual check-in where a participant cannot present a QR, with a mandatory reason and the staff member's identity recorded. Manual check-ins **must** be distinguishable from QR check-ins in reporting.

## 5.8 Cancellation and refunds

**FR-REG-33.** **Participants cannot cancel a registration.** No self-service cancellation is provided.

**FR-REG-34.** **No refunds are issued for event registration payments** under any circumstances.

**FR-REG-35.** **Admin** **must** be able to cancel a registration — for a cancelled event, a disqualification, or an administrative correction — with a **mandatory reason**.

**FR-REG-36.** On Admin cancellation, the system **must**:

1. Set the registration to `CANCELLED` with the reason and acting Admin recorded
2. Reverse any Base Coins issued for it, as a linked `REVERSAL` entry (§3.3.5), never taking the balance negative (FR-LDG-10)
3. Invalidate the registration's QR code
4. Return the place to the event's available capacity
5. Issue **no refund**
6. Notify the participant by email
7. Where the registration was a team's, apply all of the above to every member

**FR-REG-37.** Where a Base Coin reversal cannot be recovered in full because the coins were already spent, the shortfall **must** be recorded on the reversal entry and reported in reconciliation (§14.5).

## 5.9 Results and winners

**FR-REG-38.** An Event Coordinator assigned to an event **must** be able to submit its results: placed participants or teams, in order, with optional notes.

**FR-REG-39.** Submitting results **must** move the event to `RESULTS_PENDING`. It **must not** issue any coins.

**FR-REG-40.** **Only Admin** **must** be able to finalise winners. Finalisation moves the event to `ADMIN_FINALIZED` and issues `WINNER_REWARD` entries per the event's configured winner coin reward.

**FR-REG-41.** For a winning **team**, the winner reward **must** be divided equally with fractional shares rounded **up**, exactly as Base Coins are (FR-REG-16).

**FR-REG-42.** Finalisation **must** be blocked while the event has unresolved flagged SideQuest attempts, unconfirmed teams or active holds (FR-CFG-17).

**FR-REG-43.** A finalisation **must** be reversible only by Admin, with a mandatory reason, and **must** reverse winner rewards by appending linked `REVERSAL` entries.

## 5.10 No clash detection

**FR-REG-44.** The system **must not** detect, block or warn about scheduling clashes between events a participant registers for. Events run concurrently by design, published timings are available to participants before they register, and managing their own schedule is the participant's responsibility.

> **Recorded decision.** This was considered and explicitly declined. Team A's handoff listed clash handling as an open question; the answer is that no clash logic is built on either side. The schedule API (§15.3) gives Team A everything needed to display timings; nothing validates against them.

---

# 6. Teams and Identity Verification

## 6.1 Account states

```
                  ┌──────────────────────────────┐
   NMIMS path     │  "Are you an NMIMS student?" │   External path
       ┌──────────┤                              ├──────────┐
       │   Yes    └──────────────────────────────┘    No    │
       ▼                                                     ▼
  PENDING_OTP                                         PENDING_OTP
       │                                                     │
       │ OTP verified                                        │ OTP verified
       │                                                     ▼
       │                                             PENDING_APPROVAL
       │                                                     │
       │                                     ┌───────────────┴──────────────┐
       │                                     │ Admin approves  Admin rejects│
       ▼                                     ▼                              ▼
    ACTIVE ◀─────────────────────────────  ACTIVE                       REJECTED
       │
       │ Admin action
       ▼
  SUSPENDED
```

**Both paths verify the email address by OTP before anything else.** For NMIMS participants that is the whole activation step; for external participants it is the first of two, the second being Admin approval.

| State | Meaning |
|---|---|
| `PENDING_OTP` | Signup submitted by **either** path, OTP not yet verified. Cannot register |
| `PENDING_APPROVAL` | External signup, **email already verified**, awaiting Admin decision. Cannot register |
| `ACTIVE` | Verified. Can register, earn, spend, lead and join teams |
| `REJECTED` | External request declined. Cannot register. May reapply |
| `SUSPENDED` | Admin-suspended. Cannot register, earn or spend. Existing ledger history preserved |

**FR-TEAM-1.** Only an account in state `ACTIVE` counts as activated for the purposes of team confirmation (FR-REG-7).

## 6.2 Two signup paths

### 6.2.1 NMIMS participants

**FR-TEAM-2.** Signup **must** begin by asking whether the applicant is an NMIMS student.

**FR-TEAM-3.** For an NMIMS applicant, the system **must** collect:

| Field | Required | Validation |
|---|---|---|
| Full name | yes | Minimum 2 characters |
| College email | yes | Valid email format |
| **SAP ID** | yes | 8 to 12 digits, numeric, **unique across the platform** |
| Mobile number | yes | 10-digit Indian mobile, first digit 6–9 |
| Campus | yes | From the Admin-maintained campus list |
| Programme | no | Free text |
| Year of study | yes | 1st–5th year or Postgraduate |
| Password | yes | Minimum 8 characters |
| Gender | conditional | Required only for accommodation (§12.3) |

**FR-TEAM-4.** On submission, the account is created in `PENDING_OTP` and an **OTP is sent to the college email address**. The account becomes `ACTIVE` only on successful OTP verification.

**FR-TEAM-5.** OTP handling **must** follow NFR-SEC-9: single-use, Admin-configurable expiry, invalidated on use, request-rate-limited, with a cooling-off lock after repeated failures.

**FR-TEAM-6.** An account in `PENDING_OTP` **must** be able to request a fresh OTP, subject to rate limits.

**FR-TEAM-7.** Email addresses and SAP IDs **must** each be unique platform-wide. A signup attempt reusing either **must** be rejected with a per-field message identifying which one is taken.

### 6.2.2 External participants

**FR-TEAM-8.** An applicant who is **not** an NMIMS student **must** be presented a separate form. Their submission **must** create an account in `PENDING_OTP`, and **must** be queued as an **approval request only once the email address has been verified by OTP**.

**FR-TEAM-8a.** External signup **must** follow the **same OTP email-verification process as the NMIMS path** (FR-TEAM-4 to FR-TEAM-6, NFR-SEC-9): the account is created `PENDING_OTP`, an OTP is sent to the email address supplied, and only on successful verification does the account move to `PENDING_APPROVAL`.

**FR-TEAM-8b.** An external application **must not** appear in the Admin approval queue until its email is verified.

> **Why verification comes before approval.** It keeps the Admin queue free of applications with mistyped email addresses, tells the applicant immediately if they got their own address wrong, and — most importantly — means every `ACTIVE` account on the platform has a proven email address, which is what makes password reset (§6.2.3) work for everyone rather than only for NMIMS participants.

**FR-TEAM-9.** The external form **must** collect:

| Field | Required |
|---|---|
| Full name | yes |
| Email | yes |
| Mobile number | yes |
| College / institution name | yes |
| City | yes |
| Year of study | yes |
| Programme | no |
| **College ID card upload** | yes |
| Password | yes |
| Gender | conditional — required only for accommodation (§12.3) |

**FR-TEAM-10.** The ID card upload **must** be mandatory. Without it Admin would be approving on trust alone, and the upload is the only evidence Admin has that the applicant is a genuine student of the named institution.

**FR-TEAM-11.** Admin **must** have a queue of pending external requests — those in `PENDING_APPROVAL`, so email-verified — showing all submitted details and the uploaded ID, with **Approve** and **Reject** actions and a reason field.

**FR-TEAM-12.** On approval the account becomes `ACTIVE`, a Unique User ID is issued, and the applicant is notified by email. **External participants pass two gates: email OTP verification, then Admin approval.** Admin approval is the final activation step; it does not replace email verification (FR-TEAM-8a).

**FR-TEAM-13.** On rejection the account becomes `REJECTED` and the applicant is notified by email, including any Admin note. A rejected applicant **may** reapply.

**FR-TEAM-14.** Every approval and rejection **must** be audited with the acting Admin, decision, reason and timestamp.

**FR-TEAM-15.** No payment is possible before approval, so a rejected applicant has nothing at financial risk.

**FR-TEAM-16.** External participants have **no SAP ID**. Every identity check, team invitation and staff lookup that accepts a SAP ID **must** equally accept a **Unique User ID** (§6.3), so that external participants are first-class throughout.

### 6.2.3 Password reset

**FR-TEAM-15a.** A participant who has forgotten their password **must** be able to reset it themselves, without staff involvement.

**FR-TEAM-15b.** The flow **must** be:

```
1. Participant requests a reset, identifying themselves by
   college email, SAP ID or Unique User ID
        ↓
2. An OTP is sent to the account's REGISTERED email address
        ↓
3. Participant enters the OTP
        ↓
4. Participant enters the new password, and re-enters it to confirm
        ↓
5. Password is changed; every existing session is invalidated
        ↓
6. Participant is redirected to the login page
        ↓
7. Participant signs in with the new credentials
```

**FR-TEAM-15c.** The OTP **must** be sent **only to the email address registered on the account**, never to an address supplied in the reset request. This holds for NMIMS and external participants alike, which is possible because every `ACTIVE` account has a verified email (FR-TEAM-8a).

**FR-TEAM-15d.** The new password **must** be entered twice and both entries **must** match. A mismatch **must** be rejected with a per-field error on the confirmation field (FR-API-4), and **must not** consume the OTP — the participant can correct it and resubmit.

**FR-TEAM-15e.** The new password **must** satisfy the same minimum requirements as at signup (FR-TEAM-3).

**FR-TEAM-15f.** On successful completion the system **must**, in one transaction: write the new password hash (NFR-SEC-1); **invalidate every existing session for that account server-side** (NFR-SEC-2, NFR-SEC-2a); and clear any security state (FR-RBAC-14s). The client is then **redirected to the login page** — the redirect is a convenience for the participant, not the mechanism by which the old sessions stop working.

**FR-TEAM-15g.** The participant **must not** be signed in automatically after a reset. They re-authenticate with the new credentials, which confirms the new password works before they rely on it.

**FR-TEAM-15h.** The participant **must** be notified by email that their password was changed, including the time. This is how an account takeover becomes visible to its owner.

#### Security properties

**FR-TEAM-15i.** The response to a reset request **must be identical whether or not an account exists** for the supplied identifier — the same message, the same status code, the same response time to within normal variance. The endpoint **must not** reveal whether a college email, SAP ID or Unique User ID is registered.

> **Why.** Without this, the reset endpoint becomes a SAP ID enumerator: submit `70123456` through `70123999` and the differing responses map out who is registered. NFR-SEC-10 already protects the team-member lookup against exactly this; the reset endpoint needs the same treatment.

**FR-TEAM-15j.** Reset OTPs and signup OTPs **must** be distinct in purpose and **must not** be interchangeable. An OTP issued for signup verification **must not** be usable to reset a password, and a reset OTP **must not** activate a `PENDING_OTP` account. Every OTP record **must** therefore carry a purpose, and verification **must** check it.

**FR-TEAM-15k.** Reset OTPs **must** follow NFR-SEC-9 in full: single-use, Admin-configurable expiry, invalidated on use, and a cooling-off lock after repeated failed verification.

**FR-TEAM-15l.** Reset requests and verification attempts **must** be rate-limited per account and per source address (NFR-SEC-8).

**FR-TEAM-15m.** Every reset request, OTP issue, verification attempt — successful or not — and completed password change **must** be audited with the account, timestamp, source address and outcome (FR-AUD-1).

**FR-TEAM-15n.** A reset **must** be refused for accounts in state `PENDING_OTP`, `PENDING_APPROVAL`, `REJECTED` or `SUSPENDED`. An account that has not completed signup has nothing to reset, and a suspended account **must not** be recoverable by its holder.

**FR-TEAM-15o.** Staff accounts **must** use the same reset flow (§2.5.1).

## 6.3 Identity keys

**FR-TEAM-17.** The system **must** issue a **Unique User ID** to every participant on activation, NMIMS and external alike. It is the universal internal identity key and is what Coin Manager searches by (§2.2.2).

Three keys resolve to the same participant:

| Key | Who has it | Used for |
|---|---|---|
| **Unique User ID** | Every participant | Universal lookup; staff search; team invitations; lab check-in fallback |
| **SAP ID** | NMIMS participants only | Team invitations; lab check-in; sign-in |
| **Per-event QR** | Every confirmed registration | Event check-in; SideQuest lab check-in and attempt-limit check |

**FR-TEAM-18.** The Unique User ID **must** be stable for the life of the account, **must** be displayed on the participant's dashboard, and **must** be safe to share with a team leader who needs to invite them.

**FR-TEAM-19.** The Unique User ID **must not** be sequential in a way that reveals participant counts or permits enumeration of other accounts.

## 6.4 Team formation

**FR-TEAM-20.** For an event in `TEAM` mode, the registering participant becomes the **team leader**.

**FR-TEAM-21.** The leader **must** add members by entering each member's **SAP ID** (NMIMS) or **Unique User ID** (external). 

**FR-TEAM-22.** **Name-only team members are not permitted.** Every member of every team **must** be linked to an activated platform account. The system **must not** accept a free-text name as a team member.

> **Rationale.** Every member needs their own verified account so the system can track individual participation, eligibility, event access, attendance, leaderboard position and coin history. A name on a roster can do none of that. It is also the only way to prevent one person being counted on two teams for the same event (FR-TEAM-32).
>
> **This requires a change on Team A's side.** Their Step 3 currently collects a teammate's name with an optional email and no account check. It must become a SAP ID / Unique User ID lookup showing account status and invitation state. See §15.7.

**FR-TEAM-23.** On entry of a member's key, the system **must**:

1. Look up the account
2. Report whether it exists
3. Report its state (`ACTIVE`, `PENDING_OTP`, `PENDING_APPROVAL`, `REJECTED`, `SUSPENDED`)
4. Check the member's eligibility against the event's rules (§4.4)
5. Check the member is not already on another team for this event (FR-TEAM-32)
6. Return the member's name for the leader to confirm they have the right person

**FR-TEAM-24.** Where the key resolves to no account, the system **must** report that no account exists for it. The leader may still hold the slot, but the registration cannot confirm until that person signs up, activates, and accepts (FR-REG-7).

**FR-TEAM-25.** The lookup response **must not** disclose more personal data than is needed to confirm identity — name and account state only. It **must not** return email, mobile number, or any other profile field.

**NFR-SEC-10.** The member lookup endpoint **must** be rate-limited per leader account, to prevent it being used to enumerate valid SAP IDs.

## 6.5 Invitation and acceptance

```
Leader enters SAP ID / UUID
          │
          ▼
   Account found, ACTIVE, eligible, not on another team for this event
          │
          ▼
   ┌─────────────────┐  email sent
   │ INVITED         │─────────────▶ member's dashboard
   └────────┬────────┘
            │
   ┌────────┴─────────┬──────────────────┬─────────────────┐
   ▼                  ▼                  ▼                 ▼
ACCEPTED          DECLINED          REMOVED           EXPIRED
   │              (by member)      (by leader)     (roster lock passed)
   │
   ▼
Counts toward team confirmation
```

**FR-TEAM-26.** Adding a member **must** create an invitation in state `INVITED` and notify that member by **email** and on their dashboard.

**FR-TEAM-27.** A team registration **must not** confirm until **every** invitation is `ACCEPTED`.

**FR-TEAM-28.** An invited member **must** be able to **accept** or **decline** their invitation.

**FR-TEAM-29.** A declined invitation **must** notify the leader, and the slot **must** become available for the leader to fill with someone else, until roster lock.

**FR-TEAM-30.** An invited member **must** be able to see, before accepting: the event, the team name, the leader's name, the other members, and whether a fee has been paid.

## 6.6 Membership rules

**FR-TEAM-31.** A participant **may** be on teams for **different** events simultaneously — on a hackathon team and a robotics team at once.

**FR-TEAM-32.** A participant **must not** be on **two teams for the same event**. The system **must** reject an invitation that would place someone on a second team for an event they are already committed to, whether as leader or accepted member.

**FR-TEAM-33.** **A team must not mix NMIMS and external participants.** Every member of a team **must** be of the same participant type: all NMIMS, or all external. The system **must** reject an invitation that would mix them.

**FR-TEAM-34.** Consequently an all-external team is led by an external participant, and **external participants may be team leaders** and pay for their own team.

**FR-TEAM-35.** Only the **team leader** **must** be able to add or remove members. 

**FR-TEAM-36.** **A team member cannot leave a team voluntarily.** Once a member has accepted, only the leader may remove them. A member who wants out must ask the leader.

**FR-TEAM-37.** Removal of a member **must** notify them by email. No refund, credit or compensation arises from removal — what passes between the students is outside the system.

**FR-TEAM-38.** The leader **must not** be removable. To change leadership the team must be rebuilt, or Admin must intervene.

**FR-TEAM-39.** Team size **must** remain within the event's configured minimum and maximum at all times. An addition exceeding the maximum **must** be rejected; a team below the minimum at roster lock **must not** confirm.

## 6.7 Roster lock

**FR-TEAM-40.** Admin **must** set a **roster lock timestamp** per event (§4.3). It **may** differ from the registration-close timestamp.

**FR-TEAM-41.** Until roster lock, the leader **may** freely add members, remove members and replace a member who declined or was removed.

**FR-TEAM-42.** At roster lock, the team **must** freeze. After it, **no** roster change is possible by any participant. Admin **may** still intervene with a mandatory reason.

**FR-TEAM-43.** At roster lock, any registration still in `PENDING_TEAM_CONFIRMATION` — because an invitation was never accepted, an account never activated, or the team is below minimum size — **must** become `VOID`.

**FR-TEAM-44.** A registration becoming `VOID` **must**: issue **no Base Coins**; issue **no refund** of any fee paid; return its place to event capacity; invalidate any issued QR; and notify the leader and all members by email with the reason.

> **Worked example.** Festival runs 18–21 February. Admin sets roster lock at 15 February. On 14 February a leader removes a member and invites a replacement — permitted. On 16 February the same leader tries to swap someone — refused, the roster is frozen. A team that paid on 10 February but whose fourth member never accepted becomes `VOID` on 15 February: no coins, no refund, place released.

**FR-TEAM-45.** The Admin Portal **must** provide a pre-lock report of every registration at risk of voiding — teams with outstanding invitations, inactive member accounts, or sizes below minimum — so staff can chase them before the deadline rather than discover the losses afterwards.

## 6.8 Payment within a team

**FR-TEAM-46.** **The team leader pays the entire event fee for the team.** The system **must not** split a fee across members or collect from members individually.

**FR-TEAM-47.** How members reimburse their leader is outside the system. The system records one payment, by the leader, for the team.

**FR-TEAM-48.** Payment **may** be made while invitations are still outstanding. Paying does not confirm the registration (FR-REG-8).

**FR-TEAM-49.** Where a paid registration later becomes `VOID` or is cancelled, **no refund is issued** (FR-REG-34, FR-TEAM-44).

## 6.9 Profile changes after registration

**FR-TEAM-50.** A participant **must** be able to edit their own profile. Changes to **email or SAP ID** **must** require re-verification by OTP before taking effect.

**FR-TEAM-51.** A profile change that would break an event's eligibility rule for a registration already `CONFIRMED` **must** be flagged for Admin review rather than silently invalidating the registration.

**FR-TEAM-52.** Name, campus, programme and year changes **must** propagate to team rosters and staff lookups immediately, and **must** be audited.
---

# 7. SideQuest and Typing Quest

## 7.1 Scope and architectural change

SideQuest is an event-based challenge system in which participants complete physical or external activities and earn promotional coins. It comprises the **Typing Quest**, the **Mystery Quest**, daily leaderboards, and the daily challenge engine specified separately in §8.

**This section substantially revises SQCE SRS v1.1.** Two changes are structural:

| v1.1 assumed | This document specifies |
|---|---|
| A standalone application integrated over HTTP APIs | A module inside the unified backend (§1.3) |
| Typing scored in-browser, with paste blocking, focus-loss detection and keystroke-cadence validation | **Scoring performed by external software** (platform to be selected, FR-SQ-3a); the platform receives results by **file import** and owns identity verification, attempt limits, review and rewards |

**FR-SQ-1.** The system **must not** assume that scoring or anti-cheat is automated. Physical monitoring is performed by **Proctors** and **Event Coordinators** (§7.7), and their observations are authoritative over a clean software result (FR-RBAC-12).

**FR-SQ-2.** **SideQuest is itself a Registerable Event** (§4.2), configured by Admin like any other. It therefore inherits registration, eligibility, capacity and a per-event QR code at no extra cost. Participation requires a `CONFIRMED` registration for the SideQuest event.

**FR-SQ-3.** The external typing platform is responsible for calculating the result. This system is responsible for receiving, validating, reviewing, storing and rewarding it.

**FR-SQ-3a.** **The external platform is not fixed by this document and may be selected later.** No platform **must** be hardcoded, named in a constraint, or assumed in any schema. HackerRank is one candidate among others and **must not** be treated as a requirement.

**FR-SQ-3b.** **Excel file upload is mandatory for the first implementation.** Whatever platform is chosen, v1 ingests results by staff-uploaded spreadsheet (§7.7).

**FR-SQ-3c.** The import pipeline **must** be built so that its **input source is replaceable** — a future platform API pull substituting for file upload **must not** require redesigning attempts, validation, review, leaderboards or rewards (FR-SQ-35).

**FR-SQ-3d.** Imported results **must** carry the fields leaderboard ranking depends on (FR-SQ-62), so that any chosen platform's export can drive the boards without a schema change.

## 7.2 Operating window

**FR-SQ-4.** The SideQuest operating window **must** be Admin-configurable and **must** be editable by the **SideQuest Manager**. It **must not** be hardcoded.

**FR-SQ-5.** The window **must** be configurable **per festival day**, so lab hours can differ from one day to the next.

> **Recorded change.** SQCE v1.1 fixed the window at 09:00–17:00 IST. That is now a default suggestion only; Admin and SideQuest Manager set the actual hours.

**FR-SQ-6.** Outside the configured window, the system **must** refuse to start new attempts. An attempt already in progress when the window closes **must** be allowed to complete, and its result **must** remain submittable.

## 7.3 Attempt limits

**FR-SQ-7.** The default daily attempt limit **must** be **one attempt per participant per day**, and **must** be Admin-configurable.

**FR-SQ-8.** Attempt limits **must** be configurable along each of these dimensions:

| Dimension | Example |
|---|---|
| **Day** | 2 attempts on day 1, 1 thereafter |
| **Event** | Typing Quest 1/day, Mystery Quest 1/day, counted separately |
| **Participant** | An individual override, with reason, for a documented technical failure |
| **Challenge type** | Different limits per quest type or difficulty tier |
| **Campaign / festival** | A total cap across the whole festival, independent of daily limits |

**FR-SQ-9.** Where limits from several dimensions apply, the **most restrictive** governs.

**FR-SQ-10.** A participant-specific override **must** require a mandatory reason and **must** be audited with the granting staff member's identity.

**FR-SQ-11.** The attempt-limit check **must** be performed at check-in, before a terminal is assigned, and again inside the transaction that starts the attempt.

**FR-SQ-12.** "Day" **must** be evaluated in **Asia/Kolkata (IST)** and **must** align to the festival day boundaries Admin configures, not to UTC midnight.

## 7.4 Lab check-in

**FR-SQ-13.** A Proctor, SideQuest Manager or Event Coordinator **must** be able to check a participant in by:

- Scanning the participant's **SideQuest event QR code**, or
- Entering their **SAP ID**, or
- Entering their **Unique User ID**

**FR-SQ-14.** On check-in the system **must** display:

| Displayed |
|---|
| Participant name |
| Unique User ID |
| SAP ID (where applicable) |
| Registration status for the SideQuest event |
| Eligibility status |
| Attempts used today |
| Attempts remaining |
| Any existing restriction, flag or `UNDER_REVIEW` attempt |
| Whether a difficulty tier has already been attempted today |

**FR-SQ-15.** Where the participant has reached their limit, the system **must** block a new attempt and say which limit was reached.

**FR-SQ-16.** Where the participant has no `CONFIRMED` SideQuest registration, or is ineligible, or is `SUSPENDED`, check-in **must** be refused with the reason.

**FR-SQ-17.** Every check-in, QR scan and lookup **must** be audited (FR-AUD-1), whether it succeeded or was refused.

## 7.5 Terminal assignment and attempt start

**FR-SQ-18.** The Proctor, SideQuest Manager or Event Coordinator **must** assign the participant to a **specific terminal** before the attempt starts.

**FR-SQ-19.** Admin or SideQuest Manager **must** be able to maintain the list of lab terminals, each with an identifier and status (available, occupied, out of service).

**FR-SQ-20.** On attempt start the system **must** record:

| Field |
|---|
| Participant ID |
| Terminal ID |
| Proctor / operator ID |
| Session ID |
| Event ID |
| Difficulty tier (Typing Quest) or quest variant |
| Start time |
| Attempt number for that participant that day |
| Governing configuration version (FR-CFG-15) |

**FR-SQ-21.** The participant **must** complete the attempt on the **assigned terminal**. A result later recorded against a different terminal **must** raise a validation flag (FR-SQ-31).

**FR-SQ-22.** A terminal **must not** host two concurrent in-progress attempts.

**FR-SQ-23.** The attempt enters state `STARTED`, then `RESULT_PENDING` once the participant finishes at the terminal and the result file is awaited.

## 7.6 Difficulty tiers

**FR-SQ-24.** The Typing Quest **must** support difficulty tiers. The initial tiers are **Easy**, **Medium** and **Programmer**, and the list **must** be Admin-configurable.

**FR-SQ-25.** Each tier **must** carry its own configurable coin reward, and **may** carry its own attempt limit (FR-SQ-8).

**FR-SQ-26.** The tier attempted **must** be recorded on the attempt and **must** be carried in the imported result data, so that a result cannot be credited against the wrong tier's reward.

**FR-SQ-27.** Tiers are played on the external platform. The system does not present typing content.

## 7.7 Result import

**FR-SQ-28.** Within an Admin-configurable window after completion (recommended 5–10 minutes), the result file **must** be uploaded by a **SideQuest Manager, Event Coordinator, or Proctor**.

**FR-SQ-29.** **Participants must not be able to upload their own results.** The upload endpoint **must** reject any request from a Participant account.

> **Rationale.** The result file originates outside the platform. A participant able to upload it could open the file, change their score, and upload the altered version — and no validation rule in §7.8 could detect it, because the system holds no independent copy of the true score. Submission is therefore restricted to authenticated staff, from their own session, with the terminal ID attached.

### 7.7.0 The mandatory v1 process

**FR-SQ-28a.** For v1 the result pipeline **must** be exactly this, and **must not** assume any automated feed:

```
1. Participant completes the typing activity on the external platform
2. Staff manually prepare or update an Excel file from its results
3. Staff upload the Excel file to the portal
4. The system validates and stores the result
5. The system generates leaderboard rankings
6. After review approval, the participant receives coins
```

**FR-SQ-28b.** Step 2 is **manual by design** in v1. The system **must** tolerate a file assembled or edited by hand: it **must not** require a byte-exact vendor export format, and **must** report per-row problems rather than rejecting a whole file for one bad row (FR-SQ-32).

**FR-SQ-28c.** Step 5 **must** occur on import, from the stored result, so rankings are available before review completes. Step 6 is gated on review approval (FR-CHL-11b) — **rankings are visible before coins are paid.**

**FR-SQ-30.** The uploaded file **must** contain, at minimum, these fields:

| Minimum required field | Notes |
|---|---|
| **Unique User ID** | Mandatory. The universal key (§6.3) |
| **SAP ID** | Where applicable — NMIMS participants |
| **Participant name** | For human confirmation only; **never** the matching key (FR-SQ-31) |
| **SideQuest / Event ID** | |
| **Festival day** | IST-aligned (FR-SQ-12) |
| **Attempt number** | |
| **Difficulty level** | |
| **Accuracy** | Primary ranking field (FR-SQ-62) |
| **Time taken** | Tie-breaker (FR-SQ-62) |
| **Terminal ID** | Where applicable |

**FR-SQ-30a.** The following **may** additionally be carried where the chosen platform supplies them, and **must** be stored when present: score, typing speed, error count, and the external platform's own result identifier.

**FR-SQ-30b.** A file missing any **minimum required** field **must** be rejected with that field named. A file missing only optional fields **must** import.

**FR-SQ-30c.** The original uploaded Excel file **must** be stored immutably for audit and linked to every attempt it produced (FR-SQ-33).

For reference, the full field set the system handles is:

| Field | Required |
|---|---|
| Participant name | yes |
| **SAP ID or Unique User ID** | yes |
| Event / SideQuest ID | yes |
| Difficulty tier | yes |
| Attempt date | yes |
| Attempt number | yes |
| Score | yes |
| Typing speed | yes |
| Accuracy | yes |
| Completion time | yes |
| Error count | where the platform provides it |
| External platform result ID | where available |
| Terminal ID | where available |

**FR-SQ-31.** Identity matching **must not** rely on participant name alone. **SAP ID or Unique User ID, plus event and session, must be used.** A file row whose identity fields do not resolve to a checked-in participant **must** be rejected.

**FR-SQ-32.** The import **must** support a file containing multiple rows, matching each row to its attempt independently, and **must** report a per-row outcome so a partial import is intelligible rather than all-or-nothing.

**FR-SQ-33.** The raw uploaded file **must** be retained immutably and linked to every attempt it produced, so a reviewer can see exactly what was submitted.

### 7.7.1 How our identity gets into an external platform's export

An external typing platform keys its results on **its own** accounts — a username or email — and its export will not contain our SAP IDs, our difficulty tiers, our attempt numbers or our terminal IDs unless something puts them there. FR-SQ-30 and FR-SQ-31 require all of these, so the join has to be built deliberately.

**FR-SQ-35a.** The system **must** resolve imported rows to attempts by an **operator-recorded external identity**, captured at attempt start. At check-in the operator records, alongside the terminal assignment (FR-SQ-20), the **external platform handle** the participant will use for this attempt.

**FR-SQ-35b.** The import **must** join each result row to an attempt on the triple: **external handle + session + attempt date**. The attempt record already holds participant, tier, terminal and attempt number, so each of those comes from our side of the join rather than from the file.

**FR-SQ-35c.** Admin and SideQuest Manager **must** be able to maintain a **persistent mapping** of participant to external platform handle, so a returning participant's handle is pre-filled rather than re-entered.

**FR-SQ-35d.** A result row whose external handle matches no attempt in the session **must** be reported as unmatched and **must** be resolvable by a SideQuest Manager, who **may** manually bind it to a checked-in attempt with a mandatory reason. A manual binding **must** be audited and **must** mark the attempt as requiring review before reward.

**FR-SQ-35e.** The system **must not** fall back to matching on participant name (FR-SQ-31), even where an external handle is missing.

> **Builder's call (B-24).** Three mechanisms were possible: telling participants to type their SAP ID as their platform display name (fragile, and fuzzy matching on a free-text field people mistype is a reviewing burden); operator-recorded handles joined at import (chosen); or a direct API pull (best, but needs a paid account — Appendix C). The chosen option is the only one of the three under which the terminal cross-check of FR-SQ-21 and FR-SQ-36 actually works, because the terminal comes from our attempt record rather than from the file. It costs one extra field at check-in.

### 7.7.2 Integrity limitation — stated plainly

**FR-SQ-34.** The system **must** record, and the Admin Portal **must** display, the following known limitation: *because results are produced by external software and arrive as a file, the platform cannot cryptographically verify that the file was not altered between the external platform and upload.* The controls that mitigate this are: staff-only upload (FR-SQ-29), terminal-assignment cross-check (FR-SQ-21), external result ID capture (FR-SQ-30), physical proctoring (§7.8), and human review before reward (§7.9).

**FR-SQ-35.** Where the external platform exposes a result API, the system **should** be able to replace file import with a direct API pull without redesigning the attempt, review or reward pipeline. The import pipeline **must** therefore be structured so that its input source is replaceable.

> **Note.** Some platforms expose a REST API returning test results directly, which would close the tamper gap entirely — the score would come from the platform's servers rather than a file. HackerRank for Work is one such, requiring a paid account with API access. This is recorded as a future enhancement for whichever platform is chosen, not a requirement, and **not a commitment to any particular vendor** (FR-SQ-3a, Appendix C).

## 7.8 Validation and human review

**FR-SQ-36.** On import the system **must** validate:

| Check |
|---|
| File format and parseability |
| All required columns present |
| Participant identity resolves (SAP ID / Unique User ID) |
| Participant was checked in for this event and session |
| Attempt date matches the session date |
| Attempt number is consistent with the recorded attempt |
| Difficulty tier matches the attempt's recorded tier |
| Daily attempt limit not exceeded |
| Not a duplicate submission for the same attempt |
| Result fields complete and within plausible ranges |
| **Recorded terminal matches the assigned terminal** |

**FR-SQ-37.** A failed validation **must** place the submission in `REJECTED` or `REVIEW_REQUIRED` according to the failure, and **must** record which check failed.

**FR-SQ-38.** A terminal mismatch **must never** auto-reject or auto-approve. It **must** route to human review with the mismatch stated.

### 7.8.1 Attempt state machine

```
STARTED
   │
   ▼
RESULT_PENDING
   │ result file imported
   ▼
SUBMITTED ──────────────┬──────────────┬─────────────────┐
   │ validation passed  │ validation   │ proctor flag    │
   │ no flag            │ failed       │ raised          │
   ▼                    ▼              ▼                 ▼
APPROVED            REJECTED        FLAGGED        UNDER_REVIEW
   │                                   │                 │
   │                         ┌─────────┴────────┬────────┴──────┐
   │                         ▼                  ▼               ▼
   │                     APPROVED           REJECTED      DISQUALIFIED
   │                         │
   ▼                         ▼
REWARDED ◀───────────────────┘
```

| State | Meaning |
|---|---|
| `STARTED` | Attempt begun at the assigned terminal |
| `RESULT_PENDING` | Participant finished; result file awaited |
| `SUBMITTED` | Result imported, awaiting validation outcome and review |
| `APPROVED` | Cleared for reward |
| `FLAGGED` | A Proctor reported suspicious behaviour; reward withheld |
| `REJECTED` | Validation or review rejected it; no reward |
| `UNDER_REVIEW` | Escalated, awaiting a reviewer decision |
| `DISQUALIFIED` | Review concluded against the participant |
| `REWARDED` | Coins issued (§7.9) |

### 7.8.2 Physical monitoring

**FR-SQ-39.** Proctors and Event Coordinators **must** be able to report observing:

| Observation |
|---|
| Phone usage |
| A second person assisting |
| Participant changing terminals |
| Two participants sharing one terminal |
| Participants swapping seats |
| Outside assistance of any kind |
| Any other suspicious behaviour, as free text |

**FR-SQ-40.** On flagging, the system **must**: set the attempt `FLAGGED`; require a reason; permit optional evidence upload; **withhold any reward**; and route the attempt to the SideQuest Manager or Event Coordinator for review.

**FR-SQ-41.** A reviewer **must** be able to attach: notes, a reason code, evidence, a supporting file, terminal information and observed behaviour.

**FR-SQ-42.** The reviewing SideQuest Manager or Event Coordinator **may**: approve, reject, disqualify, or escalate to Admin.

**FR-SQ-43.** A Proctor **must not** be able to issue or remove coins, directly or indirectly (FR-RBAC-11, §2.3).

### 7.8.3 Unresolved flags

**FR-SQ-44.** An unresolved flagged attempt **must never** be automatically rewarded. There is no timeout that resolves in the participant's favour.

**FR-SQ-45.** Daily settlement (§7.11) **must** be blocked while unresolved flagged attempts exist for that day. The Admin Portal **must** list them.

**FR-SQ-46.** **Admin** **must** be able to **force-settle** an unresolved flagged attempt as approved or denied, with a **mandatory reason** and a full audit record. This is the only mechanism by which a day can close with flags outstanding.

### 7.8.4 Post-reward flags

**FR-SQ-47.** A Proctor **must** be able to report suspicious behaviour **after** coins have been credited.

**FR-SQ-48.** A post-hoc flag **must**:

1. Be recorded as a **post-reward flag** against the attempt
2. Leave the original reward transaction **visible and intact** in the ledger
3. **Not** remove coins automatically
4. Route to the Event Coordinator or Coin Manager as a **reversal request**
5. Require authorised approval before any reversal (FR-LDG-17)
6. On approval, create a **new linked ledger transaction** (§3.3.5)

**FR-SQ-49.** The original transaction **must never** be deleted or edited, whatever the outcome of the review.

> **Why no automatic clawback.** By the time a post-hoc flag is raised the coins may already be spent at a vendor stall. Automatic reversal would either fail or drive the balance negative, and reversing settled coins is above a Proctor's authority by design (§2.3).

## 7.9 Coin reward

**FR-SQ-50.** Where an attempt is approved and **no unresolved flag exists**, the system **must**, in one transaction:

1. Create an immutable ledger entry of type `QUEST_REWARD`
2. Credit the configured reward for that quest and difficulty tier
3. Link the entry to participant, attempt, event, result file and reviewer
4. Assign a unique Transaction ID and idempotency key
5. Set the attempt `REWARDED`

**FR-SQ-51.** The **first approved SideQuest completion** **must** earn the configured **first-completion reward**, **once only per participant for the whole festival** — not once per day. It is paid **in addition to** the tier's own reward, not instead of it. Subsequent rewards follow Admin's configured rules.

> **Worked example.**
> ```
> Difficulty-tier reward:        50 coins
> First SideQuest reward:        25 coins
> ─────────────────────────────────────────
> Total on first completion:     75 coins
> ```
> On that participant's second approved completion, they receive the tier reward alone — 50 coins — because the first-completion reward has already been paid for the festival.

**FR-SQ-51d.** The first-completion reward and the tier reward **must** be written as **two separate ledger entries** sharing one correlation ID, each with its own idempotency key, so that the two components remain separable in the participant's history and in the circulation report (§14.4).

**FR-SQ-51e.** The first-completion reward **must** be issued **exactly once per participant** across the whole festival, enforced by an idempotency key constructed on the participant alone — for example `QUEST_FIRST_COMPLETION:<participant-id>`.

### 7.9.1 What "passing" means

**FR-SQ-51a.** A SideQuest attempt **passes** when it reaches state `APPROVED` and, where Admin has configured a performance threshold for that quest and tier, the result meets it.

**FR-SQ-51b.** Admin and SideQuest Manager **must** be able to configure an **optional performance threshold per quest and tier** — minimum score, minimum speed, minimum accuracy, or any combination. Where no threshold is configured, approval alone constitutes a pass.

**FR-SQ-51c.** A result that fails a configured threshold **must** reach `REJECTED` with the unmet threshold named, and **must** earn no reward. It **must** still count against the participant's daily attempt limit.

> **Builder's call (B-22).** FR-CHL-11 assigned the daily challenge after a participant "completes and passes" their first SideQuest, but no pass criterion existed anywhere and no configuration field held one. Making the threshold optional and per tier means the festival can run with approval-as-pass (the simplest behaviour, and what the acceptance tests assume) and introduce a bar later without a code change.

**FR-SQ-52.** A reward **must not** be issued twice for the same approved attempt. This is enforced by the idempotency key (FR-LDG-5), whose construction **must** make the attempt the uniqueness basis — for example `QUEST_REWARD:attempt:<attempt-id>`.

**FR-SQ-53.** The SideQuest Manager **must not** credit coins directly. Approval is the act; the credit is a consequence executed by the ledger (§2.2.3).

## 7.10 Mystery Quest

**FR-SQ-54.** The Mystery Quest is **part of SideQuest and is in scope for v1.** It is not optional, deferred or a future enhancement. What is configurable is its *content*, not its existence.

**FR-SQ-54a.** The Mystery Quest **must** support its own **difficulty level**, independent of the Typing Quest's tiers — for example Easy, Medium, or Level 2. The level list **must** be Admin-configurable, and each level **must** carry its own coin reward and **may** carry its own attempt limit (FR-SQ-8).

**FR-SQ-55.** Admin and SideQuest Manager **must** be able to configure, **per festival day**:

| Parameter |
|---|
| **Whether it is active that day** |
| Title |
| Description |
| **Difficulty level** |
| Opening and closing times within the day |
| Attempt limit (FR-SQ-8) |
| Eligibility rules |
| **Completion rules** |
| **Evidence requirements** |
| **Verification method** (§7.10.1) |
| Coin reward |

**FR-SQ-55a.** The system **must** support each of the following Mystery Quest activity kinds, because the verification path differs for each:

| Activity kind | How completion is established |
|---|---|
| **Sponsor booth visit** | Staff or vendor confirmation at the booth |
| **Clue-solving task** | Answer submitted in-system and checked against the configured answer |
| **Photo submission** | Participant uploads an image; staff review it |
| **Session attendance** | QR check-in at the session's event registration (§5.7) |
| **Physical activity** | Staff confirmation on the spot |
| **Manual staff verification** | A SideQuest Manager, Event Coordinator or Proctor marks it complete, with a reason |
| **Excel or file-based result submission** | Staff import a result file, as for the Typing Quest (§7.7) |

### 7.10.1 Verification method

**FR-SQ-55b.** Each Mystery Quest configuration **must** declare its verification method: `IN_SYSTEM` (automatic, such as a checked answer), `STAFF_VERIFIED`, or `FILE_IMPORT`.

**FR-SQ-55c.** `IN_SYSTEM` verification **must** still produce an attempt record and **must** still be reversible and auditable like any other attempt. Automatic verification **must not** bypass the ledger or the audit log.

**FR-SQ-55d.** `STAFF_VERIFIED` and `FILE_IMPORT` methods **must** follow the same proctoring, flagging and review rules as the Typing Quest (§7.8), including that a clean result does not override a valid proctor flag (FR-RBAC-12).

**FR-SQ-56.** Coin Manager **may** propose Mystery Quest definitions, and SideQuest Manager **may** create and maintain them. **Admin approval is required before a Mystery Quest configuration becomes active**, as for challenge pools (§8.2).

**FR-SQ-56a.** An unapproved Mystery Quest configuration **must not** be offered to participants, however it is scheduled.

**FR-SQ-56b.** Mystery Quest configurations **must** be versioned, and every attempt **must** record the version in force when it was made (FR-CFG-15), so a later edit cannot change the terms a participant already played under.

**FR-SQ-57.** Mystery Quest attempts **must** use the same attempt state machine (§7.8.1), the same proctoring and review rules where staff verification applies, and the same reward path (§7.9) as the Typing Quest.

**FR-SQ-58.** The Mystery Quest is described to participants as a fresh daily task. The system **must not** reveal a day's Mystery Quest before its configured opening time.

## 7.11 Daily leaderboards and settlement

**FR-SQ-59.** The system **must** maintain a **daily leaderboard** per SideQuest activity and difficulty tier.

**FR-SQ-60.** Each day's leaderboard **must** be **isolated to that day**. Scores **must not** carry forward, and a day's standings **must not** be affected by another day's attempts.

**FR-SQ-61.** Only attempts in state `APPROVED` or `REWARDED` **must** appear on a leaderboard. `FLAGGED`, `UNDER_REVIEW`, `REJECTED` and `DISQUALIFIED` attempts **must** be excluded.

**FR-SQ-62.** Leaderboard ranking **must** use this order:

| Priority | Field | Direction |
|---|---|---|
| 1 | **Accuracy** | Higher ranks first |
| 2 | **Time taken** | Lower ranks first — the tie-breaker |
| 3 | Admin-configured handling | For ties remaining after accuracy and time are equal |

**FR-SQ-62a.** Accuracy **must** be the primary ranking field and time taken **must** be the first tie-breaker. These two are **not** Admin-configurable; they are the defined ranking method.

**FR-SQ-62b.** Admin **must** be able to configure how a tie surviving both is resolved — for example by earlier submission time, by a shared rank, or by a named additional field where the platform supplies one.

**FR-SQ-62c.** Because accuracy and time taken are the ranking basis, both are **minimum required** import fields (FR-SQ-30). A board **must not** be rankable from a file that omits either.

**FR-SQ-63.** A day's leaderboard **must** be settled at end of day. Settlement **must** be blocked while unresolved flags remain for that day (FR-SQ-45).

**FR-SQ-59a.** Leaderboard results **must** be calculable **per festival day**, **per SideQuest activity**, and **per difficulty tier**, in that nesting:

```
Festival Day 1
└── Typing Quest — Easy Tier
    ├── Rank 1 → configured reward
    ├── Rank 2 → configured reward
    └── Rank 3 → configured reward
```

**FR-SQ-63a.** Admin **must** be able to configure, per board:

| Setting | Notes |
|---|---|
| **Prizes enabled** | Whether this board pays at all |
| Board scope | Per tier per day, or one combined board per day |
| **Number of rewarded ranks** | How many places pay (for example top 3) |
| **Reward per rank** | Coins per place |
| **Ranking method** | Fixed: accuracy first, then time taken (FR-SQ-62a). Admin confirms rather than chooses |
| **Tie-breaking method** | How a tie surviving accuracy **and** time is resolved (FR-SQ-62b) |
| Tie handling for a paying rank | `SHARE` — split the rank's reward, rounded up (FR-REG-16); or `DUPLICATE` — each tied participant receives the full rank reward |
| **Minimum participation** | A board pays nothing unless at least *n* approved attempts exist, so a tier with two entrants does not pay a prize for finishing |
| **Settlement time** | When the day's board closes and pays |

**FR-SQ-63b.** Where no reward table is configured for a board, settlement **must** finalise the standings and issue no coins. A leaderboard with no prize is valid.

> **Builder's call (B-25).** FR-SQ-64 referred to "any configured leaderboard rewards" without defining what was configurable, and the multiplier matters: three paying ranks across three tiers across four days is 36 prizes, a materially different coin outflow from one prize a day. The structure above is defined here; the actual numbers are Admin's at runtime.

**FR-SQ-64.** On settlement, the system **must** finalise the standings, issue any configured leaderboard rewards as **`LEADERBOARD_REWARD`** ledger entries, and mark the day closed. A settled day's leaderboard **must** become immutable.

**FR-SQ-64a.** Leaderboard rewards **must** use the dedicated `LEADERBOARD_REWARD` transaction type, not `QUEST_REWARD` and not `WINNER_REWARD`, so that leaderboard payouts are separable from attempt rewards and from event winner rewards in the circulation report (§14.4).

**FR-SQ-64b.** Each `LEADERBOARD_REWARD` entry **must** carry: participant, festival day, activity, tier, rank achieved, the reward configuration version, and an idempotency key constructed on the board and rank — for example `LEADERBOARD_REWARD:board:<board-id>:rank:<n>:<participant-id>`.

**FR-SQ-64c.** Leaderboard rewards **must** be issued **after the day closes and every flagged attempt for that day is resolved or force-settled** (FR-SQ-45, FR-SQ-46). A board **must not** pay while a flagged attempt could still change its standings.

**FR-SQ-65.** Where an attempt is reversed after its day has settled (§7.8.4), the settled leaderboard **must** remain as published, and the correction **must** be recorded as an amendment rather than a silent rewrite of history.

**FR-SQ-66.** Participants **must** be able to view the current day's leaderboard and the settled standings of previous days.

---

# 8. Challenges and Rewards

## 8.1 Purpose

The daily challenge engine assigns each participant a task drawn from an Admin-approved pool, after they have passed their first SideQuest of the day. Challenges drive participants toward registering, attending, paying for activities and visiting sponsor booths.

## 8.2 Challenge pools

**FR-CHL-1.** Challenges **must** be organised into **daily pools**. A pool is the set of challenges eligible for assignment on a given day.

**FR-CHL-2.** **Coin Manager and SideQuest Manager may create and maintain** challenge pools and propose rewards and deadlines.

**FR-CHL-3.** **A pool must be approved by Admin before it is activated.** An unapproved pool **must not** be used for assignment.

**FR-CHL-4.** Pool definitions **must** be versioned. The **pool version** in force at assignment **must** be recorded on every assignment (FR-CFG-15), so a later edit cannot change the terms a participant already accepted.

**FR-CHL-5.** Example pool contents, for illustration only — the actual pool is Admin's to define:

- Register for a workshop
- Attend a scheduled event
- Complete a paid activity
- Submit a required form
- Visit a sponsor booth

## 8.3 Challenge definition

**FR-CHL-6.** Each challenge **must** define:

| Field | Notes |
|---|---|
| Challenge name | |
| Description | Shown to the participant |
| Eligibility | Who may receive it |
| Assignment period | Which day(s) it may be assigned on |
| **Acceptance deadline** | By when it must be accepted |
| **Completion deadline** | By when it must be completed |
| Required event or activity | Reference, where applicable |
| **Payment requirement** | Whether completion requires a confirmed payment |
| **Registration requirement** | Whether completion requires a confirmed registration |
| **Evidence requirement** | Whether completion requires uploaded proof |
| **`is_free`** | Whether this challenge is explicitly free (FR-CHL-7e) |
| **Acceptance fee** | Whole coins debited on acceptance. 0 only where `is_free` is true; no default (§8.4) |
| Reward amount | Coins credited on verified completion |
| Completion verification method | Automatic, staff-verified, or evidence-reviewed |
| Failure conditions | What constitutes failure |

## 8.4 Acceptance fee

**FR-CHL-7.** The acceptance fee **must** be configurable **per challenge or per challenge pool**, as a **whole-coin amount**, through this approval chain:

| Step | Actor |
|---|---|
| 1. Propose the fee | **SideQuest Manager** |
| 2. Approve the challenge pool **and its fees** before activation | **Admin** |

**FR-CHL-7a.** A fee **must not** take effect until Admin has approved the pool it belongs to. Admin approval covers the pool's challenges, their rewards **and** their acceptance fees as one package — approving a pool **must not** leave a fee unapproved.

**FR-CHL-7b.** Changing a fee on an approved pool **must** return that pool to `PENDING_APPROVAL`, because the participant-facing terms have changed.

**FR-CHL-7c.** The acceptance fee **must** be **separate from the final challenge reward**. They are distinct configured values and distinct ledger entries; the fee is never netted against the reward before issue.

**FR-CHL-7d.** The fee **must** be a **whole number of coins**. Fractional fees **must** be rejected at configuration time (FR-LDG-4).

**FR-CHL-7e.** **A zero fee is permitted only where the challenge is explicitly marked free.** Each challenge definition **must** carry an `is_free` flag:

| `is_free` | Fee |
|---|---|
| `true` | Fee **must** be 0. Acceptance debits nothing and writes no `CHALLENGE_ACCEPT_FEE` entry |
| `false` | Fee **must** be a positive whole number of coins. A fee of 0 **must** be rejected at configuration time |

**FR-CHL-7f.** There is **no default fee**. A challenge **must not** reach `APPROVED` unless it either carries `is_free: true`, or carries `is_free: false` with a positive fee. The Admin Portal **must** block approval of a pool containing a challenge that satisfies neither.

> **Why the explicit flag.** A fee silently defaulting to zero is indistinguishable from a fee someone forgot to set. Requiring `is_free` to be stated makes a free challenge a decision on the record, which is what Admin is approving (FR-CHL-7a).

**FR-CHL-8.** Where the fee is non-zero, accepting the challenge **must** debit it as a `CHALLENGE_ACCEPT_FEE` entry, in the same transaction as the acceptance.

**FR-CHL-9.** Where the participant's available balance is below the fee, acceptance **must** be refused (FR-LDG-10).

**FR-CHL-10.** **The acceptance fee is forfeit and is never refunded** in any of these cases:

| The fee is lost when the participant |
|---|
| Rejects the challenge after accepting |
| Misses the acceptance deadline |
| Misses the completion deadline |
| Fails the challenge |
| Does not complete a required registration |
| Does not complete a required payment (§8.6) |

**FR-CHL-10a.** The participant receives the final challenge reward **only after every configured requirement is verified** (FR-CHL-24). Accepting and paying the fee buys the attempt, not the reward.

> **Recorded change and rationale.** SQCE v1.1 fixed this at 5 coins debited on acceptance against a 50-coin completion reward — net +45 on success, −5 on failure. That fee existed to make acceptance carry a cost, so participants did not accept everything and abandon it. Making it configurable preserves the option: the festival can open with the fee at 0 and raise it if accept-and-abandon becomes a problem. Admin and SideQuest Manager decide.

## 8.5 Assignment

**FR-CHL-11.** A challenge **must** be assigned to a participant **after they complete and pass their first SideQuest of the day** (§7.9.1).

**FR-CHL-11a.** Assignment **must** be triggered **only once the attempt has been approved by human review** and reached state `APPROVED` (§7.8). It **must not** be triggered on raw file import, nor on validation passing, nor at any point before a reviewer has decided.

**FR-CHL-11b.** The governing sequence is:

```
Excel upload
   → validation (§7.8)
   → human review
   → SideQuest APPROVED
   → first-completion and tier rewards credited (§7.9)
   → daily challenge randomly assigned (§8.5)
```

**FR-CHL-11c.** Because approval may occur well after the attempt, challenge deadlines **must** be stored as absolute timestamps computed **relative to the moment of assignment**, from Admin-configured offsets per challenge (for example: accept within 2 hours, complete within 6 hours).

**FR-CHL-11d.** An Admin-configured offset **must** be able to extend beyond the end of the festival day on which the attempt was made, where the configuration permits it. A late approval **must not** produce a challenge whose deadline has already passed at the moment of assignment.

**FR-CHL-11e.** Where a configured offset would extend beyond the **end of the festival**, the deadline **must** be clamped to the festival end. Where clamping would leave less than an Admin-configurable minimum usable window, the challenge **must not** be assigned at all, and the attempt's reward **must** still be paid.

> **Recorded reversal.** An earlier draft of this document (B-23) triggered assignment on clean import so that the common path was instant. That is **overruled**: assignment waits for review approval. The failure mode it was guarding against — a late approval producing an already-expired challenge — is handled instead by FR-CHL-11c to FR-CHL-11e, which make every deadline relative to assignment and refuse to assign a challenge that cannot be completed.

**FR-CHL-12.** The system **must** select **one** challenge **at random** from the active, approved daily pool, filtered to those the participant is eligible for and has not already been assigned.

**FR-CHL-13.** The system **must** record, on assignment: the pool version, the random selection, the assignment timestamp, and the challenge's full terms as they stood.

**FR-CHL-14.** **One challenge per participant per day.** A participant who completes their daily challenge **must not** receive another that day. Admin **must** be able to configure a higher per-day allowance.

**FR-CHL-15.** The participant **must** receive the challenge with its description, requirements, acceptance deadline and completion deadline.

## 8.6 Acceptance, rejection and completion

```
ASSIGNED
   │
   ├── participant rejects ──▶ REJECTED  (final — never reassigned)
   │
   ├── acceptance deadline passes ──▶ EXPIRED
   │
   └── participant accepts
            │ acceptance fee debited if non-zero
            ▼
        ACCEPTED
            │
   ┌────────┴─────────┐
   │ payment required │ no payment required
   ▼                  ▼
PAYMENT_PENDING   COMPLETION_PENDING
   │ webhook              │
   ▼ confirmed            │
PAYMENT_CONFIRMED ───────▶│
                          │
              ┌───────────┼────────────┐
              ▼           ▼            ▼
          COMPLETED    FAILED     UNDER_REVIEW
              │                        │
              ▼                   ┌────┴─────┐
          REWARDED                ▼          ▼
                              COMPLETED   FAILED
```

**FR-CHL-16.** The participant **may** accept or reject an assigned challenge.

**FR-CHL-17.** **Rejection is final for that challenge instance.** A rejected challenge **must not** be reassigned to that participant, and **must not** be replaced with another that day.

**FR-CHL-18.** **Accepting a challenge does not earn coins.** Acceptance only begins it.

**FR-CHL-19.** Where the challenge requires registration or payment, the participant **must** complete those requirements **before the completion deadline**.

**FR-CHL-20.** **Payment satisfying a challenge must be webhook-confirmed before the deadline** (FR-PAY-5). A client-side payment success page **must not** satisfy it. Late, failed, cancelled, expired or unverified payment means the challenge **fails** and **no reward is issued**.

> **Worked example.** A challenge requires registering and paying for an event by 09:00.
> - Acceptance must occur before 09:00
> - Registration must be completed before 09:00
> - Payment must be **gateway-confirmed** before 09:00
> - A browser showing "payment successful" at 08:59 with the webhook arriving at 09:02 is a **failure**
> - No challenge reward is issued

**FR-CHL-21.** A successful payment satisfying a challenge **must** be linked to both the participant and the challenge assignment. **Duplicate payment callbacks must not create duplicate rewards** (FR-PAY-7).

**FR-CHL-22.** Where the challenge requires evidence, the participant **must** upload it before the completion deadline, and it **must** be reviewed by a SideQuest Manager or Event Coordinator before the reward issues.

**FR-CHL-23.** A challenge whose completion deadline passes without all conditions verified **must** become `FAILED`. No reward issues, and the acceptance fee is not returned.

## 8.7 Challenge reward

**FR-CHL-24.** A challenge reward **must** issue **only when every configured condition is verified**.

**FR-CHL-25.** The reward transaction **must** include:

| Field |
|---|
| Participant ID |
| Challenge ID |
| **Challenge configuration version** |
| Assignment ID |
| Completion evidence reference |
| Verification actor (staff ID, or `SYSTEM` for automatic verification) |
| Timestamp |
| Unique Transaction ID |
| **Idempotency key** |

**FR-CHL-26.** A completed challenge **must** be rewarded **exactly once**. Enforced by idempotency key, constructed on the assignment — `CHALLENGE_REWARD:assignment:<assignment-id>`.

**FR-CHL-27.** A `REJECTED`, `EXPIRED` or `FAILED` challenge **must never** later be rewarded, whatever subsequent state changes occur.

**FR-CHL-28.** Challenge rewards **must** be reversible by the same mechanism as any other coin movement — appended linked reversal with authorised approval (§3.3.6). Never by deletion.

---

# 9. Predictions

## 9.1 Carried forward unchanged

**FR-PRD-1.** The prediction mechanism specified in *Event Coin & Gamification System SRS v1.1* is **carried forward into this document unchanged in substance**. It is restated here for completeness and to bind it to the shared rules of §3.

Predictions let participants stake coins on the outcome of festival events. Staking uses the hold pattern (§3.3.7): coins leave the available balance when staked, and are either lost, returned, or returned with a bonus on settlement.

## 9.2 Markets

**FR-PRD-2.** Admin **must** be able to create a **prediction market** against an event, defining:

| Field |
|---|
| Event reference |
| Question / market description |
| Available outcomes (two or more) |
| Minimum stake (coins) |
| Maximum stake per participant (coins) |
| **Bonus multiplier or payout basis per outcome** |
| Opens at |
| **Closes at** — must be before the event's result is known |
| Eligibility rules |

**FR-PRD-3.** **Only Admin** **must** be able to set or change a prediction bonus. Coin Manager **may** propose changes but **must not** apply them without Admin approval (§2.2.2).

**FR-PRD-4.** A market's bonus basis, once a stake has been placed against it, **must not** be changed. A participant's payout terms are fixed at the moment they stake (FR-CFG-14, FR-CFG-15).

## 9.3 Market lifecycle

```
DRAFT ──▶ OPEN ──▶ CLOSED ──▶ SETTLED
                      │
                      └──────▶ VOIDED
```

| State | Meaning |
|---|---|
| `DRAFT` | Being configured; not visible to participants |
| `OPEN` | Accepting stakes |
| `CLOSED` | No further stakes; awaiting the event result |
| `SETTLED` | Outcome declared; all stakes resolved |
| `VOIDED` | Market cancelled; **all stakes returned in full** |

**FR-PRD-5.** A market **must** close automatically at its configured close time, and in any case **must** be closed before the event it concerns reaches `RESULTS_PENDING`.

**FR-PRD-6.** A market **must not** be settled before the underlying event reaches `ADMIN_FINALIZED` (§5.9). Predictions settle from finalised results, never from provisional ones.

**FR-PRD-7.** Admin **must** be able to **void** a market — because the event was cancelled, the outcome was ambiguous, or the market was misconfigured. Voiding **must** return every stake in full as `PREDICTION_RETURN`, with no bonus and no loss.

## 9.4 Placing a stake

**FR-PRD-8.** A participant **must** be able to stake coins on one outcome of an `OPEN` market, within the configured minimum and maximum.

**FR-PRD-9.** Placing a stake **must** write a `PREDICTION_HOLD` entry debiting the stake from available balance, in the same transaction as the stake record.

**FR-PRD-10.** A stake **must** be refused where the participant's available balance (confirmed minus active holds, FR-LDG-11) is below the stake amount.

**FR-PRD-11.** The per-participant maximum **must** be enforced as a **total across all stakes by that participant on that market**, not per individual stake.

**FR-PRD-12.** A participant **must not** stake on more than one outcome of the same market, unless Admin has configured the market to permit it.

**FR-PRD-13.** **A stake cannot be withdrawn or amended once placed.** It resolves only at settlement or void.

**FR-PRD-14.** A participant **must not** be able to stake on a market concerning an event in which they are a registered participant, where Admin has set that restriction on the market. Admin **must** be able to configure this per market; the recommended default is to prohibit it.

## 9.5 Settlement

**FR-PRD-15.** On settlement Admin declares the winning outcome. The system **must** then, per stake, in one transaction per participant:

| Participant staked | Ledger entries written |
|---|---|
| The winning outcome | `PREDICTION_RETURN` for the stake, plus `PREDICTION_BONUS` for the winnings above the stake |
| A losing outcome | `PREDICTION_LOSS` settling the hold; the coins are forfeit |
| On a voided market | `PREDICTION_RETURN` for the full stake; no bonus, no loss |

**FR-PRD-16.** Every settlement entry **must** carry a `linked_transaction_id` pointing at the `PREDICTION_HOLD` it resolves, and the market's bonus basis version.

**FR-PRD-17.** Bonus amounts **must** be whole coins. Where the payout calculation yields a fraction, it **must** be rounded **up**, consistent with FR-REG-16.

**FR-PRD-18.** Settlement **must** be idempotent. Re-running settlement for an already-settled market **must** change no balance.

**FR-PRD-19.** Every `PREDICTION_HOLD` **must** reach a terminal state — loss on settlement, or return on a winning outcome or a void. Prediction holds **must not** expire on a timer (FR-LDG-19). The system **must** report any hold that has not reached a terminal state (§14.4).

**FR-PRD-20.** A settlement **must** be reversible only by Admin, with a mandatory reason, by appending linked reversal entries. Original settlement entries **must** remain intact.

## 9.6 Participant visibility

**FR-PRD-21.** A participant **must** be able to see: open markets they are eligible for, their own active stakes with amounts and chosen outcomes, their settled stakes with outcomes and payouts, and their full prediction history.

**FR-PRD-22.** A participant **must not** be able to see other participants' individual stakes. Admin **may** configure a market to display aggregate totals per outcome.
---

# 10. Coin Top-ups and Expiry

## 10.1 Conversion rate

**FR-TOP-1.** The rupee-to-coin conversion rate **must** be an Admin-configurable setting of the form **"₹1 = ___ coins"**. 

**FR-TOP-2.** This specification deliberately **does not fix the rate**. The field is left blank and Admin enters the value before top-ups open.

**FR-TOP-3.** The system **must** refuse to open top-ups while the conversion rate is unset.

**FR-TOP-4.** Changing the rate **must not** revalue coins already issued (FR-CFG-14). Every top-up record **must** store the rate in force when it was made (FR-CFG-15).

## 10.2 Purchasing coins

**FR-TOP-5.** A participant with an `ACTIVE` account **must** be able to purchase coins with real money through the payment gateway, as its own payment flow (FR-PAY-2).

**FR-TOP-6.** Admin **must** be able to configure a **minimum top-up amount** and a **maximum total top-up per participant**, both defaulting to no limit.

> **Note.** A per-participant cap is worth setting. It limits fraud exposure and bounds the size of the coin float the festival is carrying.

### 10.2.1 Top-ups against available stock

A participant pays real money for coins; redemption is blocked at zero stock (FR-RDM-20); and coins are non-refundable and cease to be spendable at the Admin-configured expiry (FR-TOP-19). Nothing otherwise ties the volume of coins sold to the volume of goods available to spend them on.

**FR-TOP-6a.** The dashboard **must** report **coins in circulation against the coin value of remaining inventory** (§14.4), so organisers can see whether outstanding coins are still spendable.

**FR-TOP-6b.** Admin **must** be able to set a **stock-aware top-up guard**: a threshold at which top-ups close automatically because the coin value of remaining inventory has fallen below outstanding coins in circulation by a configured margin. The guard **must** default to **off**.

**FR-TOP-6c.** Admin **must** be able to close top-ups manually at any time, independently of the guard.

> **Builder's call (B-26).** This is a reporting-and-switch solution, not an allocation system. Reserving stock against purchased coins would mean tracking which coins are backed by which goods, which contradicts FR-TOP-26's single-pool model. The figure plus a switch lets organisers notice and act, which is proportionate for a three-to-four-day festival, and the guard is off by default so it changes nothing unless deliberately enabled.

**FR-TOP-7.** The top-up flow **must** be:

```
Participant requests top-up of ₹N
          │
          ▼
  Coins computed at the configured rate, shown before payment
          │
          ▼
  TOPUP_PENDING recorded  ──  no balance effect
          │
          ▼
  Gateway payment initiated
          │
          ▼
  ┌───────────────────────────────┐
  │ Verified webhook: SUCCESS     │──▶ TOPUP_CREDIT written, coins available
  ├───────────────────────────────┤
  │ FAILED / CANCELLED / EXPIRED  │──▶ no credit; TOPUP_PENDING closed unfulfilled
  └───────────────────────────────┘
```

**FR-TOP-8.** `TOPUP_PENDING` **must** have **no effect on the participant's balance**. It records the intent only.

**FR-TOP-9.** Coins **must** be credited **only** on a signature-verified webhook reporting `SUCCESS` (FR-PAY-5, FR-PAY-6).

**FR-TOP-10.** Top-up webhook processing **must** be idempotent. A retried webhook **must not** credit coins twice (FR-PAY-7).

**FR-TOP-11.** The coin amount credited **must** be computed from the rate stored on the `TOPUP_PENDING` record, not from the rate current at the time the webhook arrives. A rate change between initiation and confirmation **must not** alter what the participant receives.

**FR-TOP-12.** The participant **must** receive an email confirmation of every successful top-up, stating the amount paid, the coins credited, the rate applied, and the Transaction ID.

## 10.3 No refunds

**FR-TOP-13.** **Top-ups are non-refundable.** There is no participant-initiated refund path, and the system **must not** provide one.

**FR-TOP-14.** A participant **must not** be able to convert coins back into money, in whole or in part, whether the coins were purchased or earned.

**FR-TOP-15.** `TOPUP_REVERSAL` **must** exist only for gateway-side exceptions handled by Coin Manager or Admin — a duplicate charge, a gateway-initiated chargeback, or a payment the gateway later reverses. It **must** require authorised approval (FR-LDG-17) and **must not** be available as a participant-facing action.

**FR-TOP-16.** A `TOPUP_REVERSAL` **must not** drive the balance negative (FR-LDG-10). Where the coins have already been spent, the shortfall **must** be recorded on the reversal and reported in reconciliation (§14.5).

## 10.4 Expiry

**FR-TOP-17.** Coin expiry **must** be governed **solely by an Admin-configured expiry timestamp**. 

**FR-TOP-18.** Expiry **must** be applied by a scheduled job writing `EXPIRY` ledger entries at that timestamp. Expired coins **must not** silently vanish — every expiry is a ledger entry like any other movement.

**FR-TOP-19.** **Coins must not expire merely because the festival's end date has passed.** The system **must not** void coins, refuse spending, or treat a balance as worthless on the basis of the festival calendar alone. Coins remain spendable until the configured expiry timestamp is reached.

**FR-TOP-19a.** Where Admin wants coins to stop being spendable at the close of the festival, Admin **must** achieve that by **setting the expiry timestamp to that moment**. That is a deliberate configuration act, not a default.

**FR-TOP-19b.** Where **no** expiry timestamp is configured, coins **must** remain spendable indefinitely. The Admin Portal **must** warn that no expiry is set.

**FR-TOP-19c.** Once the configured expiry has passed, the system **must** refuse all redemptions, all prediction stakes and all other coin spending, with `COIN_SPENDING_CLOSED`.

> **Recorded reversal.** An earlier draft made coins valueless automatically at festival end regardless of configuration. That is **overruled**: the expiry timestamp is the single mechanism, and the festival calendar has no implicit effect on coin validity. This matters operationally — a stall running late on the final evening, or a dispute resolved the following morning, no longer requires a configuration change to settle.

**FR-TOP-20.** **Only Admin** **must** be able to set, change, extend or apply an expiry. Specifically, Admin **must** be able to:

| Admin expiry capability |
|---|
| Set the expiry timestamp |
| Change the expiry timestamp |
| **Extend** the expiry, including after it has been announced |
| Apply an expiry policy to a **campaign or coin group** rather than globally |

**FR-TOP-20a.** Coin Manager **must not** be able to set, change or extend any expiry (§2.2.2).

**FR-TOP-20b.** Every expiry configuration change **must** be audited with before and after values, the acting Admin and a mandatory reason, because it changes the value of coins participants already hold.

**FR-TOP-20c.** An **extension** **must** be applied before the expiry job has run. Where coins have already been expired by a run, restoring them **must** be done by appending compensating credit entries with a mandatory reason (§3.3.5), never by deleting the `EXPIRY` entries.

**FR-TOP-21.** A participant **must** be able to see their balance and, where an expiry timestamp is configured, when it applies.

### 10.4.1 Disclosure at the point of purchase

**FR-TOP-22.** The top-up screen and the top-up confirmation email **must** both state, in plain language, that:

- Coins are valid **until the stated expiry**, and have **no value afterwards** — the screen **must** show the configured expiry timestamp where one is set, and say that an expiry may be set where one is not
- Top-ups are **non-refundable**
- Coins **cannot** be converted back into money
- Redemption is **subject to availability** — items may run out of stock (FR-RDM-20)

**FR-TOP-23.** The participant **must** acknowledge these terms before the payment is initiated.

> **Why this is a requirement and not a nicety.** Participants pay real money for these coins, there is no refund path, and the balance stops being spendable at whatever expiry Admin sets (FR-TOP-19). Those terms are entirely reasonable — this is how event currencies work — but they are only defensible if they were disclosed before the money changed hands. Undisclosed, they become a dispute the festival has nothing to point at; disclosed, they are a term the participant accepted. The requirement costs one paragraph of UI text and protects the organisers more than anyone.

## 10.5 Earned versus purchased coins

**FR-TOP-24.** The ledger **must** distinguish coins credited by purchase (`TOPUP_CREDIT`) from coins credited by earning (all reward types), through the transaction type already recorded on every entry.

**FR-TOP-25.** Reconciliation **must** report purchased and earned coins separately (§14.4), because purchased coins correspond to real money received and earned coins do not.

**FR-TOP-26.** Spending **must not** distinguish between purchased and earned coins. The balance is a single pool; the system does not track which specific coins are being spent.

---

# 11. Redemption and Vendor Portal

## 11.1 What vendors are

**FR-RDM-1.** Vendors at Techfiesta '26 are **the volunteer team running stalls**. They distribute merchandise, swag, food coupons and other goods, as rewards that make the festival more engaging. 

**FR-RDM-2.** **No real money flows to vendors.** The festival does not pay stalls for coins redeemed at them. `VENDOR_SETTLEMENT` (§11.6) is therefore an **internal reconciliation and inventory record**, not a payout obligation.

> **Consequence, recorded deliberately.** Because the coin economy has no external payout, the coin float is not a financial liability. Reconciliation exists to explain where coins went and what stock left the stalls — an inventory and integrity concern, not an accounts-payable one.

## 11.2 Vendor accounts

**FR-RDM-3.** A **Vendor account represents a stall, not a person.** It owns the stall's redemption QR code and its assigned inventory.

**FR-RDM-4.** Vendor accounts **must** be created by Admin only (FR-RBAC-7).

**FR-RDM-5.** Whichever Volunteers are on shift operate the stall through its Vendor account. The system **must** record, on every redemption, the Vendor account and — where the operating staff member is separately signed in — their identity too.

**FR-RDM-6.** Admin **must** be able to configure, per vendor: stall name, location, operating hours, assigned inventory items, and active/suspended status.

**FR-RDM-7.** A suspended Vendor account **must** be unable to accept redemptions, and its QR **must** stop working immediately.

## 11.3 The redemption QR model

**FR-RDM-8.** **The QR code belongs to the vendor, and the participant scans it.** The reverse — a vendor scanning a participant's code — **must not** be implemented for redemption.

> **Rationale, carried forward from the Event Coin SRS.** Vendor-owned QR means the participant's device initiates the debit from their own authenticated session. A stall operator never handles the participant's account, never needs their credentials, and cannot initiate a debit the participant did not approve. A stall needs only to display a printed code.

**FR-RDM-9.** A vendor's QR **must** encode an opaque signed token identifying the stall. It **must not** encode an amount.

**FR-RDM-10.** Admin **must** be able to rotate a vendor's QR token, invalidating the previous one, in case a printed code is copied or misused.

## 11.4 The redemption flow

```
Participant scans the stall's QR
            │
            ▼
   Stall and its available items shown to the participant
            │
            ▼
   Participant selects an item (price in coins) and confirms
            │
            ▼
   ┌─────────────────────────────────────────────┐
   │ Balance and inventory checked, both locked   │
   │ REDEMPTION_HOLD written                      │
   │ A short-lived redemption code is shown       │
   └──────────────────┬──────────────────────────┘
                      │
          ┌───────────┴────────────┐
          ▼                        ▼
  Stall confirms handover    Hold expires / cancelled
          │                        │
          ▼                        ▼
  REDEMPTION_DEBIT          REDEMPTION_HOLD released
  Inventory decremented     Inventory returned
  VENDOR_SETTLEMENT         No coins moved
  entry recorded
```

**FR-RDM-11.** On the participant confirming an item, the system **must**, in one transaction: verify available balance (FR-LDG-11), verify inventory stock, write a `REDEMPTION_HOLD`, and provisionally decrement stock.

**FR-RDM-12.** The redemption **must** be refused where the available balance is insufficient, where the item is out of stock, where the vendor is suspended, or where the **configured coin expiry has passed** (FR-TOP-19c). The festival's end date alone **must not** refuse a redemption.

**FR-RDM-12a.** Handover **must** be confirmed by the stall operator **entering the participant's short-lived redemption code** into the vendor portal. The portal **must** then display the participant's name and the item before the operator confirms.

**FR-RDM-12b.** The redemption code **must** be short enough to read aloud and type (6 alphanumeric characters is sufficient), **must** be unique among active holds, **must** expire with its hold, and **must not** be reusable once confirmed.

**FR-RDM-12c.** The vendor portal **must also** show a live list of the stall's pending holds, so an operator can confirm by selection where reading a code is impractical. Selection and code entry **must** be equivalent in effect and both **must** be audited with the operating staff member's identity.

**FR-RDM-12d.** Where the stall device is signed in as the **Vendor (stall) account**, the operating Volunteer **should** additionally identify themselves at the start of a shift, so FR-RDM-5's operator attribution is meaningful. Where no individual is identified, the Vendor account alone is recorded.

> **Builder's call (B-27).** Code entry is the primary mechanism because it needs no camera, no real-time push to the stall device, and no disambiguation when two participants hold the same item. The pending-holds list is the fallback rather than the default for the opposite reasons.

**FR-RDM-13.** On confirmation of handover by the stall, the system **must**, in one transaction: write a `REDEMPTION_DEBIT` settling the hold, confirm the inventory decrement, and record a `VENDOR_SETTLEMENT` entry attributing the redemption to the stall.

**FR-RDM-14.** A hold not confirmed within its configured expiry **must** be released automatically, returning both the coins to available balance and the stock to inventory (FR-LDG-19).

**FR-RDM-15.** A participant **must** be able to cancel an unconfirmed redemption, releasing the hold and the stock.

**FR-RDM-16.** Redemption **must** be idempotent per hold. A retried confirmation **must not** debit twice or decrement stock twice.

**FR-RDM-17.** The vendor-side view **must** show the participant's name and the item redeemed, and **must not** show the participant's balance, coin history, contact details or any other profile data (NFR-PRIV-1).

## 11.5 Inventory

**FR-RDM-18.** The system **must** track **stock per item**. Coin Manager owns inventory (§2.2.2); Admin may also manage it.

**FR-RDM-19.** Each inventory item **must** carry: name, description, category (merchandise, swag, food coupon, other), **price in coins**, total stock, stock remaining, and the vendors it is assigned to.

**FR-RDM-20.** **Redemption must be blocked when stock reaches zero.** A stall **must not** be able to redeem fifty t-shirts when thirty exist.

**FR-RDM-21.** Stock **must** be decremented inside the redemption transaction with a lock on the item, so two concurrent redemptions cannot both take the last unit.

**FR-RDM-22.** Coin Manager and Admin **must** be able to adjust stock — restocking, correcting a miscount, writing off damage — with a **mandatory reason**, and every adjustment **must** be audited.

**FR-RDM-23.** The same item **may** be assigned to several vendors. Admin **must** be able to configure whether stock is shared platform-wide or allocated per stall.

**FR-RDM-24.** Admin and Coin Manager **must** be able to see live stock levels across all items and stalls, with low-stock warnings at an Admin-configurable threshold.

## 11.6 Vendor settlement and reporting

**FR-RDM-25.** `VENDOR_SETTLEMENT` entries **must** record, per stall: redemptions completed, coins redeemed, and items dispensed by type.

**FR-RDM-26.** A Vendor account **must** be able to view **its own** settlement report: its redemption count, coins redeemed, items dispensed, and stock remaining. It **must not** see other stalls' figures.

**FR-RDM-27.** Coin Manager and Admin **must** be able to view settlement across all stalls, and to reconcile coins redeemed against stock dispensed (§14.5). A divergence between the two — coins debited without stock leaving, or stock gone without coins debited — is the signal that something went wrong at a stall.

**FR-RDM-28.** Admin **must** be able to export vendor settlement and inventory reports.

---

# 12. Accommodation

## 12.1 Scope

Students from other colleges attend Techfiesta '26 and need hostel accommodation. The system collects and prices applications, takes payment, and produces an export for the hostel warden.

**FR-ACM-1.** The system **must not** assign rooms. Room allocation is performed by the hostel warden, outside the system, from the exported data.

> **Recorded decision.** In-system room assignment was considered and declined. A spreadsheet handed to the warden after payment confirmation is sufficient and avoids building a room-inventory system that would duplicate what the hostel office already does.

## 12.2 Group applications

**FR-ACM-2.** An accommodation application **must** support **1 to 4 people**. A single participant applying alone is permitted; so is a group of two, three or four applying together.

**FR-ACM-3.** One participant submits the application as the **applicant**, naming the others. The applicant pays for the whole group.

**FR-ACM-4.** Every person named on an application **must** be linked to an `ACTIVE` platform account, identified by **SAP ID or Unique User ID** — consistent with the team rule (FR-TEAM-22). Name-only occupants are not permitted, because the warden needs verified identities and the festival needs to know who is on campus.

**FR-ACM-5.** A participant **must not** appear on more than one accommodation application. The system **must** reject an application naming someone already accommodated.

## 12.3 Gender

**FR-ACM-6.** The application **must** collect **gender for every person** named on it.

**FR-ACM-7.** **An accommodation group must be single-gender.** The system **must** reject an application mixing genders within one group.

> **Rationale.** NMIMS hostels are gender-segregated and the warden allocates by block. A mixed group cannot be housed together, so accepting one would create work for the warden rather than saving it. Mixed groups travelling together simply submit one application per gender.

**FR-ACM-8.** Where gender was not captured at signup, the system **must** collect it on the accommodation form, and **must** store it against the participant's profile for reuse (FR-TEAM-3, FR-TEAM-9).

**FR-ACM-9.** Gender **must** be treated as restricted personal data, visible only to Admin and to the warden export (NFR-PRIV-1).

## 12.4 Configuration

**FR-ACM-10.** Admin **must** be able to configure:

| Setting |
|---|
| Whether accommodation applications are open |
| **Charge per person** |
| **Which nights are covered**, derived from or set against the festival calendar |
| Application opening and closing dates |
| Total accommodation capacity, if capped |
| Eligibility — recommended default: external participants only |
| Any instructions or rules shown on the form |

**FR-ACM-11.** Admin **must** be able to configure whether NMIMS participants may apply. The recommended default is **external participants only**, since local students are not normally housed.

**FR-ACM-12.** The total charge **must** be computed as **charge per person × number of people**, flat for the whole covered period, and **must** be shown before payment.

**FR-ACM-12a.** The charge is **flat regardless of how many of the covered nights a person actually stays.** An applicant **must not** be able to select a subset of nights and pay less.

**FR-ACM-12b.** Arrival and departure dates **must** still be collected, because the warden needs them for planning, and **must** be validated to fall within the configured covered period. They do not affect the charge.

**FR-ACM-12c.** The form **must** state that the charge covers the configured period in full and is not pro-rated.

> **Builder's call (B-30).** FR-ACM-13 collected arrival and departure dates while FR-ACM-12 charged a flat per-person rate, leaving it ambiguous whether a two-night stay cost less than three. Flat pricing is chosen because the hostel allocates a bed for the period whether or not it is occupied, and pro-rating would require the warden export to carry per-person pricing.

**FR-ACM-12d.** Where Admin has set a capacity limit, it **must** be **hard-enforced at submission**, with a provisional hold on places while payment is pending, expiring on the same basis as event capacity (FR-REG-13). An application **must not** be accepted for payment once capacity is exhausted.

> **Builder's call (B-31).** FR-ACM-16 allowed Admin to reject an application *after* payment when capacity ran out, with refunds handled by hand. Taking real money for a bed that does not exist and then refunding it manually is the worst available outcome; enforcing the cap at submission costs the same provisional-hold logic already specified for events.

## 12.5 Application flow

```
Applicant completes form
  ├── 1 to 4 people, each by SAP ID / Unique User ID
  ├── gender per person (single-gender enforced)
  └── arrival and departure dates
          │
          ▼
    SUBMITTED  ──  total charge computed
          │
          ▼
  PENDING_PAYMENT
          │ verified webhook: SUCCESS
          ▼
       PAID
          │ Admin review (where configured)
          ▼
     CONFIRMED  ──  included in the warden export
          │
          ▼
  (festival) ──▶ COMPLETED
```

| State | Meaning |
|---|---|
| `SUBMITTED` | Form completed, charge computed, payment not yet made |
| `PENDING_PAYMENT` | Gateway payment initiated |
| `PAID` | Payment webhook-confirmed |
| `CONFIRMED` | Accepted and included in the export |
| `REJECTED` | Admin declined, with reason |
| `COMPLETED` | Festival over |

**FR-ACM-13.** The application **must** collect: each person's identity key, name (resolved from their account), gender, college, mobile number, arrival date and departure date.

**FR-ACM-14.** Accommodation payment **must** be its own real-money flow (FR-PAY-2), with its own payment records and reconciliation, never mixed with registration fees or top-ups.

**FR-ACM-15.** An application **must** reach `CONFIRMED` only on a verified payment webhook (FR-PAY-5).

**FR-ACM-16.** Admin **must** be able to review and reject an application after payment, with a mandatory reason — for example where an uploaded ID proves invalid or eligibility was misstated. **Capacity exhaustion must not be such a reason**, because capacity is hard-enforced at submission (FR-ACM-12d). Rejection **must** notify the applicant by email, **must not** promise a refund, and **must not** trigger any refund (§12.6).

**FR-ACM-17.** The applicant and every named occupant **must** receive email confirmation on `CONFIRMED`, stating the nights covered, the amount paid and the group members.

## 12.6 No refunds

**FR-ACM-18.** **Accommodation payments are non-refundable, both inside and outside the system.** No participant-initiated cancellation or refund path is provided, and none is to be offered offline on the system's behalf.

**FR-ACM-19.** Where Admin rejects a paid application, the system **must**:

1. Record the rejection and its mandatory reason
2. Notify the applicant by email
3. **Not promise a refund** — no notification, screen or email template **must** state or imply that money will be returned
4. **Not process a refund** through the platform

**FR-ACM-19a.** The system **must not** contain an automated gateway-refund path for accommodation. No endpoint, job, admin action or template **must** be capable of initiating one.

## 12.7 Warden export

**FR-ACM-20.** Admin **must** be able to export all `CONFIRMED` accommodation applications as a **spreadsheet (Excel)** for the hostel warden.

**FR-ACM-21.** The export **must** contain one row per person, with:

| Column |
|---|
| Application ID |
| Group number |
| Participant name |
| Unique User ID |
| **Gender** |
| College / institution |
| Mobile number |
| Email |
| Arrival date |
| Departure date |
| Nights |
| Amount paid (per group, on the applicant's row) |
| Payment Transaction ID |
| Applicant / group leader flag |

**FR-ACM-22.** The export **must** be sortable and groupable by gender and by group, since that is how the warden allocates.

**FR-ACM-23.** Each export **must** be timestamped and audited, recording who generated it and when, because it contains personal data leaving the system.

**FR-ACM-24.** The export **must** include only `CONFIRMED` applications. Unpaid and rejected applications **must** be excluded.

**FR-ACM-25.** Admin **must** be able to regenerate the export at any time, and **must** be able to export a **delta** — applications confirmed since a given date — so the warden can be sent incremental updates rather than a full list each time.

---

# 13. Sponsors, Speakers, Announcements and FAQ

## 13.1 The content boundary

Team A's site currently hardcodes all content in `src/data/events.js`, `src/data/fest.js`, `src/data/faq.js`, and in the `Sponsors.jsx` and `About.jsx` pages. Changing an event time or adding a sponsor requires a code edit and a redeploy — unworkable during a live festival.

**FR-CNT-1.** The system **must** be the source of truth for all content that changes, and **must** expose it through read-only public APIs (§15.3) that Team A's frontend fetches.

**FR-CNT-2.** The boundary **must** be as follows:

| Content | Owner |
|---|---|
| Events, games, all event configuration, schedules, venues | **Admin Portal → API** |
| Festival info: name, edition, theme, dates, day labels, provisional flag, contact email, socials, campus list | **Admin Portal → API** |
| Announcements | **Admin Portal → API** |
| Sponsors: name, tier, logo, link | **Admin Portal → API** |
| Speakers and judges: profile, session | **Admin Portal → API** |
| FAQ: question, answer, search keywords | **Admin Portal → API** |
| About page narrative, organising-club blurbs | **Team A, hardcoded** |
| Illustrations, 3D scene, paradox names, one-line hooks, art keys, short titles | **Team A, hardcoded** |

**FR-CNT-3.** Static editorial text that never changes during the festival — the About page story, club descriptions — **must not** require an Admin CRUD screen. Building configuration for content written once is wasted work.

## 13.2 Festival information

**FR-CNT-4.** Admin **must** be able to configure and publish: festival name, edition, theme, tagline, former name, host, city, contact email, social links, and the campus list.

**FR-CNT-5.** The festival info API **must** return dates as unannounced until Admin sets them (FR-SYS-6), so that Team A's countdown, calendar export and day labels activate automatically rather than needing a code change.

## 13.3 Announcements

**FR-CNT-6.** Admin **must** be able to publish announcements — schedule updates, venue changes, emergency notices.

**FR-CNT-7.** An announcement **must** carry: title, body, severity (`INFO`, `IMPORTANT`, `URGENT`), optional event scope, publish timestamp, optional expiry timestamp, and pinned flag.

**FR-CNT-8.** Announcements **must** be deliverable by:

1. **Public API** — so Team A can display them on the site
2. **Participant dashboard**
3. **Email** — where Admin marks the announcement for email delivery

**FR-CNT-9.** Where an announcement is scoped to an event, email delivery **must** go only to participants with a `CONFIRMED` registration for that event.

**FR-CNT-10.** Admin **must** be able to edit and unpublish an announcement. Edits and unpublishing **must** be audited; email already sent cannot be recalled, and the system **must** make that clear before sending.

**FR-CNT-11.** Announcement email sending **must** be rate-controlled and queued, and **must** record per-recipient delivery outcome so a failed send is visible.

## 13.4 Notification channels

**FR-CNT-12.** **Email is the only outbound notification channel.** The system **must not** send SMS, push notifications or WhatsApp messages.

**FR-CNT-13.** The system **must** send email for:

| Trigger |
|---|
| OTP for signup — **both** NMIMS and external paths (FR-TEAM-8a) |
| **OTP for password reset** (FR-TEAM-15c) |
| **Password changed confirmation** (FR-TEAM-15h) |
| Staff initial credentials (FR-RBAC-14a) |
| External account approval or rejection |
| Team invitation |
| Team invitation accepted or declined (to the leader) |
| Removal from a team |
| Registration confirmed, **with the per-event QR code** |
| Registration voided at roster lock |
| Registration cancelled by Admin |
| Payment confirmed — registration, top-up or accommodation |
| Top-up confirmed, with terms (FR-TOP-22) |
| Accommodation confirmed or rejected |
| Challenge assigned |
| Challenge completion deadline approaching |
| Announcements marked for email |
| Winner notification on finalisation |

**FR-CNT-14.** Every email **must** be recorded with recipient, template, trigger, timestamp and delivery outcome, and **must** be auditable.

**FR-CNT-15.** Email templates **must** be configurable by Admin without a code change.

**FR-CNT-16.** Transactional email — OTP, QR delivery, payment confirmation — **must not** be suppressible by a participant preference. Announcement email **may** be.

## 13.5 Sponsors

**FR-CNT-17.** Admin **must** be able to manage sponsors: name, tier, logo upload, website link, display order, and active flag.

**FR-CNT-18.** Admin **must** be able to manage the sponsor tier list — its names, descriptions and display order.

**FR-CNT-19.** The sponsors API **must** return sponsors grouped by tier in display order, so Team A's logo wall and tier sections populate from configuration.

**FR-CNT-20.** Logo uploads **must** be validated for type and size and stored per FR-SEC-1.

## 13.6 Speakers and judges

**FR-CNT-21.** Admin **must** be able to manage speakers and judges: name, title, organisation, biography, photo, associated event or session, session time, and display order.

**FR-CNT-22.** A speaker or judge record **may** be linked to an event, so Team A can show the panel on an event's page.

**FR-CNT-23.** Photo uploads **must** follow FR-SEC-1.

## 13.7 FAQ

**FR-CNT-24.** Admin **must** be able to manage FAQ entries: question, answer, **search keywords**, category, and display order.

**FR-CNT-25.** The FAQ API **must** return keywords alongside each entry, because Team A's on-site assistant answers by keyword matching against them.

**FR-CNT-26.** FAQ entries **must** be reorderable and individually publishable, so an entry can be drafted before it goes live.

---

# 14. Analytics and Reconciliation

## 14.1 Admin dashboard

**FR-ANL-1.** The Admin Portal **must** present a dashboard giving the festival's state at a glance. Admin is the primary audience; other roles see scoped subsets (§2.4).

**FR-ANL-2.** The dashboard **must** show:

| Group | Metrics |
|---|---|
| **Registrations** | Total registrations; registrations per event; solo vs team split; confirmed vs pending vs void vs cancelled |
| **Orders** | Orders created, paid, expired, failed; **blocked checkouts with the events that caused them**; average events per order; active capacity reservations by age |
| **Revenue** | Total collected, split by the three flows — registration fees, top-ups, accommodation; per-event fee revenue attributed from order line items; failed and pending payment counts |
| **Coin economy** | Total coins issued; total redeemed; **total still in circulation**; issued split by source (registration, quest, **leaderboard**, challenge, winner, prediction, manual, top-up); purchased vs earned (§10.5); **coins in circulation against the coin value of remaining inventory** (FR-TOP-6a) |
| **Attendance** | Checked-in counts per event; attendance rate against confirmed registrations; manual vs QR check-ins |
| **SideQuest** | Daily active participants; attempts by tier; approval, flag and disqualification rates; unresolved flags; first-completion rewards issued |
| **Challenges** | Assigned, accepted, rejected, expired, completed, failed; completion rate; acceptance-fee coins collected |
| **Predictions** | Open markets; total staked; active holds; settled payouts |
| **Vendors** | Total redemptions; redemptions and coins by stall; top items; low stock warnings |
| **Accommodation** | Applications submitted, paid, confirmed, rejected; total people housed; split by gender; revenue |
| **Teams** | Teams formed; invitations outstanding; teams at risk of voiding before roster lock (FR-TEAM-45) |
| **Accounts** | Total participants; NMIMS vs external; pending OTP; pending external approvals; suspended |
| **Operational health** | Pending manual-adjustment approvals; active holds by age; failed email deliveries; unprocessed webhooks |

**FR-ANL-3.** Every dashboard figure **must** be drillable to the underlying records, so a number can be investigated rather than merely read.

**FR-ANL-4.** Dashboard figures **must** state the time they were computed, and **must** be refreshable.

## 14.2 Registration funnel

**FR-ANL-5.** The system **must** report, per event, a funnel:

```
Registered  →  Paid  →  Confirmed  →  Checked in
```

**FR-ANL-6.** Drop-off between each pair of stages **must** be shown as both a count and a percentage, so the stage where participants are lost is visible.

**FR-ANL-7.** For team events, the funnel **must** additionally show teams that paid but never confirmed, and the reason — invitations outstanding, accounts not activated, or size below minimum.

> **Why this matters operationally.** The gap between *paid* and *confirmed* is the actionable one. A team that paid and never confirmed is money taken for a place that may go unused, and it is recoverable by chasing the outstanding member before roster lock. This report is what makes that chase possible.

## 14.3 Staff activity and oversight

**FR-ANL-8.** Admin **must** be able to see per-staff-member activity: actions taken, by type, over a period.

**FR-ANL-9.** The system **must** report, per Proctor and reviewer: attempts started, attempts approved, attempts flagged, and **flag rate as a proportion of attempts handled** (FR-AUD-6).

**FR-ANL-10.** Proctors whose flag or approval rate deviates markedly from the peer median **must** be surfaced for Admin attention.

> **Purpose.** Not to police volunteers, but to catch the two failure modes that matter: a Proctor flagging almost everything, which stalls settlement and frustrates participants; and a Proctor approving everything, which means the physical check is not happening. Both are invisible without the comparison.

**FR-ANL-11.** Admin **must** be able to report per Coin Manager: manual credits and debits issued, total value, approvals requested, and approvals granted or refused.

## 14.4 Coin economy reports

**FR-ANL-12.** The system **must** produce a **coin circulation report**:

| Line |
|---|
| Coins issued, by transaction type |
| **Leaderboard rewards, reported separately** from attempt rewards and event winner rewards (FR-SQ-64a) |
| Coins issued by purchase vs by earning |
| Coins redeemed at stalls |
| Coins lost to predictions |
| Coins collected as challenge acceptance fees |
| Coins expired |
| Coins reversed |
| **Coins still in circulation** |
| **Rounding surplus from team coin splitting** (FR-REG-16) |

**FR-ANL-13.** The report **must** balance: coins issued, minus coins removed by every route, **must** equal coins in circulation. A failure to balance is a defect and **must** be surfaced prominently rather than quietly absorbed.

**FR-ANL-14.** The system **must** report **all active holds** with their type, participant, amount and age, so that no hold is left unresolved (FR-LDG-20, FR-PRD-19).

**FR-ANL-15.** Admin **must** be able to view any participant's complete coin history: every entry, type, amount, balance after, reason, actor and linked transaction.

## 14.5 Reconciliation

**FR-ANL-16.** The system **must** provide a **payment reconciliation** report per flow, listing:

| Discrepancy |
|---|
| Payments the system records as successful that the gateway does not confirm |
| Payments the gateway confirms that the system never processed — missed webhooks |
| Amount mismatches between system and gateway |
| Payments stuck `PENDING` beyond the configured timeout |
| Duplicate gateway payments against one order |

**FR-ANL-16a.** The `REGISTRATION` flow's reconciliation **must** additionally report, per order:

| Order-level discrepancy |
|---|
| Order total not equal to the sum of its line items (FR-DATA-2b) |
| Order paid but one or more child registrations never marked paid |
| Order `EXPIRED` or `FAILED` with a capacity reservation still `ACTIVE` |
| Order paid with no capacity reservation converted |
| Child registration marked paid with no paid parent order |
| Gateway amount received not equal to the order total |

**FR-ANL-17.** Admin **must** be able to resolve a reconciliation discrepancy by applying the missed effect — for example processing a confirmed-but-unapplied top-up, or advancing the child registrations of a paid order whose webhook was missed — which **must** write the appropriate ledger entries through the normal idempotent path, never by direct data edit.

**FR-ANL-18.** The system **must** provide a **vendor reconciliation** report comparing, per stall: coins debited by redemption against stock dispensed. A divergence **must** be flagged (FR-RDM-27).

**FR-ANL-19.** The system **must** report every **unrecovered reversal shortfall** — reversals that could not reclaim their full amount because the coins were already spent (FR-LDG-18, FR-TOP-16, FR-REG-37).

**FR-ANL-20.** The system **must** provide an **end-of-festival close-out report** combining: all three payment flows reconciled; the coin circulation report; all holds resolved or explained; all flagged attempts resolved or force-settled; all events at `SETTLED`; and every discrepancy outstanding.

## 14.6 Exports

**FR-ANL-21.** Admin **must** be able to export, as spreadsheet files: registrations (all or per event), participants, payments per flow, the full ledger, attendance, SideQuest attempts, challenge assignments, predictions, vendor settlements, inventory, accommodation (§12.7) and the audit log.

**FR-ANL-22.** Every export **must** be audited with the requesting Admin, scope and timestamp (FR-ACM-23 generalised), because exports move personal data out of the system.

**FR-ANL-23.** Event Coordinators **must** be able to export registrations and attendance **for their assigned events only** (FR-RBAC-6).

**NFR-ANL-1.** Reports **must** remain responsive at festival scale. Where a report cannot be computed quickly enough to serve interactively, it **must** be generated asynchronously and delivered when ready, rather than timing out.
---

# 15. API Requirements

## 15.1 Conventions

**FR-API-1.** All APIs **must** be JSON over HTTPS, under the base path `/api`.

**FR-API-2.** Endpoints **must** fall into three access classes:

| Class | Authentication | Examples |
|---|---|---|
| **Public** | None | Festival info, events, schedule, sponsors, speakers, FAQ, announcements |
| **Participant** | Participant session | Registration, teams, coins, challenges, predictions, top-up, redemption, accommodation |
| **Staff** | Staff session, role-checked | Admin configuration, check-in, proctoring, result import, reports |

**FR-API-3.** Every state-changing request **must** be authorised server-side against the caller's role and permissions (FR-RBAC-3). Endpoint path or UI visibility **must never** be the access control.

**FR-API-4.** Errors **must** return per-field messages keyed to the **same field names as the request payload**, plus a general `message`, so the frontend can display errors against the right inputs.

```json
{
  "ok": false,
  "message": "Registration could not be completed.",
  "errors": {
    "events": "Code Vyuh 26 has reached capacity.",
    "members[1].sap": "No account exists for this SAP ID."
  },
  "code": "EVENT_FULL"
}
```

**FR-API-5.** Error responses **must** carry a machine-readable `code` from the catalogue in §15.5, so the frontend can distinguish failure kinds without parsing prose.

**FR-API-6.** Mutating endpoints that could be retried — registration submission, payment initiation, redemption confirmation, result import — **must** accept a client-supplied `Idempotency-Key` header and **must** return the original result on a repeat rather than acting twice.

**FR-API-7.** List endpoints **must** support pagination, and **must** return a stable total count.

**FR-API-8.** All timestamps **must** be ISO 8601 with offset. The system's operational timezone is **Asia/Kolkata**.

**FR-API-9.** Monetary amounts **must** be integers in **paise**. Coin amounts **must** be integers.

**FR-API-10.** Public content endpoints **must** be cacheable, with cache headers and ETags, because they are hit by every visitor on every page load. Event and festival data **must** survive a traffic spike without degrading registration (NFR-API-1).

## 15.2 Authentication

**FR-API-11.** Authentication endpoints **must** preserve the response shape Team A's `src/lib/auth.js` already assumes — `{ ok, error, field }` — so that swapping their localStorage stand-in for real calls changes one file.

| Endpoint | Purpose |
|---|---|
| `POST /api/auth/signup/nmims` | NMIMS signup; creates `PENDING_OTP`, sends OTP to college email |
| `POST /api/auth/signup/external` | External signup; creates `PENDING_APPROVAL` with ID upload |
| `POST /api/auth/otp/verify` | Verify OTP; activates account |
| `POST /api/auth/otp/resend` | Request a fresh OTP, rate-limited |
| `POST /api/auth/login` | Sign in by college email, SAP ID or Unique User ID |
| `POST /api/auth/logout` | Invalidate session |
| `GET /api/auth/me` | Current account, role, permissions, account state |
| `PATCH /api/auth/profile` | Update own profile; email or SAP ID change triggers re-verification |
| `POST /api/auth/password/change` | Change password while signed in |
| `POST /api/auth/password/reset/request` | Begin a reset by college email, SAP ID or Unique User ID. **Always returns the same response** (FR-TEAM-15i) |
| `POST /api/auth/password/reset/verify` | Verify the reset OTP; returns a short-lived single-use reset token |
| `POST /api/auth/password/reset/complete` | Reset token + `new_password` + `new_password_confirm`. Invalidates all sessions; the client then redirects to login |
| `POST /api/auth/password/setup` | Setup token + `new_password` + `new_password_confirm`. Clears `PENDING_PASSWORD_SETUP` |
| `POST /api/admin/accounts/:id/credential-setup` | **Admin only.** Issue or reissue a setup link, or generate a temporary password. The temporary password is returned **once** in this response and never again (FR-RBAC-14h) |
| `POST /api/admin/accounts/:id/force-password-reset` | **Admin only.** Sets `FORCE_PASSWORD_RESET` and invalidates sessions (FR-RBAC-14l) |

**FR-API-12.** `GET /api/auth/me` **must** return the account state (§6.1), so the frontend can tell a `PENDING_OTP` account why it cannot register.

## 15.3 Public content endpoints

| Endpoint | Returns |
|---|---|
| `GET /api/fest` | Festival info: name, edition, theme, tagline, former name, host, city, email, socials, campus list, start date (nullable), day labels (nullable), provisional flag, number of days |
| `GET /api/events` | All publicly visible Registerable Events, with parent exhibit grouping |
| `GET /api/events/:slug` | One event in full |
| `GET /api/schedule` | Events grouped by festival day, with slots and venues |
| `GET /api/sponsors` | Sponsors grouped by tier, in display order |
| `GET /api/speakers` | Speakers and judges, optionally filtered by event |
| `GET /api/faq` | FAQ entries with answers and **search keywords** |
| `GET /api/announcements` | Active announcements, pinned first |

### 15.3.1 Event payload

**FR-API-13.** `GET /api/events` **must** return per event: id, slug, parent exhibit, title, category, organising club, description, participation mode, min and max team size, fee type, fee amount, capacity, **places remaining**, Base Coin reward, schedule slots (day, start, end nullable, note, venue), eligibility summary, registration state, registration opens and closes, and roster lock timestamp.

**FR-API-14.** `end` on a slot **must** be nullable, and null **must** mean open-ended ("onwards"), matching Team A's existing data shape.

**FR-API-15.** The payload **must** include `places_remaining` so the frontend can show an event as full without attempting a registration first.

### 15.3.2 Festival calendar

**FR-API-16.** `GET /api/fest` **must** return `days` as an array derived from the configured start and end dates, each with a day number and a label. Team A **must** drive their schedule tabs from this array rather than a fixed three (FR-SYS-5).

**FR-API-17.** Where dates are unset, `start` **must** be `null` and each day's label **must** be `null`. The frontend's countdown and calendar export remain inactive and switch on automatically once Admin sets them.

### 15.3.3 Caching

**NFR-API-1.** Public content endpoints **must** respond within 300 ms at the 95th percentile under the load assumption in §1.8, and **must** be served from cache where possible. A cache invalidation **must** occur on the Admin change that affects them, so a venue change published at 10:00 is live immediately rather than after a cache expiry.

### 15.3.4 Editorial fields

**FR-API-18.** The event payload **must not** include Team A's editorial fields — paradox name, one-line hook, illustration key, short title. Team A maintains those locally keyed by event **slug** and merges them with the API response (FR-CFG-8).

**FR-API-19.** The `slug` **must** therefore be stable once an event is published, because it is the join key between Team B's facts and Team A's presentation. Changing a published slug **must** require Admin confirmation and **must** warn that it will break the frontend's editorial mapping.

## 15.4 Participant endpoints

### 15.4.1 Registration and teams

| Endpoint | Purpose |
|---|---|
| `POST /api/registrations/validate` | Dry-run validation and total, no order created (FR-API-19a) |
| `POST /api/registrations` | Submit a multi-event registration; creates one **order** with one registration per event |
| `GET /api/orders` · `GET /api/orders/:id` | Own orders, line items and child registration states |
| `GET /api/registrations` | Own registrations with state, team, order, QR |
| `GET /api/registrations/:id` | One registration in full |
| `POST /api/teams/:id/members` | Invite a member by SAP ID or Unique User ID |
| `DELETE /api/teams/:id/members/:memberId` | Remove a member (leader only, before roster lock) |
| `GET /api/teams/lookup?key=` | Resolve a SAP ID or Unique User ID to name and account state |
| `GET /api/invitations` | Own pending and historical invitations |
| `POST /api/invitations/:id/accept` | Accept |
| `POST /api/invitations/:id/decline` | Decline |

**FR-API-19a.** The system **must** expose a **pre-checkout validation** endpoint, `POST /api/registrations/validate`, which runs every check in §5.2.1 and returns the computed total **without** creating an order or reserving capacity. The frontend uses it on the review step so the participant sees the total and any problem before committing.

**FR-API-20.** `POST /api/registrations` **must** accept a multi-event payload and **must**, on success, create a **`RegistrationOrder`** with one line item per event, reserve capacity for all of them, and return the order with its total ready for one combined checkout:

```json
{
  "ok": true,
  "order": {
    "order_id": "ord_8f21",
    "state": "AWAITING_PAYMENT",
    "total_amount": 60000,
    "reservation_expires_at": "2027-02-10T18:45:00+05:30",
    "line_items": [
      { "event": "code-vyuh-26", "registration_id": "reg_a1", "fee_amount": 30000, "mode": "TEAM", "team_id": "tm_9" },
      { "event": "quiz-paradox",  "registration_id": "reg_a2", "fee_amount": 10000, "mode": "SOLO" },
      { "event": "drone-o-mania", "registration_id": "reg_a3", "fee_amount": 20000, "mode": "SOLO" }
    ]
  }
}
```

**FR-API-20a.** Where **any** selected event fails validation, the endpoint **must** return `409` with code `CHECKOUT_BLOCKED`, **must not** create an order or reserve capacity, and **must** list every failing event with its own reason:

```json
{
  "ok": false,
  "code": "CHECKOUT_BLOCKED",
  "message": "Some of the events you selected are not available.",
  "blocking": [
    { "event": "tech-arena",   "code": "EVENT_FULL",         "message": "..." },
    { "event": "aspire-quest", "code": "ELIGIBILITY_FAILED", "message": "Open to third-year students only." }
  ]
}
```

**FR-API-20b.** Payment initiation for the `REGISTRATION` flow **must** take the **order ID** as its target, never a registration ID (FR-PAY-3e).

**FR-API-20c.** `GET /api/orders/:id` **must** return the order, its state, its line items and each child registration's current state, so the frontend can show that two events confirmed while one awaits teammates.

**FR-API-21.** The registration payload **must** identify team members by **SAP ID or Unique User ID**, never by free-text name (FR-TEAM-22).

**FR-API-22.** `GET /api/teams/lookup` **must** return only name and account state, **must** be rate-limited per caller (NFR-SEC-10), and **must not** return email, mobile or other profile fields (FR-TEAM-25).

### 15.4.2 Payments

| Endpoint | Purpose |
|---|---|
| `POST /api/payments/initiate` | Begin a payment for a **registration order**, a top-up, or an accommodation application |
| `GET /api/payments/:id` | Payment state |
| `POST /api/webhooks/payment` | **Gateway → server.** Signature-verified. The only path that confirms a payment |

**FR-API-23.** `POST /api/webhooks/payment` **must** verify the gateway signature before trusting any field (FR-PAY-6), **must** be idempotent (FR-PAY-7), and **must** return success to the gateway even for an already-processed event, so the gateway stops retrying.

**FR-API-24.** No participant-facing endpoint **must** be able to mark a payment successful.

### 15.4.3 Coins, challenges, predictions

| Endpoint | Purpose |
|---|---|
| `GET /api/coins/balance` | Confirmed balance, active holds, available balance |
| `GET /api/coins/history` | Own ledger entries, paginated |
| `POST /api/topups/initiate` | Start a top-up; returns coins computed at the current rate and the terms to acknowledge |
| `GET /api/challenges/current` | Today's assignment, with terms and deadlines |
| `POST /api/challenges/:id/accept` | Accept; debits the acceptance fee where non-zero |
| `POST /api/challenges/:id/reject` | Reject; final |
| `POST /api/challenges/:id/evidence` | Upload completion evidence |
| `GET /api/predictions/markets` | Open markets the participant is eligible for |
| `POST /api/predictions/markets/:id/stake` | Place a stake |
| `GET /api/predictions/mine` | Own stakes, active and settled |
| `GET /api/sidequest/leaderboard?day=` | Daily leaderboard |
| `GET /api/sidequest/attempts` | Own attempts and their states |

**FR-API-25.** `GET /api/coins/balance` **must** return confirmed balance, total active holds, and **available balance** as distinct values (FR-LDG-11), so the frontend never offers a participant coins they cannot spend.

**FR-API-26.** `POST /api/topups/initiate` **must** return the terms required by FR-TOP-22 and **must** require their acknowledgement in the request.

### 15.4.4 Redemption and accommodation

| Endpoint | Purpose |
|---|---|
| `POST /api/redemptions/scan` | Resolve a scanned vendor QR token to the stall and its available items |
| `POST /api/redemptions` | Begin a redemption for an item; writes the hold |
| `DELETE /api/redemptions/:id` | Cancel an unconfirmed redemption |
| `GET /api/accommodation/config` | Whether open, charge per person, nights covered, rules |
| `POST /api/accommodation/applications` | Submit an application for 1–4 people |
| `GET /api/accommodation/applications` | Own application and its state |

**FR-API-27.** `POST /api/redemptions` **must** be refused where available balance is insufficient, stock is zero, the vendor is suspended, or the configured coin expiry has passed — each with a distinct error code (§15.5).

## 15.4a Staff and vendor endpoints

These serve the Admin Portal and the staff devices used on the day. They are Team B's own UI, so the shapes are Team B's to settle — but the endpoints below **must** exist, because operations depend on them and §15.4 covers only participant-facing calls.

| Endpoint | Role / permission |
|---|---|
| `POST /api/staff/checkin/scan` | Event Coordinator (scoped), Volunteer (assigned) |
| `POST /api/staff/checkin/manual` | Event Coordinator, Admin — mandatory reason (FR-REG-32) |
| `POST /api/staff/sidequest/checkin` | `PROCTOR`, SideQuest Manager, Event Coordinator |
| `POST /api/staff/sidequest/attempts` | Start an attempt: terminal, tier, external handle (FR-SQ-35a) |
| `POST /api/staff/sidequest/results/import` | Upload a result file — **staff only** (FR-SQ-29) |
| `POST /api/staff/sidequest/attempts/:id/flag` | `PROCTOR` — reason, optional evidence |
| `POST /api/staff/sidequest/attempts/:id/review` | `SIDEQUEST_REVIEW`, SideQuest Manager |
| `POST /api/staff/sidequest/attempts/:id/force-settle` | **Admin only** — mandatory reason (FR-SQ-46) |
| `POST /api/staff/sidequest/days/:day/settle` | SideQuest Manager, Admin |
| `GET /api/vendor/holds` | Vendor — the stall's pending holds (FR-RDM-12c) |
| `POST /api/vendor/redemptions/confirm` | Vendor — by code or by selection (FR-RDM-12a) |
| `GET /api/vendor/inventory` | Vendor — own assigned stock |
| `GET /api/vendor/settlement` | Vendor — own figures only (FR-RDM-26) |
| `POST /api/admin/sidequest/pools/:id/submit` | SideQuest Manager, Coin Manager — submit a pool, its rewards **and its fees** for approval |
| `POST /api/admin/sidequest/pools/:id/approve` | **Admin only** — approves the pool, its rewards and its acceptance fees as one package (FR-CHL-3, FR-CHL-7a) |
| `POST /api/admin/sidequest/mystery/:id/submit` | SideQuest Manager, Coin Manager |
| `POST /api/admin/sidequest/mystery/:id/approve` | **Admin only** — required before a Mystery Quest configuration becomes active (FR-SQ-56, FR-SQ-56a) |
| `POST /api/admin/coins/adjust` | Coin Manager, Admin — mandatory reason |
| `POST /api/admin/coins/adjustments/:id/approve` | **Admin only** (FR-LDG-16) |
| `POST /api/admin/accounts/external/:id/decision` | **Admin only** — approve or reject with reason |
| `POST /api/admin/permissions/grant` · `/revoke` | Admin; SideQuest Manager and Event Coordinator for `PROCTOR` |
| `POST /api/admin/events/:id/results` | Event Coordinator (scoped) |
| `POST /api/admin/events/:id/finalize` | **Admin only** (FR-REG-40) |
| `POST /api/admin/registrations/:id/cancel` | **Admin only** — mandatory reason (FR-REG-35) |
| `GET /api/admin/reports/*` · `GET /api/admin/exports/*` | Role-scoped (§14.6) |
| `GET /api/admin/config` · `PATCH /api/admin/config` | **Admin only** — audited with before/after (FR-CFG-13) |

**FR-API-31a.** Staff endpoints used on the day — check-in scanning, lab check-in, attempt start, redemption confirmation — **must** be usable from a **mobile web browser** on a volunteer's own phone, including camera-based QR scanning with a manual-entry fallback for every scan.

**FR-API-31b.** Every staff endpoint that scans or looks up a participant **must** degrade to manual key entry (SAP ID or Unique User ID), so a failed camera or an unreadable code never blocks a queue.

> **Builder's call (B-28).** §15 listed only public and participant endpoints, while §5.7, §7.4 and §11.4 all describe staff actions. These are the minimum set those sections imply. The mobile-web requirement is called out because volunteers will not be issued devices, and a desktop-only Admin Portal would be unusable at a check-in desk.

## 15.5 Error catalogue

**FR-API-28.** The system **must** distinguish at least these failure kinds by `code`:

| Code | Meaning |
|---|---|
| `VALIDATION_FAILED` | Payload failed schema or field validation |
| `ACCOUNT_NOT_ACTIVE` | Caller's account is not `ACTIVE` |
| `OTP_INVALID` / `OTP_EXPIRED` | OTP verification failed |
| `OTP_PURPOSE_MISMATCH` | A signup OTP was offered for a reset, or vice versa (FR-TEAM-15j) |
| `PASSWORD_MISMATCH` | The two new-password entries differ (FR-TEAM-15d) |
| `RESET_TOKEN_INVALID` / `RESET_TOKEN_EXPIRED` | The short-lived reset token is unusable |
| `PASSWORD_CHANGE_REQUIRED` | The account is in a restricted security state and **must** set or change its password first. Returned by **every** protected endpoint (FR-RBAC-14o) |
| `PASSWORD_SETUP_PENDING` | A setup link was issued and not yet used; the account cannot authenticate (FR-RBAC-14d) |
| `SETUP_TOKEN_INVALID` / `SETUP_TOKEN_EXPIRED` | The setup link is unusable or superseded |
| `TEMPORARY_PASSWORD_EXPIRED` | An unused temporary password has lapsed; Admin must reissue (FR-RBAC-14g) |
| `APPROVAL_PENDING` / `APPROVAL_REJECTED` | External account not approved |
| `DUPLICATE_REGISTRATION` | Already registered for this event |
| `EVENT_FULL` | Capacity reached, including reservations held by other checkouts |
| `CHECKOUT_BLOCKED` | One or more selected events failed validation; **no order created**, nothing reserved (FR-API-20a) |
| `RESERVATION_EXPIRED` | The order's capacity reservation lapsed before payment confirmed; resubmit (FR-REG-13) |
| `ORDER_ALREADY_PAID` | Payment attempted against an order already confirmed |
| `REGISTRATION_CLOSED` | Outside the registration window, or event not open |
| `ELIGIBILITY_FAILED` | An eligibility rule is unmet; names the rule |
| `TEAM_SIZE_INVALID` | Below minimum or above maximum |
| `MEMBER_NOT_FOUND` | No account for the supplied key |
| `MEMBER_NOT_ACTIVE` | Member's account is not `ACTIVE` |
| `MEMBER_ALREADY_ON_TEAM` | Already on another team for this event |
| `TEAM_TYPE_MISMATCH` | Would mix NMIMS and external members |
| `ROSTER_LOCKED` | Past roster lock |
| `NOT_TEAM_LEADER` | Only the leader may do this |
| `PAYMENT_REQUIRED` | Action needs a confirmed payment |
| `PAYMENT_NOT_CONFIRMED` | Payment exists but is not webhook-confirmed |
| `INSUFFICIENT_COINS` | Available balance too low |
| `COIN_SPENDING_CLOSED` | The **configured coin expiry** has passed; coins no longer spendable (not triggered by the festival end date alone) |
| `OUT_OF_STOCK` | Inventory exhausted |
| `VENDOR_SUSPENDED` | Stall not accepting redemptions |
| `ATTEMPT_LIMIT_REACHED` | Daily or campaign limit reached; names which |
| `OUTSIDE_OPERATING_WINDOW` | SideQuest closed for now |
| `TERMINAL_MISMATCH` | Result terminal differs from the assigned one |
| `DUPLICATE_SUBMISSION` | This result was already imported |
| `CHALLENGE_DEADLINE_PASSED` | Acceptance or completion deadline passed |
| `CHALLENGE_ALREADY_RESOLVED` | Already accepted, rejected, expired or failed |
| `MARKET_CLOSED` | Prediction market not open |
| `STAKE_LIMIT_EXCEEDED` | Over the per-participant market maximum |
| `ALREADY_ACCOMMODATED` | Person already on an accommodation application |
| `GENDER_MIX_NOT_ALLOWED` | Accommodation group would mix genders |
| `FORBIDDEN` | Role or permission does not allow this |
| `RATE_LIMITED` | Too many requests |

## 15.6 Server-side re-validation

**FR-API-29.** Every rule Team A's form enforces **must** be independently enforced server-side. The frontend's validation is a convenience for the user, never a guarantee to the backend (NFR-SEC-6).

Specifically, the server **must** re-check:

| Rule | Frontend behaviour today |
|---|---|
| At least one event selected | Step 1 blocks Next |
| Name minimum length | Step 2 |
| Email format | Step 2 |
| Indian mobile format | Step 2 |
| Campus from the valid list | Step 2 |
| Year of study present | Step 2 |
| **Event-specific year eligibility** | Hardcoded for Aspire Quest; must come from configuration (§4.4) |
| **Sub-game selection where an exhibit requires one** | Hardcoded for Tech Arena |
| **Team size limits** | A frontend heuristic: largest team size among selected events, defaulting to 4 where unset — **must** come from each event's real configuration |
| Team name required once a member is added | Step 3 |
| SAP ID format | `validateProfile` in `auth.js` |

**FR-API-30.** The server **must** additionally enforce what the frontend cannot: duplicate registration, capacity, eligibility from configuration, account activation state, team type uniformity, membership exclusivity per event, roster lock, registration window, and payment confirmation.

## 15.7 Changes required of Team A

These are the points where this specification and Team A's current implementation disagree. Each needs a frontend change; none is optional.

| # | Area | Current frontend | Required |
|---|---|---|---|
| **1** | **Team members** | Step 3 collects a teammate's **name** with optional email, no account check | Must collect **SAP ID or Unique User ID**, call `GET /api/teams/lookup`, display the resolved name and account state, and show invitation status (invited / accepted / declined). Name-only members are rejected by the server (FR-TEAM-22) |
| **2** | **Invitation model** | Leader adds teammates and submits; teammates are passive | Teammates receive an invitation and **must accept**. The frontend needs an invitations view and accept/decline actions (§6.5) |
| **3** | **Registration result** | Generates a pass ID client-side (`TF26-` + 4 random characters) | Must `POST /api/registrations`, render the returned **order with its line items**, take the participant through **one combined checkout** for the total, then show per-event states. A blocked checkout must render every failing event (FR-API-20, FR-API-20a). Pass and QR codes are server-issued |
| **4** | **Per-event QR** | No concept | One QR per confirmed registration, from the API and by email (§5.6) |
| **5** | **Festival days** | Hardcoded `Day 1 / 2 / 3` and `dates: {1,2,3}` | Must render day tabs from `GET /api/fest` → `days[]` (FR-API-16) |
| **6** | **Event data** | Hardcoded in `src/data/events.js`, `fest.js`, `faq.js` | Must fetch from the content APIs (§15.3), with loading and error states, which do not exist today |
| **7** | **Team size limits** | Heuristic — largest among selected events, 4 where unset | Must use each event's configured min and max from the API |
| **8** | **Eligibility** | Aspire Quest third-year rule hardcoded | Must come from the event's eligibility rules in the API payload |
| **9** | **Tech Arena games** | Hardcoded five games with caps | Must come from the event hierarchy — either sub-events or a configured choice (§4.2) |
| **10** | **Two signup paths** | One signup form | Must ask whether the applicant is an NMIMS student and branch to the SAP ID path or the external approval path (§6.2) |
| **11** | **Authentication** | `localStorage` accounts, SHA-256 hashes | Must call the auth API. Response shape is preserved to keep this a single-file change (FR-API-11) |
| **12** | **Registration draft** | Stored in `localStorage` under `tf-register-draft`, including name, email, phone and teammates | Acceptable, but **must** be cleared after submission and **must** be covered by the consent notice (NFR-PRIV-2) |
| **13** | **Contact and sponsor forms** | `mailto:` links only | Optional. If a real endpoint is wanted, the contact form needs an email field it does not currently have |

**FR-API-31.** Until items 1, 2, 3 and 10 are implemented on the frontend, registration **cannot** function end to end. They are the critical path for launch.

---

# 16. Data Model

## 16.1 Entity overview

```
                        ┌──────────────┐
                        │   Account    │
                        │ (participant │
                        │  or staff)   │
                        └──┬────┬───┬──┘
                           │    │   │
        ┌──────────────────┘    │   └──────────────────┐
        │                       │                      │
┌───────▼────────┐    ┌─────────▼────────┐   ┌─────────▼────────┐
│  Registration  │    │  LedgerEntry     │   │  PermissionGrant │
└───┬────────┬───┘    │  (append-only)   │   └──────────────────┘
    │        │        └─────────┬────────┘
    │        │                  │
    │   ┌────▼─────┐      ┌─────▼──────┐
    │   │   Team   │      │   Hold     │
    │   └────┬─────┘      └────────────┘
    │        │
    │   ┌────▼──────────────┐
    │   │ TeamMember /      │
    │   │ Invitation        │
    │   └───────────────────┘
    │
┌───▼────────────┐        ┌──────────────┐
│ RegisterableEvent ◀─────│ ParentExhibit│
└───┬────────────┘        └──────────────┘
    │
    │     ┌──────────────────┐   1:1   ┌───────────┐
    │     │ RegistrationOrder│────────▶│  Payment  │
    │     └────────┬─────────┘         └───────────┘
    │              │ 1:N
    │     ┌────────▼─────────┐   1:1
    │     │  OrderLineItem   │────────▶ Registration (above)
    │     └────────┬─────────┘
    │              │
    │     ┌────────▼──────────────┐
    │     │ CapacityReservation   │
    │     └───────────────────────┘
    │
    ├──────────────┬────────────────┬──────────────┐
    ▼              ▼                ▼              ▼
┌─────────┐  ┌───────────┐   ┌────────────┐  ┌──────────────┐
│Attendance│  │ Attempt   │   │ Prediction │  │ EventResult  │
│ Record  │  │ (SideQuest)│   │  Market    │  └──────────────┘
└─────────┘  └─────┬─────┘   └─────┬──────┘
                   │                │
             ┌─────▼──────┐   ┌─────▼──────┐
             │ ResultFile │   │   Stake    │
             │ ProctorFlag│   └────────────┘
             └────────────┘

┌──────────────┐   ┌──────────────────┐   ┌───────────────┐
│ ChallengePool│──▶│ ChallengeDefn    │──▶│ Assignment    │
└──────────────┘   └──────────────────┘   └───────────────┘

┌───────────────────┐
│ MysteryQuestConfig │  versioned, Admin-approved; referenced by Mystery Attempts
└───────────────────┘

┌──────────┐   ┌──────────────┐   ┌─────────────┐
│  Vendor  │──▶│ InventoryItem│◀──│ Redemption  │
└──────────┘   └──────────────┘   └─────────────┘

┌───────────────────────────┐   ┌──────────────┐
│ AccommodationApplication  │──▶│ Occupant     │
└───────────────────────────┘   └──────────────┘

┌──────────┐ ┌─────────┐ ┌─────┐ ┌──────────────┐ ┌───────────┐
│ Sponsor  │ │ Speaker │ │ FAQ │ │ Announcement │ │ AuditLog  │
└──────────┘ └─────────┘ └─────┘ └──────────────┘ └───────────┘

┌──────────────────┐
│ Configuration    │  versioned; referenced by settled records
└──────────────────┘
```

## 16.2 Core entities

### Account

| Field | Notes |
|---|---|
| `id` | Internal primary key |
| `unique_user_id` | **Unique.** Universal identity key; non-sequential (FR-TEAM-19) |
| `role` | Exactly one (FR-RBAC-1) |
| `participant_type` | `NMIMS` \| `EXTERNAL` \| `STAFF` |
| `state` | §6.1 |
| `full_name` | |
| `email` | **Unique** |
| `sap_id` | **Unique**, nullable — NMIMS only |
| `mobile` | |
| `campus` | NMIMS |
| `institution_name`, `city` | External |
| `programme`, `year_of_study` | |
| `gender` | Nullable; required for accommodation (§12.3); restricted visibility |
| `password_hash`, `password_salt` | Argon2/bcrypt/scrypt (NFR-SEC-1) |
| `security_state` | `NONE` \| `PENDING_PASSWORD_SETUP` \| `MUST_CHANGE_PASSWORD` \| `FORCE_PASSWORD_RESET` (§2.5.2). Enforced server-side on every protected endpoint |
| `security_state_set_at`, `security_state_set_by` | Who imposed it and when |
| `password_changed_at` | Nullable timestamp |

**FR-DATA-28.** `security_state` **must** be read on every authenticated request by the single enforcement layer of FR-RBAC-14o. It **must not** be cached beyond the life of one request, so that an Admin-forced reset takes effect on the target's very next call.
| `id_document_ref` | External only |
| `approved_by`, `approved_at`, `approval_reason` | External only |
| `created_at`, `updated_at` | |

### EmailOtp

| Field | Notes |
|---|---|
| `id`, `account_id` | |
| `purpose` | `SIGNUP_VERIFICATION` \| `PASSWORD_RESET` \| `EMAIL_CHANGE`. Verification **must** check it (FR-TEAM-15j) |
| `code_hash` | The **hash** of the code, never the code itself |
| `expires_at`, `consumed_at` | NFR-SEC-9 |
| `attempt_count` | Drives the cooling-off lock |
| `created_at`, `source_address` | |

**FR-DATA-25.** An OTP **must** be stored as a hash. A database read **must not** reveal a live code.

**FR-DATA-26.** A unique partial constraint **must** prevent more than one unconsumed, unexpired OTP per `(account, purpose)`, so a fresh request supersedes rather than accumulates.

### CredentialSetupToken

Used for staff password-setup links (FR-RBAC-14a) and, where a temporary password is issued instead, to record its expiry (FR-RBAC-14g).

| Field | Notes |
|---|---|
| `id`, `account_id` | |
| `kind` | `SETUP_LINK` \| `TEMPORARY_PASSWORD` |
| `token_hash` | Hashed. For a temporary password, the hash of the generated value |
| `issued_by` | The Admin who created it |
| `expires_at` | FR-RBAC-14b, FR-RBAC-14g |
| `consumed_at` | Single-use |
| `superseded_at` | Set when a reissue invalidates it (FR-RBAC-14c) |

**FR-DATA-29.** The token or temporary password **must** be stored only as a hash. Neither **must** be recoverable from the database, a log, an audit record or any API response (FR-RBAC-14h, FR-RBAC-14m).

**FR-DATA-30.** At most one `CredentialSetupToken` per account **must** be unconsumed and unexpired at a time; issuing a new one supersedes the previous.

### PasswordResetToken

| Field | Notes |
|---|---|
| `id`, `account_id` | |
| `token_hash` | Hashed; issued only after successful OTP verification |
| `expires_at` | Short — minutes, Admin-configurable |
| `consumed_at` | Single-use |

**FR-DATA-27.** The reset token **must** be single-use and short-lived, and **must** be consumed in the same transaction that writes the new password hash.

### PermissionGrant

| Field | Notes |
|---|---|
| `id`, `account_id` | |
| `permission` | e.g. `PROCTOR` |
| `scope` | Optional — event or lab session |
| `granted_by`, `granted_at` | |
| `expires_at` | Nullable (FR-RBAC-9) |
| `revoked_by`, `revoked_at` | Nullable |

### ParentExhibit / RegisterableEvent

**RegisterableEvent** carries every field in FR-CFG-5, plus `parent_exhibit_id` (nullable), `state` (§4.6), `places_taken`, and `config_version`.

**FR-DATA-1.** `slug` **must** be unique and stable once published (FR-API-19).

### Registration

| Field | Notes |
|---|---|
| `id`, `event_id`, `participant_id` | |
| `team_id` | Nullable for solo |
| `state` | §5.3 |
| `order_id` | **The parent `RegistrationOrder`.** Payment is reached through it, never directly |
| `is_paid` | Boolean, set when the parent order's payment confirms (FR-REG-6b step 2). Explicit rather than inferred from `state`, so FR-ANL-16a can detect a child marked paid with no paid parent |
| `paid_at` | Nullable timestamp |
| `capacity_reservation_id` | The reservation held for this registration before payment |
| `base_coins_awarded` | Integer; this participant's share |
| `qr_token` | Opaque, signed, event-scoped |
| `qr_invalidated_at` | Nullable |
| `cancelled_by`, `cancelled_at`, `cancellation_reason` | Nullable |
| `voided_at`, `void_reason` | Nullable |
| `config_version` | FR-CFG-15 |

**FR-DATA-2.** A unique constraint **must** prevent two active registrations for the same participant and event (`DUPLICATE_REGISTRATION`).

### RegistrationOrder / OrderLineItem / CapacityReservation

**RegistrationOrder** (§3.1.1, §5.2a):

| Field | Notes |
|---|---|
| `id` | Order ID, participant-referenceable |
| `payer_account_id` | The participant who submitted and pays — the team leader for team events |
| `state` | §5.2a |
| `total_amount` | Integer paise; sum of line item fees |
| `payment_id` | Nullable; null where the total is zero (FR-PAY-3f) |
| `reservation_expires_at` | When the capacity reservations lapse (FR-REG-5c) |
| `created_at`, `paid_at`, `completed_at` | |
| `config_version` | Fees as at checkout |

**OrderLineItem**:

| Field | Notes |
|---|---|
| `id`, `order_id` | |
| `event_id` | |
| `registration_id` | The child `Registration` this line item created |
| `fee_amount` | Integer paise, as at checkout |
| `participation_mode` | `SOLO` \| `TEAM` |
| `team_id` | Nullable |

**CapacityReservation**:

| Field | Notes |
|---|---|
| `id`, `event_id`, `order_id` | |
| `state` | `ACTIVE` \| `CONVERTED` \| `RELEASED` |
| `places` | 1 for solo; 1 team for team events (FR-REG-9) |
| `expires_at`, `created_at`, `resolved_at` | |

**FR-DATA-2a.** An order's line items **must** be unique per event. One order **must not** contain two line items for the same event.

**FR-DATA-2b.** `RegistrationOrder.total_amount` **must** equal the sum of its line items' `fee_amount`. A mismatch is a defect and **must** be surfaced in reconciliation (§14.5).

**FR-DATA-2c.** Available capacity **must** be computable as limit minus confirmed occupancies minus `ACTIVE` reservations, efficiently enough to evaluate on every checkout validation (FR-REG-10b).

**FR-DATA-2d.** A unique constraint **must** prevent two `ACTIVE` reservations for the same order and event.

### Team / TeamMember / Invitation

**Team**: `id`, `event_id`, `leader_account_id`, `name`, `participant_type` (enforcing FR-TEAM-33), `state`, `locked_at`.

**TeamMember / Invitation**: `id`, `team_id`, `account_id`, `role` (`LEADER` | `MEMBER`), `invitation_state` (§6.5), `invited_at`, `responded_at`, `removed_by`, `removed_at`.

**FR-DATA-3.** A unique constraint **must** prevent one account holding an active membership on two teams for the same event (`MEMBER_ALREADY_ON_TEAM`, FR-TEAM-32).

### Payment

Every field in FR-PAY-9, plus `flow` (`REGISTRATION` | `TOPUP` | `ACCOMMODATION`), `target_type`, `target_id`, and `webhook_payload`.

**FR-DATA-3a.** For the `REGISTRATION` flow, `target_type` **must** be `REGISTRATION_ORDER` and `target_id` the order's ID — **never** an individual registration (FR-PAY-3e). For `TOPUP` it is the top-up record; for `ACCOMMODATION`, the application.

**FR-DATA-4.** A unique constraint on `gateway_payment_id` **must** prevent duplicate processing of one gateway payment.

### LedgerEntry

Every field in FR-LDG-3.

**FR-DATA-5.** `idempotency_key` **must** carry a **unique constraint** (FR-LDG-5).

**FR-DATA-6.** The ledger table **must** be append-only at the database privilege level: the application's role has `INSERT` and `SELECT`, and **no** `UPDATE` or `DELETE` (FR-LDG-12).

**FR-DATA-7.** Indexes **must** support: entries by participant ordered by time; lookup by idempotency key; lookup by correlation ID; aggregation by transaction type and date for §14.

### Hold

| Field | Notes |
|---|---|
| `id`, `participant_id` | |
| `type` | `PREDICTION` \| `REDEMPTION` |
| `amount` | Coins |
| `state` | `ACTIVE` \| `SETTLED` \| `RELEASED` |
| `hold_entry_id` | The `…_HOLD` ledger entry |
| `settlement_entry_id` | Nullable |
| `source_type`, `source_id` | Stake or redemption |
| `expires_at`, `created_at`, `resolved_at` | |

**FR-DATA-8.** Available balance **must** be computable as confirmed balance minus the sum of `ACTIVE` holds, efficiently enough to evaluate on every spend (FR-LDG-11).

### Attempt (SideQuest)

| Field | Notes |
|---|---|
| `id`, `participant_id`, `event_id`, `session_id` | |
| `quest_type` | `TYPING` \| `MYSTERY` |
| `difficulty_tier` | The attempt's difficulty, from the tier list of whichever quest type it belongs to — Typing tiers (Easy/Medium/Programmer) or the Mystery Quest's own levels (FR-SQ-54a). Never null for a quest type that defines levels |
| `mystery_config_id`, `mystery_config_version` | Mystery attempts only — the configuration in force (FR-SQ-56b) |
| `activity_kind` | Mystery attempts only — one of the seven kinds in FR-SQ-55a |
| `verification_method` | `IN_SYSTEM` \| `STAFF_VERIFIED` \| `FILE_IMPORT` (FR-SQ-55b) |
| `terminal_id_assigned` | |
| `terminal_id_reported` | From the result file; mismatch flags (FR-SQ-21) |
| `operator_account_id` | Who started it |
| `attempt_number_for_day` | |
| `festival_day` | IST-aligned (FR-SQ-12) |
| `state` | §7.8.1 |
| `started_at`, `completed_at` | |
| `result_file_id` | Nullable |
| `score`, `speed`, `accuracy`, `completion_time`, `error_count` | From the external platform |
| `external_result_id` | Nullable |
| `reviewed_by`, `reviewed_at`, `review_decision`, `review_notes` | |
| `reward_entry_id` | Nullable |
| `is_first_completion` | Drives the first-completion reward (FR-SQ-51) |
| `config_version` | |

**FR-DATA-9.** A unique constraint **must** prevent two reward entries for one attempt (FR-SQ-52).

### ResultFile / ProctorFlag

**ResultFile**: `id`, `uploaded_by`, `uploaded_at`, `original_filename`, `stored_ref`, `row_count`, `validation_summary`, `raw_retained` — immutable (FR-SQ-33).

**ProctorFlag**: `id`, `attempt_id`, `proctor_account_id`, `flag_type`, `reason`, `evidence_ref`, `is_post_reward`, `created_at`, `resolution`, `resolved_by`, `resolved_at`, `reversal_request_id`.

**FR-DATA-10.** `ProctorFlag` **must** be append-only. A proctor **must not** be able to alter or remove their own earlier flag (FR-RBAC-11).

### MysteryQuestConfig

The per-day Mystery Quest configuration required by §7.10. Modelled like `ChallengePool`, because it shares the same propose-then-Admin-approve gate.

| Field | Notes |
|---|---|
| `id` | |
| `festival_day` | |
| `is_active` | Whether it runs that day (FR-SQ-55) |
| `title`, `description` | Revealed at the opening time (FR-SQ-58) |
| `difficulty_level` | Its own level, independent of Typing tiers (FR-SQ-54a) |
| `opens_at`, `closes_at` | Within the day |
| `attempt_limit` | Optional override (FR-SQ-8) |
| `eligibility_rules` | Structured, as §4.4 |
| `completion_rules` | Structured |
| `evidence_required` | Boolean, plus any constraints |
| `activity_kind` | One of the seven kinds in FR-SQ-55a |
| `verification_method` | `IN_SYSTEM` \| `STAFF_VERIFIED` \| `FILE_IMPORT` (FR-SQ-55b) |
| `expected_answer` | `IN_SYSTEM` clue-solving only; stored so it is never returned to a participant |
| `coin_reward` | |
| `version` | Incremented on every edit (FR-SQ-56b) |
| `state` | `DRAFT` \| `PENDING_APPROVAL` \| `APPROVED` \| `ACTIVE` \| `RETIRED` |
| `created_by`, `approved_by`, `approved_at` | Admin approval is mandatory before activation (FR-SQ-56) |

**FR-DATA-11a.** A `MysteryQuestConfig` **must not** be offered to participants unless its state is `ACTIVE` and it has an `approved_by` (FR-SQ-56a).

**FR-DATA-11b.** Every Mystery Quest `Attempt` **must** reference the `MysteryQuestConfig` **and its version** in force when the attempt began, so a later edit cannot change the terms already played under (FR-SQ-56b).

**FR-DATA-11c.** `expected_answer` **must never** appear in any participant-facing API response.

### ChallengePool / ChallengeDefinition / ChallengeAssignment

**ChallengePool**: `id`, `name`, `festival_day`, `version`, `state` (`DRAFT` | `PENDING_APPROVAL` | `APPROVED` | `ACTIVE` | `RETIRED`), `created_by`, `approved_by`, `approved_at`.

**ChallengeDefinition**: every field in FR-CHL-6, plus `pool_id`, `version`, and **`is_free`** (boolean, FR-CHL-7e).

**FR-DATA-11d.** A constraint **must** enforce the `is_free` invariant: `is_free = true` requires `acceptance_fee = 0`; `is_free = false` requires `acceptance_fee > 0`. A definition satisfying neither **must not** be storable in an `APPROVED` pool (FR-CHL-7f).

**ChallengeAssignment**: `id`, `participant_id`, `challenge_definition_id`, `pool_version`, `festival_day`, `state` (§8.6), `assigned_at`, `accepted_at`, `acceptance_fee_entry_id`, `payment_id`, `registration_id`, `evidence_ref`, `verified_by`, `verified_at`, `reward_entry_id`, `terms_snapshot`.

**FR-DATA-11.** `terms_snapshot` **must** capture the challenge's terms as at assignment, so a later edit to the definition cannot change what the participant accepted (FR-CHL-4).

**FR-DATA-12.** A unique constraint **must** prevent two reward entries for one assignment (FR-CHL-26).

### PredictionMarket / Stake

**PredictionMarket**: every field in FR-PRD-2, plus `state` (§9.3), `winning_outcome`, `settled_by`, `settled_at`, `bonus_basis_version`.

**Stake**: `id`, `market_id`, `participant_id`, `outcome`, `amount`, `hold_id`, `state`, `settlement_entry_ids`, `bonus_basis_version`, `placed_at`, `settled_at`.

### Vendor / InventoryItem / Redemption

**Vendor**: `id`, `account_id`, `stall_name`, `location`, `operating_hours`, `qr_token`, `qr_rotated_at`, `state`.

**InventoryItem**: `id`, `name`, `description`, `category`, `price_coins`, `stock_total`, `stock_remaining`, `low_stock_threshold`, `stock_scope` (`PLATFORM` | `PER_VENDOR`), `assigned_vendor_ids`.

**Redemption**: `id`, `participant_id`, `vendor_id`, `inventory_item_id`, `price_coins`, `hold_id`, `state`, `hold_entry_id`, `debit_entry_id`, `settlement_entry_id`, `operator_account_id`, `created_at`, `confirmed_at`, `cancelled_at`.

**FR-DATA-13.** Stock decrement **must** occur under a row lock on `InventoryItem` inside the redemption transaction (FR-RDM-21).

### AccommodationApplication / Occupant

**Application**: `id`, `applicant_account_id`, `state` (§12.5), `occupant_count`, `gender` (uniform across the group), `charge_per_person`, `total_charge`, `payment_id`, `arrival_date`, `departure_date`, `nights`, `rejected_by`, `rejection_reason`, `confirmed_at`.

**Occupant**: `id`, `application_id`, `account_id`, `is_applicant`.

**FR-DATA-14.** A unique constraint on `Occupant.account_id` across active applications **must** prevent double accommodation (FR-ACM-5).

**FR-DATA-15.** A check constraint or equivalent **must** enforce that all occupants of one application share one gender (FR-ACM-7).

### Content entities

**Sponsor**: `id`, `name`, `tier_id`, `logo_ref`, `website_url`, `display_order`, `is_active`.
**SponsorTier**: `id`, `name`, `description`, `display_order`.
**Speaker**: `id`, `name`, `title`, `organisation`, `biography`, `photo_ref`, `event_id`, `session_time`, `display_order`, `is_active`.
**FAQEntry**: `id`, `question`, `answer`, `keywords`, `category`, `display_order`, `is_published`.
**Announcement**: `id`, `title`, `body`, `severity`, `event_id`, `published_at`, `expires_at`, `is_pinned`, `email_dispatch`, `created_by`.

### AuditLog

Every field in FR-AUD-2.

**FR-DATA-16.** The audit table **must** be append-only at the database privilege level, as the ledger is (FR-AUD-3, FR-DATA-6).

**FR-DATA-17.** Indexes **must** support retrieval by actor, by participant, by correlation ID, by action type and by date range (FR-AUD-4).

### Configuration

**FR-DATA-18.** Configuration **must** be versioned. Every settled record referencing configuration **must** store the version or the effective values that governed it (FR-CFG-15).

## 16.3 Cross-cutting data requirements

**FR-DATA-19.** Every monetary value **must** be stored as an integer in paise. Every coin value **must** be stored as an integer. Floating-point types **must not** be used for either.

**FR-DATA-20.** Every timestamp **must** be stored with timezone information. Festival-day derivation **must** use Asia/Kolkata (FR-SQ-12).

**FR-DATA-21.** Soft deletion **must** be used for configuration entities that settled records reference — events, challenge definitions, inventory items — so that history remains explicable. Hard deletion of such a record **must** be refused where it is referenced.

**FR-DATA-22.** Every table whose rows are created by a user action **must** carry `created_at` and, where mutable, `updated_at`.

**FR-DATA-23.** Uploaded file references (`*_ref` fields) **must** point to storage outside the web root, with system-generated filenames (FR-SEC-1).

**FR-DATA-24.** The database **must** enforce referential integrity with foreign keys. Application-level-only relationships **must not** be relied on for correctness.
---

# 17. Acceptance Tests

Each test states the condition and the expected outcome. The **Req** column references the requirement under test. A build is acceptable when every test passes.

## 17.1 Accounts and identity

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-ACC-01 | NMIMS signup with valid details | Account created in `PENDING_OTP`; OTP sent to college email; cannot register | FR-TEAM-4 |
| AT-ACC-02 | Correct OTP entered | Account becomes `ACTIVE`; Unique User ID issued | FR-TEAM-4, FR-TEAM-17 |
| AT-ACC-03 | Expired OTP entered | Rejected `OTP_EXPIRED`; account stays `PENDING_OTP` | NFR-SEC-9 |
| AT-ACC-04 | Same OTP reused after success | Rejected; OTP is single-use | NFR-SEC-9 |
| AT-ACC-05 | OTP requested repeatedly | Rate-limited after the configured threshold | NFR-SEC-9 |
| AT-ACC-06 | Signup with an email already registered | Rejected with a per-field error on `email` | FR-TEAM-7 |
| AT-ACC-07 | Signup with a SAP ID already registered | Rejected with a per-field error on `sap` | FR-TEAM-7 |
| AT-ACC-08 | SAP ID of 7 digits submitted | Rejected; 8–12 numeric digits required | FR-TEAM-3 |
| AT-ACC-09 | External signup without ID document | Rejected; upload is mandatory | FR-TEAM-10 |
| AT-ACC-10 | External signup with all details | Account created `PENDING_APPROVAL`; appears in Admin queue; cannot register | FR-TEAM-8, FR-TEAM-11 |
| AT-ACC-11 | Admin approves an external request | Account becomes `ACTIVE`; Unique User ID issued; applicant emailed; **no OTP required** | FR-TEAM-12 |
| AT-ACC-12 | Admin rejects an external request | Account `REJECTED`; applicant emailed with reason; may reapply | FR-TEAM-13 |
| AT-ACC-13 | `PENDING_APPROVAL` account attempts to pay | Refused; no payment is possible before approval | FR-TEAM-15 |
| AT-ACC-14 | Password stored | Hashed with Argon2, bcrypt or scrypt; plain SHA-256 fails the test | NFR-SEC-1 |
| AT-ACC-15 | Participant changes email | Change requires fresh OTP verification before taking effect | FR-TEAM-50 |
| AT-ACC-16 | Unique User IDs of several accounts compared | Not sequential; not enumerable | FR-TEAM-19 |
| AT-ACC-17 | `SUSPENDED` account attempts to register, earn or spend | All refused; ledger history intact | §6.1 |
| AT-ACC-18 | **External signup submitted** | Account created `PENDING_OTP`; OTP sent; **does not yet appear in the Admin queue** | FR-TEAM-8a, FR-TEAM-8b |
| AT-ACC-19 | External OTP verified | Account moves to `PENDING_APPROVAL` and appears in the Admin queue | FR-TEAM-8a |
| AT-ACC-20 | External account approved | `ACTIVE`; passed **both** gates — email verified **and** Admin approved | FR-TEAM-12 |
| AT-ACC-21 | **Password reset requested with a registered identifier** | OTP sent to the **registered** email, not one supplied in the request | FR-TEAM-15c |
| AT-ACC-22 | **Reset requested for an identifier that does not exist** | **Identical response** to the registered case — same message, same status, comparable timing | FR-TEAM-15i |
| AT-ACC-23 | Reset completed with mismatched password confirmation | Rejected `PASSWORD_MISMATCH` on the confirmation field; **the OTP is not consumed** and can be reused | FR-TEAM-15d |
| AT-ACC-24 | Reset completed successfully | Password changed; **every existing session invalidated**; client redirected to login; **no automatic sign-in** | FR-TEAM-15f, FR-TEAM-15g |
| AT-ACC-25 | Login attempted with the new credentials after reset | Succeeds | FR-TEAM-15b step 7 |
| AT-ACC-26 | Login attempted with the **old** password after reset | Refused | FR-TEAM-15f |
| AT-ACC-27 | **A signup OTP is offered to the reset endpoint** | Refused `OTP_PURPOSE_MISMATCH` | FR-TEAM-15j |
| AT-ACC-28 | A reset OTP is offered to the signup-verification endpoint | Refused `OTP_PURPOSE_MISMATCH` | FR-TEAM-15j |
| AT-ACC-29 | Reset OTP reused after a successful reset | Refused; single-use | FR-TEAM-15k |
| AT-ACC-30 | Reset token reused | Refused `RESET_TOKEN_INVALID` | FR-DATA-27 |
| AT-ACC-31 | Reset attempted on a `SUSPENDED` account | Refused | FR-TEAM-15n |
| AT-ACC-32 | Reset attempted on a `PENDING_OTP` account | Refused | FR-TEAM-15n |
| AT-ACC-33 | Password successfully changed | Confirmation email sent, stating the time | FR-TEAM-15h |
| AT-ACC-34 | Reset requests fired repeatedly | Rate-limited per account and per source address | FR-TEAM-15l |
| AT-ACC-35 | OTP row inspected in the database | Stored as a **hash**, with a `purpose`; the plaintext code is nowhere | FR-DATA-25 |
| AT-ACC-36 | **Staff account created with a setup link** | Admin never sets or sees a password; link emailed; state is `PENDING_PASSWORD_SETUP` | FR-RBAC-14a, FR-RBAC-14d |
| AT-ACC-37 | Login attempted while `PENDING_PASSWORD_SETUP` | **Cannot authenticate at all** — `PASSWORD_SETUP_PENDING` | FR-RBAC-14d |
| AT-ACC-38 | Setup link used | Password set; state cleared to `NONE`; token consumed | FR-RBAC-14b |
| AT-ACC-39 | Setup link reused | Refused `SETUP_TOKEN_INVALID` | FR-RBAC-14b |
| AT-ACC-40 | Setup link used after its expiry | Refused `SETUP_TOKEN_EXPIRED` | FR-RBAC-14b |
| AT-ACC-41 | Admin reissues a setup link | The previous link stops working | FR-RBAC-14c |
| AT-ACC-42 | **Temporary password issued** | **Generated by a cryptographically secure random source**; Admin cannot choose or type it | FR-RBAC-14e |
| AT-ACC-43 | Two temporary passwords issued, to different accounts and to the same account twice | **All four values differ**; none derived from any account attribute | FR-RBAC-14f |
| AT-ACC-44 | Temporary password shown to Admin, then the page reloaded | **Not retrievable**; absent from every later response, screen, log and audit record | FR-RBAC-14h, FR-RBAC-14m |
| AT-ACC-45 | Unused temporary password after its expiry window | Refused `TEMPORARY_PASSWORD_EXPIRED`; Admin must reissue | FR-RBAC-14g |
| AT-ACC-46 | **Account in `MUST_CHANGE_PASSWORD` calls a participant endpoint directly, bypassing the frontend** | Refused `PASSWORD_CHANGE_REQUIRED` | FR-RBAC-14o, FR-RBAC-14r |
| AT-ACC-47 | Same account calls a staff endpoint, an admin endpoint and a read-only account-scoped endpoint | **All three refused** | FR-RBAC-14o |
| AT-ACC-48 | Same account calls each of the four allowlisted endpoints | All four reachable | FR-RBAC-14p |
| AT-ACC-49 | **A newly added authenticated endpoint is tested without any annotation** | **Blocked by default** for a restricted account; no opt-in required | FR-RBAC-14q |
| AT-ACC-50 | Frontend redirect to the password screen ignored; the API called directly instead | Still refused — the redirect was never the enforcement | FR-RBAC-14r |
| AT-ACC-51 | An endpoint attempts to clear `security_state` without a password change | **Not possible**; the state clears only with the new password hash, in the same transaction | FR-RBAC-14s |
| AT-ACC-52 | Session established, then Admin forces a reset | The **existing session is rejected on its next request** | FR-RBAC-14l, FR-RBAC-14t |
| AT-ACC-53 | Admin forces a reset while the target is mid-session | Takes effect on the target's **very next call**; no state is cached across requests | FR-DATA-28 |
| AT-ACC-54 | Session invalidated server-side, then its cookie replayed verbatim from a saved request | **Rejected** | NFR-SEC-2a |
| AT-ACC-55 | Staff member uses the participant reset flow | Works identically | FR-RBAC-14k, FR-TEAM-15o |
| AT-ACC-56 | Setup token and temporary password rows inspected in the database | Both stored **hashed**; neither value recoverable | FR-DATA-29 |

## 17.2 Access control

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-RBAC-01 | Participant calls an Admin configuration endpoint directly | `FORBIDDEN`; rejected server-side | FR-RBAC-3 |
| AT-RBAC-02 | Event Coordinator edits an event outside their assigned scope | `FORBIDDEN` | FR-RBAC-6 |
| AT-RBAC-03 | Event Coordinator attempts SideQuest configuration without SideQuest Manager permission | `FORBIDDEN` | §2.2.4 |
| AT-RBAC-04 | Coin Manager attempts to change a coin rule | `FORBIDDEN` | §2.2.2 |
| AT-RBAC-05 | Coin Manager attempts to change an expiry date | `FORBIDDEN` | FR-TOP-20 |
| AT-RBAC-06 | SideQuest Manager attempts to credit coins directly | `FORBIDDEN`; rewards issue only via approval | FR-SQ-53 |
| AT-RBAC-07 | **Proctor attempts to credit, debit or reverse coins** | `FORBIDDEN` in every case | FR-RBAC-11, FR-SQ-43 |
| AT-RBAC-08 | Proctor attempts to delete an attempt or an audit record | `FORBIDDEN` | FR-RBAC-11 |
| AT-RBAC-09 | Proctor attempts to edit their own earlier flag | `FORBIDDEN`; flags are append-only | FR-RBAC-11 |
| AT-RBAC-10 | Proctor permission revoked mid-session | Next request from that account is refused without needing re-login | FR-RBAC-16 |
| AT-RBAC-11 | Proctor grant with an expiry passes its expiry | Permission lapses automatically | FR-RBAC-9 |
| AT-RBAC-12 | Volunteer attempts any coin or configuration action | `FORBIDDEN` | §2.2.5 |
| AT-RBAC-13 | Vendor attempts to view a participant's coin history | `FORBIDDEN` | §2.2.6, NFR-PRIV-1 |
| AT-RBAC-14 | **Admin attempts to delete a ledger entry** | Refused at the database privilege level | FR-RBAC-13, FR-DATA-6 |
| AT-RBAC-15 | **Admin attempts to delete an audit record** | Refused at the database privilege level | FR-AUD-3, FR-DATA-16 |
| AT-RBAC-16 | Vendor self-signup attempted | No such path exists | FR-RBAC-7 |
| AT-RBAC-17 | Repeated failed logins | Rate-limited and audited | FR-RBAC-15 |

## 17.3 Configuration

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-CFG-01 | Search the codebase for hardcoded events, fees, team sizes or capacities | None found; all from configuration | FR-CFG-1 |
| AT-CFG-02 | Admin sets festival to 4 days | System reports 4 days; `GET /api/fest` returns 4 day entries | FR-SYS-5, FR-API-16 |
| AT-CFG-03 | Festival dates unset | Dates reported as unannounced, not as a placeholder date; countdown inactive | FR-SYS-6, FR-API-17 |
| AT-CFG-04 | Admin creates a Parent Exhibit with 5 sub-events, each with its own cap | All 5 independently registerable with independent capacity | FR-CFG-2, FR-CFG-4 |
| AT-CFG-05 | Admin changes a Base Coin reward after coins were issued | Already-issued coins unchanged; new confirmations use the new value | FR-CFG-14 |
| AT-CFG-06 | Admin changes the conversion rate after top-ups exist | Existing coins not revalued; each top-up retains its rate | FR-TOP-4 |
| AT-CFG-07 | Any configuration change | Audited with before and after values and acting Admin | FR-CFG-13 |
| AT-CFG-08 | Event with an open-ended slot (`end: null`) | Represented and returned as open-ended, not given a fabricated end time | FR-CFG-7, FR-API-14 |
| AT-CFG-09 | Registration attempted on an event in `PUBLISHED` | Refused `REGISTRATION_CLOSED` | FR-CFG-18 |
| AT-CFG-10 | Registration attempted outside the registration window | Refused `REGISTRATION_CLOSED` | FR-CFG-18 |
| AT-CFG-11 | Admin finalises an event with an unresolved flagged attempt | Blocked; blocking items listed | FR-CFG-17 |

## 17.4 Registration

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-REG-01 | Participant with `PENDING_OTP` account attempts registration | Refused `ACCOUNT_NOT_ACTIVE` | FR-REG-2 |
| AT-REG-02 | One submission selecting 3 events | **3 separate registration records** created | FR-REG-4 |
| AT-REG-03 | One submission where one of three events is full | **Entire checkout blocked** with `CHECKOUT_BLOCKED`; **no order created**, no capacity reserved, no payment initiated; the failing event named | FR-REG-5a, FR-API-20a |
| AT-REG-03a | Submission of three valid paid events | One `RegistrationOrder` created with three line items; **capacity reserved for all three**; one total returned for a single checkout | FR-REG-4a, FR-REG-5b, FR-API-20 |
| AT-REG-03b | Order's combined payment confirmed by webhook | Order `PAID`; **all three** child registrations marked paid; reservations converted to occupancies | FR-REG-6b |
| AT-REG-03c | Order containing one solo and one team event, paid | Solo registration `CONFIRMED` immediately; team registration stays `PENDING_TEAM_CONFIRMATION`; **confirmation independent per event** | FR-REG-6c |
| AT-REG-03d | Base Coins checked after an order is paid but before a team event confirms | Coins credited **only** for the confirmed events; none for the pending one | FR-REG-6d |
| AT-REG-03e | Order left unpaid past the provisional-hold period | Order `EXPIRED`; **every** reserved place released at once; children voided | FR-REG-5c, FR-REG-13 |
| AT-REG-03f | Two simultaneous multi-event checkouts competing for one event's last place | Exactly one reserves it; the other is blocked `EVENT_FULL` | FR-REG-5d |
| AT-REG-03g | Capacity queried while another order holds an active reservation | Reserved place reported as unavailable | FR-REG-10b |
| AT-REG-03h | One child registration voids at roster lock; order checked | Other children unaffected; **no Base Coins** for the voided event; **no refund**, partial or whole | FR-REG-6, FR-REG-6f |
| AT-REG-03i | `POST /api/registrations/validate` called | Total and any problems returned; **no order created, nothing reserved** | FR-API-19a |
| AT-REG-03j | Order with a zero total (all events free) | Gateway skipped; order treated as paid | FR-PAY-3f |
| AT-REG-03k | Order containing two line items for the same event | Rejected | FR-DATA-2a |
| AT-REG-04 | Paid team registration with one invitation outstanding | Stays `PENDING_TEAM_CONFIRMATION`; **no Base Coins issued** | FR-REG-8, FR-REG-18 |
| AT-REG-05 | Last invitation accepted on a paid team registration | Becomes `CONFIRMED`; Base Coins issued; QRs issued | FR-REG-7 |
| AT-REG-06 | Team of 4 confirms on an event with a 50-coin Base reward | **13 coins to each member** (50÷4 = 12.5, rounded up); 4 separate ledger entries sharing one correlation ID | FR-REG-16, FR-REG-17 |
| AT-REG-07 | Solo registration confirms | Full Base Coin reward to that participant | FR-REG-15 |
| AT-REG-08 | Confirmation of a registration whose reservation was already converted | Succeeds; capacity is **not** re-tested at confirmation. Contention is resolved at reservation time instead (AT-REG-03f) | FR-REG-7, FR-REG-10a |
| AT-REG-09 | Capacity reached | Further registrations refused; **no waitlist offered** | FR-REG-11 |
| AT-REG-10 | Admin raises a capacity limit | Registration immediately possible again | FR-REG-11 |
| AT-REG-11 | A confirmed registration is cancelled | Place returns to available capacity | FR-REG-12 |
| AT-REG-12 | Registration left in `PENDING_PAYMENT` past the provisional-hold period | Place released; others may register | FR-REG-13 |
| AT-REG-13 | Duplicate registration attempted for the same event | Refused `DUPLICATE_REGISTRATION` | FR-DATA-2 |
| AT-REG-14 | Event requires third-year students; second-year registers | Refused `ELIGIBILITY_FAILED`, naming the rule | FR-CFG-10 |
| AT-REG-15 | Team event where one member fails eligibility | Team does not confirm; the failing member is identified | FR-CFG-11 |
| AT-REG-16 | **Participant attempts to cancel their own registration** | No such path exists | FR-REG-33 |
| AT-REG-17 | **Refund requested for a registration payment** | Refused; no refund path exists | FR-REG-34 |
| AT-REG-18 | Admin cancels a confirmed registration | `CANCELLED` with reason; Base Coins reversed by linked entry; QR invalidated; capacity returned; **no refund**; participant emailed | FR-REG-36 |
| AT-REG-19 | Admin cancels a registration whose Base Coins were already spent | Reversal applied as far as possible; **balance never goes negative**; shortfall recorded and reported | FR-REG-37, FR-LDG-10 |
| AT-REG-20 | Participant registers for two events in the same time slot | **Accepted.** No clash detection, no warning | FR-REG-44 |

## 17.5 Teams

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-TEAM-01 | **Team member submitted as a free-text name** | Rejected; account linkage required | FR-TEAM-22 |
| AT-TEAM-02 | Leader enters a SAP ID with no account | `MEMBER_NOT_FOUND`; slot may be held; registration cannot confirm | FR-TEAM-24 |
| AT-TEAM-03 | Leader enters a valid SAP ID | Name and account state returned; invitation created; member emailed | FR-TEAM-23, FR-TEAM-26 |
| AT-TEAM-04 | Member lookup response inspected | Name and account state only; **no email, no mobile** | FR-TEAM-25 |
| AT-TEAM-05 | Leader performs many lookups rapidly | Rate-limited | NFR-SEC-10 |
| AT-TEAM-06 | External participant invited to an NMIMS team | Refused `TEAM_TYPE_MISMATCH` | FR-TEAM-33 |
| AT-TEAM-07 | All-external team led by an external participant | Permitted; external leader pays | FR-TEAM-34 |
| AT-TEAM-08 | Participant invited to a second team for the **same** event | Refused `MEMBER_ALREADY_ON_TEAM` | FR-TEAM-32, FR-DATA-3 |
| AT-TEAM-09 | Participant joins teams for **two different** events | Permitted | FR-TEAM-31 |
| AT-TEAM-10 | Member declines an invitation | Leader notified; slot becomes fillable before roster lock | FR-TEAM-29 |
| AT-TEAM-11 | **Member attempts to leave a team** | No such path exists; only the leader may remove | FR-TEAM-36 |
| AT-TEAM-12 | Non-leader member attempts to add someone | Refused `NOT_TEAM_LEADER` | FR-TEAM-35 |
| AT-TEAM-13 | Leader removes a member | Member emailed; no refund or credit arises | FR-TEAM-37 |
| AT-TEAM-14 | Attempt to remove the leader | Refused | FR-TEAM-38 |
| AT-TEAM-15 | Addition exceeding the event's maximum team size | Refused `TEAM_SIZE_INVALID` | FR-TEAM-39 |
| AT-TEAM-16 | Roster change attempted after roster lock | Refused `ROSTER_LOCKED` | FR-TEAM-42 |
| AT-TEAM-17 | Roster lock passes with an invitation still outstanding | Registration becomes `VOID`; **no coins, no refund**; capacity returned; QR invalidated; leader and members emailed | FR-TEAM-43, FR-TEAM-44 |
| AT-TEAM-18 | Roster lock passes with a team below minimum size | Registration becomes `VOID` | FR-TEAM-43 |
| AT-TEAM-19 | Pre-lock at-risk report requested | Lists teams with outstanding invitations, inactive accounts, or sizes below minimum | FR-TEAM-45 |
| AT-TEAM-20 | Member attempts to pay their own share | No such path; only the leader pays | FR-TEAM-46 |

## 17.6 Payments and ledger

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-PAY-01 | **Coins offered as payment for a registration fee** | Refused; coins are not a payment method | FR-PAY-1 |
| AT-PAY-02 | Client-side success page reported without a webhook | Payment **not** confirmed; nothing issued | FR-PAY-5 |
| AT-PAY-03 | Webhook with an invalid signature | Rejected; logged as a security event; no state change | FR-PAY-6 |
| AT-PAY-04 | **Same webhook delivered three times** | Processed once; **no duplicate coins, confirmations or registrations** | FR-PAY-7 |
| AT-PAY-05 | Payment left `PENDING` past the timeout | Moved to `EXPIRED`; target entity stays unconfirmed | FR-PAY-11 |
| AT-PAY-06 | Attempt to apply a top-up payment to a registration | Refused; flows are isolated | FR-PAY-3 |
| AT-PAY-07 | Ledger balance recomputed from entries | Matches the reported balance exactly | FR-LDG-2 |
| AT-PAY-08 | **Two ledger writes with the same idempotency key** | Second returns the first transaction; **balance moves once**; database constraint enforces it | FR-LDG-5, FR-LDG-6, FR-DATA-5 |
| AT-PAY-09 | Ledger write fails inside a business transaction | Business event rolls back entirely; no orphaned state | FR-LDG-8 |
| AT-PAY-10 | Two concurrent redemptions against one balance sufficient for only one | Exactly one succeeds; the other gets `INSUFFICIENT_COINS` | FR-LDG-9 |
| AT-PAY-11 | Debit exceeding available balance | Refused in full; **no partial debit**; balance never negative | FR-LDG-10 |
| AT-PAY-12 | Participant with coins under hold attempts to spend them elsewhere | Refused; held coins are not available | FR-LDG-11 |
| AT-PAY-13 | `UPDATE` or `DELETE` issued against the ledger table as the application role | Refused by database privileges | FR-LDG-12, FR-DATA-6 |
| AT-PAY-14 | A transaction is corrected | Compensating entry appended with reason and linked transaction; **original still visible** | FR-LDG-13, FR-LDG-14 |
| AT-PAY-15 | Manual credit above the approval threshold | Enters `PENDING_APPROVAL`; **balance unchanged** until Admin approves | FR-LDG-16 |
| AT-PAY-16 | Coin Manager attempts to reverse a settled transaction without Admin | Refused; Admin authorisation required | FR-LDG-17 |
| AT-PAY-17 | Manual adjustment without a reason | Rejected; reason is mandatory | FR-LDG-15 |
| AT-PAY-18 | Hold left unsettled past its expiry | Released automatically; coins return to available balance; release recorded | FR-LDG-19 |
| AT-PAY-19 | Reconciliation run against the gateway | Lists system-only, gateway-only and mismatched payments | FR-PAY-10, FR-ANL-16 |
| AT-PAY-20 | A gateway-confirmed payment the system never processed, resolved by Admin | Effect applied through the normal idempotent path; **no direct data edit** | FR-ANL-17 |

## 17.7 SideQuest

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-SQ-01 | Participant with a 1-attempt limit starts a second attempt the same day | **Blocked**, naming the limit reached | FR-SQ-7, FR-SQ-15 |
| AT-SQ-02 | Admin changes the daily attempt limit | New limit takes effect | FR-SQ-7 |
| AT-SQ-03 | Participant with attempts remaining checks in | Check-in succeeds; name, UUID, registration, eligibility, attempts used and remaining displayed | FR-SQ-14 |
| AT-SQ-04 | Participant without a `CONFIRMED` SideQuest registration checks in | **Refused**, with the reason | FR-SQ-16 |
| AT-SQ-05 | Ineligible participant checks in | Refused `ELIGIBILITY_FAILED` | FR-SQ-16 |
| AT-SQ-06 | Limits set by day, event and campaign all apply | **Most restrictive** governs | FR-SQ-9 |
| AT-SQ-07 | Participant-specific limit override applied | Requires a reason; audited with the granting staff member | FR-SQ-10 |
| AT-SQ-08 | Attempt started outside the configured operating window | Refused `OUTSIDE_OPERATING_WINDOW` | FR-SQ-6 |
| AT-SQ-09 | Window closes mid-attempt | In-progress attempt completes; its result remains submittable | FR-SQ-6 |
| AT-SQ-10 | Operating window configured differently per day | Each day enforces its own hours | FR-SQ-5 |
| AT-SQ-11 | Attempt start recorded | Participant, terminal, operator, session, event, tier, start time, attempt number, config version all stored | FR-SQ-20 |
| AT-SQ-12 | **Result reports a terminal other than the assigned one** | Flagged for human review; **not auto-rejected, not auto-approved** | FR-SQ-21, FR-SQ-38 |
| AT-SQ-13 | Two concurrent attempts on one terminal | Refused | FR-SQ-22 |
| AT-SQ-14 | **Participant attempts to upload their own result file** | **Rejected.** Upload is staff-only | FR-SQ-29 |
| AT-SQ-15 | Result file with an invalid SAP ID | **Rejected** | FR-SQ-31 |
| AT-SQ-16 | Result file matched on name alone | Rejected; SAP ID or Unique User ID plus event and session required | FR-SQ-31 |
| AT-SQ-17 | **Duplicate result upload for one attempt** | **No second attempt and no second reward created** | FR-SQ-52, FR-DATA-9 |
| AT-SQ-18 | Multi-row result file where one row is invalid | Valid rows import; invalid row reported individually | FR-SQ-32 |
| AT-SQ-19 | Result file retained after import | Stored immutably and linked to every attempt it produced | FR-SQ-33 |
| AT-SQ-20 | Result tier differs from the attempt's recorded tier | Validation flags it; reward cannot credit against the wrong tier | FR-SQ-26, FR-SQ-36 |
| AT-SQ-21 | **Approved attempt** | Coins issued **exactly once** | FR-SQ-50, FR-SQ-52 |
| AT-SQ-22 | **Flagged attempt** | **No coins** until reviewed | FR-SQ-40 |
| AT-SQ-23 | **Unresolved flagged attempt left at end of day** | **Not automatically rewarded**; daily settlement blocked; attempt listed | FR-SQ-44, FR-SQ-45 |
| AT-SQ-24 | **Admin force-settles an unresolved flag** | Permitted, as approved or denied, with a **mandatory reason** and audit record | FR-SQ-46 |
| AT-SQ-25 | Clean external result with a valid proctor flag | Flag governs; attempt goes to review | FR-RBAC-12, FR-SQ-1 |
| AT-SQ-26 | **Post-reward flag raised** | Original reward transaction **remains visible and intact**; no automatic coin removal; reversal request raised | FR-SQ-47, FR-SQ-48 |
| AT-SQ-27 | Post-reward reversal approved | New **linked** ledger transaction written; original never deleted or edited | FR-SQ-48, FR-SQ-49 |
| AT-SQ-28 | Participant's first approved SideQuest completion | First-completion reward issued **once** | FR-SQ-51 |
| AT-SQ-29 | **Every proctor action inspected in audit history** | All present, with proctor, terminal, session, timestamp, action and reason | FR-RBAC-10, FR-AUD-1 |
| AT-SQ-30 | Day 1 and Day 2 leaderboards compared | **Isolated**; Day 1 scores do not appear on Day 2 | FR-SQ-60 |
| AT-SQ-31 | Flagged and disqualified attempts checked against the leaderboard | Excluded | FR-SQ-61 |
| AT-SQ-32 | Settled leaderboard inspected after a later reversal | Published standings unchanged; correction recorded as an amendment | FR-SQ-65 |
| AT-SQ-33 | Mystery Quest configured as inactive for a day | Not offered that day | FR-SQ-55 |
| AT-SQ-34 | Mystery Quest requested before its opening time | Not revealed | FR-SQ-58 |
| AT-SQ-35 | Coin Manager proposes a Mystery Quest and activates it without Admin | **Activation refused**; not offered to participants | FR-SQ-56, FR-SQ-56a |
| AT-SQ-35a | Mystery Quest configured at a different difficulty level from the Typing Quest's tiers | Accepted; its own reward and attempt limit apply | FR-SQ-54a |
| AT-SQ-35b | `IN_SYSTEM` Mystery Quest completed automatically | Attempt record created; ledger entry written; both auditable and reversible | FR-SQ-55c |
| AT-SQ-35c | `STAFF_VERIFIED` Mystery Quest with a proctor flag raised | Reward withheld; routed to review, as for the Typing Quest | FR-SQ-55d |
| AT-SQ-35d | Mystery Quest configuration edited after an attempt was made | The attempt's recorded version governs; terms unchanged for that participant | FR-SQ-56b |
| AT-SQ-35e | Each of the seven activity kinds exercised | All supported, each by its declared verification method | FR-SQ-55a, FR-SQ-55b |
| AT-SQ-36 | Attempt counted at 23:50 IST vs 00:10 IST | Day boundary follows the configured festival day in IST, not UTC midnight | FR-SQ-12 |

## 17.8 Challenges

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-CHL-01 | **Challenge assigned** | **Selected from the approved, active daily pool**, at random, with pool version recorded | FR-CHL-12, FR-CHL-13 |
| AT-CHL-02 | Unapproved pool used for assignment | Refused | FR-CHL-3 |
| AT-CHL-03 | Challenge assigned before the participant's first passed SideQuest | Not assigned | FR-CHL-11 |
| AT-CHL-04 | Participant completes their daily challenge and seeks another | Refused unless Admin configured a higher allowance | FR-CHL-14 |
| AT-CHL-05 | Challenge marked `is_free: true` | Acceptance debits nothing; **no `CHALLENGE_ACCEPT_FEE` entry written** | FR-CHL-7e |
| AT-CHL-05a | Challenge with `is_free: false` and a fee of 0 | **Rejected at configuration time** | FR-CHL-7e |
| AT-CHL-05b | Challenge with neither `is_free: true` nor a positive fee | Pool **cannot be approved**; approval blocked and the challenge named | FR-CHL-7f |
| AT-CHL-05c | Fractional fee configured | Rejected | FR-CHL-7d |
| AT-CHL-06 | Acceptance fee configured at 5 | 5 coins debited as `CHALLENGE_ACCEPT_FEE` on acceptance | FR-CHL-8 |
| AT-CHL-07 | Acceptance attempted with balance below the fee | Refused `INSUFFICIENT_COINS` | FR-CHL-9 |
| AT-CHL-08 | Challenge fails after a fee was paid | **Fee not returned** | FR-CHL-10 |
| AT-CHL-08a | Fee proposed by SideQuest Manager, pool not yet Admin-approved | Fee has **no effect**; pool not offered | FR-CHL-7, FR-CHL-7a |
| AT-CHL-08b | Fee changed on an already-approved pool | Pool returns to `PENDING_APPROVAL` | FR-CHL-7b |
| AT-CHL-08c | Fee and reward inspected in the ledger | **Two separate entries**; fee never netted against the reward | FR-CHL-7c |
| AT-CHL-08d | Each of the six forfeit cases exercised | Fee lost in every one | FR-CHL-10 |
| AT-CHL-09 | **Rejected challenge** | Rejection final; **not reassigned**; no replacement that day | FR-CHL-17 |
| AT-CHL-10 | **Rejected or expired challenge later satisfied** | **Cannot be rewarded** | FR-CHL-27 |
| AT-CHL-11 | Acceptance after the acceptance deadline | Refused `CHALLENGE_DEADLINE_PASSED` | FR-CHL-16, §8.6 |
| AT-CHL-12 | **Challenge requiring payment by 09:00; browser shows success 08:59, webhook arrives 09:02** | **Challenge fails. No reward** | FR-CHL-20 |
| AT-CHL-13 | Challenge requiring payment, webhook confirmed before the deadline | Condition satisfied | FR-CHL-20 |
| AT-CHL-14 | **Duplicate payment callback on a challenge** | **No duplicate reward** | FR-CHL-21 |
| AT-CHL-15 | **Completed challenge** | Rewarded **exactly once**; reward carries participant, challenge, config version, assignment, evidence, verifier, timestamp, Transaction ID and idempotency key | FR-CHL-25, FR-CHL-26, FR-DATA-12 |
| AT-CHL-16 | Challenge definition edited after assignment | Participant's terms unchanged; `terms_snapshot` governs | FR-CHL-4, FR-DATA-11 |
| AT-CHL-17 | Completion deadline passes with conditions unmet | `FAILED`; no reward; fee not returned | FR-CHL-23 |
| AT-CHL-18 | Evidence-required challenge completed without review | No reward until a reviewer verifies | FR-CHL-22 |

## 17.9 Predictions

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-PRD-01 | Stake placed on an open market | `PREDICTION_HOLD` written; coins leave available balance | FR-PRD-9 |
| AT-PRD-02 | Stake exceeding available balance | Refused `INSUFFICIENT_COINS` | FR-PRD-10 |
| AT-PRD-03 | Stakes totalling above the per-participant maximum | Refused `STAKE_LIMIT_EXCEEDED`; cap is cumulative, not per stake | FR-PRD-11 |
| AT-PRD-04 | Stake attempted on a closed market | Refused `MARKET_CLOSED` | FR-PRD-5 |
| AT-PRD-05 | Attempt to withdraw or amend a placed stake | Refused | FR-PRD-13 |
| AT-PRD-06 | Market settled before the event is `ADMIN_FINALIZED` | Refused | FR-PRD-6 |
| AT-PRD-07 | Winning stake settled | `PREDICTION_RETURN` plus `PREDICTION_BONUS`, both linked to the hold | FR-PRD-15, FR-PRD-16 |
| AT-PRD-08 | Losing stake settled | `PREDICTION_LOSS` settles the hold; coins forfeit | FR-PRD-15 |
| AT-PRD-09 | **Market voided** | **Every stake returned in full**; no bonus, no loss | FR-PRD-7 |
| AT-PRD-10 | Settlement re-run on a settled market | **No balance changes** | FR-PRD-18 |
| AT-PRD-11 | Bonus calculation yields a fraction | Rounded **up** to whole coins | FR-PRD-17 |
| AT-PRD-12 | Bonus basis changed after a stake was placed | Participant's payout uses the basis at staking | FR-PRD-4 |
| AT-PRD-13 | Coin Manager attempts to change a prediction bonus | Refused without Admin approval | FR-PRD-3 |
| AT-PRD-14 | Participant views the market | Own stakes visible; **other participants' individual stakes not visible** | FR-PRD-22 |
| AT-PRD-15 | Every hold after settlement | All reached a terminal state; none left active | FR-PRD-19 |

## 17.10 Top-ups and expiry

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-TOP-01 | Top-up attempted with the conversion rate unset | Top-ups refused | FR-TOP-3 |
| AT-TOP-02 | `TOPUP_PENDING` recorded | **No balance effect** | FR-TOP-8 |
| AT-TOP-03 | Top-up webhook confirms success | `TOPUP_CREDIT` written; coins available | FR-TOP-9 |
| AT-TOP-04 | Top-up webhook delivered twice | **Coins credited once** | FR-TOP-10 |
| AT-TOP-05 | Rate changed between initiation and webhook | Coins credited at the rate stored on the pending record | FR-TOP-11 |
| AT-TOP-06 | **Refund requested for a top-up** | **Refused.** No participant-facing refund path exists | FR-TOP-13 |
| AT-TOP-07 | **Coins offered for conversion back to money** | Refused | FR-TOP-14 |
| AT-TOP-08 | `TOPUP_REVERSAL` attempted by a participant | No such path; Coin Manager or Admin only, with authorisation | FR-TOP-15 |
| AT-TOP-09 | `TOPUP_REVERSAL` where coins were already spent | Balance never negative; shortfall recorded and reported | FR-TOP-16 |
| AT-TOP-10 | Expiry sweep runs | `EXPIRY` ledger entries written; coins do not vanish silently | FR-TOP-18 |
| AT-TOP-11 | **Redemption attempted after the festival end date, with no expiry timestamp reached** | **Permitted.** Coins are still spendable | FR-TOP-19 |
| AT-TOP-11a | Redemption or stake attempted after the configured expiry timestamp | Refused `COIN_SPENDING_CLOSED` | FR-TOP-19c |
| AT-TOP-11b | No expiry timestamp configured | Coins spendable indefinitely; Admin Portal warns that no expiry is set | FR-TOP-19b |
| AT-TOP-11c | Admin extends the expiry before the job runs | Coins remain spendable past the original timestamp; change audited with reason | FR-TOP-20, FR-TOP-20b |
| AT-TOP-11d | Admin extends the expiry after coins were already expired by a run | Restored by **compensating credit entries** with a reason; the `EXPIRY` entries are **not deleted** | FR-TOP-20c |
| AT-TOP-11e | Coin Manager attempts to set or extend an expiry | Refused | FR-TOP-20a |
| AT-TOP-11f | Expiry applied to one campaign or coin group | Only that group's coins expire | FR-TOP-20 |
| AT-TOP-12 | **Top-up screen and confirmation email inspected** | Both state the **configured expiry timestamp** where one is set (or that one may be set where none is), that top-ups are non-refundable, that coins cannot be converted to money, and that redemption is subject to availability | FR-TOP-22 |
| AT-TOP-13 | Top-up initiated without acknowledging the terms | Refused | FR-TOP-23 |
| AT-TOP-14 | Top-up above the configured per-participant maximum | Refused | FR-TOP-6 |

## 17.11 Redemption and inventory

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-RDM-01 | Redemption flow inspected | **Participant scans the vendor's QR**; no vendor-scans-participant path exists | FR-RDM-8 |
| AT-RDM-02 | Vendor QR inspected | Encodes an opaque stall token; **no amount encoded** | FR-RDM-9 |
| AT-RDM-03 | Admin rotates a vendor's QR token | Previous token stops working immediately | FR-RDM-10 |
| AT-RDM-04 | Redemption started | `REDEMPTION_HOLD` written; stock provisionally decremented; both under lock | FR-RDM-11 |
| AT-RDM-05 | Redemption confirmed by the stall | `REDEMPTION_DEBIT` settles the hold; stock confirmed; `VENDOR_SETTLEMENT` recorded | FR-RDM-13 |
| AT-RDM-06 | Hold expires unconfirmed | Coins **and stock** both returned | FR-RDM-14 |
| AT-RDM-07 | Confirmation retried | Debits once; decrements stock once | FR-RDM-16 |
| AT-RDM-08 | **Redemption attempted with stock at zero** | Refused `OUT_OF_STOCK` | FR-RDM-20 |
| AT-RDM-09 | Two concurrent redemptions for the last unit | Exactly one succeeds | FR-RDM-21 |
| AT-RDM-10 | Redemption at a suspended vendor | Refused `VENDOR_SUSPENDED`; QR inert | FR-RDM-7, FR-RDM-12 |
| AT-RDM-11 | Vendor-side redemption view inspected | Participant name and item only; **no balance, no history, no contact details** | FR-RDM-17 |
| AT-RDM-12 | Stock adjusted by Coin Manager | Reason mandatory; audited | FR-RDM-22 |
| AT-RDM-13 | Vendor views settlement | Own stall's figures only | FR-RDM-26 |
| AT-RDM-14 | Vendor reconciliation run | Coins debited compared against stock dispensed per stall; divergence flagged | FR-RDM-27, FR-ANL-18 |
| AT-RDM-15 | Stock falls below the low-stock threshold | Warning surfaced to Admin and Coin Manager | FR-RDM-24 |

## 17.12 Accommodation

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-ACM-01 | Solo accommodation application | Accepted; 1 person is valid | FR-ACM-2 |
| AT-ACM-02 | Application for 5 people | Refused; maximum is 4 | FR-ACM-2 |
| AT-ACM-03 | **Application mixing genders** | Refused `GENDER_MIX_NOT_ALLOWED` | FR-ACM-7, FR-DATA-15 |
| AT-ACM-04 | Occupant named by free-text name | Refused; SAP ID or Unique User ID required | FR-ACM-4 |
| AT-ACM-05 | Person already on another application named again | Refused `ALREADY_ACCOMMODATED` | FR-ACM-5, FR-DATA-14 |
| AT-ACM-06 | Total charge computed | Charge per person × occupants; shown before payment | FR-ACM-12 |
| AT-ACM-07 | Application confirmed without a verified webhook | Cannot reach `CONFIRMED` | FR-ACM-15 |
| AT-ACM-08 | Accommodation payment inspected | Its own flow, records and reconciliation; not mixed with fees or top-ups | FR-ACM-14 |
| AT-ACM-09 | **Refund requested for accommodation** | Refused; no system refund path, inside or outside | FR-ACM-18 |
| AT-ACM-10 | Admin rejects a paid application | Recorded with reason; applicant emailed; **no refund promised and none processed** | FR-ACM-19 |
| AT-ACM-10a | Codebase and templates searched for an accommodation gateway-refund path | **None exists** — no endpoint, job, admin action or email template can initiate one | FR-ACM-19a |
| AT-ACM-10b | Rejection email text inspected | Contains no statement or implication that money will be returned | FR-ACM-19 step 3 |
| AT-ACM-11 | **Warden export generated** | Spreadsheet, one row per person, including **gender**, groupable and sortable by gender and group | FR-ACM-20, FR-ACM-21, FR-ACM-22 |
| AT-ACM-12 | Export contents checked | Only `CONFIRMED` applications; unpaid and rejected excluded | FR-ACM-24 |
| AT-ACM-13 | Export generated twice | Both audited with requesting Admin and timestamp | FR-ACM-23 |
| AT-ACM-14 | Delta export requested | Returns only applications confirmed since the given date | FR-ACM-25 |
| AT-ACM-15 | Room assignment sought in the system | No such feature; allocation is the warden's, offline | FR-ACM-1 |

## 17.13 Content and notifications

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-CNT-01 | Admin publishes an announcement | Available on the public API, on dashboards, and by email where marked | FR-CNT-8 |
| AT-CNT-02 | Event-scoped announcement emailed | Sent only to participants with a `CONFIRMED` registration for that event | FR-CNT-9 |
| AT-CNT-03 | Announcement unpublished after email was sent | Unpublishing audited; system states that sent email cannot be recalled | FR-CNT-10 |
| AT-CNT-04 | **SMS or push notification sought** | None exists; **email only** | FR-CNT-12 |
| AT-CNT-05 | Registration confirmed | Email sent **containing the per-event QR code** | FR-CNT-13, FR-REG-20 |
| AT-CNT-06 | Participant disables announcement email | Transactional email — OTP, QR, payment confirmation — still delivered | FR-CNT-16 |
| AT-CNT-07 | Every email sent | Recorded with recipient, template, trigger, timestamp and delivery outcome | FR-CNT-14 |
| AT-CNT-08 | Sponsors API called | Grouped by tier in display order | FR-CNT-19 |
| AT-CNT-09 | FAQ API called | Returns answers **and search keywords** | FR-CNT-25 |
| AT-CNT-10 | Admin changes a venue | Public API reflects it immediately; cache invalidated | NFR-API-1 |
| AT-CNT-11 | Event payload inspected | **No editorial fields** — no paradox name, hook, art key or short title | FR-API-18 |
| AT-CNT-12 | Attempt to change a published event's slug | Admin confirmation required with a warning about the frontend mapping | FR-API-19 |

## 17.14 Security, audit and analytics

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-SEC-01 | Plain HTTP request | Rejected | NFR-SEC-5 |
| AT-SEC-02 | Every frontend validation rule bypassed by calling the API directly | All re-enforced server-side | NFR-SEC-6, FR-API-29 |
| AT-SEC-03 | SQL injection attempted in every text input | No injection possible; parameterised queries throughout | NFR-SEC-7 |
| AT-SEC-04 | Script tag submitted and rendered in an admin view | Escaped, not executed | NFR-SEC-7 |
| AT-SEC-05 | State-changing request without a CSRF token | Rejected | NFR-SEC-7 |
| AT-SEC-06 | Executable uploaded as a result file or evidence | Rejected on type validation; stored outside the web root; not servable as executable | FR-SEC-1 |
| AT-SEC-07 | Uploaded filename inspected after storage | System-generated, not taken from the upload | FR-SEC-1 |
| AT-SEC-08 | Secrets searched for in source control, logs and API responses | None present | NFR-SEC-4 |
| AT-SEC-09 | Suspicious pattern detected | Flag raised for human review; **no automatic block, reversal or cancellation** | FR-SEC-3 |
| AT-AUD-01 | Each audited category in FR-AUD-1 exercised | A record exists for every one | FR-AUD-1 |
| AT-AUD-02 | Audit record inspected | Carries actor, actor type, participant, entity IDs, action, reason, previous and new status, correlation ID, timestamp and source address | FR-AUD-2 |
| AT-AUD-03 | One business event traced by correlation ID | Every resulting audit and ledger record retrievable together | FR-AUD-2, FR-LDG-3 |
| AT-AUD-04 | Staff member views their own history | Visible | FR-AUD-5 |
| AT-AUD-05 | **Per-actor flag rates reviewed** | Outlier proctors surfaced | FR-AUD-6, FR-ANL-9, FR-ANL-10 |
| AT-ANL-01 | Registration funnel requested per event | Registered → paid → confirmed → checked-in, with drop-off counts and percentages | FR-ANL-5, FR-ANL-6 |
| AT-ANL-02 | Team-event funnel inspected | Shows teams that paid but never confirmed, with the reason | FR-ANL-7 |
| AT-ANL-03 | **Coin circulation report balances** | Issued minus every removal route equals coins in circulation; **rounding surplus from team splitting reported** | FR-ANL-12, FR-ANL-13 |
| AT-ANL-04 | Circulation report deliberately broken | Imbalance surfaced prominently, not absorbed | FR-ANL-13 |
| AT-ANL-05 | Active holds report requested | Lists every active hold with type, participant, amount and age | FR-ANL-14 |
| AT-ANL-06 | Dashboard figure drilled into | Underlying records reachable | FR-ANL-3 |
| AT-ANL-07 | Event Coordinator exports registrations | Only their assigned events | FR-ANL-23 |
| AT-ANL-08 | Any export generated | Audited with requesting Admin, scope and timestamp | FR-ANL-22 |
| AT-ANL-09 | Close-out report requested | Three flows reconciled, circulation balanced, holds resolved, flags resolved, events `SETTLED`, outstanding discrepancies listed | FR-ANL-20 |

## 17.15 Review-added requirements

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-RBAC-18 | Event Coordinator granted `SIDEQUEST_MANAGE` only | Can configure SideQuest; **cannot approve attempts** | FR-RBAC-3b |
| AT-RBAC-19 | Event Coordinator granted `SIDEQUEST_REVIEW` only | Can approve attempts; **cannot change configuration** | FR-RBAC-3b |
| AT-RBAC-20 | Admin views an account's grants | Every permission held, with scope and expiry | FR-RBAC-3d |
| AT-SQ-37 | No pass threshold configured; attempt approved | Counts as a pass; challenge assigned | FR-SQ-51a |
| AT-SQ-38 | Threshold configured; result below it | `REJECTED` naming the unmet threshold; no reward; **still counts against the daily limit** | FR-SQ-51c |
| AT-SQ-39 | Participant's second festival day, first SideQuest passed | First-completion reward **not** paid again — once per festival; tier reward alone is paid | FR-SQ-51, FR-SQ-51e |
| AT-SQ-39a | First approved completion with a 50-coin tier reward and a 25-coin first-completion reward | **75 coins total**, as **two separate ledger entries** sharing one correlation ID | FR-SQ-51, FR-SQ-51d |
| AT-SQ-40 | Result row whose external handle matches no attempt | Reported unmatched; manually bindable with a reason; bound attempt requires review before reward | FR-SQ-35d |
| AT-SQ-41 | Result file matched after the external handle is removed | Falls back to **nothing**; name matching refused | FR-SQ-35e |
| AT-SQ-42 | Returning participant checked in | External handle pre-filled from the stored mapping | FR-SQ-35c |
| AT-SQ-43 | Board with prizes disabled settled | Standings finalised; **no coins issued** | FR-SQ-63a, FR-SQ-63b |
| AT-SQ-44 | Tie for a paying rank, `SHARE` configured | Reward split, rounded up | FR-SQ-63a |
| AT-SQ-45 | Tier with fewer approved attempts than the minimum-participation setting | Board pays nothing | FR-SQ-63a |
| AT-SQ-45a | Leaderboard reward entry inspected in the ledger | Type is **`LEADERBOARD_REWARD`**, not `QUEST_REWARD` or `WINNER_REWARD` | FR-SQ-64a |
| AT-SQ-45b | Leaderboard reward entry fields inspected | Carries day, activity, tier, rank, config version and a board-and-rank idempotency key | FR-SQ-64b |
| AT-SQ-45c | Settlement attempted with a flagged attempt unresolved for that day | **Board does not pay**; settlement blocked until resolved or force-settled | FR-SQ-64c |
| AT-SQ-45d | Settlement re-run for an already-settled board | No duplicate rewards | FR-SQ-64b |
| AT-SQ-45e | Circulation report inspected | Leaderboard payouts reported separately from attempt rewards and event winner rewards | FR-SQ-64a, FR-ANL-12 |
| AT-SQ-46 | Attempt entered retrospectively after a connectivity failure | Marked as retrospectively entered; requires review; distinct in reporting | FR-SYS-11 |
| AT-CHL-19 | Clean import with no flag, review not yet done | **No challenge assigned.** Assignment waits for `APPROVED` | FR-CHL-11a |
| AT-CHL-20 | Attempt approved at 19:00 | Challenge assigned at approval, with its **full relative window** measured from that moment | FR-CHL-11c, FR-CHL-11d |
| AT-CHL-21 | Attempt approved so late that the configured window would be clamped below the usable minimum | **No challenge assigned**; the attempt's SideQuest reward is still paid | FR-CHL-11e |
| AT-CHL-22 | Order of operations traced for an approved attempt | Upload → validation → review → `APPROVED` → rewards credited → challenge assigned, in that sequence | FR-CHL-11b |
| AT-PRD-16 | Prediction hold left while its market is unsettled for days | **Not released by any timer** | FR-LDG-19, FR-PRD-19 |
| AT-PRD-17 | Market never settled | Appears in the active-holds and close-out reports until Admin voids it | FR-LDG-19a |
| AT-TOP-15 | Coins in circulation exceed the coin value of remaining stock | Figure reported on the dashboard | FR-TOP-6a |
| AT-TOP-16 | Stock-aware guard enabled and its threshold crossed | Top-ups close automatically | FR-TOP-6b |
| AT-TOP-17 | Stock-aware guard left at its default | **Off**; behaviour unchanged | FR-TOP-6b |
| AT-TOP-18 | Top-up disclosure text inspected | Includes **"subject to availability"** alongside the other three terms | FR-TOP-22 |
| AT-RDM-16 | Operator enters a participant's redemption code | Name and item shown before confirmation | FR-RDM-12a |
| AT-RDM-17 | Same redemption code entered twice | Second attempt refused; code not reusable | FR-RDM-12b |
| AT-RDM-18 | Redemption code after its hold expires | Refused | FR-RDM-12b |
| AT-RDM-19 | Confirmation by pending-holds selection | Same effect as code entry; audited with the operating staff member | FR-RDM-12c |
| AT-RDM-20 | Connectivity lost at a stall | **Redemption stops.** No offline path exists | FR-SYS-9, FR-SYS-10 |
| AT-ACM-16 | Applicant tries to pay for 2 of 3 covered nights | Refused; charge is flat and not pro-rated | FR-ACM-12a |
| AT-ACM-17 | Arrival date outside the configured covered period | Rejected on validation | FR-ACM-12b |
| AT-ACM-18 | Application submitted when accommodation capacity is exhausted | **Refused at submission**; no payment taken | FR-ACM-12d |
| AT-PAY-21 | Four paid events selected in one submission | **One combined checkout** for the full total; one gateway payment; one order | FR-PAY-3a, FR-PAY-3b |
| AT-PAY-22 | Payment record inspected for a registration order | `target_type` is `REGISTRATION_ORDER`; **never** an individual registration | FR-PAY-3e, FR-DATA-3a |
| AT-PAY-23 | Order total compared against its line items | Equal; a seeded mismatch is surfaced in reconciliation | FR-DATA-2b, FR-ANL-16a |
| AT-PAY-24 | Order paid but a child registration left unmarked | Reported as an order-level discrepancy | FR-ANL-16a |
| AT-PAY-25 | Expired order checked for stale reservations | No `ACTIVE` reservation remains; any such case reported | FR-ANL-16a |
| AT-PAY-26 | Missed webhook on a paid order resolved by Admin | Child registrations advanced **through the normal idempotent path**, not by direct data edit | FR-ANL-17 |
| AT-API-01 | Staff QR scan attempted with the camera unavailable | Manual entry of SAP ID or Unique User ID available for every scan | FR-API-31b |
| AT-API-02 | Staff endpoints opened on a mobile browser | Check-in, lab check-in, attempt start and redemption confirmation all usable | FR-API-31a |
| AT-SYS-01 | Offline queueing sought for any staff action | None exists | FR-SYS-9 |

## 17.16 Scale, platform neutrality and approval gates

| ID | Test | Expected | Req |
|---|---|---|---|
| AT-SYS-02 | Load test at the confirmed figures — 2,000 accounts, 5,000 registrations, 300 concurrent users | Public content endpoints hold 300 ms at p95; registration completes | NFR-SYS-2, NFR-API-1 |
| AT-SYS-03 | Each of the five named spike points driven at peak | All responsive; none degrades another | NFR-SYS-2a, NFR-SYS-4 |
| AT-SYS-04 | Public browsing traffic driven at peak while registration opens | Registration path unaffected | NFR-SYS-4 |
| AT-SYS-05 | Staff check-in, lab and redemption traffic driven alongside participant browsing | Neither contends with the other | NFR-SYS-4 |
| AT-SYS-06 | Reports computed at the confirmed data volumes | Synchronous computation acceptable; no job queue required unless measurement says otherwise | NFR-SYS-3 |
| AT-SQ-47 | Codebase searched for a hardcoded external typing platform | **None found.** No vendor name in any constraint, enum or schema | FR-SQ-3a |
| AT-SQ-48 | Import pipeline's input source swapped from file upload to a stub API pull | Attempts, validation, review, leaderboards and rewards all work **unchanged** | FR-SQ-3c, FR-SQ-35 |
| AT-SQ-49 | Imported result fields checked against the leaderboard ranking basis | Every field ranking depends on is present | FR-SQ-3d, FR-SQ-62 |
| AT-SQ-50 | Excel upload exercised as the v1 ingest path | Mandatory path works end to end | FR-SQ-3b |
| AT-SQ-51 | Mystery Quest config left in `PENDING_APPROVAL` | **Not offered to participants**, however scheduled | FR-SQ-56a, FR-DATA-11a |
| AT-SQ-52 | Mystery Quest attempt inspected | References the config **and its version**; carries activity kind and verification method | FR-SQ-56b, FR-DATA-11b |
| AT-SQ-53 | `IN_SYSTEM` clue-solving config fetched through a participant endpoint | **`expected_answer` absent** from the response | FR-DATA-11c |
| AT-CHL-23 | Pool submitted with fees, then Admin approves | Pool, rewards and fees approved **as one package** | FR-CHL-7a |
| AT-CHL-24 | SideQuest Manager attempts to approve their own pool | Refused; Admin only | FR-CHL-3, §2.4 |
| AT-REG-21 | Child registration's paid marker checked after its order's payment confirms | `is_paid` set with `paid_at`; discrepancy checks in FR-ANL-16a evaluable | FR-REG-6b, FR-ANL-16a |
| AT-REG-22 | A child registration seeded as paid with no paid parent order | Reported as an order-level discrepancy | FR-ANL-16a |

---

# 18. Deployment and Release Checklist

There is **one release**, not a demo release and a final release. The placeholder events currently on the public site are replaced by Admin-created events through configuration (§4.1); no code change or redeployment accompanies that transition.

## 18.1 Before writing code

| | Item |
|---|---|
| ☐ | Technology stack chosen and recorded (§1.4), satisfying NFR-SYS-1 |
| ☐ | Repository created, with this document committed under `docs/` |
| ☐ | Database provisioned, with a separate instance or schema for development |
| ☐ | Payment gateway account created in **test mode**; test keys obtained |
| ☐ | Email sending provider configured, with a verified sender domain |
| ☐ | File storage location decided, outside the web root (FR-SEC-1) |
| ☐ | Secret management decided; no secrets in source control (NFR-SEC-4) |
| ☐ | Team A given §15 (API requirements) and §15.7 (changes required of them) |

## 18.2 Database and ledger integrity

| | Item |
|---|---|
| ☐ | Ledger table created with a **unique constraint on `idempotency_key`** (FR-DATA-5) |
| ☐ | **Application database role has `INSERT`/`SELECT` but no `UPDATE`/`DELETE` on the ledger** (FR-DATA-6) |
| ☐ | Same append-only privileges applied to the audit table (FR-DATA-16) |
| ☐ | Unique constraint preventing duplicate active registration per participant and event (FR-DATA-2) |
| ☐ | **Unique constraint preventing two line items for the same event in one order** (FR-DATA-2a) |
| ☐ | **Unique constraint preventing two `ACTIVE` capacity reservations per order and event** (FR-DATA-2d) |
| ☐ | **`Registration.is_paid` present** and set from the parent order's payment, not inferred from `state` (FR-REG-6b) |
| ☐ | **`MysteryQuestConfig` present**, versioned, with an approval state and `approved_by` (FR-DATA-11a) |
| ☐ | **`Attempt` carries difficulty for both quest types**, plus Mystery config reference, version, activity kind and verification method |
| ☐ | **`expected_answer` excluded from every participant-facing response** (FR-DATA-11c) |
| ☐ | **Order total equals the sum of its line items**, checked in code and in reconciliation (FR-DATA-2b) |
| ☐ | **Payment `target_type` for the registration flow is `REGISTRATION_ORDER`**, never an individual registration (FR-DATA-3a) |
| ☐ | Available capacity computable as limit minus occupancies minus `ACTIVE` reservations (FR-DATA-2c) |
| ☐ | Unique constraint preventing two active team memberships per participant and event (FR-DATA-3) |
| ☐ | Unique constraint on `gateway_payment_id` (FR-DATA-4) |
| ☐ | Unique constraints preventing double reward per attempt and per challenge assignment (FR-DATA-9, FR-DATA-12) |
| ☐ | Unique constraint preventing double accommodation per person (FR-DATA-14) |
| ☐ | Gender uniformity enforced per accommodation application (FR-DATA-15) |
| ☐ | Foreign keys in place throughout (FR-DATA-24) |
| ☐ | All money stored as integer paise; all coins as integers; **no floating point** (FR-DATA-19) |
| ☐ | Indexes created per FR-DATA-7 and FR-DATA-17 |
| ☐ | Ledger-replay check: balances recomputed from entries match reported balances (AT-PAY-07) |

## 18.3 Configuration before opening registration

| | Item |
|---|---|
| ☐ | Festival start and end dates set, or deliberately left unannounced |
| ☐ | Day labels set; `provisional` flag set correctly |
| ☐ | Parent exhibits and Registerable Events created, replacing the placeholder list |
| ☐ | Per event: mode, team sizes, fee, capacity, Base Coins, winner coins, slots, venue, eligibility, registration window, **roster lock** |
| ☐ | Event Coordinators assigned to their events (FR-RBAC-6) |
| ☐ | **Rupee-to-coin conversion rate entered** — top-ups are refused until it is (FR-TOP-3) |
| ☐ | Top-up minimum and per-participant maximum set |
| ☐ | **Coin expiry timestamp set, or deliberately left unset** (FR-TOP-19b) |
| ☐ | Manual adjustment approval threshold set |
| ☐ | SideQuest configured as a Registerable Event (FR-SQ-2) |
| ☐ | SideQuest operating window set per day |
| ☐ | Daily attempt limits set; difficulty tiers and their rewards configured |
| ☐ | **SideQuest pass thresholds** set per tier, or deliberately left unset (FR-SQ-51b) |
| ☐ | **Leaderboard reward table** configured per activity and level, or rewards deliberately disabled (FR-SQ-63a) |
| ☐ | **Ranking confirmed as accuracy-then-time** — not reconfigured, since it is fixed (FR-SQ-62a) |
| ☐ | **External platform chosen** (deferred — FR-SQ-3a); a real export obtained and the importer tested against it (FR-SQ-35a) |
| ☐ | **Excel template published to staff** carrying all ten minimum fields (FR-SQ-30), so hand-prepared files match on the first attempt |
| ☐ | **Importer tested against a hand-edited file**, not only a clean vendor export (FR-SQ-28b) |
| ☐ | **Accuracy and time taken confirmed present** in every import, since the ranking depends on them (FR-SQ-62c) |
| ☐ | **Tie handling beyond accuracy and time configured** per board (FR-SQ-62b) |
| ☐ | Lab terminals registered (FR-SQ-19) |
| ☐ | Challenge pools created, **approved by Admin**, and activated |
| ☐ | **Every challenge carries either `is_free: true` or a positive whole-coin fee** — no challenge left unset (FR-CHL-7f) |
| ☐ | **Challenge acceptance and completion offsets** set (FR-CHL-11c) |
| ☐ | Accommodation: open/closed, charge per person, nights covered, eligibility, capacity |
| ☐ | Inventory items created with stock, coin prices and vendor assignments |
| ☐ | Vendor accounts created and QR codes printed |
| ☐ | Staff accounts created; roles assigned; Proctor permissions ready to grant |
| ☐ | Sponsors, speakers, FAQ populated |
| ☐ | Email templates reviewed |
| ☐ | Session timeouts, OTP window, **redemption hold expiry**, payment timeout, data retention period set |
| ☐ | **Stock-aware top-up guard** deliberately enabled or left off (FR-TOP-6b) |
| ☐ | Hosting sized against the **confirmed** scale figures in §1.8.1 (NFR-SYS-2) |
| ☐ | **Venue connectivity assessed**; stall siting and manual fallbacks agreed with staff (§1.8.2) |

## 18.4 Pre-launch verification

| | Item |
|---|---|
| ☐ | **Every acceptance test in §17 passes** |
| ☐ | Payment gateway exercised end to end in test mode for all three flows |
| ☐ | **Webhook signature verification confirmed to reject a forged webhook** (AT-PAY-03) |
| ☐ | **Webhook replayed three times; single effect confirmed** (AT-PAY-04) |
| ☐ | Concurrency tested: simultaneous last-place confirmation, simultaneous redemption of the last unit, simultaneous spend of one balance (AT-REG-08, AT-RDM-09, AT-PAY-10) |
| ☐ | **Two simultaneous multi-event checkouts competing for one last place** — exactly one reserves it (AT-REG-03f) |
| ☐ | **Combined checkout exercised end to end**: three events, one payment, three child registrations advancing independently (AT-REG-03a–d) |
| ☐ | **Blocked checkout confirmed to persist no order and reserve nothing** (AT-REG-03) |
| ☐ | **Expired order confirmed to release every reserved place at once** (AT-REG-03e) |
| ☐ | **Challenge assignment confirmed to wait for review approval**, not fire on import (AT-CHL-19) |
| ☐ | **Coins confirmed still spendable after the festival end date** where no expiry timestamp has been reached (AT-TOP-11) |
| ☐ | **Leaderboard payouts confirmed to use `LEADERBOARD_REWARD`** (AT-SQ-45a) |
| ☐ | **No external typing platform hardcoded anywhere** (AT-SQ-47) |
| ☐ | **Import source confirmed swappable** against a stub API pull (AT-SQ-48) |
| ☐ | **Load test at the confirmed scale figures**, with the five spike points driven (AT-SYS-02, AT-SYS-03) |
| ☐ | **Approval gates confirmed**: unapproved pool and unapproved Mystery Quest config both unofferable (AT-CHL-24, AT-SQ-51) |
| ☐ | Email delivery confirmed for OTP, QR delivery and payment confirmation |
| ☐ | **Password reset exercised end to end** on both an NMIMS and an external account (AT-ACC-21 to AT-ACC-26) |
| ☐ | **Reset endpoint confirmed not to leak account existence**, including response timing (AT-ACC-22) |
| ☐ | **OTP purposes confirmed non-interchangeable** (AT-ACC-27, AT-ACC-28) |
| ☐ | **Staff setup-link flow exercised**: link issued, used, reused, expired, reissued (AT-ACC-36 to AT-ACC-41) |
| ☐ | **Temporary passwords confirmed random and non-repeating** across accounts and reissues (AT-ACC-42, AT-ACC-43) |
| ☐ | **Security-state enforcement verified by calling the API directly**, bypassing the frontend, on a participant endpoint, a staff endpoint and an admin endpoint (AT-ACC-46, AT-ACC-47, AT-ACC-50) |
| ☐ | **Deny-by-default confirmed**: a newly added authenticated endpoint is blocked for a restricted account with no annotation (AT-ACC-49) |
| ☐ | **Server-side session invalidation confirmed by cookie replay** (AT-ACC-54) |
| ☐ | QR generation, scanning and event-scoping confirmed (FR-REG-21, FR-REG-22) |
| ☐ | Result import exercised with a real file from the external platform |
| ☐ | **Participant result upload confirmed to be rejected** (AT-SQ-14) |
| ☐ | Role matrix (§2.4) verified cell by cell against the running system |
| ☐ | **Ledger and audit delete attempts confirmed to fail at the database level** (AT-RBAC-14, AT-RBAC-15) |
| ☐ | Coin circulation report balances (AT-ANL-03) |
| ☐ | Warden export generated and reviewed by the hostel office before it is needed |
| ☐ | Backups configured and a restore tested |
| ☐ | Monitoring and error alerting in place |
| ☐ | Scheduled jobs verified: hold release, expiry sweep, payment timeout, daily settlement, leaderboard rollover |
| ☐ | Team A integrated against the real API; §15.7 items 1, 2, 3 and 10 complete (FR-API-31) |
| ☐ | Load check on public content endpoints (NFR-API-1) |
| ☐ | Gateway switched from test to live keys; one small live payment verified and reconciled |

## 18.5 During the festival — daily operations

| | Item, each day |
|---|---|
| ☐ | Operating window for the day confirmed |
| ☐ | Mystery Quest for the day configured and **Admin-approved**, if any (FR-SQ-56) |
| ☐ | Challenge pool for the day active and approved |
| ☐ | Proctor permissions granted for the day's shifts |
| ☐ | Terminal list checked; out-of-service terminals marked |
| ☐ | Mid-day: unresolved flagged attempts reviewed |
| ☐ | End of day: **all flags resolved or force-settled**, then daily settlement run (FR-SQ-45) |
| ☐ | End of day: leaderboard settled |
| ☐ | End of day: payment reconciliation run for all three flows |
| ☐ | End of day: active holds reviewed; aged holds investigated |
| ☐ | End of day: stock levels reviewed; low-stock items restocked or withdrawn |
| ☐ | End of day: failed email deliveries reviewed |
| ☐ | Before roster lock: at-risk teams report run and outstanding members chased (FR-TEAM-45) |

## 18.6 Close-out

| | Item |
|---|---|
| ☐ | All events moved to `ADMIN_FINALIZED`, winners finalised, winner rewards issued |
| ☐ | All events moved to `SETTLED` |
| ☐ | All flagged attempts resolved or force-settled with reasons |
| ☐ | All holds in a terminal state (FR-ANL-14) |
| ☐ | Coin expiry timestamp reached or deliberately extended; spending state confirmed (FR-TOP-19c) |
| ☐ | Expiry sweep run, if an expiry timestamp was configured |
| ☐ | **Close-out report produced** (FR-ANL-20) |
| ☐ | All three payment flows reconciled against the gateway, discrepancies resolved or documented |
| ☐ | Vendor reconciliation complete; coins-versus-stock divergences explained |
| ☐ | Unrecovered reversal shortfalls documented (FR-ANL-19) |
| ☐ | Final exports taken: registrations, attendance, payments, ledger, attempts, challenges, predictions, vendor settlements, accommodation, audit log |
| ☐ | Data retention period applied; participant personal data purged on schedule, ledger and audit retained pseudonymised (NFR-PRIV-3) |
| ☐ | Gateway live keys rotated or revoked |
| ☐ | Post-festival review: defects found, decisions that did not work, notes for next year |

## 18.7 Rollback

**FR-SYS-7.** Any deployment **must** be rollback-capable. Because the ledger and audit log are append-only, a rollback of application code **must not** require deleting ledger or audit rows.

**FR-SYS-8.** Database migrations **must** be forward-only in effect: a migration that cannot be reversed without data loss **must** be applied only outside registration and festival hours, with a verified backup taken immediately beforehand.

---

# Appendix A — Decisions Log

Every decision below was taken during requirements discussion and is binding. Recorded so that a reader can see what was chosen and what was explicitly rejected.

| # | Decision | Rejected alternative |
|---|---|---|
| A-01 | Unified backend: one codebase, one database, SideQuest included | Separate SideQuest service over APIs, as SQCE v1.1 assumed |
| A-02 | Team B builds no participant-facing UI; Team A consumes APIs | — |
| A-03 | Technology stack deferred until implementation begins | Fixing it in this document |
| A-04 | Festival dates Admin-configurable; number of days variable | Hardcoding three days as the frontend currently does |
| A-05 | Roles: Admin, Coin Manager, SideQuest Manager, Event Coordinator, Volunteer, Vendor, Participant | A separate Super Admin tier above Admin |
| A-06 | Proctor is a grantable permission, not a role | A permanent Proctor role |
| A-07 | SideQuest Manager is a distinct role | Folding SideQuest config into Event Coordinator |
| A-08 | Event Coordinator has no SideQuest config rights without an explicit grant | Coordinators managing everything |
| A-09 | Two-level event hierarchy: Parent Exhibit → Registerable Event; Admin decides the grouping | Fixing "11 exhibits" or "15 events" in the specification |
| A-10 | Coins cannot pay registration fees; three isolated real-money flows | Coins as a payment currency |
| A-11 | Only verified gateway webhooks confirm payment | Trusting a client-side success page |
| A-12 | Append-only ledger with database-enforced idempotency keys | Mutable balances |
| A-13 | Multi-event registration in one submission, fanned out into one record per event, grouped under one `RegistrationOrder` | One registration covering several events, as the frontend currently models it |
| A-14 | Every team member must have an activated account, invited by SAP ID or Unique User ID, and must accept | Name-only teammates, as the frontend currently collects |
| A-15 | Teams must not mix NMIMS and external participants | Mixed teams |
| A-16 | External participants may lead teams and pay | NMIMS-only leadership |
| A-17 | A participant may be on teams for different events, never two teams for one event | — |
| A-18 | Only the leader manages the roster; members cannot leave voluntarily | Member-initiated departure |
| A-19 | Admin-set roster lock; unconfirmed registrations become `VOID` at lock, with no coins and no refund | Indefinite roster changes |
| A-20 | Team leader pays the whole fee | Per-member payment collection |
| A-21 | Team coin rewards split equally, fractions rounded **up** | Rounding down, or leaving remainders unassigned |
| A-22 | Two signup paths: NMIMS by SAP ID with email OTP; external by Admin approval with ID upload | A single signup path |
| A-22a | **Both paths verify the email by OTP first.** External then passes a second gate, Admin approval, so an application reaches the queue only once its email is proven | Activating external accounts on Admin approval alone, leaving their email unverified |
| A-22b | **Password reset: request → OTP to the registered email → new password entered twice → sessions invalidated → redirect to login → sign in with new credentials.** No automatic sign-in | Staff-mediated resets only; auto-login after reset |
| A-22c | **Staff credentials are created by Admin.** Preferred mechanism: a **short-lived single-use password-setup link**, so no password is ever transmitted. Fallback where a link cannot be used: a **cryptographically random, never-reused, expiring temporary password**, shown to Admin once, with an immediate forced change | Admin choosing or typing passwords; reusing an initial password; sharing a password through chat where a link would serve |
| A-22d | **`PENDING_PASSWORD_SETUP`, `MUST_CHANGE_PASSWORD` and `FORCE_PASSWORD_RESET` are account-level security states enforced server-side on every protected endpoint, deny-by-default, in a single enforcement layer** | Per-endpoint opt-in; relying on frontend navigation or a redirect to restrict access |
| A-22e | **Session invalidation is destructive server-side.** Clearing a cookie or redirecting the client is not invalidation; a replayed session identifier must be rejected | Treating a frontend redirect or cookie clear as sufficient |
| A-23 | Unique User ID issued to every participant as the universal key | SAP ID as the only identity key, which excludes external participants |
| A-24 | One QR per event registration | A single universal participant QR |
| A-25 | SideQuest is itself a Registerable Event with its own QR | A separate identity QR for the lab |
| A-26 | Check-in marks attendance only; no coins | Rewarding check-in |
| A-27 | No waitlist at capacity; Admin may raise the cap | Waitlist queues |
| A-28 | **No clash detection** between concurrent events | Blocking or warning on clashes |
| A-29 | No participant cancellation; no refunds on registration | Self-service cancellation |
| A-30 | Admin may cancel with a mandatory reason; Base Coins reversed; no refund | — |
| A-31 | Typing Quest scored by **external software**, results imported from file | In-browser typing with keystroke-cadence anti-cheat, as SQCE v1.1 specified |
| A-32 | **Participants cannot upload results**; staff only | Allowing participant upload, as an earlier draft did |
| A-33 | Difficulty tiers retained (Easy, Medium, Programmer), played externally | Dropping tiers |
| A-34 | **Mystery Quest is in scope for v1**, with its own difficulty levels, seven supported activity kinds and three verification methods; content Admin-configurable per day, Admin approval required before activation | Treating it as optional or deferred, or fixing its content in this document |
| A-35 | Daily leaderboards retained, isolated per day | Dropping leaderboards |
| A-36 | Operating window Admin- and SideQuest-Manager-configurable per day | A fixed 09:00–17:00 IST window |
| A-37 | Unresolved flags never auto-rewarded; Admin may force-settle with a mandatory reason | A timeout resolving in the participant's favour |
| A-38 | Post-reward flags create reversal requests; original transaction never deleted | Automatic clawback |
| A-39 | Challenge acceptance fee Admin-configurable, default 0 | A fixed 5-coin fee, as SQCE v1.1 had |
| A-40 | Predictions carried over from the Event Coin SRS unchanged | Redesigning predictions |
| A-41 | Conversion rate Admin-configurable, deliberately unset in this document | Fixing a rate |
| A-42 | Top-ups non-refundable; coins never convertible to money | Any refund path |
| A-43 | **Expiry governed solely by an Admin-configured timestamp.** The festival end date has no implicit effect on coin validity. Admin may set, change, extend or scope it to a campaign | Automatic voiding at festival end (an earlier draft of this document, now overruled) |
| A-44 | **Expiry and non-refundability disclosed at the point of purchase** | Leaving the terms undisclosed |
| A-45 | Vendors are the volunteer team; **no real money flows to vendors** | Vendor payouts |
| A-46 | Vendor account represents a stall, not a person; Admin-created | Vendor self-signup, or per-person vendor accounts |
| A-47 | Vendor owns the QR; the participant scans it | Vendor scanning the participant |
| A-48 | Inventory tracked per item; redemption blocked at zero stock | Untracked stock |
| A-49 | Accommodation for 1 to 4 people; solo permitted | Groups of exactly four |
| A-50 | Gender collected per person; **groups must be single-gender** | Mixed groups |
| A-51 | No in-system room assignment; Excel export for the warden | Building room allocation |
| A-52 | Accommodation non-refundable through the system | A refund path |
| A-53 | Admin manages sponsors, speakers, announcements and FAQ via API | Leaving them hardcoded in the frontend |
| A-54 | Team A keeps the About narrative and all editorial/visual fields | A full CMS for static text |
| A-55 | **Email is the only notification channel** | SMS or push |
| A-56 | One release, not a demo release; placeholder events replaced by configuration | A separate demo milestone and checklist |
| A-57 | One monolithic SRS as the single source of truth | A core document with module annexes |

Decisions below were taken on 5 December 2026, after the first baseline and an independent builder review. Three of them **overrule** earlier calls in this document; those are marked in Appendix B.

| # | Decision | Rejected alternative |
|---|---|---|
| A-58 | **One combined checkout per submission**, modelled as a `RegistrationOrder` with one line item and one child registration per event (§3.1.1, §5.2a) | Separate per-event checkouts (overrules B-32) |
| A-59 | **All-or-nothing pre-payment validation.** Every selected event validated and its capacity reserved before payment; any failure blocks the whole checkout | Letting a partial submission proceed and reporting per-event failures afterwards |
| A-60 | Confirmation, Base Coins and QR codes remain **independent per child registration** after the combined payment | Confirming the whole order at once |
| A-61 | **Daily challenge assigned only after human review approval**, with deadlines relative to assignment (§8.5) | Assignment on clean import (overrules B-23) |
| A-62 | **Coin expiry governed solely by the Admin-configured timestamp**; the festival end date has no implicit effect. Admin may set, change, extend, or scope it to a campaign or coin group | Automatic voiding at festival end (overrules the earlier FR-TOP-19) |
| A-63 | **Dedicated `LEADERBOARD_REWARD` ledger type** for leaderboard payouts, separable from attempt and winner rewards | Reusing `QUEST_REWARD` or `WINNER_REWARD` |
| A-64 | **Mystery Quest is in scope for v1**, with its own difficulty levels, seven supported activity kinds, three verification methods, and Admin approval before activation | Treating it as optional, deferred, or mechanically unspecified |
| A-65 | **Scale confirmed:** 2,000 accounts, 5,000 registrations, 300 peak concurrent users, ≥1,000 expected registrations, with named spike points (NFR-SYS-2, NFR-SYS-2a) | Leaving "festival load" undefined (supersedes B-33) |
| A-66 | **Venue internet is available.** No offline queueing; redemption stops if connectivity fails | Building offline queueing |
| A-67 | **External typing platform deferred and not hardcoded.** Excel upload mandatory for v1; the import pipeline's input source must be replaceable | Committing to HackerRank or any named vendor |
| A-68 | **Challenge acceptance fee approval chain:** SideQuest Manager proposes, Admin approves the pool *and its fees* before activation. Fee configurable per challenge or per pool, default 0, forfeit on every failure path, and never netted against the reward | A fee settable without Admin approval, or netted against the reward |
| A-69 | **First-completion reward once per participant for the whole festival**, paid in addition to the tier reward, as two separate ledger entries | Once per day, or replacing the tier reward |
| A-70 | **Participant-requested refunds must not exist in the UI or the API** for any of the three flows. Gateway-side reversals, duplicate charges and legal or technical corrections remain available to Admin and authorised Coin Manager workflows, as linked reversal transactions | A participant-facing refund path of any kind |
| A-71 | **Document status: "Functionally baselined; technology stack pending final selection."** §1.4 stays explicitly deferred; the candidate table is not a recommendation | Declaring the document baselined for implementation while the stack is open |
| A-72 | **Mandatory v1 result process** (§7.7.0): participant completes → staff prepare/update the Excel by hand → staff upload → validate and store → **leaderboard rankings generated** → coins after review approval | Assuming an automated feed, or requiring a byte-exact vendor export |
| A-73 | **Minimum Excel fields fixed** (FR-SQ-30): Unique User ID, SAP ID where applicable, name, SideQuest/Event ID, festival day, attempt number, difficulty level, accuracy, time taken, terminal ID where applicable | Leaving the import contract to the chosen platform's export |
| A-74 | **Leaderboard ranking fixed**: accuracy first, time taken as tie-breaker, Admin-configured handling only for ties surviving both | A fully Admin-configurable ranking basis |
| A-75 | **Acceptance fee is a whole-coin amount, with no default.** Zero is permitted only where the challenge carries an explicit `is_free` flag | A fee silently defaulting to zero |
| A-76 | **Accommodation payments non-refundable both inside and outside the system.** Rejection records a reason and notifies, promises nothing, processes nothing, and no automated gateway-refund path exists | Handling refunds offline on the system's behalf |
| A-77 | **Rankings are published before coins are paid** — ranking on import, reward on review approval | Withholding rankings until review completes |
| A-78 | **Technology stack accepted** (supersedes FR-SYS-13's original wording, §1.4): Django 5.2 LTS + DRF, Python 3.12/3.13, managed PostgreSQL 17 or 18, Celery + Redis, DigitalOcean (Bangalore). Payment gateway remains the one open item; §1.4 will be rewritten in full once it is onboarded | Leaving §1.4 to read as if no stack decision had been made |

# Appendix B — Builder's Calls

These were **not** specified by the project owner. They are the author's decisions, made to keep the specification complete, and are listed separately so they can be overridden on review.

| # | Call | Reasoning |
|---|---|---|
| B-01 | External-applicant rejection: email with optional Admin note; reapplication permitted; Admin queue has approve/reject with a reason field; all audited | The owner confirmed nothing is at financial risk on rejection but did not specify notification or reapplication |
| B-02 | Admin-initiated cancellation exists, with mandatory reason, Base Coin reversal and no refund | The owner specified a `cancellation status` field and no refunds, but no actor or policy. Without this the field would be meaningless |
| B-03 | Vendor is a distinct role whose account represents the stall; Volunteers on shift operate it | The owner said "whatever is best for the vendor" and separately that vendors are the volunteer team. A stall needs one durable identity and QR across changing shifts |
| B-04 | Accommodation groups must be single-gender; per-person charge and nights Admin-configurable | The owner specified collecting gender but not enforcement. NMIMS hostels are gender-segregated, so a mixed group cannot be housed and would create work for the warden |
| B-05 | Top-up minimum and per-participant maximum, Admin-configurable, defaulting to no cap | Unspecified. A cap bounds fraud exposure and the size of the coin float |
| B-06 | Accommodation payment is a third isolated money flow | The owner specified two flows explicitly; accommodation payment needs the same isolation for its own reconciliation |
| B-07 | Event Coordinator submits results; Admin finalises and `WINNER_REWARD` issues on finalisation | Carried forward from the Event Coin SRS rather than re-litigated |
| B-08 | Registration deadline and roster lock are separate Admin settings | Unspecified. Separating them costs nothing and allows either ordering |
| B-09 | SideQuest participation needs an activated account and a confirmed SideQuest registration, but no other paid event | Unspecified. Requiring another paid registration would exclude participants the quest is meant to engage |
| B-10 | One challenge per participant per day, Admin able to raise it | Unspecified beyond "assigned after the first passed SideQuest" |
| B-11 | The API contract in §15 is authoritative; Team A adapts | Team B owns the backend, and several of their current shapes conflict with decided requirements regardless |
| B-12 | No waitlist at capacity | Waitlists add queue management, notification and expiry logic for little benefit at this scale |
| B-13 | Provisional capacity holds expire so unpaid registrations do not block others | Unspecified, and without it a few abandoned payment attempts could appear to fill an event |
| B-14 | Festival-day boundaries follow Asia/Kolkata and Admin's configured days, not UTC midnight | Unspecified, and UTC boundaries would split a festival evening across two "days" for attempt limits and leaderboards |
| B-15 | Rounding surplus from team coin splitting is reported in reconciliation | Rounding up was specified; the resulting surplus needs explaining or the circulation report will not balance |
| B-16 | Stated integrity limitation on file-imported results, with a platform API pull as a future option | The owner chose external scoring with file upload; the limitation is real and better documented than discovered |
| B-17 | Password hashing must be Argon2, bcrypt or scrypt | Team A's stand-in uses SHA-256 and documents itself as a placeholder; this makes the replacement requirement explicit |
| B-18 | Participants prohibited by default from staking on predictions concerning events they are competing in | Unspecified; the conflict of interest is obvious, and Admin can override per market |
| B-19 | Soft deletion for configuration entities referenced by settled records | Unspecified; hard deletion would make historical records unexplainable |
| B-20 | Per-field error codes and a machine-readable error catalogue (§15.5) | Team A's handoff asked for per-field errors; the catalogue makes them implementable consistently |

The calls below were added after an independent review of this document by an engineer who had not seen the requirements discussion. Each closes a gap that would otherwise have been guessed at during implementation.

| # | Call | Reasoning |
|---|---|---|
| B-21 | Permissions are a **catalogue** (`PROCTOR`, `SIDEQUEST_MANAGE`, `SIDEQUEST_REVIEW`, `EVENT_MANAGE`), with configure and review split (§2.1.1) | §2.2.4 and AT-RBAC-03 relied on a "SideQuest Manager permission" that §2.3 never defined. Role-plus-one-flag cannot express it |
| B-22 | "Passing" a SideQuest = `APPROVED`, plus an **optional** Admin-configured per-tier threshold (§7.9.1) | FR-CHL-11 required a "pass" that was never defined and had no configuration field |
| ~~B-23~~ | ~~Daily challenge assigned on clean import~~ — **OVERRULED.** Assignment now waits for human review approval (FR-CHL-11a). The expired-deadline risk is handled by relative deadlines and the minimum-window refusal instead (FR-CHL-11c–e) | Owner decision, 5 Dec 2026 |
| B-24 | External-platform identity resolved by an **operator-recorded handle** captured at attempt start, joined on handle + session + date (§7.7.1) | A typing platform's export carries its own usernames, not our SAP IDs, tiers, attempt numbers or terminal IDs. This is the only option under which the terminal cross-check works |
| B-25 | Leaderboard reward **table** per activity and tier: paying ranks, amounts, tie handling, minimum participation (FR-SQ-63a) | FR-SQ-64 referred to "configured leaderboard rewards" without defining what was configurable; the prize count multiplies by tier and by day |
| B-26 | Circulation-versus-stock reporting plus an **optional, default-off** stock-aware top-up guard (§10.2.1) | Nothing tied coins sold to goods available. Reserving stock per coin would contradict the single-pool model (FR-TOP-26) |
| B-27 | Handover confirmed by the operator **entering the participant's short code**, with a pending-holds list as fallback (FR-RDM-12a–d) | FR-RDM-13 acted "on confirmation of handover" without specifying the mechanism, and §15 had no vendor endpoints |
| B-28 | **Staff and vendor endpoints** specified (§15.4a), with mobile-web and manual-entry requirements | §15 covered only public and participant calls while §5.7, §7.4 and §11.4 all describe staff actions on volunteers' own phones |
| B-29 | Hold expiry is **per type**: redemption holds expire in minutes, **prediction holds never expire** (FR-LDG-19) | One global expiry would have returned prediction stakes before their markets settled |
| B-30 | Accommodation charge is **flat**, not pro-rated by nights stayed (FR-ACM-12a–c) | Dates were collected while the charge was per person, leaving pricing ambiguous. The hostel allocates a bed for the period regardless |
| B-31 | Accommodation capacity **hard-enforced at submission** with provisional holds (FR-ACM-12d) | FR-ACM-16 would have taken real money for a bed that did not exist, then refunded it by hand |
| ~~B-32~~ | ~~One payment per registration~~ — **OVERRULED.** Replaced by one **combined checkout** per submission with a `RegistrationOrder` parent entity (§3.1.1, §5.2a) | Owner decision, 5 Dec 2026 |
| ~~B-33~~ | ~~Load assumption~~ — **SUPERSEDED by confirmed figures.** 2,000 accounts, 5,000 registrations, 300 peak concurrent, ≥1,000 expected registrations are now confirmed requirements (NFR-SYS-2). Four derived rows remain marked as assumptions | Owner confirmation, 5 Dec 2026 |
| B-34 | **No offline queueing**; manual fallback for every staff action except redemption, which stops (§1.8.2) | **CONFIRMED by the owner**, along with venue internet being available. An offline redemption followed by later entry would either double-spend or hand over goods the participant could not pay for |

The calls below were made while implementing the 5 December decisions. Each fills a detail the decision implied but did not state.

| # | Call | Reasoning |
|---|---|---|
| B-35 | **Order state machine**: `VALIDATING` → `AWAITING_PAYMENT` → `PAID` → `COMPLETED`, with `BLOCKED`, `EXPIRED` and `FAILED` (§5.2a) | The combined-checkout decision implied an order lifecycle but did not define one. `BLOCKED` persists nothing, so a failed validation leaves no orphaned orders to clean up |
| B-36 | **Pre-checkout validation endpoint** `POST /api/registrations/validate`, dry-run with no order and no reservation (FR-API-19a) | All-or-nothing blocking is a poor first experience if the participant discovers it only on submit. A dry run lets Team A show the total and any problem on the review step |
| B-37 | **`CapacityReservation` as a first-class entity** with `ACTIVE`/`CONVERTED`/`RELEASED` states (§16.2) | Reserving before payment needs a record that can expire, convert or release independently of the registration, and that reconciliation can audit (FR-ANL-16a) |
| B-38 | Challenge deadlines **clamped to the festival end**, and assignment **refused** where the usable window falls below an Admin-configurable minimum — with the SideQuest reward still paid (FR-CHL-11e) | Review-gated assignment reintroduces the late-approval problem. Refusing to assign an impossible challenge is better than assigning one that fails on arrival, and the participant should not lose their quest reward because a reviewer was slow |
| B-39 | An expiry **extension after the sweep has run** is applied by appending compensating credits, never by deleting `EXPIRY` entries (FR-TOP-20c) | Admin may extend an expiry; the ledger is append-only, so restoration has to be an append |
| B-40 | First-completion and tier rewards written as **two separate ledger entries** sharing one correlation ID (FR-SQ-51d) | The worked example (50 + 25 = 75) is only auditable if the components are separable in history and in the circulation report |
| B-41 | Changing a fee on an approved pool **returns the pool to `PENDING_APPROVAL`** (FR-CHL-7b) | Admin approval covers fees as well as rewards; a fee changed afterwards would be an unapproved term shown to participants |
| B-42 | Spike points **isolatable from each other** — public browsing must not degrade registration, and staff paths must not contend with participant traffic (NFR-SYS-4) | Five named spike points were confirmed without saying what happens when two coincide, which at a festival they will |
| B-43 | **`Registration.is_paid` as an explicit marker**, not inferred from `state` (§16.2) | FR-REG-6b requires each child to be "marked paid" and FR-ANL-16a reconciles a child paid with no paid parent — neither is representable without the field |
| B-44 | **`MysteryQuestConfig` as a first-class versioned, Admin-approved entity** (§16.2), modelled on `ChallengePool` | FR-SQ-55 to FR-SQ-56b require per-day configuration, an approval gate and versioning, with nothing in the data model to hold them |
| B-45 | `difficulty_tier` **generalised to both quest types**; Mystery attempts additionally carry config reference, version, activity kind and verification method | The field was Typing-only while FR-SQ-54a gives the Mystery Quest its own levels with their own rewards |
| B-46 | **Capacity not re-tested at confirmation** (FR-REG-7 condition 6 rewritten) | Re-testing would either always fail for the registration holding the last place, or re-open the post-payment failure that all-or-nothing reservation exists to prevent — with no refund path |
| B-47 | **Capacity exhaustion removed as a valid post-payment accommodation rejection reason** (FR-ACM-16) | It contradicted the hard-enforcement-at-submission rule the owner's capacity decision implies (FR-ACM-12d) |
| B-48 | **§3.2.1 renumbered §3.1.1** | The inserted subsection sat physically inside §3.1, so its number was inverted relative to its parent |
| B-49 | **`is_free` as a stored flag with a database constraint** (FR-DATA-11d) | "Zero only when explicitly marked free" needs somewhere to record the marking, and a constraint to stop the two fields disagreeing |
| B-50 | **Optional import fields enumerated** (FR-SQ-30a) — score, speed, error count, external result ID stored when present, never required | The confirmed minimum list omits fields the earlier draft required; dropping them entirely would lose data a platform may supply, and requiring them would break a hand-prepared file |
| B-51 | **Leaderboard rankings generated on import, before review** (FR-SQ-28c) | The confirmed v1 process puts ranking at step 5 and coins at step 6; the only consistent reading is that standings are visible while review is pending |
| B-52 | **Approval blocked for a pool containing an unset fee** (FR-CHL-7f) | With no default, an unset fee has to fail somewhere; failing at Admin approval is earlier and cheaper than failing at acceptance |
| B-61 | **Forced password change before any other action** (FR-RBAC-14j) | Admin-issued credentials travel over a chat channel and persist in its history. One screen closes the window |
| B-68 | **Deny-by-default enforcement in one layer, with a four-endpoint allowlist** (FR-RBAC-14o to FR-RBAC-14q) | Per-endpoint opt-in fails silently: an endpoint added in week eight without the annotation is reachable by an account that never set a password, and nothing errors. Deny-by-default turns that into "a new endpoint is unexpectedly blocked", which surfaces in minutes |
| B-69 | **`security_state` read per request, never cached across requests** (FR-DATA-28) | An Admin-forced reset during a live incident has to take effect on the next call, not after a cache expiry |
| B-70 | **At most one live credential-setup token per account** (FR-DATA-30) | Accumulating valid links multiplies the number of ways into an account that has never been used |
| B-62 | **Reset responses identical whether the account exists** (FR-TEAM-15i) | Otherwise the endpoint enumerates SAP IDs, the same exposure NFR-SEC-10 already closes on the team lookup |
| B-63 | **OTPs carry a purpose and are not interchangeable** (FR-TEAM-15j) | One OTP table is the obvious implementation, and without a purpose check a signup code would reset a password |
| B-64 | **A mismatched password confirmation does not consume the OTP** (FR-TEAM-15d) | Forcing a fresh OTP because someone mistyped a password twice is a support ticket for no security gain |
| B-65 | **No automatic sign-in after reset; redirect to login** (FR-TEAM-15g) | The owner's decision, and it has the side benefit of proving the new password works before they depend on it |
| B-66 | **Password-changed confirmation email** (FR-TEAM-15h) | It is how an account takeover becomes visible to its owner, and it costs one template |
| B-67 | **OTP codes and reset tokens stored hashed** (FR-DATA-25, FR-DATA-27) | A database read should not hand over a live credential |

# Appendix C — Deferred and Out of Scope

| Item | Status |
|---|---|
| **Technology stack** | **Deferred by decision — the subject of a separate discussion.** This document is functionally baselined without it; §1.4 records candidates and constraints only, and selects nothing (FR-SYS-12, FR-SYS-13) |
| **Certificates** — participation or winner certificate generation | **Out of scope.** Explicitly excluded |
| **SMS and push notifications** | **Out of scope.** Email only (FR-CNT-12) |
| **Room allocation** | **Out of scope.** The warden allocates offline from the export (FR-ACM-1) |
| **Clash detection between events** | **Out of scope** by decision (FR-REG-44) |
| **Waitlists** | **Out of scope** (B-12) |
| **Participant-initiated cancellation and all refunds** | **Out of scope** across registration, top-ups and accommodation |
| **Vendor payouts in real money** | **Not applicable.** Vendors are the volunteer team (FR-RDM-2) |
| **External platform result-API integration** | **Future enhancement.** Would remove the file-import tamper gap; typically needs a paid account with API access. **Excel upload is mandatory for v1** (FR-SQ-3b) |
| **Choice of external typing platform** | **Deferred by decision.** Not fixed by this document; no vendor is a requirement (FR-SQ-3a) |
| **A CMS for static page text** | **Out of scope.** Team A keeps the About narrative and editorial fields (FR-CNT-3) |
| **Contact and sponsor enquiry endpoints** | **Optional.** Currently `mailto:` on the frontend; the contact form would need an email field it lacks (§15.7 item 13) |
| **Referral rewards** | `REFERRAL_REWARD` exists in the ledger enumeration, carried over from the Event Coin SRS, but no referral mechanism is specified in this document. If referrals are wanted, the earning conditions need defining |
| **Participant registration look-up, edit or cancel** | **Out of scope**, following from no-cancellation |
| **Per-page SEO and social previews** | Team A's concern, noted in their own handoff |
| **A standalone Proctor role** | Deferred. Revisit only if lab operations grow enough to need independent staffing and access management (§2.3) |

---

*End of document.*
