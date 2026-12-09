# Phase 3: Admin Portal foundation, implementation plan

**Status:** Draft, 2026-12-09.
- Prepared by the architect agent during the owner-delegated autonomous run. Committee review is recorded in `docs/reviews/AUTONOMOUS-EXECUTION-STATUS.md`.
- **Not owner-approved.** Nothing is implemented until the committee accepts this plan and the Phase 2 close assessment allows it.

**Labels:**

| Label | Meaning |
|---|---|
| [SRS] | Required by SRS v1.4 |
| [DEC id] | An approved decision |
| [CONV] | Existing convention or code behaviour |
| [PROP] | Proposal |

## 1. Goal, gate and coverage

**Goal:** the React + TypeScript + Vite SPA at `admin-portal/` [DEC SD-02]. It is the shell the Phase 4 slices plug into.

**Exit** (roadmap): a staff member can sign in, complete setup, and see only their role's modules, on desktop and on a phone.

**Gate:** the Phase 2 close assessment. The grant screens also depend on owner ratification of OD-33 and OD-34 (committee decisions C-1 and C-2).

**Coverage:**

| Requirement | Coverage in Phase 3 |
|---|---|
| FR-SYS-2 | Covered |
| FR-RBAC-3 | Hiding a control is not access control |
| FR-RBAC-3d | UI, for AT-RBAC-20 |
| FR-TEAM-11 | UI half of AT-ACC-10 |
| FR-RBAC-14a, c, d, h, i, j, k, l, p, r | UI side of AT-ACC-36, 37 and 48 |
| FR-API-31a, FR-API-31b | Component level only. AT-API-01 and AT-API-02 complete in slices 4.6, 4.8 and 4.12 |

## 2. Scope

**In scope:**
- **Sign-in:** sign-in and logout; flows driven by `/me`.
- **Public credential pages:** password setup and the forgotten-password reset.
- **Restricted sessions:** forced password change and forced reset.
- **Shell:** role-aware navigation, layout and shared components.
- **API client:** with CSRF handling.
- **Screens:** staff accounts, external approval queue, permission grants, own audit history, full audit log and export, platform configuration.
- **QR scanner component:** with manual-entry fallback.
- **Tests.**

**Not in scope:**
- Any backend endpoint.
- Business modules (Phase 4).
- Production serving, CSP and cookie settings (OD-04, Phase 7).
- Participant flows (Team A).
- Analytics.
- A UI kit, a state library, a QR library, MSW and ESLint.

## 3. Directory layout [PROP]

```
admin-portal/  package.json, package-lock.json, .npmrc (save-exact, engine-strict), tsconfig.json, vite.config.ts, index.html, README.md
  src/main.tsx, App.tsx (route table)
  src/api/       client.ts, csrf.ts, errors.ts (code union mirroring apps/core/errors.py), types.ts,
                 auth.ts, accounts.ts, grants.ts, audit.ts, config.ts
  src/auth/      AuthProvider.tsx (/me context), capabilities.json + capabilities.ts, routeFor.ts, guards.tsx
  src/components/layout/ (AppShell, Nav, SkipLink), DataTable, Pagination, form/ (Field, FormError),
                 Dialog (native <dialog>), Toast (aria-live), states/ (Loading, Empty, ErrorState, RetryAfter),
                 scanner/ (QrScanner, ManualEntry, ScanOrEnter)
  src/pages/     public/ (Login, SetupPassword, ResetPassword), restricted/ (ChangePassword, ForcedReset),
                 Home, MyActivity, NotStaff, NotFound, accounts/, approvals/, grants/, audit/, settings/
  src/styles/    tokens.css, base.css; CSS Modules per component
  src/test/      setup.ts, fetchMock.ts, fixtures/*.json
```

- Tests sit next to the code they test (`*.test.tsx`).
- The SPA holds **no secrets** and uses no `VITE_*` variables.
- The API base is the relative path `/api` [CONV; NFR-SEC-4].

## 4. Development setup [PROP on CONV]

**Servers:**
- Django runs on `127.0.0.1:8000`.
- Vite runs on `127.0.0.1:5173` with `strictPort: true`.
- Vite proxies `'/api'` to `http://127.0.0.1:8000` with **`changeOrigin: false`**.

**Why `changeOrigin` must be `false`:** it keeps the `Host` header as `127.0.0.1:5173`. Django's CSRF Origin check then passes with no change to `CSRF_TRUSTED_ORIGINS`, and no CORS is needed.

**Setup link:** the default setup-link base is `http://127.0.0.1:5173/setup-password` (`TF_SETUP_LINK_BASE_URL`), which is already the SPA route.

**Build:** output goes to `admin-portal/dist/`. How production serves it stays open (OD-04, OD-22, Phase 7).

**Node:** 22 LTS or newer, pinned in `engines`. The machine has Node 24.

## 5. Dependencies [PROP]

All pins are exact, and every version must be at least 14 days old.

| Package | Version | Kind |
|---|---|---|
| react, react-dom | 19.2.0 | runtime |
| react-router | 7.9.4 | runtime |
| vite | 7.1.11 | dev |
| @vitejs/plugin-react | 5.0.4 | dev |
| typescript | 5.9.3 | dev |
| @types/react, @types/react-dom | 19.2.2 | dev |
| vitest | 3.2.4 | dev |
| jsdom | 26.1.0 | dev |
| @testing-library/react | 16.3.0 | dev |
| @testing-library/dom | 10.4.0 | dev |
| @testing-library/user-event | 14.6.1 | dev |
| @testing-library/jest-dom | 6.6.3 | dev |

**Notes on the choices:**
- **`react-router` instead of `react-router-dom`:** since v7, `react-router-dom` only re-exports `react-router`.
- **`@testing-library/dom`:** a required peer dependency of RTL 16.
- **Not chosen:** Vite 8, React Router 8 and Vitest 4.

**P3-A verifies every pin** with `npm view <pkg>@<ver> time` and `npm audit` before anything is installed.

## 6. API client (`src/api/client.ts`)

**Requests:**
- `fetch` with `credentials: 'same-origin'`.
- No automatic retry of unsafe requests.

**CSRF:**
- Before every POST or PATCH, read `csrftoken` fresh from `document.cookie` and send it as `X-CSRFToken`.
- If the cookie is missing, call `GET /api/auth/me` first.
- Never cache the token: login rotates it.

**Responses:**
- `{ok:true}` returns the data.
- `{ok:false, code, message, errors}` raises a typed `ApiError` (`status`, `code`, `message`, `errors`, `retryAfter`).
- A non-JSON response, a 502 or a network failure becomes `NETWORK_ERROR`.
- The client branches on `code` only, never on `message`.

**Lists:** `{count, next, previous, results}`, with `page` and a `page_size` of at most 200.

**Error handling:**

| Response | Client behaviour |
|---|---|
| 401 `AUTHENTICATION_REQUIRED` | Go to `/login?next=…` with "Your session ended" |
| 401 `INVALID_CREDENTIALS` | Field error only |
| 401 `PASSWORD_SETUP_PENDING` | "Use the setup link emailed to you" |
| 401 `TEMPORARY_PASSWORD_EXPIRED` | "Ask an Admin for a new credential" |
| 403 `PASSWORD_CHANGE_REQUIRED` | Re-fetch `/me` and route accordingly |
| 403 `ACCOUNT_NOT_ACTIVE` | Clear auth state |
| 403 `FORBIDDEN` | In-page "no access" |
| 409 | Form-level error |
| 429 | `RetryAfter` countdown; submit stays disabled until it ends |
| 500 / 503 | `ErrorState`, with retry for GET requests |

- **Field errors:** each `errors` key maps to its input (`aria-invalid` plus `aria-describedby`). Focus moves to the first invalid field.
- **Downloads** (ID document, audit export): fetched as a blob, so error envelopes still render. Saved through an object URL and `<a download>`, then the URL is revoked.

## 7. Auth state and routing

**Auth state:**
- `AuthProvider` calls `GET /api/auth/me` at boot and holds the account **in memory only**.
- **No `localStorage` or `sessionStorage`** [PROP].

**`routeFor(account)`:**

| Account | Route |
|---|---|
| Anonymous | Public pages only |
| `MUST_CHANGE_PASSWORD` | `/change-password` only |
| `FORCE_PASSWORD_RESET` | `/forced-reset` (request → verify → complete) |
| Participant or a pending state | `/not-staff`, with logout [PROP] |
| Otherwise | The app shell |

- **Restricted sessions** see only the FR-RBAC-14p allowlist.
- **Login page while signed in** shows "Signed in as X — sign out" (OD-37).
- **Setup page:** reads `token`, then removes it from the URL at once (`history.replaceState`), with `<meta name="referrer" content="no-referrer">`.
- **`reset_token`** is held in component state only.

**Navigation** follows `src/auth/capabilities.json`, a UI-convenience mirror of `backend/apps/access/capabilities.py`. A backend drift test compares the two [PROP].

| Item | Capability | Roles |
|---|---|---|
| Home | — | All staff |
| My activity | `VIEW_OWN_HISTORY` | All staff |
| Staff accounts | `MANAGE_VOLUNTEERS` | Admin, EC |
| External approvals | `APPROVE_EXTERNAL` | Admin |
| Permissions | `GRANT_PROCTOR` | Admin, EC; SQM blocked (see §12) |
| Audit log | `VIEW_FULL_AUDIT` | Admin |
| Settings | `CONFIGURE_PLATFORM` | Admin |

## 8. Screens mapped to existing endpoints

**Staff accounts:**
- **List:** `GET /api/admin/accounts` with `role`, `state` and `q`. There is no GET-by-id route, so actions open dialogs from list rows.
- **Create:** `POST /api/admin/accounts`.
- **Suspend / reinstate:** `…/:id/suspend` and `…/:id/reinstate`, with a reason.
- **Role change:** `…/:id/role`.
- **Credential setup:** `…/:id/credential-setup`.
  - The temporary password is shown once, in a dialog only.
  - It is cleared on close and never placed in a toast, the URL or a log (FR-RBAC-14h).
- **Force reset:** `…/:id/force-password-reset`. A pending-setup account shows "reissue setup link" (SD-82).
- **Who can act:** per CONVENTIONS §8. An Event Coordinator acts only on Volunteers, setup link only.

**External approvals:**
- **Queue:** `GET /api/admin/accounts/external`.
- **ID document:** `GET …/:id/id-document`. JPEG and PNG preview from a blob; PDF is download only.
- **Decision:** `POST …/external/:id/decision`, with a mandatory reason.

**Permissions:**
- **Grants view:** `GET /api/admin/accounts/:id/grants`. Scope shows "—" until Phase 4.3 / 4.8.
- **Grant:** `POST /api/admin/permissions/grant`.
- **Revoke:** `POST /api/admin/permissions/revoke`. A warning says revocation ends the holder's sessions (C-1).

**My activity:** `GET /api/audit/mine`.

**Audit log:**
- **List:** `GET /api/admin/audit`.
- **Export:** `GET /api/admin/audit/export` as a CSV blob. Over the cap it returns 400 with "narrow the dates".
- **Query parameters:** never send repeated or unknown parameters. `+` is sent as `%2B`.

**Settings:**
- `GET /api/admin/config`, then `PATCH` with `version`, a reason and only the changed keys.
- A 409 shows "Changed elsewhere — reload".

## 9. Components and accessibility [PROP: WCAG 2.2 AA target; the SRS states no accessibility level]

**Layout and controls:**
- Mobile-first: a single column below 640 px with a drawer; a sidebar from 1024 px.
- Tables become cards on small screens.
- Touch targets are at least 44 px.

**Accessibility:**
- Every input has a label.
- Native `<dialog>` with focus return.
- `aria-live` toasts.
- A skip link; focus goes to the `<h1>` on route change.
- No `dangerouslySetInnerHTML`.

**`ScanOrEnter` (FR-API-31a / 31b):**
- Uses native `BarcodeDetector` with `getUserMedia` only when supported and in a secure context.
- **Manual entry is always shown.**
- Camera tracks stop on unmount.
- Returns the raw string only; wiring belongs to Phase 4.

## 10. Testing

**Tooling:**
- Vitest and jsdom, React Testing Library and user-event.
- `fetchMock.ts` stubs requests by method and path.
- `setup.ts` stubs `showModal` and `BarcodeDetector`.

**Contract fixtures:** stored in `src/test/fixtures/`, copied from the backend payload builders, each naming its source. A backend drift check is [PROP].

**Required cases:**
- The CSRF header on every unsafe request, and the token re-read after login.
- Every error code in §6.
- `routeFor` for each state.
- Navigation for each of the seven roles.
- The one-time temporary password.
- The `Retry-After` countdown.
- Scanner unsupported or denied falls back to manual entry.
- Queries by role and label only.

## 11. Checkpoints

| Checkpoint | Content | Exit |
|---|---|---|
| P3-A | Scaffold and client: version check, `npm ci`, strict `tsconfig`, Vite proxy, API client, `AuthProvider`, login/logout | Typecheck, tests and build green |
| P3-B | Credential flows and shell | — |
| P3-C | Staff accounts | — |
| P3-D | Admin modules | — |
| P3-E | Mobile, scanner, accessibility pass; exit demo for all seven roles | The roadmap exit |

**Verification** (in `admin-portal/`): `npm ci`, then `npx tsc -b --noEmit`, `npx vitest run`, `npx vite build`, `npm audit`.

**Live checks.** A manual check against a running Django server needs a database. The development database must not be used without the owner's approval (autonomous-run rule). So any live check either runs against an isolated throwaway database or is deferred to the owner.

## 12. Blocked or deferred (no endpoint exists; none will be invented)

- **SideQuest Manager grant screen:** a SideQuest Manager has no account-lookup route. Needs an owner decision.
- **Account detail by id or deep link:** no route.
- **Staff deletion:** OD-29.
- **Grant scope:** arrives in Phase 4.3 / 4.8.
- **Staff profile edit:** the profile route is participant-only.
- **Campus list editing:** OD-14, slice 4.1.
- **Scan endpoint wiring:** Phase 4.
- **Production serving, CSP, cookies:** OD-04.

## 13. Risks and open decisions

- **Open decisions:**
  - OD-04.
  - Owner ratification of OD-33 and OD-34.
  - OD-35 (provisional).
  - OD-37 (log out first).
  - Owner acceptance of Tasks 10 to 13. Endpoint shapes may change, which the fixtures and drift checks catch.
- **Camera:** needs HTTPS or `localhost`.
- **Dependencies:** installing npm packages downloads third-party code. The pins, the age check and `npm audit` limit that risk.

## 14. Committee amendments (2026-12-09; supersede §1–§13 where they differ)

**Reviews:**
- **frontend-engineer:** GO for P3-A once its corrections are applied.
- **security-auditor:** ACCEPT WITH CONDITIONS for P3-A.

**Disagreement, recorded:** the frontend-engineer proposed `<meta name="referrer" content="no-referrer">` in `index.html`. The security-auditor showed that a same-origin POST from a `no-referrer` document sends `Origin: null`, which Django's CSRF check refuses. The only "fix" would weaken CSRF. **Security wins:** the referrer policy is `same-origin`.

| # | Amendment | From |
|---|---|---|
| A-1 | A static `<meta name="referrer" content="same-origin">` in `index.html`. Never `no-referrer`. The setup page reads `token` synchronously (`useState` initialiser or `useRef`, which is safe under StrictMode). It then scrubs the token with `navigate(path, {replace: true})` or `history.replaceState(history.state, '', clean)` before rendering anything else. Residual: the token can reach the static server's access log, because the link uses `?token=`. A fragment-based link would be a backend change, so it is recorded under OD-04 | Security HIGH 1; frontend 1 |
| A-2 | `next` on `/login` is accepted only when it starts with exactly one `/`. Refused: `//`, `/\`, any scheme, any decoded variant, any credential page. Navigation goes through the router only. Unit-tested in P3-A | Security MEDIUM 2 |
| A-3 | **Supply chain.** Use the newest patch in each chosen line that is at least 14 days old. Create the lockfile with `npm install --ignore-scripts --before=<cutoff>`. Then: `npm ci --ignore-scripts`; `.npmrc` with `ignore-scripts=true`, `save-exact=true` and `engine-strict=true`; `npm audit signatures`; zero high or critical findings from `npm audit --omit=dev`; dev-dependency advisories triaged; every lockfile `resolved` URL on `registry.npmjs.org`; `npx --no-install` only | Security MEDIUM 3; frontend 7 |
| A-4 | The Vite dev server binds to `127.0.0.1` only: no `--host`, `server.allowedHosts: true` or `server.cors`, and `fs.strict` stays on. Keep `changeOrigin: false`, with a comment saying why. One host everywhere (`127.0.0.1`). Phone checks use browser device emulation. Real-device or LAN testing needs owner approval, because it changes `ALLOWED_HOSTS` and exposes the dev server | Security LOW 4; frontend 4 |
| A-5 | A Vitest source-scan test fails on `dangerouslySetInnerHTML`, `innerHTML`, `eval`, `new Function` and `javascript:`. No `console` logging of request or response bodies. Audit metadata is shown only as `JSON.stringify` text. No `href`, `src` or `style` URL is taken from data. Interim CSP target recorded for OD-04 | Security LOW 6 |
| A-6 | **Test setup.** jsdom's `<dialog>` stub sets and removes the `open` attribute and dispatches `close`. Focus return is tested in jsdom; Esc and backdrop are manual checks in P3-E. `import '@testing-library/jest-dom/vitest'`, `environment: 'jsdom'`, `setupFiles` and `globals: true` (or `afterEach(cleanup)`). `noEmit: true` in each tsconfig and plain `tsc -b` | Frontend 2, 5, 6 |
| A-7 | An ambient `src/types/barcode.d.ts` declares `BarcodeDetector`, detected with `'BarcodeDetector' in window`. Manual entry is the main path on Firefox and iOS. The camera starts only on a user gesture; tracks stop on unmount and when the page is hidden; frames are never stored | Frontend 3; security INFO 9 |
| A-8 | **No backend file is changed in Phase 3.** The proposed backend drift tests are dropped. The capability mirror is checked by a frontend test that reads `backend/apps/access/capabilities.py` as text | Frontend 8 |
| A-9 | **Blobs (P3-D).** A preview is rebuilt as a `Blob` with an allowlisted type (`image/jpeg` or `image/png`) and shown only through `<img>`. A blob URL is never used in an `iframe`, `object`, `embed`, `window.open` or `location`. PDFs and the CSV are download-only, with a filename set by the SPA. Download URLs are revoked after a short delay; preview URLs when the dialog closes | Security LOW 7 |
| A-10 | **Credentials (P3-B/C).** The temporary password is shown as plain text with no auto-copy and cleared on close, and never appears in toasts or error paths. Tokens and codes live in component state only. Correct `autocomplete` values. Fixtures use obviously fake values | Security LOW 8 |
| A-11 | The CSRF cookie name lives in one constant. Phase 7 must not set `CSRF_COOKIE_HTTPONLY` or `CSRF_USE_SESSIONS` without changing the client; this is added to the §13 risks. A 403 "CSRF verification failed." calls `/me` once and shows "Try again"; there is no automatic retry | Security LOW 5; frontend 9 |
| A-12 | **Simplifications.** CSRF code inlined in `client.ts`. Plain API functions until P3-C. Toast and `RetryAfter` polish deferred to P3-B | Frontend |

**P3-A exit tests added:**
- the CSRF header is sent on login;
- the token is re-read after rotation;
- a 401 from `/me` leaves the app anonymous;
- a non-JSON 502 becomes `NETWORK_ERROR`;
- the `next` validation;
- the source scan.

## 15. P3-E additions (committee, 2026-12-09)

- **ScanOrEnter value contract [PROP]:** `onValue(value, source)`, where `source` is `'manual'` or `'camera'`.
  - **Manual entry:** trimmed, capped at 64 characters, control characters refused. The cap and the trimming are UI conveniences [PROP], not SRS rules.
  - **Camera:** the decoded string is passed on raw.
  - **Phase 4 callers:** must validate both on the server and render them only as text.
- **The dev-only `/dev/scan` demo** must never ship. `npm run check:bundle` fails if it appears in `dist/` (security condition).
- **Production headers** are recorded under OD-04: CSP, `Permissions-Policy: camera=(self)` and `frame-ancestors 'none'`.
