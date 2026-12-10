# Parked wave-1 plan reviews (2026-12-10, about 17:45 to 18:00 IST)

**Why parked:** the owner made the Dean demonstration (deadline 23:45 IST, 10 December) the top priority and said not to spend time on unrelated Phase 4 slices tonight. Four wave-1 CP-0 plans finished and two combined plan reviews came back before the switch. Nothing below is approved or applied. Resume from here after the demo, together with the plans and `docs/phase-4/PHASE-4-EXECUTION-BOARD.md`.

| Plan | File | Review |
|---|---|---|
| 4.5 Payments core | `docs/phase-4/4.5-PAYMENTS-CP0-PLAN.md` | APPROVE AFTER CHANGES (below) |
| 4.6a Checkout and capacity (split 4.6a1 / 4.6a2) | `docs/phase-4/4.6a-CHECKOUT-CP0-PLAN.md` | **Not yet reviewed** |
| 4.10 Predictions | `docs/phase-4/4.10-PREDICTIONS-CP0-PLAN.md` | APPROVE AFTER CHANGES (below) |
| 4.12 Redemption, inventory, vendors (split 4.12a / 4.12b) | `docs/phase-4/4.12-REDEMPTION-CP0-PLAN.md` | **Not yet reviewed**; proposes a new dependency `segno` (QR as SVG), which needs a decision |

## 4.5 review: APPROVE AFTER CHANGES

**High**
- **H-1. The 4.5 and 4.6a seams do not match.** Examples: `open_payment` inserts the payment in 4.6a but only reads in 4.5; `target_id` is a ref in one and a pk in the other; `acquire(purpose)` versus `lock(outcome)`; `close_open` versus `close_for_target`; different exception and return types; `payments.api.register` versus `payments.payables.register`; `Applied`, `PaymentView` and `target_locked()` are never specified. Setting `RegistrationOrder.payment_id` under a non-partial UNIQUE is a key update on an order held `FOR NO KEY UPDATE` (the 4.4b M-1 lock upgrade). SRS §16.2's single `payment_id` versus several payments per order over time is not addressed. **Fix:** one seam table adopted word for word in both plans (team decision, SD-99): link table only, or a partial unique index; a contract suite asserts the seam.
- **H-2. Late captures end two different ways.** There is no deadline check in Tx-P, so the outcome depends on whether the expiry job has run. SUCCESS/NOT_APPLIED has no reconciliation class. A second payment can be initiated while a SUCCESS exists, which gives 23505 and then a 500. **Fix:** expire first when `statement_timestamp() >= expires_at`, then LATE_CAPTURE; refuse initiation under the target lock when a SUCCESS exists; classify DUPLICATE_CAPTURE before the UPDATE; add `SUCCESS_NOT_APPLIED`; make SUCCESS a terminal poll state.
- **H-3. Gateway `create_order` is assumed idempotent on receipt; verify this.** Concurrent resumes can create two gateway orders, and the payer may pay the unrecorded one. **Fix:** an order-request lease under the target lock; responses built from the stored row; an `ORDER_MISMATCH` outcome (listed, never applied); a per-account initiation limit that fails closed; the adapter may emulate idempotency.

**Medium**
- **M-1. `event_key` must come from the signed bytes only, never an unsigned header.** No audit row on conflict.
- **M-2. Forged-webhook audit flood.** Key the limit by `/64` (`public_content.address_key`) and add a global cap; beyond it, log rather than audit. Store unavailable: 503 with no audit row.
- **M-3. UNMATCHED and IGNORED receipts keep raw bodies holding personal data.** Store only the hash and ids for these.
- **M-4. Avoid depending on gateway retries.** Use a short local `lock_timeout` on Tx-P and add a `reprocess_received` SKIP LOCKED job.
- **M-5. The interims are not fail-closed.** The OQ-P1 interim must not build `apply_missed`. FR-PAY-5 and FR-PAY-8 stay Partial until the questions are answered.
- **M-6. Refunds and disputes.** Normalise them as REFUNDED and DISPUTED receipt kinds, listed in reconciliation, with no state change.

**Low and nits**
- **L-1.** Name the unnamed waits: the audit insert takes KEY SHARE on the payer, and the unique-index waits are unnamed.
- **L-2.** Read the body bounded from the stream.
- **L-3.** Rename the fake's terminal event `order.failed`, since an attempt-level `payment.failed` is not terminal. Sign `t.encode() + b"." + body`.
- **L-4.** A new initiation may cancel a stale INITIATED payment that has no gateway order.
- **L-5. Migration numbering ledger.** 4.6a also says `festival.0006`, and 4.12 adds four settings. Pick one range-check convention. Drop the needless `idempotency.0001` dependency. Hold must be at least the payment timeout.
- **L-6.** Name the live secret's environment variable now, and require auto-capture.
- **L-7.** Use one ascending G1 pass inside `ledger.lock()`; the 4.6a order can otherwise invert G1.
- **L-8.** AT-PAY-03 is re-run on the live adapter before go-live.
- **Nits.** `applied_reason` outside SUCCESS; the reply when Tx2 finds an EXPIRED payment; the 64 KiB cap for reconciliation fetches; DRF OPTIONS on the webhook; where `idem_account_scope_key` is mapped.

**Owner questions**
- **OD-01:** keep, and reword. Is the merchant account dedicated to Techfiesta? Test keys mean real network calls from development.
- **OQ-P1:** keep, and reword. May an Admin apply a verified capture to an EXPIRED payment? A-11 is BINDING. Interim: (c).
- **OQ-P2:** keep, and reword per flow. Refunding outside the system conflicts with FR-REG-34 and FR-ACM-18, while A-70 allows duplicate-charge reversal. Separate "captured in time, delivered late" from "captured late". Include SUCCESS-not-applied.
- **OQ-P3:** keep, and add the stale-INITIATED cancellation.
- **Add:** retention of raw payment payloads (SD-94 / 4.15b batch).

**Not checked by the reviewer:** gateway behaviour. The header-borne event id, receipt idempotency and the retry and disable policy are from memory; check current documentation before the live adapter.

## 4.10 review: APPROVE AFTER CHANGES

**Confirmed:**
- The FR-CFG-17 / FR-PRD-6 deadlock (F-2), and the 4.3 plan's wrong ADMIN_FINALIZED blocker.
- PR-14 (a linked `PREDICTION_BONUS`) is needed.
- The ledger invariants survive.
- There is no `ledger.0005` clash.
- The lock order is consistent.

**High**
- **H-1. Splitting stakes mints coins.** Rounding up per stake rewards many small stakes; for example, 200 one-coin stakes at rate 0.01 earn 200 coins instead of 2. **Fix:** a per-participant per-market stake cap (team), and an OD-07 sub-question on whether rounding is per stake or on the participant's total.
- **H-2. Blocking RESULTS_PENDING on an open market conflicts with FR-REG-39 / SD-103 O-3.** The Coordinator submits results; only an Admin can close a market. **Fix:** a `predictions.close_open_markets(event)` hook that 4.6f calls inside the transition (FR-PRD-5's literal reading); drop the FR-CFG-17 citation. If the team keeps blocking instead, it becomes an owner question.

**Medium**
- **M-1. Settle only in ADMIN_FINALIZED, never in SETTLED** (SRS L1092). Register an `unresolved_markets` provider for SETTLED.
- **M-2. Stake body carries `basis_version`,** with a 409 on mismatch (or freeze rates at OPEN).
- **M-3. The idempotency digest must cover the market ref.**
- **M-4. `Session.bonus()` is a minting path.** Confine it with an AST guard to `predictions/settlement.py`; SYSTEM actor only; a `predictions_verify` converse check (every BONUS belongs to exactly one WON stake; every prediction hold has a stake).
- **M-5. Two accepted tests break.**
  - `tests/ledger/test_entry_fields.py:107-111` compares the frozen 0001 text and needs a deliberate change.
  - `_restore_leaf` in `test_ledger_migration.py:29-34` and `correction_helpers.py:174-178` must use `leaf_nodes()` once predictions depends on ledger. Tell 4.12.
- **M-6. One transaction per participant** (FR-PRD-15), not 100-participant batches.
- **M-7. Traceability.**
  - Hold FR-PRD-21 and FR-PRD-2 (the same unfilled eligibility hook).
  - Label FR-PRD-16 and FR-PRD-20 as readings.
  - FR-LDG-19: hold it, or record that FR-RDM-14 carries "stock to inventory".

**Low and nits**
- **L-1.** Planted tests that drop a trigger or FK need an explicit §15 exception.
- **L-2.** Use a plain read before `FOR SHARE` on refused stakes.
- **L-3.** Name who registers the FR-PRD-14 `is_registered` hook.
- **L-4.** Fallback split fixes: move `ledger.0005` and `bonus()` to 4.10b.
- **L-5.** `ledger.0005`: `NOT VALID` then `VALIDATE`; declare the constraint in Meta.
- **L-6.** 4.6f finalisation reversal mid-application.
- **L-7.** 4.12 moves the same pins.
- **Nits.** DRAFT market removal; `mine.outcome` singular; `result` ignores reversals; state CSRF on the stake POST; `ACCOUNT_NOT_ACTIVE` order.

**Owner questions**
- **OD-07:** keep, and add the rounding sub-question; recommend rounding the total.
- **OQ-P1:** reword; recommend (b): unresolved markets block SETTLED, and settle only in ADMIN_FINALIZED.
- **B-18:** a one-line confirmation.
- **Add an FYI:** no market-level un-settlement.
- **Add to the OD-24 errata list:** AT-PRD-12's precondition.
- **Team, not owner:** the stake cap and auto-close.

## Owner questions collected so far (for the single batch after the demo)

- **4.5:** OD-01 (gateway), OQ-P1, OQ-P2, OQ-P3, as reworded above.
- **4.6a:**
  - OD-18 expiry half: registrations become VOID with `ORDER_EXPIRED`; confirm B-35, B-36, B-37 and B-13.
  - OQ-1: no registration opening while a prerequisite is unannounced (the 4.2b K-3 question).
  - OQ-2: a prerequisite chosen in the same checkout does not count.
- **4.10:**
  - OD-07 with the rounding sub-question;
  - OQ-P1 reworded;
  - B-18 confirmation.
- **4.12:**
  - OQ-1: stalls may not write off their own stock (Coin Manager or Admin only, with a reason);
  - OQ-2: operating hours are display only.
- **Still open from the board:** OD-13, OD-27, O-6, O-7, O-8, OD-09, OD-10, OD-16, OD-17, OD-20, OD-26, OD-06, OD-08, OD-15, OD-19 and O-9.
