"""Runtime-role privileges on every Task 2 table (TB-50; SD-14)."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.db import connection

from apps.core.db import privileges

pytestmark = pytest.mark.django_db

PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
ORDINARY = (
    "accounts_accountsession",
    "accounts_emailotp",
    "accounts_credentialsetuptoken",
    "accounts_passwordresettoken",
    "accounts_pendingprofilechange",
    "access_permissiongrant",
    "notifications_emaillog",
    "festival_platformsettings",
    "festival_campus",
)
APPEND_ONLY = ("festival_platformsettingshistory",)


def _privileges(table: str) -> dict[str, bool]:
    checks = ", ".join(f"has_table_privilege(%s, %s, '{p}')" for p in PRIVILEGES)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {checks}", [settings.DB_RUNTIME_ROLE, table] * len(PRIVILEGES))
        return dict(zip(PRIVILEGES, cursor.fetchone(), strict=True))


@pytest.mark.parametrize("table", ORDINARY)
def test_the_runtime_role_has_dml_but_never_truncate_on_ordinary_task2_tables(table):
    assert _privileges(table) == {
        "SELECT": True,
        "INSERT": True,
        "UPDATE": True,
        "DELETE": True,
        "TRUNCATE": False,
    }


@pytest.mark.srs("FR-DATA-18", scope="infrastructure")
@pytest.mark.parametrize("table", APPEND_ONLY)
def test_the_runtime_role_can_only_add_and_read_settings_history(table):
    assert _privileges(table) == {
        "SELECT": True,
        "INSERT": True,
        "UPDATE": False,
        "DELETE": False,
        "TRUNCATE": False,
    }


def test_the_owner_owns_every_task2_table_and_the_privilege_model_holds():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'public' AND tablename = ANY(%s)",
            [list(ORDINARY + APPEND_ONLY)],
        )
        owners = dict(cursor.fetchall())
    assert set(owners) == set(ORDINARY + APPEND_ONLY)
    assert set(owners.values()) == {settings.DB_OWNER_ROLE}
    assert privileges.privilege_problems() == []
