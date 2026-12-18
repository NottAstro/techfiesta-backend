# Demonstration guide (synthetic data only)

Everything here runs on a disposable local stack. Nothing touches a development or production database, and no real participant data exists in it. The demo seeds refuse to run against any database except the disposable one on `127.0.0.1:55433`.

## Start

See [`RUNNING.md`](RUNNING.md#2-one-command-demo-stack-recommended). After `serve` prints its ready line, read the generated password:

```bash
cat .test-runs/<run>/demo-credentials.txt
```

The password is generated per run, is test-only and is never committed. Do not reuse it anywhere.

## Accounts (one per role)

| Role | Sign-in ID | Use it on |
|---|---|---|
| Admin | `demo-admin@example.test` | Admin Portal |
| Coin Manager | `demo-coin-manager@example.test` | Admin Portal (coins only) |
| SideQuest Manager | `demo-sidequest-manager@example.test` | Admin Portal |
| Event Coordinator | `demo-event-coordinator@example.test` | Admin Portal |
| Volunteer | `demo-volunteer@example.test` | Admin Portal |
| Vendor | `demo-vendor@example.test` | Admin Portal |
| Participant | `demo-participant@example.test` | Public site (the portal refuses participants) |

## Suggested five-minute tour

1. Public site, `http://localhost:5174`: Events lists the 15 confirmed events from the backend; open one, then reload the page (deep links work).
2. Sign in as the participant: Profile shows the Unique User ID and 700 coins; Register says registration is not open yet (honest, nothing is simulated); Hostel says requests are not open yet.
3. Sign up a new NMIMS participant (`name@nmims.in`), read the email code from `docker compose logs worker` or the run's `worker.log`, verify, sign in. The new account appears at once in the portal's Accounts.
4. Admin Portal, `http://127.0.0.1:5173`: sign in as Admin. Home shows live counts. Visit Events, Accounts, Approvals, Coins, Accommodation (including Cash records), Reports, Audit log, Data retention, Permissions, Settings, Reconciliation and Close-out.
5. Coin Manager requests a correction; the Admin approves it under Coin requests; the participant's balance changes and the audit log shows who did what.
6. Sign in as a Vendor or Volunteer to see the scoped, minimal views. Stall screens say "No access" for an Admin by design.

## What the demo deliberately does not do

No payments (no provider), no team checkout, accommodation intake closed, no real emails (printed to the worker log), no production purge. The cash-record screens hold synthetic records only.
