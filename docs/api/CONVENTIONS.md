# API Conventions — Integration Contract v0

**For:** Team A (participant site) and anyone integrating with the Techfiesta '26 API.
**Source of truth:** SRS v1.4 §15 (`docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md`). This page restates what the SRS fixes and marks what is still open.
**Status key:** **LIVE** = implemented and tested now · **PLANNED** = specified, built in a later phase · **OPEN** = depends on a decision not yet made.

## 1. Basics — LIVE
- **Base path:** all endpoints are JSON over HTTPS under `/api` (FR-API-1). Paths are exactly as SRS §15 lists them, with no version prefix.
- **HTTPS:** in production a plain-HTTP request is **refused** with 403 `FORBIDDEN`, not redirected (NFR-SEC-5).
- **Live endpoints today:** only `GET /api/health`, which returns `{"ok": true, "checks": {"database": "ok", "broker": "ok"}}`. Everything else arrives in later phases (see `IMPLEMENTATION_ROADMAP.md`).

## 2. Success responses — LIVE
Success bodies start with `"ok": true`, followed by named data, as in FR-API-20's example:

```json
{"ok": true, "order": {"order_id": "ord_8f21", "state": "AWAITING_PAYMENT"}}
```

## 3. Error responses — LIVE
Every error, whatever produced it, has the same shape (FR-API-4, FR-API-5):

```json
{
  "ok": false,
  "message": "Registration could not be completed.",
  "code": "EVENT_FULL",
  "errors": {
    "events": "Code Vyuh 26 has reached capacity.",
    "members[1].sap": "No account exists for this SAP ID."
  }
}
```

- **`code`** is machine-readable. Branch on `code`, never on `message`.
- **`message`** is a human-readable summary, safe to show.
- **`errors`** is always present (`{}` when no field is at fault). It is keyed by **the field paths of your own request payload**: nested objects join with `.` and list items use `[i]`.
- **Problems that aren't about a single field** appear in `message`.
- **Server errors** never include internal details.
- **Extra fields:** some errors add fields defined by the SRS. `CHECKOUT_BLOCKED` adds `blocking: [{event, code, message}]` (FR-API-20a, PLANNED).

### 3.1 Error codes
The catalogue is SRS §15.5 (47 codes) plus four approved additions (TB-37) for failures §15.5 has no code for:

| Code | Meaning | HTTP |
|---|---|---|
| `NOT_FOUND` | No such route or resource | 404 |
| `METHOD_NOT_ALLOWED` | The route exists but not for this HTTP method | 405 |
| `AUTHENTICATION_REQUIRED` | Sign-in required (PLANNED, with authentication in Phase 2) | 401 or 403 |
| `SERVER_ERROR` | Unexpected failure; details are logged, not returned | 500 / 503 |

`backend/apps/core/errors.py` lists every code, and a test checks it against SRS §15.5.

### 3.2 HTTP status codes
The SRS fixes one: `409` for `CHECKOUT_BLOCKED` (FR-API-20a). Otherwise statuses follow the framework's standard meaning (400 invalid input, 403 refused, 404, 405, 429 rate limited with `Retry-After`, 500). A fuller convention (TB-41) is an **unapproved proposal**, so rely on `code`.

## 4. Lists — LIVE
Paginated with a stable total (FR-API-7):

```json
{"ok": true, "count": 137, "next": "https://…?page=2", "previous": null, "results": [ … ]}
```

Query parameters: `page`, `page_size` (default 50, maximum 200). A page past the end returns `NOT_FOUND`.

## 5. Values — LIVE
| Kind | Rule | SRS |
|---|---|---|
| Timestamps | ISO 8601 **with offset**; operational timezone Asia/Kolkata, e.g. `2027-02-10T18:45:00+05:30` | FR-API-8 |
| Money | Integer **paise** (₹600 → `60000`). Floats, decimals and numeric strings are rejected | FR-API-9 |
| Coins | Integer whole coins; same strict rule | FR-API-9 |
| Open-ended slots | `end: null` means "onwards" | FR-API-14 (PLANNED) |

## 6. Retries — PLANNED (Phase 4)
Registration submission, payment initiation, redemption confirmation and result import accept an `Idempotency-Key` header. A repeat with the same key returns the original result instead of acting twice (FR-API-6).

## 7. Authentication — PLANNED (Phase 2), partly OPEN
- **Endpoints:** exactly SRS §15.2.
- **Response shape (FR-API-11):** auth responses will preserve the `{ok, error, field}` shape your `src/lib/auth.js` already uses, while carrying the `code` above. The exact body is confirmed in the Phase 2 plan (proposal TB-38, unapproved).
- **Field names:** proposal TB-38 would accept your current names (`sap`, `phone`, `program`, `id` for the login identifier). Until it's approved, the field list is confirmed with the Phase 2 endpoints.
- **Sessions:** server-side session cookie (`HttpOnly`, `Secure`).
  - **OPEN (OD-04):** `SameSite`, cookie domain and CORS depend on where your site is hosted relative to the API.
- **CSRF:** state-changing requests need the CSRF token. The token cookie is issued by `GET /api/auth/me`, and you send it back in the `X-CSRFToken` header (planned design).
- **Restricted accounts:** an account that must set or change its password gets `PASSWORD_CHANGE_REQUIRED` from every endpoint except `GET /api/auth/me`, `POST /api/auth/password/change`, `POST /api/auth/password/reset/*` and `POST /api/auth/logout` (FR-RBAC-14p). Use `/api/auth/me` to route the user.

## 8. Change policy
- **Paths and the envelope are fixed by the SRS.** Changes are additive: new fields, new endpoints, new codes.
- **A breaking change needs an SRS change** and is announced to Team A first.
