"""TEST-ONLY builders for the 4.13a accommodation tests (plan section 13: builders live in a plain module,
never in a conftest, so the committed race suite can import them too). Test modules import them absolutely
(`from tests.accommodation.world import ...`).

Every institutional value used here is a test-only value (SD-13): the gender options `TEST_G1` and `TEST_G2`,
three covered nights, a capacity of 10 per gender, one eligible university campus and a privacy-approval
reference `TEST-APPROVAL`. `CHARGE` belongs to historic (charged) rows only: since 17 December 2026 the
portal computes no amount. The real values are the owner's (ED-C5, ED-C14) and are never invented in code."""

from __future__ import annotations

import itertools
import json
import uuid
from datetime import date, timedelta

from django.db.models import F
from django.utils import timezone

from apps.accommodation import refs
from apps.accommodation.models import (
    Application,
    GenderOption,
    Occupant,
    OccupantWelfare,
    ParticipantGender,
    Settings,
)
from apps.accommodation.texts import NOTICE_VERSION
from apps.accounts.models import Account, Role
from apps.festival.models import Campus
from tests.access.helpers import signed_in
from tests.accounts.auth_api import Api, account

CHARGE = 100_000  # 1,000 rupees, a test value
FIRST_NIGHT = date(2027, 2, 10)
LAST_NIGHT = date(2027, 2, 12)
_n = itertools.count(1)


def set_settings(**fields) -> Settings:
    """Write the singleton row as the owner role, one version at a time (the guard trigger insists)."""
    Settings.objects.filter(pk=1).update(version=F("version") + 1, **fields)
    return Settings.objects.get(pk=1)


def set_mode(mode: str, **fields) -> Settings:
    return set_settings(intake_mode=mode, **fields)


def open_requests(**overrides) -> Settings:
    """REQUESTS mode with its launch-gate values set (CADO-06; test values only)."""
    values = {"privacy_approval_ref": "TEST-APPROVAL", "welfare_retention_days": 30}
    values.update(overrides)
    return set_mode("REQUESTS", **values)


CAPACITY = 10
OTHER_CAMPUS = "Test Other Campus"


def other_campus() -> Campus:
    """A university campus other than the host's, whose students may apply (test value)."""
    return Campus.objects.get_or_create(name=OTHER_CAMPUS)[0]


def set_capacity(places: int | None, code: str | None = None) -> None:
    """The person limit of one gender option, or of both test options."""
    codes = (code,) if code else ("TEST_G1", "TEST_G2")
    GenderOption.objects.filter(code__in=codes).update(capacity=places)


def ensure_options() -> None:
    for order, (code, label) in enumerate((("TEST_G1", "Test group one"), ("TEST_G2", "Test group two"))):
        GenderOption.objects.get_or_create(
            code=code,
            defaults={
                "label": label,
                "display_order": order,
                "active": True,
                "version": 1,
                "capacity": CAPACITY,
            },
        )
    deactivate_seeded_options()  # the booking tests offer test-only codes (SD-13)


def deactivate_seeded_options() -> None:
    """Switch off the migration's MALE and FEMALE (4.13c A4), for a test about some other option list."""
    GenderOption.objects.filter(code__in=("MALE", "FEMALE")).update(active=False)


def open_booking(*, capacity: int = CAPACITY, **overrides) -> Settings:
    """BOOKING mode with every launch-gate value set (test values only). `capacity` is per gender."""
    ensure_options()
    set_capacity(capacity)
    now = timezone.now()
    values = {
        "eligible_campus_ids": [other_campus().pk],
        "first_night": FIRST_NIGHT,
        "last_night": LAST_NIGHT,
        "opens_at": now - timedelta(days=1),
        "closes_at": now + timedelta(days=30),
        "privacy_approval_ref": "TEST-APPROVAL",
        "welfare_retention_days": 30,
    }
    values.update(overrides)
    return set_mode("BOOKING", **values)


def external(**fields) -> Account:
    person = account()
    for key, value in fields.items():
        setattr(person, key, value)
    if fields:
        person.save(update_fields=list(fields))
    return person


def nmims(sap: str | None = None) -> Account:
    n = next(_n)
    person = account(sap=sap or f"7{n:010d}")
    person.campus = other_campus()
    person.save(update_fields=["campus"])
    return person


def record_gender(person: Account, code: str = "TEST_G1", source: str = "SELF") -> ParticipantGender:
    ensure_options()
    return ParticipantGender.objects.create(
        account=person, gender_id=code, source=source, set_by=person, set_at=timezone.now()
    )


def staff(role: str = Role.ADMIN) -> Account:
    return account(role=role)


def declaration(**overrides) -> dict:
    data = {
        "medical": {"status": "NONE", "description": None},
        "accessibility": {"status": "NONE", "description": None},
        "emergency_contact": {"name": "Asha Verma", "relationship": "Mother", "phone": "9123456780"},
        "travelling_from": "Pune",
    }
    data.update(overrides)
    return data


def submit_body(others=(), *, gender="TEST_G1", **overrides) -> dict:
    body = {
        "others": [{"identity": ident, "welfare": declaration()} for ident in others],
        "applicant": {"welfare": declaration()},
        "gender": gender,
        "arrival_date": FIRST_NIGHT.isoformat(),
        "arrival_time": "10:00",
        "departure_date": (LAST_NIGHT + timedelta(days=1)).isoformat(),
        "departure_time": "10:00",
        "consent": True,
        "terms_accepted": True,
        "notice_version": NOTICE_VERSION,
        "welfare_attestation": True,
    }
    body.update(overrides)
    return body


def post(api: Api, url: str, body: dict | None = None, *, key: str | None = None, **extra):
    headers = {"HTTP_X_CSRFTOKEN": api.token, **extra}
    if key:
        headers["HTTP_IDEMPOTENCY_KEY"] = key
    return api.client.post(url, json.dumps(body or {}), content_type="application/json", **headers)


def put(api: Api, url: str, body: dict):
    return api.client.put(url, json.dumps(body), content_type="application/json", HTTP_X_CSRFTOKEN=api.token)


def patch(api: Api, url: str, body: dict):
    return api.client.patch(
        url, json.dumps(body), content_type="application/json", HTTP_X_CSRFTOKEN=api.token
    )


def new_key() -> str:
    return f"key{next(_n):05d}{uuid.uuid4().hex[:8]}"


def submit(person: Account, others=(), **kw):
    """POST the application through the real route; returns (api, response)."""
    api = signed_in(person)
    return api, post(api, "/api/accommodation/applications", submit_body(others, **kw), key=new_key())


def identity_of(person: Account) -> str:
    return person.sap_id or person.unique_user_id


def make_application(
    applicant: Account | None = None,
    others: tuple[Account, ...] = (),
    *,
    state: str = "SUBMITTED",
    free: bool = False,
    **fields,
) -> Application:
    """An application written straight into the tables (as the owner role), for states the API reaches only
    through a payment. It goes through the database's own edges: inserted SUBMITTED, then moved."""
    ensure_options()
    applicant = applicant or external()
    people = [applicant, *others]
    row = Settings.objects.get(pk=1)
    now = timezone.now()
    values = {
        "ref": refs.new_ref(),
        "applicant": applicant,
        "state": "SUBMITTED",
        "occupant_count": len(people),
        "gender_id": "TEST_G1",
        "charge_per_person_paise": CHARGE,
        "total_paise": CHARGE * len(people),
        "arrival_date": FIRST_NIGHT,
        "departure_date": LAST_NIGHT + timedelta(days=1),
        "nights": 3,
        "covered_first_night": FIRST_NIGHT,
        "covered_last_night": LAST_NIGHT,
        "settings_version": row.version,
        "hold_expires_at": now + timedelta(minutes=20),
        "consent_notice_version": 1,
        "consented_at": now,
        "correlation_id": uuid.uuid4(),
    }
    if free:  # the shape the portal writes now; the default is a historic charged row
        values.update(charge_per_person_paise=None, total_paise=None, hold_expires_at=None)
    values.update(fields)
    application = Application.objects.create(**values)
    for position, person in enumerate(people, start=1):
        occupant = Occupant.objects.create(
            application=application,
            account=person,
            position=position,
            is_applicant=position == 1,
            gender_code=values["gender_id"],
            identity_kind="SELF" if position == 1 else "SAP",
        )
        OccupantWelfare.objects.create(
            occupant=occupant,
            medical_status="NONE",
            accessibility_status="NONE",
            contact_name="Asha Verma",
            contact_relationship="Mother",
            contact_phone="9123456780",
            notice_version=1,
            attested_by=applicant,
            attested_at=now,
            entered_by=applicant,
        )
    move(application, state)
    return Application.objects.get(pk=application.pk)


def move(application: Application, state: str, *, by: Account | None = None) -> None:
    """Walk an application along the allowed edges to `state` (the database guard checks each one)."""
    free = Application.objects.values_list("total_paise", flat=True).get(pk=application.pk) is None
    paid = [] if free else [("PAID", {"paid_at": timezone.now()})]
    steps = {
        "SUBMITTED": [],
        "PAID": [("PAID", {"paid_at": timezone.now()})],
        "CONFIRMED": [*paid, ("CONFIRMED", {"confirmed_at": timezone.now()})],
        "EXPIRED": [("EXPIRED", {"expired_at": timezone.now()})],
        "REJECTED": [
            *paid,
            (
                "REJECTED",
                {
                    "rejected_at": timezone.now(),
                    "rejected_by": by or staff(),
                    "rejection_reason": "Test reason.",
                },
            ),
        ],
    }[state]
    for new_state, extra in steps:
        Application.objects.filter(pk=application.pk).update(state=new_state, **extra)
    if state in ("EXPIRED", "REJECTED"):
        Occupant.objects.filter(application=application).update(released_at=timezone.now())


def sqlstate(call) -> str:
    """The SQLSTATE of the database error `call()` raises inside a savepoint."""
    from django.db import DatabaseError, transaction

    try:
        with transaction.atomic():
            call()
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", "") or ""
    return ""


def constraint_of(call) -> str:
    from django.db import DatabaseError, transaction

    try:
        with transaction.atomic():
            call()
    except DatabaseError as exc:
        diag = getattr(exc.__cause__, "diag", None)
        return getattr(diag, "constraint_name", None) or ""
    return ""


def historic_payments(monkeypatch) -> None:
    """Since 4.13d no accommodation payment can be started. The callbacks stay for rows made before it, so a
    test of them restores the old quote (4.13a), here and nowhere in the application."""
    from apps.accommodation import clock
    from apps.accommodation.payable import AccommodationPayable
    from apps.payments.payables import PayableRefusal, Quote

    def quote(self, *, lock) -> Quote:
        row = Application.objects.get(pk=lock.target_id)
        if row.state in ("PAID", "CONFIRMED", "COMPLETED", "REJECTED"):
            raise PayableRefusal("ORDER_ALREADY_PAID", "target", "This application is already paid.")
        left = row.hold_expires_at - clock.instant()
        if row.state != "SUBMITTED" or left < timedelta(minutes=3):
            raise PayableRefusal("RESERVATION_EXPIRED", "target", "This application's hold has lapsed.")
        return Quote(
            amount_paise=row.total_paise,
            not_after=row.hold_expires_at,
            label=f"Techfiesta accommodation: {row.occupant_count} people",
        )

    monkeypatch.setattr(AccommodationPayable, "quote", quote)
    monkeypatch.setattr(AccommodationPayable, "recheck_new_order", lambda self, *, lock: None)
