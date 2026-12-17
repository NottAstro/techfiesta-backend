# Reliability and Locking — Design

**Status:** Phase 1 design document. Nothing in it is implemented.
- The transactional outbox is proposal **TB-65** and the locking helpers are proposal **TB-66**. Both are **unapproved**.
- This document records what the SRS requires and how each proposal would meet it, so the decision can be made before the first module that needs it (Phase 2 email; Phase 4.4 ledger).

## 1. Transactional outbox (TB-65 — proposal)

### 1.1 The problem
Several SRS behaviours need *something to happen after a database change, reliably*:
- email after signup, confirmation or cancellation (FR-CNT-13, FR-CNT-14 with recorded outcomes, FR-CNT-11 queued and rate-controlled);
- later, notifications from payment and roster changes.

The obvious implementation, `transaction.on_commit(lambda: task.delay(...))`, loses work in two cases:
- the process dies between commit and enqueue;
- the broker is unreachable at that moment.

The business change is committed, the email never happens, and nothing records that it was lost. That conflicts with FR-CNT-14 (every email recorded with its delivery outcome).

### 1.2 Proposed design
| Element | Design |
|---|---|
| Table `OutboxMessage` | `id`; `topic` (e.g. `email.registration_confirmed`); `payload` JSONB with **IDs only, never secrets** (FR-DATA-25/29); `dedupe_key` (unique, nullable); `state` (`PENDING`, `PROCESSING`, `DONE`, `FAILED`, `DEAD`); `attempts`; `available_at`; `locked_until`; `last_error`; `created_at`; `processed_at` |
| Writing | `outbox.enqueue(topic, payload, dedupe_key=None)` must run inside the business transaction; it asserts it is in an atomic block. Commit and message are one unit: both or neither |
| Dispatching | A periodic job (Celery beat) plus an `on_commit` "kick" for low latency. It claims due rows with `SELECT … FOR UPDATE SKIP LOCKED LIMIT n`, so concurrent dispatchers never take the same row |
| Delivery semantics | At least once. Handlers are idempotent, keyed on the message ID (e.g. the email log has a unique constraint on the outbox message) |
| Failure | Exponential backoff via `available_at`; after N attempts the row becomes `DEAD` and is surfaced in operational health (FR-ANL-2 "failed email deliveries") |
| Secrets | A payload validator refuses secret-looking keys. Credential emails (OTP, setup link, reset) carry only the account ID and purpose; the handler generates the credential at send time (TB-47) |

### 1.3 SRS drivers
- FR-CNT-11 (queued, rate-controlled, per-recipient outcome).
- FR-CNT-14 (every email recorded and auditable).
- FR-LDG-8 / §1.3 (one transaction per business event: the outbox row joins that transaction rather than adding a second system to keep consistent).
- FR-PAY-7 (idempotent processing).

### 1.4 If TB-65 is not approved
Use `on_commit` enqueueing and record the email in the email log *before* enqueueing. The log's `PENDING` rows then show what may have been lost, and a manual resend path is needed. Simpler, but losses become visible rather than impossible.

### 1.5 Test design
- Rollback produces no message; commit produces exactly one.
- Two dispatchers in parallel, as threads on separate connections, never process the same row.
- A failing handler goes through retry, backoff and finally `DEAD`.
- A secret key in a payload is refused.
- A duplicate `dedupe_key` is a no-op.

## 2. Locking (TB-66 — proposal)

### 2.1 What the SRS requires
| Requirement | Locking need |
|---|---|
| FR-LDG-9, AT-PAY-10 | Lock the participant's balance for any read-then-write; two spends must not both succeed |
| FR-REG-5d, FR-REG-10, AT-REG-03f | Lock every affected event's capacity counter in one transaction; the last place goes to exactly one checkout |
| FR-RDM-21, FR-DATA-13, AT-RDM-09 | Lock the inventory item; the last unit goes to exactly one redemption |
| FR-PRD-18, FR-SQ-64b | Settlement and scheduled jobs are idempotent and must not run twice concurrently |
| NFR-SYS-1 | Row-level locking available (verified in Phase 1: `tests/core/test_platform_capabilities.py`) |

### 2.2 Proposed conventions and helpers

> **Note (2026-12-10).** The lock order in force for Phase 2 and Phase 4 is the merged global order G0 to G12 in `docs/phase-4/4.3-EVENTS-CP0-PLAN.md` §10.1, with rules R1 to R7. Slice 4.15a adds two non-waiting sweeps that fit it: G1 account `FOR NO KEY UPDATE SKIP LOCKED`, then G2 `PendingProfileChange` `FOR UPDATE SKIP LOCKED` (4.15a plan §6, as revised in its review round). Slice 4.7a adds no G0 family: an email template save or reset takes the actor at G1 `FOR SHARE`, reads plainly, then inserts the version row at G12, where `UNIQUE (template_key, version)` decides two saves at one version (a 409); the email worker's order is unchanged, with one plain read of the latest template version inside its savepoint (4.7a plan §10). Slice 4.2a adds level G6a for content rows, between G6 and G7: the actor at G1 `FOR SHARE` first, then, within G6a, the tier, then the owner row (sponsor, speaker or FAQ entry), then its image, one owner row per transaction; names and versions are decided by unique constraints and 409s, and public reads take no locks (4.2a plan §10). Slice 4.4a places the coin ledger: one `ledger.locks.lock()` per atomic block takes the participants at G1 (`FOR KEY SHARE`; a staff actor `FOR SHARE`) in ascending order, then their `ledger_balance` rows at G3 in ascending order, before any consumer level; holds are taken at G12; the hold-expiry job uses `SKIP LOCKED` at every step and never waits. TD-22 is in force for the runtime role: `lock_timeout` 15 s, `statement_timeout` 30 s and `idle_in_transaction_session_timeout` 180 s per connection; a timeout or a persistent deadlock answers 503 with `Retry-After`; `apps.core.db.retry.retry_on_conflict` retries only deadlocks and serialization failures, only at the outermost block; `local_timeouts` lifts a limit for one transaction (the operator's `ledger_verify`, the audit export) (4.4 plan §5.3, §6). The list below is the Phase 1 proposal, kept as written.
- **Explicit transactions only.** `ATOMIC_REQUESTS` stays off; services open `transaction.atomic()` around exactly one business event.
- **Fixed lock order** (ARCHITECTURE §6), so concurrent flows cannot deadlock. Acquire in this order, and only what is needed:
  1. the participant balance row;
  2. event capacity rows, by ascending ID;
  3. inventory rows, by ascending ID;
  4. the target business row.

  Proposed helper: `lock_in_order(queryset)` runs `select_for_update().order_by("pk")`.
- **Queues use `SKIP LOCKED`**, as in the outbox and in hold-expiry sweeps.
- **Singleton jobs** take a transaction-scoped PostgreSQL advisory lock (`pg_try_advisory_xact_lock(hash(job name))`). A second concurrent run exits immediately, which covers the expiry sweep, settlement and roster lock.
- **Timeouts:** `lock_timeout` (e.g. 3 s) and `statement_timeout` on the runtime connection, so a stuck lock degrades into a clear error rather than a hung request (NFR-SYS-2a spike points).
- **Retry:** a bounded `retry_on_conflict` for deadlock (40P01) and serialization (40001) failures, re-running the whole transaction. Never partial retries.
- **Isolation:** PostgreSQL's default READ COMMITTED plus explicit row locks. Any stronger isolation is decided per use case and documented.

### 2.2a Prediction settlement (slice 4.10; `docs/phase-4/4.10-CP0-ADOPTION.md`)

Batch settlement at G1, G3 and G12, one participant per transaction (FR-PRD-15), never one transaction for a market:

1. A declaration (`service.declare`) takes the Admin `FOR SHARE` (G1), for a settle the event `FOR SHARE` (G8), then the market `FOR NO KEY UPDATE` (G12), and only records the resolution on a CLOSED market (immutable once set; a replay is 200).
2. `settlement.apply_participant` runs `engine.lock(participants=[p], actor=SYSTEM)` (G1 and G3, the ledger's one lock per block), then the market `FOR NO KEY UPDATE`, then the participant's ACTIVE stakes `FOR NO KEY UPDATE` ascending, then the holds inside the engine. Nothing holding a market or stake row waits at G1 or G3.
3. A stake takes the market `FOR SHARE` after its participant's G1 and G3, so it conflicts with a close, an edit or a declaration, never with another stake. Opening a market takes the event's gate `FOR SHARE` before the market, the blocker-creator rule of the 4.3 plan section 5.5.
4. Two apply runs on one market take the same participants in the same ascending order: the second waits at G3, then skips what is resolved. `Session.bonus()` (a minting path) is called only from `predictions/settlement.py`, by an AST guard.

### 2.2b Top-ups (slice 4.11a1a; `docs/phase-4/4.11a-TOPUPS-CP0-PLAN.md`, `docs/phase-4/4.6b-4.11a-CP0-ADOPTION.md`)

A top-up is a payable on the 4.5 seam, so its placement is G1, G3, G12, in that order, in every path. `TopupPayable.acquire()` is the only lock-taking call and takes `ledger.lock()` exactly once (the payer at G1 `FOR KEY SHARE`, an Admin applying a missed capture at G1 `FOR SHARE`; the payer's balance at G3 `FOR NO KEY UPDATE`), then the top-up row at G12 `FOR NO KEY UPDATE`; the payments core then locks the payment and the receipt. `on_success` reuses the ledger session `acquire()` kept (`topups/locking.py`), so no second `lock()` is taken in the block. Initiation takes `ledger.lock()` first, then judges the per-participant maximum under G3, so two initiations cannot both pass. The expiry job and the payments core's jobs use `SKIP LOCKED` at every step and never wait. No top-up transaction does network I/O.

**Manual close (slice 4.11b2; FR-TOP-6c).** `festival/sales_gate.py` is one transaction-scoped advisory lock ordering the Admin's `topup_closed` switch against sales. Top-up initiation and `TopupPayable.quote` (also run by `recheck_new_order` when a payment without a gateway order is resumed) take it shared before reading the settings row; a settings update that changes `topup_closed` takes it exclusive, after the settings row `FOR UPDATE`. A shared holder has already taken its G1/G3/G12 locks and never locks the settings row, so no cycle exists. Only this switch is ordered this way: rate, limit and expiry changes keep the unlocked read (4.1 S-4). The gap between Tx1 and `create_order` is by design: no lock is held across network I/O, so a payment admitted before the close may still get its order and is credited if captured.

**Stock guard (slice 4.11b2; FR-TOP-6b).** No lock. Initiation and the terms read judge the committed spendable coins and stock value, read in one statement; payment does not judge them. The guard is therefore approximate: a top-up moves no coins until it is credited, so any number admitted below the margin are all honoured and may take circulation past it (race R10). An exact rule would need a festival-wide lock at initiation and a change of lock order.

### 2.2c Results, finalisation and settlement (slice 4.6f; `docs/phase-4/4.6f-RESULTS-CP0-PLAN.md` RF-10, RF-13)

`apps.results.service` is the only caller of `events.lifecycle.move_locked`, the one writer of an event's state on the edges from LIVE onward; ascending levels, never waiting on a lower level after a higher one:

1. **Finalise and unfinalise:** G1 and G3 through ONE `ledger.lock` (the Admin `FOR SHARE`, the recipients `FOR KEY SHARE` ascending, then their balances; with no recipient `scope.lock_actor`), then G8 the event `FOR NO KEY UPDATE`, G8g its gate `FOR NO KEY UPDATE`, then G12 (the result row, placed `Team` rows `FOR SHARE` ascending for TEAM events, and the placed/member `Registration` rows `FOR SHARE` ascending; the finalisation row `FOR NO KEY UPDATE` to reverse), then the ledger entries, the awards and the audit. The recipients are computed before the locks and again after them; a difference is 409 `RESULTS_CHANGED`, so a participant is never locked after the event.
2. **Submit:** G1 the actor, G8, G8g, G9 the Coordinator's assignment `FOR SHARE`, G12 the current result row, any placed `Team` rows `FOR SHARE` ascending, and the placed registrations. The move runs the FR-CFG-17 providers and then the `transition_hooks` (close open markets; 4.6d's `void_held_at_end`), once, after the blockers; a backward move runs neither.
3. **Settle and unsettle:** G1 the Admin, G8, G8g; settle runs the ADMIN_FINALIZED and SETTLED providers. No hold provider exists for ADMIN_FINALIZED (a staked market is legitimate there).
4. **The ED-11 posting guard (RF-13):** a correction that names an entry (a reversal request or its approval, an adjustment linked to an entry, 4.6d1's `reverse_linked`) resolves the entry's event through the resolver its source type registered (`ledger.sources.register_event_resolver`), takes the event row `FOR SHARE` after G1 and G3 and before G12, and refuses when it is SETTLED. Settle holds the event `FOR NO KEY UPDATE`, so exactly one of the two wins (committed race R-8). The ledger imports nothing from `events`.
5. **Payment initiation** is a creator of the `results.open_orders` blocker: it takes each event's gate `FOR SHARE` (ascending) and refuses once the event is RESULTS_PENDING or later (R-11).

### 2.2d Roster lock, SYSTEM reversals and Admin team interventions (slice 4.6d2)

Every team write acquires `G1` + `G3` -> `G8` -> `G12` with `R-g` re-read guards:

1. **SYSTEM reversals (`ledger.0008_system_reversals`, H-c):** `corrections.reverse_linked(..., authority=Authority.system())` inserts an applied `ReversalRequest` (`requested_by_id=NULL`, `requested_role="SYSTEM"`, `decided_by_id=NULL`, `approval_required=False`) inside the caller's `Actor.system()` ledger session (`ledger_revreq_system_request_key` partial unique index).
2. **`roster_lock` job:** `SKIP LOCKED` at `G1`/`G3` (`ledger_balance` probe waits once only when accounts lack a balance row), `G8` (`FOR NO KEY UPDATE`), and `G12` (order). Runs `reevaluation.run` pre-pass first (`ED-C20`), expires `INVITED` slots (`ROSTER_LOCK`), voids `PENDING_TEAM_CONFIRMATION` rows reversing kept Base Coins as `SYSTEM` (rolling back cleanly on `ReversalPending`, `B-7`), leaves `CONFIRMED` rows untouched, stamps `Team.locked_at` once. Post-lock payment capture (`confirmation._team_line`, `H-b`/`B-2`) voids waiting rows immediately as `ROSTER_LOCK`.
3. **Admin team interventions (`MANAGE_TEAM_ROSTERS` / `CANCEL_REGISTRATIONS`):** lock `G1`/`G3` (Admin `FOR SHARE`, all bound team accounts + leader + order payer `FOR KEY SHARE` ascending), `G8` (`FOR NO KEY UPDATE` on team cancel, `FOR SHARE` on member removal / leader transfer), `G12` (order), restarting up to 3 times if `_team_accounts` grows (`R-g`). Database triggers enforce `locked_at` immutability, advancing `leader_changed_at`, and deferred leader-membership invariants.
4. **Event-cancellation team unit:** `_cancel_team_unit` takes the same `G1`+`G3` (marker Admin `FOR SHARE`, team accounts `FOR KEY SHARE`) -> `G8` -> `G12` order with `SKIP LOCKED` and delegates to `intervention.cancel_team_locked`.

### 2.2e SideQuest flags, review and rewards (slice 4.8c)
Every 4.8c flag, note, decision, force-settle, and reversal-due write respects ascending lock order (`G0` / `G1` + `G3` -> `G8g` -> `G12`) and never locks `ProctorFlag` before `Attempt`:
1. **Approve / first-completion / post-reward reversal-due (`review.decide_attempt`):** Computes whether a reward credit will run inside one `ledger.lock()` transaction (`Actor.system()`, G1 participant `FOR KEY SHARE` + reviewer `FOR SHARE`, G3 balance) when approving from `OPEN` or `FLAGGED` with `reward_entry_id IS NULL`, then acquires G12 (`Attempt` `FOR NO KEY UPDATE`, `SideQuestSettings` `FOR SHARE`, open `ProctorFlag` rows `FOR NO KEY UPDATE` ascending). `FirstCompletion` uses append-only `INSERT ... ON CONFLICT DO NOTHING` (`reward_posted` written at insert time) inside that atomic transaction so concurrent approvals on the same quest cannot mint duplicate `quest_first` bonuses (`R-c2`, `R-c3`). Optimistic locking via `Attempt.version` returns `409 VERSION_CONFLICT` on stale reviews (`R-c1`).
2. **Proctor flag vs decision (`flags.raise_flag`, `flags.force_settle`):** Always locks `Attempt` (`FOR NO KEY UPDATE` when non-trivial or `FOR SHARE` read check) before `ProctorFlag` (`FOR NO KEY UPDATE` ascending) at G12 (`R-c8`, `R-c9`). Concurrent pre-approval flags either arrive before `decide_attempt` acquires G12 (so the reviewer resolves them or rejects) or arrive after `decide_attempt` commits `reward_entry_id != NULL` and automatically create a `POST_REWARD_FLAG`.
3. **Finalisation blocker (`sidequest.unresolved_flags`):** `blockers.unresolved_flags` reads under the event-finalisation / settle gate lock (`G8g`), refusing to clear while any `ProctorFlag` (`FLAGGED` or `POST_REWARD_FLAG`) or unwaived/unreversed `ReversalDue` exists for the SideQuest event or any of its quests.
4. **Evidence upload & cleanup:** Evidence multipart files (`jpg`/`png`/`pdf`, `<= 5 MiB` each, max 5) are staged through `files.service.save_validated` and finalized only after `ProctorFlag` rows commit; failed writes remove unreferenced blobs, and no file bytes touch PostgreSQL.

### 2.2f Personal-data purge (slice 4.15b; `docs/phase-4/4.15b-PLAN-REFRESH.md`)
- **State routes:** the acting Admin `FOR SHARE`, then the `PurgeRun` row `FOR UPDATE` (G0).
- **Batch:** one transaction per batch: run row (G0) -> gates -> at most 50 accounts (G1, `FOR UPDATE SKIP LOCKED`, never waits) -> derived rows (G2) -> audit and cursor -> `SET CONSTRAINTS ALL IMMEDIATE` -> file bytes deleted -> commit. A halt waits for the batch in progress; no later batch commits.
- **Why bytes go last:** a file deletion cannot be rolled back. A crash before commit leaves the rows untouched; the retry reports the files absent.

### 2.3 Dependencies and test design
- **OD-05 (hold accounting) must be decided first.** The balance row's meaning depends on it.
- **Tests:** two real connections or threads race for the last place, last stock unit and same balance (AT-REG-03f, AT-RDM-09, AT-PAY-10); an advisory-locked job refuses a second concurrent run; deadlock retry converges; `lock_timeout` surfaces as a clean error.
- **If TB-66 is not approved:** each module implements its own locking against the same SRS requirements. The lock-order rule still applies, because it is the only way to avoid deadlocks between modules.
