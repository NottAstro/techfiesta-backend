# Small slices 4.6b2, 4.7b2, 4.11a2 and 4.12b2: CP-0 plans

**Status (2026-12-11): DRAFT for the team's CP-0 review under SD-99 and the owner's delegation of 11 December. Not yet adopted.** Planning only: no code, no migration and no commit was made while writing it. **Revised after the independent review: the closing section maps every finding to its fix.**

**What this file is.** It turns four outlined slices into full CP-0 plans. Each one has its own section (§A to §D), with the same thirteen headings. Each section can be adopted, changed or rejected on its own.

| Slice | Outline it expands | One line |
|---|---|---|
| **4.6b2** | `4.6b-PAYMENT-CONFIRMATION-CP0-PLAN.md` §21; `4.6b-4.11a-CP0-ADOPTION.md` | The registration-confirmed email with the QR as a PNG attachment, and the registration payment-confirmed email |
| **4.7b2** | `4.7b1-ANNOUNCEMENTS-CP0-PLAN.md` §21 | Event-scoped announcement email, sent only to CONFIRMED registrations (FR-CNT-9), and the dashboard's `for_my_events` |
| **4.11a2** | `4.11a-TOPUPS-CP0-PLAN.md` §21 | `TOPUP_REVERSAL` through 4.4b's workflow, and the Coin Manager's top-up exceptions view |
| **4.12b2** | `4.12-REDEMPTION-CP0-PLAN.md` §21 (the shift-operator half; CADO-10 deferred it) | Operator identity on every redemption, **redesigned under ED-C16** |

**Labels:**

| Label | Meaning |
|---|---|
| [SRS] | Requirement text, SRS v1.4 (`docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md`, read only) |
| [DEC id] | A recorded decision (SD, TD, ED, CADO, or an adoption item) |
| [CONV] | An existing convention in code or plans |
| [A] | Category A: decided here by the team; becomes a TD entry on adoption |
| [B] | Category B: an SRS reading decided here as the conservative default; becomes an ED entry, pending owner review, and never blocks |
| [C] | Category C: needs the owner or the institution; listed, never invented |

Decision ids are per slice: `G-n` (4.6b2), `V-n` (4.7b2), `X-n` (4.11a2), `O-n` (4.12b2). Cite them elsewhere as `4.6b2/G-3` and so on.

## 0. Ground truth at drafting (verified from git, 11 December)

| Item | State | Evidence |
|---|---|---|
| Line branch `phase-4/business-modules` | `2813134`. Contains 4.1 to 4.4b, 4.5, 4.6a1, 4.10, 4.12a, 4.13a and `wip/admin-access-policy` (SD-121 to SD-123: the two-Admin cap, Admin-only staff accounts, Admin-only PROCTOR) | `git log` |
| `int/final` | `4c62ed1`: the line plus **4.11a1a** (`ffb1ee8`), **4.7b1** (`edcde64`) and **4.13b** (`2ea1336`). Its full gates were still running at the 21:25 handover | Board, 21:25 |
| **4.6b1** (a and b) | Committed on `wip/4.6b1-confirmation` @ `4f01eb9`. **Not on the line and not on `int/final`** | `git log phase-4/business-modules..wip/4.6b1-confirmation` |
| **4.12b1** | Committed on `wip/4.12b1-settlement` @ `72132ba`. **Not on the line and not on `int/final`**. Its plan leaves the vendor redemption list and FR-RDM-5's operator half to 4.12b2 | `docs/phase-4/4.12b1-SETTLEMENT-CP0-PLAN.md` on that branch, §1 |
| 4.11a1b | Not started (its branch equals 4.11a1a) | `wip/4.11a1b-topups` @ `ffb1ee8` |
| `segno` | Pinned and used since 4.12a (`redemption/tokens.py`) | 4.6b adoption L-1 |
| `TemplateSpec.current` | Exists since 4.7b1 (AN-14), on `int/final` only | `notifications/templates.py:107–110` on `int/final` |
| `TemplateSpec` attachments | Do not exist. `deliver()` builds a bare `EmailMessage` | `notifications/service.py` |
| Ledger reversal path | `corrections._NEVER_HERE` refuses `TOPUP_CREDIT` and `TOPUP_REVERSAL` with `TOPUP_LATER`. `Session.reverse(type=TOPUP_REVERSAL)` already exists, clamps, records the shortfall and accepts only a `TOPUP_CREDIT` target | `ledger/corrections.py:105–114, 291`; `ledger/engine.py:882–905` |
| Redemption operator | `Redemption.operator_account` exists and is always null. `confirmed_by` is the stall account. Audit metadata carries `"operator": None` | `redemption/models.py:116–117`; `services/flow.py:640–690` |

**Owner policy that binds every slice here:**
- **ED-35:** only the President and the Vice President hold Admin accounts; no shared accounts.
- **ED-C16 (binding, 17:33):** staff accounts exist only for their own duties, with **individual credentials** and least privilege. A Vendor reaches only its assigned stall's redemption operations. A Volunteer reaches only explicitly assigned tasks. A Coin Manager reaches only its own module. No staff role creates, promotes, reinstates or modifies any account. Unauthorised API access is denied server-side.
- **ED-C17:** PROCTOR is Admin-only (not touched here).

**Rules common to all four slices** (each a stop condition if broken):
- The SRS hash is unchanged (`4647b826…d8d6520e`).
- Keyword-only services, no `**` into services (TD-49 (a)); every input checked before any query, and no 500 from malformed input, NUL included (TD-42).
- Every writing test ends with `SET CONSTRAINTS ALL IMMEDIATE`. Races use new accounts (SD-85). Every mutation is "expected" until run and recorded at its checkpoint.
- Pinned registries change only by the deltas listed. The coordinator recomputes them on the integration leaf (CADO-04).
- No `.env` edit, no destructive database or Docker operation, no worker or beat restart (TD-03), no git operation outside the coordinator's integration (SD-100 (2)). Development-database migrations only under SD-107.
- Line endings: a whitespace-ignoring diff before editing an accepted file; files keep their committed endings; new files are LF; `tests/festival/test_identity_migrations.py` is neither edited nor committed.
- At most three full `all` runs at once; subset suites until CP-3 (CADO-12).

---

## §A. Slice 4.6b2: confirmation emails and the QR image

### A.1 Traceability

| ID | SRS text (short) | Built as | Status at close |
|---|---|---|---|
| FR-REG-20 | Each QR must be delivered both to the dashboard (API) and by **email** (L1281) | The API half is 4.6b1's `qr.payload`. Here: one `registration_confirmed` email per CONFIRMED registration, with the QR as a PNG attachment | Partial → **Tested** |
| FR-CNT-13 | 18 trigger rows | Fills two rows: "Registration confirmed, with the per-event QR code" and "Payment confirmed (registration, top-up or accommodation)" (G-4) | **Held, reason reworded**: 8 of 18 rows remain empty (three team rows, voided, cancelled, two challenge rows, winner) |
| FR-CNT-16 | QR delivery and payment confirmation must not be suppressible by a preference (L2888) | Both templates are `NOTICE` and transactional; only the announcement path reads the preference (4.7b1 AST guard) | Tested (unchanged; re-proved) |
| AT-CNT-05 | Registration confirmed: email sent containing the per-event QR code | The sent message's PNG decodes, byte for byte, to `segno`'s rendering of the exact payload | Pending → **Pass** |
| AT-CNT-06 | With announcement email off, OTP, QR and payment-confirmation email are still delivered | 4.7b1 proved the OTP half. Here the QR and payment emails are delivered with the preference off | Partial → **Pass** |
| AT-PAY-09 (extension) | One transaction | A rollback after the last posting queues no email | Pass (unchanged; extended) |

**Matrix delta (confirmed by `srs_trace` at CP-Z on the integration leaf):** Tested +1 (FR-REG-20), ATs Pass +2 (AT-CNT-05, AT-CNT-06). `HELD_PARTIAL` unchanged (FR-CNT-13 keeps its hold with a new reason). `HELD_PARTIAL_ATS`: −1 if 4.7b1 put AT-CNT-06 in the held set; checked at CP-1.

**Out of scope:** an SVG or PNG route for the dashboard (G-6); re-sending the email when 4.6d reissues a QR, and the team members' emails (4.6c, 4.6d); HTML email (SD-110 (2)).

### A.2 Models and migrations

**None.** `EmailLog.purpose` (24 characters) carries the `RG-` or `OR-` ref, which is not personal data (G-3). No database index makes "one email per registration" a fact, on purpose: under ED-C19 a team member's registration can move CONFIRMED → PENDING_TEAM_CONFIRMATION → CONFIRMED, and 4.6c may then need a second, current email (handover, A.8).

### A.3 Endpoints and capabilities (server side)

- **No route is added or removed. No capability changes.**
- The two templates appear in 4.7a's Admin template editor by registration (`MANAGE_EMAIL_TEMPLATES`, Admin only). An Admin may reword the text, but cannot remove a required placeholder or the attachment (G-5).
- The preview renders "[QR code attached]" and mints nothing: no token, no payload, no image.

**Templates** (registered from `RegistrationsConfig.ready()` through `notifications.templates.register`; ET-1, ET-17):

| Key | Kind | One per | Subject (built-in) | Placeholders (required in **bold**) | Attachment |
|---|---|---|---|---|---|
| `registration_confirmed` | NOTICE | CONFIRMED registration | "Your registration is confirmed" (only `name` may appear in a subject, ET-8, unchanged) | `name`, **`event_title`**, **`registration_ref`** (`numeric=True`), `order_ref` (`numeric=True`), `event_starts_at` (local date and time, or "to be announced"), `festival_name` | `qr-<RG-ref>.png`, drawn at send time |
| `registration_payment_confirmed` | NOTICE | PAID order with `total_amount > 0` | "Payment received for your registration" | `name`, **`order_ref`**, **`total_rupees`**, **`event_titles`** (one line, comma-separated), **`paid_at`**, `festival_name` | None |

### A.4 Flows

1. **Queueing (the outbox).** `confirmation.confirm_locked` calls `queue_email` **inside** the confirmation transaction, after each child's CONFIRMED update (one `registration_confirmed` per child, `purpose = RG-ref`), and once at the end when the order total is above 0 (`registration_payment_confirmed`, `purpose = OR-ref`). Both use the callback's correlation id (FR-AUD-2). A rollback queues nothing. A held child (ED-21, PENDING_TEAM_CONFIRMATION) gets no `registration_confirmed` email, because it has no QR yet.
2. **Zero total.** No payment email (nothing was paid). Each CONFIRMED child still gets its QR email.
3. **Sending.** The existing sweep and on-commit dispatch, unchanged. In `deliver()`'s savepoint, `spec.current(row)` (4.7b1's hook) runs plain reads (G-2). Then the providers render, and the attachment provider draws the PNG from the **live** `qr_token` and the event's `EV-` ref through `qr.payload` and `segno`.
4. **Attachment failure.** Any exception while drawing counts as an attempt failure, recorded by exception type only (4.7a backoff, then `FAILED`). The payload never reaches `last_error`, a log line or an audit row.

### A.5 Audit

- **No new action.** The emails are recorded by 4.7a's `EmailLog` rows, which carry the correlation id of the confirmation's audit rows (`registration.confirmed`, `registration.order_paid`).
- **Never recorded anywhere** (EmailLog, audit, logs): the token, the payload, the PNG bytes. A test plants a known token and searches every `EmailLog` column, every audit column and `caplog`.

### A.6 Tests and races

Files are in `backend/tests/registrations/` unless stated. Webhooks are real signed fake-adapter deliveries.

| ID | Test | Proves |
|---|---|---|
| **AT-CNT-05**, FR-REG-20 | `test_at_cnt_05_qr_email.py`: a paid capture for three events gives three `registration_confirmed` rows. The locmem outbox has three messages, each with one `image/png` attachment named `qr-<RG-ref>.png`, whose bytes equal `segno.make(payload, error="m").save(kind="png", scale=…)` for that child's payload. The body carries the event title and the `RG-` ref, and no token | G-1, G-5 |
| FR-CNT-13 (two rows) | `test_registration_emails.py`: one `registration_payment_confirmed` per PAID order above 0; none at a zero total; none for a held child (ED-21); the `FR_CNT_13_TRIGGERS` rows name the templates | G-4 |
| **AT-CNT-06**, FR-CNT-16 | `tests/notifications/test_at_cnt_06_preferences.py` (extended): with `announcement_email` off, both new emails are SENT | — |
| AT-PAY-09 (extended) | The fault after the last posting leaves no `EmailLog` row | Outbox |
| Stale | `test_registration_email_currency.py`: a registration moved out of CONFIRMED (owner role, in the test transaction), or an order no longer PAID, makes the pending row `FAILED` / `not-current` with no attempt used and nothing sent | G-2 |
| Template rules | `tests/notifications/test_registration_templates.py`: Admin text without a required placeholder is refused (ET-6); the subject accepts only `name`; the preview shows "[QR code attached]" and creates no token; a rendered body is plain text | G-5 |
| Attachment hook | `tests/notifications/test_email_attachments.py`: `current=None` and `attachments=None` leave every 4.7a and 4.7b1 template byte-identical (the credential suites re-run unchanged); an attachment provider that raises gives a retry with the exception type only | G-5 |
| Privacy | `test_registration_email_privacy.py`: planted token absent from `EmailLog`, audit and `caplog`; the attachment exists only in the sent message | A.5 |

**Race** (added to `backend/tests_committed/test_registration_confirmation_races.py`):
- **R13:** the same capture delivered three times at once (4.6b1's R1 world). Expected: one `registration_confirmed` row per child and one payment row. The layer is 4.6b1's exactly-once confirmation; this race proves no email path bypasses it.

**Mutation-capable negatives (expected until run):**
- **N-1:** queue with `transaction.on_commit` outside the transaction → the AT-PAY-09 extension fails.
- **N-2:** `current` returns True always → the stale test fails.
- **N-3:** the attachment provider dropped when an Admin version is selected → AT-CNT-05 with an Admin-edited text fails.

### A.7 Walk steps (`scripts/runtime_walk.py`)

After 4.6b1's capture step:
1. Run the email sweep.
2. The email log lists one `registration_confirmed` (purpose the `RG-` ref) and one `registration_payment_confirmed` (purpose the `OR-` ref), both SENT.
3. The zero-total checkout step shows a `registration_confirmed` row and no payment row.
4. The walk's template count moves from nine to eleven.

### A.8 Portal screens

**None new.** The Email templates list shows the two templates by registration. Vitest fixtures change only if they pin the template count (`emailTemplates.test.tsx` is fixture-driven; checked at CP-1). Participant screens are Team A's.

### A.9 Decisions (decided here)

| ID | Class | Decision | Rationale |
|---|---|---|---|
| G-1 | A | The QR is a PNG attachment drawn by `segno` (error correction M, a fixed scale), from the live token at send time. Nothing derived from the token is ever stored | SD-120 A1, SD-110 (2); 4.6b CF-10 (payload never stored) |
| G-2 | A | `current(row)`: the registration named by `purpose` is CONFIRMED or CHECKED_IN and belongs to `row.account_id`; for the payment email, the order is PAID or COMPLETED and is the account's. Otherwise `not-current` | The 4.7a F1 pattern; a stale ticket is never mailed |
| G-3 | A | The email is bound to its row through `EmailLog.purpose` (the `RG-` or `OR-` ref), not a new column | 4.6b §21; no migration |
| G-4 | A | The "Payment confirmed (registration, top-up or accommodation)" row names `registration_payment_confirmed`, `topup_confirmed` (4.11a TU-17: also the top-up's payment confirmation) and `accommodation_paid` (4.13a). The mapping test asserts that each is queued in its own flow's confirmation transaction | All three flows now have the email; 4.13a L-5 left the row empty only because registration had none |
| G-5 | A | `TemplateSpec` gains an optional code-owned `attachments: Callable[[row], list[Attachment]] \| None = None`; `Rendered` gains `attachments`; `deliver()` attaches them. The provider is code, not text, so an Admin edit can reword but cannot remove it. Bytes are never stored or logged. The single-sender guard is unchanged | 4.6b §21 |
| G-6 | A | **No `qr.svg` route.** The dashboard already has the payload (FR-REG-20's API half), and CONVENTIONS tells Team A to encode it byte for byte | Smallest change; one fewer surface for a bearer ticket |
| G-7 | A | One `registration_confirmed` per child, sent to the child's participant (the payer, for SOLO) | AT-CNT-05 "the per-event QR code" |

**Handover to 4.6c:** its re-evaluation sweep (ED-21) and its team confirmation (ED-C19) reach CONFIRMED through `confirm_locked`, so they queue the email automatically. A re-confirmation after ED-C19's return to PENDING_TEAM_CONFIRMATION sends a new email with the current QR. 4.6c's CP-0 confirms this. **Handover to 4.6d:** QR reissue needs its own "your QR changed" email.

### A.10 Category C

**None.**

### A.11 File ownership

| Owned by 4.6b2 | Accepted code changed (comment citing this plan) |
|---|---|
| `backend/apps/registrations/emails.py` (new: the two specs, `current`, the attachment provider); the queue calls in `registrations/confirmation.py`; `registrations/apps.py` (`ready()` imports `emails`) | `notifications/templates.py`: `Template.REGISTRATION_CONFIRMED`, `Template.REGISTRATION_PAYMENT_CONFIRMED`, `TemplateSpec.attachments`, `Rendered.attachments`, the two FR-CNT-13 rows |
| `backend/tests/registrations/test_{at_cnt_05_qr_email,registration_emails,registration_email_currency,registration_email_privacy}.py`; `backend/tests/notifications/test_{registration_templates,email_attachments}.py` | `notifications/service.py`: `deliver()` attaches `Rendered.attachments` |

### A.12 Registries touched

| Registry | Delta |
|---|---|
| `notifications/templates.py` `Template`; `FR_CNT_13_TRIGGERS` | +2 members; 2 rows filled (one of them with three templates) |
| `tests/notifications/test_fr_cnt_13_registry.py` | Built rows +2; empty rows −2 |
| `scripts/srs_trace.py` `HELD_PARTIAL` (FR-CNT-13 reason), `HELD_PARTIAL_ATS` (AT-CNT-06 if held); `test_srs_trace_held.py`; `docs/traceability/map.toml` | Reason reworded; −1 if held |
| `scripts/runtime_walk.py` template count | 9 → 11 |
| `docs/api/CONVENTIONS.md` | **§9p.1** (under 4.6b1's 9p): the two emails; "the QR also arrives by email as a PNG"; §13 moves confirmation emails out of "Planned" |
| Routes, capabilities, audit actions, settings, beat, credential sweep | Unchanged |

### A.13 Dependencies and effort

- **Needs:** 4.6b1 (`wip/4.6b1-confirmation` @ `4f01eb9`, committed, **not integrated**); 4.7b1's `TemplateSpec.current` (on `int/final`); 4.7a and `segno` (integrated).
- **Can start:** the CP-0 review now. The build starts on a base that holds **both** `int/final` and 4.6b1 (a coordinator merge; the apps are disjoint, and the shared files are `srs_trace.py`, `runtime_walk.py`, CONVENTIONS and the traceability files).
- **Effort:** about **2.5 to 3 hours** of backend, plus one full isolated run. No portal work.
- **Checkpoints:** CP-1 (0.75 h) the 4.7a hook and its regression suites; CP-2 (1.25 h) templates, queueing, currency, AT-CNT-05 and 06, R13; CP-Z (0.5 h).

---

## §B. Slice 4.7b2: event-scoped announcement email (FR-CNT-9)

### B.1 Traceability

| ID | SRS text (short) | Built as | Status at close |
|---|---|---|---|
| FR-CNT-9 | Where an announcement is scoped to an event, email delivery must go **only** to participants with a `CONFIRMED` registration for that event (L2851) | Audience `EVENT_CONFIRMED`: ACTIVE participants with a registration for that event in the set `EVENT_EMAIL_STATES = {CONFIRMED}` (V-1), not opted out; re-checked at send | Pending → **Tested** |
| AT-CNT-02 | Event-scoped announcement emailed: sent only to participants with a `CONFIRMED` registration for that event | `test_at_cnt_02_event_email.py` | Pending → **Pass** |
| FR-CNT-8 | Announcements on public, dashboard and email | The event-scoped email half was its only remaining reason | Partial, held → **Tested**; −1 `HELD_PARTIAL` |
| FR-CNT-16 | The preference may suppress announcement email | Applies to event-scoped email unchanged | Tested (re-proved) |

**Out of scope:** emailing PENDING_TEAM_CONFIRMATION, PENDING_PAYMENT or CHECKED_IN registrations (V-1); a recipient-count preview before saving (V-6); SMS or push (FR-CNT-12).

### B.2 Models and migrations

**`content.0003_event_scoped_email`** (after `content.0002_announcements`; depends on the `registrations` leaf only for ordering, no FK to it):
```sql
ALTER TABLE content_announcement DROP CONSTRAINT content_ann_email_scope_4_7b1;          -- AN-8's interim refusal
CREATE UNIQUE INDEX content_ann_id_event_key ON content_announcement (id, event_id);    -- the FK target below
ALTER TABLE content_announcementdispatch
  ADD COLUMN event_id bigint NULL,                                                       -- the audience's event, snapshot
  DROP CONSTRAINT content_dispatch_shape,
  ADD CONSTRAINT content_dispatch_shape CHECK (audience IN ('ALL_PARTICIPANTS','EVENT_CONFIRMED')
    AND rate_per_minute BETWEEN 1 AND 100 AND queued_count >= 0 AND suppressed_count >= 0
    AND severity IN ('INFO','IMPORTANT','URGENT') AND state IN ('FANNING_OUT','QUEUED','CANCELLED')
    AND (state <> 'QUEUED' OR fanned_out_at IS NOT NULL)
    AND (state = 'CANCELLED') = (cancelled_at IS NOT NULL)),
  ADD CONSTRAINT content_dispatch_audience_event CHECK (
       (audience = 'ALL_PARTICIPANTS' AND event_id IS NULL)
    OR (audience = 'EVENT_CONFIRMED' AND event_id IS NOT NULL)),
  ADD CONSTRAINT content_dispatch_event_fk FOREIGN KEY (announcement_id, event_id)
    REFERENCES content_announcement (id, event_id);           -- NOT DEFERRABLE; MATCH SIMPLE (NULL = platform-wide)
-- The dispatch trigger function is replaced: event_id joins the immutable snapshot columns.
-- Last operation (TD-42; runs first in reverse): LOCK both tables IN SHARE MODE; refuse while any dispatch has
--   audience 'EVENT_CONFIRMED', or any announcement has email_dispatch AND event_id IS NOT NULL.
```
- The `(id, event_id)` index is unique because `id` is; it exists only as the composite FK's target. Neither column changes once a dispatch exists (4.7b1 trigger), so no key update follows (4.4b M-1).
- **What the database proves:** a dispatch's audience matches the announcement's scope, and its event is the announcement's event.
- **What `registrations` proves at read time:** who holds a CONFIRMED registration.

**CP-1:** `sqlmigrate` both ways matches the sketch; two round trips; the reverse guard refuses with an event-scoped dispatch present; `check_db_privileges` OK.

### B.3 Endpoints and capabilities (server side)

- **No new route; no capability change.** `MANAGE_ANNOUNCEMENTS {ADMIN}` and `MANAGE_OWN_NOTIFICATIONS {PARTICIPANT}` are unchanged, checked before any lookup.
- **Admin create and PATCH:** `email_dispatch: true` with an `event_id` is now accepted (with `acknowledge_email_irrevocable`, AN-7). It is refused 400 `errors.email_dispatch`, "Email for event announcements is not available.", only when no audience provider is registered (V-3, fail closed).
- **Admin item:** `email.audience` (`ALL_PARTICIPANTS` or `EVENT_CONFIRMED`) is added.
- **Dashboard** (`GET /api/dashboard/announcements`):
  - each item gains `for_my_events: bool`, true when the item's event has the caller's registration in `EVENT_EMAIL_STATES`;
  - `?mine=true` returns only such items; `?mine=false` or no parameter is the 4.7b1 behaviour; any other value is 400 `errors.mine`;
  - still `private, no-store`.
- **Public read:** unchanged. It never says who is registered.

### B.4 Flows

**The audience provider (V-2).** `content/audiences.py` holds a registry, `register_event_audience(provider)`. `RegistrationsConfig.ready()` registers `registrations.audience.EventAudience`, which has three keyword-only, read-only methods (plain reads, no locks):
- `confirmed_account_ids(*, event_id, after_account_id, limit) -> list[int]`: ascending account ids with a registration for the event in `EVENT_EMAIL_STATES`;
- `is_confirmed(*, event_id, account_id) -> bool`;
- `confirmed_event_ids(*, account_id, event_ids) -> set[int]`.

`content` never imports `registrations` (an AST guard; the dependency stays registrations → content's registry, the `events.guards` pattern).

1. **Fan-out start** (4.7b1 §5.4 step 1, unchanged lock order). The dispatch is inserted with `audience = EVENT_CONFIRMED` and `event_id` copied when the announcement has an event. If no provider is registered, the start is skipped and logged ERROR by `AN-` ref (never mails everyone).
2. **Batch.** For `EVENT_CONFIRMED`, the next 500 ids come from `confirmed_account_ids(after_account_id=cursor)`. They are then filtered, in the same statement as today, to `role = PARTICIPANT`, `state = ACTIVE`, and preference not off. The rest (cursor, counters, `queue_bulk`, the staggered `next_attempt_at`) is 4.7b1's.
3. **Currency at send** (AN-14, extended). For an `EVENT_CONFIRMED` dispatch, `current(row)` also requires `is_confirmed(event_id=dispatch.event_id, account_id=row.account_id)`. A registration voided or cancelled after the batch makes the row `not-current`.
4. **Snapshot semantics (V-4).** The audience is whoever is confirmed when their batch runs. A participant confirmed after the cursor passed their id is not emailed. They see the announcement on the dashboard (`for_my_events: true`).

### B.5 Audit

No new action. The existing `content.announcement_email_started` metadata gains `audience` (already a key) and `event_ref` (the `EV-` ref, or `""`). `content.announcement_email_queued` keeps `queued` and `suppressed`. No recipient, title or body appears in any audit row (4.7b1 §10 test extended).

### B.6 Tests and races

Files are in `backend/tests/content/` unless stated.

| ID | Test | Proves |
|---|---|---|
| **AT-CNT-02**, FR-CNT-9 | `test_at_cnt_02_event_email.py`: event E with participants in CONFIRMED (2), PENDING_PAYMENT, PENDING_TEAM_CONFIRMATION (held payer, ED-21), VOID and CANCELLED (planted, owner role), plus a CONFIRMED registration for another event and an opted-out CONFIRMED participant. Exactly the two are queued and SENT; the opted-out one is counted `suppressed`; nobody else has a row | V-1, B.4 |
| FR-CNT-8 | `test_announcement_event_scope.py` (4.7b1's, changed): email on an event scope is now 201; without a registered provider it is 400 and the CHECK is gone | V-3 |
| Currency | `test_event_email_currency.py`: a pending row whose registration becomes VOID or CANCELLED is `not-current` with no attempt used | B.4 step 3 |
| Dashboard | `test_dashboard_for_my_events.py`: `for_my_events` true only for the caller's CONFIRMED events; `?mine=true` filters; `?mine=1`, `?mine=`, NUL give 400; another participant's registrations never change the caller's flags | B.3 |
| Schema | `test_event_email_schema.py`: the audience CHECK both ways (NULL variants); the composite FK refuses a dispatch whose event differs from its announcement's (23503); the trigger keeps `event_id` immutable; the reverse guard | B.2 |
| Guards | `test_announcement_guards.py` (extended): `content` imports nothing from `registrations`; `registrations.audience` writes nothing (AST: no `.save`, `.update`, `.create`, raw SQL) | V-2 |
| Privacy | `test_announcement_audit.py` (extended): planted event title and recipient email absent from audit metadata and `caplog` | B.5 |

**Races** (added to `backend/tests_committed/test_announcement_races.py`):
- **R8:** a registration is voided (4.6a1's expiry closer) between the batch and the send. Expected: `not-current`, nothing sent. Mutation (expected): the currency check without `is_confirmed` → one SENT, assertion fails.
- **R9:** a confirmation commits while a batch is running for its event. Expected: the person is queued exactly once or not at all (never twice); the dashboard shows `for_my_events: true` either way. **Mutation (expected), the layer it removes:** the cursor and the batch's skip of already-queued ids are removed, so the person's announcement row is inserted a second time: the database refuses it with **SQLSTATE 23505 on `notif_email_announcement_once`** (the unique index on `(correlation_id, account_id)` where the template is `announcement`, `notifications/migrations/0003_notification_preferences.py` on `int/final`), and the test asserts both the 23505 and that exactly one email row exists. So R9 proves email-once at the database layer, not only by the cursor.

**Mutation-capable negatives (expected until run):**
- **N-7:** the batch uses the platform-wide audience for an event-scoped dispatch → AT-CNT-02 fails.
- **N-8:** `EVENT_EMAIL_STATES` widened to include PENDING_TEAM_CONFIRMATION → AT-CNT-02 fails.
- **N-9:** the service accepts event email with no provider registered and the fan-out falls back to all participants → the V-3 test fails.

### B.7 Walk steps

After 4.6b1's confirmed-registration step:
1. The Admin creates an event-scoped, email-marked announcement for the walk's event (with the acknowledgement).
2. Run the fan-out task, then the sweep.
3. The deliveries route lists exactly the walk participant; a second participant with no registration has no row.
4. The participant's dashboard shows the item with `for_my_events: true`, and `?mine=true` lists it.

### B.8 Portal screens

- **Announcement editor:** "Also send by email" is no longer disabled when an event is chosen.
- **The acknowledgement dialog**, for an event scope, adds: "Only participants with a confirmed registration for <event title> will receive it."
- **Detail:** shows the audience ("Everyone" or "Confirmed for <event title>").
- **Vitest:** the exact POST body with `event_id` and `email_dispatch`; the dialog text per scope; the audience label. `tsc -b` and the build pass.
- Participant `for_my_events` rendering is Team A's (CONVENTIONS §9n.1).

### B.9 Decisions (decided here)

| ID | Class | Decision | Rationale |
|---|---|---|---|
| V-1 | **B** | `EVENT_EMAIL_STATES = {CONFIRMED}`, the literal reading. CHECKED_IN is **not** included. CHECKED_IN rows cannot exist before 4.6e, so nobody is affected today. **This is a recorded blocker for 4.6e's CP-0:** 4.6e's plan cannot be adopted until it decides whether a checked-in registration still receives event email (recommended: yes, as a confirmed registration that also attended) and, if yes, changes `EVENT_EMAIL_STATES` and negative N-8 in the same change. Until then a participant who checks in would silently stop receiving that event's announcements, including a same-day "event moved" notice. `4.6e-CHECKIN-CP0-PLAN.md` does not mention it today, so the item must be added to that plan (see the hand-over below). PENDING_TEAM_CONFIRMATION is excluded | FR-CNT-9 names the state in code type; the narrower audience fails closed; a one-constant change later. Becomes an ED entry |
| V-2 | A | The audience is a registered provider in `content/audiences.py`; `registrations` registers it in `ready()`. `content` does not import `registrations` | 4.7b1 §21; ARCHITECTURE §4 direction; the `events.guards` pattern |
| V-3 | A | With no provider registered, event email is refused at create and PATCH and skipped by the job. It never falls back to everyone | Fail closed; FR-CNT-9 can never be broken by a missing registration |
| V-4 | A | Audience snapshot per batch, by account-id cursor (as 4.7b1's platform-wide audience); a later confirmation is not emailed | Exactly-once per recipient; bounded work |
| V-5 | A | The dispatch's event is a snapshot column bound to the announcement by a composite FK, and is immutable | The database proves the audience's event |
| V-6 | A | No recipient-count preview before saving | No new route; the detail screen shows the counts once fanned out |
| V-7 | A | The fan-out start for an event-scoped announcement keeps 4.7b1's AN-4 rule: the event must be publicly visible when the dispatch starts | An email never reveals an announcement the dashboard would hide |

### B.10 Category C

**None.** The V-1 reading is Category B (an ED entry), not an owner blocker.

### B.11 File ownership

| Owned by 4.7b2 | Accepted code changed |
|---|---|
| `backend/apps/content/audiences.py` (new); `content/migrations/0003_event_scoped_email.py` (new); `backend/apps/registrations/audience.py` (new) | `content/fanout.py` (audience branch); `content/announcement_email.py` (`is_current`); `content/announcements.py` and `announcement_serializers.py` (AN-8 refusal replaced by V-3); `content/announcement_public.py` (`for_my_events`, `mine`); `content/models.py` (dispatch `event_id`, `DispatchAudience.EVENT_CONFIRMED`); `content/integrity.py` (new constraint names) |
| `backend/tests/content/test_{at_cnt_02_event_email,event_email_currency,dashboard_for_my_events,event_email_schema}.py` | `registrations/apps.py`: one line in `ready()` (append-only; 4.6b2 also adds one) |
| Portal: changes inside `admin-portal/src/pages/announcements/**` | — |

### B.12 Registries touched

| Registry | Delta |
|---|---|
| Routes, capabilities, settings, beat, templates | Unchanged |
| `scripts/srs_trace.py` `HELD_PARTIAL`; `test_srs_trace_held.py`; `map.toml` | − FR-CNT-8 |
| Credential sweep `CLASSIFICATION` | `content.AnnouncementDispatch.event_id` (FIXED) |
| `docs/api/CONVENTIONS.md` | **§9n.1**: event-scoped email exists, goes only to confirmed registrations, and `for_my_events` / `?mine=true` on the dashboard. The "not available yet" line is removed |

### B.13 Dependencies and effort

- **Needs:** 4.7b1 (on `int/final`); **4.6b1** (`wip/4.6b1-confirmation`, not integrated) for real CONFIRMED rows; 4.6a1 (integrated) for VOID. The same base as 4.6b2.
- **Can start:** the CP-0 review now. The build starts on the base holding `int/final` and 4.6b1. It can run beside 4.6b2: the only shared file is `registrations/apps.py`, append-only.
- **Effort:** about **2 to 2.5 hours** of backend plus **0.5 hour** of portal, plus one full isolated run.
- **Checkpoints:** CP-1 (0.5 h) the migration and schema tests; CP-2 (1.25 h) the provider, fan-out, currency, dashboard, AT-CNT-02, R8 and R9; CP-3 (0.5 h portal, in parallel); CP-Z (0.5 h).
- **Recorded blocker for 4.6e's CP-0 (V-1, review):** the CHECKED_IN audience. 4.7b2 may be built and integrated first, because no `CHECKED_IN` row exists before 4.6e. But 4.6e's CP-0 may not be adopted until it records the decision and its consequence for `EVENT_EMAIL_STATES` (B.9, V-1). The coordinator adds the line to the 4.6e plan and the execution board.

---

## §C. Slice 4.11a2: top-up reversals and the exceptions view

### C.1 Traceability

| ID | SRS text (short) | Built as | Status at close |
|---|---|---|---|
| FR-TOP-15 | `TOPUP_REVERSAL` only for gateway-side exceptions (duplicate charge, chargeback, a payment the gateway reverses), by Coin Manager or Admin; requires authorised approval (FR-LDG-17); never participant-facing (L2486) | 4.4b's reversal workflow accepts a `TOPUP_CREDIT` target, posting `TOPUP_REVERSAL`. It requires `gateway_reason` and an evidence payment of that top-up. A Coin Manager's request always waits for an Admin; an Admin's applies at once | Pending → **Tested** |
| FR-TOP-16 | Never negative; the shortfall recorded and reported in reconciliation (§14.5) (L2488) | The engine's clamp and shortfall (SD-114 (5)); the exceptions view lists the recovered amount and the shortfall | Pending → **Tested** (FR-ANL-19's report is 4.14b's) |
| AT-TOP-08 | `TOPUP_REVERSAL` attempted by a participant: no such path; Coin Manager or Admin only, with authorisation | Resolver walk plus the role matrix; the engine already refuses a participant actor for corrections | **Pass** |
| AT-TOP-09 | `TOPUP_REVERSAL` where the coins were already spent: never negative; shortfall recorded and reported | `test_at_top_09_shortfall.py` | **Pass** |
| FR-RBAC-4 (top-up half) | The Coin Manager handles top-up exceptions (§2.2.2); every Coin Manager action audited | The exceptions view and the reversal request, audited by 4.4b's actions | Held; reason reworded (other modules remain) |
| FR-RBAC-5, FR-LDG-17 | Every reversal of a settled transaction needs Admin approval | The top-up path is now proven. They stay held for 4.8's reversal paths (4.4b TD-54), reason reworded | Held; reworded |

**Out of scope:** FR-TOP-25 (4.14a); FR-ANL-19's shortfall report (4.14b; the data exists here); refunds in money (FR-TOP-13: none exist; the reversal corrects coins only); ED-C10's outcome (it stays open; the view lists those payments).

### C.2 Models and migrations

**`ledger.00NN_topup_reversal_evidence`** (`0006` at today's leaf after `0005_prediction_bonus_link`; renumbered at integration):
```sql
ALTER TABLE ledger_reversalrequest
  ADD COLUMN gateway_reason varchar(16) NULL,     -- DUPLICATE_CHARGE | CHARGEBACK | GATEWAY_REVERSAL (FR-TOP-15's three cases)
  ADD COLUMN evidence_ref varchar(11) NULL,       -- the PY- ref of a SUCCESS payment of that top-up (not an FK: ledger
                                                  --   never depends on payments)
  ADD CONSTRAINT ledger_revreq_gateway_shape CHECK (
       (gateway_reason IS NULL AND evidence_ref IS NULL)
    OR (gateway_reason IN ('DUPLICATE_CHARGE','CHARGEBACK','GATEWAY_REVERSAL')
        AND evidence_ref ~ '^PY-[0-9A-HJKMNP-TV-Z]{8}$'));
-- ledger_request_guard (0003) is replaced (CREATE OR REPLACE; the reverse restores the 0003 text, captured at CP-1):
--   on INSERT into ledger_reversalrequest, the two columns are required exactly when the target entry's type is
--   TOPUP_CREDIT (one indexed read of ledger_ledgerentry by primary key); both are immutable afterwards.
-- Last operation (TD-42): LOCK ledger_reversalrequest IN SHARE MODE; refuse while any row has gateway_reason set.
```
- No new table. The top-up row is unchanged: it stays `CREDITED`, and the cap keeps counting it (TU-6).
- **What the database proves:** a top-up reversal request carries its reason and evidence; a non-top-up request carries neither.
- **What `topups_verify` proves** (check 9, new): every `TOPUP_REVERSAL` links a `TOPUP_CREDIT` that belongs to a CREDITED top-up, and its request's `evidence_ref` is a SUCCESS payment linked to that top-up.

### C.3 Endpoints and capabilities (server side)

| Name | Method and path | Capability (checked before any lookup) | Change |
|---|---|---|---|
| `admin-coins-reversals` (4.4b) | `POST /api/admin/coins/reversals` (`Idempotency-Key` required) | `ADJUST_COINS {ADMIN, COIN_MANAGER}` (unchanged) | Body gains `gateway_reason` and `evidence_payment` (a `PY-` ref). **Both are required when the target is a `TOPUP_CREDIT`, and refused (400 `NOT_ACCEPTED`) otherwise.** Coin Manager: 202, waits for an Admin. Admin: 201, applied (SD-114 (3)) |
| `admin-coins-reversal-approve` (4.4b) | unchanged | `APPROVE_COIN_ADJUSTMENTS {ADMIN}` | Approval posts `TOPUP_REVERSAL` for a top-up target, `REVERSAL` otherwise |
| `admin-topups` (new) | `GET /api/admin/topups?state=&exception=&participant=<Unique User ID>&page=` | `VIEW_COIN_LEDGER {ADMIN, COIN_MANAGER}` | The exceptions list |
| `admin-topup` (new) | `GET /api/admin/topups/<TU-ref>` | `VIEW_COIN_LEDGER` | One top-up with its payments, receipt outcomes and reversal |

- **No new capability.** §2.2.2 gives top-up exceptions to the Coin Manager, and `VIEW_COIN_LEDGER` is exactly {Admin, Coin Manager}. ED-C16 item 7 holds: the Coin Manager's own module only.
- **No participant route** reaches any of this (FR-TOP-15; AT-TOP-08).
- **List row:** `{"ref", "participant": {"unique_user_id"}, "state", "close_reason", "amount_paise", "coins", "created_at", "resolved_at", "exceptions": ["SUCCESS_NOT_APPLIED", …], "reversal": {"ref", "state", "amount", "recovered", "shortfall"} | null}`. **No name, email, mobile or SAP ID:** the Coin Manager identifies the participant by Unique User ID only (X-9).
- **`exception` filter (one value):**
  - `SUCCESS_NOT_APPLIED`: a SUCCESS payment whose `applied_outcome` is NOT_APPLIED (ED-C10's interim; 4.11a TU-12);
  - `LATE_CAPTURE`, `DUPLICATE_CAPTURE`, `REFUNDED`, `DISPUTED`, `AMOUNT_MISMATCH`, `ORDER_MISMATCH`: a receipt with that outcome on one of the top-up's payments;
  - `REVERSED`: a reversal request exists;
  - `SHORTFALL`: an applied top-up reversal with shortfall above 0.
- **Detail:** the list fields, plus each payment (`PY-` ref, state, `terminal_reason`, `applied_outcome`, amount) with its receipt outcomes **as counts per outcome**. No gateway ids, no raw bodies.
- **Reads from payments** go only through `payments.api` (TU-1). Two read-only functions are added there (X-4):
  - `receipt_outcome_counts(*, payment_ids) -> dict[int, dict[str, int]]`;
  - `target_ids_with_outcome(*, target_type, outcome) -> frozenset[int]`.

### C.4 Flows

1. **Request (4.4b `request_reversal`, extended):**
   1. Parse and bound, before any query.
   2. Plain read of the target entry (immutable). If its type is `TOPUP_CREDIT`, the two fields are required; otherwise refused.
   3. `reversal_obstacle` no longer refuses `TOPUP_CREDIT` (it is removed from `_NEVER_HERE`; `TOPUP_REVERSAL` stays refused: "A top-up reversal is corrected by an adjustment").
   4. The **registered evidence checker** for `TOPUP_CREDIT` runs (X-2), with plain reads of immutable rows: the top-up whose `credit_entry_id` is the target; its link rows; the payment by `PY-` ref through `payments.api`, which must be one of them and SUCCESS. A failure is 409 `errors.evidence_payment` ("That payment is not a successful payment of this top-up."). With no checker registered, `TOPUP_CREDIT` stays refused with `TOPUP_LATER` (fail closed).
   5. `engine.run`: 4.4b's `_create`, unchanged in lock order (G1, G3, then the request insert). `open_obstacle` already counts `TOPUP_REVERSAL` (`ledger_revreq_one_open`, AJ-11).
2. **Apply (Admin's own request, or approval):** 4.4b's apply path with `session.reverse(entry_id=…, type=TOPUP_REVERSAL)` when the target is `TOPUP_CREDIT`. The engine clamps to the available balance, never touches held coins, and records the shortfall (SD-114 (5); FR-LDG-10).
3. **Exceptions list:** one `read_snapshot()` (TD-36). `exception` filters resolve to a top-up id set through `payments.api.target_ids_with_outcome` or a ledger subquery, then page (50; at most 200).

### C.5 Audit

- **No new action.** 4.4b's `coins.reversal_requested`, `coins.reversal_approved`, `coins.reversal_rejected` and the engine's `coins.entry_written` cover it.
- Their metadata gains `gateway_reason` and `evidence_payment` (refs and enums only) when the target is a top-up credit, and the reason stays required (4.4b `REASON_REQUIRED`).
- Exceptions-view reads are not audited (as every 4.4b coin-ledger read).
- **Never recorded:** names, emails, gateway ids, receipt bodies. A test plants each value (including `campus_other`) and searches every audit column and `caplog`.

### C.6 Tests and races

Files are in `backend/tests/topups/` unless stated.

| ID | Test | Proves |
|---|---|---|
| **AT-TOP-08**, FR-TOP-15 | `test_at_top_08_no_participant_reversal.py`: no participant route name or path matches `reversal`; reversal-shaped bodies to every participant route in the live resolver give 400, 404 or 405 with nothing written; the reversal routes give 403 to Participant, Vendor, Volunteer, Event Coordinator, SideQuest Manager; a Coin Manager's request is 202 and moves no coins until an Admin approves | X-1 |
| **AT-TOP-09**, FR-TOP-16 | `test_at_top_09_shortfall.py`: credit 500 coins, spend 400 through a real redemption start and confirm (4.12a); the Admin reverses: 100 recovered, balance 0 (never negative), shortfall 400 on the entry; the list's `?exception=SHORTFALL` shows it with `recovered` and `shortfall`; held coins are untouched (a pending redemption hold survives) | C.4 step 2 |
| FR-TOP-15 evidence | `test_topup_reversal_evidence.py`: missing `gateway_reason` or `evidence_payment` → 400; another top-up's payment, a FAILED payment or an unknown ref → 409 `errors.evidence_payment`; both fields on a non-top-up target → 400; the database CHECK and trigger refuse a planted row without them (owner role) | X-2, C.2 |
| Approval | `test_topup_reversal_approval.py`: a Coin Manager request waits; the Coin Manager cannot approve their own (4.4b); the Admin approves → one `TOPUP_REVERSAL` linked to the credit; a second request for the same credit → 409 (AJ-11); a `TOPUP_REVERSAL` cannot itself be reversed through the workflow | X-1 |
| Exceptions view | `test_admin_topups_view.py`: each `exception` value finds its planted top-up and only it; exact key sets; no name, email, mobile or SAP ID (a planted `full_name` appears in no list or detail body); paging; `participant` and `state` filters; NUL and unknown values give 400; a foreign or malformed `TU-` ref gives 404; Admin and Coin Manager 200, every other role 403 before any lookup | C.3 |
| Payments read functions | `tests/payments/test_api_reads.py` (extended): the two functions return counts and ids only, and write nothing | X-4 |
| Verify | `test_topups_verify.py` (extended): check 9 finds a planted orphan reversal and a planted bad evidence ref | C.2 |
| Schema, migration | `tests/ledger/test_topup_reversal_schema.py`: the CHECK with NULL variants; the trigger for both target kinds; immutability; the reverse guard | C.2 |
| Guards | `tests/ledger/test_ledger_guards.py` (extended): `ledger` imports nothing from `topups` or `payments`; the AJ-16 guard still finds every reversal posting in `corrections.py` only | X-2 |

**Races** (`backend/tests_committed/test_topup_reversal_races.py`; builders from `tests/topups/world.py`):

| # | Race | Expected | Mutation (expected), the layer it removes |
|---|---|---|---|
| R1 | Two reversal requests for one credit, two connections | One 201 or 202, one 409 | `open_obstacle` removed: `ledger_revreq_one_open` gives 23505, mapped to 409 (the database layer) |
| R2 | An Admin's reversal against the participant's redemption start for most of the balance | Both complete; balance never negative; recovered + shortfall = credit; `ledger_verify` clean | — (G3 serialises; 4.4a's layer) |
| R3 | Two Admins approving one waiting request | One applies, the other 409 `errors.state` | — (4.4b's guard) |

### C.7 Walk steps

After 4.11a1's credit step:
1. The Coin Manager opens `GET /api/admin/topups?state=CREDITED` and finds the walk's top-up.
2. The Coin Manager requests a reversal with `gateway_reason = CHARGEBACK` and the top-up's `PY-` ref (202).
3. The Admin approves it (200).
4. The participant's coin history shows a `TOPUP_REVERSAL`, and the balance is never below 0.
5. The detail shows `reversal.state = APPLIED` with its shortfall.
6. A participant POST to the reversal route gives 403.

### C.8 Portal screens

- **Coins → "Top-ups" tab** (Admin and Coin Manager):
  - a list with state and exception chips, a participant search by Unique User ID, and paging;
  - a detail drawer with the payments, receipt-outcome counts and the reversal.
- **"Request reversal"** in the drawer (visible only on a CREDITED top-up with no open request) opens 4.4b's reversal dialog in top-up mode:
  - a gateway reason select (three values);
  - the evidence payment (the top-up's SUCCESS payments);
  - the reason with the SD-93 helper;
  - one `Idempotency-Key` per form;
  - the notice "A Coin Manager's request waits for an Admin."
- **The 4.4b approval queue** shows the gateway reason and evidence on top-up requests.
- **Vitest:** the exact POST body; the dialog's required fields; the role-based tab visibility; a 409 shown on the evidence field; the shortfall rendering. `tsc -b`, the build and `check:bundle` pass.

### C.9 Decisions (decided here)

| ID | Class | Decision | Rationale |
|---|---|---|---|
| X-1 | A | Top-up reversal goes through 4.4b's workflow and routes (AJ-2), not a new top-up route. Approval rules are 4.4b's (SD-114 (3)) | One approval queue; FR-LDG-17 already proven there |
| X-2 | A | The evidence check is a **registered checker** (`corrections.register_reversal_evidence(EntryType.TOPUP_CREDIT, checker)` from `TopupsConfig.ready()`; the `releasers.register` pattern). `ledger` never imports `topups` or `payments`. No checker registered: refused (fail closed) | 4.11a §21 left this to this CP-0; dependency direction |
| X-3 | A | `gateway_reason` and `evidence_ref` are ledger columns, with a CHECK and a trigger-enforced "exactly when the target is a top-up credit" | The reversal request is the ledger's record; the shape is proven in the database |
| X-4 | A | Two read-only functions are added to `payments.api` (accepted code in `apps/payments`; reads only, no lock, no write) | TU-1 lets `topups` read payments only through `payments.api` |
| X-5 | A | The top-up row's state does not change on reversal (it stays CREDITED); the cap keeps counting it | 4.11a TU-6; the top-up's money fields and state are set once (trigger) |
| X-6 | **B** | Evidence must be a SUCCESS payment of that top-up. A REFUNDED, DISPUTED or DUPLICATE_CAPTURE receipt is **not** required, because the gateway's notice may arrive outside the system (the fake adapter cannot produce all of them before OD-01's live adapter). The Admin approval is the control, and the view shows the receipt outcomes beside the request | FR-TOP-15 needs authorised approval, which exists; requiring a receipt would block real chargebacks reported by email. Becomes an ED entry |
| X-7 | A | No participant notification of a reversal in this slice | The SRS names no such email (FR-CNT-13 has no row); the participant sees the entry in their history with the reason (SD-116) |
| X-8 | A | A `TOPUP_REVERSAL` is not itself reversible through the workflow (`TOPUP_LATER` kept for it); a mistaken reversal is corrected by an Admin adjustment | Keeps the "one reversal per credit" chain simple; 4.4b's adjustment path exists |
| X-9 | A | The Coin Manager's top-up views show the participant by **Unique User ID only**, never `full_name`, in the list row and the detail. The coin-history drill (`VIEW_COIN_LEDGER`, 4.4b) is the only place a staff member sees more, under its own audited access | ED-35, NFR-PRIV-1 (least exposure); the 4.14 holds report does the same (4.14 B-5). Review finding |

### C.10 Category C

**None new.** ED-C10 (a top-up captured in time but not credited after an earlier cut-off) stays open with the owner. This slice only makes those payments visible (`exception=SUCCESS_NOT_APPLIED`), and does not decide them.

### C.11 File ownership

| Owned by 4.11a2 | Accepted code changed |
|---|---|
| `backend/apps/topups/{reversal_evidence,admin_selectors,admin_views,admin_serializers}.py` (new); `topups/urls.py` (append); `topups/apps.py` (register the checker); `topups/verify.py` (check 9) | `ledger/corrections.py`: `_NEVER_HERE` loses `TOPUP_CREDIT`; the evidence registry; the two body fields; `TOPUP_REVERSAL` posting for top-up targets. `ledger/models.py` (two fields); `ledger/migrations/00NN_topup_reversal_evidence.py`; `ledger/staff_serializers.py` (the two fields in request payloads) |
| `backend/tests/topups/test_{at_top_08_no_participant_reversal,at_top_09_shortfall,topup_reversal_evidence,topup_reversal_approval,admin_topups_view}.py`; `backend/tests/ledger/test_topup_reversal_schema.py`; `backend/tests_committed/test_topup_reversal_races.py` | `payments/api.py`: two read functions |
| Portal: `admin-portal/src/pages/coins/topups/**` (new), `admin-portal/src/api/topups.ts` (new) | Portal: the 4.4b reversal dialog and approval queue (top-up mode) |

### C.12 Registries touched

| Registry | Delta |
|---|---|
| Route inventory (`EXPECTED_INVENTORY`) | +2 (`admin-topups`, `admin-topup`); the Admin role walk +2 (Coin Manager allowed) |
| Capabilities | Unchanged |
| `audit/actions.py` | Unchanged (metadata keys only) |
| Credential sweep `CLASSIFICATION` | `ledger.ReversalRequest.gateway_reason`, `evidence_ref` (FIXED) |
| `scripts/srs_trace.py`; `test_srs_trace_held.py`; `map.toml` | FR-TOP-15, 16 Tested; AT-TOP-08, 09 Pass; FR-RBAC-4, FR-RBAC-5 and FR-LDG-17 reasons reworded (held counts unchanged) |
| Portal `capabilities.json`, `AppShell` | No new nav entry (a tab under Coins) |
| `docs/api/CONVENTIONS.md` | **§9m.1** (staff): the reversal body fields and the exceptions view; §3.1 gains `errors.evidence_payment` |

### C.13 Dependencies and effort

- **Needs:** 4.11a1a (on `int/final`, merged); 4.4b and 4.5 (integrated); 4.12a (integrated; AT-TOP-09 spends through a real redemption).
- **Soft:** 4.11a1b (portal Settings group and races). It is not needed, but both edit the portal, so they run one after the other or with disjoint files (4.11a2 owns `pages/coins/topups/**`).
- **Can start:** the CP-0 review now. The build can start on `int/final` now (CADO-03 style), or after `int/final` is fast-forwarded onto the line.
- **Effort:** about **3 to 3.5 hours** of backend plus **1.5 hours** of portal, plus one full isolated run.
- **Checkpoints:** CP-1 (0.5 h) the ledger migration and schema tests; CP-2 (1.5 h) the workflow extension, evidence, AT-TOP-08 and 09, R1 to R3; CP-3 (1 h) the view, verify, walk; CP-4 (portal, parallel); CP-Z (0.5 h).

---

## §D. Slice 4.12b2: redemption operator identity (redesigned under ED-C16)

### D.0 Does ED-C16 change the design? Yes.

**The outline's proposal** (`4.12` plan §21): a Volunteer re-enters their own staff credentials in a "Start shift" dialog on the shared stall device. A login verifier checks them without creating a session, and a `redemption_shift` row stamps the operator until "End shift".

**ED-C16 and ED-35 rule it out:**
1. **"Individual credentials" (item 3) and "no shared accounts" (ED-35).** The proposal assumes a stall login shared by whoever is on shift. Under the owner's policy, each stall's Vendor credentials belong to one named person. Volunteers sign in as themselves.
2. **"A Volunteer reaches only explicitly assigned tasks" (item 6).** Stall duty must be an explicit, Admin-made assignment, not a credential typed into someone else's session.
3. **Security.** A verifier that accepts another person's password without creating a session is a password oracle on a shared device, and a typed credential there can be shoulder-surfed or captured by the device. CADO-10 deferred exactly this.
4. **The SRS already allows the compliant shape:**
   - §2.2.5: a Volunteer may "operate a Vendor stall account **if assigned to one**";
   - FR-RDM-5: record the Vendor account "and, where the operating staff member is **separately signed in**, their identity too";
   - FR-RDM-3 and A-46: the Vendor account still represents the stall and owns its QR.

**The design that follows (O-1):**
- Each stall keeps exactly one Vendor account (FR-RDM-3, unchanged), now held by one named person.
- Volunteers operate the stall **from their own signed-in Volunteer accounts**, through an Admin-made, stall-scoped **operator assignment**.
- Every confirmation records the stall's Vendor account (`confirmed_by`) **and** the individual who confirmed (`operator_account`).
- There is no shift table, no credential re-entry and no shared session.

### D.1 Traceability

| ID | SRS text (short) | Built as | Status at close |
|---|---|---|---|
| FR-RDM-5 | Record on every redemption the Vendor account and, where the operating staff member is separately signed in, their identity (L2562) | `confirmed_by` = the stall's Vendor account; `operator_account` = the signed-in account that confirmed (the stall's Vendor account holder, or an assigned Volunteer). Required for every new confirmation (a `NOT VALID` CHECK, D.2) | Partial → **Tested** |
| FR-RDM-12d | The operating Volunteer should identify themselves at the start of a shift; else the Vendor account alone (L2617) | Identification **is** the individual sign-in. The fallback stays only for confirmations made before this slice (null `operator_account`, never backfilled) | Partial → **Tested** |
| FR-RDM-12c, **AT-RDM-19** | Selection and code equivalent; both audited with the operating staff member's identity (L2615, L4229) | The audit actor is the individual; metadata `operator` is that account id; selection and code give identical rows | AT-RDM-19 Partial, held → **Pass** (−1 `HELD_PARTIAL_ATS`); FR-RDM-12c → **Tested** |
| §2.2.6 "View redemptions made at that stall"; **AT-RDM-11** re-proved | The Vendor views its stall's redemptions | `GET /api/vendor/redemptions` (left to this slice by 4.12b1 §1); participant name and item only (FR-RDM-17). **For an assigned Volunteer the route lists only that person's own confirmations under the current assignment (O-5a), never the stall's history** | AT-RDM-11 re-proved on the new route (stays Pass) |
| §2.2.5 (Volunteer: "operate a Vendor stall account if assigned to one") | — | The operator assignment (O-2, O-3) | Cited as infrastructure (no FR id) |
| NFR-PRIV-1 (held) | Least exposure of personal data | Re-proved on the new route; stays held for later slices | Held (unchanged) |

### D.2 Models and migrations

**`redemption.0003_stall_operators`** (after `0002_composite_keys`; 4.12b1 has no migration):
```sql
CREATE TABLE redemption_stalloperator (
  id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  ref varchar(11) NOT NULL,                                            -- SO- + 8 Crockford characters
  vendor_id bigint NOT NULL REFERENCES redemption_vendor (id) DEFERRABLE INITIALLY DEFERRED,
  account_id bigint NOT NULL REFERENCES accounts_account (id) DEFERRABLE INITIALLY DEFERRED,
  assigned_by_id bigint NOT NULL REFERENCES accounts_account (id) DEFERRABLE INITIALLY DEFERRED,
  assigned_at timestamptz NOT NULL,                                    -- set by the service (statement_timestamp())
  assign_reason text NOT NULL,
  ended_at timestamptz NULL, ended_by_id bigint NULL REFERENCES accounts_account (id) DEFERRABLE INITIALLY DEFERRED,
  end_reason text NULL,
  CONSTRAINT redemption_operator_ref_key UNIQUE (ref),
  CONSTRAINT redemption_operator_ref_format CHECK (ref ~ '^SO-[0-9A-HJKMNP-TV-Z]{8}$'),
  CONSTRAINT redemption_operator_reasons CHECK (char_length(btrim(assign_reason)) BETWEEN 1 AND 2000),
  CONSTRAINT redemption_operator_end_shape CHECK (
       (ended_at IS NULL AND ended_by_id IS NULL AND end_reason IS NULL)
    OR (ended_at IS NOT NULL AND ended_by_id IS NOT NULL AND end_reason IS NOT NULL
        AND char_length(btrim(end_reason)) BETWEEN 1 AND 2000 AND ended_at >= assigned_at)));
CREATE UNIQUE INDEX redemption_operator_one_live ON redemption_stalloperator (account_id)
  WHERE ended_at IS NULL;                         -- at most one live stall per Volunteer; partial, so ending is a non-key update
CREATE INDEX redemption_operator_vendor_idx ON redemption_stalloperator (vendor_id, ended_at);
-- Trigger (restrict_violation; every role): no DELETE or TRUNCATE; ref, vendor_id, account_id, assigned_*,
--   assign_reason immutable; the end columns NULL -> value once (re-assignment is a new row).

ALTER TABLE redemption_redemption ADD CONSTRAINT redemption_operator_required
  CHECK (state <> 'CONFIRMED' OR operator_account_id IS NOT NULL) NOT VALID;
  -- NOT VALID: enforced for every new confirmation; rows confirmed before 4.12b2 keep a truthful null
  -- (FR-RDM-12d's fallback) and are never updated again (4.12a's one-change guard). RunSQL only; the model does
  -- not declare it; `integrity.py` maps it.
-- Last operation (TD-42; runs first in reverse): LOCK both tables IN SHARE MODE; refuse while any operator row
--   exists or any redemption has operator_account_id IS NOT NULL.
```
- The table is not append-only: an assignment ends once, under its trigger (the 4.4b request pattern).
- **Not proven by the database** (checked by `redemption_verify`, new checks 6 to 8, each with a planted-row test; the role is judged **at assignment time** and a role change ends the live assignment, O-9):
  - **check 6:** every **live** operator row's account has role VOLUNTEER. The role is judged at assignment time by the service (D.4, under a share lock), and a role change **ends** the live assignment in the same transaction (O-9; hook at `staff_accounts.py:268-269`), so a live row can never name a non-Volunteer. Ended rows are not judged by today's role, which may legitimately have changed since;
  - **check 7:** no live operator account is any stall's Vendor account;
  - **check 8:** every `operator_account` on a confirmation made after the migration is either the stall's Vendor account or an operator whose assignment to that stall was live at `confirmed_at`.

### D.3 Endpoints and capabilities (server side)

**New capability (+1):** `OPERATE_ASSIGNED_STALL {VOLUNTEER}` (source: SRS §2.2.5). The role alone confers nothing: every route also requires a **live assignment** to an ACTIVE stall, or it answers 403 `FORBIDDEN` before any lookup. `OPERATE_STALL {VENDOR}` is unchanged, which keeps §2.4's "Display stall QR: Vendor only".

**Stall context (O-4).** `flow.stall_context(account) -> StallContext(vendor, role)` replaces `stall_for`:
- a VENDOR account → its own stall (`role = PRIMARY`);
- a VOLUNTEER account → the stall of its live assignment (`role = OPERATOR`);
- anything else, or no stall → 403.

| Route (4.12a or new) | Vendor (its stall) | Volunteer with a live assignment | Volunteer without one | Other roles |
|---|---|---|---|---|
| `vendor-stall` GET | 200 | 200 (stall name, location, hours, state; never `qr_rotated_at`) | 403 | 403 |
| `vendor-stall-qr` | 200 | **403** (O-5: §2.4 "Display stall QR" is Vendor only) | 403 | 403 |
| `vendor-holds`, `vendor-redemption-lookup`, `vendor-redemption-confirm` | 200 | 200 | 403 | 403 |
| `vendor-inventory` GET | 200 | 200 (read only) | 403 | 403 |
| `vendor-settlement` (4.12b1) | 200 | **403** (O-5: FR-RDM-26 "a Vendor views its own settlement") | 403 | 403 |
| **`vendor-redemptions`** (new) `GET /api/vendor/redemptions?state=&method=&page=` | 200 (the stall's full list) | 200, **own confirmations only** under the current assignment (O-5a) | 403 | 403 |
| **`admin-vendor-operators`** (new) `GET`, `POST /api/admin/vendors/<VN>/operators` | 403 | 403 | 403 | Admin only (`MANAGE_VENDORS`) |
| **`admin-vendor-operator-end`** (new) `POST /api/admin/vendors/<VN>/operators/<SO>/end {reason}` | 403 | 403 | 403 | Admin only (`MANAGE_VENDORS`) |

**Shapes:**
- **`vendor-redemptions` row:** `{"redemption", "participant_name", "item": {"ref", "name", "category"}, "price_coins", "state", "created_at", "confirmed_at", "method", "operator": {"name"} | null}`. Participant name and item only (FR-RDM-17; AT-RDM-11). `operator.name` is the confirming staff member's full name, shown only to the same stall. Never a balance, email, mobile, SAP ID, Unique User ID or code. Paged 50, at most 200.
- **Operator scope of `vendor-redemptions` [A] O-5a (review):** for an OPERATOR caller the route returns only rows with `state = CONFIRMED`, `operator_account_id` = the caller **and** `confirmed_at` at or after the live assignment's `assigned_at`. A re-assigned Volunteer never sees an earlier assignment's rows, and no row confirmed by the Vendor or by another operator, and no pending, cancelled or expired row, is ever returned. A `state` filter other than `CONFIRMED` gives 400 `NOT_ACCEPTED`. The `operator` object is omitted (it is the caller). The assigned Volunteer's other windows are the **open holds** (`vendor-holds`, pending redemptions) and the single-redemption lookup. The stall's full redemption history, with participant names, is a PRIMARY (Vendor) view only.
- **Operator create body:** `{"account_id": <int>, "reason": "…"}`. The account must be a VOLUNTEER, in any state except deleted. It must not already have a live assignment (409 `errors.account_id`, also on 23505 `redemption_operator_one_live`). It must not be any stall's Vendor account (409; a VOLUNTEER never is, but checked). The stall must exist (404). **201:** `{"operator": {"ref", "account": {"id", "full_name", "state"}, "assigned_at", "ended_at": null}}`.
- **Operator list:** live and ended rows for the stall, newest first.
- **End:** sets `ended_*`. A replay of an ended row is 200 with `replayed: true`.

**Account control stays with the Admin (ED-C16 item 9).** This slice creates no account and changes none. The Admin creates the Volunteer account through the existing staff-account route (SD-122), then assigns it. Suspending the account (Phase 2) blocks it at the gate on every request.

### D.4 Flows

**Confirm (4.12a §6, changed in three places):**
1. **Resolution.** `stall_context(request.user)` resolves the stall and the role (plain reads). The `(vendor, confirm_key)` replay and the 404 checks are unchanged.
2. **G1.** `engine.lock(participants=[pid], actor=Actor.staff(caller.pk, roles={VENDOR} or {VOLUNTEER}))`. The caller is re-read ACTIVE with its role (AUD-30).
3. **G11 (new first step, OPERATOR only).** The caller's live assignment row `FOR SHARE`, re-read: still live and still at this stall, or 403 `FORBIDDEN` ("Your stall assignment has ended."). Then the stall `FOR SHARE`, item, allocation (4.12a, unchanged), and `require_open` (stall ACTIVE; the stall's Vendor account ACTIVE and VENDOR).
4. **G12 onward:** unchanged.
5. **The UPDATE** sets `confirmed_by_id = vendor.account_id` (the stall's Vendor account, FR-RDM-5) and `operator_account_id = caller.pk`. For a PRIMARY caller both are the same account.
6. **The DISPENSE movement's actor** is the caller.
7. **Audit** `redemption.confirmed`: the actor is the caller; metadata `"operator": caller.pk`, plus `"operator_role": "PRIMARY" | "OPERATOR"` (O-6).

**Unchanged:**
- **Lookup, holds and inventory:** the same as 4.12a, with the stall from `stall_context`. The code-miss limit stays per stall, so a Volunteer's misses count against the stall's limit.
- **Cancel and expiry:** the participant and SYSTEM. No operator.

**Assign (Admin):**
1. Parse and bound.
2. Parse the target id. The role check is done **inside** the transaction below, as its first action, under a share lock (O-9).
3. One transaction:
   - the target account `FOR SHARE` (after the actor lock, AUD-30), re-read: role VOLUNTEER and not deleted, else 409 `errors.account_id`. A concurrent role change waits for this lock, so it cannot slip between the check and the insert;
   - the stall `FOR SHARE` (it must exist);
   - INSERT. `redemption_operator_one_live` turns a concurrent second assignment into 23505, then 409;
   - audit `redemption.operator_assigned`.

**End (Admin):** the assignment `FOR NO KEY UPDATE`; set the end columns; audit `redemption.operator_ended` (reason required). In-flight confirmations by that Volunteer hold the row `FOR SHARE`, so the end waits for them (milliseconds), and every later confirmation sees it ended (race R1).

**Role change (hook in `accounts`, O-9):** `staff_accounts.py:266-269` saves the new role, ends the sessions (`invalidate_account_sessions`) and, a few lines later, revokes ineligible grants. Nothing there ends a stall assignment, so as first drafted a Volunteer promoted or demoted elsewhere would have kept a live assignment. A small registered hook fixes it: after `revoke_ineligible_grants`, still inside the role-change transaction and under the target's row lock, `staff_accounts` calls the registered role-change releasers. `RedemptionConfig.ready()` registers `end_assignments_on_role_change`, which takes the account's live assignment `FOR NO KEY UPDATE`, ends it (`ended_by` = the acting Admin, `end_reason` = "Role changed") and audits `redemption.operator_ended` with `cause: role_change` under the same correlation id. `accounts` never imports `redemption`. A rollback of the role change rolls the end back with it.

**Lock order:** G1 (participant `KEY SHARE`, caller `SHARE`) → G3 → **G11: assignment `SHARE` → stall → item → allocation** → G12 redemption → hold. The Admin paths take G11 rows only (assignment, or stall then INSERT), so no cycle. The assignment INSERT takes `KEY SHARE` on the stall row and the accounts (FK), which a confirmation's `FOR SHARE` does not block.

**Lock order, Admin and role-change paths:** assign = actor, target account `SHARE`, stall `SHARE`, INSERT; role change = target account `UPDATE`, then the assignment `FOR NO KEY UPDATE`. A confirmation holds the caller `SHARE` first (G1), so a role change waits for an in-flight confirmation and every later confirmation sees the assignment ended (R16). No cycle: accounts always come before the assignment and the stall.

### D.5 Audit

| Action | Actor | Target | Reason | Metadata (ids and enums only) |
|---|---|---|---|---|
| `redemption.operator_assigned` (new) | Admin | `("vendor", VN-)` | **Required** | `operator` (`SO-` ref), `account_id` |
| `redemption.operator_ended` (new) | Admin | `("vendor", VN-)` | **Required** | `operator`, `account_id`, `cause` (`admin` or `role_change`) |
| `redemption.confirmed` (4.12a; metadata changed) | The signed-in caller | `("redemption", RD-)` | — | Existing keys; `operator` = the caller's id (was null); `operator_role` |

**Never recorded:** participant contact data, the redemption code, the QR token. A test plants each value, including the Volunteer's email, and searches every audit column and `caplog`.

### D.6 Tests and races

Files are in `backend/tests/redemption/` unless stated. Builders are in `tests/redemption/world.py`.

| ID | Test | Proves |
|---|---|---|
| **AT-RDM-19**, FR-RDM-12c, FR-RDM-5 | `test_at_rdm_19_operator.py`: an assigned Volunteer confirms one redemption by selection and one by code. The entries, movements and state are identical in shape; `confirmed_by` is the stall's Vendor account; `operator_account` is the Volunteer; the audit actor is the Volunteer, with `operator_role: OPERATOR`. A confirmation by the stall's Vendor account has `operator_account` = that account and `operator_role: PRIMARY` | D.4 |
| FR-RDM-12d | `test_operator_required.py`: a planted confirmation without `operator_account` (owner role, hook bypassing the service) gives 23514 `redemption_operator_required`; a row confirmed before the migration (planted with the constraint absent, then the migration re-applied) still exists and is unchanged | D.2 |
| **AT-RDM-11** (re-proved) | `test_vendor_redemptions.py`: exact key sets for the PRIMARY and OPERATOR callers; seeded email, mobile, SAP ID, Unique User ID and balance appear in no body; another stall's redemptions never appear; `state` and `method` filters; NUL gives 400. **For the OPERATOR caller:** only own confirmations since the current assignment's `assigned_at` are returned; the Vendor's confirmations, another operator's, an earlier assignment's, and every pending, cancelled or expired row are absent (their planted participant names appear in no body); `state=PENDING` gives 400 | D.3 |
| Least privilege (ED-C16 items 4, 6) | `test_operator_permissions.py`: every cell of the D.3 table (including the OPERATOR's scoped `vendor-redemptions`), for every role, before any lookup. A Volunteer without a live assignment gets 403 on every vendor route; with one, 403 on QR and settlement; after the end, 403 at once; an assigned Volunteer gets 403 on every other stall's data (no stall id exists in any request) | O-3, O-5 |
| Admin assignment | `test_operator_admin.py`: assign with a reason; a missing reason → 400; a non-VOLUNTEER account → 409; a second live assignment → 409; end with a reason; replay; re-assign creates a new row; Coin Manager and every other role 403 | O-2 |
| Schema | `test_operator_schema.py`: every CHECK with NULL variants; the partial index predicate in `pg_index`; the trigger; the non-key UPDATE probe on ending (a `FOR KEY SHARE` holder does not block it); the reverse guard | D.2 |
| Lock order | `test_redemption_lock_order.py` (extended): captured SQL for an OPERATOR confirmation shows the assignment `FOR SHARE` after G3 and before the stall | D.4 |
| Verify | `test_redemption_verify.py` (extended): checks 6 to 8 find their planted rows | D.2 |
| Role change | `test_operator_role_change.py`: a role change of a Volunteer with a live assignment ends it in the same transaction (`cause: role_change`, same correlation id, `ended_by` the Admin); the next confirmation is 403; a rollback of the role change leaves the assignment live; assigning a non-Volunteer, or one whose role changed first, is 409; check 6 finds a planted live row whose account is not a VOLUNTEER | O-9, D.2 check 6 |
| Audit | `test_redemption_audit.py` (extended): the new actions' keys; planted values absent | D.5 |

**Races** (added to `backend/tests_committed/test_redemption_races.py`):

| # | Race | Expected | Mutation (expected), the layer it removes |
|---|---|---|---|
| R12 | The Admin ends an assignment against that Volunteer's confirmation, both orders (hooks) | End first: 403, nothing written. Confirm first: CONFIRMED with the operator, then the end commits | Assignment read without `FOR SHARE`: a confirmation commits after the end (assertion fails) |
| R13 | Two Admins assign one Volunteer to two stalls at once | One 201, one 409 | Service pre-check removed: `redemption_operator_one_live` gives 23505, mapped to 409 (the database layer) |
| R14 | Stall suspension against an operator's confirmation (4.12a R6 re-run with an OPERATOR caller) | As R6 | As R6 |
| R15 | The Vendor account holder and an assigned Volunteer confirm the same redemption with different keys | One 200, one 409; one DEBIT, one DISPENSE | — (4.12a's layers) |
| R16 | The Admin changes a Volunteer's role against that Volunteer's confirmation, both orders | Role change first: the assignment is ended and the confirmation is 403, nothing written. Confirm first: CONFIRMED with the operator, then the role change commits and ends the assignment | The role-change hook removed: check 6 flags the live row and the post-change confirmation succeeds (assertion fails) |

**Mutation-capable negatives (expected until run):**
- **N-1:** `operator_account` left null → `redemption_operator_required` refuses (500 where 200 is expected).
- **N-2:** `stall_context` falls back to any stall for a Volunteer → the permission test fails.
- **N-3:** the QR route accepts `OPERATE_ASSIGNED_STALL` → the permission test fails.
- **N-4:** the OPERATOR's `vendor-redemptions` returns the stall's full list → the O-5a test fails.
- **N-5:** `end_assignments_on_role_change` is not registered → the role-change test and R16 fail.

### D.7 Walk steps

1. The Admin creates a Volunteer account (existing staff route), which completes its password setup.
2. The Admin assigns it to the walk's stall, with a reason.
3. The Volunteer signs in, reads `vendor-holds` and confirms the waiting redemption by selection.
4. `vendor-redemptions` (as the Vendor) shows `operator.name` = the Volunteer and `method: SELECTION`. As the Volunteer, the same route lists only that Volunteer's own confirmation.
5. The audit log shows `redemption.confirmed` with the Volunteer as actor.
6. The Volunteer gets 403 on `vendor-stall-qr` and `vendor-settlement`.
7. The Admin ends the assignment; the Volunteer's next `vendor-holds` is 403.
8. The Admin changes the Volunteer's role through the existing staff-account route: the assignment is ended in the same transaction (the operators list shows it ended, cause `role_change`) and the Volunteer's sessions are gone.

### D.8 Portal screens

- **Vendors → stall detail → "Operators" panel** (Admin only):
  - live and ended assignments;
  - "Assign Volunteer" (a picker over VOLUNTEER accounts, with a reason);
  - "End" (`ReasonDialog.tsx`);
  - the note "Volunteers sign in with their own accounts. Never share the stall's Vendor login."
- **Stall page:**
  - shown to a Volunteer with a live assignment (navigation by the new capability, and by a `GET /api/vendor/stall` 200);
  - the QR and "My figures" (settlement) parts are hidden for the OPERATOR role;
  - a new **"Redemptions"** tab lists the stall's redemptions with the operator name for the Vendor; for an assigned Volunteer it lists only that person's own confirmations under the current assignment (O-5a).
- **Vitest:** the navigation per role (Volunteer with and without an assignment); the exact assign and end bodies; hidden QR and settlement for OPERATOR; the redemptions table's key set. Then `tsc -b`, the build, `check:bundle`, and a 360 px browser check for the stall page.

### D.9 Decisions (decided here)

| ID | Class | Decision | Rationale |
|---|---|---|---|
| O-1 | A (forced by owner policy) | **The credential re-entry "shift" design is withdrawn.** Operators sign in with their own accounts; no shift table, no verifier route, no shared session | ED-C16 items 3 and 6; ED-35 "no shared accounts"; CADO-10's security concern (D.0) |
| O-2 | A | An Admin-made, stall-scoped `redemption_stalloperator` assignment, at most one live stall per Volunteer, ended with a reason, re-assigned as a new row. Admin only (`MANAGE_VENDORS`) | ED-C16 item 6 "explicitly assigned"; item 9 keeps account control with the Admin, and an assignment is not an account change |
| O-3 | **B** | Operators are **VOLUNTEER-role** accounts, not extra VENDOR accounts. The Vendor account stays one per stall | SRS §2.2.5, FR-RDM-3, FR-RDM-5 and A-46 (per-person vendor accounts were the rejected alternative). Alternative: per-person VENDOR accounts sharing a stall, which breaks FR-RDM-3's 1:1. Becomes an ED entry |
| O-4 | A | `stall_context` is the single resolver of "which stall may this caller act for". No request ever names a stall | ED-C16 item 4; 4.12a's "no vendor route accepts an identifier" kept |
| O-5 | **B** | An assigned Volunteer gets the **open holds**, lookup, confirm, the inventory read (stock levels only) and a redemptions list limited to **their own confirmations under the current assignment** (O-5a). **Not** the stall's redemption history with participant names, the QR display, the settlement figures or any stall change | §2.4 "Display stall QR: Vendor only"; FR-RDM-26 names the Vendor; least privilege and least exposure of participant names (ED-C16, NFR-PRIV-1). The owner may widen it with a one-line change. Becomes an ED entry |
| O-6 | A | `confirmed_by` = the stall's Vendor account; `operator_account` = the signed-in individual, for every new confirmation (`NOT VALID` CHECK). History is never backfilled | FR-RDM-5 asks for both; truthful history; FR-RDM-12d's fallback applies only to old rows |
| O-7 | A | The capability `OPERATE_ASSIGNED_STALL {VOLUNTEER}` is new; `OPERATE_STALL {VENDOR}` is unchanged | Keeps the §2.4 pins exact; the Volunteer row cites §2.2.5 |
| O-8 | A | No "on shift" time window in the assignment: the Admin ends it. A suspended Volunteer is stopped by the gate; an idle session times out at 30 minutes (NFR-SEC-3) | The smallest control that meets item 6; windows can be added later without changing the model's meaning |
| O-9 | A | **Operator role is judged at assignment time and a role change ends the live assignment.** The service checks VOLUNTEER under a share lock at assign; `staff_accounts` calls a registered role-change releaser (D.4) that ends the live assignment in the same transaction. `redemption_verify` check 6 then holds for every live row | Review finding: `staff_accounts.py:268-269` ended sessions and grants but not assignments |

**NEEDS INDEPENDENT REVIEW (security-auditor) at CP-0:** O-1 to O-5, with the checklist:
- server-side scoping of every vendor route for a VOLUNTEER caller, including the OPERATOR's own-confirmations-only `vendor-redemptions` (O-5a);
- the R12 ordering;
- the absence of any stall id or account id in vendor requests;
- the 403-before-lookup rule.

CADO-10 asked for this review. It reviews the redesign, not the withdrawn proposal.

### D.10 Category C (owner; none blocks a checkpoint)

| ID | Question | Interim (built) |
|---|---|---|
| C-1 | Will the President or VP issue individual Volunteer accounts for stall duty, and assign them? Account control is theirs alone (ED-C16 item 9). | With no assignment, each stall is operated by its Vendor account holder alone, and that person is recorded as the operator. Nothing is blocked |
| C-2 | Confirm, as an operating rule for the stall briefing, that each stall's Vendor login is held by **one named person** and never shared (ED-35, ED-C16 item 3). The system can attribute, but cannot detect a shared password. | The portal note (D.8) and the runbook line. SRS B-03 ("operated by volunteers on shift", UNCONFIRMED) and A-46 are recorded as SRS v1.5 errata candidates (ED-C9) |

### D.11 File ownership

| Owned by 4.12b2 | Accepted code changed |
|---|---|
| `backend/apps/redemption/services/operators.py` (new: assign, end, `stall_context`); `redemption/operator_views.py`, `operator_serializers.py` (new); `redemption/migrations/0003_stall_operators.py` (new) | `redemption/services/flow.py` (`stall_context` in place of `stall_for`; the G11 assignment lock; the UPDATE and audit metadata); `redemption/locks.py` (`lock_operator`); `redemption/selectors.py` (the stall's redemptions); `redemption/views.py` (the context resolver; `vendor-redemptions`); `redemption/urls.py` (+3); `redemption/models.py`; `redemption/verify.py` (checks 6 to 8); `redemption/integrity.py` |
| `backend/tests/redemption/test_{at_rdm_19_operator,operator_required,vendor_redemptions,operator_permissions,operator_admin,operator_schema}.py`; race additions | `access/capabilities.py` (+1); `audit/actions.py` (+2; `REASON_REQUIRED` +2) |
| Portal: `admin-portal/src/pages/vendors/Operators*.tsx`; `pages/stall/Redemptions*.tsx` | Portal: `pages/stall/**` (role-aware parts), `api/redemption.ts`, `auth/capabilities.json`, `AppShell` (Stall entry for an assigned Volunteer) |
| `backend/tests/redemption/test_operator_role_change.py`; race R16 | `accounts/services/staff_accounts.py`: one call to the registered role-change releasers after `revoke_ineligible_grants` (a comment citing this plan; the Phase 2 owner reviews); a small `accounts` releaser registry (new); `redemption/apps.py` registers the releaser |

### D.12 Registries touched

| Registry | Delta |
|---|---|
| Route inventory (`EXPECTED_INVENTORY`) | +3 (`vendor-redemptions`, `admin-vendor-operators`, `admin-vendor-operator-end`); the Admin role walk +2 |
| Capabilities (`SRS_2_4` pins, `capabilities.json`, `capabilities.test.ts`) | +1 (`OPERATE_ASSIGNED_STALL {VOLUNTEER}`) |
| `audit/actions.py` | +2; `REASON_REQUIRED` +2 |
| Credential sweep `CLASSIFICATION` | `redemption.StallOperator` (ref FIXED; reasons FREE) |
| `KNOWN_CREATION_CALLS` | `services/operators.py` |
| `scripts/srs_trace.py`; `test_srs_trace_held.py`; `map.toml` | FR-RDM-5, 12c, 12d Tested; `HELD_PARTIAL_ATS` −1 (AT-RDM-19) |
| Role-change releasers (`accounts`) | **New** registry with one entry (`redemption.end_assignments_on_role_change`); a test asserts `accounts` imports nothing from `redemption` |
| Portal `shell.test.tsx` and `capabilities.test.ts` | The Volunteer navigation gains "Stall" (shown only with a live assignment) |
| `docs/api/CONVENTIONS.md` | **§9q.1** (under 4.12b1's 9q): operators, `vendor-redemptions`, and the OPERATOR role's limits |

### D.13 Dependencies and effort

- **Needs:**
  - 4.12a (integrated);
  - **4.12b1** (`wip/4.12b1-settlement` @ `72132ba`, committed, **not integrated**): this slice edits the same `redemption/urls.py`, views and CONVENTIONS §9q, and puts `vendor-settlement` behind the PRIMARY role;
  - `wip/admin-access-policy` (integrated: Admin-only staff accounts, SD-122).
- **Can start:** the CP-0 review and the security review of O-1 to O-5 now. The build starts after 4.12b1 is merged to the integration base. There is no dependency on 4.5, 4.6 or 4.11.
- **Effort:** about **3.5 to 4 hours** of backend plus **1.5 to 2 hours** of portal, **5 to 6 hours in all** (the first draft said 3 to 3.5 h and 1.5 h; the role-change hook, the operator-scoped list and their tests add the difference), plus one full isolated run and the independent security review (about 45 minutes, read-only).
- **Checkpoints:** CP-1 (0.5 h) the migration and schema tests; CP-2 (1.75 h) `stall_context`, assignment, the role-change hook (O-9), the confirm changes, AT-RDM-19, the permissions matrix, R12, R13 and R16; CP-3 (1.25 h) the operator-scoped redemptions list (O-5a), verify, R14 and R15, the walk; CP-4 (portal, parallel); CP-Z (0.5 h).

---

## E. Summary for scheduling

| Slice | Hard dependencies | Integrated? | Start now? | Effort (backend + portal) |
|---|---|---|---|---|
| 4.6b2 | 4.6b1; 4.7b1 (`current` hook) | 4.6b1 **no** (`wip`, `4f01eb9`); 4.7b1 on `int/final` | CP-0 yes; build after 4.6b1 joins `int/final` | 2.5–3 h + 0 |
| 4.7b2 | 4.7b1; 4.6b1 | As above | CP-0 yes; build on the same base as 4.6b2 (can run beside it); **4.6e's CP-0 must record the CHECKED_IN decision (V-1)** | 2–2.5 h + 0.5 h |
| 4.11a2 | 4.11a1a; 4.4b; 4.12a (for AT-TOP-09) | 4.11a1a on `int/final`; the others yes | **Yes**, on `int/final` (portal sequenced with 4.11a1b) | 3–3.5 h + 1.5 h |
| 4.12b2 | 4.12a; 4.12b1; the access policy | 4.12b1 **no** (`wip`, `72132ba`) | CP-0 and the security review yes; build after 4.12b1 is merged | **5–6 h** (3.5–4 h backend + 1.5–2 h portal) |

**What adoption would record:**
- Category A items become TD entries (G-1 to G-7, V-2 to V-7, X-1 to X-5, X-7 to X-9, O-1, O-2, O-4, O-6 to O-9).
- Category B items become ED entries pending owner review (V-1, X-6, O-3, O-5).
- 4.12b2's C-1 and C-2 go to the owner's batch and block nothing.

---

## Review resolutions

This section answers the independent review of the first draft. The cited code facts were re-read before each fix.

### Code facts checked

| Claim | Result |
|---|---|
| `staff_accounts.py:268`: "live assignments end on a role change" | **Not true of the code today; the fix is new.** Lines 266 to 269 save the role and call `invalidate_account_sessions`, and `revoke_ineligible_grants` (`access/services.py:404`) ends only permission grants. Nothing ends a stall assignment, so a live assignment would survive a role change and check 6 would then be false. The plan adds a registered role-change hook (O-9). The reviewer's sentence is applied as a design requirement, not as an existing fact |
| `notif_email_announcement_once` backs R9 | **Confirmed** on `int/final` (`notifications/migrations/0003_notification_preferences.py`, `notifications/models.py`; tests at `tests/content/test_announcement_fanout.py:381` and `test_announcement_schema.py:416` already assert it) |
| 4.6e's plan covers the CHECKED_IN audience | **Not covered.** `4.6e-CHECKIN-CP0-PLAN.md` has no mention of event email or `EVENT_EMAIL_STATES`. This file cannot edit it, so the blocker is recorded here and must be added there by the coordinator |
| 4.11a2 list row shows `full_name` | **Confirmed** in the first draft's list row (C.3) |

### Findings to fixes

| Finding | Fix | Where |
|---|---|---|
| **4.12b2 O-5**: the operator must not see the stall's full redemption history with participant names | An assigned Volunteer gets the open holds and their OWN confirmations under the current assignment only (`confirmed_at` at or after the live `assigned_at`, `operator_account` = caller, `CONFIRMED` only); the full list is a Vendor view | D.3, O-5, O-5a, D.6 tests, D.8, N-4 |
| **4.12b2 check 6**: the VOLUNTEER check is made at assignment time, and live assignments end on a role change | The role is judged under a share lock inside the assign transaction; a registered role-change hook ends the live assignment in the role-change transaction; check 6 now covers live rows only; test and race R16 | D.2, D.4, O-9, `test_operator_role_change.py`, R16, N-5 |
| **4.7b2 R9**: prove email-once with a 23505 | R9 gets a mutation that removes the cursor's skip; the database refuses the second row with 23505 on `notif_email_announcement_once`, and the test asserts it | B.6 R9 |
| **4.7b2**: the CHECKED_IN audience | Recorded as a blocker for 4.6e's CP-0 in V-1, B.13 and the scheduling table | B.9 V-1, B.13, §E |
| **4.11a2**: show the Unique User ID, not `full_name`, to the Coin Manager | The list row and detail carry `unique_user_id` only; the test plants a name; new decision X-9 | C.3, C.6, C.9 (X-9) |
| **4.12b2 estimate** | 5 to 6 h (3.5 to 4 h backend and 1.5 to 2 h portal); checkpoint times scaled | D.13, §E |

### Not applied

Nothing was declined. Two notes:
- The inventory read stays available to an assigned Volunteer. It shows stock levels only and no participant value, so it is not part of the "history with names" the review objects to.
- The CHECKED_IN blocker is recorded here, but the 4.6e plan itself was not touched (this task edits only the three plans).

### New owner questions

None. O-5 stays a Category B reading (an ED entry, pending owner review) with the tighter scope; O-9 and X-9 are Category A.

## Coordinator decision, 11 December 23:15 (resolves V-1)

4.6e (CI-11) adds the registration edge CONFIRMED to CHECKED_IN, and its CI-16 counts "confirmed" as CONFIRMED plus CHECKED_IN. The 4.7b2 audience is therefore **CONFIRMED and CHECKED_IN** (Category B reading): an attendee who has already checked in still receives announcements for the event they attend. The literal `{CONFIRMED}` in V-1 is replaced accordingly, and the audience query and its tests must include both states.
