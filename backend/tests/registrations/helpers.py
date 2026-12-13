# ruff: noqa: E501  (long lines in test data and SQL text)
"""TEST-ONLY helpers for the 4.6a1 registration tests. Test modules import these absolutely
(`from tests.registrations.helpers import ...`): `tests/` has no `__init__.py` files.

Worlds are built through the ORM (never an Admin client), so a test that counts audit rows is unaffected. An
event carries what the database requires of a stored event: a `ref`, its gate row and a configuration snapshot
that includes its fee (`registrations_verify` compares a line item's fee with it)."""

from __future__ import annotations

import itertools
import json
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import connection
from django.test import Client
from django.utils import timezone

from apps.accounts.models import Account, AccountState, ParticipantType, Role, SecurityState
from apps.audit.models import AuditLog
from apps.events import config_versions, eligibility, refs
from apps.events.models import (
    EventConfigVersion,
    EventGate,
    EventOption,
    EventPrerequisite,
    RegisterableEvent,
)
from apps.festival.models import Campus, EventCategory
from apps.registrations import qr
from apps.registrations.models import (
    CapacityReservation,
    OrderLineItem,
    OrderStateChange,
    Registration,
    RegistrationOrder,
)
from tests.festival.fest_helpers import client_for, make_account

__all__ = [
    "CHECKOUT",
    "VALIDATE",
    "all_immediate",
    "fire_deferred",
    "audit_rows",
    "checkout",
    "client_for",
    "counts",
    "lapse",
    "planted",
    "make_account",
    "make_event",
    "make_option",
    "make_participant",
    "refused",
    "send",
    "set_confirmed",
    "tables_empty",
]

CHECKOUT = "/api/registrations"
VALIDATE = "/api/registrations/validate"
_ids = itertools.count(1)


def make_participant(
    *,
    state: str = AccountState.ACTIVE,
    participant_type: str = ParticipantType.NMIMS,
    year: str = "",
    programme: str = "",
    campus: Campus | None = None,
    campus_other: str = "",
    sap_id: str | None = None,
    full_name: str = "Reg Tester",
) -> Account:
    n = next(_ids)
    return Account.objects.create_account(
        f"reg{n}@example.com",
        password="correct horse battery staple",
        full_name=full_name,
        role=Role.PARTICIPANT,
        participant_type=participant_type,
        state=state,
        unique_user_id=None if state == AccountState.PENDING_OTP else f"TF26-{7000 + n:08d}",
        sap_id=sap_id,
        year_of_study=year,
        programme=programme,
        campus=campus,
        campus_other=campus_other,
    )


def make_event(
    title: str | None = None,
    *,
    fee: int = 10000,
    capacity: int | None = None,
    state: str = "REGISTRATION_OPEN",
    opens_in: timedelta = timedelta(hours=-1),
    closes_in: timedelta = timedelta(days=5),
    option_required: bool = False,
    options: tuple[str, ...] = (),
    prerequisites: tuple[RegisterableEvent, ...] = (),
    campuses: tuple[Campus, ...] = (),
    **columns,
) -> RegisterableEvent:
    """A stored event with its gate row and a first snapshot that carries its fee (default: open, paid)."""
    n = next(_ids)
    owner = Account.objects.filter(role=Role.ADMIN).order_by("pk").first() or make_account(Role.ADMIN)
    now = timezone.now()
    published = state != "DRAFT"
    if campuses:
        columns.setdefault("allow_external", False)
    event = RegisterableEvent.objects.create(
        ref=refs.new_ref(),
        title=title or f"Reg Event {n}",
        slug=columns.pop("slug", f"reg-event-{n}"),
        category=EventCategory.objects.create(name=f"Reg Category {n}") if published else None,
        state=state,
        first_published_at=now if published else None,
        fee_type="PAID" if fee else "FREE",
        fee_amount=fee,
        capacity_limit=capacity,
        registration_opens_at=now + opens_in,
        registration_closes_at=now + closes_in,
        option_required=option_required,
        created_by=owner,
        **columns,
    )
    EventGate.objects.create(event=event)
    for campus in campuses:
        event.eligible_campuses.create(campus=campus)
    for required in prerequisites:
        EventPrerequisite.objects.create(event=event, required_event=required)
    for position, title_ in enumerate(options):
        make_option(event, title_, position)
    snapshot = config_versions.snapshot(event, eligibility.load(event))
    EventConfigVersion.objects.create(event=event, version=1, snapshot=snapshot, changed_by=owner)
    return event


def make_option(event: RegisterableEvent, title: str, order: int = 0, *, active: bool = True) -> EventOption:
    return EventOption.objects.create(event=event, title=title, display_order=order, is_active=active)


def send(
    client: Client, method: str, url: str, body=None, *, key: str | None = None, raw: bytes | None = None
):
    headers = {"HTTP_X_CSRFTOKEN": client.cookies[settings.CSRF_COOKIE_NAME].value}
    if key is not None:
        headers["HTTP_IDEMPOTENCY_KEY"] = key
    if method == "GET":
        return client.get(url)
    data = raw if raw is not None else json.dumps(body if body is not None else {}).encode()
    return client.generic(method, url, data, "application/json", **headers)


def checkout(client: Client, events, total: int | None, *, key: str | None = None, extra: dict | None = None):
    """POST a checkout of `events` (slugs, or `(slug, option)` pairs) with its expected total."""
    entries = []
    for item in events:
        slug, option = item if isinstance(item, tuple) else (item, None)
        entry = {"event": slug.slug if hasattr(slug, "slug") else slug}
        if option is not None:
            entry["option"] = option
        entries.append(entry)
    body: dict = {"events": entries, **(extra or {})}
    if total is not None:
        body["expected_total_amount"] = total
    return send(client, "POST", CHECKOUT, body, key=key or f"key-{uuid.uuid4().hex[:16]}")


def refused(response, status: int = 400, code: str = "VALIDATION_FAILED") -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["ok"] is False and body["code"] == code, body
    return body


def set_confirmed(participant: Account, event: RegisterableEvent) -> Registration:
    """A CONFIRMED registration of `participant` in `event`, as 4.6b will leave one (a paid, completed order)."""
    now = timezone.now()
    order = RegistrationOrder.objects.create(
        ref=f"OR-{next(_ids):08d}".replace("0", "A")[:11],
        payer=participant,
        state="PAID",
        total_amount=event.fee_amount,
        reservation_expires_at=now + timedelta(hours=1),
        created_at=now - timedelta(minutes=5),
        paid_at=now - timedelta(minutes=1),
        settings_version_id=1,
        request_key=f"seed-{uuid.uuid4().hex[:16]}",
        request_hash="0" * 64,
        correlation_id=uuid.uuid4(),
    )
    return _seed_children(order, participant, event, state="CONFIRMED")


def _seed_children(order: RegistrationOrder, participant, event, *, state: str) -> Registration:
    now = timezone.now()
    reservation = CapacityReservation.objects.create(
        event=event,
        order=order,
        state="CONVERTED",
        places=1,
        expires_at=order.reservation_expires_at,
        created_at=order.created_at,
        resolved_at=now,
    )
    registration = Registration.objects.create(
        ref=refs_new_registration(),
        event=event,
        participant=participant,
        order=order,
        capacity_reservation=reservation,
        state=state,
        is_paid=True,
        paid_at=order.paid_at,
        # Deliberate change (4.6b1a, M-3): a CONFIRMED row carries confirmed_at, coins and a QR token.
        confirmed_at=order.paid_at if state in ("CONFIRMED", "CHECKED_IN") else None,
        base_coins_awarded=0 if state in ("CONFIRMED", "CHECKED_IN") else None,
        qr_token=qr.new_token() if state in ("CONFIRMED", "CHECKED_IN") else None,
        event_config_version=event.config_version,
    )
    OrderLineItem.objects.create(
        order=order,
        event=event,
        registration=registration,
        position=0,
        fee_amount=event.fee_amount,
        # Deliberate change (4.6c1): a TEAM line item names its team (`registrations_lineitem_team_shape`), and
        # these seeds are registrations of one person: a SOLO line, whatever the event's mode.
        participation_mode="SOLO",
        event_config_version=event.config_version,
    )
    OrderStateChange.objects.create(
        order=order,
        from_state=None,
        to_state="PAID",
        cause="PAYMENT_SUCCEEDED",
        actor_type="SYSTEM",
        correlation_id=uuid.uuid4(),
    )
    return registration


def refs_new_registration() -> str:
    from apps.registrations import refs as registration_refs

    return registration_refs.new_registration_ref()


def counts() -> dict[str, int]:
    return {
        "orders": RegistrationOrder.objects.count(),
        "reservations": CapacityReservation.objects.count(),
        "registrations": Registration.objects.count(),
        "line_items": OrderLineItem.objects.count(),
        "history": OrderStateChange.objects.count(),
        # 4.14a1 AN-7: the blocked-checkout row is written AFTER the rollback by design, so it is not "stored".
        "audit": AuditLog.objects.filter(action__startswith="registration.")
        .exclude(action="registration.checkout_blocked")
        .count(),
    }


GUARDED = (
    "registrations_team",
    "registrations_teammembership",
    "registrations_registrationorder",
    "registrations_capacityreservation",
    "registrations_registration",
    "registrations_orderlineitem",
    "registrations_orderstatechange",
)


def planted(statements: list[tuple[str, list]]) -> None:
    """Run raw statements with the user triggers of the five tables disabled, inside the test's own
    transaction (the owner role owns the tables; the transaction is rolled back, so nothing leaks)."""
    fire_deferred()  # an ALTER TABLE is refused while trigger events are pending
    with connection.cursor() as cursor:
        for table in GUARDED:
            cursor.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")  # noqa: S608
        try:
            for sql, params in statements:
                cursor.execute(sql, params)
        finally:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # settle any queued foreign-key checks first
            for table in GUARDED:
                cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")  # noqa: S608
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def lapse(order: RegistrationOrder, by: str = "2 hours") -> None:
    """Back-date an order and its reservations so its hold has lapsed (the plan's backdating hook). The
    composite key ties the two expiries, so both move in one statement."""
    planted(
        [
            (
                "WITH o AS (UPDATE registrations_registrationorder SET created_at = created_at - %s::interval, "
                "reservation_expires_at = reservation_expires_at - %s::interval WHERE id = %s RETURNING id), "
                "r AS (UPDATE registrations_capacityreservation SET created_at = created_at - %s::interval, "
                "expires_at = expires_at - %s::interval WHERE order_id = %s RETURNING id) "
                "SELECT (SELECT count(*) FROM o) + (SELECT count(*) FROM r)",
                [by, by, order.pk, by, by, order.pk],
            )
        ]
    )
    order.refresh_from_db()


def tables_empty() -> bool:
    return not any(counts().values())


def audit_rows(action: str):
    return AuditLog.objects.filter(action=action).order_by("id")


def all_immediate() -> None:
    """The deferred triggers fire inside the (rolled-back) test transaction (the 4.15a pattern)."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def fire_deferred() -> None:
    """Fire the pending deferred checks now, then defer again so the test can go on building rows."""
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


__all__ += ["make_participant"]
_unused = (SecurityState,)
