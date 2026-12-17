# Phase 4: the 129 SRS requirements without full test evidence

Generated from the traceability matrix on `int/final`, 18 December 2026. Partial (some evidence): 93. Pending (no test cites it): 36. A requirement with no full test is not thereby unbuilt.

## FR-SQ (17)

| ID | Status | What it requires |
|---|---|---|
| FR-SQ-3 | Pending | The external typing platform is responsible for calculating the result. |
| FR-SQ-3c | Pending | The import pipeline must be built so that its input source is replaceable — a future platform API pull substituting for file upload must not require redesigning… |
| FR-SQ-16 | Partial | Where the participant has no `CONFIRMED` SideQuest registration, or is ineligible, or is `SUSPENDED`, check-in must be refused with the reason. |
| FR-SQ-27 | Pending | Tiers are played on the external platform. |
| FR-SQ-28a | Pending | For v1 the result pipeline must be exactly this, and must not assume any automated feed: |
| FR-SQ-28b | Pending | Step 2 is manual by design in v1. |
| FR-SQ-28c | Pending | Step 5 must occur on import, from the stored result, so rankings are available before review completes. |
| FR-SQ-30b | Pending | A file missing any minimum required field must be rejected with that field named. |
| FR-SQ-35 | Pending | Where the external platform exposes a result API, the system should be able to replace file import with a direct API pull without redesigning the attempt, review or… |
| FR-SQ-37 | Pending | A failed validation must place the submission in `REJECTED` or `REVIEW_REQUIRED` according to the failure, and must record which check failed. |
| FR-SQ-51b | Pending | Admin and SideQuest Manager must be able to configure an optional performance threshold per quest and tier — minimum score, minimum speed, minimum accuracy, or any… |
| FR-SQ-54 | Pending | The Mystery Quest is part of SideQuest and is in scope for v1. |
| FR-SQ-54a | Partial | The Mystery Quest must support its own difficulty level, independent of the Typing Quest's tiers — for example Easy, Medium, or Level 2. |
| FR-SQ-55a | Partial | The system must support each of the following Mystery Quest activity kinds, because the verification path differs for each: |
| FR-SQ-55b | Pending | Each Mystery Quest configuration must declare its verification method: `IN_SYSTEM` (automatic, such as a checked answer), `STAFF_VERIFIED`, or `FILE_IMPORT`. |
| FR-SQ-62c | Pending | Because accuracy and time taken are the ranking basis, both are minimum required import fields (FR-SQ-30). |
| FR-SQ-59a | Pending | Leaderboard results must be calculable per festival day, per SideQuest activity, and per difficulty tier, in that nesting: |

## FR-CHL (13)

| ID | Status | What it requires |
|---|---|---|
| FR-CHL-1 | Pending | Challenges must be organised into daily pools. |
| FR-CHL-2 | Pending | Coin Manager and SideQuest Manager may create and maintain challenge pools and propose rewards and deadlines. |
| FR-CHL-5 | Pending | Example pool contents, for illustration only — the actual pool is Admin's to define: |
| FR-CHL-6 | Pending | Each challenge must define: |
| FR-CHL-10a | Pending | The participant receives the final challenge reward only after every configured requirement is verified (FR-CHL-24). |
| FR-CHL-19 | Partial | Where the challenge requires registration or payment, the participant must complete those requirements before the completion deadline. |
| FR-CHL-20 | Partial | Payment satisfying a challenge must be webhook-confirmed before the deadline (FR-PAY-5). |
| FR-CHL-21 | Partial | A successful payment satisfying a challenge must be linked to both the participant and the challenge assignment. |
| FR-CHL-22 | Partial | Where the challenge requires evidence, the participant must upload it before the completion deadline, and it must be reviewed by a SideQuest Manager or Event Coordinator… |
| FR-CHL-24 | Partial | A challenge reward must issue only when every configured condition is verified. |
| FR-CHL-25 | Partial | The reward transaction must include: |
| FR-CHL-26 | Partial | A completed challenge must be rewarded exactly once. |
| FR-CHL-27 | Partial | A `REJECTED`, `EXPIRED` or `FAILED` challenge must never later be rewarded, whatever subsequent state changes occur. |

## FR-TEAM (12)

| ID | Status | What it requires |
|---|---|---|
| FR-TEAM-2 | Partial | Signup must begin by asking whether the applicant is an NMIMS student. |
| FR-TEAM-3 | Partial | For an NMIMS applicant, the system must collect: |
| FR-TEAM-4 | Partial | On submission, the account is created in `PENDING_OTP` and an OTP is sent to the college email address. |
| FR-TEAM-8 | Partial | An applicant who is not an NMIMS student must be presented a separate form. |
| FR-TEAM-9 | Partial | The external form must collect: |
| FR-TEAM-11 | Partial | Admin must have a queue of pending external requests — those in `PENDING_APPROVAL`, so email-verified — showing all submitted details and the uploaded ID, with Approve… |
| FR-TEAM-16 | Partial | External participants have no SAP ID. Every identity check, team invitation and staff lookup that accepts a SAP ID must equally accept a Unique User ID (§6.3), so that… |
| FR-TEAM-18 | Partial | The Unique User ID must be stable for the life of the account, must be displayed on the participant's dashboard, and must be safe to share with a team leader who needs… |
| FR-TEAM-34 | Pending | Consequently an all-external team is led by an external participant, and external participants may be team leaders and pay for their own team. |
| FR-TEAM-40 | Partial | Admin must set a roster lock timestamp per event (§4.3). |
| FR-TEAM-46 | Pending | The team leader pays the entire event fee for the team. |
| FR-TEAM-47 | Pending | How members reimburse their leader is outside the system. |

## FR-API (12)

| ID | Status | What it requires |
|---|---|---|
| FR-API-2 | Partial | Endpoints must fall into three access classes: |
| FR-API-3 | Partial | Every state-changing request must be authorised server-side against the caller's role and permissions (FR-RBAC-3). |
| FR-API-9 | Partial | Monetary amounts must be integers in paise. |
| FR-API-10 | Partial | Public content endpoints must be cacheable, with cache headers and ETags, because they are hit by every visitor on every page load. |
| FR-API-19a | Partial | The system must expose a pre-checkout validation endpoint, `POST /api/registrations/validate`, which runs every check in §5.2.1 and returns the computed total without… |
| FR-API-20c | Partial | `GET /api/orders/:id` must return the order, its state, its line items and each child registration's current state, so the frontend can show that two events confirmed… |
| FR-API-27 | Partial | `POST /api/redemptions` must be refused where available balance is insufficient, stock is zero, the vendor is suspended, or the configured coin expiry has passed — each… |
| FR-API-31a | Partial | Staff endpoints used on the day — check-in scanning, lab check-in, attempt start, redemption confirmation — must be usable from a mobile web browser on a volunteer's own… |
| FR-API-31b | Partial | Every staff endpoint that scans or looks up a participant must degrade to manual key entry (SAP ID or Unique User ID), so a failed camera or an unreadable code never… |
| FR-API-28 | Partial | The system must distinguish at least these failure kinds by `code`: |
| FR-API-29 | Partial | Every rule Team A's form enforces must be independently enforced server-side. |
| FR-API-31 | Pending | Until items 1, 2, 3 and 10 are implemented on the frontend, registration cannot function end to end. |

## FR-DATA (10)

| ID | Status | What it requires |
|---|---|---|
| FR-DATA-2d | Pending | A unique constraint must prevent two `ACTIVE` reservations for the same order and event. |
| FR-DATA-11d | Pending | A constraint must enforce the `is_free` invariant: `is_free = true` requires `acceptance_fee = 0`; `is_free = false` requires `acceptance_fee > 0`. |
| FR-DATA-12 | Partial | A unique constraint must prevent two reward entries for one assignment (FR-CHL-26). |
| FR-DATA-13 | Partial | Stock decrement must occur under a row lock on `InventoryItem` inside the redemption transaction (FR-RDM-21). |
| FR-DATA-18 | Partial | Configuration must be versioned. |
| FR-DATA-19 | Partial | Every monetary value must be stored as an integer in paise. |
| FR-DATA-20 | Partial | Every timestamp must be stored with timezone information. |
| FR-DATA-21 | Partial | Soft deletion must be used for configuration entities that settled records reference — events, challenge definitions, inventory items — so that history remains… |
| FR-DATA-22 | Partial | Every table whose rows are created by a user action must carry `created_at` and, where mutable, `updated_at`. |
| FR-DATA-24 | Partial | The database must enforce referential integrity with foreign keys. |

## FR-SYS (9)

| ID | Status | What it requires |
|---|---|---|
| FR-SYS-1 | Pending | The system must expose all participant-facing functionality as a JSON API consumed by Team A's frontend. |
| FR-SYS-2 | Pending | The system must provide its own administrative user interface (the Admin Portal) for Admin, Coin Manager, SideQuest Manager, Event Coordinator, Volunteer and Vendor… |
| FR-SYS-3 | Partial | The system must be implemented as a single application with a single primary database. |
| FR-SYS-12 | Pending | No requirement in this document must depend on a particular language, framework, database product, ORM or hosting platform. |
| FR-SYS-13 | Pending | (Superseded — see Appendix A.) The technology stack has since been accepted (Django 5.2 LTS, Python 3.12/3.13, managed PostgreSQL 17 or 18, Celery + Redis). |
| FR-SYS-9 | Partial | The system must not implement offline queueing. |
| FR-SYS-10 | Partial | Every staff action taken on the day must have a documented manual fallback for use when connectivity or a device fails: |
| FR-SYS-7 | Pending | Any deployment must be rollback-capable. |
| FR-SYS-8 | Pending | Database migrations must be forward-only in effect: a migration that cannot be reversed without data loss must be applied only outside registration and festival hours,… |

## FR-RDM (7)

| ID | Status | What it requires |
|---|---|---|
| FR-RDM-1 | Partial | Vendors at Techfiesta '26 are the volunteer team running stalls. |
| FR-RDM-2 | Pending | No real money flows to vendors. |
| FR-RDM-3 | Partial | A Vendor account represents a stall, not a person. |
| FR-RDM-6 | Partial | Admin must be able to configure, per vendor: stall name, location, operating hours, assigned inventory items, and active/suspended status. |
| FR-RDM-12a | Partial | Handover must be confirmed by the stall operator entering the participant's short-lived redemption code into the vendor portal. |
| FR-RDM-23 | Partial | The same item may be assigned to several vendors. |
| FR-RDM-24 | Partial | Admin and Coin Manager must be able to see live stock levels across all items and stalls, with low-stock warnings at an Admin-configurable threshold. |

## NFR-SYS (5)

| ID | Status | What it requires |
|---|---|---|
| NFR-SYS-1 | Partial | Whatever stack is chosen must provide: multi-statement ACID transactions with row-level locking; a stable public HTTPS endpoint for webhook delivery; and… |
| NFR-SYS-2 | Partial | The system must support: |
| NFR-SYS-2a | Pending | Traffic must be expected to spike at each of these points, and each must remain responsive under the figures above: |
| NFR-SYS-3 | Pending | At this scale, §14's reports may be computed synchronously. |
| NFR-SYS-4 | Pending | Each spike above must be isolatable from the others. |

## FR-REG (5)

| ID | Status | What it requires |
|---|---|---|
| FR-REG-16 | Partial | For a team registration, the Base Coin reward must be divided equally among all team members. |
| FR-REG-17 | Partial | Each member's share must be a separate ledger entry against that member's own balance, sharing one correlation ID, so that every participant's history shows their own… |
| FR-REG-31 | Partial | The system must report, per event: registered, paid, confirmed, and checked-in counts, so that the gap between confirmed registration and actual attendance is measurable… |
| FR-REG-32 | Partial | Admin and Event Coordinators must be able to record a manual check-in where a participant cannot present a QR, with a mandatory reason and the staff member's identity… |
| FR-REG-41 | Partial | For a winning team, the winner reward must be divided equally with fractional shares rounded up, exactly as Base Coins are (FR-REG-16). |

## FR-PRD (5)

| ID | Status | What it requires |
|---|---|---|
| FR-PRD-1 | Pending | The prediction mechanism specified in Event Coin & Gamification System SRS v1.1 is carried forward into this document unchanged in substance. |
| FR-PRD-2 | Partial | Admin must be able to create a prediction market against an event, defining: |
| FR-PRD-5 | Partial | A market must close automatically at its configured close time, and in any case must be closed before the event it concerns reaches `RESULTS_PENDING`. |
| FR-PRD-14 | Partial | A participant must not be able to stake on a market concerning an event in which they are a registered participant, where Admin has set that restriction on the market. |
| FR-PRD-21 | Partial | A participant must be able to see: open markets they are eligible for, their own active stakes with amounts and chosen outcomes, their settled stakes with outcomes and… |

## FR-ACM (5)

| ID | Status | What it requires |
|---|---|---|
| FR-ACM-12 | Partial | The total charge must be computed as charge per person × number of people, flat for the whole covered period, and must be shown before payment. |
| FR-ACM-12c | Partial | The form must state that the charge covers the configured period in full and is not pro-rated. |
| FR-ACM-13 | Partial | The application must collect: each person's identity key, name (resolved from their account), gender, college, mobile number, arrival date and departure date. |
| FR-ACM-14 | Partial | Accommodation payment must be its own real-money flow (FR-PAY-2), with its own payment records and reconciliation, never mixed with registration fees or top-ups. |
| FR-ACM-17 | Partial | The applicant and every named occupant must receive email confirmation on `CONFIRMED`, stating the nights covered, the amount paid and the group members. |

## FR-RBAC (4)

| ID | Status | What it requires |
|---|---|---|
| FR-RBAC-3d | Partial | The permission matrix in §2.4 expresses role-level capability. |
| FR-RBAC-4 | Partial | Every Coin Manager action must be audited with actor identity, target participant, amount, reason and timestamp. |
| FR-RBAC-5 | Partial | Manual adjustments above an Admin-configurable threshold, and all reversals of settled transactions, must require explicit Admin approval before taking effect. |
| FR-RBAC-6 | Partial | Admin must be able to scope an Event Coordinator to a specific set of events. |

## NFR-SEC (4)

| ID | Status | What it requires |
|---|---|---|
| NFR-SEC-4 | Partial | Gateway secrets, webhook signing keys and database credentials must be supplied as environment configuration. |
| NFR-SEC-5 | Partial | All traffic must be served over HTTPS. The system must reject plaintext HTTP. |
| NFR-SEC-6 | Partial | All input must be validated server-side against an explicit schema. |
| NFR-SEC-7 | Partial | The system must be protected against SQL injection (parameterised queries only), cross-site scripting (output encoding on all admin-rendered views), and cross-site… |

## FR-ANL (4)

| ID | Status | What it requires |
|---|---|---|
| FR-ANL-12 | Partial | The system must produce a coin circulation report: |
| FR-ANL-13 | Partial | The report must balance: coins issued, minus coins removed by every route, must equal coins in circulation. |
| FR-ANL-19 | Partial | The system must report every unrecovered reversal shortfall — reversals that could not reclaim their full amount because the coins were already spent (FR-LDG-18,… |
| FR-ANL-22 | Partial | Every export must be audited with the requesting Admin, scope and timestamp (FR-ACM-23 generalised), because exports move personal data out of the system. |

## FR-LDG (3)

| ID | Status | What it requires |
|---|---|---|
| FR-LDG-3 | Partial | Every ledger entry must carry: |
| FR-LDG-8 | Partial | A coin movement and the business event that causes it must be committed in a single database transaction. |
| FR-LDG-17 | Partial | Reversal of an already-settled transaction must require Admin authorisation regardless of amount. |

## FR-CFG (3)

| ID | Status | What it requires |
|---|---|---|
| FR-CFG-12 | Partial | Admin must be able to configure, outside any individual event: |
| FR-CFG-13 | Partial | Every configuration change must be audited with before and after values and the acting Admin's identity (FR-AUD-1). |
| FR-CFG-16 | Partial | State transitions must follow the sequence above. |

## FR-TOP (3)

| ID | Status | What it requires |
|---|---|---|
| FR-TOP-5 | Partial | A participant with an `ACTIVE` account must be able to purchase coins with real money through the payment gateway, as its own payment flow (FR-PAY-2). |
| FR-TOP-19b | Partial | Where no expiry timestamp is configured, coins must remain spendable indefinitely. |
| FR-TOP-22 | Partial | The top-up screen and the top-up confirmation email must both state, in plain language, that: |

## FR-PAY (2)

| ID | Status | What it requires |
|---|---|---|
| FR-PAY-3c | Partial | The order must record: order ID, participant (payer) ID, line items, total amount, gateway order ID, gateway payment ID, payment state and full state history. |
| FR-PAY-4 | Partial | All real-money collection must go through a configured payment gateway (Razorpay, UPI or equivalent). |

## FR-AUD (2)

| ID | Status | What it requires |
|---|---|---|
| FR-AUD-1 | Partial | The system must retain an immutable audit record for every one of the following: |
| FR-AUD-2 | Partial | Every audit record must carry: |

## NFR-PRIV (2)

| ID | Status | What it requires |
|---|---|---|
| NFR-PRIV-1 | Partial | Personal data collected (name, email, mobile, SAP ID, college, year, gender for accommodation, uploaded ID documents) must be visible only to roles whose function… |
| NFR-PRIV-3 | Partial | Participant personal data must be retained only as long as the festival and its reconciliation require. _[Note: 4.15a: retention jobs SD-90/SD-92 built. 4.15b1-b5: export |

## FR-CNT (1)

| ID | Status | What it requires |
|---|---|---|
| FR-CNT-13 | Partial | The system must send email for: |

## NFR-API (1)

| ID | Status | What it requires |
|---|---|---|
| NFR-API-1 | Partial | Public content endpoints must respond within 300 ms at the 95th percentile under the load assumption in §1.8, and must be served from cache where possible. |
