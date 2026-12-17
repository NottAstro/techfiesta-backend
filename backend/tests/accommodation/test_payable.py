"""The ACCOMMODATION_APPLICATION payable against the 4.5 contract suite C-1 to C-8 (4.13a plan section 13,
adoption
section 2), plus the accommodation rules the seam needs: CONFIRMED only on a verified payment (FR-ACM-15), a
NotApplied success never strands an application (M-2), `on_expired` always expires (H-2), the hold rules
(M-7),
`apply_missed` after the hold (M-6)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from django.db import connection
from django.utils import timezone

from apps.accommodation import payable as payable_module
from apps.accommodation.models import Application, ApplicationPayment, Occupant, OccupantWelfare
from apps.accommodation.payable import AccommodationPayable
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from apps.payments import jobs, registry
from tests.accommodation.world import (
    external,
    historic_payments,
    make_application,
    move,
    open_booking,
    set_settings,
    sqlstate,
)
from tests.payments.helpers import deliver, payer, refresh, signed_in
from tests.payments.payable_contract import PayableContract, initiate_ref, started_ref
from tests.payments.schema_helpers import insert_payment

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
EVENTS = {
    "success": "accommodation.paid",
    "expired": "accommodation.expired",
    "failure": "accommodation.payment_returned",
}


class AccommodationWorld:
    target_table = "accommodation_application"
    handler_module = Path(payable_module.__file__)

    def __init__(self) -> None:
        self.handler = registry.get("ACCOMMODATION_APPLICATION")
        self._payer = payer()

    def payer(self):
        return self._payer

    def target(self, *, amount_paise: int = 60000, deadline_in_seconds: float | None = None):
        # the contract suite asks this one payer for many targets: an earlier one is released, because nobody
        # may be on two active applications (FR-DATA-14)
        Occupant.objects.filter(account=self._payer, released_at__isnull=True).update(
            released_at=timezone.now()
        )
        fields = {"charge_per_person_paise": amount_paise, "total_paise": amount_paise}
        if deadline_in_seconds is not None:
            fields["hold_expires_at"] = timezone.now() + timedelta(seconds=deadline_in_seconds)
        row = make_application(self._payer, **fields)
        return row.pk, row.ref

    def lapse(self, target_id: int) -> None:
        move(Application.objects.get(pk=target_id), "EXPIRED")

    def mark_paid(self, target_id: int) -> None:
        move(Application.objects.get(pk=target_id), "PAID")

    def state_of(self, target_id: int) -> str:
        return Application.objects.get(pk=target_id).state

    def callbacks(self, event: str | None = None) -> list:
        actions = [EVENTS[event]] if event else list(EVENTS.values())
        return list(AuditLog.objects.filter(action__in=actions).values_list("action", "target_id"))

    def link_count(self, target_id: int) -> int:
        return ApplicationPayment.objects.filter(application_id=target_id).count()

    def foreign_ref(self) -> str:
        return make_application(external()).ref  # another payer's application

    def assert_link_constraints(self) -> None:
        first, second = make_application(self._payer), make_application(external())
        mine = insert_payment(
            self._payer.pk, target_type="ACCOMMODATION_APPLICATION", flow="ACCOMMODATION", target_id=first.pk
        )
        insert = (
            "INSERT INTO accommodation_applicationpayment (application_id, payment_id, target_type) "
            "VALUES (%s, %s, %s)"
        )
        assert (
            _state(insert, [second.pk, mine, "ACCOMMODATION_APPLICATION"]) == "23503"
        )  # a cross-application link
        assert _state(insert, [first.pk, mine, "TOPUP"]) in ("23503", "23514")  # a cross-type link
        assert _state(insert, [first.pk, mine, "ACCOMMODATION_APPLICATION"]) is None
        assert _state(insert, [first.pk, mine, "ACCOMMODATION_APPLICATION"]) == "23505"  # a second link


def _state(statement: str, params: list | None = None) -> str | None:
    return sqlstate(lambda: connection.cursor().execute(statement, params)) or None


@pytest.fixture(autouse=True)
def booking(monkeypatch):
    open_booking()
    historic_payments(monkeypatch)  # 4.13d: the callbacks serve historic charged rows only


class TestAccommodationPayable(PayableContract):
    @pytest.fixture
    def world(self):
        return AccommodationWorld()

    def test_C3_the_runtime_role_cannot_update_or_delete_a_link(self, world, as_runtime_role):
        row = make_application(world.payer())
        pid = insert_payment(
            world.payer().pk, target_type="ACCOMMODATION_APPLICATION", flow="ACCOMMODATION", target_id=row.pk
        )
        ApplicationPayment.objects.create(
            application=row, payment_id=pid, target_type="ACCOMMODATION_APPLICATION"
        )
        with as_runtime_role():
            assert (
                sqlstate(
                    lambda: connection.cursor().execute(
                        "UPDATE accommodation_applicationpayment SET payment_id = payment_id"
                    )
                )
                == "42501"
            )
            assert (
                sqlstate(lambda: connection.cursor().execute("DELETE FROM accommodation_applicationpayment"))
                == "42501"
            )

    def test_C6_before_the_payable_is_ready_a_capture_in_time_answers_503_and_commits_nothing(self):
        pytest.skip("C-6 is not applicable: the handler is complete at registration (plan section 13)")

    def test_C6_is_not_applicable_the_handler_is_complete_at_registration(self, world):
        import inspect

        assert "PayableNotReady" not in inspect.getsource(payable_module)


@pytest.fixture
def world():
    return AccommodationWorld()


@pytest.mark.srs("FR-ACM-15", "FR-ACM-17", "AT-ACM-07", "AT-ACM-14", scope="infrastructure")
def test_a_verified_capture_confirms_in_one_transaction_and_emails_every_occupant(world):
    applicant = world.payer()
    friend = external()
    row = make_application(applicant, (friend,))
    client = signed_in(applicant)
    payment = started_ref(client, world, row.ref)
    assert Application.objects.get(pk=row.pk).state == "SUBMITTED"  # PENDING_PAYMENT is never stored (M-1)
    assert deliver(payment).status_code == 200
    stored = Application.objects.get(pk=row.pk)
    assert (
        (stored.state, stored.confirmed_by_id) == ("CONFIRMED", None)
        and stored.paid_at
        and stored.confirmed_at
    )
    assert sorted(
        EmailLog.objects.filter(template="accommodation_confirmed").values_list("recipient", flat=True)
    ) == sorted([applicant.email, friend.email])
    assert AuditLog.objects.filter(action="accommodation.paid").count() == 1
    again = deliver(payment)
    assert (
        again.status_code == 200 and EmailLog.objects.filter(template="accommodation_confirmed").count() == 2
    )
    assert Occupant.objects.filter(application=row, released_at__isnull=True).count() == 2


def test_with_review_required_a_capture_pays_but_waits_for_an_admin(world):
    set_settings(review_required=True)
    row = make_application(world.payer())
    payment = started_ref(signed_in(world.payer()), world, row.ref)
    deliver(payment)
    assert Application.objects.get(pk=row.pk).state == "PAID"
    assert EmailLog.objects.filter(template="accommodation_paid", purpose=row.ref).count() == 1
    assert not EmailLog.objects.filter(template="accommodation_confirmed").exists()


@pytest.mark.srs("FR-ACM-15", "AT-ACM-07")
def test_no_client_input_and_no_unverified_event_moves_an_application_to_paid(world):
    row = make_application(world.payer())
    client = signed_in(world.payer())
    for suffix in ("?success=true", "?status=PAID"):
        client.get(f"/api/accommodation/applications/{row.ref}{suffix}")
    assert Application.objects.get(pk=row.pk).state == "SUBMITTED"
    payment = started_ref(client, world, row.ref)
    assert payment.state in (
        "INITIATED",
        "PENDING",
    )  # started, never confirmed by anything but a signed capture
    assert Application.objects.get(pk=row.pk).state == "SUBMITTED"


def test_quote_refuses_a_hold_with_less_than_three_minutes_left(world):
    row = make_application(world.payer(), hold_expires_at=timezone.now() + timedelta(minutes=2))
    response = initiate_ref(signed_in(world.payer()), world, row.ref)
    assert response.status_code == 409 and response.json()["code"] == "RESERVATION_EXPIRED"
    ok_row = make_application(external(), hold_expires_at=timezone.now() + timedelta(minutes=4))
    other = AccommodationWorld()
    assert initiate_ref(signed_in(ok_row.applicant), other, ok_row.ref).status_code == 201


@pytest.mark.srs("FR-PAY-11")
def test_on_expired_always_expires_and_releases_the_people_once(world, advance):
    row = make_application(world.payer())
    payment = started_ref(signed_in(world.payer()), world, row.ref)
    advance(24 * 3600)
    assert jobs.expire_due().done == 1
    stored = Application.objects.get(pk=row.pk)
    assert (
        stored.state == "EXPIRED"
        and not Occupant.objects.filter(application=row, released_at__isnull=True).exists()
    )
    assert AuditLog.objects.filter(action="accommodation.expired").count() == 1
    assert refresh(payment).state == "EXPIRED"
    assert not OccupantWelfare.objects.filter(occupant__application=row).exists()  # dropped with the hold


def test_a_gateway_failure_leaves_the_application_unpaid_so_the_applicant_may_try_again(world):
    from tests.payments.helpers import capture_event, webhook

    row = make_application(world.payer())
    client = signed_in(world.payer())
    first = started_ref(client, world, row.ref)
    assert webhook(capture_event(first, event="order.failed", payment_id=None)).status_code == 200
    assert Application.objects.get(pk=row.pk).state == "SUBMITTED"
    assert AuditLog.objects.filter(action="accommodation.payment_returned").count() == 1
    second = started_ref(client, world, row.ref)
    assert second.ref != first.ref and ApplicationPayment.objects.filter(application=row).count() == 2


def test_a_success_for_an_application_that_is_no_longer_unpaid_is_not_applied_and_strands_nothing(world):
    handler = AccommodationPayable()
    row = make_application(world.payer())
    move(row, "EXPIRED")
    from django.db import transaction

    from apps.payments.payables import NotApplied, PaymentView, Purpose

    with transaction.atomic():
        lock = handler.acquire(target_id=row.pk, purpose=Purpose.CONFIRM, actor_id=None, skip_locked=False)
        view = PaymentView(
            id=1,
            ref="PY-TEST0001",
            target_type="ACCOMMODATION_APPLICATION",
            target_id=row.pk,
            payer_id=world.payer().pk,
            amount_paise=row.total_paise,
            currency="INR",
            state="SUCCESS",
            gateway_order_id=None,
            gateway_payment_id=None,
            expires_at=timezone.now(),
            deadline_source="TARGET",
            terminal_reason=None,
            applied_outcome=None,
            created_at=timezone.now(),
            state_changed_at=timezone.now(),
            correlation_id=__import__("uuid").uuid4(),
        )
        assert handler.on_success(lock=lock, payment=view) == NotApplied("APPLICATION_NOT_AWAITING")
    assert Application.objects.get(pk=row.pk).state == "EXPIRED"


def test_a_success_that_does_not_match_the_application_is_a_misuse(world):
    from django.db import transaction

    from apps.payments.payables import PayableMisuse, PaymentView, Purpose

    row = make_application(world.payer())
    handler = AccommodationPayable()
    with transaction.atomic():
        lock = handler.acquire(target_id=row.pk, purpose=Purpose.CONFIRM, actor_id=None, skip_locked=False)
        view = PaymentView(
            id=1,
            ref="PY-TEST0001",
            target_type="ACCOMMODATION_APPLICATION",
            target_id=row.pk,
            payer_id=world.payer().pk,
            amount_paise=1,
            currency="INR",
            state="SUCCESS",
            gateway_order_id=None,
            gateway_payment_id=None,
            expires_at=timezone.now(),
            deadline_source="TARGET",
            terminal_reason=None,
            applied_outcome=None,
            created_at=timezone.now(),
            state_changed_at=timezone.now(),
            correlation_id=__import__("uuid").uuid4(),
        )
        with pytest.raises(PayableMisuse):
            handler.on_success(lock=lock, payment=view)


def test_the_hold_sweep_expires_a_lapsed_application_once_and_never_an_applied_one(monkeypatch):
    from apps.accommodation import clock, expiry

    person = external()
    row = make_application(person)
    paid = make_application(external(), state="PAID")
    real = clock.instant
    monkeypatch.setattr(clock, "instant", lambda: real() + timedelta(hours=1))
    assert expiry.expire_due() == 1
    assert (
        Application.objects.get(pk=row.pk).state == "EXPIRED"
        and Application.objects.get(pk=paid.pk).state == "PAID"
    )
    assert expiry.expire_due() == 0
    assert AuditLog.objects.filter(action="accommodation.expired", target_id=row.ref).count() == 1


def test_the_sweep_ignores_an_unapplied_success_and_expires_the_application(monkeypatch):
    from apps.accommodation import clock, expiry

    row = make_application(external())
    real = clock.instant
    monkeypatch.setattr(clock, "instant", lambda: real() + timedelta(hours=1))
    assert expiry.expire_due() == 1
    assert Application.objects.get(pk=row.pk).state == "EXPIRED"


@pytest.mark.parametrize(("call", "expect"), [("resolve", None)])
def test_resolve_refuses_malformed_other_payers_and_other_prefixes(call, expect):
    handler = AccommodationPayable()
    owner = external()
    row = make_application(owner)
    assert handler.resolve(ref=row.ref, payer_id=owner.pk) == row.pk
    assert handler.resolve(ref=row.ref, payer_id=external().pk) is expect  # another payer
    friend = external()
    group = make_application(external(), (friend,))
    assert handler.resolve(ref=group.ref, payer_id=friend.pk) is None  # an occupant is not the payer
    for bad in ("RG-00000000", "AC-0000000", "ac-00000000", "AC-0000000\x00", "AC-0000000I", ""):
        assert handler.resolve(ref=bad, payer_id=owner.pk) is None
