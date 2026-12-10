# Phase 3 completion record: Admin Portal foundation

**Status (2026-12-09, evening):** complete by the engineering team under the delegated authority (SD-99), and **accepted by the owner (SD-105, about 19:50 IST)**. The real screen-reader pass remains an open manual check before go-live.

**Branch:** `phase-3/admin-portal`, cut from the Phase 2 tip `be018a1` (SD-100 (2), TD-06).

## 1. Scope delivered

| Checkpoint | Content | Where |
|---|---|---|
| P3-A to P3-E | Scaffold; API client with CSRF; auth state and routing from `/me`; credential flows (setup, reset, change, forced reset); role-aware shell; staff accounts; external approvals with ID-document preview; permission grants; audit log and CSV export; platform settings; My activity; QR scanner component with manual entry; dialog and paging fixes AUD-05, AUD-06, AUD-22 | Committed `6a9174f` (committee-accepted under ruling C-22) |
| **P3-F** | Self-actions hidden on the actor's own row using the server's `is_self` (owner decisions SD-97, SD-104; the server also refuses them); reason guidance under all seven reason fields (owner decision SD-93); the in-authority staff lookup for PROCTOR grantors, including SideQuest Managers (N-8, TD-25), with one shared grant-eligibility rule (TD-29); layout fix at 1,024 px (TD-30); accessible focus and live-region handling on the Permissions page; `serve` mode and demo-account seeding for browser checks (TD-31) | This milestone |

The Phase 3 plan (`docs/phase-3/PHASE-3-IMPLEMENTATION-PLAN.md`) was approved by the team under SD-99 (TD-28); its header still reads "Draft" for history.

## 2. Exit criterion (roadmap)

> "A staff member can sign in, complete setup and see only their role's modules, on desktop and phone."

**Met, verified in a real browser** (Chrome, driven through the Chrome DevTools protocol, against the isolated live stack: backend and Celery worker on the current code, the Vite dev server proxying `/api`):
- An Admin created a Volunteer through the portal. The setup link arrived in the development console mailbox. The new user opened it in a fresh browser context: the token was removed from the address bar on load (A-1). They set a password, signed in, and saw only **Home** and **My activity**.
- Each of the seven roles signed in. Each saw only its own modules:

| Role | Navigation shown |
|---|---|
| Admin | Home, My activity, Staff accounts, External approvals, Permissions, Audit log, Settings |
| Event Coordinator | Home, My activity, Staff accounts (Volunteers, OD-11), Permissions |
| SideQuest Manager | Home, My activity, Permissions |
| Coin Manager | Home, My activity (its modules come with Phase 4) |
| Vendor | Home, My activity (its modules come with Phase 4) |
| Volunteer | Home, My activity. With a temporary password: only "Change your password", and the API refuses every other call with `PASSWORD_CHANGE_REQUIRED` |
| Participant | "No staff access" (the portal is staff-only) |

- **Phone width (360 × 740, touch):**
  - the navigation is behind a "Menu" button that opens the drawer;
  - tables become cards;
  - there is no horizontal scrolling;
  - no tap target is under 44 px.
- **Desktop (1,024 px):**
  - the sidebar is shown and tables have headers;
  - **a horizontal-overflow defect was found and fixed** (TD-30). No page overflows now.

## 3. Outstanding checks from the Phase 2 review, closed in the browser

| Item | Check | Result |
|---|---|---|
| AUD-05 / AUD-22 | With the one-time temporary password shown, press Escape twice. Chromium force-closes a dialog on the second Escape | **Pass**: the dialog stays open and the password stays shown |
| AUD-06 | Keyboard paging in the audit log (3 pages) | **Pass**: focus stays on Next mid-range, moves to the "Page N of M" status at the last and the first page, and `aria-busy` clears after loading |
| SD-97 / SD-104 | Own row in Staff accounts | **Pass**: no Suspend or Change role; the credential dialog offers a setup link only |
| N-8 | SideQuest Manager searches "demo" | **Pass**: only in-authority, eligible accounts are shown; the grants view opens with Proctor |
| P3-F review fixes | Permissions page | **Pass**: one announcement ("1 account found"); focus moves to the account heading on pick and back to the search box on Close |

**Not performed:** a check with a real screen reader (NVDA, JAWS or VoiceOver). The accessibility tree was inspected instead: labels, live regions, `aria-describedby` hints, dialog names and focus. A screen-reader pass is recommended before go-live; it is recorded as an open manual check, not claimed.

## 4. Test evidence (executed 2026-12-09)

| Suite | Result |
|---|---|
| Portal: `tsc -b` | Clean |
| Portal: Vitest | **494 passed**, 26 files |
| Portal: `vite build` and bundle check | 306 kB JS (96 kB gzip); no development-only route in the bundle |
| Backend main suite (isolated services) | **1,940 passed**, 0 failed, 0 skipped |
| Backend race suite | **67 passed** |
| Static checks | Ruff (207 files), Django checks, the deployment check (only `security.W021`, OD-04) and `srs_trace check` all clean |
| Independent review | Agent H reviewed P3-F (lookup authorisation, privacy, wildcard safety, self-actions, scripts). All findings were fixed; verdict ACCEPT after fixes |

The requirement matrix is generated from backend tests only; portal tests are not counted there.

## 5. Known limitations (not Phase 3 blockers)

- **Screen reader:** see §3.
- **QR camera:** the scanner is a component only. It is wired into check-in and redemption in Phase 4 (4.6e, 4.12), and a real-device camera check belongs there.
- **Home page:** a role landing only. The SRS dashboard (§14.1) is slice 4.14a.
- **Grant scope:** shown as "—" until the scope column arrives in slice 4.3.
- **Production serving** of the portal (CSP, `Permissions-Policy`, same-origin hosting) is OD-04, Phase 5/7.

## 6. Decisions

- **Your decisions:** SD-93 (guidance only), SD-97, SD-104, SD-100.
- **Team decisions:** TD-25 (N-8), TD-28 to TD-31 (`docs/OPEN_DECISIONS.md` §F).
