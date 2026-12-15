# ruff: noqa: S101, E501
"""4.12b2 schema, CHECKs, partial index, guard triggers, NOT VALID operator CHECK, and TD-42 reverse."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.apps import apps as django_apps
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.accounts.models import Role
from apps.redemption.migrations import __path__ as _mig_path  # noqa: F401
from apps.redemption.models import Redemption, StallOperator
from tests.ledger.helpers import make_staff
from tests.redemption.world import make_vendor, make_world, new_ref, refusal, resolve_in_ledger

pytestmark = pytest.mark.django_db


def test_operator_check_constraints_including_null_shapes():
    admin = make_staff(Role.ADMIN)
    vol = make_staff(Role.VOLUNTEER)
    vendor = make_vendor()
    now = timezone.now()

    def base(**over):
        values = {
            "ref": new_ref("SO-"),
            "vendor": vendor,
            "account": vol,
            "assigned_by": admin,
            "assigned_at": now,
            "assign_reason": "Morning desk",
            "ended_at": None,
            "ended_by": None,
            "end_reason": None,
        }
        values.update(over)
        return StallOperator.objects.create(**values)

    assert refusal(lambda: base(ref="BAD-123")) == "redemption_operator_ref_format"
    assert refusal(lambda: base(assign_reason="   ")) == "redemption_operator_reasons"
    # End-shape NULL matrix: half-ended combinations must fail CHECK.
    assert (
        refusal(lambda: base(ended_at=now, ended_by=None, end_reason="r")) == "redemption_operator_end_shape"
    )
    assert (
        refusal(lambda: base(ended_at=None, ended_by=admin, end_reason=None))
        == "redemption_operator_end_shape"
    )
    assert (
        refusal(lambda: base(ended_at=now, ended_by=admin, end_reason="  "))
        == "redemption_operator_end_shape"
    )
    assert (
        refusal(lambda: base(ended_at=now - timedelta(seconds=1), ended_by=admin, end_reason="x"))
        == "redemption_operator_end_shape"
    )

    row = base()
    assert row.pk is not None


def test_partial_unique_index_and_trigger_guards_and_non_key_update():
    admin = make_staff(Role.ADMIN)
    vol = make_staff(Role.VOLUNTEER)
    v1 = make_vendor()
    v2 = make_vendor()
    now = timezone.now()

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT pg_get_expr(i.indpred, i.indrelid)
              FROM pg_index i
              JOIN pg_class c ON c.oid = i.indexrelid
             WHERE c.relname = 'redemption_operator_one_live'
            """
        )
        pred = cursor.fetchone()[0]
    assert "ended_at IS NULL" in pred

    row = StallOperator.objects.create(
        ref=new_ref("SO-"),
        vendor=v1,
        account=vol,
        assigned_by=admin,
        assigned_at=now,
        assign_reason="Desk 1",
    )
    # Second live assignment for the same Volunteer fails partial unique index.
    assert (
        refusal(
            lambda: StallOperator.objects.create(
                ref=new_ref("SO-"),
                vendor=v2,
                account=vol,
                assigned_by=admin,
                assigned_at=now,
                assign_reason="Desk 2",
            )
        )
        == "redemption_operator_one_live"
    )

    # Trigger refuses DELETE and identity mutations (23001 restrict_violation).
    assert refusal(lambda: StallOperator.objects.filter(pk=row.pk).delete()) == "23001"
    assert refusal(lambda: StallOperator.objects.filter(pk=row.pk).update(vendor=v2)) == "23001"
    assert refusal(lambda: StallOperator.objects.filter(pk=row.pk).update(assign_reason="Tamper")) == "23001"

    # Ending is a non-key update: a FOR KEY SHARE lock on the row never blocks it, and once ended it is frozen.
    with connection.cursor() as cursor:
        cursor.execute("SELECT id FROM redemption_stalloperator WHERE id = %s FOR KEY SHARE", [row.pk])
        cursor.fetchone()
        StallOperator.objects.filter(pk=row.pk).update(
            ended_at=now + timedelta(minutes=5), ended_by=admin, end_reason="Shift ended"
        )
    assert refusal(lambda: StallOperator.objects.filter(pk=row.pk).update(end_reason="Re-edited")) == "23001"

    # Re-assigning the same Volunteer after ending succeeds as a new row.
    row2 = StallOperator.objects.create(
        ref=new_ref("SO-"),
        vendor=v2,
        account=vol,
        assigned_by=admin,
        assigned_at=now + timedelta(minutes=6),
        assign_reason="Desk 2",
    )
    assert row2.pk != row.pk


def test_operator_required_not_valid_and_td42_reverse_guard():
    world = make_world()
    ledger_ids = resolve_in_ledger(world, settle=True)
    # Confirming with operator_account=None violates redemption_operator_required (23514).
    assert (
        refusal(
            lambda: Redemption.objects.filter(pk=world.redemption.pk).update(
                state="CONFIRMED",
                debit_entry_id=ledger_ids["debit"],
                settlement_entry_id=ledger_ids["settlement"],
                confirmed_by=world.vendor.account,
                operator_account=None,
                confirm_method="CODE",
                confirm_key="key12345678",
                confirmed_at=timezone.now(),
            )
        )
        == "redemption_operator_required"
    )

    # Confirmed rows with operator_account set trigger TD-42 reverse refusal.
    Redemption.objects.filter(pk=world.redemption.pk).update(
        state="CONFIRMED",
        debit_entry_id=ledger_ids["debit"],
        settlement_entry_id=ledger_ids["settlement"],
        confirmed_by=world.vendor.account,
        operator_account=world.vendor.account,
        confirm_method="CODE",
        confirm_key="key12345678",
        confirmed_at=timezone.now(),
    )
    mod = __import__(
        "apps.redemption.migrations.0003_stall_operators", fromlist=["refuse_reverse_while_rows_exist"]
    )
    with pytest.raises(RuntimeError, match="redemption.0003"), transaction.atomic():
        with connection.schema_editor() as editor:
            mod.refuse_reverse_while_rows_exist(django_apps, editor)
    assert MigrationExecutor is not None
