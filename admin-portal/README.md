# Techfiesta Admin Portal

React + TypeScript + Vite single-page app for the staff Admin Portal. It talks to the Django API on the same origin using the session cookie and CSRF. It holds no secrets and uses no `VITE_*` variables.

## Development setup

1. Start Django on `127.0.0.1:8000` (see the backend README). Use a development database you are allowed to use.
2. In this directory:
   ```
   npm ci --ignore-scripts
   npm run dev
   ```
3. Open `http://127.0.0.1:5173`. Use `127.0.0.1` everywhere, not `localhost`.

Node 22.12 or newer is required (`engines`; `.npmrc` sets `engine-strict`).

## Checks

```
npx --no-install tsc -b
npx --no-install vitest run
npx --no-install vite build
npm run check:bundle
npm audit --omit=dev
npm audit signatures
```

`npm run check:bundle` runs after `vite build` and fails if `dist/` contains the development-only scan demo (`/dev/scan`, `Scan or enter (demo)`). It uses only Node's standard library (`scripts/check-bundle.mjs`).

## Why the Vite proxy uses `changeOrigin: false`

Vite proxies `/api` to `http://127.0.0.1:8000`. With `changeOrigin: false` the `Host` header stays `127.0.0.1:5173`, matching the browser's `Origin`, so Django's CSRF origin check passes with no change to `CSRF_TRUSTED_ORIGINS` and no CORS. Do not change it to `true`.

## Rules

- The dev server binds to `127.0.0.1` only. Do not use `--host`, `server.allowedHosts: true` or `server.cors`. Keep `server.fs.strict` on.
- `index.html` sets `<meta name="referrer" content="same-origin">`. Never `no-referrer`: a same-origin POST would then send `Origin: null` and Django would refuse it.
- The CSRF cookie name is the constant `CSRF_COOKIE_NAME` in `src/api/client.ts`. The backend must not set `CSRF_COOKIE_HTTPONLY` or `CSRF_USE_SESSIONS` without a client change.
- The signed-in account lives in memory only. Nothing goes to `localStorage` or `sessionStorage`.
- Dependencies are exact pins, installed with `--ignore-scripts`, and chosen at least 14 days after publication.
- Never commit secrets or `.env` files.
