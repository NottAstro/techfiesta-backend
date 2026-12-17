# ruff: noqa: E501, S101
"""AT-CNT-02 & FR-CNT-9: event-scoped announcement email audience (slice 4.7b2).

Checks that an `EVENT_CONFIRMED` announcement emails ONLY ACTIVE participants who hold a `CONFIRMED` or
`CHECKED_IN` registration for that event (per 4.6e / §E decision) and have not opted out, while excluding
PENDING_PAYMENT, PENDING_TEAM_CONFIRMATION, VOID, CANCELLED, SUSPENDED, and other-event registrations,
and counting opted-out confirmed participants as suppressed.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.db.models import F
from django.utils import timezone

from apps.accounts.models import AccountState
from apps.attendance.models import AttendanceRecord
from apps.audit.models import AuditLog
from apps.content import fanout
from apps.content.models import AnnouncementDispatch, DispatchAudience
from apps.events.models import EventConfigVersion, RegisterableEvent
from apps.notifications import service as email_service
from apps.notifications.models import EmailLog, NotificationPreference
from apps.registrations import qr
from apps.registrations.models import (
    CapacityReservation,
    OrderLineItem,
    Registration,
    RegistrationOrder,
    Team,
    TeamMembership,
)
from tests.content.announcement_helpers import admin_client, create
from tests.content.conftest import advance, create_event, ready_fields
from tests.festival.fest_helpers import make_account

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _reg(participant, event, *, state: str, paid: bool = True, as_team: bool = False) -> Registration:
    now = timezone.now()
    if not EventConfigVersion.objects.filter(event=event, version=event.config_version).exists():
        EventConfigVersion.objects.create(
            event=event,
            version=event.config_version,
            title=event.title,
            fee_type=event.fee_type,
            fee_amount=event.fee_amount,
            base_coin_reward=event.base_coin_reward,
            capacity=event.capacity,
            registration_opens_at=event.registration_opens_at,
            registration_closes_at=event.registration_closes_at,
            changed_by=participant,
        )
    order = RegistrationOrder.objects.create(
        ref=f"OR-{uuid.uuid4().hex[:8].upper()}",
        payer=participant,
        state="PAID" if paid else "AWAITING_PAYMENT",
        total_amount=0,
        reservation_expires_at=now + timedelta(hours=1),
        created_at=now,
        paid_at=now if paid else None,
        settings_version_id=1,
        request_key=f"ev-email-{uuid.uuid4().hex[:12]}",
        request_hash="0" * 64,
        correlation_id=uuid.uuid4(),
    )
    res_state = "CONVERTED" if paid else ("ACTIVE" if state == "PENDING_PAYMENT" else "RELEASED")
    reservation = CapacityReservation.objects.create(
        event=event,
        order=order,
        state=res_state,
        places=1,
        expires_at=order.reservation_expires_at,
        created_at=now,
        resolved_at=None if res_state == "ACTIVE" else now,
        release_reason="ORDER_EXPIRED" if res_state == "RELEASED" else None,
    )
    if res_state == "ACTIVE":
        RegisterableEvent.objects.filter(pk=event.pk).update(places_reserved=F("places_reserved") + 1)
    team_obj = (
        Team.objects.create(
            ref=f"TM-{uuid.uuid4().hex[:8].upper()}",
            event=event,
            order=order,
            leader=participant,
            name="Test Team",
            participant_type=participant.participant_type or "NMIMS",
        )
        if as_team
        else None
    )
    confirmed = state in ("CONFIRMED", "CHECKED_IN", "CANCELLED")
    token = qr.new_token() if confirmed else None
    reg = Registration.objects.create(
        ref=f"RG-{uuid.uuid4().hex[:8].upper()}",
        event=event,
        participant=participant,
        order=order,
        capacity_reservation=reservation,
        team=team_obj,
        state=state,
        is_paid=paid,
        paid_at=now if paid else None,
        confirmed_at=now if confirmed else None,
        base_coins_awarded=0 if confirmed else None,
        qr_token=token,
        voided_at=now if state == "VOID" else None,
        void_reason="ORDER_EXPIRED" if state == "VOID" else None,
        cancelled_at=now if state == "CANCELLED" else None,
        cancelled_by=participant if state == "CANCELLED" else None,
        cancellation_reason="Cancelled" if state == "CANCELLED" else None,
        qr_invalidated_at=now if state == "CANCELLED" else None,
        held_reason="OUTSTANDING_INVITATIONS" if state == "PENDING_TEAM_CONFIRMATION" else None,
        held_at=now if state == "PENDING_TEAM_CONFIRMATION" else None,
        event_config_version=event.config_version,
    )
    OrderLineItem.objects.create(
        order=order,
        event=event,
        registration=reg,
        position=0,
        fee_amount=0,
        participation_mode="TEAM" if as_team else "SOLO",
        team=team_obj,
        event_config_version=event.config_version,
    )
    if as_team:
        TeamMembership.objects.create(
            ref=f"IV-{uuid.uuid4().hex[:8].upper()}",
            team=team_obj,
            event=event,
            order=order,
            role="LEADER",
            state="ACCEPTED",
            account=participant,
            registration=reg,
            invited_by=participant,
            invited_at=now,
            responded_at=now,
        )
    if state == "CHECKED_IN":
        AttendanceRecord.objects.create(
            ref=f"CI-{uuid.uuid4().hex[:8].upper()}",
            registration=reg,
            event=event,
            participant=participant,
            staff=make_account("ADMIN"),
            method="MANUAL",
            reason="Manual check-in",
            attended_at=now - timedelta(seconds=1),
            correlation_id=uuid.uuid4(),
        )
    return reg


@pytest.mark.srs("AT-CNT-02", "FR-CNT-9", "FR-CNT-8", "FR-CNT-16")
def test_at_cnt_02_event_scoped_email_targets_only_confirmed_and_checked_in_for_that_event(
    event_client, public_event
):
    other_body = create_event(event_client, **ready_fields())
    advance(event_client, other_body, "PUBLISHED")
    from apps.events.models import RegisterableEvent

    other_event = RegisterableEvent.objects.get(pk=other_body["id"])

    c1 = make_account("PARTICIPANT")
    c2 = make_account("PARTICIPANT")
    checked_in = make_account("PARTICIPANT")
    opted_out = make_account("PARTICIPANT")
    suspended = make_account("PARTICIPANT")
    pending_pay = make_account("PARTICIPANT")
    pending_team = make_account("PARTICIPANT")
    voided = make_account("PARTICIPANT")
    cancelled = make_account("PARTICIPANT")
    other_ev_conf = make_account("PARTICIPANT")

    NotificationPreference.objects.create(account=opted_out, announcement_email=False)
    for account, st, paid in (
        (c1, "CONFIRMED", True),
        (c2, "CONFIRMED", True),
        (checked_in, "CHECKED_IN", True),
        (opted_out, "CONFIRMED", True),
        (suspended, "CONFIRMED", True),
        (pending_pay, "PENDING_PAYMENT", False),
        (pending_team, "PENDING_TEAM_CONFIRMATION", True),
        (voided, "VOID", False),
        (cancelled, "CANCELLED", True),
    ):
        _reg(account, public_event, state=st, paid=paid)
    type(suspended).objects.filter(pk=suspended.pk).update(state=AccountState.SUSPENDED)
    _reg(other_ev_conf, other_event, state="CONFIRMED", paid=True)

    admin = admin_client()
    created = create(
        admin,
        title="Hall updated",
        body="Please report to Auditorium 1.",
        severity="URGENT",
        event_id=public_event.pk,
        published_at=(timezone.now() - timedelta(minutes=1)).isoformat(),
        email_dispatch=True,
        acknowledge_email_irrevocable=True,
    )
    assert created.status_code == 201, created.content

    summary = fanout.run()
    assert summary["started"] == 1
    assert summary["queued"] == 3
    assert summary["errors"] == 0

    dispatch = AnnouncementDispatch.objects.get()
    assert dispatch.audience == DispatchAudience.EVENT_CONFIRMED
    assert dispatch.event_id == public_event.pk
    assert (dispatch.queued_count, dispatch.suppressed_count) == (3, 1)

    queued_rows = list(EmailLog.objects.filter(correlation_id=dispatch.correlation_id).order_by("id"))
    assert {r.account_id for r in queued_rows} == {c1.pk, c2.pk, checked_in.pk}

    mail.outbox.clear()
    for row in queued_rows:
        assert email_service.deliver(row.pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"
    assert len(mail.outbox) == 3
    assert {m.to[0] for m in mail.outbox} == {c1.email, c2.email, checked_in.email}

    started = AuditLog.objects.get(action="content.announcement_email_started")
    assert started.event_ref == public_event.ref
    assert started.metadata["audience"] == "EVENT_CONFIRMED"
    assert started.metadata["event_ref"] == public_event.ref
