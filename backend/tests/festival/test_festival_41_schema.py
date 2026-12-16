# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""The 4.1 schema (festival.0002, audit.0003): S-1, S-5 and the constraints that back the service rules."""

from __future__ import annotations

import re

import pytest
from django.db import DatabaseError, connection, transaction

from apps.festival.models import SETTING_FIELDS, EventCategory, FestivalDay

pytestmark = pytest.mark.django_db

CHECK_VIOLATION = "23514"
UNIQUE_VIOLATION = "23505"


def _sqlstate(statement: str, params=()) -> str | None:
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", None)
    return None


def _scalar(statement: str, params=()):
    with connection.cursor() as cursor:
        cursor.execute(statement, params)
        row = cursor.fetchone()
    return row[0] if row else None


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_s_1_the_positive_check_covers_exactly_the_integer_settings():
    """Mutation: add a 4.1 field to `SETTING_FIELDS` (the CHECK would then compare a date with 0)."""
    definition = _scalar(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'festival_ps_values_positive'"
    )
    assert set(re.findall(r"\(?\"?([a-z_]+)\"? > 0", definition)) == set(SETTING_FIELDS)
    # Deliberate change (4.2a plan §12.1, CS-9): 19 + 3 public-read limits; (4.4a plan §12.2, LG-13): + 1 = 23
    # Deliberate change (4.2a plan §12.1, CS-9): 19 + 3 public-read limits;
    # (4.4a plan §12.2, LG-13): + 1 = 23;
    # (4.12a plan §13.2, RD-15): + 4 redemption limits = 27; (4.5 plan section 12.2, PY-18): + 1 = 28;
    # (4.6a1 plan §14.3, CK-13): + 1 = 29; (4.13a AC-16): + 2 = 31
    # Deliberate change (4.11a plan section 13.3, TU-15): + the two top-up initiation limits, 31 -> 33.
    # Deliberate change (4.7b1 AN-9): + announcement_emails_per_minute, 33 -> 34.
    # Deliberate change (4.6c1 TM-9): + the two team lookup limits, 34 -> 36; 4.9b + 3 -> 39.
    assert len(SETTING_FIELDS) == 39
    assert not re.search(r"festival_|provisional|social|contact", definition)


@pytest.mark.srs("FR-CFG-12", scope="infrastructure")
def test_the_new_non_null_columns_carry_database_defaults_and_the_existing_row_has_them():
    """C 4.1-1."""
    defaults = dict(
        _rows(
            "SELECT column_name, column_default FROM information_schema.columns"
            " WHERE table_name = 'festival_platformsettings'"
            " AND column_name IN ('provisional_timings', 'social_links')"
        )
    )
    assert defaults["provisional_timings"] == "true"
    assert defaults["social_links"].startswith("'[]'::jsonb")
    assert _scalar("SELECT provisional_timings FROM festival_platformsettings") is True
    assert _scalar("SELECT social_links::text FROM festival_platformsettings") == "[]"


def _rows(statement: str, params=()):
    with connection.cursor() as cursor:
        cursor.execute(statement, params)
        return cursor.fetchall()


@pytest.mark.srs("FR-CFG-13", scope="infrastructure")
def test_s_5_the_audit_target_index_has_its_columns_and_predicate():
    """C 4.1-4: a per-target history is read in time order from the index."""
    definition = _scalar("SELECT indexdef FROM pg_indexes WHERE indexname = 'audit_target_idx'")
    assert definition is not None
    assert "(target_type, target_id, created_at)" in definition
    # PostgreSQL stores Django's `~Q(target_type="")` as NOT (target_type = ''), the same predicate as the
    # plan's `target_type <> ''`; either spelling is accepted, nothing else.
    assert re.search(
        r"WHERE (\(\(?target_type\)?(::text)? <> ''|\(NOT \(\(target_type\)::text = ''::text\)\))", definition
    ), definition


@pytest.mark.parametrize(
    ("assignment", "constraint"),
    [
        ("festival_end_date = '2027-02-19'", "festival_ps_end_needs_start"),
        (
            "festival_start_date = '2027-02-19', festival_end_date = '2027-02-18'",
            "festival_ps_end_not_before_start",
        ),
        ("festival_start_date = '2027-01-01', festival_end_date = '2027-02-01'", "festival_ps_span_cap"),
        ("festival_name = ''", "festival_ps_info_not_blank"),
        ("edition = ''", "festival_ps_info_not_blank"),
        ("theme = ''", "festival_ps_info_not_blank"),
        ("tagline = ''", "festival_ps_info_not_blank"),
        ("former_name = ''", "festival_ps_info_not_blank"),
        ("host = ''", "festival_ps_info_not_blank"),
        ("city = ''", "festival_ps_info_not_blank"),
        ("contact_email = ''", "festival_ps_info_not_blank"),
        ("social_links = '{}'::jsonb", "festival_ps_social_links_array"),
        ("social_links = '\"x\"'::jsonb", "festival_ps_social_links_array"),
    ],
)
def test_the_database_backs_each_settings_rule(assignment, constraint):
    with pytest.raises(DatabaseError) as raised, transaction.atomic():
        connection.cursor().execute(f"UPDATE festival_platformsettings SET {assignment}")
    assert getattr(raised.value.__cause__, "sqlstate", None) == CHECK_VIOLATION
    assert constraint in str(raised.value)


def test_a_span_of_exactly_31_days_is_accepted_by_the_database():
    statement = (
        "UPDATE festival_platformsettings SET festival_start_date = '2027-01-01',"
        " festival_end_date = '2027-01-31'"
    )
    assert _sqlstate(statement) is None


# --- FestivalDay and EventCategory --------------------------------------------------------------------------


def test_festival_days_need_a_positive_unique_number_and_a_non_blank_label():
    insert = "INSERT INTO festival_festivalday (day_number, label, updated_at) VALUES (%s, %s, now())"
    assert _sqlstate(insert, [0, None]) == CHECK_VIOLATION
    assert _sqlstate(insert, [-1, None]) == CHECK_VIOLATION
    assert _sqlstate(insert, [1, ""]) == CHECK_VIOLATION
    FestivalDay.objects.create(day_number=1, label="Open")
    assert _sqlstate(insert, [1, None]) == UNIQUE_VIOLATION
    assert _sqlstate(insert, [2, None]) is None


def test_event_category_names_are_unique_ignoring_case_and_never_empty():
    EventCategory.objects.create(name="Technical")
    insert = (
        "INSERT INTO festival_eventcategory (name, display_order, is_active, updated_at)"
        " VALUES (%s, 0, true, now())"
    )
    assert _sqlstate(insert, ["technical"]) == UNIQUE_VIOLATION
    assert _sqlstate(insert, [""]) == CHECK_VIOLATION
    assert not EventCategory.objects.filter(name="technical").exists()


def test_the_lists_ship_empty():
    assert not FestivalDay.objects.exists() and not EventCategory.objects.exists()  # DP-13: nothing seeded


def test_the_new_tables_are_not_append_only_and_the_runtime_role_may_change_them(as_runtime_role):
    """TB-50: only the history tables are append-only; the lists and day rows are edited."""
    with as_runtime_role():
        assert (
            _sqlstate(
                "INSERT INTO festival_eventcategory (name, display_order, is_active, updated_at)"
                " VALUES ('Probe', 0, true, now())"
            )
            is None
        )
        assert _sqlstate("UPDATE festival_eventcategory SET display_order = 1") is None
        assert _sqlstate("DELETE FROM festival_eventcategory") is None
        assert (
            _sqlstate("INSERT INTO festival_festivalday (day_number, updated_at) VALUES (9, now())") is None
        )
        assert _sqlstate("UPDATE festival_festivalday SET label = 'x'") is None
        assert _sqlstate("DELETE FROM festival_festivalday") is None
