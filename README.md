# techfiesta-backend
Backend and Admin Portal for NMIMS TechFiesta, built with Django REST Framework and PostgreSQL. Includes authentication, event management, registrations, payments, coin economy, SideQuest, challenges and administrative operations.

The authoritative specification is [`docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md`](docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md) (v1.4). Analysis, traceability, architecture and the roadmap are in [`docs/`](docs/).

## Start here (Team A and new contributors)

- [`TEAM-A-HANDOVER.md`](TEAM-A-HANDOVER.md): what is complete, what is not, which tasks are yours, what must stay disabled.
- [`docs/handover/RUNNING.md`](docs/handover/RUNNING.md): install, run, test, troubleshoot (one-command demo stack: `bash scripts/test-isolated.sh serve`).
- [`docs/handover/DEMO.md`](docs/handover/DEMO.md), [`ENVIRONMENT.md`](docs/handover/ENVIRONMENT.md), [`API-AND-RBAC.md`](docs/handover/API-AND-RBAC.md), [`KNOWN-ISSUES.md`](docs/handover/KNOWN-ISSUES.md), [`COMPLETION-REPORT.md`](docs/handover/COMPLETION-REPORT.md).

## Repository layout

| Folder | What | Local address |
| --- | --- | --- |
| `backend/` | Django REST API and PostgreSQL | http://127.0.0.1:8000 |
| `admin-portal/` | Staff Admin Portal (React, TypeScript) | http://127.0.0.1:5173 |
| `frontend/` | Public festival site (React, Vite, three.js), Team A | http://localhost:5174 |

The public site works on its own built-in data. To connect it to the backend, create `frontend/.env.development.local` containing `VITE_API=1`. Its dev server then forwards `/api` to the backend; set `TF_BACKEND_URL` to point it at a different backend.

## Development setup (Windows host)

Prerequisites: Docker Desktop (running), [uv](https://docs.astral.sh/uv/), Python 3.12.

1. **Environment.** Copy `.env.example` to `.env` in the repository root and replace every placeholder. `.env` is git-ignored; never commit it.
2. **Database and broker.** PostgreSQL 17 and Redis 7 run in Docker, bound to `127.0.0.1` only (ports 55432 and 56379):
   ```powershell
   docker compose up -d db redis
   docker compose ps          # both services should report (healthy)
   ```
   The first start creates two database roles: a **migration-owner** role that owns every table, and a restricted **runtime** role the application connects as. Run migrations and tests as the owner (`TF_DB_ROLE=owner`); the application itself runs as the runtime role.
3. **Python environment.** From `backend/`:
   ```powershell
   uv sync
   ```
   Pass the environment file with a forward-slash path: `uv run --env-file ../.env …`.
4. **Celery worker.** Celery does not support Windows, so the worker runs in a Linux container:
   ```powershell
   docker compose --profile workers up -d worker
   ```
   Compose, `manage.py` and pytest choose a settings module for you. Any other process that imports the project (a WSGI or ASGI server, or a Celery worker started by hand) must set `DJANGO_SETTINGS_MODULE` itself, or it refuses to start.

Only this project's containers (`techfiesta-*`) are managed by this Compose file. Do not run global prune or `down -v` commands that could affect other projects on the machine.

## Running the tests (isolated, recommended)

`scripts/test-isolated.sh` runs the backend suites against two **disposable** containers that exist only for the run: PostgreSQL 17 on `127.0.0.1:55433` and Redis 7 on `127.0.0.1:56380`, both with in-memory (tmpfs) storage. It never reads `.env`, never touches the development database or Redis, generates fresh test-only credentials, starts every test process from an empty environment, and on exit stops only the containers it labelled for that run. From the repository root, in Git Bash (Windows) or bash:

```bash
scripts/test-isolated.sh            # static checks, main suite, race suite
scripts/test-isolated.sh main -- tests/accounts/test_login.py   # a subset of the main suite
scripts/test-isolated.sh walk       # live runtime walk over real HTTP (scripts/runtime_walk.py)
```

Results go to `.test-runs/<run>/` (git-ignored): `summary.txt`, the logs, and JUnit reports. The main suite (`backend/tests`) and the two-connection race suite (`backend/tests_committed`) always run as separate processes, each with its own throwaway `test_*` database. CI (`.github/workflows/ci.yml`) runs the same suites against its own service containers.
