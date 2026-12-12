# ruff: noqa: S101, S106, S608, E501  (test assertions; throwaway passwords; fixed SQL text; long SQL lines)
"""T-12 (NFR-ANL-1, NFR-SYS-3; review M3): the analytics reports at festival scale, on real committed rows.

Runs only with `TF_SCALE=1` (it seeds about 1,000,000 audit rows, 300,000 ledger entries and 2,000 active
holds into the THROWAWAY test database, which pytest drops): `TF_SCALE=1 pytest tests_committed/test_analytics_scale.py`.
For each endpoint it times a cold-cache request as an Admin through the real stack (3 runs, best and worst),
records `EXPLAIN (ANALYZE, BUFFERS)` of every statement the request ran, and times the Home page's nine group
calls running in PARALLEL. Output goes to the file named by `TF_SCALE_OUT` (default `scale-report.txt`).
The budget is every endpoint under 1.5 s. Not seeded: 30,000 registrations (their report is one grouped scan
over the `registrations_reg_event_idx` index and is small beside the ledger and the audit log)."""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection, connections
from django.test import Client
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Account
from tests.accounts.auth_api import PASSWORD, account
from tests_committed.race import committed

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(os.environ.get("TF_SCALE") != "1", reason="the scale run is opt-in (TF_SCALE=1)"),
]
PARTICIPANTS, PER_PARTICIPANT, HOLDS, STAFF, AUDIT_ROWS = 10_000, 30, 2_000, 50, 1_000_000
BUDGET_SECONDS = 1.5
GROUPS = (
    "registrations",
    "orders",
    "revenue",
    "coins",
    "predictions",
    "vendors",
    "accommodation",
    "accounts",
    "health",
)
ENDPOINTS = {
    "circulation": "circulation",
    "dashboard/coins": "dashboard/coins",
    "health": "dashboard/health",
    "orders": "dashboard/orders",
    "staff-activity (31 days)": "staff-activity?from={first}&to={last}",
    "indicators (all kinds, threshold 2)": "indicators",  # one request per kind below
    "holds": "holds",
    "funnel": "funnel",
    **{f"dashboard/{g}": f"dashboard/{g}" for g in GROUPS if g not in ("coins", "health", "orders")},
}


def seed(observer) -> None:
    """Rows are written as the owner on an autocommit connection (the ledger's own guards still apply: every
    CHECK, composite key and trigger is exercised). Accounts go through the ORM."""

    def accounts():
        Account.objects.bulk_create(
            [
                Account(
                    password="!",
                    email=f"scale{i}@example.test",
                    full_name="Scale Person",
                    role="PARTICIPANT",
                    participant_type="EXTERNAL",
                    state="ACTIVE",
                    unique_user_id=f"TF26-{10_000_000 + i:08d}",
                )
                for i in range(PARTICIPANTS)
            ],
            batch_size=2000,
        )
        Account.objects.bulk_create(
            [
                Account(
                    password="!",
                    email=f"scalestaff{i}@example.test",
                    full_name="Scale Staff",
                    role="COIN_MANAGER",
                    participant_type="STAFF",
                    state="ACTIVE",
                )
                for i in range(STAFF)
            ]
        )

    committed(accounts)
    version = "(SELECT max(version) FROM festival_platformsettingshistory)"
    cond = "a.role = 'PARTICIPANT' AND a.email LIKE 'scale%'"
    columns = (
        "ref, participant_id, seq, prev_seq, type, direction, amount, shortfall, balance_effect, held_effect, abs_effect, "
        "balance_after, held_after, prev_balance_after, prev_held_after, idempotency_key, correlation_id, source_type, "
        "source_id, actor_type, actor_id, reason, linked_entry_id, reverses_id, settings_version, created_at"
    )
    observer.execute(
        f"""
        INSERT INTO ledger_ledgerentry ({columns})
        SELECT 'TX-' || lpad(upper(to_hex(a.id * 100 + k)), 8, '0'), a.id, k, CASE WHEN k = 1 THEN NULL ELSE k - 1 END,
               'TOPUP_CREDIT', NULL, 10, 0, 10, 0, 10, k * 10, 0,
               CASE WHEN k = 1 THEN NULL ELSE (k - 1) * 10 END, CASE WHEN k = 1 THEN NULL ELSE 0 END,
               'SCALE_SEED:seed:p' || a.id || ':' || k, gen_random_uuid(), 'probe', 'p' || a.id || '-' || k, 'SYSTEM',
               NULL, '', NULL, NULL, {version}, now() - (k || ' hours')::interval
        FROM accounts_account a CROSS JOIN generate_series(1, {PER_PARTICIPANT}) AS k WHERE {cond}
        """
    )
    observer.execute(
        f"""
        INSERT INTO ledger_ledgerentry ({columns})
        SELECT 'TX-' || lpad(upper(to_hex(a.id * 100 + 31)), 8, '0'), a.id, 31, 30, 'REDEMPTION_HOLD', NULL, 10, 0, 0, 10, 0,
               {PER_PARTICIPANT * 10}, 10, {PER_PARTICIPANT * 10}, 0, 'SCALE_SEED:seed:p' || a.id || ':31', gen_random_uuid(),
               'probe', 'p' || a.id || '-31', 'SYSTEM', NULL, '', NULL, NULL, {version}, now()
        FROM (SELECT a.id FROM accounts_account a WHERE {cond} ORDER BY a.id LIMIT {HOLDS}) a
        """
    )
    observer.execute(
        f"""
        INSERT INTO ledger_balance (participant_id, balance, held, last_seq, updated_at)
        SELECT a.id, {PER_PARTICIPANT * 10}, CASE WHEN h.id IS NULL THEN 0 ELSE 10 END,
               CASE WHEN h.id IS NULL THEN {PER_PARTICIPANT} ELSE 31 END, now()
        FROM accounts_account a
        LEFT JOIN LATERAL (SELECT id FROM ledger_ledgerentry WHERE participant_id = a.id AND seq = 31) h ON true
        WHERE {cond}
        """
    )
    observer.execute(
        """
        INSERT INTO ledger_hold (ref, participant_id, kind, amount, state, hold_entry_id, resolution_entry_id, source_type,
                                 source_id, expires_at, created_at, resolved_at)
        SELECT 'HD-' || lpad(upper(to_hex(e.participant_id)), 8, '0'), e.participant_id, 'REDEMPTION', 10, 'ACTIVE', e.id, NULL,
               'redemption', 'RD-' || lpad(upper(to_hex(e.participant_id)), 8, '0'), now() + interval '1 hour',
               now() - ((e.participant_id % 90) || ' minutes')::interval, NULL
        FROM ledger_ledgerentry e WHERE e.type = 'REDEMPTION_HOLD' AND e.source_type = 'probe'
        """
    )
    observer.execute(
        f"""
        INSERT INTO audit_auditlog (audit_id, actor_id, actor_role, actor_permission, participant_id, event_ref, target_type,
                                    target_id, terminal_ref, action, reason, previous_status, new_status, correlation_id,
                                    created_at, source_address, metadata)
        SELECT gen_random_uuid(),
               CASE WHEN i % 10 = 0 THEN s.id ELSE NULL END,
               CASE WHEN i % 10 = 0 THEN 'COIN_MANAGER' ELSE 'SYSTEM' END, '',
               p.id, '', '', '', '',
               (ARRAY['coins.entry_written', 'registration.created', 'payments.state_changed', 'redemption.started',
                      'redemption.start_refused', 'registration.checkout_blocked', 'coins.adjustment_requested',
                      'content.announcement_published', 'predictions.stake_placed', 'auth.login'])[1 + i % 10],
               '', '', '', gen_random_uuid(), now() - ((i % 30) || ' days')::interval - ((i % 86400) || ' seconds')::interval,
               NULL,
               CASE WHEN i % 10 = 4 THEN '{{"refusal": "INSUFFICIENT_COINS"}}'::jsonb
                    WHEN i % 10 = 5 THEN '{{"events": ["EV-00000001"], "codes": ["EVENT_FULL"]}}'::jsonb
                    ELSE '{{}}'::jsonb END
        FROM generate_series(1, {AUDIT_ROWS}) i
        JOIN LATERAL (SELECT id FROM accounts_account WHERE email = 'scalestaff' || (i % {STAFF}) || '@example.test') s ON true
        JOIN LATERAL (SELECT id FROM accounts_account WHERE email = 'scale' || (i % {PARTICIPANTS}) || '@example.test') p ON true
        """
    )
    observer.execute("ANALYZE")


def logged_in_admin() -> Client:
    """Signed in on worker connections that commit, so no row lock is left in the test's own transaction."""
    admin = committed(lambda: account(role="ADMIN"))
    client = Client()

    def sign_in():
        client.get("/api/auth/me")
        response = client.post(
            "/api/auth/login",
            {"id": admin.email, "password": PASSWORD},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        )
        connections.close_all()
        return response.status_code

    assert committed(sign_in) == 200
    return client


def timed(client: Client, path: str) -> tuple[float, int, list[str]]:
    def call():
        with CaptureQueriesContext(connection) as ctx:
            start = time.perf_counter()
            response = client.get(f"/api/admin/analytics/{path}")
            elapsed = time.perf_counter() - start
        connections.close_all()
        return elapsed, response.status_code, [q["sql"] for q in ctx.captured_queries]

    return committed(call)


def test_every_endpoint_is_under_the_budget_at_festival_scale(observer, tmp_path):
    seed(observer)
    client = logged_in_admin()
    out = [
        f"seeded: {PARTICIPANTS} participants, {PARTICIPANTS * PER_PARTICIPANT + HOLDS} ledger entries, {HOLDS} active holds, {AUDIT_ROWS} audit rows",
        "",
    ]
    worst = {}
    plans = {}
    for label, template in ENDPOINTS.items():
        paths = (
            [
                f"indicators?kind={k}&threshold=2"
                for k in ("refused_redemptions", "stall_concentration", "topup_velocity")
            ]
            if label.startswith("indicators")
            else [template.format(first="2026-11-12", last="2026-12-12")]
        )
        runs = []
        for path in paths:
            for _ in range(3):
                elapsed, status, statements = timed(client, path)
                assert status == 200, (path, status)
                runs.append((elapsed, path))
            plans[(label, path)] = statements
        worst[label] = (
            max(e for e, _ in runs)
            if label.startswith("indicators") is False
            else sum(max(e for e, p in runs if p == path) for path in paths)
        )
        out.append(
            f"{label}: best {min(e for e, _ in runs):.3f}s worst {max(e for e, _ in runs):.3f}s ({len(runs)} runs)"
        )
    out.append("")
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=len(GROUPS)) as pool:
        results = list(pool.map(lambda g: timed(client, f"dashboard/{g}"), GROUPS))
    parallel = time.perf_counter() - start
    assert all(status == 200 for _e, status, _s in results)
    out.append(
        f"Home page, nine group calls in parallel: {parallel:.3f}s wall (slowest single {max(e for e, _s, _q in results):.3f}s)"
    )
    out.append("")
    for (label, path), statements in plans.items():
        out.append(f"== EXPLAIN (ANALYZE, BUFFERS) for {label} ({path})")
        for sql in statements:
            if (
                not sql.lstrip().upper().startswith(("SELECT", "WITH"))
                or "set_config" in sql
                or "statement_timestamp" in sql
            ):
                continue
            rows = observer.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql).fetchall()
            out.append(sql[:160].replace("\n", " "))
            out += [
                r[0]
                for r in rows
                if r[0].startswith(("Execution Time", "Planning Time"))
                or "Seq Scan" in r[0]
                or "Index" in r[0]
            ][:12]
    target = os.environ.get("TF_SCALE_OUT", "scale-report.txt")
    with open(target, "w", encoding="utf-8") as handle:
        handle.write("\n".join(out))
    over = {label: seconds for label, seconds in worst.items() if seconds > BUDGET_SECONDS}
    assert over == {}, over
    assert parallel < BUDGET_SECONDS * 2, parallel
