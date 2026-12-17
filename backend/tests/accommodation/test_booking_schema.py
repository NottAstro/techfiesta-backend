"""The database layer of the booking tables (4.13a plan section 4): CHECKs, triggers, privileges and the
migration's reverse guards. Rows are planted as the owner role, so each test probes the database, not a
service."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.accommodation.models import (
    Application,
    ApplicationPayment,
    GenderOption,
    Occupant,
    OccupantWelfare,
    Settings,
)
from tests.accommodation.world import (
    ensure_options,
    external,
    make_application,
    move,
    open_booking,
    set_capacity,
    sqlstate,
    staff,
)

pytestmark = pytest.mark.django_db


def raw_delete(table: str, pk: int) -> str:
    """The SQLSTATE of a raw DELETE (the ORM would stop at its own PROTECT checks first)."""
    statement = f"DELETE FROM {table} WHERE id = %s"  # noqa: S608  (a fixed table name)
    return sqlstate(lambda: connection.cursor().execute(statement, [pk]))


def test_the_settings_are_a_closed_seeded_singleton_that_cannot_be_deleted_or_skip_a_version():
    row = Settings.objects.get(pk=1)
    assert (row.id, row.version, row.intake_mode, row.privacy_approval_ref, row.welfare_retention_days) == (
        1,
        1,
        "CLOSED",
        "",
        None,
    )
    assert sqlstate(lambda: Settings.objects.all().delete()) == "23001"
    assert (
        sqlstate(lambda: Settings.objects.filter(pk=1).update(version=5)) == "23001"
    )  # one version at a time
    assert (
        sqlstate(
            lambda: Settings.objects.create(
                id=2,
                version=1,
                intake_mode="CLOSED",
                nmims_eligible=False,
                instructions="",
                review_required=False,
                privacy_approval_ref="",
            )
        )
        == "23514"
    )
    for fields in (
        {"charge_per_person_paise": 150},
        {"first_night": timezone.localdate()},
        {"capacity": 0},
        {"intake_mode": "OPEN"},
        {"welfare_retention_days": 0},
        {"opens_at": timezone.now(), "closes_at": timezone.now() - timedelta(days=1)},
    ):
        assert sqlstate(lambda f=fields: Settings.objects.filter(pk=1).update(version=2, **f)) == "23514", (
            fields
        )


def test_an_option_code_never_changes_and_an_option_is_never_deleted():
    ensure_options()
    assert sqlstate(lambda: GenderOption.objects.filter(code="TEST_G1").update(code="TEST_X")) == "23001"
    assert sqlstate(lambda: GenderOption.objects.filter(code="TEST_G1").delete()) == "23001"
    assert (
        sqlstate(
            lambda: GenderOption.objects.create(
                code="bad", label="x", display_order=0, active=True, version=1
            )
        )
        == "23514"
    )


def test_an_application_keeps_what_it_was_submitted_with_and_follows_only_the_allowed_edges():
    row = make_application(external())
    for field, value in (
        ("total_paise", 1),
        ("arrival_date", row.arrival_date + timedelta(days=1)),
        ("ref", "AC-00000000"),
    ):
        assert sqlstate(lambda f=field, v=value: Application.objects.filter(pk=row.pk).update(**{f: v})) in (
            "23001",
            "23514",
        ), field
    now = timezone.now()
    for new_state, extra in (
        ("CONFIRMED", {"paid_at": now, "confirmed_at": now}),  # SUBMITTED -> CONFIRMED skips PAID
        ("REJECTED", {"paid_at": now, "rejected_at": now, "rejected_by": staff(), "rejection_reason": "x"}),
    ):
        assert (
            sqlstate(lambda s=new_state, e=extra: Application.objects.filter(pk=row.pk).update(state=s, **e))
            == "23001"
        )
    assert sqlstate(lambda: Application.objects.filter(pk=row.pk).update(state="PENDING_PAYMENT")) == "23001"
    assert raw_delete("accommodation_application", row.pk) == "23001"
    move(row, "PAID")
    assert (
        sqlstate(lambda: Application.objects.filter(pk=row.pk).update(state="SUBMITTED", paid_at=None))
        == "23001"
    )
    assert sqlstate(lambda: Application.objects.filter(pk=row.pk).update(paid_at=now)) == "23001"  # set once
    # an application is only ever inserted as SUBMITTED, then moves along the edges
    assert sqlstate(lambda: make_application(external(), state="PAID", hold_expires_at=now)) in ("23514",)


def test_every_state_shape_is_enforced():
    applicant = external()
    row = make_application(applicant)
    now = timezone.now()
    assert (
        sqlstate(lambda: Application.objects.filter(pk=row.pk).update(state="EXPIRED")) == "23514"
    )  # no expired_at
    assert (
        sqlstate(lambda: Application.objects.filter(pk=row.pk).update(state="PAID")) == "23514"
    )  # no paid_at
    move(row, "PAID")
    assert (
        sqlstate(
            lambda: Application.objects.filter(pk=row.pk).update(
                state="REJECTED", rejected_at=now, rejected_by=applicant, rejection_reason=" "
            )
        )
        == "23514"
    )  # a blank reason


def test_an_occupant_changes_once_released_at_and_is_never_deleted():
    row = make_application(external(), (external(),))
    occupant = Occupant.objects.filter(application=row).first()
    assert sqlstate(lambda: Occupant.objects.filter(pk=occupant.pk).update(position=3)) == "23001"
    assert sqlstate(lambda: Occupant.objects.filter(pk=occupant.pk).update(released_at=timezone.now())) == ""
    assert (
        sqlstate(lambda: Occupant.objects.filter(pk=occupant.pk).update(released_at=timezone.now()))
        == "23001"
    )  # once
    assert raw_delete("accommodation_occupant", occupant.pk) == "23001"
    assert sqlstate(lambda: Occupant.objects.filter(pk=occupant.pk).update(position=1)) == "23001"


def test_the_occupant_shape_and_the_partial_unique_index():
    first = make_application(external())
    person = Occupant.objects.get(application=first).account
    other = make_application(external())
    assert (
        sqlstate(
            lambda: Occupant.objects.create(
                application=other,
                account=person,
                position=2,
                is_applicant=False,
                gender_code="TEST_G1",
                identity_kind="SAP",
            )
        )
        == "23505"
    )
    assert (
        sqlstate(
            lambda: Occupant.objects.create(
                application=other,
                account=external(),
                position=5,
                is_applicant=False,
                gender_code="TEST_G1",
                identity_kind="SAP",
            )
        )
        == "23514"
    )
    assert (
        sqlstate(
            lambda: Occupant.objects.create(
                application=other,
                account=external(),
                position=3,
                is_applicant=True,
                gender_code="TEST_G1",
                identity_kind="SELF",
            )
        )
        == "23514"
    )


def test_the_welfare_table_enforces_every_required_part_and_can_be_purged():
    row = make_application(external())
    welfare = OccupantWelfare.objects.get(occupant__application=row)
    base = {
        "occupant": Occupant.objects.create(
            application=make_application(external()),
            account=external(),
            position=2,
            is_applicant=False,
            gender_code="TEST_G1",
            identity_kind="SAP",
        ),
        "attested_by": welfare.attested_by,
        "entered_by": welfare.entered_by,
        "attested_at": timezone.now(),
        "notice_version": 1,
        "medical_status": "NONE",
        "accessibility_status": "NONE",
        "contact_name": "Asha",
        "contact_relationship": "Mother",
        "contact_phone": "9123456780",
    }
    bad = [
        {"medical_status": "DECLARED"},  # a declared answer needs a description
        {"medical_status": "NONE", "medical_description": "x"},
        {"accessibility_status": "DECLARED", "accessibility_description": "x" * 501},
        {"contact_phone": "5123456789"},
        {"contact_phone": "91234567801"},
        {"contact_name": "A"},
        {"contact_relationship": ""},
        {"notice_version": 0},
        {"medical_status": "MAYBE"},
    ]
    for override in bad:
        expected = "22001" if override.get("contact_phone") == "91234567801" else "23514"  # too long: 22001
        assert sqlstate(lambda o=override: OccupantWelfare.objects.create(**{**base, **o})) == expected, (
            override
        )
    assert OccupantWelfare.objects.filter(pk=welfare.pk).delete()[0] == 1  # purgeable: no delete trigger


def test_the_payment_link_table_is_append_only_for_every_role_and_its_type_is_fixed():
    row = make_application(external())
    from tests.payments.schema_helpers import insert_payment

    pid = insert_payment(
        row.applicant_id, target_type="ACCOMMODATION_APPLICATION", flow="ACCOMMODATION", target_id=row.pk
    )
    link = ApplicationPayment.objects.create(
        application=row, payment_id=pid, target_type="ACCOMMODATION_APPLICATION"
    )
    assert sqlstate(lambda: ApplicationPayment.objects.filter(pk=link.pk).update(payment_id=pid)) == "23001"
    assert raw_delete("accommodation_applicationpayment", link.pk) == "23001"
    assert (
        sqlstate(
            lambda: ApplicationPayment.objects.create(application=row, payment_id=pid, target_type="TOPUP")
        )
        == "23514"  # the type CHECK answers before the unique key
    )


def test_the_runtime_role_has_no_update_delete_or_truncate_on_the_link_table(as_runtime_role):
    with as_runtime_role():
        with connection.cursor() as cursor:
            for statement in (
                "UPDATE accommodation_applicationpayment SET payment_id = payment_id",
                "DELETE FROM accommodation_applicationpayment",
                "TRUNCATE accommodation_applicationpayment",
            ):
                assert sqlstate(lambda s=statement: cursor.execute(s)) == "42501", statement


def test_the_link_type_equals_the_payments_constant():
    from apps.payments.payables import TargetType

    assert TargetType.ACCOMMODATION_APPLICATION.value == "ACCOMMODATION_APPLICATION"
    migration = (
        __import__("pathlib").Path(__file__).resolve().parents[2]
        / "apps/accommodation/migrations/0002_booking.py"
    ).read_text(encoding="utf-8")
    assert f"target_type = '{TargetType.ACCOMMODATION_APPLICATION.value}'" in migration


def test_the_state_edges_in_the_trigger_equal_the_vocabulary():
    import re
    from pathlib import Path

    from apps.accommodation.types import EDGES

    migrations = Path(__file__).resolve().parents[2] / "apps/accommodation/migrations"
    text = (migrations / "0002_booking.py").read_text(encoding="utf-8")
    block = text.split("NOT IN (", 1)[1].split(") THEN", 1)[0]
    # 4.13d replaces the guard and adds the two edges of an application with no amount
    added = (migrations / "0010_free_accommodation.py").read_text(encoding="utf-8")
    block += added.split("_NEW_EDGES = (", 1)[1].split("_END", 1)[0]
    assert set(re.findall(r"\('(\w+)', '(\w+)'\)", block)) == set(EDGES)


def test_the_capacity_trigger_counts_only_holding_states():
    ensure_options()
    set_capacity(2, "TEST_G1")
    done = make_application(external(), (external(),))
    move(done, "EXPIRED")  # releases both places
    make_application(external(), (external(),))
    open_booking()


def test_two_gender_codes_the_settings_gate_and_the_unique_constraint_names_exist():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid::regclass::text LIKE 'accommodation_%'"
        )
        names = {r[0] for r in cursor.fetchall()}
    assert {
        "accommodation_app_amounts",
        "accommodation_app_dates",
        "accommodation_app_state_shape",
        "accommodation_occupant_gender_fk",
        "accommodation_ap_payment_fk",
        "accommodation_ap_payment_key",
        "accommodation_app_ref_key",
        "accommodation_settings_booking_complete",
        "accommodation_welfare_contact",
    } <= names
