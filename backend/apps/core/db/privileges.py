"""Database privileges for the restricted runtime role (FR-DATA-6, FR-DATA-16, FR-LDG-12, FR-AUD-3; TB-50).

The migration-owner role owns every table. The runtime role, which the application connects as:
  * has SELECT/INSERT/UPDATE/DELETE on ordinary tables and USAGE/SELECT on sequences;
  * owns nothing and cannot CREATE in the schema, so it can never alter tables or re-grant itself privileges;
  * has no UPDATE/DELETE/TRUNCATE on append-only tables (the audit log and the coin ledger register themselves
    in APPEND_ONLY_TABLES when they are built; the registry is empty in Phase 1).

`reconcile_privileges()` runs after every `migrate` (post_migrate) and is idempotent. `privilege_problems()`
verifies the result; the `check_db_privileges` command reports it.
"""

from __future__ import annotations

from django.conf import settings
from django.db import connections, transaction

APPEND_ONLY_TABLES: set[str] = set()


def register_append_only(table_name: str) -> None:
    """Called by an app that owns an append-only table, from its AppConfig.ready()."""
    APPEND_ONLY_TABLES.add(table_name)


def _identifier(connection, name: str) -> str:
    from psycopg import sql

    return sql.Identifier(name).as_string(connection.connection)


def reconcile_privileges(using: str = "default") -> None:
    """Grant DML on every table and sequence to the runtime role, then revoke mutation on append-only tables.

    Must run as the owner role: only a table's owner can grant on it. Runs as one transaction, so no other
    session ever sees the moment between the blanket GRANT and the append-only REVOKE, and a failure part-way
    leaves the privileges exactly as they were.

    A registered append-only table is skipped when it does not exist (its migration is unapplied, or was just
    rolled back): an absent table holds no privileges and nothing to protect. The check runs inside the same
    transaction, after the blanket GRANT, so every table that exists at that point is revoked; a table created
    later is revoked by its own migration, and by the reconciliation that follows that migrate. A misspelled
    registration, which this skip would otherwise hide, is refused by system check core.E002
    (apps.core.checks).
    """
    connection = connections[using]
    if connection.vendor != "postgresql":
        return
    connection.ensure_connection()
    app = _identifier(connection, settings.DB_RUNTIME_ROLE)
    with transaction.atomic(using=using), connection.cursor() as cursor:
        cursor.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {app}")
        cursor.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {app}")
        for table in sorted(APPEND_ONLY_TABLES):
            qualified = f"public.{_identifier(connection, table)}"
            cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [qualified])
            if not cursor.fetchone()[0]:
                continue
            cursor.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {qualified} FROM {app}")


def privilege_problems(using: str = "default") -> list[str]:
    """Every way the runtime role's privileges differ from the required model. Empty means compliant."""
    connection = connections[using]
    role = settings.DB_RUNTIME_ROLE
    problems: list[str] = []
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls FROM pg_roles WHERE rolname = %s",
            [role],
        )
        row = cursor.fetchone()
        if row is None:
            return [f"runtime role {role!r} does not exist"]
        for flag, name in zip(row, ("SUPERUSER", "CREATEDB", "CREATEROLE", "BYPASSRLS"), strict=True):
            if flag:
                problems.append(f"runtime role has {name}")

        cursor.execute("SELECT has_schema_privilege(%s, 'public', 'CREATE')", [role])
        if cursor.fetchone()[0]:
            problems.append("runtime role can CREATE in schema public")

        cursor.execute("SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
        tables = cursor.fetchall()
        for table, owner in tables:
            if owner == role:
                problems.append(f"runtime role owns table {table}")
            qualified = f"public.{_identifier(connection, table)}"
            cursor.execute(
                "SELECT has_table_privilege(%s, %s, 'SELECT'), has_table_privilege(%s, %s, 'INSERT'), "
                "has_table_privilege(%s, %s, 'UPDATE'), has_table_privilege(%s, %s, 'DELETE'), "
                "has_table_privilege(%s, %s, 'TRUNCATE')",
                [role, qualified] * 5,
            )
            can_select, can_insert, can_update, can_delete, can_truncate = cursor.fetchone()
            if not (can_select and can_insert):
                problems.append(f"runtime role lacks SELECT/INSERT on {table}")
            if table in APPEND_ONLY_TABLES:
                if can_update or can_delete or can_truncate:
                    problems.append(f"runtime role can UPDATE/DELETE/TRUNCATE append-only table {table}")
            elif not (can_update and can_delete):
                problems.append(f"runtime role lacks UPDATE/DELETE on {table}")

        cursor.execute(
            "SELECT sequencename FROM pg_sequences WHERE schemaname = 'public' "
            "AND NOT has_sequence_privilege(%s, quote_ident(schemaname) || '.' || quote_ident(sequencename), "
            "'USAGE')",
            [role],
        )
        problems.extend(f"runtime role lacks USAGE on sequence {name}" for (name,) in cursor.fetchall())
    return problems
