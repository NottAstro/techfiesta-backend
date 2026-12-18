#!/usr/bin/env bash
# Isolated backend test run ("Option B"), owner-approved 2026-12-09 as a standing authorisation.
#
# Runs the backend suites against two DISPOSABLE containers that exist only for this run:
#   PostgreSQL 17  on 127.0.0.1:55433  (data on tmpfs, no volume, no bind mount)
#   Redis 7        on 127.0.0.1:56380  (data on tmpfs, persistence off)
# Every test process starts from an EMPTY environment (env -i) plus a minimal allowlist and freshly generated
# test-only credentials. .env is never read or loaded. On exit, only the containers labelled with this run's
# id are stopped (they were started with --rm, so they and their tmpfs data are removed). Nothing else is
# touched: no prune, no compose, no development container.
#
# Usage (from the repository root, Git Bash on Windows or bash on Linux/macOS):
#   scripts/test-isolated.sh [all|main|race|static|walk|serve] [-- extra pytest args]
#   TF_ISOLATED_CP1="app:migration:previous ..." with walk or serve: also record sqlmigrate (forward and
#   backward) for those migrations and run each one back and forward on the disposable database (CP-1).
#     all     static checks, main suite, race suite (default)
#     main    main suite (backend/tests) only
#     race    race suite (backend/tests_committed) only
#     static  ruff, format, Django checks, srs_trace (no containers)
#     walk    live runtime walk (CP-Z Z-4b): migrates the disposable database, starts the backend
#             (development settings, console email) and a Celery worker on the current code, creates the
#             first Admin, then runs scripts/runtime_walk.py over real HTTP. Stops both processes afterwards.
#     serve   like walk, but the backend listens on 127.0.0.1:8000 (the Vite dev proxy target) and one account
#             per role is seeded (scripts/seed_demo_accounts.py, per-run test-only password written to
#             .test-runs/<run>/demo-credentials.txt), then demonstration content is loaded through the
#             real API (scripts/seed_demo_content.py, summary in .test-runs/<run>/demo-content.txt). Keeps
#             running until .test-runs/<run>/stop exists, then cleans up. For real-browser checks and the
#             demonstration of the Admin Portal with `npm run dev` (docs/demo/).
#   Extra pytest args (after --) apply to the main suite, e.g. a node id or -k expression.
#   TF_ISOLATED_UNSET_CACHE_URL=1 runs the main suite with TF_CACHE_URL unset (exercises the conftest default).
#   TF_ISOLATED_LANE=N (0-7, default 0) runs on its own disposable lane, so runs can go in parallel (SD-117):
#   lane N uses PostgreSQL 55433+10N, Redis 56380+10N, the walk port 18080+N and containers suffixed "-laneN".
#   Lane 0 keeps the original values. `serve` is lane 0 only (the Vite proxy targets port 8000).
#
# Output: .test-runs/<timestamp>-<run>/ (git-ignored): preflight.txt, *.log, *-junit.xml, summary.txt.
set -euo pipefail

MODE="${1:-all}"
shift || true
EXTRA=()
if [[ "${1:-}" == "--" ]]; then shift; EXTRA=("$@"); fi
case "$MODE" in all|main|race|static|walk|serve) ;; *) echo "unknown mode: $MODE" >&2; exit 2 ;; esac

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO"
RUN="$(date +%Y%m%dT%H%M%S)-$(openssl rand -hex 3)"
OUT="$REPO/.test-runs/$RUN"
mkdir -p "$OUT"
LANE="${TF_ISOLATED_LANE:-0}"
case "$LANE" in [0-7]) ;; *) echo "TF_ISOLATED_LANE must be a single digit 0-7" >&2; exit 2 ;; esac
if [[ "$MODE" == "serve" && "$LANE" != "0" ]]; then echo "serve runs on lane 0 only" >&2; exit 2; fi
PG_PORT=$((55433 + 10 * LANE))
REDIS_PORT=$((56380 + 10 * LANE))
LANE_SUFFIX=""; [[ "$LANE" != "0" ]] && LANE_SUFFIX="-lane$LANE"
DB_CT="techfiesta-test-db$LANE_SUFFIX"
REDIS_CT="techfiesta-test-redis$LANE_SUFFIX"
LABEL_RUN="techfiesta.run=$RUN"

# Docker on Windows: stop Git Bash from rewriting /paths in docker arguments. Only docker gets this.
d() { MSYS_NO_PATHCONV=1 docker "$@"; }
log() { echo "[$(date +%H:%M:%S)] $*" | tee -a "$OUT/summary.txt"; }

# ---- credentials: generated per run and held in this shell (only `serve` writes its demo-account password ----
# ---- to the git-ignored run directory, for the browser checks; the container and role passwords never) -----
rnd() { openssl rand -hex "$1"; }
PG_SUPERUSER_PASSWORD="testonly-su-$(rnd 16)"
DB_OWNER_PASSWORD="testonly-owner-$(rnd 16)"
DB_APP_PASSWORD="testonly-app-$(rnd 16)"
SECRET_KEY="testonly-django-secret-$(rnd 24)"

# The ONLY variables a test process receives (besides OS plumbing). Nothing is inherited from the caller.
TEST_VARS=(
  "DJANGO_SECRET_KEY=$SECRET_KEY"
  "DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost"
  "TF_DB_HOST=127.0.0.1" "TF_DB_PORT=$PG_PORT" "TF_DB_NAME=techfiesta"
  "TF_DB_OWNER_USER=techfiesta_owner" "TF_DB_OWNER_PASSWORD=$DB_OWNER_PASSWORD"
  "TF_DB_APP_USER=techfiesta_app" "TF_DB_APP_PASSWORD=$DB_APP_PASSWORD"
  "TF_REDIS_URL=redis://127.0.0.1:$REDIS_PORT/0"
  "TF_CACHE_URL=redis://127.0.0.1:$REDIS_PORT/1"
)
OS_VARS=()
for v in PATH SYSTEMROOT TEMP TMP USERPROFILE LOCALAPPDATA APPDATA HOME; do
  if [[ -n "${!v:-}" ]]; then OS_VARS+=("$v=${!v}"); fi
done
# isolated <NAME=VALUE ...> <command ...>: empty environment + allowlist + test values + per-call overrides.
isolated() { env -i "${OS_VARS[@]}" "${TEST_VARS[@]}" "$@"; }

port_busy() {
  if command -v ss >/dev/null 2>&1; then ss -ltn | grep -q ":$1 "
  else netstat -ano 2>/dev/null | grep -E "[:.]$1[[:space:]]" | grep -q LISTEN; fi
}

WALK_PIDFILES=()
stop_pidfile() {  # stop exactly the process whose own PID it recorded (Windows: its whole process tree)
  local pid
  [[ -s "$1" ]] || return 0
  pid="$(cat "$1")"
  if command -v taskkill >/dev/null 2>&1; then taskkill //F //T //PID "$pid" >/dev/null 2>&1 || true
  else kill "$pid" 2>/dev/null || true; fi
}

cleanup() {
  local pf
  for pf in "${WALK_PIDFILES[@]}"; do stop_pidfile "$pf"; done
  local ids
  ids="$(d ps -q --filter "label=$LABEL_RUN" 2>/dev/null || true)"
  if [[ -n "$ids" ]]; then
    d stop $ids >/dev/null 2>&1 || true
  fi
  local left="" _
  for _ in $(seq 1 15); do  # --rm removal completes shortly after stop
    left="$(d ps -aq --filter "label=$LABEL_RUN" 2>/dev/null || true)"
    [[ -z "$left" ]] && break
    sleep 1
  done
  if [[ -n "$left" ]]; then log "WARNING: containers of run $RUN still present: $left"
  else log "cleanup: no container of run $RUN remains"; fi
}

junit_summary() {  # junit_summary <name> <file>: counts from pytest's own <testsuite> element (no XML parser)
  local line t f e k tm
  line="$(grep -o '<testsuite [^>]*>' "$2" | head -1 || true)"
  attr() { sed -n "s/.* $1=\"\([^\"]*\)\".*/\1/p" <<<"$line"; }
  t="$(attr tests)"; f="$(attr failures)"; e="$(attr errors)"; k="$(attr skipped)"; tm="$(attr time)"
  if [[ -z "$t" ]]; then log "$1: no <testsuite> element found in $2"; return 0; fi
  log "$1: tests=$t passed=$((t - f - e - k)) failed=$f errors=$e skipped=$k time=${tm}s"
}

STATUS=0
log "run $RUN mode=$MODE output=.test-runs/$RUN"

run_static() {
  log "static checks"
  ( cd backend
    { echo "### ruff check ."; isolated uv run --frozen ruff check . ; } >>"$OUT/static.log" 2>&1 || STATUS=1
    { echo "### ruff format --check ."; isolated uv run --frozen ruff format --check . ; } >>"$OUT/static.log" 2>&1 || STATUS=1
    { echo "### manage.py check (test settings)"; isolated DJANGO_SETTINGS_MODULE=config.settings.test uv run --frozen python manage.py check ; } >>"$OUT/static.log" 2>&1 || STATUS=1
    { echo "### manage.py check --deploy (production settings, test-only values)"
      isolated TF_TRUSTED_PROXY_COUNT=0 TF_CREDENTIAL_HMAC_KEY="testonly-hmac-$(rnd 24)" \
        TF_SETUP_LINK_BASE_URL=https://admin.test.invalid/setup-password TF_PRIVATE_MEDIA_ROOT=/nonexistent-testonly \
        uv run --frozen python manage.py check --deploy --settings=config.settings.prod ; } >>"$OUT/static.log" 2>&1 || STATUS=1
    { echo "### srs_trace check"; isolated uv run --frozen python ../scripts/srs_trace.py check ; } >>"$OUT/static.log" 2>&1 || STATUS=1
    exit $STATUS ) || STATUS=1
  { grep -E '^###|All checks passed|already formatted|would reformat|identified|check: |Found [0-9]+ error|ERRORS|WARNINGS|\(security\.' "$OUT/static.log" || true; } | tee -a "$OUT/summary.txt"
}

if [[ "$MODE" == "static" ]]; then run_static; log "exit status $STATUS"; exit $STATUS; fi

# ---- preflight (before any container exists) ---------------------------------------------------------------
command -v docker >/dev/null || { echo "docker not found" >&2; exit 2; }
command -v uv >/dev/null || { echo "uv not found" >&2; exit 2; }
for p in $PG_PORT $REDIS_PORT; do
  if port_busy "$p"; then echo "refusing: port $p is already in use" >&2; exit 2; fi
done
if [[ -n "$(d ps -aq --filter name="^${DB_CT}$" --filter name="^${REDIS_CT}$")" ]]; then
  echo "refusing: a container named $DB_CT or $REDIS_CT already exists" >&2; exit 2
fi
# Cleanup runs exactly once, on EXIT; the signal traps only turn Ctrl+C, TERM and HUP into an exit (so a
# long-running `serve` stops instead of returning to its wait loop after cleaning up).
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

# ---- disposable services ---------------------------------------------------------------------------------
log "starting disposable PostgreSQL 17 ($DB_CT, 127.0.0.1:$PG_PORT) and Redis 7 ($REDIS_CT, 127.0.0.1:$REDIS_PORT)"
d run -d --rm --name "$DB_CT" --label techfiesta.purpose=option-b-test --label "$LABEL_RUN" \
  -p "127.0.0.1:$PG_PORT:5432" --tmpfs /var/lib/postgresql/data \
  -e POSTGRES_PASSWORD="$PG_SUPERUSER_PASSWORD" postgres:17 >/dev/null
d run -d --rm --name "$REDIS_CT" --label techfiesta.purpose=option-b-test --label "$LABEL_RUN" \
  -p "127.0.0.1:$REDIS_PORT:6379" --tmpfs /data redis:7 redis-server --save "" --appendonly no >/dev/null
for _ in $(seq 1 90); do
  if d exec "$DB_CT" pg_isready -h 127.0.0.1 -p 5432 -U postgres -d postgres >/dev/null 2>&1; then break; fi
  sleep 1
done
d exec "$DB_CT" pg_isready -h 127.0.0.1 -p 5432 -U postgres -d postgres >/dev/null
# Roles and database from the unchanged init script, piped in (no bind mount of any project directory).
TF_DB_NAME=techfiesta TF_DB_OWNER_USER=techfiesta_owner TF_DB_OWNER_PASSWORD="$DB_OWNER_PASSWORD" \
TF_DB_APP_USER=techfiesta_app TF_DB_APP_PASSWORD="$DB_APP_PASSWORD" \
  d exec -i -e TF_DB_NAME -e TF_DB_OWNER_USER -e TF_DB_OWNER_PASSWORD -e TF_DB_APP_USER -e TF_DB_APP_PASSWORD \
  "$DB_CT" psql -q -v ON_ERROR_STOP=1 -U postgres -d postgres -f - < docker/postgres/init/01-roles.sql

# ---- preflight evidence (no Django connection is opened) -------------------------------------------------
{
  echo "run: $RUN"
  for c in "$DB_CT" "$REDIS_CT"; do
    d inspect -f '{{.Name}} id={{.Id}} image={{.Config.Image}} created={{.Created}} autoremove={{.HostConfig.AutoRemove}} ports={{range $p,$b := .HostConfig.PortBindings}}{{$p}}->{{range $b}}{{.HostIp}}:{{.HostPort}}{{end}} {{end}}mounts=[{{range .Mounts}}{{.Type}}:{{.Destination}} {{end}}] tmpfs={{.HostConfig.Tmpfs}}' "$c"
  done
  d exec "$DB_CT" psql -At -U postgres -d postgres -c "select 'postgres ' || current_setting('server_version')"
  d exec "$DB_CT" psql -At -U postgres -d postgres -c "select rolname||' super='||rolsuper||' createdb='||rolcreatedb from pg_roles where rolname like 'techfiesta%' order by 1"
  d exec "$REDIS_CT" redis-cli info server | grep redis_version
} >"$OUT/preflight.txt" 2>&1
( cd backend && isolated DJANGO_SETTINGS_MODULE=config.settings.test uv run --frozen python -c '
import os, sys
sys.path.insert(0, os.getcwd())
import django
django.setup()
from django.conf import settings
from django.db import connections
d = settings.DATABASES["default"]
flat = repr(dict(os.environ)) + repr(settings.DATABASES) + settings.CELERY_BROKER_URL
checks = {
    "database host/port is the disposable server": (d["HOST"], str(d["PORT"])) == ("127.0.0.1", "'"$PG_PORT"'"),
    "single database alias": list(settings.DATABASES) == ["default"],
    "broker is the disposable Redis": settings.CELERY_BROKER_URL.startswith("redis://127.0.0.1:'"$REDIS_PORT"'/"),
    "no development port anywhere (55432/56379)": "55432" not in flat and "56379" not in flat,
    "no connection opened by the probe": connections["default"].connection is None,
}
print("env names:", sorted(os.environ))
print("database:", {k: d[k] for k in ("HOST", "PORT", "NAME", "USER")}, "broker:", settings.CELERY_BROKER_URL)
for k, ok in checks.items():
    print(("PASS " if ok else "FAIL ") + k)
sys.exit(0 if all(checks.values()) else 3)
' ) >>"$OUT/preflight.txt" 2>&1 || { cat "$OUT/preflight.txt"; echo "PREFLIGHT FAILED: no test was run" >&2; exit 3; }
{ grep -E '^(PASS|FAIL|/techfiesta|postgres |redis_version)' "$OUT/preflight.txt" || true; } | tee -a "$OUT/summary.txt"

# ---- live runtime walk -----------------------------------------------------------------------------------
# start_logged <name> <python args...>: runs the venv Python directly (not through `uv run`), recording the
# interpreter's own PID so cleanup stops exactly this process.
start_logged() {
  local name="$1"; shift
  local pidfile="$OUT/$name.pid"
  WALK_PIDFILES+=("$pidfile")
  ( cd backend && exec env -i "${OS_VARS[@]}" "${TEST_VARS[@]}" "${WALK_ENV[@]}" PYTHONUNBUFFERED=1 \
      "$VENV_PY" -c 'import os, runpy, sys
open(sys.argv[1], "w").write(str(os.getpid()))
mode, target = sys.argv[2], sys.argv[3]
sys.argv = [target] + sys.argv[4:]
runpy.run_path(target, run_name="__main__") if mode == "path" else runpy.run_module(target, run_name="__main__", alter_sys=True)
' "$pidfile" "$@" ) >"$OUT/$name.log" 2>&1 &
}

run_walk() {
  local port="${WALK_PORT:-$((18080 + LANE))}" admin_email="walk-admin-$RUN@nmims.in" code=""
  VENV_PY="$REPO/backend/.venv/Scripts/python.exe"
  [[ -x "$VENV_PY" ]] || VENV_PY="$REPO/backend/.venv/bin/python"
  if port_busy "$port"; then echo "refusing: port $port is already in use" >&2; STATUS=2; return; fi
  WALK_ENV=(DJANGO_SETTINGS_MODULE=config.settings.dev "TF_CREDENTIAL_HMAC_KEY=testonly-hmac-$(rnd 24)"
            "TF_PRIVATE_MEDIA_ROOT=$OUT/private-media" "TF_SETUP_LINK_BASE_URL=http://127.0.0.1:5173/setup-password"
            # 4.11a1a: the walk settles a top-up payment through `payments_fake_settle`, which posts a SIGNED webhook;
            # a per-run test-only secret, never printed, shared by the server and that command. (4.6b1: the walk
            # also plays the fake gateway for registration payments.)
            "TF_PAYMENT_WEBHOOK_SECRETS=testonly-whsec-$(rnd 16)")
  # Only the automated walk plays the fake gateway. The demonstration stack (`serve`) has NO payment provider.
  if [[ "$MODE" == "serve" ]]; then WALK_ENV+=("TF_PAYMENT_PROVIDER=none"); else WALK_ENV+=("TF_PAYMENT_PROVIDER=fake"); fi
  log "walk: migrate the disposable database (owner role), check privileges, add a neutral test campus"
  # `set -e` does not apply inside a subshell on the left of `||`, so the steps are chained explicitly.
  ( cd backend \
    && isolated "${WALK_ENV[@]}" TF_DB_ROLE=owner "$VENV_PY" manage.py migrate --noinput \
    && isolated "${WALK_ENV[@]}" "$VENV_PY" manage.py check_db_privileges \
    && isolated "${WALK_ENV[@]}" TF_DB_ROLE=owner "$VENV_PY" manage.py shell -c \
      "from apps.festival.models import Campus; Campus.objects.get_or_create(name='Walk Test Campus')"
  ) >"$OUT/walk-setup.log" 2>&1 || { log "walk setup failed (see walk-setup.log)"; STATUS=1; return; }
  grep -E "privileges OK|Applying|No migrations" "$OUT/walk-setup.log" | tail -2 | tee -a "$OUT/summary.txt" || true
  # CP-1 evidence for a slice's new migrations (optional): TF_ISOLATED_CP1="app:migration:previous ...".
  # For each entry: the forward and backward SQL (sqlmigrate), then a reversal to <previous> and a re-apply, on
  # the disposable database only; privileges are re-checked after the round trip. The re-apply is a full
  # `migrate`, so apps that depend on <app> and were unapplied with it (predictions on ledger) come back.
  if [[ -n "${TF_ISOLATED_CP1:-}" ]]; then
    local entry app mig prev
    for entry in $TF_ISOLATED_CP1; do
      IFS=: read -r app mig prev <<<"$entry"
      log "cp1: sqlmigrate $app $mig (forward and backward), then migrate $app $prev and back"
      ( cd backend \
        && isolated "${WALK_ENV[@]}" TF_DB_ROLE=owner "$VENV_PY" manage.py sqlmigrate "$app" "$mig" >"$OUT/sqlmigrate-$app-$mig.sql" \
        && isolated "${WALK_ENV[@]}" TF_DB_ROLE=owner "$VENV_PY" manage.py sqlmigrate --backwards "$app" "$mig" >"$OUT/sqlmigrate-$app-$mig-backwards.sql" \
        && isolated "${WALK_ENV[@]}" TF_DB_ROLE=owner "$VENV_PY" manage.py migrate --noinput "$app" "$prev" \
        && isolated "${WALK_ENV[@]}" TF_DB_ROLE=owner "$VENV_PY" manage.py migrate --noinput \
      ) >>"$OUT/cp1.log" 2>&1 || { log "cp1 failed for $entry (see cp1.log)"; STATUS=1; return; }
    done
    ( cd backend && isolated "${WALK_ENV[@]}" "$VENV_PY" manage.py check_db_privileges ) >>"$OUT/cp1.log" 2>&1 \
      || { log "cp1: check_db_privileges failed after the round trip (see cp1.log)"; STATUS=1; return; }
    { grep -E "Unapplying|Applying|privileges OK" "$OUT/cp1.log" || true; } | tee -a "$OUT/summary.txt"
  fi
  log "walk: start the Celery worker and the backend on 127.0.0.1:$port (current code)"
  start_logged worker module celery -A config worker --pool=solo --loglevel=INFO
  start_logged server path manage.py runserver "127.0.0.1:$port" --noreload
  for _ in $(seq 1 60); do
    code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/api/health" || true)"
    [[ "$code" == "200" ]] && break
    sleep 1
  done
  if [[ "$code" != "200" ]]; then log "walk: backend not healthy (last status '$code')"; STATUS=1; return; fi
  if [[ "$MODE" == "serve" ]]; then
    local demo_password="testonly-demo-$(rnd 9)"
    isolated "${WALK_ENV[@]}" TF_DEMO_SEED=disposable-only "TF_DEMO_PASSWORD=$demo_password" "$VENV_PY" \
      scripts/seed_demo_accounts.py >"$OUT/demo-accounts.txt" 2>&1 || { log "seeding failed"; STATUS=1; return; }
    { echo "Disposable stack only. Password for every demo account: $demo_password"; cat "$OUT/demo-accounts.txt"; } \
      >"$OUT/demo-credentials.txt"
    # Demonstration content through the real API, bound to this live run (demo review H1 and M1).
    isolated TF_DEMO_SEED=disposable-only "TF_DEMO_PASSWORD=$demo_password" "TF_DEMO_RUN_DIR=.test-runs/$RUN" \
      "$VENV_PY" scripts/seed_demo_content.py >"$OUT/demo-content.txt" 2>&1 \
      || { log "demo content seeding failed (see .test-runs/$RUN/demo-content.txt)"; STATUS=1; return; }
    log "serve: demo content loaded through the API (summary in .test-runs/$RUN/demo-content.txt)"
    log "serve: backend on http://127.0.0.1:$port (Vite: cd admin-portal && npm run dev, then http://127.0.0.1:5173)"
    log "serve: demo accounts and password in .test-runs/$RUN/demo-credentials.txt; create .test-runs/$RUN/stop to end"
    while [[ ! -e "$OUT/stop" ]]; do sleep 2; done
    log "serve: stop requested"
    return
  fi
  ( cd backend && isolated "${WALK_ENV[@]}" "$VENV_PY" manage.py create_first_admin --email "$admin_email" --name "Walk Admin" ) \
    >>"$OUT/walk-setup.log" 2>&1 || { log "create_first_admin failed (see walk-setup.log)"; STATUS=1; return; }
  log "walk: running scripts/runtime_walk.py"
  isolated "${WALK_ENV[@]}" "$VENV_PY" scripts/runtime_walk.py --base "http://127.0.0.1:$port" --mail-log "$OUT/worker.log" \
    --campus "Walk Test Campus" --admin-email "$admin_email" >"$OUT/walk.log" 2>&1 || STATUS=1
  tee -a "$OUT/summary.txt" <"$OUT/walk.log"
}

if [[ "$MODE" == "walk" ]]; then run_walk; log "exit status $STATUS"; exit $STATUS; fi
if [[ "$MODE" == "serve" ]]; then WALK_PORT=8000 run_walk; log "exit status $STATUS"; exit $STATUS; fi

# ---- suites --------------------------------------------------------------------------------------------
if [[ "$MODE" == "all" ]]; then run_static; fi

if [[ "$MODE" == "all" || "$MODE" == "main" ]]; then
  log "main suite"
  MAIN_ENV=()
  if [[ "${TF_ISOLATED_UNSET_CACHE_URL:-}" == "1" ]]; then MAIN_ENV=(env -u TF_CACHE_URL); log "TF_CACHE_URL unset for the main suite"; fi
  ( cd backend && isolated "${MAIN_ENV[@]}" uv run --frozen pytest -q -p no:cacheprovider --durations=10 \
      --junitxml="$OUT/main-junit.xml" "${EXTRA[@]}" ) >"$OUT/main.log" 2>&1 || STATUS=1
  [[ -f "$OUT/main-junit.xml" ]] && junit_summary main "$OUT/main-junit.xml"
fi

if [[ "$MODE" == "all" || "$MODE" == "race" ]]; then
  log "race suite (tests_committed, own database test_techfiesta_race)"
  ( cd backend && isolated TF_TEST_DB_SUFFIX=race uv run --frozen pytest -q -p no:cacheprovider --durations=10 \
      tests_committed --junitxml="$OUT/race-junit.xml" ) >"$OUT/race.log" 2>&1 || STATUS=1
  [[ -f "$OUT/race-junit.xml" ]] && junit_summary race "$OUT/race-junit.xml"
fi

log "test databases left on the disposable server: $(d exec "$DB_CT" psql -At -U postgres -d postgres -c "select count(*) from pg_database where datname like 'test_%'")"
log "exit status $STATUS"
exit $STATUS
