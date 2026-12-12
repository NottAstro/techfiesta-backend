# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""The 4.3 schema (events.0001, audit.0004): plan §3, §4 and §4a, checked against the real database.

Raw SQL runs as the restricted runtime role where the point is a privilege, and as the owner where the point
is a constraint, so a constraint and not a missing privilege is what refuses the row. Deferred constraints
are made immediate where the test needs the verdict inside its own transaction."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, connection, transaction

from apps.core.db.privileges import privilege_problems, reconcile_privileges
from apps.events.models import (
    EventConfigVersion,
    EventSlugAlias,
    ParentExhibit,
    RegisterableEvent,
)
from tests.events.helpers import admin_client, create_event, make_account, make_category, refused, send

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

CHECK_VIOLATION = "23514"
FK_VIOLATION = "23503"
RESTRICT_VIOLATION = "23001"
PRIVILEGE = "42501"
_refs = iter(f"EV-{n:08d}" for n in range(10_000_000))


def _violation(statement: str, params=()) -> tuple[str | None, str | None]:
    """(SQLSTATE, constraint name) of the failure of `statement`, or (None, None) when it succeeds."""
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        cause = exc.__cause__
        diag = getattr(cause, "diag", None)
        return getattr(cause, "sqlstate", None), getattr(diag, "constraint_name", None)
    return None, None


def _scalar(statement: str, params=()):
    with connection.cursor() as cursor:
        cursor.execute(statement, params)
        row = cursor.fetchone()
    return row[0] if row else None


def _event_insert(insert_sql: str) -> str:
    """`insert_sql` (one events_registerableevent INSERT) plus the event's first snapshot row, in one
    statement, so the deferred `events_event_current_config_fk` holds when the test transaction's
    constraints are checked at teardown. A CHECK violation of the event INSERT still surfaces with its
    constraint name."""
    return (
        f"WITH e AS ({insert_sql} RETURNING id, config_version, created_by_id) "
        "INSERT INTO events_eventconfigversion (event_id, version, snapshot, changed_by_id) "
        "SELECT id, config_version, '{}'::jsonb, created_by_id FROM e"
    )


def _insert(account_id: int, **columns) -> tuple[str | None, str | None]:
    """A raw INSERT of one event; everything not named takes its database default."""
    values = {
        "ref": next(_refs),
        "title": "Raw",
        "slug": f"raw-{columns.get('ref', 'x')}-{next(_refs)}".lower(),
        "created_by_id": account_id,
        "updated_at": "now()",
        **columns,
    }
    names = ", ".join(values)
    marks = ", ".join("now()" if v == "now()" else "%s" for v in values.values())
    params = [v for v in values.values() if v != "now()"]
    return _violation(
        _event_insert(f"INSERT INTO events_registerableevent ({names}) VALUES ({marks})"), params
    )


@pytest.fixture
def runtime(as_runtime_role):
    with as_runtime_role():
        yield


# --- C 4.3-1: the team-size CHECK and its NULL trap --------------------------------------------------------

TEAM_SIZE_CASES = [
    ("TEAM", None, None, False),
    ("TEAM", None, 4, False),
    ("TEAM", 2, None, False),
    ("SOLO", 2, None, False),
    ("SOLO", None, 3, False),
    ("SOLO", 2, 4, False),
    ("TEAM", 5, 4, False),
    ("TEAM", 1, 1, False),
    ("TEAM", 2, 4, True),
    ("SOLO", None, None, True),
    ("TEAM", 2, 150, True),  # H L-4: the cap of 100 is the service's, not the database's
]


@pytest.mark.parametrize(("mode", "low", "high", "accepted"), TEAM_SIZE_CASES)
def test_the_team_size_check_refuses_a_team_event_with_a_missing_size(mode, low, high, accepted, runtime):
    """C 4.3-1. Mutation caught: drop `min_team_size__isnull=False` from the TEAM branch and the three
    NULL cases pass the CHECK (a NULL comparison makes the branch NULL, which a CHECK accepts)."""
    account = make_account()
    state, constraint = _insert(account.pk, participation_mode=mode, min_team_size=low, max_team_size=high)
    if accepted:
        assert (state, constraint) == (None, None)
    else:
        assert (state, constraint) == (CHECK_VIOLATION, "events_event_team_sizes")


def test_the_api_refuses_a_team_size_above_100_at_max_team_size():
    """H L-4: the service enforces the cap that the database leaves open."""
    client = admin_client()
    response = send(
        client,
        "POST",
        "/api/admin/events",
        {
            "title": "T",
            "slug": "t-big",
            "participation_mode": "TEAM",
            "min_team_size": 2,
            "max_team_size": 101,
        },
    )
    assert "max_team_size" in refused(response)["errors"]


# --- C 4.3-9: the eligibility arrays ----------------------------------------------------------------------

ARRAY_CASES = [
    ("eligible_years", "'{{1,2},{3,4}}'::varchar(2)[]", "events_event_years_valid"),
    ("eligible_years", "ARRAY['1', NULL]::varchar(2)[]", "events_event_years_valid"),
    ("eligible_years", "'{}'::varchar(2)[]", "events_event_years_valid"),
    ("eligible_years", "ARRAY['9']::varchar(2)[]", "events_event_years_valid"),
    ("eligible_programmes", "'{{a,b},{c,d}}'::varchar(120)[]", "events_event_programmes_valid"),
    ("eligible_programmes", "ARRAY['MBA', NULL]::varchar(120)[]", "events_event_programmes_valid"),
    ("eligible_programmes", "'{}'::varchar(120)[]", "events_event_programmes_valid"),
]


@pytest.mark.parametrize(("column", "literal", "constraint"), ARRAY_CASES)
def test_a_two_dimensional_empty_or_null_element_array_is_refused(column, literal, constraint):
    """Mutation caught: remove `array_ndims(...) = 1` or `array_position(..., NULL) IS NULL`."""
    account = make_account()
    ref = next(_refs)
    state, name = _violation(
        _event_insert(
            f"INSERT INTO events_registerableevent (ref, title, slug, created_by_id, updated_at, {column}) "
            f"VALUES (%s, 'Raw', %s, %s, now(), {literal})"
        ),
        [ref, ref.lower(), account.pk],
    )
    assert (state, name) == (CHECK_VIOLATION, constraint)


def test_valid_arrays_are_accepted():
    account = make_account()
    ref = next(_refs)
    state, _ = _violation(
        _event_insert(
            "INSERT INTO events_registerableevent (ref, title, slug, created_by_id, updated_at, "
            "eligible_years, eligible_programmes) VALUES (%s, 'Raw', %s, %s, now(), "
            "ARRAY['1','PG']::varchar(2)[], ARRAY['MBA']::varchar(120)[])"
        ),
        [ref, ref.lower(), account.pk],
    )
    assert state is None


# --- SD-106 (3): the roster lock is independent -----------------------------------------------------------


@pytest.mark.srs("FR-CFG-5", scope="infrastructure")
@pytest.mark.parametrize(
    "roster", ["2027-01-30T00:00:00+00", "2027-02-01T00:00:00+00", "2027-02-03T00:00:00+00"]
)
def test_a_roster_lock_before_equal_to_and_after_registration_close_is_accepted_by_the_database(roster):
    """SD-106 (3). Mutation caught: restore the removed `events_event_roster_after_close` CHECK."""
    account = make_account()
    state, _ = _insert(
        account.pk,
        registration_opens_at="2027-01-01T00:00:00+00",
        registration_closes_at="2027-02-01T00:00:00+00",
        roster_lock_at=roster,
    )
    assert state is None


# --- E-5, C 4.3-8: the immutable reference and the set-once publication stamp ------------------------------


def test_a_raw_update_of_the_ref_is_refused_by_the_trigger():
    """Mutation caught: drop the trigger or the `OF ref` column list."""
    event = create_event(admin_client())
    state, _ = _violation(
        "UPDATE events_registerableevent SET ref = 'EV-AAAAAAAA' WHERE id = %s", [event["id"]]
    )
    assert state == RESTRICT_VIOLATION
    assert RegisterableEvent.objects.get(pk=event["id"]).ref == event["ref"]


def test_first_published_at_is_set_once_and_never_changed():
    """C 4.3-8: setting it the first time succeeds; changing or clearing it after that fails."""
    client = admin_client()
    event = create_event(client)
    category = make_category()
    RegisterableEvent.objects.filter(pk=event["id"]).update(category=category)
    first, _ = _violation(
        "UPDATE events_registerableevent SET state = 'PUBLISHED', first_published_at = now() WHERE id = %s",
        [event["id"]],
    )
    assert first is None
    changed, _ = _violation(
        "UPDATE events_registerableevent SET first_published_at = now() + interval '1 day' WHERE id = %s",
        [event["id"]],
    )
    cleared, _ = _violation(
        "UPDATE events_registerableevent SET first_published_at = NULL WHERE id = %s", [event["id"]]
    )
    assert (changed, cleared) == (RESTRICT_VIOLATION, RESTRICT_VIOLATION)


def test_a_published_event_without_a_stamp_or_a_category_is_refused():
    client = admin_client()
    stamped, plain = create_event(client), create_event(client)
    RegisterableEvent.objects.filter(pk=stamped["id"]).update(category=make_category())
    stamp, stamp_name = _violation(
        "UPDATE events_registerableevent SET state = 'PUBLISHED' WHERE id = %s", [stamped["id"]]
    )
    category, category_name = _violation(
        "UPDATE events_registerableevent SET state = 'PUBLISHED', first_published_at = now() WHERE id = %s",
        [plain["id"]],
    )
    assert (stamp, stamp_name) == (CHECK_VIOLATION, "events_event_published_stamped")
    assert (category, category_name) == (CHECK_VIOLATION, "events_event_category_when_public")


# --- C 4.3-5: the event points at its own current snapshot ------------------------------------------------


def test_the_composite_foreign_key_is_deferrable_and_initially_deferred():
    row = _scalar(
        "SELECT condeferrable AND condeferred FROM pg_constraint "
        "WHERE conname = 'events_event_current_config_fk'"
    )
    assert row is True


def test_a_config_version_bump_without_a_snapshot_row_fails_at_commit():
    """Mutation caught: drop `events_event_current_config_fk` (the bump would then dangle silently)."""
    event = create_event(admin_client())
    caught = None
    try:
        # One savepoint for the bump and the check, so the dangling version is rolled back with it and the
        # test transaction stays valid for the teardown constraint check.
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "UPDATE events_registerableevent SET config_version = config_version + 1 WHERE id = %s",
                [event["id"]],
            )
            cursor.execute("SET CONSTRAINTS events_event_current_config_fk IMMEDIATE")
    except DatabaseError as exc:
        caught = exc.__cause__
    assert caught is not None, "the bump without a snapshot row was accepted"
    assert (caught.sqlstate, caught.diag.constraint_name) == (FK_VIOLATION, "events_event_current_config_fk")


def test_a_raw_delete_of_a_referenced_event_fails():
    """FR-DATA-21, E-15: events are never hard-deleted (the tables are referenced with PROTECT)."""
    event = create_event(admin_client())
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    state, _ = _violation("DELETE FROM events_registerableevent WHERE id = %s", [event["id"]])
    assert state == FK_VIOLATION


# --- C 4.3-8, E-6: the two append-only tables --------------------------------------------------------------


@pytest.mark.parametrize("table", ["events_eventconfigversion", "events_eventslugalias"])
def test_the_runtime_role_cannot_update_delete_or_truncate_an_append_only_table(table, runtime):
    """Mutation caught: drop the table from `register_append_only` / the REVOKE in the migration."""
    assert _violation(f"UPDATE {table} SET id = id")[0] == PRIVILEGE
    assert _violation(f"DELETE FROM {table}")[0] == PRIVILEGE
    assert _violation(f"TRUNCATE {table}")[0] == PRIVILEGE
    assert _violation(f"SELECT count(*) FROM {table}")[0] is None


def test_reconciliation_leaves_no_privilege_problem_and_re_asserts_both_revokes():
    reconcile_privileges()
    assert privilege_problems() == []


def test_the_alias_insert_renders_on_conflict_do_nothing():
    """C 4.3-8: the ORM call used by `slugs.retire` renders the clause (the table is append-only, so there is
    no UPDATE to fall back on)."""
    from django.test.utils import CaptureQueriesContext

    client = admin_client()
    event = RegisterableEvent.objects.get(pk=create_event(client)["id"])
    actor = make_account()
    with CaptureQueriesContext(connection) as queries:
        EventSlugAlias.objects.bulk_create(
            [EventSlugAlias(event=event, slug="old-one", retired_by=actor)], ignore_conflicts=True
        )
    assert any("ON CONFLICT" in q["sql"] and "DO NOTHING" in q["sql"] for q in queries.captured_queries)


# --- The names the integrity mapping and the plan rely on ---------------------------------------------------

CONSTRAINTS = {
    "events_event_ref_key", "events_event_ref_format", "events_event_slug_key", "events_event_slug_format",
    "events_event_title_not_empty", "events_event_mode_valid", "events_event_team_sizes",
    "events_event_fee_valid", "events_event_capacity_positive", "events_event_counters_nonneg",
    "events_event_capacity_respected", "events_event_rewards_nonneg", "events_event_window_order",
    "events_event_coin_reward_bound",  # Deliberate change (4.6b CF-9)
    "events_event_state_valid", "events_event_published_stamped", "events_event_category_when_public",
    "events_event_some_participant_type", "events_event_years_valid", "events_event_programmes_valid",
    "events_event_versions_positive", "events_event_archive_complete", "events_event_archive_state",
    "events_event_current_config_fk", "events_exhibit_slug_key", "events_exhibit_slug_format",
    "events_exhibit_title_not_empty", "events_exhibit_version_positive", "events_exhibit_archive_complete",
    "events_ecv_event_version_key", "events_ecv_version_positive", "events_ecv_snapshot_object",
    "events_option_title_not_empty", "events_slot_end_after_start", "events_slot_venue_not_blank",
    "events_slot_note_not_blank", "events_eligcampus_key", "events_prereq_key", "events_prereq_not_self",
    "events_assign_kind_valid", "events_assign_removal_complete", "events_assign_removed_after",
    "events_alias_slug_key", "events_alias_slug_format",
    "events_option_owner_key",  # Deliberate change (4.6a1 plan §4): events.0003, the registration option key
}  # fmt: skip
INDEXES = {
    "events_event_state_live_idx", "events_option_event_title_ci_unique", "events_slot_event_day_idx",
    "events_slot_day_idx", "events_assign_live_key", "events_assign_account_live_idx", "audit_event_ref_idx",
}  # fmt: skip


def test_every_named_constraint_and_index_of_the_plan_exists():
    found = {name for (name,) in _rows("SELECT conname FROM pg_constraint")}
    indexes = {name for (name,) in _rows("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")}
    assert CONSTRAINTS <= found, sorted(CONSTRAINTS - found)
    assert INDEXES <= indexes, sorted(INDEXES - indexes)
    # No auto-named unique constraint: the integrity mapping matches names (C 4.3-7).
    unnamed = [n for n in found if n.startswith("events_") and n.endswith("_key") and n not in CONSTRAINTS]
    assert unnamed == []


def _rows(statement: str):
    with connection.cursor() as cursor:
        cursor.execute(statement)
        return cursor.fetchall()


def test_the_partial_unique_indexes_have_their_predicates():
    live = _scalar("SELECT indexdef FROM pg_indexes WHERE indexname = 'events_assign_live_key'")
    audit = _scalar("SELECT indexdef FROM pg_indexes WHERE indexname = 'audit_event_ref_idx'")
    assert "UNIQUE" in live and "removed_at IS NULL" in live
    assert "event_ref, created_at" in audit and "WHERE" in audit


def test_the_gate_row_table_and_the_counters_exist_with_database_defaults():
    """E-31 and §3.2: a raw insert takes the documented defaults (SOLO, FREE, 0, DRAFT)."""
    account = make_account()
    ref = next(_refs)
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO events_registerableevent (ref, title, slug, created_by_id, updated_at) "
            "VALUES (%s, 'Raw', %s, %s, now()) RETURNING participation_mode, fee_type, fee_amount, state, "
            "places_taken, places_reserved, version, config_version, allow_nmims, allow_external",
            [ref, ref.lower(), account.pk],
        )
        row = cursor.fetchone()
        cursor.execute(  # the first snapshot, so the deferred composite key holds at teardown
            "INSERT INTO events_eventconfigversion (event_id, version, snapshot, changed_by_id) "
            "SELECT id, 1, '{}'::jsonb, created_by_id FROM events_registerableevent WHERE ref = %s",
            [ref],
        )
    assert row == ("SOLO", "FREE", 0, "DRAFT", 0, 0, 1, 1, True, True)


def test_the_snapshot_must_be_a_json_object():
    event = create_event(admin_client())
    state, name = _violation(
        "INSERT INTO events_eventconfigversion (event_id, version, snapshot, changed_by_id, reason) "
        "VALUES (%s, 99, '[]'::jsonb, %s, '')",
        [event["id"], make_account().pk],
    )
    assert (state, name) == (CHECK_VIOLATION, "events_ecv_snapshot_object")


def test_models_are_registered_with_their_default_table_names():
    assert RegisterableEvent._meta.db_table == "events_registerableevent"
    assert ParentExhibit._meta.db_table == "events_parentexhibit"
    assert EventConfigVersion._meta.db_table == "events_eventconfigversion"
