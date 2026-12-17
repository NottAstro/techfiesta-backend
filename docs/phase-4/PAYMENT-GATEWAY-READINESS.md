# Payment gateway readiness

Status on 17 December 2026: **no payment provider is selected** (OD-01; owner questionnaire numbers 27 and 36 are
open). Only the fake adapter exists. No live call is made and no live payment can be taken. This note lists what a
provider must supply when the owner chooses one. It selects nothing.

## 1. What exists and is provider-neutral

| Area | Where | Behaviour |
|---|---|---|
| Adapter interface | `backend/apps/payments/adapters/base.py` | The whole surface a provider implements |
| Adapter choice | `adapters/registry.py`, `TF_PAYMENT_PROVIDER` | Fails closed: no adapter means initiation answers 503, every webhook is rejected, reconciliation raises and writes nothing; `fake` is refused outside DEBUG and tests |
| Amount and order binding | `processing.py` | A capture applies only if its order id, `PY-` receipt, amount (paise) and currency match the payment; one gateway payment id serves one payment |
| Webhook | `webhook.py` | Size cap, then signature verification before any parsing; rejections rate limited and audited without the body |
| Idempotency | `initiation.py`, receipt key `(provider, event_key)` | One order per receipt; repeated deliveries have one effect |
| Deadline (owner decision 16) | `notices.py`, `processing.py` | A verified capture notice received on or before the deadline is on time even if processed later |
| Missed notices | `reconcile.apply_missed` | Admin only, with a reason; only through the gateway that took the order; judged on the gateway's capture time |
| Contract tests | `backend/tests/payments/adapter_contract.py` | A new adapter subclasses it and must pass |

## 2. What the chosen provider must supply

### 2.1 API behaviour (to be confirmed from the provider's own documentation)

1. **Create order** with our `PY-` ref as receipt, an amount in paise, `INR` and an expiry. It must be idempotent on
   the receipt, or the adapter must emulate that (look up before create).
2. **Order expiry.** Whether the gateway refuses a capture after the expiry we send. If it cannot, late captures will
   occur and need the Admin follow-up process.
3. **Client checkout values** that are publishable only.
4. **Signed webhooks**: the signing scheme over the raw bytes, support for two secrets during rotation, and whether a
   timestamp is signed. The neutral contract expects a replay window of 300 s back and 60 s ahead; a provider
   without a signed timestamp, or one whose retries reuse the original timestamp, needs a documented decision.
5. **Stable event id inside the signed bytes.** An id only in an unsigned header cannot be used as it stands.
6. **Events** that map to: captured, attempt failed, order failed, cancelled, refunded, disputed. A capture must
   carry the order id, payment id, amount and currency, or it is ignored.
7. **Webhook retry policy.** We answer 503 while a payable is busy; the provider must retry (ours also reprocesses).
8. **Fetch by order** and **list captures in a time window** (with paging) for reconciliation, each with a capture
   time and a record of at most 64 KiB to store as evidence.
9. **Sandbox** with test keys, to re-run the contract suite and AT-PAY-03 before go-live.

### 2.2 Business and operational inputs (owner and institution)

Merchant account and KYC in the institution's name; settlement account; fees and who bears them; where refunds made
outside the system are recorded (ED-C2, ED-C10); data residency and retention terms; a named holder of the secrets;
the public HTTPS webhook URL.

## 3. Work that waits for the choice

* The adapter itself and its contract-test subclass.
* Settings for its keys and secrets (no values in the repository).
* The client checkout widget and its Content-Security-Policy entries.
* Question 36 (C-9): whether to drop the stored raw webhook payload.
* A vocabulary check: `provider` must match `^[a-z]{2,16}$`; gateway ids must match the receipt format checks in
  `payments` migration 0001.

## 4. Known limits, independent of the provider

* A notice received in time can still not be applied: the registration hold ended before it was processed **and**
  another participant has taken the place. The payment is `SUCCESS`, `NOT_APPLIED`
  (`RESERVATION_LAPSED_EVENT_FULL`) and appears in reconciliation for Admin follow-up. Nothing is oversold.
* While an in-time notice stays unprocessed (a persistent processing error), its payment and target are not
  expired and the place stays unreleased for that target's expiry job. Reconciliation lists it as
  `UNPROCESSED_RECEIPT` and `STUCK_PENDING`.
* "In time" is judged on when this server stored the notice. A delivery refused before storage (database timeout)
  counts from the gateway's next attempt.
* Payments made through one provider cannot be confirmed by another: a change of provider needs all open payments
  to end first.
