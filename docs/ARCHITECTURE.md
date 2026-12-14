# Architecture — Techfiesta '26 Backend & Admin Portal

> **Proposed architecture.** Items tagged `TB-xx` are engineering recommendations registered in [OPEN_DECISIONS.md](OPEN_DECISIONS.md) §C, pending approval unless §C.0 records otherwise. Items tagged `SD-xx` were approved in the 2026-12-06 session. Everything else cites the SRS requirement that makes it mandatory. Where an open owner decision (`OD-xx`) affects a design, the design is shown as provisional.
>
> **Implemented so far (Phase 1, branch `phase-1/foundation`):**
> - §3 repository layout (TB-57);
> - the `core` and `accounts` apps of §4 (Account model only);
> - §7 Argon2 hashing;
> - §9 error envelope, catalogue (§15.5 + approved TB-37), pagination, timestamps and money fields;
> - §10 owner/runtime roles and privilege reconciliation (TB-50);
> - §11 Celery wiring (diagnostic task only);
> - §14 HTTPS rejection;
> - §15 log redaction.
>
> The detailed designs for Phase 2 are in [design/SECURITY_ARCHITECTURE.md](design/SECURITY_ARCHITECTURE.md) and [design/RELIABILITY_AND_LOCKING.md](design/RELIABILITY_AND_LOCKING.md). Everything else here is still a proposal.

## 1. Fixed inputs

| Input | Source |
|---|---|
| One application, one primary database, one transactional boundary; no microservices, no eventual consistency in the coin economy | FR-SYS-3, §1.3 |
| Django 5.2 LTS + Django REST Framework, Python 3.12/3.13, managed PostgreSQL 17 or 18, Celery + Redis, DigitalOcean (Bangalore) | A-78 |
| Payment integration provider-neutral until the gateway is onboarded | Status line (L9), OD-01 |
| Stack capabilities required: ACID multi-statement transactions with row locks, stable public HTTPS endpoint for webhooks, scheduled and background jobs | NFR-SYS-1 |
| Team B builds no participant UI; every participant feature is a JSON API consumed by Team A | FR-SYS-1 |
| Team B builds the Admin Portal for the six staff roles | FR-SYS-2 |
| Admin Portal: React + TypeScript + Vite SPA, same-origin with the API | SD-02 |
| Local development database and cache via Docker Compose (PostgreSQL 17, Redis 7) | SD-01 |
| Scale: 2,000 accounts, 5,000 registrations, 300 peak concurrent users, five named spike points; no sharding, read replicas or distributed cache needed | NFR-SYS-2, NFR-SYS-2a, §1.8.1 sizing note |

## 2. System context

```mermaid
graph TB
  P[Participant browser<br/>Team A site] -->|HTTPS JSON /api| API
  S[Staff browser / phone<br/>Admin Portal SPA] -->|HTTPS JSON /api, same origin| API
  G[Payment gateway] -->|signed webhook<br/>POST /api/webhooks/payment| API
  API[Django + DRF application] --> DB[(PostgreSQL 17/18)]
  API --> R[(Redis)]
  W[Celery worker] --> DB
  W --> R
  B[Celery beat scheduler] --> R
  W -->|transactional email| E[Email provider]
  API --> F[(Private object storage)]
  W --> F
```

- The API is the only writer to the database. The worker runs the same codebase and the same service layer (FR-SYS-3).
- Public content endpoints are cacheable and isolated from the registration and staff paths (NFR-SYS-4, FR-API-10, NFR-API-1).
- Email is the only outbound channel (FR-CNT-12). The provider is pending (OD-02).
- File storage is outside any web root (FR-SEC-1). The production store is pending (OD-03).

## 3. Repository layout (TB-57)

```
techfiesta-backend/
├── backend/                Django project (Phase 1+)
│   ├── config/             settings (base / dev / test / prod), urls, celery, wsgi/asgi
│   ├── apps/               one Django app per bounded area (§4)
│   └── tests/              cross-app and acceptance tests
├── admin-portal/           React + TypeScript + Vite SPA (Phase 3+, SD-02)
├── docs/                   SRS (unmodified), Phase 0 pack, traceability map, API docs later
├── scripts/                documentation tooling (srs_trace.py)
└── docker-compose.yml      local PostgreSQL + Redis (Phase 1, SD-01)
```

## 4. Proposed Django application boundaries

Each app maps to an SRS §1.7 module. "Owns" lists SRS §16 entities and, separately, proposed entities (TB). The rule is that an app writes only its own tables; other apps call its service functions.

| App | SRS module | Owns: SRS entities | Owns: proposed entities | Depends on |
|---|---|---|---|---|
| `core` | cross-cutting | — | IdempotencyRecord (TB-17), StoredFile (TB-11) | — |
| `audit` | Audit | AuditLog | — | core |
| `accounts` | Identity & Accounts | Account, EmailOtp, CredentialSetupToken, PasswordResetToken | AccountSession (TB-10), PendingProfileChange (TB-29) | core, audit |
| `access` | Access Control | PermissionGrant | capability table derived from §2.4 (code, not a table) | accounts, audit |
| `festival` | Configuration | Configuration | PlatformSettings + history (TB-02), FestivalDay (TB-03), Campus (TB-01), EventCategory (TB-04) | core, audit |
| `events` | Configuration / Registration | ParentExhibit, RegisterableEvent | ScheduleSlot (TB-05), EligibilityRule (TB-06), EventStaffAssignment (TB-07), EventOption (TB-61), AttendanceRecord (TB-08) | festival, accounts, access |
| `results` | Results *(built, slice 4.6f)* | EventResult (TB-09; one row per revision), EventFinalisation | ResultPlacement (append-only), FinalisationAward; the ledger source `event_finalisation`, the winner email, the blocker providers of the move to ADMIN_FINALIZED and SETTLED | events, registrations, ledger, predictions, accounts, access, audit, notifications |
| `ledger` | Coin Ledger | LedgerEntry (append-only: REVOKE plus row and TRUNCATE triggers for every role), Hold (built, slice 4.4a) | Balance (TB-16; one row per participant, the chain head, `0 ≤ held ≤ balance`; built 4.4a); AdjustmentRequest, ReversalRequest (TB-15; 4.4b) | accounts, audit, festival |
| `payments` | Payments | Payment | order state history (TB-28) | core, audit |
| `registrations` | Registration | RegistrationOrder, OrderLineItem, CapacityReservation, Registration | — | events, payments, ledger, accounts |
| `teams` | Teams | Team, TeamMember / Invitation | — | registrations, accounts |
| `sidequest` | SideQuest | Attempt, ResultFile, ProctorFlag, MysteryQuestConfig | Terminal (TB-18), LabSession (TB-19), ExternalHandleMapping (TB-20), AttemptLimitRule (TB-21), QuestTier / PassThreshold (TB-22), Leaderboard* (TB-23) | registrations, ledger, access |
| `challenges` | Challenges | ChallengePool, ChallengeDefinition, ChallengeAssignment | — | sidequest, ledger, payments |
| `predictions` | Predictions *(built, slice 4.10)* | PredictionMarket (`Market`), Stake | MarketOutcome (TB-27; `Outcome`) | events, ledger |
| `topups` | Top-ups *(built, slice 4.11a1a)* | TopUp, TopUpPayment (the payable seam's append-only link) | — | payments (`payments.api` and `payments.payables` only), ledger, festival, notifications, idempotency, accounts, audit |
| `redemption` | Redemption *(built, slice 4.12a)* | Vendor, InventoryItem, Redemption | VendorStockAllocation (TB-25; `Allocation`), `StockMovement` (append-only) | ledger, accounts, festival |
| `accommodation` | Accommodation | AccommodationApplication, Occupant | AccommodationSettings, AccommodationReservation (TB-26) | payments, accounts |
| `content` | Content | Sponsor, SponsorTier, Speaker, FAQEntry (built, slice 4.2a); Announcement (4.7b) | ContentImage (sponsor logos and speaker photos, stored in PostgreSQL, 4.2a) | festival, events |
| `notifications` | Content (§13.4) | — | EmailLog (TB-12; built, Phase 2), EmailTemplateVersion (append-only Admin template text, slice 4.7a; the built-in texts and placeholders are a code registry), NotificationPreference (TB-13) | accounts |
| `analytics` | Analytics | — | ReviewFlag (TB-24); report and export services | reads from all |

**Dependency direction.** `ledger` and `payments` never import business apps. A ledger entry records its cause as a typed source reference (`source_type`, `source_id`, FR-LDG-3); the business app calls the ledger, never the reverse. This keeps the money core small, testable and free of circular imports.

## 5. Layering rules

| Layer | Responsibility | Must not |
|---|---|---|
| URL + view (DRF) | Authentication context, request parsing, calling one service function, response shaping | Contain business rules or touch more than one app's models |
| Serializer | Schema validation of input (NFR-SEC-6), representation of output | Perform writes or cross-entity rules |
| Service | Business rules, the transaction boundary, locking, ledger calls, audit records, enqueueing email | Depend on HTTP objects |
| Selector / query | Read-side queries and report assembly (§14) | Write |
| Model | Fields, database constraints, small invariants | Call other apps' services |

Every rule the frontend enforces is re-enforced in services or serializers (FR-API-29, FR-API-30).

## 6. Transactions, locking and idempotency

- **One business event = one database transaction**, including its ledger entries and audit records (FR-LDG-8, §1.3).
- **Lock ordering**, to prevent deadlocks across concurrent flows. Acquire in this order, always, and only what is needed:
  1. participant balance row (TB-16) — FR-LDG-9
  2. event capacity rows, sorted by event ID — FR-REG-5d, FR-REG-10
  3. inventory item rows, sorted by item ID — FR-RDM-21, FR-DATA-13
  4. the target business row (attempt, assignment, order)
- **Ledger idempotency:** a database `UNIQUE` on `idempotency_key` (FR-LDG-5, FR-DATA-5). Keys are deterministic per FR-LDG-7, e.g. `QUEST_REWARD:attempt:<id>`, `QUEST_FIRST_COMPLETION:<participant>` (FR-SQ-51e), `CHALLENGE_REWARD:assignment:<id>` (FR-CHL-26) and `LEADERBOARD_REWARD:board:<id>:rank:<n>:<participant>` (FR-SQ-64b). A duplicate returns the existing entry (FR-LDG-6).
- **Client retries:** an `Idempotency-Key` header on registration submit, payment initiation, redemption confirmation and result import, replayed from a stored response (FR-API-6, TB-17).
- **Webhooks:** verify the signature, then process idempotently. `gateway_payment_id` is unique (FR-DATA-4) and an already-processed event still returns success (FR-API-23).
- **Hold accounting** is provisional until OD-05 is decided. The recommended model: hold entries are zero-effect markers, `Hold` rows determine available balance, and settlement entries move the balance.

## 7. Authentication, sessions and account security states

Satisfies FR-RBAC-14–14t, NFR-SEC-1–3, FR-DATA-25–30 and A-22a–A-22e.

- **Passwords:** Argon2 via Django's password hashers (NFR-SEC-1). The salt is embedded in the hash, which satisfies the `password_salt` column intent (G-20).
- **Sessions (TB-51):** server-side database sessions behind an HttpOnly, Secure cookie. Each session row is linked to its account (TB-10), so "invalidate every session for this account" is a single delete (NFR-SEC-2a). Staff sessions get a shorter inactivity timeout (NFR-SEC-3).
- **Per-request truth:** the account (role, `state`, `security_state`) and its permission grants are loaded from the database on every request, never cached across requests (FR-DATA-28, FR-RBAC-16).
- **The security-state gate:** one middleware placed after authentication. It runs for every URL independently of any view's configuration and returns `403 PASSWORD_CHANGE_REQUIRED` unless the resolved route is one of the four allowlisted endpoints (FR-RBAC-14o, FR-RBAC-14p). Nothing opts in, so a new endpoint is protected automatically (FR-RBAC-14q). A test walks every registered URL to prove it (AT-ACC-49).
- **State changes:**
  - `security_state` is cleared only inside the password-write service, in the same transaction as the new hash (FR-RBAC-14s).
  - Setting or clearing the state deletes the account's sessions (FR-RBAC-14t).
  - A successful password change ends all sessions, the current one included (TB-45).
- **Credentials:** OTPs, setup tokens and reset tokens are generated inside the email worker, and only keyed hashes are stored (TB-47; FR-DATA-25, FR-DATA-29). The temporary password is the sole exception: it is shown once in the issuing response with `Cache-Control: no-store` (FR-RBAC-14h).
- **Enumeration resistance:** the reset request returns an identical body and status, with a fixed minimum latency (FR-TEAM-15i, TB-46). The team lookup is rate-limited (NFR-SEC-10).
- **Sign-in policy by account state:** provisional pending OD-12 (TB-44).
- **CSRF:** cookie sessions require CSRF tokens on state-changing requests (NFR-SEC-7). `GET /api/auth/me` issues the cookie, so no bootstrap endpoint is needed (TB-31 withdrawn; `design/SECURITY_ARCHITECTURE.md` §4.2). Cross-origin rules for Team A depend on OD-04.
- **First Admin:** a management command creates the account in `PENDING_PASSWORD_SETUP` and emails a setup link (TB-52).

## 8. Authorisation

- **Role-level capability** comes from the §2.4 matrix, encoded once as a table in code (capability → roles, with `A` = needs approval and `S` = scoped). A test checks it cell by cell against the running system (§18.4).
- **Named permissions** (`PROCTOR`, `SIDEQUEST_MANAGE`, `SIDEQUEST_REVIEW`, `EVENT_MANAGE`) come from `PermissionGrant`, with an optional scope and expiry. Expiry is evaluated lazily on each request (FR-RBAC-3a–3d, FR-RBAC-9).
- **Scope checks:** Event Coordinator to assigned events (FR-RBAC-6); Volunteer to assigned events (FR-REG-25, TB-07); Vendor to its own stall (FR-RDM-26).
- **Deny by default:** every endpoint requires authentication unless it is explicitly registered as public. A test keeps that public set equal to the §15.3 content endpoints, plus signup, login, reset, setup, the webhook and health.
- **Absolute rows:** no endpoint updates or deletes ledger or audit rows, and database privileges make it impossible anyway (FR-RBAC-13).

## 9. API conventions

- Base path `/api`, JSON over HTTPS, fixed SRS paths with no version prefix (FR-API-1, TB-39).
- **Error body:** `{ok: false, message, errors: {<payload field>: msg}, code}` (FR-API-4, FR-API-5).
  - Auth endpoints add `error` and `field` for Team A's `auth.js` (FR-API-11, TB-38).
  - `CHECKOUT_BLOCKED` adds `blocking[]` (FR-API-20a).
  - Codes come from §15.5 plus TB-37; status codes follow TB-41.
- **Payload field names** follow Team A where they differ from §16 (`phone`, `sap`, `program`), per TB-38.
- **Values:** timestamps are ISO 8601 with offset, operational timezone Asia/Kolkata (FR-API-8). Money is integer paise and coins are integers (FR-API-9).
- **Lists** are paginated with a stable total count (FR-API-7).
- **Public content:** `Cache-Control` and `ETag`, with invalidation on the Admin change that affects them (FR-API-10, NFR-API-1).
- **Documentation:** OpenAPI generated from the code and published to Team A. The specific tooling is chosen in Phase 1.

## 10. Data conventions

- **No floating point** for money or coins (FR-DATA-19). All timestamps are tz-aware; festival days are derived in IST from the configured day boundaries (FR-DATA-20, FR-SQ-12).
- **Foreign keys everywhere** (FR-DATA-24). Soft deletion for configuration that settled records reference (FR-DATA-21).
- **Configuration versioning:** settled records store the version or the effective values (FR-CFG-14, FR-CFG-15, FR-DATA-18, TB-02).
- **Append-only tables** (ledger, audit, proctor flags):
  - The runtime role has `INSERT, SELECT` only (FR-DATA-6, FR-DATA-16).
  - A row trigger rejects `UPDATE` and `DELETE` for every role (TB-49).
  - Migrations run under a separate owner role (TB-50).
- **Public identifiers** are random and non-sequential. The Unique User ID follows TB-53; order and registration IDs use opaque prefixed IDs, as in the FR-API-20 example (`ord_…`, `reg_…`). Internal primary keys never leave the API where a public ID exists (FR-TEAM-19).
- **Uploads:** system-generated names, type and size validated, stored privately, served only as attachments through authenticated views (FR-SEC-1, TB-11). **Exception (slice 4.2a, TD-48):** a sponsor logo or speaker photo is public content. It is a PNG or JPEG re-encoded from an allowlist of its parts (metadata removed), stored in PostgreSQL, and served anonymously only while its record is public, with `nosniff` and a sandbox Content-Security-Policy, so it can never execute.

## 11. Scheduled and background jobs

Run by Celery beat and worker (NFR-SYS-1). Every job is idempotent and safe to run twice.

| Job | Trigger | Requirement |
|---|---|---|
| Expire `PENDING` payments | interval | FR-PAY-11 |
| Close top-ups past their window, and every unpaid top-up once the coin expiry has passed *(built, slice 4.11a1a: `topups.expire_due`, every 60 s, `SKIP LOCKED`)* | every 60 s | FR-PAY-11, FR-TOP-19c |
| Expire capacity reservations and their orders | interval | FR-REG-5c, FR-REG-13 |
| Expire accommodation provisional holds | interval | FR-ACM-12d (state: OD-19) |
| Release unconfirmed redemption holds (stock and coins) *(built: 4.4a the ledger side, 4.12a the stock side in the same transaction; never waits, skips every busy row)* | every 60 s | FR-LDG-19, FR-RDM-14 |
| Roster lock: void unconfirmed team registrations *(built, slice 4.6d2: `registrations.roster_lock`, every 60 s, `SKIP LOCKED`)* | per event at `roster_lock_at` | FR-TEAM-43, FR-TEAM-44 |
| Challenge acceptance and completion deadlines | interval | FR-CHL-23, §8.6 |
| Close prediction markets at close time *(built, slice 4.10: `predictions.close_due_markets`, every 60 s, `SKIP LOCKED`; the event's move to RESULTS_PENDING closes the rest through `events.transition_hooks`)* | every 60 s | FR-PRD-5 |
| Apply a declared prediction settlement or void, one participant per transaction *(built, slice 4.10: `predictions.apply_resolutions`, every 60 s and on commit of the declaration)* | every 60 s | FR-PRD-15, FR-PRD-18 |
| Coin expiry sweep | at the configured expiry timestamp | FR-TOP-18 (holds: OD-08) |
| Daily leaderboard settlement (skipped while flags remain) | per configured settlement time | FR-SQ-63, FR-SQ-64c, G-10 |
| Stock-aware top-up guard evaluation | interval, if enabled | FR-TOP-6b |
| Transactional and announcement email sending, with per-recipient outcome | queue | FR-CNT-11, FR-CNT-14 |
| Challenge "deadline approaching" reminders | interval | FR-CNT-13 (lead time: TB-54) |
| Delete pending profile changes 29 days after the request *(built, slice 4.15a)* | hourly | NFR-PRIV-3 (SD-90, SD-109) |
| Delete external applicants' ID documents 89 days after the latest Admin decision; held while suspended *(built, slice 4.15a)* | hourly | NFR-PRIV-3 (SD-92, SD-109) |

Reports stay synchronous unless measurement proves otherwise (NFR-SYS-3).

## 12. Payments (provider-neutral)

- **Adapter interface:** create a gateway order for an amount and a reference; verify a webhook signature; parse a webhook into a normalised event; fetch a payment's status for reconciliation (FR-PAY-10). The real adapter is written once OD-01 is decided. Until then a signed fake adapter drives development and tests.
- **Three isolated flows** (FR-PAY-2, FR-PAY-3). A payment targets exactly one of: a `RegistrationOrder` (never an individual registration, FR-PAY-3e, FR-DATA-3a), a top-up (TB-14), or an accommodation application.
- **Only verified webhooks confirm** (FR-PAY-5). No participant endpoint can mark success (FR-API-24). There is no refund path anywhere (FR-REG-34, FR-TOP-13, FR-ACM-19a, A-70).

## 13. Admin Portal (SD-02)

- **Stack:** a React + TypeScript + Vite single-page app served from the same origin as the API, using the session cookie and CSRF token (§7).
- **Navigation** is role-aware and driven by `GET /api/auth/me`. It is a convenience only; the server enforces everything (FR-RBAC-3, FR-RBAC-14r).
- **Staff flows** for check-in, lab check-in, attempt start and redemption confirmation work on a phone browser (FR-API-31a). They use camera QR scanning with manual SAP ID or Unique User ID entry as the fallback for every scan (FR-API-31b).
- **No hardcoded operational data.** Every figure comes from the API (FR-ANL-3, FR-ANL-4).

## 14. Deployment topology (DigitalOcean Bangalore, A-78; shape pending OD-22)

- **Components:**
  - web (Django behind a TLS-terminating proxy or load balancer);
  - Celery worker and Celery beat;
  - managed PostgreSQL 17 or 18;
  - a managed Redis-compatible store (confirm the current DO offering in Phase 7);
  - private object storage (OD-03);
  - static hosting for the Admin Portal build.
- **HTTPS only:** plaintext HTTP is rejected, not redirected (NFR-SEC-5). Secrets come from environment configuration (NFR-SEC-4).
- **Settings and proxies (SD-89):**
  - Every process (web, worker, beat, the release step) sets `DJANGO_SETTINGS_MODULE=config.settings.prod` explicitly. WSGI, ASGI and Celery refuse to start without it; `manage.py` still defaults to the development settings, so the release step must set it.
  - `TF_TRUSTED_PROXY_COUNT` is required by every process on the production settings (`prod.py` refuses to start without it). Only the web tier uses it: set the number of proxies that append to `X-Forwarded-For`, measured on the chosen platform (OD-22), and use the same value everywhere.
- **Interim operational safeguard (R-3, 2026-12-09):**
  - The Redis serving the rate-limit and lockout store (`TF_CACHE_URL`) runs with `maxmemory-policy noeviction`, with memory alerting well before the limit.
  - Every lock key has a lifetime, so any other policy can evict OTP cooling-off locks. At the limit, writes fail and the limiters refuse with 503 (SD-40).
  - This does not survive a restart without persistence. The durable fix is AUD-33. On 2026-12-09 the owner approved option P2 (a durable lock on the `EmailOtp` row) as the design direction (SD-98) and delegated its design and implementation to the team (SD-99). **It is implemented (TD-07, migration `accounts/0004`)**: a lock survives a Redis restart or eviction. The `noeviction` policy stays recommended, because the address limits and the fast-path counters still live in Redis.
- **Rollback and migrations:** a code rollback never needs ledger or audit deletion (FR-SYS-7). Irreversible migrations run outside registration and festival hours, after a verified backup (FR-SYS-8).
- **No deployment, paid resource or infrastructure change** happens without the owner's explicit authorisation.

## 15. Observability

- **Request-ID tagging:** structured logs carry a request ID, which doubles as the default correlation ID (TB-56).
- **Redaction:** a logging filter strips credentials, tokens, OTPs and signatures (NFR-SEC-4, FR-RBAC-14h).
- **Health:** a health endpoint checks the database and cache.
- **Alerting** covers webhook verification failures (FR-PAY-6), unbalanced circulation reports (FR-ANL-13) and failed email deliveries (FR-CNT-11).

## 16. Testing strategy

- **Real PostgreSQL 17 in every automated test run.** Constraints, row locks, partial unique indexes and triggers are Postgres-specific (TB-63).
- **Test naming:** each SRS acceptance test becomes at least one test named `test_AT_<AREA>_<NN>_…`, which `srs_trace.py` detects to move matrix rows from `Pending` to `Tested`.
- **Requirements marked `No SRS AT`** in the matrix get engineering tests in the phase that implements them.
- **Mandatory special tests:**
  - URL-walk deny-by-default (AT-ACC-49).
  - Cookie replay after server-side invalidation (AT-ACC-54).
  - Database-privilege refusal as the runtime role (AT-RBAC-14, AT-RBAC-15).
  - Concurrency tests for last place, last stock unit and double spend (AT-REG-03f, AT-RDM-09, AT-PAY-10).
  - Webhook replay (AT-PAY-04).
  - The permission matrix, cell by cell (§18.4).
