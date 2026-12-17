"""The permanent group number (4.13b WX-6; migration 0007_group_number). Trigger assignment, immutability, the
CHECK, the partial unique index, the sequence privilege and the migration round trip with rows."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.accommodation.models import Application
from tests.accommodation.world import (
    constraint_of,
    external,
    make_application,
    move,
    open_booking,
    set_capacity,
    set_settings,
    sqlstate,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def booking():
    open_booking()


def _immediate() -> None:
    _sql("SET CONSTRAINTS ALL IMMEDIATE")  # no deferred events pending: DDL is allowed in this transaction


def _sql(statement: str, params=None):
    with connection.cursor() as cursor:
        cursor.execute(statement, params)


def test_a_number_is_assigned_once_on_first_confirmation_in_order_and_kept_on_rejection():
    a, b, c = (make_application(external()) for _ in range(3))
    assert {Application.objects.get(pk=x.pk).group_no for x in (a, b, c)} == {None}
    move(b, "CONFIRMED")
    move(a, "CONFIRMED")
    first, second = Application.objects.get(pk=b.pk), Application.objects.get(pk=a.pk)
    assert second.group_no == first.group_no + 1
    assert Application.objects.get(pk=c.pk).group_no is None
    Application.objects.filter(pk=a.pk).update(
        state="REJECTED", rejected_at=timezone.now(), rejected_by=external(), rejection_reason="Test."
    )
    assert Application.objects.get(pk=a.pk).group_no == second.group_no  # a rejection keeps it


def test_a_number_is_set_by_the_database_even_when_the_writer_supplies_one():
    row = make_application(external(), state="PAID")
    Application.objects.filter(pk=row.pk).update(state="CONFIRMED", confirmed_at=timezone.now(), group_no=777)
    assert Application.objects.get(pk=row.pk).group_no != 777


def test_a_number_cannot_be_inserted_changed_or_removed():
    row = make_application(external(), state="CONFIRMED")
    number = Application.objects.get(pk=row.pk).group_no
    for change in ({"group_no": number + 50}, {"group_no": None}):
        assert constraint_of(lambda c=change: Application.objects.filter(pk=row.pk).update(**c)) == (
            "accommodation_app_group_no_immutable"
        )
    other = make_application(external())
    assert (
        constraint_of(lambda: Application.objects.filter(pk=other.pk).update(group_no=5))
        == "accommodation_app_group_no_immutable"
    )
    assert Application.objects.get(pk=row.pk).group_no == number


def test_the_check_and_the_partial_unique_index():
    row = make_application(external(), state="CONFIRMED")
    # a CONFIRMED row without a number, and a number without a confirmation time, are both refused
    _immediate()
    free = make_application(external())
    other = make_application(external(), state="CONFIRMED")
    assert (
        sqlstate(
            lambda: _sql("ALTER TABLE accommodation_application DISABLE TRIGGER accommodation_group_no_guard")
        )
        == ""
    )
    try:
        assert (
            constraint_of(
                lambda: _sql("UPDATE accommodation_application SET group_no = NULL WHERE id=%s", [row.pk])
            )
            == "accommodation_app_group_no_shape"
        )
        assert (
            constraint_of(
                lambda: _sql("UPDATE accommodation_application SET group_no = 9 WHERE id=%s", [free.pk])
            )
            == "accommodation_app_group_no_shape"
        )
        number = Application.objects.get(pk=row.pk).group_no
        assert (
            constraint_of(
                lambda: _sql(
                    "UPDATE accommodation_application SET group_no = %s WHERE id=%s", [number, other.pk]
                )
            )
            == "accommodation_app_group_no_key"
        )
    finally:
        _sql("ALTER TABLE accommodation_application ENABLE TRIGGER accommodation_group_no_guard")


def test_the_runtime_role_may_use_the_sequence():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT has_sequence_privilege(%s, 'accommodation_group_no_seq', 'USAGE')",
            [settings.DB_RUNTIME_ROLE],
        )
        assert cursor.fetchone()[0]


def test_the_migration_backfills_in_confirmation_order_and_reverses_and_reapplies():
    rows = [make_application(external(), state="CONFIRMED") for _ in range(3)]
    make_application(external())  # SUBMITTED: no number
    before = [Application.objects.get(pk=r.pk).group_no for r in rows]
    _immediate()
    # 4.13d refuses to reverse while gender limits exist (it would lose them): clear the test's own first
    _sql("ALTER TABLE accommodation_genderoption DISABLE TRIGGER accommodation_option_limit_guard")
    _sql("UPDATE accommodation_genderoption SET capacity = NULL")
    _sql("ALTER TABLE accommodation_genderoption ENABLE TRIGGER accommodation_option_limit_guard")
    set_settings(intake_mode="CLOSED", eligible_campus_ids=[])
    executor = MigrationExecutor(connection)
    executor.migrate([("accommodation", "0006_welfare_access_note")])
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('accommodation_group_no_seq') IS NULL")
            assert cursor.fetchone()[0]
            cursor.execute(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name='accommodation_application' AND column_name='group_no'"
            )
            assert cursor.fetchone()[0] == 0
    finally:
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes("accommodation"))
    after = list(
        Application.objects.filter(pk__in=[r.pk for r in rows])
        .order_by("confirmed_at", "id")
        .values_list("group_no", flat=True)
    )
    assert after == [1, 2, 3] and sorted(before) == before
    set_capacity(10)  # the re-added limit column starts empty, which accepts nobody
    fresh = make_application(external(), state="CONFIRMED")
    assert Application.objects.get(pk=fresh.pk).group_no == 4  # the sequence continues after the backfill
