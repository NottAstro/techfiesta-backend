# API and access control summary

Authoritative sources: SRS v1.4 section 15 (`docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md`) and [`docs/api/CONVENTIONS.md`](../api/CONVENTIONS.md) (session, CSRF, envelopes, status map, pagination). This page is a map, not a replacement.

## 1. Conventions in five lines

1. All routes are under `/api/`. Responses are JSON: `{"ok": true, ...}` or `{"ok": false, "message", "code", "errors"}`. Branch on `code`, never on `message`.
2. Call `GET /api/auth/me` first: it sets the `csrftoken` cookie even when it answers 401.
3. Send cookies (`credentials: "include"`) and `X-CSRFToken` on every POST, PATCH, PUT and DELETE, anonymous ones included. Login rotates the token: read it fresh.
4. Lists are `{"ok": true, "count", "next", "previous", "results"}`; `page`, `page_size` (default 50, max 200).
5. Request fields use the public site's names (`phone`, `program`, `sap`, `campusOther`). `/api/auth/*` errors also carry `error` and `field`.

## 2. Public and participant endpoints (what Team A calls)

| Area | Endpoints | Public-site status |
|---|---|---|
| Health | `GET /api/health` | n/a |
| Session | `GET /api/auth/me`, `POST /api/auth/login`, `POST /api/auth/logout` | wired |
| Sign-up | `POST /api/auth/signup/nmims` (email must be `@nmims.in`), `POST /api/auth/signup/external` (multipart with ID document), `POST /api/auth/otp/verify`, `POST /api/auth/otp/resend` | wired |
| Password | `POST /api/auth/password/reset/{request,verify,complete}`, `POST /api/auth/password/change` | wired |
| Profile | `PATCH /api/auth/profile` | wired |
| Catalogue | `GET /api/fest`, `/api/events`, `/api/events/<slug>`, `/api/schedule`, `/api/faq`, `/api/sponsors`, `/api/speakers`, `/api/announcements` | first four wired; others available |
| Coins | `GET /api/coins/balance`, `/api/coins/history` | wired |
| Hostel request (older flow) | `GET/PUT/DELETE /api/accommodation/request` | wired; answers 409 while intake is closed |
| Accommodation booking | `/api/accommodation/config`, `/applications`, `/me`, `/welfare/mine` | no screen; intake closed |
| Registration | `POST /api/registrations/validate`, `POST /api/registrations` (requires `Idempotency-Key`), `GET /api/registrations`, `/api/orders` | **not wired (Team A task)** |
| Teams | `/api/teams/...`, `/api/invitations/...` | disabled while `TEAM_CHECKOUT_ENABLED` is False |
| Payments | `/api/payments/initiate`, `/api/payments/<ref>` | no provider: do not build against it |
| Top-ups, challenges, predictions, SideQuest, redemptions | see SRS 15.4.3 and 15.4.4 | no screens yet |
| Own data | `GET /api/audit/mine`, `GET/PATCH /api/notifications/preferences` | no screens yet |

Account states: `PENDING_OTP`, `PENDING_APPROVAL` (external), `ACTIVE`, `REJECTED`, suspended. Only `ACTIVE` participants may register or use coins; the site shows a state card for the others.

## 3. Admin and staff API

Served under `/api/admin/...` and `/api/staff/...`, used only by the Admin Portal (one API module per domain in `admin-portal/src/api/`). Every route enforces role and permission **on the server**; the portal hides what a role cannot use but is not the control.

## 4. Roles and rules

| Role | Created by | Scope in short |
|---|---|---|
| Participant | self sign-up (NMIMS) or external sign-up with Admin approval | public site only; the Admin Portal refuses participants |
| Admin | Admin / first-admin command | everything in the portal |
| Coin Manager | Admin | coins: requests, corrections (an Admin approves large ones) |
| SideQuest Manager | Admin | SideQuest configuration, review and permissions |
| Event Coordinator | Admin | events assigned to them, scoped; may **not** manage Volunteer accounts |
| Volunteer | Admin | check-in and lab duties (scoped) |
| Vendor | Admin | stall redemption (scoped) |

Fixed rules (SRS v1.4 and owner decisions; do not change them to suit a demo):
- Staff accounts are created by an Admin; there is no self-registration for any staff role.
- President and Vice President each have a separate Admin account with full portal access; **at most two active (non-suspended) Admin accounts** exist.
- Accommodation welfare data is separately protected; hostel wardens get no direct access to it.
- Sessions end server-side on logout, password change or reset, suspension, role change and permission revocation.
- No sensitive data in logs, URLs, analytics, errors or traces.

The permission model (`PROCTOR`, `SIDEQUEST_MANAGE`, `SIDEQUEST_REVIEW`, `EVENT_MANAGE`, ...) is in SRS FR-RBAC-* (around line 292 onward). Per-slice behaviour is recorded in `docs/phase-4/*-SLICE-RECORD.md`.
