"""Default privileges for the restricted runtime role (FR-DATA-6, FR-DATA-16, FR-LDG-12, FR-AUD-3; TB-50).

Tables are created by the migration-owner role. The runtime role (which the application connects as) receives
SELECT/INSERT/UPDATE/DELETE on every table the owner creates from now on, and USAGE/SELECT on sequences, but owns
nothing and has no CREATE on the schema. Append-only tables (audit, ledger) later revoke UPDATE/DELETE from it.

Default privileges are per database, so this runs in every database the project migrates, including the test
database. Tables created before this migration runs (contenttypes, auth) are covered by the post_migrate privilege
reconciliation in apps.core.db.privileges (Task 6).

Self-contained on purpose: a migration must keep behaving the same even if application code changes later.
"""

from django.conf import settings
from django.db import migrations

_FORWARD = (
    "GRANT USAGE ON SCHEMA public TO {app}",
    "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
    "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {app}",
    "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {app}",
)
_REVERSE = (
    "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public REVOKE USAGE, SELECT ON SEQUENCES FROM {app}",
    "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
    "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {app}",
    "REVOKE USAGE ON SCHEMA public FROM {app}",
)


def _run(statements, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    names = {"owner": sql.Identifier(settings.DB_OWNER_ROLE), "app": sql.Identifier(settings.DB_RUNTIME_ROLE)}
    raw = connection.connection  # the psycopg connection, used only to quote identifiers
    with connection.cursor() as cursor:
        for template in statements:
            cursor.execute(sql.SQL(template).format(**names).as_string(raw))


def grant_runtime_defaults(apps, schema_editor):
    _run(_FORWARD, schema_editor)


def revoke_runtime_defaults(apps, schema_editor):
    _run(_REVERSE, schema_editor)


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [migrations.RunPython(grant_runtime_defaults, revoke_runtime_defaults)]
