# ruff: noqa: S101, S608  (test assertions; the hostile strings are the input under test)
"""AT-SEC-03 and AT-SEC-04 (NFR-SEC-7): SQL injection and script injection.

"No injection possible" rests on one universal property and two samples. The property: no SQL statement is
built from input, so every raw-SQL call that is not a literal, and every value formatted into SQL text, is
pinned below and reviewed. The samples: hostile text through the query strings and path segments of every GET
route, and through stored text and search boxes."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from urllib.parse import quote

import pytest

from apps.accounts.models import Account, Role
from apps.festival.models import EventCategory
from tests.access.helpers import signed_in
from tests.ledger.correction_helpers import call
from tests.ledger.helpers import make_staff
from tests.registrations.helpers import make_event
from tests.security.routes import walk

BACKEND = Path(__file__).resolve().parents[2]
# `fetch` and `_rows` are the project's own thin wrappers around `cursor.execute`.
SQL_CALLS = {"execute", "executemany", "raw", "RawSQL", "extra", "callproc", "mogrify", "fetch", "_rows"}
HOSTILE = (
    "' OR '1'='1",
    "'; DROP TABLE accounts_account; --",
    '" OR ""="',
    "1) UNION SELECT password FROM accounts_account --",
    "%' AND pg_sleep(5) --",
    "\\'; SELECT 1; --",
)
SCRIPT = "<script>alert(1)</script>"

# Reviewed raw SQL (16 December). Every interpolation is a table, column, lock mode or function name fixed in
# code, or a fixed condition text; every value is a bound parameter. A new entry needs that review first.
# 1. (file, statement, first 90 characters) of every SQL call whose statement is not one string literal.
REVIEWED_CALLS = {
    ("apps/access/services.py", "f'SELECT 1 FROM {table} WHERE {column} = %s {mode}'"),
    (
        "apps/access/services.py",
        "f'SELECT {column} FROM {table} WHERE {column} = ANY(%s) ORDER BY {column} FOR KEY SHARE SK",
    ),
    ("apps/accommodation/locks.py", "f'SELECT 1 FROM {table} WHERE {column} = %s {mode}{suffix}'"),
    ("apps/accommodation/selectors.py", "[clause]"),
    ("apps/accommodation/warden_export.py", "applications"),
    ("apps/accounts/services/actors.py", "f'SELECT 1 FROM {table} WHERE {column} = %s FOR SHARE'"),
    ("apps/accounts/services/actors.py", "f'SELECT 1 FROM {table} WHERE {column} = %s {mode}'"),
    # 4.11b2 (FR-TOP-6b): the stock-guard totals. Constant text; no value is formatted in from input.
    ("apps/analytics/reports/circulation.py", "_PER_VENDOR_STOCK_SQL"),
    ("apps/analytics/reports/circulation.py", "_PLATFORM_STOCK_SQL"),
    (
        "apps/analytics/reports/circulation.py",
        "f'SELECT ({_SPENDABLE_SQL}), ({_PLATFORM_STOCK_SQL}) + ({_PER_VENDOR_STOCK_SQL})'",
    ),
    ("apps/analytics/reports/common.py", "sql"),
    ("apps/analytics/reports/holds.py", "sql"),
    ("apps/analytics/reports/indicators.py", "f'SELECT count(*) FROM ({inner}) s'"),
    ("apps/analytics/reports/indicators.py", "sql"),
    (
        "apps/core/db/privileges.py",
        "f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {app}'",
    ),
    ("apps/core/db/privileges.py", "f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {app}'"),
    ("apps/core/db/privileges.py", "f'REVOKE UPDATE, DELETE, TRUNCATE ON {qualified} FROM {app}'"),
    ("apps/events/locks.py", "f'SELECT {col} FROM {table} WHERE {col} = %s {mode}'"),
    ("apps/ledger/locks.py", "f'SELECT id FROM ledger_hold WHERE id = %s FOR NO KEY UPDATE{suffix}'"),
    ("apps/ledger/locks.py", "f'SELECT id FROM {ACCOUNT_TABLE} WHERE id = %s {modes[pk]}{suffix}'"),
    ("apps/ledger/locks.py", "select"),
    ("apps/payments/webhook.py", "_INSERT"),
    (
        "apps/reconciliation/closeout.py",
        "'SELECT state, current_event_id FROM reconciliation_closeoutstate WHERE id = 1' + (' FOR S",
    ),
    ("apps/reconciliation/exports/service.py", "sql"),
    ("apps/reconciliation/orders.py", "_QUERIES[name]"),
    (
        "apps/reconciliation/shortfalls.py",
        "f'SELECT {_COLUMNS} {_FROM} {where} ORDER BY e.created_at, e.id LIMIT %s'",
    ),
    ("apps/reconciliation/tasks.py", "run_id"),
    ("apps/redemption/locks.py", "f'SELECT id FROM {_TABLES[kind]} WHERE id = %s {mode}{suffix}'"),
    (
        "apps/redemption/verify.py",
        "f'\\n            SELECT t.id, t.stock_total, t.stock_remaining, t.reserved, t.dispensed,\\n ",
    ),
    ("apps/redemption/verify.py", "sql"),
    ("apps/registrations/locks.py", "f'SELECT id FROM {table} WHERE id = %s {mode}{suffix}'"),
    ("apps/registrations/reevaluation.py", "CANDIDATES"),
    ("apps/registrations/verify.py", "query"),
    (
        "apps/results/blockers.py",
        'f"\\n        SELECT r.ref FROM ledger_reversalrequest r JOIN ledger_ledgerentry e ON e.id =',
    ),
    ("apps/results/blockers.py", "sql"),
    ("apps/sidequest/locks.py", "f'INSERT INTO {table} (participant_id) VALUES (%s) ON CONFLICT DO NOTHING'"),
    ("apps/sidequest/locks.py", "f'SELECT {name}(%s)'"),
    ("apps/sidequest/locks.py", "sql"),
    (
        "apps/sidequest/rewards.py",
        "f'INSERT INTO {table} (participant_id, attempt_id, decided_at, reward_posted) VALUES (%s, ",
    ),
}
# 2. file -> what is formatted into SQL text there (this also covers statements built away from the call).
REVIEWED_FRAGMENTS = {
    "apps/access/services.py": {"column", "mode", "table"},
    "apps/accommodation/locks.py": {"column", "mode", "suffix", "table"},
    "apps/accounts/services/actors.py": {"column", "mode", "table"},
    "apps/analytics/reports/circulation.py": {
        "_PER_VENDOR_STOCK_SQL",
        "_PLATFORM_STOCK_SQL",
        "_SPENDABLE_SQL",
    },
    "apps/analytics/reports/holds.py": {"', '.join(bucket_sql)", "condition", "where"},
    "apps/analytics/reports/indicators.py": {"inner"},
    "apps/core/db/privileges.py": {"app", "qualified", "table"},
    "apps/events/locks.py": {"col", "mode", "table"},
    "apps/ledger/locks.py": {"ACCOUNT_TABLE", "modes[pk]", "suffix"},
    "apps/reconciliation/exports/kinds.py": {"' AND '.join(where)"},
    "apps/reconciliation/shortfalls.py": {"_COLUMNS", "_FROM", "where"},
    "apps/redemption/locks.py": {"_TABLES[kind]", "mode", "suffix"},
    "apps/redemption/verify.py": {"key", "table"},
    "apps/registrations/locks.py": {"mode", "suffix", "table"},
    "apps/results/blockers.py": {"ENTRY_OF_EVENT_SQL"},
    "apps/sidequest/locks.py": {"mode", "name", "table"},
    "apps/sidequest/rewards.py": {"table"},
}
SQL_WORDS = re.compile(r"\b(SELECT|INSERT INTO|DELETE FROM|WHERE|ORDER BY|GRANT|REVOKE|UPDATE)\b")


def _sources():
    for root in ("apps", "config"):
        for path in (BACKEND / root).rglob("*.py"):
            if "migrations" not in path.parts:
                yield path.relative_to(BACKEND).as_posix(), ast.parse(path.read_text(encoding="utf-8"))


def _fragments() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for name, tree in _sources():
        for node in ast.walk(tree):
            if not isinstance(node, ast.JoinedStr):
                continue
            text = "".join(part.value for part in node.values if isinstance(part, ast.Constant))
            if SQL_WORDS.search(text):
                for part in node.values:
                    if isinstance(part, ast.FormattedValue):
                        found.setdefault(name, set()).add(ast.unparse(part.value))
    return found


def _unliteral_sql() -> set[tuple[str, str]]:
    found = set()
    for path, tree in _sources():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name not in SQL_CALLS:
                continue
            statements = list(node.args[:1])
            if name == "extra":  # `.extra(where=..., select=...)` carries SQL in keywords
                statements += [keyword.value for keyword in node.keywords if keyword.arg != "params"]
            found.update((path, ast.unparse(x)[:90]) for x in statements if not _is_literal(x))
    return found


def _is_literal(node: ast.expr) -> bool:
    if isinstance(node, ast.List | ast.Tuple):
        return all(_is_literal(item) for item in node.elts)
    return isinstance(node, ast.Constant)


@pytest.mark.srs("AT-SEC-03", "NFR-SEC-7")
def test_no_sql_statement_is_built_outside_the_reviewed_sites():
    assert _unliteral_sql() == REVIEWED_CALLS
    assert _fragments() == REVIEWED_FRAGMENTS


@pytest.mark.django_db
@pytest.mark.srs("AT-SEC-03", "NFR-SEC-7", scope="infrastructure")
def test_hostile_query_strings_and_path_segments_on_every_get_route_never_break_a_statement():
    admin = signed_in(make_staff(Role.ADMIN))
    accounts = Account.objects.count()
    names = (
        "q",
        "state",
        "kind",
        "event",
        "category",
        "after",
        "key",
        "vendor",
        "flow",
        "class",
        "check",
        "day",
    )
    tried = 0
    for route in walk("config.urls"):
        view = route.drf_view
        if view is None or not hasattr(view, "get"):
            continue
        for number, hostile in enumerate(HOSTILE):
            query = "&".join(f"{name}={quote(hostile)}" for name in names)
            urls = [f"{route.url}?{query}"]  # every name at once, for every string
            if number < 2:  # and one name at a time, so an early refusal cannot hide the others
                urls += [f"{route.url}?{name}={quote(hostile)}" for name in names]
            if "walk" in route.url:
                urls.append(route.url.replace("walk", quote(hostile, safe="")))
            for url in urls:
                response = admin.client.get(url)
                assert response.status_code < 500, (url, response.status_code, response.content[:300])
                tried += 1
    assert tried > 1000
    assert Account.objects.count() == accounts


@pytest.mark.django_db
@pytest.mark.srs("AT-SEC-03", "NFR-SEC-7", scope="infrastructure")
def test_hostile_text_is_stored_verbatim_and_a_tautology_in_a_search_box_matches_nothing():
    admin = signed_in(make_staff(Role.ADMIN))
    make_event("Plain event")
    for number, hostile in enumerate(HOSTILE):
        name = f"{number} {hostile}"[:60]
        made = call(admin.client, "POST", "/api/admin/event-categories", {"name": name, "reason": hostile})
        assert made.status_code == 201, made.content
        assert EventCategory.objects.filter(name=name).count() == 1
    for url in ("/api/admin/accounts", "/api/admin/events"):
        assert admin.client.get(url).json()["count"] > 0, url  # there is something to leak
        for hostile in HOSTILE:
            found = admin.client.get(f"{url}?q={quote(hostile)}")
            assert found.status_code == 200 and found.json()["count"] == 0, (
                url,
                hostile,
                found.content[:300],
            )
    assert Account.objects.filter(role=Role.ADMIN).exists()


@pytest.mark.django_db
@pytest.mark.srs("AT-SEC-04", "NFR-SEC-7", scope="infrastructure")
def test_a_script_tag_reaches_an_admin_view_as_data_in_a_json_response():
    """The server half: the text is returned as a JSON string that no browser runs as a page. The admin view
    renders it as text (`admin-portal/src/pages/checkin/checkinEscaping.test.tsx`), and the portal's source
    scan forbids every raw-HTML sink."""
    admin = signed_in(make_staff(Role.ADMIN))
    made = call(admin.client, "POST", "/api/admin/event-categories", {"name": SCRIPT, "reason": SCRIPT})
    assert made.status_code == 201, made.content
    listed = admin.client.get("/api/admin/event-categories")
    assert listed.status_code == 200
    assert listed["Content-Type"] == "application/json"
    assert listed["X-Content-Type-Options"] == "nosniff"
    assert SCRIPT in str(listed.json())
