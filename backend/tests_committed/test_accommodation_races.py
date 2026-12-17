# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""Accommodation under concurrency, on real worker connections that commit (4.13a plan section 13.1; races R1,
R3 and R4). Run as its own session: `pytest tests_committed`.

Every race uses NEW participants (occupant, link and audit rows can never be deleted) and reads state through
the `observer` connection. Worker `first` is paused while it holds the settings lock (G11a); the observer
checks that `second` is blocked by it; `first` is released and one serial outcome is checked, with
`accommodation_verify` clean. Builders come from `tests/accommodation/world.py` (a plain module: this suite
loads no app conftest).

MUTATIONS. The mutated runs named in each docstring were NOT run when this file was written; each says
"expected". The slice record states which were run and with what result."""

from __future__ import annotations

import uuid
from datetime import time, timedelta

import pytest
from django.utils import timezone

from apps.accommodation import configuration, expiry, genders, locks, submission, verify
from apps.accommodation.models import Application, GenderOption, Occupant, Settings
from apps.accommodation.texts import NOTICE_VERSION
from apps.accounts.models import Account
from apps.core.errors import ApiError
from apps.idempotency import records
from tests.accommodation.world import (
    FIRST_NIGHT,
    LAST_NIGHT,
    declaration,
    external,
    open_booking,
    set_capacity,
)
from tests_committed.race import committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-ACM-12d", "FR-ACM-5", "FR-DATA-14", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _booking_closed_afterwards(observer):
    yield
    # the settings row is a committed singleton: close it again (the guard wants one version at a time)
    observer.execute(
        "UPDATE accommodation_settings SET version = version + 1, intake_mode = 'CLOSED' WHERE id = 1"
    )


def make_people(n: int) -> list[int]:
    return committed(lambda: [external().pk for _ in range(n)])


def held_places() -> int:
    return committed(
        lambda: sum(
            Application.objects.filter(state__in=["SUBMITTED", "PAID", "CONFIRMED", "COMPLETED"]).values_list(
                "occupant_count", flat=True
            )
        )
    )


def open_with_capacity_for(places: int) -> None:
    """Open with exactly `places` left in each gender."""

    def make():
        open_booking(capacity=100_000)  # first, so the options exist whatever is already held
        for code in ("TEST_G1", "TEST_G2"):
            set_capacity(configuration.held_places(code) + places, code)

    committed(make)


def submit_as(applicant_pk: int, other_pks=(), gender: str = "TEST_G1"):
    def run():
        applicant = Account.objects.get(pk=applicant_pk)
        others = [("UUID", Account.objects.get(pk=pk).unique_user_id) for pk in other_pks]
        outcome = submission.submit(
            applicant=applicant,
            others=others,
            gender=gender,
            arrival=FIRST_NIGHT,
            departure=LAST_NIGHT + timedelta(days=1),
            arrival_time=time(10, 0),
            departure_time=time(10, 0),
            notice_version=NOTICE_VERSION,
            welfare_raw=[declaration() for _ in range(1 + len(others))],
            welfare_attested=True,
            key=f"race{uuid.uuid4().hex[:16]}",
            body_hash=records.request_hash({"race": uuid.uuid4().hex}),
            correlation_id=uuid.uuid4(),
        )
        return outcome.ref

    return run


def clean() -> None:
    assert committed(verify.problems) == []


@pytest.mark.srs("AT-ACM-18")
@pytest.mark.srs("FR-ACM-12d", scope="infrastructure")
def test_r1_two_applicants_two_places_left_exactly_one_is_accepted(monkeypatch, observer):
    """R1 (AT-ACM-18). Two places are left; two applicants of two people each submit together. `first` pauses
    holding the settings lock; `second` is blocked by it; then exactly one 201 and one 409 `errors.capacity`.
    Mutation, expected: the service count removed, the trigger still refuses the second as a mapped 409; with
    the
    trigger also dropped both commit and `accommodation_verify` fails on held places."""
    a, b, c, d = make_people(4)
    open_with_capacity_for(2)
    results = pause_race(
        monkeypatch, observer, submit_as(a, [b]), submit_as(c, [d]), owner=locks, name="lock_settings"
    )
    outcomes = sorted(r[0] for r in (results["first"], results["second"]))
    assert outcomes == ["ok", "refused"], results
    refused = results["first"] if results["first"][0] == "refused" else results["second"]
    assert refused[1] == 409
    errors = results.get("first_errors") or results.get("second_errors")
    assert "capacity" in errors
    clean()


def test_r7_a_limit_cannot_be_lowered_under_a_submission_that_takes_the_places(monkeypatch, observer):
    """R7 (4.13d). One place is left. The submission pauses holding the settings lock; an Admin lowers that
    gender's limit below what will then be held. The change waits, then is refused 409 `errors.capacity`."""
    (a,) = make_people(1)
    open_with_capacity_for(1)
    admin = committed(lambda: __import__("tests.accommodation.world", fromlist=["staff"]).staff().pk)
    version, held = committed(
        lambda: (GenderOption.objects.get(pk="TEST_G1").version, configuration.held_places("TEST_G1"))
    )

    def lower():
        genders.change_option(
            actor=Account.objects.get(pk=admin),
            code="TEST_G1",
            changes={"capacity": held},
            version=version,
            correlation_id=uuid.uuid4(),
            reason="Lower for the race",
        )

    results = pause_race(monkeypatch, observer, submit_as(a), lower, owner=locks, name="lock_settings")
    assert results["first"][0] == "ok", results
    assert results["second"][:2] == ("refused", 409), results
    assert committed(lambda: GenderOption.objects.get(pk="TEST_G1").capacity) == held + 1
    clean()


def test_r8_the_last_place_of_each_gender_is_taken_once(monkeypatch, observer):
    """R8 (4.13d). One place is left for each gender. Two applicants of different genders both succeed, and a
    third of either gender is then refused: the limits are counted apart."""
    a, b, c = make_people(3)
    open_with_capacity_for(1)
    results = pause_race(
        monkeypatch,
        observer,
        submit_as(a),
        submit_as(b, gender="TEST_G2"),
        owner=locks,
        name="lock_settings",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    with pytest.raises(ApiError) as refused:
        committed(submit_as(c, gender="TEST_G2"))
    assert refused.value.status == 409 and "capacity" in refused.value.errors
    clean()


@pytest.mark.srs("AT-ACM-05")
@pytest.mark.srs("FR-DATA-14", scope="infrastructure")
def test_r3_one_person_named_by_two_concurrent_applications_is_accepted_once(monkeypatch, observer):
    """R3 (AT-ACM-05). Two applicants name the same person together. One 201, one generic 409 on `others[0]`
    (ED-35; the audit holds `ALREADY_ACCOMMODATED`), never a 500. Mutation, expected: the pre-check removed,
    so the partial unique index refuses the loser, still mapped to the same 409 (the index layer)."""
    a, b, shared = make_people(3)
    open_with_capacity_for(6)
    results = pause_race(
        monkeypatch,
        observer,
        submit_as(a, [shared]),
        submit_as(b, [shared]),
        owner=locks,
        name="lock_settings",
    )
    outcomes = sorted(r[0] for r in (results["first"], results["second"]))
    assert outcomes == ["ok", "refused"], results
    loser = results["first"] if results["first"][0] == "refused" else results["second"]
    # ED-35: naming a person who is already accommodated gives the one generic refusal, never a 500
    assert loser[1:] == (409, "VALIDATION_FAILED")
    assert list(results.get("first_errors") or results.get("second_errors")) == ["others[0]"]
    assert (
        committed(lambda: Occupant.objects.filter(account_id=shared, released_at__isnull=True).count()) == 1
    )
    clean()


@pytest.mark.srs("FR-ACM-10")
@pytest.mark.srs("FR-ACM-12d", scope="infrastructure")
def test_r6_closing_the_intake_serialises_with_a_submission(monkeypatch, observer):
    """R6. The Admin closes BOOKING while a submission holds the settings lock: the submission commits first
    (201), the close follows; a submission started after the close is refused 409 `errors.accommodation`."""
    (a, b) = make_people(2)
    open_with_capacity_for(4)
    admin = committed(lambda: __import__("tests.accommodation.world", fromlist=["staff"]).staff().pk)
    settings_version = committed(lambda: Settings.objects.get(pk=1).version)

    def close():
        configuration.update_settings(
            actor=Account.objects.get(pk=admin),
            changes={"intake_mode": "CLOSED"},
            version=settings_version,
            reason="Close for the race",
            correlation_id=uuid.uuid4(),
        )

    results = pause_race(monkeypatch, observer, submit_as(a), close, owner=locks, name="lock_settings")
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    with pytest.raises(ApiError) as refused:
        committed(submit_as(b))
    assert refused.value.status == 409 and "accommodation" in refused.value.errors


@pytest.mark.srs("FR-ACM-18")
@pytest.mark.srs("FR-ACM-12d", scope="infrastructure")
def test_r4_the_payments_job_and_the_hold_sweep_expire_one_application_once(monkeypatch, observer):
    """R4. A lapsed unpaid application with an open payment: `first` (the hold sweep) pauses holding the
    application row; `second` (the payments expiry job) must finish on its own, because it skips locked rows.
    After release: one EXPIRED application, one `accommodation.expired` audit row, the payment EXPIRED, and
    neither job waited. Mutation, expected: `SKIP LOCKED` removed from the sweep, which then waits and the
    timing assertion fails."""
    from apps.accommodation import clock
    from apps.audit.models import AuditLog
    from apps.payments import clock as payments_clock
    from apps.payments import jobs
    from tests.payments.schema_helpers import insert_history, insert_payment

    (owner,) = make_people(1)
    # application ids far above the payment races' probe target ids (they count payments by target id alone)
    observer.execute(
        "SELECT setval(pg_get_serial_sequence('accommodation_application', 'id'), 900000 + %s)",
        [int(uuid.uuid4().int % 90000)],
    )

    def make():
        from tests.accommodation.world import make_application

        row = make_application(Account.objects.get(pk=owner))
        pid = insert_payment(
            owner,
            target_type="ACCOMMODATION_APPLICATION",
            flow="ACCOMMODATION",
            target_id=row.pk,
            expires_at=(timezone.now() + timedelta(minutes=5)).isoformat(),
        )
        insert_history(pid, 1, None, "INITIATED")  # a payment verified by `payments_verify` has its history
        return row.pk, row.ref, pid

    pk, ref, pid = committed(make)
    real, real_payments = clock.instant, payments_clock.now
    monkeypatch.setattr(clock, "instant", lambda: real() + timedelta(hours=2))
    monkeypatch.setattr(payments_clock, "now", lambda: real_payments() + timedelta(hours=2))
    results = pause_race(
        monkeypatch,
        observer,
        expiry.expire_due,
        jobs.expire_due,
        owner=locks,
        name="lock_application",
        second_blocks=False,
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    again = committed(expiry.expire_due)
    assert again in (0, 1)
    state = observer.execute("SELECT state FROM accommodation_application WHERE id = %s", [pk]).fetchone()[0]
    assert state == "EXPIRED"
    assert (
        committed(lambda: AuditLog.objects.filter(action="accommodation.expired", target_id=ref).count()) == 1
    )
    pay_state = observer.execute("SELECT state FROM payments_payment WHERE id = %s", [pid]).fetchone()[0]
    assert pay_state == "EXPIRED"
    clean()
