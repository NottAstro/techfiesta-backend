# Installing, running and testing

All commands run from the repository root unless stated. Windows is the primary host (Git Bash for the scripts); Linux and macOS work for everything except the Windows-only port notes.

## 1. Prerequisites

| Tool | Version | Used for |
|---|---|---|
| Docker Desktop | running | PostgreSQL 17, Redis 7, Celery worker containers |
| Git Bash (Windows) or a POSIX shell | | `scripts/test-isolated.sh` |
| Python | 3.12 | backend (managed by [uv](https://docs.astral.sh/uv/)) |
| Node.js | 20 or newer | Admin Portal and public site |

## 2. One-command demo stack (recommended)

```bash
bash scripts/test-isolated.sh serve
```

This starts a **disposable** PostgreSQL (127.0.0.1:55433) and Redis (127.0.0.1:56380) that exist only for the run, migrates the database, checks the runtime role's privileges, starts the email worker and the backend on http://127.0.0.1:8000, creates one demo account per role, and loads demo content through the real API. It uses **no payment provider**. Credentials are written to `.test-runs/<run>/demo-credentials.txt` (git-ignored). Stop it with `touch .test-runs/<run>/stop`.

Set `TF_ISOLATED_LANE=0|1|2` to run several stacks side by side (each lane has its own ports). Lanes 3 to 6 may be blocked by Windows port reservations.

Then start the frontends:

```bash
cd admin-portal && npm ci && npm run dev                  # http://127.0.0.1:5173
cd frontend && npm ci && echo "VITE_API=1" > .env.development.local && npm run dev   # http://localhost:5174
```

Both dev servers proxy `/api` to the backend (`TF_BACKEND_URL`, default `http://127.0.0.1:8000`) with `changeOrigin: false`, so the browser, the cookies and Django's CSRF check all see one origin. There is **no CORS configuration**: call the API through the proxy, or put both behind one reverse proxy.

## 3. Long-running development stack

For day-to-day backend work with a persistent database:

```bash
cp .env.example .env            # replace every replace-me-* value; never commit .env
docker compose up -d db redis   # ports 55432 (Postgres) and 56379 (Redis), 127.0.0.1 only
docker compose --profile workers up -d worker   # Celery runs in a Linux container
cd backend && uv sync
uv run --env-file ../.env python manage.py migrate    # run as the owner role: TF_DB_ROLE=owner
uv run --env-file ../.env python manage.py create_first_admin --email you@example.test --name "Your Name"
uv run --env-file ../.env python manage.py runserver 127.0.0.1:8000
```

`create_first_admin` accepts no password: it emails the new Admin a one-time password-setup link (in development the email is printed in the worker console, `docker compose logs worker`). Never put a real password in a script or in git. Only `techfiesta-*` containers belong to this project: never run a global prune or `down -v`.

## 4. Testing

`scripts/test-isolated.sh [all|main|race|static|walk|serve]` runs against disposable containers.

| Gate | Command | What it is |
|---|---|---|
| Static | `bash scripts/test-isolated.sh static` | ruff, format, `manage.py check`, `srs_trace.py check` |
| Main suite | `bash scripts/test-isolated.sh main` | `backend/tests` (about 8,400 tests, about 80 minutes) |
| Race suite | `bash scripts/test-isolated.sh race` | `backend/tests_committed`, two-connection concurrency tests |
| Runtime walk | `bash scripts/test-isolated.sh walk` | live HTTP walk over the real stack, hundreds of checks |
| Everything | `bash scripts/test-isolated.sh all` | static + main + race |
| One test file | `bash scripts/test-isolated.sh main -- tests/accounts/test_login.py` | |
| Portal | `cd admin-portal && npx tsc -b && npx vitest run && npx vite build && npm run check:bundle` | types, 1,300+ unit tests, build, bundle guard |
| Public site | `cd frontend && npm run build && VITE_API=1 npm run build` | no automated tests yet |

Results go to `.test-runs/<run>/` (summary, logs, JUnit XML). Never skip, delete or weaken a failing test: fix the cause.

## 5. Troubleshooting

- **A port is in use / refused to bind:** use another `TF_ISOLATED_LANE`; Windows reserves some ranges.
- **Rate-limited endpoints answer 503:** `TF_CACHE_URL` is unset. The public site then silently falls back to built-in data, which can hide a broken API.
- **Public site shows built-in data:** `VITE_API=1` is missing from `frontend/.env.development.local`, or the backend is not reachable.
- **Signing in on one app signs out the other:** you used the same host name for both. Use `localhost` for the site and `127.0.0.1` for the portal.
- **403 on sign-in/sign-up POST:** the CSRF cookie is missing; call `GET /api/auth/me` first (the public site now does this automatically).
