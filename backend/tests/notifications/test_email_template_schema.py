# ruff: noqa: S101  (test assertions)
"""The template version table and the email log's version columns, in raw SQL (4.7a plan §4, §12; ET-9,
ET-10, ET-14; review H-1, L-4).

Run as the owner role unless a test switches to the real runtime role with `as_runtime_role`. Deferred
constraints are made immediate in each statement batch, so a violation shows here and not at commit.
"""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, connection, transaction

from apps.core.db import privileges
from apps.notifications.models import EmailLog, EmailTemplateVersion
from tests.notifications.template_helpers import admin

pytestmark = pytest.mark.django_db

CHECK, UNIQUE, FOREIGN_KEY, PRIVILEGE = "23514", "23505", "23503", "42501"
TABLE = "notifications_emailtemplateversion"
INSERT_VERSION = (
    "INSERT INTO notifications_emailtemplateversion"
    " (template_key, version, uses_default, subject, body, reason, changed_by_id)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s)"
)
INSERT_LOG = (
    "INSERT INTO notifications_emaillog (recipient, template, trigger, purpose, state, attempts,"
    " next_attempt_at, last_error, correlation_id, created_at, template_version)"
    " VALUES ('a@example.com', %s, 'test', '', 'SENT', %s, now(), '', %s, now(), %s)"
)


def _sqlstate(*statements) -> str | None:
    """The SQLSTATE of the first failing statement of the batch (run immediate), or None."""
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            for sql, params in statements:
                cursor.execute(sql, params)
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", None)
    return None


def _version(who, key="password_changed", version=1, default=False, subject="S", body="B", reason="Why"):
    return (INSERT_VERSION, [key, version, default, subject, body, reason, who.pk])


def _log(template="password_changed", attempts=1, version=None):
    return (INSERT_LOG, [template, attempts, uuid.uuid4(), version])


def test_a_well_formed_edit_and_a_reset_are_accepted():
    who = admin()
    assert _sqlstate(_version(who), _version(who, version=2, default=True, subject=None, body=None)) is None


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"version": 0}, "version must be at least 1"),
        ({"version": -1}, "version must be at least 1"),
        ({"key": "Bad-Key"}, "key format"),
        ({"key": "1abc"}, "key format"),
        ({"key": ""}, "key format"),
        ({"reason": ""}, "reason must not be blank"),
        ({"body": "x" * 10_001}, "body cap"),
        ({"default": True}, "a reset holds no text"),
        ({"default": True, "subject": None}, "a reset holds no body"),
        ({"default": True, "body": None}, "a reset holds no subject"),
        ({"subject": None}, "an edit needs a subject (the NULL trap)"),
        ({"body": None}, "an edit needs a body (the NULL trap)"),
        ({"subject": None, "body": None}, "an edit needs text"),
        ({"subject": ""}, "an edit needs a non-empty subject"),
        ({"body": ""}, "an edit needs a non-empty body"),
    ],
)
def test_each_check_refuses_its_row(changes, why):
    """Mutation caught: dropping any CHECK, or writing one that lets NULL through (a NULL comparison is not
    false). Every comparison is guarded by IS NOT NULL."""
    assert _sqlstate(_version(admin(), **changes)) == CHECK, why


def test_the_body_cap_boundary_is_ten_thousand_characters():
    assert _sqlstate(_version(admin(), body="x" * 10_000)) is None


def test_a_version_is_unique_per_template_and_other_templates_have_their_own():
    """ET-10: the arbiter of two saves at one version. Mutation caught: dropping the UNIQUE."""
    who = admin()
    assert _sqlstate(_version(who), _version(who)) == UNIQUE
    assert _sqlstate(_version(who), _version(who, key="signup_otp")) is None
    # A successful batch is kept (the savepoint is released), so the same-key probe uses a fresh key.
    fresh = "external_rejected"
    assert _sqlstate(_version(who, key=fresh), _version(who, key=fresh, version=2)) is None


def test_the_author_must_be_an_account():
    assert _sqlstate((INSERT_VERSION, ["password_changed", 1, False, "S", "B", "Why", 2**62])) == FOREIGN_KEY


def test_the_log_foreign_key_refuses_an_unknown_version_and_a_key_mismatch_and_accepts_null():
    """ET-14: (template, template_version) -> (template_key, version). Mutation caught: a single-column FK
    on the version alone (a mismatched key would pass), or no FK."""
    who = admin()
    assert _sqlstate(_log(version=5)) == FOREIGN_KEY  # no such version at all
    assert (
        _sqlstate(_version(who, key="signup_otp"), _log(template="password_changed", version=1))
        == FOREIGN_KEY
    )
    assert _sqlstate(_version(who), _log(template="password_changed", version=1)) is None
    assert _sqlstate(_log(version=None)) is None  # MATCH SIMPLE: a NULL version is not checked
    assert _sqlstate(_log(attempts=0, version=None)) is None


def test_a_version_needs_a_counted_attempt_and_is_positive():
    """ET-14. Mutation caught: dropping `notif_email_version_needs_attempt` or the positive check, either of
    which a good foreign key alone would not catch."""
    who = admin()
    assert _sqlstate(_version(who), _log(attempts=0, version=1)) == CHECK
    assert _sqlstate(_version(who), _log(attempts=1, version=1)) is None
    assert _sqlstate(_log(attempts=1, version=0)) == CHECK
    assert _sqlstate(_log(attempts=1, version=-3)) == CHECK


def test_a_version_an_email_points_at_cannot_be_deleted():
    """ON DELETE RESTRICT: a logged version cannot vanish (run as the owner, so privileges do not mask it)."""
    who = admin()
    assert (
        _sqlstate(
            _version(who),
            _log(version=1),
            ("DELETE FROM notifications_emailtemplateversion WHERE template_key = %s", ["password_changed"]),
        )
        == FOREIGN_KEY
    )


def test_the_foreign_key_is_deferrable_initially_deferred_and_restrict():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT condeferrable, condeferred, confdeltype, confmatchtype FROM pg_constraint"
            " WHERE conname = 'notif_email_template_version_fk'"
        )
        assert cursor.fetchone() == (True, True, "r", "s")


def test_the_runtime_role_can_add_and_read_versions_but_never_change_them(as_runtime_role):
    """H-1, SD-14, ET-9. Mutation caught: leaving UPDATE, DELETE or TRUNCATE granted."""
    who = admin()
    with as_runtime_role():
        assert _sqlstate(_version(who)) is None
        assert _sqlstate(("SELECT * FROM notifications_emailtemplateversion", [])) is None
        assert _sqlstate(("UPDATE notifications_emailtemplateversion SET reason = 'x'", [])) == PRIVILEGE
        assert _sqlstate(("DELETE FROM notifications_emailtemplateversion", [])) == PRIVILEGE
        assert _sqlstate(("TRUNCATE notifications_emailtemplateversion", [])) == PRIVILEGE
    assert EmailTemplateVersion.objects.get().reason == "Why"


def test_the_table_is_registered_append_only_and_has_no_triggers():
    assert TABLE in privileges.APPEND_ONLY_TABLES
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_trigger WHERE tgrelid = %s::regclass AND NOT tgisinternal", [TABLE]
        )
        assert cursor.fetchone()[0] == 0  # SD-14: privilege removal only


def test_the_table_has_no_parametrised_default_and_created_at_defaults_to_now():
    """L-4: a parametrised database default would defer the UNIQUE past the composite-key statement."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name, column_default FROM information_schema.columns WHERE table_name = %s",
            [TABLE],
        )
        defaults = dict(cursor.fetchall())
    assert (
        defaults["created_at"].lower().startswith(("now()", "statement_timestamp", "transaction_timestamp"))
    )
    assert {name for name, default in defaults.items() if default and name != "id"} == {"created_at"}


def test_the_model_row_round_trips_and_the_log_column_exists():
    who = admin()
    row = EmailTemplateVersion.objects.create(
        template_key="password_changed", version=1, uses_default=False, subject="S", body="B", reason="R",
        changed_by=who,
    )  # fmt: skip
    assert EmailTemplateVersion.objects.get(pk=row.pk).created_at is not None
    assert "template_version" in {f.name for f in EmailLog._meta.get_fields()}
