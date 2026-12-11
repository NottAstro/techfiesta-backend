# Owner decisions needed: batch of 11 December 2026

> **Answered 11 December, 11:50 IST (SD-120): sections A to C accepted as recommended, `segno` approved; priority after 4.12a is payments (4.5) and checkout (4.6a), then predictions (4.10). Section D stays open.**

**What this is.** Every decision that only the owner can make (business rules, policy, scope, and one dependency approval) and that blocks or limits Phase 4 work, in one place, each with the team's recommendation. Technical choices are the team's under SD-99 and are not listed here. Answer with the item number and an option (for example "B1 a, B2 recommended, C1 b"); "as recommended" for a group is fine.

**Already settled (no action needed).** These appeared as blockers in older notes.
- OD-33, OD-34 (with B-21), OD-35 and OD-38 P-2/P-3: ratified in SD-101 (CP-Z, 9 December).
- OD-36, OD-39 and OD-40: closed by committee rulings C-10, C-14/C-16 and C-12, accepted with the CP-Z sign-off.
- OD-14: decided on 10 December (SD-119): your six campuses plus "Other".
- Phase 2 is signed off (SD-101) and Phase 3 accepted (SD-105).

## A. Needed to finish work that is ready now

| # | Decision | Blocks | Options | Recommendation |
|---|---|---|---|---|
| A1 | **Approve the `segno` library** (pure Python, BSD licence, no dependencies of its own; pinned in `uv.lock`) to draw the stall QR code as an image. Installing it downloads it once from PyPI, which today's directive did not allow. | 4.12a: the QR image a stall displays (FR-RDM-8/9 display half). Everything else in 4.12a is built without it | (a) approve; (b) draw the QR in the Admin Portal with a JavaScript library instead (also a new dependency); (c) no QR image for now | **(a)**. A five-minute follow-up once approved |
| A2 | **4.12 OQ-1:** may a stall record a write-off or stock correction itself? | Nothing (the interim build refuses) | (a) no: only a confirmed handover decrements a stall's stock; write-offs go through the Coin Manager or Admin with a reason; (b) yes, with a reason | **(a)**, as built |
| A3 | **4.12 OQ-2:** do a stall's operating hours refuse redemptions outside them? | Nothing (the interim shows them only) | (a) display only; (b) enforced (needs a new error code the SRS does not list) | **(a)**, as built |

## B. Payments (4.5) and checkout (4.6a): the registration critical path

| # | Decision | Options | Recommendation |
|---|---|---|---|
| B1 | **OD-01 payment gateway**, and is the merchant account dedicated to Techfiesta? (Test keys mean real network calls from development.) | (a) keep the provider-neutral core, choose a gateway now for test keys, build its live adapter in a follow-up slice; (b) defer the choice to Phase 7 | **(a), with Razorpay** (FR-PAY-4 names it first). Until then 4.5 uses only the fake adapter |
| B2 | **4.5 OQ-P1.** A payment whose webhook was missed: may it be confirmed from an authenticated server-side fetch (FR-ANL-17), although FR-PAY-5 says only a verified callback confirms? | (a) yes, only when an Admin applies it, audited, never automatic; (b) automatic; (c) never: the gateway must re-send | **(a)**. Until answered nothing applies a missed capture (FR-PAY-5 and FR-PAY-8 stay Partial) |
| B3 | **4.5 OQ-P2.** A verified capture arriving after the payment ended EXPIRED, CANCELLED or FAILED | (a) the payment stays terminal; the receipt is recorded as a late capture and listed for Admin follow-up (any refund outside the system); (b) the payment moves to SUCCESS | **(a)**. The review asks you to answer separately for "captured in time, delivered late" and "captured late", and for a success that could not be applied |
| B4 | **4.5 OQ-P3.** A payment record whose gateway order was never created, or whose target closed first | (a) allow INITIATED → EXPIRED and INITIATED → CANCELLED (an SRS errata item); (b) literal: such rows stay INITIATED forever | **(a)**, including cancelling a stale INITIATED payment with no gateway order when a new payment starts |
| B5 | **Retention of raw payment payloads** (part of the SD-94 purge rules; raised by the 4.5 review) | How long to keep matched gateway payloads | Team proposal: keep them until the festival's financial reconciliation closes, then purge with the rest (unmatched and ignored receipts keep only a hash and ids, a team fix) |
| B6 | **OD-18.** Retry after a FAILED payment; the state of registrations when an order expires or fails | (a) no retry on the same order: the participant resubmits and capacity is re-checked; expired or failed registrations become VOID with `ORDER_EXPIRED` or `ORDER_FAILED`; (b) retry on the same order | **(a)** (the register's recommendation) |

The 4.6a review (running now) adds its items to this section.

## C. Predictions (4.10)

| # | Decision | Options | Recommendation |
|---|---|---|---|
| C1 | **OD-07 payout formula.** What the per-outcome "bonus multiplier or payout basis" (FR-PRD-2) means | (a) a total-payout multiplier m above 1: a winner receives ⌈stake × m⌉; (b) a bonus rate r (0.01 to 100): the stake comes back in full plus a bonus of ⌈stake × r⌉; (c) a shared pool of the losers' stakes; (d) a flat bonus per winning stake | **(b)**. (a) and (b) pay identical coins when m = 1 + r; (c) contradicts FR-PRD-4 and (d) rewards many minimum stakes |
| C2 | **Rounding (added by the 4.10 review).** Rounding up per stake lets many small stakes mint coins (200 one-coin stakes at r = 0.01 earn 200 coins instead of 2) | (a) round each stake; (b) round the participant's total per market | **(b)**, plus a per-participant, per-market stake cap (a team decision) |
| C3 | **4.10 OQ-P1.** Prediction holds and event finalisation | (a) prediction holds are not FR-CFG-17's "unsettled holds"; an open market is closed when the event moves on; unsettled markets stay in the reports until voided; (b) unsettled markets also block the event's SETTLED state | The review recommends: unresolved markets block SETTLED, and markets settle only in ADMIN_FINALIZED. Will be reworded in the revised 4.10 plan |
| C4 | **B-18.** The FR-PRD-14 default: may a participant stake on an event they take part in? | (a) prohibited by default; (b) allowed | **(a)** (one-line confirmation) |

## D. Later slices (not blocking today's work)

| # | Decision | Blocks | Team recommendation |
|---|---|---|---|
| D1 | OD-13 team registration rows, and slots held for team keys with no account | 4.6a/4.6c | See `OPEN_DECISIONS.md` OD-13 detail |
| D2 | OD-27 Event Coordinator roster powers | 4.6c | See OD-27 detail |
| D3 | O-6 roster intervention; O-7 event cancellation | 4.6d | Plan stage |
| D4 | O-8 what triggers SETTLED | 4.6f | Plan stage |
| D5 | OD-09 acceptance-fee forfeit cases; OD-10 challenge deadlines | 4.9 | OD-10: store offsets, compute deadlines at assignment |
| D6 | OD-16, OD-17, OD-20, OD-26 SideQuest rules | 4.8a–e | OD-17: both identifiers must agree, otherwise review |
| D7 | OD-06 coin groups for scoped expiry; OD-08 expiry sweep versus held coins | 4.11b | See detail |
| D8 | OD-15 gender values; OD-19 accommodation review and hold expiry | 4.13 | OD-15: the hostel office's list |
| D9 | O-9 the SD-94 purge open items (backup expiry; audit-row personal data) | 4.15b | Plan stage |
| D10 | OD-37 pending accounts' allowlist (verify and resend OTP while signed in) | Phase 2 polish | Per-state allowlist, as the security auditor proposed |
| D11 | OD-02 email provider; OD-03 production storage; OD-04 production domain layout | Phase 7 go-live | As in `OPEN_DECISIONS.md` |
| D12 | OD-24 SRS v1.5 errata (collected stale and defective text) | Documentation | Issue once Phase 4 closes |
