# Phase 4 security review, 18 December 2026

**Scope and method.** A read-only review by an engineering agent of the work integrated in the last wave (commit `3c53d95`): account recovery, free accommodation with the warden export and emergency sheet, dashboard drill-downs, payment capture notice and roster-lock confirmation, staff account decisions, purge extensions and export, challenge close-out and the reversal waiver, and the top-up stock guard. It reads code only. It is not a penetration test, and no dependency audit was run. Earlier slices were reviewed in their own slice records.

**Result: no critical or high findings.** Two medium and five low. The fixes are tested but were not independently re-reviewed.

| # | Severity | Finding | Outcome |
|---|---|---|---|
| M-1 | Medium | A participant could add other people to an accommodation booking, with their emergency and medical details, without those people being told | **Partly fixed** (`d8f4bbf`): every named person is emailed. Accepting or removing oneself is not built: owner decision |
| M-2 | Medium | The offline emergency sheet included stays that had ended | Fixed (`d8f4bbf`): departure today or later only |
| L-1 | Low | Downloading the emergency sheet did not notify the other Admins | Fixed (`d8f4bbf`) |
| L-2 | Low | The warden export had no rate limit | Fixed (`7db77c1`): 5 per Admin per hour, fails closed |
| L-3 | Low | "Travelling from" is treated as sensitive in accommodation but is included in the pre-purge export | **Accepted by the owner** (ED-C47): it stays |
| L-4 | Low | The account recovery audit did not show which address the account moved to | Fixed (`5315001`): keyed HMAC of old and new addresses. The hashes stay after a purge |
| L-5 | Low | The unresolved-flags listing included the proctor's `observation` value | Fixed (`3e6de27`): column removed (it is a fixed list, not free text) |

**Informational, not changed:** spreadsheet cells with leading spaces are not quote-prefixed (not exploitable: no formula is ever written); an Event Coordinator with an unscoped `VERIFY_CHALLENGES` grant sees every assignment (stated as intended in code); `disclosed_to` free text is held in the append-only audit record.

**Not inspected:** challenge fee return and reward condition logic, evidence upload checks, pool management views; the reconciliation close-out engine and its exports; accommodation settings, confirm and reject, and completion; admin portal pages beyond the URL-search and download checks.

**Also found during testing:** two simultaneous purge-run creations gave the second Admin the wrong refusal reason (no second run was possible). Fixed in `487bdcc` with a test that fails without the fix.

**Before go-live:** a penetration test and a dependency audit are recommended; production settings (TLS at the proxy, HSTS, trusted proxy count) are checked only when an environment exists (NFR-SEC-5 is held at Partial for that reason).
