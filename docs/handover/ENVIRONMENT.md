# Environment variables

Copy `.env.example` to `.env`. `.env` is git-ignored. Production values come from the deployment environment and are **not** in this repository.

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | none (required) | Django signing key; long random string |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` (dev) | Comma list; required in production |
| `DJANGO_SETTINGS_MODULE` | `config.settings.dev` for `manage.py`; `config.settings.test` for pytest | WSGI/ASGI/Celery must set it explicitly (`config.settings.prod` in production) |
| `TF_DB_HOST`, `TF_DB_PORT`, `TF_DB_NAME` | `.env.example`: 127.0.0.1, 55432, techfiesta | PostgreSQL location |
| `TF_DB_ROLE` | `runtime` | `owner` for migrations and tests, `runtime` for the app (restricted role, owns nothing) |
| `TF_DB_OWNER_USER` / `TF_DB_OWNER_PASSWORD` | techfiesta_owner / placeholder | Migration-owner role |
| `TF_DB_APP_USER` / `TF_DB_APP_PASSWORD` | techfiesta_app / placeholder | Runtime role |
| `TF_DB_SUPERUSER_PASSWORD` | placeholder | Container first-start initialisation only |
| `TF_REDIS_URL` | `redis://127.0.0.1:56379/0` | Celery broker |
| `TF_CACHE_URL` | unset | Rate limits and OTP lockout; unset means rate-limited endpoints answer 503 |
| `TF_CREDENTIAL_HMAC_KEY` | unset | HMAC key for OTPs and setup links; 64 random hex characters; required in production |
| `TF_SETUP_LINK_BASE_URL` | `http://127.0.0.1:5173/setup-password` | Where staff setup links point |
| `TF_PRIVATE_MEDIA_ROOT` | `backend/var/private-media` | Private uploads (ID documents); never served by URL |
| `TF_EMAIL_HOST`, `TF_EMAIL_PORT`, `TF_EMAIL_HOST_USER`, `TF_EMAIL_HOST_PASSWORD`, `TF_EMAIL_FROM` | dev prints mail to the worker console | SMTP (production only; decided by OD-02) |
| `TF_NMIMS_EMAIL_DOMAIN` | `nmims.in` | Official college email domain |
| `TF_TRUSTED_PROXY_COUNT` | `0` | Number of trusted reverse proxies; required in production |
| `TF_CSRF_TRUSTED_ORIGINS` | unset | Production: comma list of site origins (`https://host`) allowed to send writes when the site is on another host than the API; no wildcards |
| `TF_PAYMENT_PROVIDER` | `none` | **Leave at `none`.** `fake` exists only for the automated walk and tests; production refuses it |
| `TF_PAYMENT_WEBHOOK_SECRETS` | unset | Only meaningful once a provider exists |
| `TF_PRIVACY_PURGE_ENABLED` | `false` | Production purge stays off until the owner approves |
| `TF_AUDIT_EXPORT_MAX_ROWS` | `50000` | Audit CSV export cap |
| `TF_DEMO_SEED`, `TF_DEMO_PASSWORD` | set by `serve` only | Demo seed guards; the seeds refuse any non-disposable database |

Frontends:

| Variable | Where | Purpose |
|---|---|---|
| `VITE_API=1` | `frontend/.env.development.local` | Connect the public site to the backend |
| `VITE_API_BASE` | `frontend` | Alternative API origin (needs CORS, which the backend does not provide; prefer the proxy) |
| `TF_BACKEND_URL` | shell, read by both Vite configs | Backend the dev proxy forwards to (default `http://127.0.0.1:8000`) |
| `TF_DEV_HOST` | shell, public site | Dev-server bind host (default `localhost`) |
